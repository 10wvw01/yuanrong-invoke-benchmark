"""在单机进程隔离集群中测量 A 调用 B 的完整业务时延。"""

import argparse
import csv
import json
import os
from pathlib import Path
import random
import string
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

import yr
from yr.object_ref import ObjectRef


SIZE = 102400
APPEND = "B" * SIZE
HERE = Path(__file__).resolve().parent


@dataclass
class Msg:
    text: str = ""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def identity(name):
    return dict(name=name, pid=os.getpid(), instance_id=os.environ["INSTANCE_ID"],
                runtime_id=os.environ["YR_RUNTIME_ID"],
                pid_namespace=os.readlink("/proc/self/ns/pid"))


@yr.invoke
def function_b(wrapped):
    (ref1,) = wrapped
    require(isinstance(ref1, ObjectRef), "B 未收到 ObjectRef")
    msg1 = yr.get(ref1, timeout=60)
    require(isinstance(msg1, Msg) and msg1.text.isascii() and len(msg1.text) == SIZE,
            "B 的输入类型、编码或长度错误")
    ref2 = yr.put(Msg(msg1.text + APPEND))
    return [ref2], identity("function_b"), ref1.id


@yr.invoke
def function_a(initial, options_b, trace, prepare_only=False):
    who = identity("function_a")
    if prepare_only:
        return who
    require(isinstance(initial, Msg) and initial.text == "", "初始 Msg 错误")
    original = "".join(random.choices(string.ascii_letters + string.digits, k=SIZE))
    ref1 = yr.put(Msg(original))
    require(isinstance(ref1, ObjectRef), "A 的 PUT 未返回 ObjectRef")
    target = function_b.options(yr.InvokeOptions(**options_b, trace_id=trace))
    before_boot_ns = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    t0 = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    completion = target.invoke([ref1])
    result = yr.get(completion, timeout=60)
    t1 = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)

    (ref2,), other, received_id = result
    require(isinstance(ref2, ObjectRef) and received_id == ref1.id and ref1.id != ref2.id,
            "跨进程引用传递错误")
    msg1 = yr.get(ref1, timeout=60)
    msg2 = yr.get(ref2, timeout=60)
    require(isinstance(msg1, Msg) and msg1.text == original, "原始 Msg1 发生变化")
    require(isinstance(msg2, Msg) and len(msg2.text) == 2 * SIZE
            and msg2.text[:SIZE] == original and msg2.text[SIZE:] == APPEND,
            "Msg2 的长度或内容错误")
    row = dict(trace_b=trace, completion_id=completion.id, input_id=ref1.id,
               output_id=ref2.id, input_bytes=len(msg1.text), output_bytes=len(msg2.text),
               validated=True, call_boot_before_ns=before_boot_ns, t0_ns=t0, t1_ns=t1,
               duration_ns=t1 - t0, duration_ms=f"{(t1 - t0) / 1e6:.6f}")
    del ref1, completion, result
    return [ref2], row, who, other


def start_ticks(pid):
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])


def agent_children(pid):
    children = set()
    for task in Path(f"/proc/{pid}/task").iterdir():
        try:
            children.update(map(int, (task / "children").read_text().split()))
        except FileNotFoundError:
            continue
    return sorted(children)


def record(handle, **fields):
    print(json.dumps(fields, ensure_ascii=False), file=handle, flush=True)


def process(who, options):
    ticks = start_ticks(who["pid"])
    boot = next(int(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                if line.startswith("btime "))
    started = datetime.fromtimestamp(boot + ticks / os.sysconf("SC_CLK_TCK"), timezone.utc)
    return dict(who, process_start_ticks=ticks, process_start_utc=started.isoformat(),
                resources=options)


def run(client, args, config, info, known):
    driver = process(dict(name="Driver", pid=os.getpid(),
                          pid_namespace=os.readlink("/proc/self/ns/pid")), {})
    hz = os.sysconf("SC_CLK_TCK")
    record(info, event="driver", job_id=client.job_id, clock_ticks_per_second=hz, **driver)
    a_config, b_config = config["function_a"], config["function_b"]
    prepare_trace = f"{client.job_id}-prepare-a"
    target = function_a.options(yr.InvokeOptions(**a_config, trace_id=prepare_trace))
    a = process(yr.get(target.invoke(Msg(), b_config, "", True), timeout=90), a_config)
    known.append(a)
    children = agent_children(args.agent_pid)
    require(a["pid"] in children and a["pid"] != driver["pid"], "A 不在独立的 Agent 子进程中")
    record(info, event="prepare_only", trace=prepare_trace, agent_children=children, **a)

    rows = []
    seen = set()
    b = None
    phases = [("probe", 2)] if args.probe else [("cold", 1), ("warmup", 10), ("sample", 100)]
    for phase, count in phases:
        for number in range(1, count + 1):
            trace = f"{client.job_id}-{phase}-{number:03d}"
            trace_a = trace + "-a"
            target = function_a.options(yr.InvokeOptions(**a_config, trace_id=trace_a))
            (output,), row, caller, callee = yr.get(
                target.invoke(Msg(), b_config, trace + "-b"), timeout=180)
            require(isinstance(output, ObjectRef) and output.id == row["output_id"],
                    "Driver 未收到新结果引用")
            del output
            caller = process(caller, a_config)
            callee = process(callee, b_config)
            require(caller == a, "Runtime A 身份发生变化")
            if b is None:
                b = callee
                known.append(b)
                require(b["pid"] not in children and
                        b["process_start_ticks"] >= row["call_boot_before_ns"] * hz // 10**9,
                        "B 进程在冷态调用前已经存在")
                require(b["pid"] in agent_children(args.agent_pid), "B 不是 Agent 子进程")
                record(info, event="first_b", trace=row["trace_b"], **b)
            require(callee == b, "Runtime B 身份发生变化")
            require(len({driver["pid"], a["pid"], b["pid"]}) == 3
                    and a["runtime_id"] != b["runtime_id"]
                    and a["instance_id"] != b["instance_id"]
                    and a["pid_namespace"] == b["pid_namespace"] == driver["pid_namespace"],
                    "Driver、A、B 的进程隔离检查失败")
            for key in ("input_id", "output_id"):
                require(row[key] not in seen, "数据对象 ID 被复用")
                seen.add(row[key])
            row = dict(phase=phase, sample=number, trace_a=trace_a, **row,
                       a_pid=a["pid"], a_instance=a["instance_id"], a_runtime=a["runtime_id"],
                       b_pid=b["pid"], b_instance=b["instance_id"], b_runtime=b["runtime_id"])
            record(info, event="validated", **row)
            rows.append(row)
    return rows


def collect_events(log_dir, output, job, known):
    runtime_ids = {runtime["runtime_id"] for runtime in known}
    instance_ids = {runtime["instance_id"] for runtime in known}
    with output.open("x") as handle:
        for path in sorted(log_dir.glob(f"{job}-*.log")):
            if any(runtime in path.name for runtime in runtime_ids):
                for line in path.read_text(errors="replace").splitlines():
                    if any(word in line for word in ("func name: function_", "ERROR")):
                        print(line, file=handle)
        for path in sorted((log_dir / "function_system").glob("*-function_*.log")):
            with path.open(errors="replace") as source:
                for line in source:
                    if any(instance in line for instance in instance_ids) and any(
                        word in line for word in ("TryGenerateNewInstance", "StartInstanceWithoutPrestart",
                                                  "StartInstanceResponse", "DeployInstanceResp",
                                                  "MessageStream", "KillInstance")
                    ):
                        print(line.rstrip(), file=handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-pid", type=int, required=True)
    parser.add_argument("--log-dir", type=Path, default=Path("/tmp/yr_sessions/latest/logs"))
    parser.add_argument("--output", type=Path, required=True, help="尚不存在的输出目录")
    parser.add_argument("--probe", action="store_true", help="独立验证引用传递及两次调用的进程复用")
    args = parser.parse_args()
    config = json.loads((HERE / "config/app_config.json").read_text())
    output = args.output.resolve()
    output.mkdir(parents=True)
    evidence = output / "evidence"
    evidence.mkdir()
    known = []
    with (evidence / "process-info.log").open("x") as info:
        client = yr.init(yr.Config(local_mode=False))
        try:
            rows = run(client, args, config, info, known)
        except Exception:
            traceback.print_exc(file=info)
            raise
        finally:
            yr.finalize()
            deadline = time.monotonic() + 15
            pids = {runtime["pid"] for runtime in known}
            remaining = pids.intersection(agent_children(args.agent_pid))
            while remaining and time.monotonic() < deadline:
                time.sleep(0.1)
                remaining = pids.intersection(agent_children(args.agent_pid))
            record(info, event="finalize", remaining_agent_children=sorted(remaining))
            collect_events(args.log_dir, evidence / "runtime-events.log", client.job_id, known)
        require(not remaining, "实验 Runtime 在 finalize 后仍存在")
    if args.probe:
        return
    for filename, selected in (
        ("results.csv", [row for row in rows if row["phase"] == "sample"]),
        ("warmup.csv", [row for row in rows if row["phase"] != "sample"]),
    ):
        with (output / filename).open("x", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(selected)


if __name__ == "__main__":
    main()
