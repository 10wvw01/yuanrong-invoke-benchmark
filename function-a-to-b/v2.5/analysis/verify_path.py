"""Audit the repaired-runtime path gate from Go samples and perf events."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re


def audit(root, require_request=True):
    text = (root / "perf-decoded.log").read_text()
    if re.search(r"PERF_RECORD_LOST|\blost [1-9]\d*", text, re.I):
        raise ValueError("perf reported lost events")
    attrs = [
        line for line in (root / "perf-attributes.log").read_text().splitlines()
        if line.startswith("yr25_")
    ]
    if len(attrs) != 2 or any("use_clockid: 1, clockid: 4" not in line for line in attrs):
        raise ValueError("unexpected number of probes or perf clock")
    events = defaultdict(list)
    for match in re.finditer(
        r"^\s*(\d+)/(\d+)\s+(\d+)\.(\d{9}):\s+yr25_\w+:(p[12]): (.*)$", text, re.M
    ):
        pid, tid, sec, ns, name, args = match.groups()
        request = re.search(r'\brequest="([a-f0-9]{18})"', args)
        events[(int(pid), name)].append((int(sec) * 10**9 + int(ns), int(tid),
                                        request.group(1) if request else None))
    all_ids = set()
    seen_workers = set()
    rows = []
    for job in sorted(root.glob("job-*/samples.jsonl")):
        records = [json.loads(line) for line in job.read_text().splitlines()]
        if not records or records[0]["state"] != "cold":
            raise ValueError(f"missing cold job edge: {job}")
        pair = tuple(records[0]["data"][role]["PID"] for role in ("Worker", "Child"))
        if len(set(pair)) != 2 or seen_workers.intersection(pair):
            raise ValueError(f"repeated worker PID: {job}")
        seen_workers.update(pair)
        for sample in records:
            row = sample["data"]
            worker, child = row["Worker"], row["Child"]
            if (worker["PID"], child["PID"]) != pair:
                raise ValueError(f"instance changed during job {job.parent.name}")
            ids = {row["Ref1"], row["Ref2"], row["ChildCompletion"], sample["driver_completion"]}
            if len(ids) != 4 or all_ids.intersection(ids):
                raise ValueError(f"invalid or reused object ID in {job.parent.name}")
            all_ids.update(ids)
            request = row["ChildCompletion"][:18]
            native = []
            for name in ("p1", "p2"):
                matches = [
                    (clock, tid) for clock, tid, req in events[worker["PID"], name]
                    if row["T0"] < clock < row["P3"] and (req == request or not require_request)
                ]
                if len(matches) != 1:
                    raise ValueError(f"{job.parent.name} seq={sample['sequence']} {name}: {matches}")
                native.append(matches[0])
            points = [row["T0"], native[0][0], native[1][0], row["P3"], row["P4"], row["T1"]]
            stages = [end - start for start, end in zip(points, points[1:])]
            if min(stages) <= 0 or sum(stages) != row["T1"] - row["T0"]:
                raise ValueError(f"unclosed intervals for {request}: {points}")
            rows.append(dict(
                job=job.parent.name, state=sample["state"], index=sample["index"],
                a=worker, b=child, request=request, completion=row["ChildCompletion"],
                t0_ns=points[0], p1_ns=points[1], p2_ns=points[2], p3_ns=points[3],
                p4_ns=points[4], t1_ns=points[5], p1_tid=native[0][1], p2_tid=native[1][1],
                duration_ns=points[-1]-points[0],
                **{f"M{stage:02}_ns": value for stage, value in enumerate(stages, 1)},
            ))
    counts = Counter(row["state"] for row in rows)
    if len(seen_workers) != 20 or counts["cold"] != 10 or counts["hot"] != 10 or not 20 <= counts["warmup"] <= 50:
        raise ValueError(f"unexpected path gate counts: {counts}")
    warmup = re.search(r"GO_PATH_WARMUP count=(\d+) stable=(true|false)",
                       (root / "job-10.log").read_text())
    if warmup is None or int(warmup.group(1)) != counts["warmup"]:
        raise ValueError("warmup log and records disagree")
    (root / "audited-samples.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows))
    return dict(
        status="path-preflight-passed", formal_benchmark_samples=0, counts=counts,
        warmup_stable=warmup.group(2) == "true", worker_pids=len(seen_workers),
        native_events={name: sum(len(v) for (_, current), v in events.items() if current == name)
                       for name in ("p1", "p2")},
        linked_native_events=len(rows) * 2, native_request_match=require_request,
        clock="CLOCK_MONOTONIC_RAW", lost_events=0,
        clean_probes=(root / "remaining-probes.txt").is_file()
                     and not (root / "remaining-probes.txt").read_text(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--without-native-request", action="store_true")
    args = parser.parse_args()
    result = audit(args.directory, require_request=not args.without_native_request)
    print(json.dumps(result, indent=2))
