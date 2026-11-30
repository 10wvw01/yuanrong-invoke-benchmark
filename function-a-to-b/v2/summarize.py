"""为通过预检并完成的 V2 运行生成统计表和诊断柱状图。"""

import argparse
import csv
import json
import math
import statistics
from pathlib import Path


def read(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def write(path, rows):
    with path.open("x", newline="") as stream:
        fields = list(dict.fromkeys(key for row in rows for key in row))
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def measure(rows, mode):
    values = sorted(int(row["duration_ns"]) / 1e6 for row in rows)
    mean = statistics.mean(values)
    deviation = statistics.stdev(values)
    result = dict(count=len(values), min_ms=values[0], mean_ms=mean,
                  max_ms=values[-1], stddev_ms=deviation)
    if mode == "cold":
        result["median_ms"] = statistics.median(values)
    if mode == "hot":
        for p in (50, 90, 95, 99):
            result[f"p{p}_ms"] = values[math.ceil(len(values) * p / 100) - 1]
        result["cv"] = deviation / mean
    return result


def stages(diagnostic, destination):
    paths = [diagnostic / "timing-breakdown.csv",
             *sorted(diagnostic.glob("repeat-*/timing-breakdown.csv"))]
    rows = [row for path in paths for row in read(path)]
    write(destination / "diagnostic-samples.csv",
          [row for row in rows if row["mode"] in ("cold", "hot")])
    result = []
    for mode in ("cold", "hot"):
        samples = [row for row in rows if row["mode"] == mode]
        keys = [f"m{i:02}" for i in range(1, 6)]
        means = [statistics.mean(int(row[f"{key}_ns"]) for row in samples) for key in keys]
        for stage, value in zip(keys, means):
            result.append(dict(mode=mode, stage=stage, mean_ms=value / 1e6,
                               share_percent=100 * value / sum(means), samples=len(samples)))
        for key in ("get", "append", "put", "other_b"):
            value = statistics.mean(int(row[f"{key}_ns"]) for row in samples)
            result.append(dict(mode=mode, stage=key, mean_ms=value / 1e6,
                               share_percent=100 * value / means[3], samples=len(samples)))
    write(destination / "breakdown-summary.csv", result)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, sharey=True, figsize=(9, 4))
    for axis, mode in zip(axes, ("cold", "hot")):
        selected = [row for row in result if row["mode"] == mode and row["stage"].startswith("m")]
        bars = axis.bar([row["stage"].upper() for row in selected],
                        [row["share_percent"] for row in selected])
        axis.bar_label(bars, fmt="%.1f%%")
        axis.set(title=mode.capitalize(), ylim=(0, 110))
    axes[0].set_ylabel("Share of T0–T1 (%)")
    fig.tight_layout()
    fig.savefig(destination / "latency-breakdown.png", dpi=150)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--diagnostic", type=Path, help="附加诊断的 diagnostic 目录")
    args = parser.parse_args()
    root = args.run
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest["status"] != "complete":
        raise SystemExit("正式实验未完成，无法生成正式统计。")
    destination = root / "summary"
    destination.mkdir()
    summary, cold_rows = [], []
    all_modes = {mode: [] for mode in ("cold", "warmup", "hot")}
    for round_id in range(1, 4):
        group = root / f"round-{round_id}"
        for mode, filename, count in (("cold", "cold/results.csv", 10),
                                      ("warmup", "warmup.csv", 20), ("hot", "results.csv", 1000)):
            rows = read(group / filename)
            if len(rows) != count or any(row["validated"] != "True" for row in rows):
                raise ValueError(f"{round_id} {mode} 样本数或校验结果错误")
            all_modes[mode].extend(rows)
            summary.append(dict(round_id=round_id, mode=mode, **measure(rows, mode)))
            if mode == "cold":
                cold_rows.extend(rows)
    for mode, rows in all_modes.items():
        summary.append(dict(round_id="all", mode=mode, **measure(rows, mode)))
    hot = [row for row in summary if row["mode"] == "hot"]
    means = [row["mean_ms"] for row in hot[:3]]
    spread = (max(means) - min(means)) / hot[-1]["mean_ms"]
    comparison = [dict(round_id=row["round_id"], **{key: row[key] for key in
                       ("mean_ms", "p50_ms", "p95_ms", "p99_ms")}) for row in hot]
    comparison[-1].update(relative_mean_spread=spread, warning=spread > 0.05)
    write(destination / "summary.csv", summary)
    write(destination / "comparison.csv", comparison)
    write(destination / "cold-samples.csv", cold_rows)
    stages(args.diagnostic or root / "diagnostic", destination)


if __name__ == "__main__":
    main()
