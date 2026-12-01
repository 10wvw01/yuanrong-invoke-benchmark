"""Summarize an independent overhead control pair."""

import argparse
import json
from pathlib import Path
import re
from statistics import fmean

from summarize import GROUPS, csv_out, read_jsonl


def group_rows(folder, probe, hot_count):
    raw = [row for p in sorted(folder.glob("job-*/samples.jsonl")) for row in read_jsonl(p)]
    expected = {"cold": 10, "hot": hot_count}
    pairs = None
    if probe:
        if (folder / "remaining-probes.txt").read_text():
            raise ValueError("recheck did not clean its probes")
        text = (folder / "perf-decoded.log").read_text()
        if re.search(r"PERF_RECORD_LOST|\blost [1-9]\d*", text, re.I):
            raise ValueError("recheck lost events")
        attr = [line for line in (folder / "perf-attributes.log").read_text().splitlines()
                if line.startswith("yr25_")]
        if not attr or any("use_clockid: 1, clockid: 4" not in line for line in attr):
            raise ValueError("unexpected recheck clock")
        pairs = {}
        for pid, sec, frac, name, request in re.findall(
            r'^\s*(\d+)/\d+\s+(\d+)\.(\d{9}):\s+yr25_\w+:(p[12]): .*?request="([a-f0-9]{18})"',
            text, re.M
        ):
            key = (int(pid), request)
            record = pairs.setdefault(key, {})
            if name in record:
                raise ValueError(f"duplicate recheck {name} for {key}")
            record[name] = int(sec)*10**9 + int(frac)
    result = {}
    for state, want in expected.items():
        rows = [row["data"] for row in raw if row["state"] == state]
        if len(rows) != want:
            raise ValueError(f"unexpected recheck counts: {folder} {state}")
        if pairs is not None:
            for row in rows:
                stamp = pairs[(row["Worker"]["PID"], row["ChildCompletion"][:-2])]
                if not row["T0"] < stamp["p1"] < stamp["p2"] < row["P3"] < row["P4"] < row["T1"]:
                    raise ValueError("recheck sample does not close")
        result[state] = (want, fmean((row["T1"]-row["T0"])/1e6 for row in rows))
    return result


def main(root, out, verify):
    verification = json.loads(verify.read_text())
    requirements = verification["overhead_recheck_required"]
    hot_count = 1000 if all(r["count"] == 50 for r in verification["warmup"]) else 100
    selected = {row["probe_group"] for row in requirements}
    rows = []
    for group in (g for g in GROUPS if g in selected):
        control = {"G2": "Control", "G3": "Control-G3", "G4": "Control", "G5": "Control-G5"}[group]
        observed = group_rows(root / group / group, True, hot_count)
        plain = group_rows(root / group / control, False, hot_count)
        for state in ("cold", "hot"):
            if not any((x["probe_group"], x["cold_or_hot"]) == (group, state) for x in requirements):
                continue
            n, mean = observed[state]
            control_n, control_mean = plain[state]
            rows.append(dict(probe_group=group, cold_or_hot=state, control_group=control,
                             control_n=control_n, diag_n=n, control_mean_ms=control_mean, diag_mean_ms=mean,
                             overhead_percent=(mean/control_mean-1)*100))
    if rows:
        csv_out(out, list(rows[0]), rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("csv", type=Path)
    parser.add_argument("verification", type=Path)
    args = parser.parse_args()
    main(args.raw, args.csv, args.verification)
