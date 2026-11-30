"""采集单节点元戎跨进程调用时延，并以服务日志校验身份。"""

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yr

EXPECTED = "Hello 27B demo openyuanrong, today is 2026-11-30\n"
IDENTITY = ("instance_id", "runtime_id", "pid", "start_ticks")
FIELDS = ("run", "round", "phase", "sample", "job", "trace", "driver_pid", "initial_children",
          "boot_before_ns", "duration_ms", *IDENTITY, "path", "status", "reason")


@yr.invoke
def function_a():
    return "Hello 27B demo openyuanrong, today is 2026-11-30\n"


@yr.invoke
def function_b():
    return "Hello 27B demo openyuanrong, today is 2026-11-30\n"


def children(pid):
    tasks = list(Path(f"/proc/{pid}/task").iterdir())
    if not tasks:
        raise RuntimeError("Agent 不可用")
    result = set()
    for task in tasks:
        try:
            result.update((task / "children").read_text().split())
        except FileNotFoundError:
            continue
    return sorted(result, key=int)


def ticks(pid):
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])


def run_round(args, number, output):
    client = yr.init(yr.Config(local_mode=False))
    try:
        deadline = time.monotonic() + 30
        initial = children(args.agent_pid)
        while initial and time.monotonic() < deadline:
            time.sleep(0.05)
            initial = children(args.agent_pid)
        steps = [("E01", 1, function_a), ("E03", 1, function_b)]
        if number == args.rounds:
            steps.extend([("warmup", 100, function_b), ("E04", 1000, function_b)])
        with output.open("x") as handle:
            for phase, count, function in steps:
                for index in range(1, count + 1):
                    trace = f"{client.job_id}-warm-{phase}-{index:04d}"
                    row = dict(run="formal", round=number, phase=phase, sample=index, job=client.job_id,
                               trace=trace, driver_pid=os.getpid(), initial_children=" ".join(initial),
                               status="pending", reason="")
                    target = function.options(yr.InvokeOptions(trace_id=trace, retry_times=0))
                    row["boot_before_ns"] = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
                    start = time.perf_counter_ns()
                    try:
                        result = yr.get(target.invoke(), timeout=60)
                    except Exception as exc:
                        row.update(status="invalid", reason=type(exc).__name__)
                    else:
                        row["duration_ms"] = (time.perf_counter_ns() - start) / 1e6
                        if result != EXPECTED:
                            row.update(status="invalid", reason="返回值不一致")
                    if (phase in ("E01", "E03") or phase == "E04" and index == count) and row["status"] == "pending":
                        active = children(args.agent_pid)
                        row["live"] = {}
                        for pid in active:
                            try:
                                row["live"][pid] = ticks(pid)
                            except FileNotFoundError:
                                continue
                    print(json.dumps(row, ensure_ascii=False), file=handle, flush=True)
                    if row["status"] == "invalid":
                        return
    finally:
        yr.finalize()


def log_lines(paths):
    for path in paths:
        yield from path.read_text(errors="replace").splitlines()


CALL = re.compile(r" (\d+),operator\(\)\]\S+,(runtime-[^\]]+)\]"
                  r"func name: (function_[ab]), .*trace id: (\S+)$")
BIND = re.compile(r"instance\(([^)]+)\) runtime\(([^)]+)\).* pid\((\d+)\)")


def validate(rows, args, evidence):
    job = rows[0]["job"]
    service = args.log_dir / "function_system"
    deadline = time.monotonic() + 45
    while True:
        calls = {}
        for line in log_lines(args.log_dir.glob(f"{job}-runtime-*.log*")):
            match = CALL.search(line)
            if match:
                calls.setdefault(match[4], []).append((match, line))
        if all(row["status"] == "invalid" or row["trace"] in calls for row in rows):
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    agent = list(log_lines(service.glob("*-function_agent.log*")))
    proxy = list(log_lines(service.glob("*-function_proxy.log*")))
    anchor = None
    warm_rows = []
    for row in rows:
        live = row.pop("live", {})
        if row["status"] == "invalid":
            continue
        matches = calls.get(row["trace"], [])
        expected = "function_a" if row["phase"] == "E01" else "function_b"
        try:
            if len(matches) != 1 or matches[0][0][3] != expected:
                raise ValueError("Runtime 调用日志缺失、重复或函数名不符")
            match, line = matches[0]
            pid, runtime = match[1], match[2]
            print(line, file=evidence)
            binds = [(found, entry) for entry in agent if "StartInstanceResponse" in entry
                     and (found := BIND.search(entry)) and found[2] == runtime and found[3] == pid]
            if len(binds) != 1 or int(pid) == row["driver_pid"]:
                raise ValueError("Agent 绑定证据缺失、重复或未跨进程")
            binding, bind_line = binds[0]
            instance = binding[1]
            row.update(instance_id=instance, runtime_id=runtime, pid=pid)
            if row["phase"] == "E01":
                starts = [entry for entry in agent if "StartInstanceWithoutPrestart" in entry
                          and f"instanceID({instance})" in entry]
                creates = [entry for entry in proxy if "TryGenerateNewInstance" in entry
                           and f"id({instance})" in entry]
                streams = [entry for entry in proxy if "MessageStream" in entry
                           and f"instance({instance})" in entry and runtime in entry]
                if row["initial_children"] or pid not in live or not (starts and creates and streams):
                    raise ValueError("冷态、进程或实例创建证据不足")
                earliest = row["boot_before_ns"] * os.sysconf("SC_CLK_TCK") // 10**9
                if live[pid] < earliest:
                    raise ValueError("Runtime 进程早于调用启动")
                row.update(start_ticks=live[pid], path="on_demand")
                anchor = tuple(row[key] for key in IDENTITY)
                for entry in [*creates, *starts, bind_line, *streams]:
                    print(entry, file=evidence)
                print(f"{row['trace']} initial_children=[] pid={pid} start_ticks={live[pid]}",
                      file=evidence)
            else:
                if anchor is None or (instance, runtime, pid) != anchor[:3]:
                    raise ValueError("与 A 的实例或进程身份不一致")
                if (row["phase"] == "E03" or row["phase"] == "E04" and row["sample"] == 1000) and live.get(pid) != anchor[3]:
                    raise ValueError("B 调用后进程启动时间不一致")
                row.update(start_ticks=anchor[3], path="on_demand")
            row["status"] = "valid" if row["phase"] != "warmup" else "setup"
        except ValueError as exc:
            row.update(status="invalid", reason=str(exc))
        if row["phase"] == "warmup":
            warm_rows.append(row)
    if any(row["phase"] == "E04" for row in rows):
        series_ok = (len(warm_rows) == 100 and all(row["status"] == "setup" for row in warm_rows)
                     and sum(row["phase"] == "E04" and row["status"] == "valid" for row in rows) == 1000
                     and any(row["phase"] == "E03" and row["status"] == "valid" for row in rows))
        if not series_ok:
            for row in rows:
                if row["phase"] == "E04" and row["status"] == "valid":
                    row.update(status="invalid", reason="热态序列未完整通过身份校验")


def check_wheel_entry():
    """验证 wheel 入口在 stdin 保持打开且第二帧未发送时的行为。"""
    package = Path(yr.__file__).resolve().parent
    runtime = package / "runtime/service"
    env = dict(os.environ)
    for key in ("DATASYSTEM_ADDR", "POSIX_LISTEN_ADDR", "YR_ENV_FILE", "YR_SERVER_ADDRESS",
                "YR_DS_ADDRESS", "YR_SEED_FILE", "YR_RUNTIME_ID", "INSTANCE_ID"):
        env.pop(key, None)
    env.update(IS_PRESTART="1", RUNTIME_DIR=str(runtime))
    with tempfile.TemporaryDirectory(prefix="yr-entry-check-") as cwd, subprocess.Popen(
        [sys.executable, "-u", str(runtime / "../../main/yr_runtime_main.py"),
         "--rt_server_address", "127.0.0.1:21006", "--deploy_dir", "/dcache",
         "--runtime_id", "runtime-entry-check", "--log_level", "INFO"],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        env=env, cwd=cwd, text=True,
    ) as child:
        child.stdin.write("{}\n")
        child.stdin.flush()
        try:
            code = child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            code = child.wait()
        print(f"wheel-entry pid={child.pid} stdin_open={not child.stdin.closed} frames_sent=1 exit_code={code}")
        print(child.stderr.read(), end="")


def main():
    if sys.argv[1:] == ["--check-wheel-entry"]:
        check_wheel_entry()
        return
    parser = argparse.ArgumentParser(
        description=__doc__, epilog="使用 --check-wheel-entry 单独复查 stdin 晚绑定。",
    )
    parser.add_argument("--agent-pid", required=True, type=int)
    parser.add_argument("--log-dir", default=Path("/tmp/yr_sessions/latest/logs"), type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--rounds", default=20, type=int)
    parser.add_argument("--worker", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker is not None:
        run_round(args, args.worker, args.output)
        return
    args.log_dir = args.log_dir.resolve(strict=True)
    if args.rounds < 1:
        parser.error("--rounds 必须大于 0")
    config = Path(f"/proc/{args.agent_pid}/cmdline").read_bytes()
    if b"--runtime_prestart_config" in config:
        parser.error("E01–E04 的按需路径采样要求目标 Agent 未设置 Runtime 预启动")
    args.output.mkdir(parents=True, exist_ok=True)
    evidence_dir = args.output / "evidence"
    evidence_dir.mkdir(exist_ok=True)
    with (args.output / "results.csv").open("x", newline="") as handle, (
        evidence_dir / "runtime-events.log"
    ).open("x") as evidence, tempfile.TemporaryDirectory(prefix="yr-warmup-") as tmp:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        batches = []
        for number in range(1, args.rounds + 1):
            raw = Path(tmp) / f"{number}.jsonl"
            worker = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                                     "--agent-pid", str(args.agent_pid), "--rounds", str(args.rounds),
                                     "--worker", str(number), "--output", str(raw)], cwd=tmp)
            rows = [json.loads(line) for line in raw.read_text().splitlines()] if raw.exists() else []
            if rows:
                batches.append((number, rows))
            if worker.returncode:
                print(f"round={number} worker_exit={worker.returncode}", file=evidence)
            print(f"round={number} collected={len(rows)}", flush=True)
        # FunctionSystem INFO 日志异步落盘，等待只发生在计时结束后。
        time.sleep(32)
        for number, rows in batches:
            validate(rows, args, evidence)
            writer.writerows(rows)
            handle.flush()
            evidence.flush()
            print(f"round={number} valid={sum(row['status'] == 'valid' for row in rows)}",
                  flush=True)


if __name__ == "__main__":
    main()
