"""串行运行 V2，并通过独立证据验证进程生命周期。"""

import argparse
import csv
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import select
import statistics
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone

import cloudpickle
import workload

from workload import LOG_ENV, RESOURCES, function_a, options, require, yr

cloudpickle.register_pickle_by_value(workload)


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def append_csv(path, row):
    with path.open("a", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row))
        if stream.tell() == 0:
            writer.writeheader()
        writer.writerow(row)


def start_ticks(pid):
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])


def process_start(ticks):
    boot = next(int(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                if line.startswith("btime "))
    return datetime.fromtimestamp(boot + ticks / os.sysconf("SC_CLK_TCK"), timezone.utc).isoformat()


def children(pid):
    result = set()
    for entry in Path(f"/proc/{pid}/task").iterdir():
        try:
            result.update(map(int, (entry / "children").read_text().split()))
        except FileNotFoundError:
            continue
    return result


def process_env(pid, key):
    prefix = key.encode() + b"="
    return next((value[len(prefix):].decode() for value in
                 Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
                 if value.startswith(prefix)), None)


def stable(warmup):
    """最后两组中位数差不超过 5%，最近十次均在总体中位数的 0.5–2 倍。"""
    recent = warmup[-10:]
    left, right = statistics.median(recent[:5]), statistics.median(recent[5:])
    center = statistics.median(recent)
    return abs(right - left) <= 0.05 * left and all(center / 2 <= x <= center * 2 for x in recent)


@contextmanager
def record_driver_stderr(path):
    with path.open("xb") as stream:
        original = os.dup(2)
        try:
            os.dup2(stream.fileno(), 2)
            yield
        finally:
            os.dup2(original, 2)
            os.close(original)


def virtualization():
    command = ["systemd-detect-virt"]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    return result.stdout.strip() or "unknown"


def environment():
    installed = {name: importlib.metadata.version(name) for name in
                 ("openyuanrong", "openyuanrong-datasystem", "openyuanrong-functionsystem",
                  "openyuanrong-runtime")}
    library = Path(yr.__file__).parent / "libdatasystem.so"
    with library.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    dscli = Path(sys.executable).with_name("dscli")
    build = subprocess.check_output([dscli, "--version"], text=True).strip()
    return dict(python=sys.version.split()[0], packages=installed,
                ds_library=str(library), ds_sha256=digest, dscli_build=build,
                kernel=os.uname().release, os=Path("/etc/os-release").read_text(),
                cpu=next(line.split(":", 1)[1].strip() for line in
                         Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")),
                visible_cpus=os.cpu_count(),
                memory=[line for line in Path("/proc/meminfo").read_text().splitlines()
                        if line.startswith(("MemTotal:", "MemAvailable:"))],
                virtualization=virtualization(), resources=RESOURCES,
                log_dir=os.environ[LOG_ENV],
                git_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip())


def log_offsets(directory):
    return {path: path.stat().st_size for path in directory.iterdir() if path.is_file() and path.name.startswith(("ds_client", "kv_metrics"))}


def changes(directory, offsets):
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.name.startswith(("ds_client", "kv_metrics")):
            with path.open(errors="replace") as stream:
                stream.seek(min(offsets.get(path, 0), path.stat().st_size))
                yield path.name, stream.read()


def runtime_logs(log_dir, job):
    for path in sorted(log_dir.glob(f"{job}-runtime-*.log*")):
        yield path, path.read_text(errors="replace")


@contextmanager
def native_probes(folder, pid, enabled):
    if not enabled:
        yield {}
        return
    import yr.fnruntime

    script = Path(__file__).resolve().parents[2] / "latency-breakdown/instrumentation/perf_uprobes.sh"
    group = f"yr_lb_{os.getpid()}"
    for name in ("perf.control", "perf.ack"):
        os.mkfifo(folder / name, 0o600)
    control = os.open(folder / "perf.control", os.O_RDWR)
    ack = os.open(folder / "perf.ack", os.O_RDWR)
    events = {}
    try:
        with (folder / "perf-record.log").open("w") as stream:
            argv = ["sudo", "-n", str(script), "record", str(folder), group, yr.fnruntime.__file__, str(pid)]
            with subprocess.Popen(argv, stdout=stream, stderr=subprocess.STDOUT) as process:
                try:
                    os.write(control, b"enable\n")
                    require(select.select([ack], [], [], 8)[0] and b"ack" in os.read(ack, 128),
                            "perf 未确认探针启用")
                    yield events
                finally:
                    os.write(control, b"stop\n")
                    try:
                        process.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        process.terminate()
                        raise
                require(process.returncode == 0, "perf 采集失败")
        attrs = subprocess.check_output(["sudo", "-n", str(script), "attributes", str(folder), group], text=True)
        (folder / "perf-attributes.log").write_text(attrs)
        probes = [line for line in attrs.splitlines() if line.startswith(group + ":")]
        require(len(probes) == 2 and all("use_clockid: 1, clockid: 4" in line for line in probes),
                "P1/P2 未确认使用 CLOCK_MONOTONIC_RAW")
        decoded = subprocess.check_output(["sudo", "-n", str(script), "decode", str(folder), group], text=True)
        (folder / "perf-decoded.log").write_text(decoded)
        for match in re.finditer(r'(\d+)/(\d+)\s+(\d+)\.(\d+):\s+\w+:(p[12]):.*req="([^"]*)"',
                                 decoded):
            proc, _, sec, ns, point, request = match.groups()
            if int(proc) == pid:
                events.setdefault((request, point), []).append(
                    int(sec) * 10**9 + int(ns.ljust(9, "0")))
    finally:
        os.close(control)
        os.close(ack)
        for name in ("perf.control", "perf.ack"):
            (folder / name).unlink()


def agent_evidence(log_dir, folder, index, identities):
    agent = []
    for path in (log_dir / "function_system").glob("*-function_agent.log*"):
        agent.extend(path.read_text(errors="replace").splitlines())
    evidence = []
    for role in ("A", "B"):
        runtime = identities[role]
        binding = [line for line in agent if "StartInstanceResponse" in line
                   and f"runtime({runtime['runtime_id']})" in line
                   and f"pid({runtime['pid']}) containerID()" in line]
        starts = [line for line in agent if "StartInstanceWithoutPrestart" in line
                  and f"runtimeID({runtime['runtime_id']})" in line]
        require(len(binding) == len(starts) == 1, f"{role} 缺少独立进程启动证据")
        request = re.search(r"\]([0-9a-f]+)\|received start instance response",
                            binding[0])[1]
        resources = [line for line in agent if f"]{request}|Read " in line]
        require(any("Read cpu limit: 400.000000" in x for x in resources)
                and any("Read memory limit: 256.000000" in x for x in resources),
                f"{role} 缺少 Agent 资源记录")
        evidence.extend([*starts, *binding, *resources])
    (folder / "logs" / f"agent-{index:02}.log").write_text("\n".join(evidence) + "\n")


def sample(client, group, round_id, sample_id, mode, diagnostic):
    trace = f"{client.job_id}-{mode}-{sample_id:04d}"
    log_dir = os.environ[LOG_ENV]
    control = (round_id, sample_id, mode, trace + "-b", log_dir, diagnostic)
    target = function_a.options(options("A", trace + "-a", log_dir))
    (output,), row = yr.get(target.invoke(control), timeout=180)
    require(output.id == row["output_id"], "Driver 接收的 ref2 与采样记录不一致")
    path = {"cold": "cold/results.csv", "warmup": "warmup.csv", "hot": "results.csv"}[mode]
    if mode == "warmup" and sample_id > 20:
        path = "warmup-extra.csv"
    row["trace_a"] = trace + "-a"
    append_csv(group / path, row)
    require(row["validated"] and row["duration_ns"] > 0 and
            (row["input_bytes"], row["output_bytes"]) == (10240, 20480), "数据或时钟校验失败")
    return row


def check_process(pid, role, agent, log_dir):
    require(pid in children(agent), f"{role} 不是 Agent 子进程")
    require(process_env(pid, "YR_V2_ROLE") == role, f"{role} Runtime 角色错误")
    require(process_env(pid, LOG_ENV) == log_dir, f"{role} 未继承日志目录")
    for ns in ("pid", "time", "uts"):
        require(os.readlink(f"/proc/{pid}/ns/{ns}") == os.readlink(f"/proc/self/ns/{ns}"),
                f"{role} 的 {ns} 命名空间与 Driver 不同")
    return start_ticks(pid)


def job(args, folder, round_id, index, seen, diagnostic=False, full=False, diagnostic_warmup=0):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cold").mkdir(exist_ok=True)
    (folder / "logs").mkdir(exist_ok=True)
    log_dir = os.environ[LOG_ENV]
    marks = str(folder / "runtime-events.jsonl") if diagnostic else ""
    previous = children(args.agent_pid)
    offsets = log_offsets(Path(log_dir))
    out = dict(started=now(), cold_sample=index, before=sorted(previous), status="failed")
    rows = []
    known = {}
    client = None
    try:
        client = yr.init(yr.Config(local_mode=False))
        out["job_id"] = client.job_id
        prepare = function_a.options(options("A", client.job_id + "-prepare", log_dir))
        a = yr.get(prepare.invoke(), timeout=90)
        a_pid = a["pid"]
        known[a_pid] = start_ticks(a_pid)
        check_process(a_pid, "A", args.agent_pid, log_dir)
        before = children(args.agent_pid)
        out["after_a"] = sorted(before)
        out["A"] = dict(a, process_start_ticks=known[a_pid],
                        process_start_utc=process_start(known[a_pid]))
        require(before - previous == {a_pid}, "A 就绪时发现额外 Runtime")
        with native_probes(folder, a_pid, diagnostic and args.native_probes) as probes:
            cold = sample(client, folder, round_id, index, "cold", marks)
            rows.append(cold)
            if diagnostic:
                for number in range(1, diagnostic_warmup + 1):
                    rows.append(sample(client, folder, round_id, number, "warmup", marks))
                rows.append(sample(client, folder, round_id, 1, "hot", marks))
        after = children(args.agent_pid)
        require(len(after - before) == 1, "冷态调用未产生唯一新 B Runtime")
        b_pid = next(iter(after - before))
        known[b_pid] = start_ticks(b_pid)
        ticks = check_process(b_pid, "B", args.agent_pid, log_dir)
        require(b_pid != a_pid and ticks >= cold["before_boot_ns"] *
                os.sysconf("SC_CLK_TCK") // 10**9, "B 在冷态调用前已启动")
        runtime_id = process_env(b_pid, "YR_RUNTIME_ID")
        instance_id = process_env(b_pid, "INSTANCE_ID")
        out["B"] = dict(pid=b_pid, instance_id=instance_id, runtime_id=runtime_id,
                        process_start_ticks=ticks, process_start_utc=process_start(ticks),
                        inherited_log_dir=process_env(b_pid, LOG_ENV))
        if diagnostic:
            for role, pid in (("Driver", os.getpid()), ("A", a_pid), ("B", b_pid)):
                paths = {line.split()[-1] for line in Path(f"/proc/{pid}/maps").read_text().splitlines()
                         if any(x in line for x in ("fnruntime.", "datasystem-log.so"))}
                out.setdefault("loaded_clients", {})[role] = sorted(paths)
        for role in ("A", "B"):
            runtime = out[role]
            for key in ("pid", "instance_id", "runtime_id"):
                require(runtime[key] and runtime[key] not in seen[key],
                        f"{role} 的 {key} 为空或发生复用")
                seen[key].add(runtime[key])
        if full:
            warm = []
            for number in range(1, 51):
                row = sample(client, folder, round_id, number, "warmup", marks)
                rows.append(row)
                warm.append(row["duration_ns"])
                if number >= 20 and stable(warm):
                    break
            out["warmup_stable"] = stable(warm)
            require(out["warmup_stable"], "50 次预热内未满足稳定门槛")
            for number in range(1, 1001):
                rows.append(sample(client, folder, round_id, number, "hot", marks))
        require(children(args.agent_pid) - previous == {a_pid, b_pid}, "Runtime 集合发生变化")
        ids = {row[key] for row in rows for key in ("input_id", "output_id")}
        require(len(ids) == 2 * len(rows) and not (ids & seen["object_id"]), "数据对象 ID 重复")
        seen["object_id"].update(ids)
        out["status"] = "workload-passed"
    except Exception:
        out["error"] = traceback.format_exc()
        raise
    finally:
        try:
            if client:
                yr.finalize()
                deadline = time.monotonic() + 15
                while (children(args.agent_pid) - previous) and time.monotonic() < deadline:
                    time.sleep(0.1)
                out["remaining_new_children"] = sorted(children(args.agent_pid) - previous)
                logs = tuple({path.name: (path, value)
                              for directory in (args.log_dir, Path(log_dir))
                              for path, value in runtime_logs(directory, client.job_id)}.values())
                for path, _ in logs:
                    shutil.copyfile(path, folder / "logs" / path.name)
                for path in args.log_dir.glob("runtime-*.out"):
                    if any(path.name == runtime.get("runtime_id", "") + ".out"
                           for runtime in (out.get("A", {}), out.get("B", {}))):
                        shutil.copyfile(path, folder / "logs" / path.name)
                if out["status"] == "workload-passed":
                    require(not out["remaining_new_children"], "finalize 后仍有新 Runtime")
                    index_by_trace = {}
                    for path, content in logs:
                        for match in re.finditer(r"\]\s*(\d+),[^\n]+?\]"
                                                 + re.escape(client.job_id) +
                                                 r",(runtime-[^\]]+)\]func name: function_([ab]),"
                                                 r"[^\n]*?trace id: (\S+)", content):
                            pid, runtime_id, role, trace = match.groups()
                            index_by_trace.setdefault((role, trace), []).append((int(pid), runtime_id))
                    for row in rows:
                        for role in ("A", "B"):
                            runtime = out[role]
                            require(index_by_trace.get((role.lower(), row["trace_" + role.lower()]))
                                    == [(runtime["pid"], runtime["runtime_id"])],
                                    f"原生日志未确认 {role} 的唯一执行身份")
                    agent_evidence(args.log_dir, folder, index, out)
                    out["status"] = "verified"
        except Exception:
            out["status"] = "failed"
            out["cleanup_error"] = traceback.format_exc()
            raise
        finally:
            ds = dict(changes(Path(log_dir), offsets))
            (folder / "logs" / f"datasystem-{index:02}.json").write_text(json.dumps(ds))
            out["ds_clients_logged"] = {role: any(
                f"ds_client_{out[role]['pid']}." in name and
                f"The client log config is: log_dir: {log_dir}," in content
                for name, content in ds.items()) for role in ("A", "B") if role in out}
            out["ds_clients_logged"]["Driver"] = any(
                f"ds_client_{os.getpid()}." in name and
                f"The client log config is: log_dir: {log_dir}," in content for name, content in ds.items())
            out["ds_metrics_written"] = bool(ds.get("kv_metrics.log"))
            out["counts"] = {mode: sum(row["mode"] == mode for row in rows)
                             for mode in ("cold", "warmup", "hot")}
            out["validated"] = sum(row["validated"] for row in rows)
            out["ended"] = now()
            dump(folder / f"runtime-evidence-{index:02}.json", out)
    return out, rows, probes


def breakdown(folder, rows, probes):
    by_id = {event["input_id"]: event for event in map(json.loads,
             (folder / "runtime-events.jsonl").read_text().splitlines())}
    native_logs = "\n".join(path.read_text(errors="replace") for path in
                              (folder / "logs").glob("job-*-runtime-*.log*"))
    complete = True
    for row in rows:
        event = by_id[row["input_id"]]
        require(event["output_id"] == row["output_id"], "诊断引用关联失败")
        t0, t1 = row["t0_ns"], row["t1_ns"]
        p3, p4 = event["p3_ns"], event["p4_ns"]
        times = [t0, p3, *(event[f"b{i}_ns"] for i in range(1, 7)), p4, t1]
        require(times == sorted(times), "诊断时间戳顺序错误")
        get, append, put = (event[f"b{i + 1}_ns"] - event[f"b{i}_ns"] for i in (1, 3, 5))
        matches = re.findall(r"func name: function_b,[^\n]*?request id: (\S+), trace id: "
                             + re.escape(row["trace_b"]) + r"$", native_logs, re.MULTILINE)
        request = matches[0] if len(matches) == 1 else ""
        p1 = probes.get((request, "p1"), [])
        p2 = probes.get((request, "p2"), [])
        resolved = len(p1) == len(p2) == 1
        groups = ["", "", "", p4 - p3, t1 - p4]
        error = ""
        if resolved:
            points = [t0, p1[0], p2[0], p3, p4, t1]
            groups = [end - start for start, end in zip(points, points[1:])]
            error = t1 - t0 - sum(groups)
            require(min(groups) >= 0 and error == 0, "五段时延闭合或顺序校验失败")
        complete &= resolved
        append_csv(folder / "timing-breakdown.csv", dict(
            mode=row["mode"], input_id=row["input_id"], output_id=row["output_id"],
            t0_ns=t0, p1_ns=p1[0] if resolved else "", p2_ns=p2[0] if resolved else "",
            p3_ns=p3, p4_ns=p4, t1_ns=t1,
            **{f"m{i:02}_ns": delta for i, delta in enumerate(groups, 1)},
            get_ns=get, append_ns=append, put_ns=put,
            other_b_ns=p4 - p3 - get - append - put,
            closure_error_ns=error, missing_reason="" if resolved else "P1/P2 native probes unavailable"))
    return complete


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-pid", type=int, required=True)
    parser.add_argument("--log-dir", type=Path, default=Path("/tmp/yr_sessions/latest/logs"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--diagnostic-only", action="store_true")
    parser.add_argument("--native-probes", action="store_true",
                        help="使用当前用户已获授权的 V1 tracefs/perf 探针")
    parser.add_argument("--diagnostic-jobs", type=int, default=1)
    parser.add_argument("--diagnostic-warmup", type=int, default=0)
    args = parser.parse_args()
    if not 1 <= args.diagnostic_jobs <= 30 or not 0 <= args.diagnostic_warmup <= 50:
        parser.error("诊断作业数范围 1–30，预热次数范围 0–50")
    if not args.diagnostic_only and (args.diagnostic_jobs != 1 or args.diagnostic_warmup):
        parser.error("附加诊断仅能与 --diagnostic-only 一起使用")
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    metadata = environment()
    manifest = dict(run_id=args.output.name, environment=metadata, started=now(),
                    rounds=[], status="blocked")
    seen = {key: set() for key in ("pid", "instance_id", "runtime_id", "object_id")}
    try:
        require(metadata["python"].startswith("3.11."), "需要 Python 3.11")
        require(all(v == "0.10.0" for v in metadata["packages"].values()), "需要 YuanRong 0.10.0")
        require(os.geteuid() != 0, "实验禁止以 root 运行")
        folder = args.output / "diagnostic"
        folder.mkdir()
        driver_log = folder / "driver-stderr.log"
        with record_driver_stderr(driver_log):
            evidence, rows, probes = job(args, folder, 0, 1, seen, diagnostic=True,
                                         diagnostic_warmup=args.diagnostic_warmup)
        timing_complete = breakdown(folder, rows, probes)
        manifest["diagnostic"] = evidence
        native_output = "\n".join(path.read_text(errors="replace") for path in
                                  (folder / "logs").glob("*.out"))
        ds_metrics = Path(metadata["log_dir"]) / "kv_metrics.log"
        failures = []
        if (not all(evidence["ds_clients_logged"].values()) or
                evidence["A"]["log_dir"] != metadata["log_dir"] or
                any(event["log_dir"] != metadata["log_dir"] for event in map(
                    json.loads, (folder / "runtime-events.jsonl").read_text().splitlines())) or
                not ds_metrics.is_file() or not evidence["ds_metrics_written"] or "Could not open /kv_metrics.log" in
                (native_output + driver_log.read_text(errors="replace"))):
            failures.append("DataSystem 客户端日志或指标路径未通过")
        if not timing_complete:
            failures.append("P1/P2 尚未通过预检")
        manifest["gate_failures"] = failures
        if args.diagnostic_only:
            if args.native_probes:
                require(not failures, "；".join(failures))
            batch = [evidence]
            if args.diagnostic_jobs > 1:
                for index in range(2, args.diagnostic_jobs + 1):
                    subdir = folder / f"repeat-{index:02d}"
                    subdir.mkdir()
                    with record_driver_stderr(subdir / "driver-stderr.log"):
                        data, captures, points = job(args, subdir, index, 1, seen, diagnostic=True,
                                                     diagnostic_warmup=args.diagnostic_warmup)
                    complete = breakdown(subdir, captures, points)
                    require(complete and data["ds_clients_logged"]["A"] and
                            data["ds_clients_logged"]["B"], f"重复诊断 {index} 核验失败")
                    batch.append(data)
            manifest["diagnostic_jobs"] = batch
            manifest["status"] = "diagnostic-complete" if timing_complete else "diagnostic-workload-only"
            return
        require(not failures, "；".join(failures))
        for round_id in range(1, 4):
            group = args.output / f"round-{round_id}"
            group.mkdir()
            current = dict(run_id=manifest["run_id"], round_id=round_id,
                           environment=metadata, started=now(), status="failed")
            try:
                for index in range(1, 11):
                    job(args, group, round_id, index, seen, full=index == 10)
                current["status"] = "complete"
            finally:
                jobs = [json.loads(path.read_text()) for path in
                        sorted(group.glob("runtime-evidence-*.json"))]
                current["counts"] = {kind: sum(j["counts"][kind] for j in jobs) for kind in
                                     ("cold", "warmup", "hot")}
                current["abnormal_jobs"] = sum(j["status"] != "verified" for j in jobs)
                current["validated"] = sum(j["validated"] for j in jobs)
                count = sum(current["counts"].values())
                current["validation_rate"] = current["validated"] / count if count else None
                current["ended"] = now()
                current["retained_pair"] = {role: jobs[-1][role] for role in ("A", "B")
                                            if jobs and role in jobs[-1]}
                dump(group / "runtime-evidence.json", jobs)
                dump(group / "manifest.json", current)
                manifest["rounds"].append(current)
        manifest["status"] = "complete"
    except Exception:
        manifest["error"] = traceback.format_exc()
        raise
    finally:
        manifest["ended"] = now()
        dump(args.output / "manifest.json", manifest)


if __name__ == "__main__":
    main()
