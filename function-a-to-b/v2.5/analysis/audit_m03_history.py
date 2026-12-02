#!/usr/bin/env python3
"""Recompute historical M03 values directly from the archived sample populations."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean


def read(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def history(root):
    balanced = root / "20261201-v25-balanced/summary/audited-samples.jsonl"
    sequence = root / "20261201-v25-sequence/audited-edges.jsonl"
    evidence = defaultdict(list)
    for row in read(balanced):
        if row["state"] != "hot":
            continue
        stage = row["intervals_ns"]
        if row["probe_group"] == "G2":
            evidence["G2 M02 P1 to P2"].append(stage["M02"])
            evidence["G2 M03 P2 to P3"].append(stage["M03"])
        if row["probe_group"] == "G3":
            assert stage["D_DISPATCH"] + stage["D_CALLBACK"] == stage["M03"]
            evidence["G3 H08 P2 to native PLT callback"].append(stage["D_DISPATCH"])
            evidence["G3 H09 native PLT callback to P3"].append(stage["D_CALLBACK"])
            evidence["G3 M03 P2 to P3"].append(stage["M03"])
    for row in read(sequence):
        if row["state"] != "hot":
            continue
        bounds = row["bounds_ns"]
        p2, invoke = bounds["SEQ_INVOKE"]
        call, callback = bounds["SEQ_CALL"]
        evidence["Supplement P2 to Proxy Invoke log"].append(invoke-p2)
        evidence["Supplement Proxy Invoke log to Call log"].append(call-invoke)
        evidence["Supplement Proxy Call log to native PLT callback"].append(callback-call)
    return {name: dict(samples=len(values), mean_us=mean(values)/1000) for name,values in evidence.items()}


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("artifacts_v25",type=Path)
    args=cli.parse_args()
    print(json.dumps(history(args.artifacts_v25),indent=2))
