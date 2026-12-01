"""Capture and verify T0–P1–P2–P3–P4–T1 for the C++ Runtime variant."""

import argparse
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import select
import statistics
import subprocess
import sys

import specialty


EVENT = re.compile(r"\s*(\d+)/(\d+)\s+(\d+)\.(\d+):\s*yr24_\d+:([a-z0-9_]+):(?:\s*(.*))?")


def ensure(condition, message):
    if not condition:
        raise RuntimeError(message)


def capture(args, offset, digest, raw):
    for name in ("control", "ack"):
        os.mkfifo(raw / name, 0o600)
    control = os.open(raw / "control", os.O_RDWR)
    ack = os.open(raw / "ack", os.O_RDWR)
    script = Path(__file__).with_name("record.sh")
    group = f"yr24_{os.getpid()}"
    try:
        with (raw / "record.log").open("w") as stream:
            recorder = subprocess.Popen(["sudo", "-n", str(script), str(args.sdk), str(args.worker),
                                         digest, hex(offset), str(raw), group, str(raw / "extras.tsv")],
                                        stdout=stream, stderr=subprocess.STDOUT)
            try:
                os.write(control, b"enable\n")
                ensure(select.select([ack], [], [], 12)[0] and b"ack" in os.read(ack, 128),
                       "perf enable failed; see record.log")
                command = [sys.executable, str(script.with_name("benchmark.py")), "--profile", args.profile,
                           "--output", str(args.output / "samples"), *args.benchmark_args]
                if args.preflight:
                    command.append("--preflight")
                with (raw / "capture.log").open("w") as log:
                    subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
            finally:
                os.write(control, b"stop\n")
                ensure(recorder.wait(timeout=30) == 0, "perf recorder failed")
    finally:
        os.close(control)
        os.close(ack)
        for name in ("control", "ack"):
            (raw / name).unlink()
    events = subprocess.check_output(["sudo", "-n", "cat", "/sys/kernel/tracing/uprobe_events"], text=True)
    ensure(f"{group}/" not in events, "capture probes remain registered")


def symbol_offset(worker):
    symbols = subprocess.check_output(["nm", "-D", "--defined-only", str(worker)], text=True)
    hits = [int(line.split()[0], 16) for line in symbols.splitlines()
            if line.split()[-1].startswith("_Z9FunctionB")]
    ensure(len(hits) == 1, "expected one FunctionB ELF symbol")
    headers = subprocess.check_output(["objdump", "-h", str(worker)], text=True)
    match = re.search(r"^\s*\d+\s+\.text\s+([0-9a-f]+)\s+([0-9a-f]+)\s+[0-9a-f]+\s+([0-9a-f]+)",
                      headers, re.MULTILINE)
    size, base, offset = [int(field, 16) for field in match.groups()]
    ensure(base <= hits[0] < base + size, "FunctionB symbol is outside ELF text")
    return hits[0] - base + offset


def decode(raw, count):
    binary = raw / "perf.data"
    base = ["sudo", "-n", "perf"]
    attrs = subprocess.check_output([*base, "evlist", "-v", "-i", str(binary)], text=True)
    (raw / "attributes.txt").write_text(attrs)
    fields = [line for line in attrs.splitlines() if line.startswith("yr24_")]
    ensure(len(fields) == count and all("use_clockid: 1, clockid: 4" in line for line in fields),
           "perf clock or event configuration mismatch")
    decoded = subprocess.check_output([*base, "script", "--ns", "--show-lost-events", "-i", str(binary),
                                       "-F", "trace:pid,tid,time,event,trace"], text=True, errors="replace")
    (raw / "events.txt").write_text(decoded)
    ensure(not re.search(r"PERF_RECORD_LOST|LOST \d+|lost \d+ events", decoded, re.I), "perf lost events")
    by_pid = defaultdict(list)
    for line in decoded.splitlines():
        match = EVENT.match(line)
        if match:
            pid, tid, seconds, fraction, name, data = match.groups()
            stamp = int(seconds) * 10**9 + int(fraction.ljust(9, "0"))
            request = re.search(r'req="([^"]*)"', data or "")
            by_pid[int(pid)].append((stamp, name, request[1] if request else None, int(tid)))
    return by_pid


def reconcile(output, events, marks):
    collected = defaultdict(list)
    with (output / "verified.jsonl").open("w") as audited:
        for file in sorted((output / "samples").glob("round-*/verified-samples.jsonl")):
            for line in file.read_text().splitlines():
                row = json.loads(line)
                t0, t1 = row["t0_ns"], row["t1_ns"]
                req = row["request_b"]

                def find(name, role):
                    matches = [stamp for stamp, event, request, _ in events[row[role]["pid"]]
                               if event == name and t0 <= stamp <= t1 and (role == "b" or request == req)]
                    ensure(len(matches) == 1, f"{req} {name} expected one event, got {matches}")
                    return matches[0]

                points = [t0, find("p1", "a"), find("p2", "a"), find("p3", "b"), find("p4", "b"), t1]
                spans = [right - left for left, right in zip(points, points[1:])]
                ensure(min(spans) > 0 and sum(spans) == row["duration_ns"], f"{req} invalid closure")
                if marks:
                    details = defaultdict(list)
                    for role in ("a", "b"):
                        for stamp, name, request, tid in events[row[role]["pid"]]:
                            if name in marks and t0 <= stamp <= t1 and (request is None or request == req):
                                if marks[name] == role:
                                    details[name].append(dict(ns=stamp, tid=tid))
                    row["specialty"] = details
                row["points_ns"] = points
                row["stages_ns"] = spans
                print(json.dumps(row), file=audited)
                if row["state"] in ("cold", "hot"):
                    collected[(row["round"], row["state"])].append(spans)
                    collected[("all", row["state"])].append(spans)

    with (output / "five-breakdown.csv").open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["round", "state", "stage", "samples", "mean_ms"])
        for (round_id, state), spans in collected.items():
            for index, stage in enumerate(zip(*spans), 1):
                writer.writerow([round_id, state, f"M{index:02}", len(stage), statistics.mean(stage) / 1e6])


def main():
    argv = sys.argv[1:]
    divider = argv.index("--")
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("sdk", "worker", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--profile", choices=("basic", "function-system", "data-system", "completion"),
                        default="basic")
    parser.add_argument("--cpp-library", type=Path)
    parser.add_argument("--go-library", type=Path)
    args = parser.parse_args(argv[:divider])
    args.benchmark_args = argv[divider + 1:]
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    raw = args.output / "raw"
    raw.mkdir()
    offset = symbol_offset(args.worker)
    with args.worker.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    args.sdk_spec = json.loads((Path(__file__).resolve().parents[2] / "v2.1/probes/spec.json").read_text())
    extra = specialty.probes(args)
    with (raw / "extras.tsv").open("w") as stream:
        for probe in extra:
            print(*(probe[key] for key in ("kind", "name", "path", "sha256", "offset", "fields")),
                  sep="\t", file=stream)
    (args.output / "probe-inventory.json").write_text(json.dumps({
        "sdk": str(args.sdk), "worker": str(args.worker), "worker_sha256": digest,
        "p1": "A Python native SubmitTask", "p2": "A Python native InvokeAsync boundary",
        "p3": "C++ FunctionB entry", "p4": "C++ FunctionB return", "cpp_file_offset": hex(offset), "specialty": extra,
    }, indent=2) + "\n")
    capture(args, offset, digest, raw)
    marks = {probe["name"]: "a" if Path(probe["path"]) == args.sdk.resolve() else "b"
             for probe in extra}
    reconcile(args.output, decode(raw, 4 + len(extra)), marks)


if __name__ == "__main__":
    main()
