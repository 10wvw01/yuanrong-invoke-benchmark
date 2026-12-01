"""Summarize measured diagnostic intervals without joining separate sample groups."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import statistics


def find(points, key, lower, upper):
    hits = [mark["ns"] for mark in points.get(key, []) if lower <= mark["ns"] <= upper]
    return hits[0] if len(hits) == 1 else None


def intervals(profile, row):
    t0, p1, p2, p3, p4, t1 = row["points_ns"]
    points = row.get("specialty", {})
    if profile == "G3":
        received = find(points, "cpp_recv", p2, p3)
        handler = find(points, "cpp_dispatch", p2, p3)
        executor = find(points, "cpp_exec", p2, p3)
        lookup = find(points, "cpp_lookup", p2, p3)
        boundaries = [
            ("P2_to_cpp_receive", p2, received),
            ("cpp_receive_to_call_handler", received, handler),
            ("cpp_call_handler_to_executor", handler, executor),
            ("cpp_executor_to_function_lookup", executor, lookup),
            ("cpp_lookup_to_P3", lookup, p3),
            ("P2_to_P3", p2, p3),
        ]
        if row["state"] == "cold":
            init = find(points, "cpp_init", t0, p2)
            boundaries.extend((("P1_to_cpp_init_entry", p1, init), ("cpp_init_entry_to_P2", init, p2)))
        return boundaries
    if profile == "G4":
        return [(label, find(points, f"{label}_start", p3, p4), find(points, f"{label}_end", p3, p4))
                for label in ("get", "go", "loop", "put")]
    if profile == "G5":
        return_call = find(points, "b_return_call", p4, t1)
        result = find(points, "b_result", p4, t1)
        response = find(points, "a_result", p4, t1)
        wait_end = find(points, "wait_end", p4, t1)
        get_end = find(points, "get_end", p4, t1)
        return [
            ("P4_to_B_return_call", p4, return_call),
            ("B_return_call_to_B_result", return_call, result),
            ("B_result_to_A_result_handler", result, response),
            ("A_result_handler_to_A_wait_end", response, wait_end),
            ("A_wait_end_to_A_get_end", wait_end, get_end),
            ("A_get_end_to_T1", get_end, t1),
            ("P4_to_T1", p4, t1),
        ]
    raise ValueError(profile)


def summarize(profile, input_file, output):
    values = defaultdict(list)
    totals = defaultdict(int)
    with input_file.open() as stream:
        for line in stream:
            row = json.loads(line)
            state = row["state"]
            if state == "warmup":
                continue
            totals[state] += 1
            for label, start, end in intervals(profile, row):
                key = (state, label)
                values[key]
                if start is not None and end is not None and end > start:
                    values[key].append((end - start) / 1e6)
    with output.open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["state", "interval", "matched", "total", "mean_ms", "p50_ms", "min_ms", "max_ms"])
        for (state, label), times in values.items():
            stats = [statistics.mean(times), statistics.median(times), min(times), max(times)] if times else [""] * 4
            writer.writerow([state, label, len(times), totals[state], *stats])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("G3", "G4", "G5"))
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    summarize(args.profile, args.input, args.output)
