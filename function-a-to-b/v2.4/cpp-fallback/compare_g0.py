"""Compare the verified V2.4 G0 summary with the committed V2.3 G0 baseline."""

import argparse
import csv
import io
import json
import subprocess
from pathlib import Path

BASELINE = "bcef802cc16c1ba8bd53e04fca8088a7177f356c"
CSV_PATH = "artifacts/v2.3/20261201-v23-r1/summary/summary.csv"
METRICS = ("mean", "p50", "p95", "p99", "min", "max", "stddev")


def comparison(run):
    manifest = json.loads((run / "manifest.json").read_text())
    if manifest["run_kind"] != "formal-G0" or manifest["status"] != "verified":
        raise ValueError("Expected a verified G0 run")
    text = subprocess.check_output(["git", "show", f"{BASELINE}:{CSV_PATH}"], text=True)
    previous = {row["cold_or_hot"]: row for row in csv.DictReader(io.StringIO(text))
                if row["round_id"] == "all" and row["probe_group"] == "G0" and row["metric"] == "Total"}
    with (run / "summary.csv").open() as stream:
        current = {row["state"]: row for row in csv.DictReader(stream) if row["round_id"] == "all"}
    destination = run / "summary"
    destination.mkdir(exist_ok=True)
    with (destination / "language-comparison-g0.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["state", "metric", "v23_ms", "v24_ms", "delta_ms", "change_percent"])
        for state in ("cold", "hot"):
            for metric in METRICS:
                before = float(previous[state][f"{metric}_ms"])
                after = float(current[state][f"{metric}_ms"])
                writer.writerow([state, metric, before, after, after - before, 100 * (after - before) / before])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    comparison(parser.parse_args().run)
