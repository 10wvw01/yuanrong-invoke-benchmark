"""采集及关联元戎热态的六个时间戳。"""
import argparse
import bisect
import csv
import json
import os
import re
import select
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import yr

HERE = Path(__file__).resolve().parent
PERF = HERE / "instrumentation/perf_uprobes.sh"
EXPECTED = "Hello 27B demo openyuanrong, today is 2026-11-30\n"
POINTS = ("t0", "p1", "p2", "p3", "p4", "t1")
CLOCK = time.CLOCK_MONOTONIC_RAW
RECORD = struct.Struct("<QQQ")
CALL = re.compile(r" (\d+),operator\(\)\]\S+,(runtime-[^\]]+)\]"
                  r"func name: (function_[ab]), .*request id: (\S+), trace id: (\S+)$")
BIND = re.compile(r"instance\(([^)]+)\) runtime\(([^)]+)\).* pid\((\d+)\)")
PROBE = re.compile(r'\s*(\d+)/(\d+)\s+(\d+)\.(\d+):\s+\w+:(p[12]):.*req="([^"]*)"')
FIELDS = ("run", "group", "phase", "sample", "job", "trace_id", "request_id", "driver_pid",
          "runtime_pid", "instance_id", "runtime_id", "process_start_ticks", "runtime_path",
          *(point + "_ns" for point in POINTS), *(f"m{i:02}_ms" for i in range(1, 6)),
          "total_ms", "status", "reason")


@yr.invoke
def function_a():
    return "Hello 27B demo openyuanrong, today is 2026-11-30\n"


@yr.invoke
def function_b():
    return "Hello 27B demo openyuanrong, today is 2026-11-30\n"


def snapshot(agent):
    result = {}
    for task in Path(f"/proc/{agent}/task").iterdir():
        try:
            pids = (task / "children").read_text().split()
        except FileNotFoundError:
            continue
        for pid in pids:
            proc = Path("/proc") / pid
            try:
                stat = (proc / "stat").read_text().rsplit(")", 1)[1].split()
                result[pid] = [int(stat[19]), os.readlink(proc / "ns/pid"),
                               os.readlink(proc / "ns/time"), os.readlink(proc / "ns/uts")]
            except FileNotFoundError:
                continue
    return result


def worker(args):
    if args.gate and sys.stdin.buffer.read(1) != b"1":
        return
    rows = []
    snapshots = {}
    client = yr.init(yr.Config(local_mode=False))
    try:
        initial = snapshot(args.agent_pid)
        deadline = time.monotonic() + 30
        while initial and time.monotonic() < deadline:
            time.sleep(0.05)
            initial = snapshot(args.agent_pid)
        snapshots["initial"] = initial
        env = {"PYTHONPATH": str(HERE / "instrumentation"), "PYTHONDONTWRITEBYTECODE": "1"}
        if args.worker == "Profiling":
            env["YR_LATENCY_BUFFER"] = str(args.buffer)
        for phase, count, function in [("A", 1, function_a), ("B-first", 1, function_b),
                                       ("warmup", 100, function_b), ("formal", 1000, function_b)]:
            for index in range(1, count + 1):
                trace = f"{client.job_id}-breakdown-{phase}-{index:04d}"
                target = function.options(yr.InvokeOptions(trace_id=trace, retry_times=0, env_vars=env))
                row = dict(run="scoped", group=args.worker, phase=phase, sample=index, job=client.job_id,
                           trace_id=trace, driver_pid=os.getpid(), status="pending", reason="")
                try:
                    row["t0_ns"] = time.clock_gettime_ns(CLOCK)
                    result = yr.get(target.invoke(), timeout=60)
                    row["t1_ns"] = time.clock_gettime_ns(CLOCK)
                    if result != EXPECTED:
                        row.update(status="invalid", reason="返回值不一致")
                except Exception as exc:
                    row.update(status="invalid", reason=type(exc).__name__)
                rows.append(row)
                if row["status"] == "invalid" and phase != "formal":
                    return
            if phase in ("A", "B-first", "formal"):
                snapshots[phase] = snapshot(args.agent_pid)
    finally:
        yr.finalize()
        args.output.write_text(json.dumps(dict(rows=rows, snapshots=snapshots,
                                               domain=[os.readlink(f"/proc/self/ns/{ns}")
                                                       for ns in ("pid", "time", "uts")])))


def collect(args, group, directory, buffer):
    output = directory / (group + ".json")
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", group,
                    "--agent-pid", str(args.agent_pid), "--buffer", str(buffer),
                    "--output", str(output)], check=True, cwd=directory)
    return json.loads(output.read_text())


def perf_capture(args, directory, buffer):
    import yr.fnruntime

    group = f"yr_lb_{os.getpid()}"
    for fifo in ("perf.control", "perf.ack"):
        os.mkfifo(directory / fifo, 0o600)
    output = directory / "Profiling.json"
    argv = [sys.executable, str(Path(__file__).resolve()), "--worker", "Profiling",
            "--agent-pid", str(args.agent_pid), "--buffer", str(buffer),
            "--output", str(output), "--gate"]
    with subprocess.Popen(argv, cwd=directory, stdin=subprocess.PIPE) as driver:
        process = subprocess.Popen(["sudo", "-n", str(PERF), "record", str(directory), group,
                                    yr.fnruntime.__file__, str(driver.pid)],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True)
        control = os.open(directory / "perf.control", os.O_RDWR)
        try:
            ack = os.open(directory / "perf.ack", os.O_RDWR)
            try:
                os.write(control, b"enable\n")
                if not select.select([ack], [], [], 10)[0] or b"ack" not in os.read(ack, 128):
                    raise RuntimeError("perf 未确认探针已启用")
                driver.stdin.write(b"1")
                driver.stdin.close()
                try:
                    status = driver.wait(timeout=75)
                except subprocess.TimeoutExpired:
                    driver.terminate()
                    raise
                if status:
                    raise RuntimeError("Profiling Driver 退出失败")
            finally:
                os.close(ack)
        finally:
            driver.stdin.close()
            os.write(control, b"stop\n")
            os.close(control)
            summary, _ = process.communicate(timeout=95)
            print(summary, end="", flush=True)
    if process.returncode:
        raise RuntimeError(f"perf 退出码 {process.returncode}")
    profile = json.loads(output.read_text())
    attributes = subprocess.check_output(["sudo", "-n", str(PERF), "attributes",
                                         str(directory), group], text=True)
    probes = [line for line in attributes.splitlines() if line.startswith(f"{group}:")]
    if len(probes) != 2 or any("use_clockid: 1, clockid: 4" not in line for line in probes):
        raise RuntimeError("perf 事件未确认使用 CLOCK_MONOTONIC_RAW")
    summary += "\n".join(probes) + "\n"
    decoded = subprocess.check_output(["sudo", "-n", str(PERF), "decode", str(directory), group],
                                      text=True)
    events = defaultdict(list)
    for line in decoded.splitlines():
        match = PROBE.fullmatch(line)
        if match:
            pid, _, seconds, nanos, point, request = match.groups()
            stamp = int(seconds) * 10**9 + int(nanos.ljust(9, "0"))
            events[int(pid), point, request].append(stamp)
    return profile, events, summary


def lines(paths):
    for path in paths:
        yield from path.read_text(errors="replace").splitlines()


def correlate(batch, points, pairs, log_dir, evidence):
    rows, snapshots = batch["rows"], batch["snapshots"]
    job = rows[0]["job"]
    calls = defaultdict(list)
    for line in lines(log_dir.glob(f"{job}-runtime-*.log*")):
        match = CALL.search(line)
        if match:
            calls[match[5]].append((match, line))
    agent = list(lines((log_dir / "function_system").glob("*-function_agent.log*")))
    proxy = list(lines((log_dir / "function_system").glob("*-function_proxy.log*")))
    bindings = {}
    for line in agent:
        match = BIND.search(line) if "StartInstanceResponse" in line else None
        if match:
            bindings[match[2], match[3]] = (match[1], line)
    anchor = None
    runtime_times = [pair[1] for pair in pairs]
    for row in rows:
        if "t1_ns" in row:
            row["total_ms"] = (row["t1_ns"] - row["t0_ns"]) / 1e6
        if row["status"] == "invalid":
            continue
        try:
            matches = calls[row["trace_id"]]
            if len(matches) != 1:
                raise ValueError("Runtime 日志缺失或重复")
            match, line = matches[0]
            pid, runtime, name, request, _ = match.groups()
            print(line, file=evidence)
            binding = bindings.get((runtime, pid))
            if not binding or int(pid) == row["driver_pid"]:
                raise ValueError("缺少跨进程绑定")
            instance = binding[0]
            row.update(request_id=request, runtime_pid=pid, runtime_id=runtime, instance_id=instance)
            if name != ("function_a" if row["phase"] == "A" else "function_b"):
                raise ValueError("函数名不一致")
            if row["phase"] == "A":
                starts = [x for x in agent if "StartInstanceWithoutPrestart" in x
                          and f"instanceID({instance})" in x]
                streams = [x for x in proxy if "MessageStream" in x and f"instance({instance})" in x
                           and runtime in x]
                domains = [snapshots.get(phase, {}).get(pid) for phase in ("A", "B-first", "formal")]
                if (snapshots["initial"] or not all(domains) or len({tuple(x) for x in domains}) != 1
                        or domains[0][1:] != batch["domain"] or not starts or not streams):
                    raise ValueError("缺少按需启动、时钟域或 Runtime 连续性证据")
                anchor = instance, runtime, pid, domains[0][0]
                for signal in [*starts, binding[1], *streams]:
                    print(signal, file=evidence)
                print(f"job={job} driver_pid={row['driver_pid']} runtime_pid={pid} "
                      f"start_ticks={domains[0][0]} namespace_pid_time_uts_matched=True "
                      f"initial_children=[] samples=A,B-first,formal_end", file=evidence)
            if anchor is None or (instance, runtime, pid) != anchor[:3]:
                raise ValueError("出现 Runtime 或实例切换，或缺少 A 的身份锚点")
            row.update(process_start_ticks=anchor[3], runtime_path="on_demand")
            if row["group"] == "Profiling":
                p1 = points.get((row["driver_pid"], "p1", request), [])
                p2 = points.get((row["driver_pid"], "p2", request), [])
                lo = bisect.bisect_left(runtime_times, row["t0_ns"])
                hi = bisect.bisect_right(runtime_times, row["t1_ns"])
                matched = pairs[lo:hi]
                if len(p1) == 1:
                    row["p1_ns"] = p1[0]
                if len(p2) == 1:
                    row["p2_ns"] = p2[0]
                if len(matched) == 1:
                    _, row["p3_ns"], row["p4_ns"] = matched[0]
                if len(p1) != 1 or len(p2) != 1 or len(matched) != 1 or matched[0][0] != int(pid):
                    raise ValueError(f"探针数量或 PID 不一致 P1={len(p1)} P2={len(p2)} P3/P4={len(matched)}")
                stamps = [row[p + "_ns"] for p in POINTS]
                stages = [b - a for a, b in zip(stamps, stamps[1:])]
                if any(delta < 0 for delta in stages) or sum(stages) != stamps[-1] - stamps[0]:
                    raise ValueError("时间戳顺序或纳秒加和不符")
                row.update({f"m{i:02}_ms": delta / 1e6 for i, delta in enumerate(stages, 1)})
            row["status"] = "valid" if row["phase"] == "formal" else "setup"
        except ValueError as exc:
            row.update(status="invalid", reason=str(exc))
    if any(row["status"] != "setup" for row in rows if row["phase"] != "formal"):
        for row in rows:
            if row["status"] == "valid":
                row.update(status="invalid", reason="预热序列未完整通过校验")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-pid", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--log-dir", type=Path, default=Path("/tmp/yr_sessions/latest/logs"))
    parser.add_argument("--worker", choices=("Control", "Profiling"), help=argparse.SUPPRESS)
    parser.add_argument("--buffer", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--gate", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args)
        return
    log_dir = args.log_dir.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "evidence").mkdir(exist_ok=True)
    with (args.output / "results.csv").open("x", newline="") as destination, (
        args.output / "evidence/runtime-events.log"
    ).open("x") as evidence, tempfile.TemporaryDirectory(prefix="yr-latency-") as tmp, (
        tempfile.NamedTemporaryFile(prefix="yr-latency-", dir="/dev/shm")
    ) as buffer:
        directory = Path(tmp)
        buffer.file.truncate(RECORD.size * 4096)
        writer = csv.DictWriter(destination, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        control = collect(args, "Control", directory, buffer.name)
        print("Control 调用已结束", flush=True)
        try:
            profile, points, summary = perf_capture(args, directory, buffer.name)
        except Exception as exc:
            print(f"Profiling 停止：{type(exc).__name__}", file=evidence)
            time.sleep(32)
            writer.writerows(correlate(control, {}, [], log_dir, evidence))
            raise
        print("Profiling 调用已结束，等待服务日志落盘", flush=True)
        pairs = sorted((item for item in RECORD.iter_unpack(buffer.file.read()) if item[0]),
                       key=lambda item: item[1])
        print(summary, file=evidence)
        print(f"perf_events={sum(map(len, points.values()))} runtime_pairs={len(pairs)}", file=evidence)
        time.sleep(32)
        for group, batch, group_points, group_pairs in (
            ("Control", control, {}, []), ("Profiling", profile, points, pairs)
        ):
            batch_rows = correlate(batch, group_points, group_pairs, log_dir, evidence)
            writer.writerows(batch_rows)
            print(group, Counter((r["status"], r["reason"]) for r in batch_rows), flush=True)


if __name__ == "__main__":
    main()
