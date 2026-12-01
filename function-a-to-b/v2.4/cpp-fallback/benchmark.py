"""Collect the V2.4 C++/Go benchmark and diagnostic workloads in isolated serial jobs."""

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import yr
from prepare_cluster import URN
from smoke import RESOURCES, business_a

HERE = Path(__file__).resolve().parent
LEGACY_SPEC = importlib.util.spec_from_file_location("v2_run", HERE.parent.parent / "v2/run.py")
legacy = importlib.util.module_from_spec(LEGACY_SPEC)
sys.path.insert(0, str(Path(LEGACY_SPEC.origin).parent))
try:
    LEGACY_SPEC.loader.exec_module(legacy)
finally:
    sys.path.pop(0)
CALL = re.compile(r"function_proxy\]([^| ]+)\|([^| ]+)\|send Call instance\(([^)]+)\) request to local\(([^)]*)\)")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def children(parent):
    result = {}
    for proc in Path("/proc").iterdir():
        if proc.name.isdecimal():
            try:
                fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
                if fields[0] != "Z" and int(fields[1]) == parent:
                    result[int(proc.name)] = int(fields[19])
            except (FileNotFoundError, ProcessLookupError):
                continue
    return result


def identify(pid):
    proc = Path(f"/proc/{pid}")
    return dict(pid=pid, exe=str((proc / "exe").resolve(strict=True)),
                instance_id=legacy.process_env(pid, "INSTANCE_ID"),
                runtime_id=legacy.process_env(pid, "YR_RUNTIME_ID"))


def settings(info):
    cluster = dict(part.split(":", 1) for part in info.read_text().strip().split(",") if part)
    ip = cluster["local_ip"]
    return yr.Config(local_mode=False, server_address=f"{ip}:{cluster['bus']}",
                     ds_address=f"{ip}:{cluster['ds-worker']}")


def verify_calls(proxy, offset, rows, b, output):
    calls = {}
    with proxy.open() as stream, output.open("w") as evidence:
        stream.seek(offset)
        deadline = time.monotonic() + 12
        while calls.keys() != rows.keys() and time.monotonic() < deadline:
            position = stream.tell()
            line = stream.readline()
            if not line.endswith("\n"):
                stream.seek(position)
                time.sleep(0.05)
                continue
            match = CALL.search(line)
            if match is None:
                continue
            trace, request, instance, runtime = match.groups()
            if trace not in rows:
                continue
            require(trace not in calls and instance == b["instance_id"] and runtime in ("", b["runtime_id"]),
                    f"unexpected B identity or duplicate request for {trace}")
            if not runtime:
                sdk_logs = proxy.parent.parent.glob(f"*-{b['runtime_id']}.log")
                sdk_match = [entry for path in sdk_logs for entry in path.read_text().splitlines()
                             if f"request id: {request}, trace id: {trace}" in entry
                             and f" {b['pid']} " in entry]
                require(len(sdk_match) == 1, f"expected SDK proof for empty Proxy runtime ID on {trace}")
                print(sdk_match[0].rstrip(), file=evidence)
            require(rows[trace]["completion"] == request + "00", f"completion mismatch for {trace}")
            print(line.rstrip(), file=evidence)
            calls[trace] = request
    require(calls.keys() == rows.keys(), f"missing Proxy calls: {set(rows) - set(calls)}")
    return calls


def run_job(args, folder, round_id, index, hot_count, seen):
    folder.mkdir()
    old = set(children(args.agent_pid))
    offset = args.proxy_log.stat().st_size
    rows = {}
    metadata = {"round": round_id, "job": index, "status": "failed"}
    client = yr.init(settings(args.master_info))
    try:
        worker = business_a.options(yr.InvokeOptions(**RESOURCES))
        a = yr.get(worker.invoke(None, None), timeout=60)
        metadata["A"] = a
        require(set(children(args.agent_pid)) - old == {a["pid"]}, "expected A alone before T0")

        def call(state, sample):
            trace = f"{client.job_id}-v24-{state}-{sample:04d}-b"
            row = yr.get(worker.invoke(URN, trace, args.python_protocol_control), timeout=85)
            row.update(state=state, round=round_id, job=index, sample=sample, trace_b=trace,
                       duration_ns=row["t1_ns"] - row["t0_ns"])
            require(row["a"] == a and row["validated"] and row["duration_ns"] > 0, f"failed sample {trace}")
            ids = {row[key] for key in ("input_id", "output_id", "completion")}
            require(len(ids) == 3 and not seen & ids, f"duplicate object identity {trace}")
            seen.update(ids)
            rows[trace] = row
            with (folder / "samples.jsonl").open("a") as stream:
                print(json.dumps(row), file=stream)
            return row

        cold = call("cold", index)
        processes = children(args.agent_pid)
        new = set(processes) - old - {a["pid"]}
        require(len(new) == 1, "cold sample did not create exactly one B")
        pid = new.pop()
        b = identify(pid)
        require(all(b.values()), "unexpected or missing B identity")
        maps = Path(f"/proc/{pid}/maps").read_text()
        if args.python_protocol_control:
            require("fnruntime" in maps and "libv24_go.so" not in maps, "unexpected Python B mappings")
        else:
            require(Path(b["exe"]) == args.cpp_runtime, "unexpected C++ B executable")
            require(all(name in maps for name in ("libv24_go.so", "libv24_worker.so", "libyr-api.so")),
                    "C++ and Go libraries missing from B")
        require(processes[pid] >= cold["before_boot_ns"] * os.sysconf("SC_CLK_TCK") // 10**9,
                "B predates cold invocation")
        identities = {a["instance_id"], a["runtime_id"], b["instance_id"], b["runtime_id"]}
        require(len(identities) == 4 and not seen & identities, "worker identity reused across cold jobs")
        seen.update(identities)
        metadata["B"] = b
        metadata["B_start_ticks"] = processes[pid]
        (folder / "worker-maps.txt").write_text("\n".join(
            sorted({line.split()[-1] for line in maps.splitlines() if "libv24_" in line or "libyr-api.so" in line or "fnruntime" in line})
        ) + "\n")
        if hot_count:
            warm = []
            for sample in range(1, 51):
                warm.append(call("warmup", sample)["duration_ns"])
                if len(warm) >= 20 and legacy.stable(warm):
                    break
            metadata.update(warmup_count=len(warm), warmup_stable=legacy.stable(warm))
            for sample in range(1, hot_count + 1):
                call("hot", sample)
        require(set(children(args.agent_pid)) - old == {a["pid"], pid}, "instance set changed")
        calls = verify_calls(args.proxy_log, offset, rows, b, folder / "proxy-calls.txt")
        for trace, row in rows.items():
            row.update(request_b=calls[trace], b=b)
        metadata["status"] = "verified"
    finally:
        try:
            yr.finalize()
            deadline = time.monotonic() + 15
            while (set(children(args.agent_pid)) - old) and time.monotonic() < deadline:
                time.sleep(0.1)
            metadata["remaining"] = sorted(set(children(args.agent_pid)) - old)
        finally:
            save(folder / "identity.json", metadata)
    require(not metadata["remaining"], "runtime children remained after job finalization")
    return list(rows.values())


def summarize(path, rounds):
    fields = ["round_id", "state", "sample_count", "min_ms", "mean_ms", "p50_ms",
              "p95_ms", "p99_ms", "max_ms", "stddev_ms"]
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        for key, rows in [*rounds.items(), ("all", [row for values in rounds.values() for row in values])]:
            for state in ("cold", "hot"):
                values = sorted(row["duration_ns"] / 10**6 for row in rows if row["state"] == state)
                at = statistics.quantiles(values, n=100, method="inclusive")
                writer.writerow([key, state, len(values), min(values), statistics.mean(values),
                                 at[49], at[94], at[98], max(values), statistics.stdev(values)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("output", "master-info", "proxy-log", "cpp-runtime"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument("--agent-pid", type=int, required=True)
    parser.add_argument("--python-protocol-control", action="store_true")
    group_mode = parser.add_mutually_exclusive_group()
    group_mode.add_argument("--preflight", action="store_true")
    group_mode.add_argument("--overhead-recheck", action="store_true")
    parser.add_argument("--profile", choices=("benchmark", "basic", "function-system", "data-system", "completion", "control"), default="benchmark")
    args = parser.parse_args()
    args.cpp_runtime = args.cpp_runtime.resolve(strict=True)
    args.output.mkdir(parents=True)
    file = args.output / "manifest.json"
    hot_samples = 10 if args.preflight else (1000 if args.profile == "benchmark" else 100)
    group = {"benchmark": "G0", "basic": "G2", "function-system": "G3",
             "data-system": "G4", "completion": "G5", "control": "Control"}[args.profile]
    mode = "path-preflight" if args.preflight else ("overhead-recheck" if args.overhead_recheck else "formal")
    manifest = dict(experiment_version="V2.4", experiment_variant="python-a-cpp-runtime-go-b",
                    run_kind=f"{mode}-{group}",
                    status="capturing", runtime_b="openYuanrong C++ Runtime 0.10.0 / Go 1.24.1 c-shared",
                    code_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                    runtime_sha256=hashlib.file_digest(args.cpp_runtime.open("rb"), "sha256").hexdigest(),
                    parent_version="V2.3", baseline_code_commit="67886ba", baseline_result_commit="bcef802",
                    baseline_run="artifacts/v2.3/20261201-v23-r1/", protocol="MessagePack ASCII and reference IDs",
                    loop_iterations=20000, expected_loop_total=200010000, clock_domain="CLOCK_MONOTONIC_RAW",
                    rounds=[], resources=RESOURCES)
    if args.python_protocol_control:
        manifest.update(experiment_variant="python-a-python-b-ascii-reference-control",
                        runtime_b="openYuanrong Python Runtime 0.10.0",
                        protocol="MessagePack ASCII and input reference IDs; Python nested ObjectRef completion")
        manifest.pop("runtime_sha256")
    save(file, manifest)
    seen = set()
    results = {}
    try:
        for round_id in range(1, (1 if args.preflight or args.overhead_recheck else 3) + 1):
            folder = args.output / f"round-{round_id:02d}"
            folder.mkdir()
            results[round_id] = []
            for index in range(1, 11):
                hot = hot_samples if index == 10 else 0
                results[round_id].extend(run_job(args, folder / f"job-{index:02d}", round_id, index, hot, seen))
            with (folder / "verified-samples.jsonl").open("w") as stream:
                for row in results[round_id]:
                    print(json.dumps(row), file=stream)
            manifest["rounds"].append(dict(round_id=round_id, cold=10, hot=hot_samples))
            save(file, manifest)
        summarize(args.output / "summary.csv", results)
        manifest["status"] = "verified"
    except Exception as exc:
        manifest.update(status="failed", error=str(exc))
        raise
    finally:
        save(file, manifest)


if __name__ == "__main__":
    main()
