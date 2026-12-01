"""Archive complete diagnostic groups and summarize their observed overhead."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import shutil

from summarize_diagnostics import summarize

DIAGNOSTICS = {"G2": ("g2-formal", "basic"), "G3": ("function-system-formal", "function-system"),
               "G4": ("data-system-formal", "data-system"), "G5": ("completion-formal", "completion")}
CONTROLS = {"Control": "basic-control-formal", "G3-Control": "function-system-control-formal",
            "G5-Control": "completion-control-formal", "Python-Control": "protocol-control-formal"}


def archive(source, target):
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("perf.data", "events.txt", "ack", "control"))
    for csv_file in target.rglob("*.csv"):
        content = csv_file.read_bytes().replace(b"\r\n", b"\n")
        csv_file.write_bytes(content)
    events = source / "raw/events.txt"
    if not events.exists():
        return
    with (source / "verified.jsonl").open() as stream:
        rows = [json.loads(line) for line in stream]
    windows = {}
    for row in rows:
        for role in ("a", "b"):
            pid = row[role]["pid"]
            start, end = windows.get(pid, (row["t0_ns"], row["t1_ns"]))
            windows[pid] = min(start, row["t0_ns"]), max(end, row["t1_ns"])
    with events.open() as stream, (target / "raw/events.txt").open("w") as evidence:
        for line in stream:
            match = re.match(r"\s*(\d+)/\d+\s+(\d+)\.(\d+):", line)
            if not match or int(match[1]) not in windows:
                continue
            stamp = int(match[2]) * 10**9 + int(match[3].ljust(9, "0"))
            start, end = windows[int(match[1])]
            if start <= stamp <= end:
                print(line.rstrip(), file=evidence)


def means(summary):
    with summary.open() as stream:
        return {row["state"]: float(row["mean_ms"]) for row in csv.DictReader(stream)
                if row["round_id"] == "all"}


def publish(scratch, run):
    summaries = run / "summary"
    for group, (formal, profile) in DIAGNOSTICS.items():
        target = run / "diagnostic" / group
        source = scratch / formal
        if not (source / "five-breakdown.csv").is_file():
            raise RuntimeError(f"{group} has not passed verification")
        archive(source, target)
        preflight = scratch / ("g2-preflight" if group == "G2" else f"{profile}-preflight")
        archive(preflight, run / "preflight" / group)
        if group != "G2":
            name = {"G3": "runtime-preparation-breakdown", "G4": "m04-breakdown", "G5": "m05-breakdown"}[group]
            summarize(group, target / "verified.jsonl", summaries / f"{name}.csv")
    for group, folder in CONTROLS.items():
        source = scratch / folder
        if json.loads((source / "manifest.json").read_text())["status"] != "verified":
            raise RuntimeError(f"{group} has not passed verification")
        archive(source, run / "probe-overhead" / group)
    shutil.copyfile(run / "diagnostic/G2/five-breakdown.csv", summaries / "five-breakdown.csv")
    with (summaries / "probe-counts.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["group", "attached", "filtered_hits", "lost_events", "event_counts"])
        for group in DIAGNOSTICS:
            target = run / "diagnostic" / group
            inventory = json.loads((target / "probe-inventory.json").read_text())
            hits = Counter(re.findall(r"yr24_\d+:([a-z0-9_]+):", (target / "raw/events.txt").read_text()))
            writer.writerow([group, 4 + len(inventory.get("specialty", [])), sum(hits.values()), 0,
                             json.dumps(dict(hits), sort_keys=True)])
    with (summaries / "probe-overhead.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["group", "control", "state", "diagnostic_mean_ms", "control_mean_ms", "change_percent"])
        for group, control in {"G2": "Control", "G3": "G3-Control", "G4": "Control", "G5": "G5-Control"}.items():
            current = means(run / "diagnostic" / group / "samples/summary.csv")
            base = means(run / "probe-overhead" / control / "summary.csv")
            for state in ("cold", "hot"):
                writer.writerow([group, control, state, current[state], base[state],
                                 100 * (current[state] - base[state]) / base[state]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    publish(args.scratch, args.run)
