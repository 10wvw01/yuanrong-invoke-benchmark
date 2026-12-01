"""Audit and summarize the three-round repaired POSIX benchmark."""

import argparse
from collections import defaultdict
import csv
import io
import json
import math
import re
from pathlib import Path
import statistics
import subprocess

GROUPS = ["G0", "G2", "Control", "G3", "Control-G3", "G4", "G5", "Control-G5"]
PARENT = "bcef802cc16c1ba8bd53e04fca8088a7177f356c"
BASELINE = "artifacts/v2.3/20261201-v23-r1/summary"
MS = 1_000_000

METRICS = {
    "Total": "A→B 端到端",
    "M01": "异步函数调用请求构建",
    "M02": "函数实例调度与选择",
    "M03": "实例间调用与 Runtime 执行准备",
    "M04": "无状态函数执行",
    "M05": "调用结果发布与同步获取",
    "S_PRE_INIT": "原生提交至 Go 原生初始化入口",
    "S_BOOT_EST": "B 进程启动至 Go 原生初始化入口（10ms 量化）",
    "S_INIT": "Go CInit 原生初始化",
    "S_AFTER_INIT": "原生初始化返回至原生调用分发",
    "D_DISPATCH": "原生分发至 Go 执行回调",
    "D_CALLBACK": "Go 执行回调至 B 业务入口",
    "B_ARGUMENT": "B 引用参数读取",
    "B_GET": "Go GET 10KB",
    "B_CHECK": "输入 ASCII 校验",
    "B_LOOP": "循环累加 20,000 次",
    "B_APPEND": "追加 10KB 的字符 B",
    "B_PUT": "Go PUT 20KB",
    "DS_GET": "原生 CGetMultiCommon 10KB",
    "PRE_A_PUT_NATIVE": "A 原生 CPutCommon 10KB（计时外）",
    "DS_PUT": "原生 CPutCommon 20KB",
    "R_PRE_PUBLISH": "B 返回边界至 completion 原生发布入口",
    "R_PUBLISH": "B 发布带嵌套引用的 completion",
    "R_AFTER_PUBLISH": "B 发布结束至 A 原生 Get 返回",
    "R_CGO_COPY": "A 原生 Get 返回至 Go SDK Get 返回",
    "R_DECODE": "Go completion 帧和 JSON 解码",
    "R_REF_RESTORE": "A 获取 ref2 引用",
    "R_GET_FULL": "A 原生同步 Get completion（含等待）",
}
SPLITS = {
    "cold-start-breakdown.csv": ["S_PRE_INIT", "S_BOOT_EST", "S_INIT", "S_AFTER_INIT"],
    "runtime-preparation-breakdown.csv": ["D_DISPATCH", "D_CALLBACK"],
    "m03-breakdown.csv": ["D_DISPATCH", "D_CALLBACK"],
    "m04-breakdown.csv": ["B_ARGUMENT", "B_GET", "B_CHECK", "B_LOOP", "B_APPEND", "B_PUT"],
    "put-breakdown.csv": ["DS_GET", "DS_PUT"],
    "m05-breakdown.csv": ["R_PRE_PUBLISH", "R_PUBLISH", "R_AFTER_PUBLISH", "R_CGO_COPY",
                          "R_DECODE", "R_REF_RESTORE", "R_GET_FULL"],
    "pre-breakdown.csv": ["PRE_A_PUT_NATIVE"],
}
STATS = ["min_ms", "mean_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms", "stddev_ms"]
HEADER = ["round_id", "cold_or_hot", "probe_group", "metric", "status", "sample_count", *STATS,
          "experiment_version"]


def csv_out(path, fieldnames, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def calculate(sample):
    ordered = sorted(n / MS for n in sample)

    def percentile(frac):
        index = (len(ordered) - 1) * frac
        lo = math.floor(index)
        hi = math.ceil(index)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (index - lo)

    return dict(zip(STATS, (ordered[0], statistics.fmean(ordered), percentile(.5),
                           percentile(.95), percentile(.99), ordered[-1],
                           statistics.stdev(ordered) if len(ordered) > 1 else None)))


def intervals(row, group):
    data = row["data"]
    t0, p3, p4, t1 = (data[k] for k in ("T0", "P3", "P4", "T1"))
    result = {"Total": t1 - t0}
    edges = row.get("native")
    if edges is None:
        return result
    p1, p2 = (edges[k] for k in ("p1", "p2"))
    bounds = (t0, p1, p2, p3, p4, t1)
    stage = [b - a for a, b in zip(bounds, bounds[1:])]
    if min(stage) <= 0 or sum(stage) != t1 - t0:
        raise ValueError("five-stage closure failed")
    result.update({f"M{i:02}": value for i, value in enumerate(stage, 1)})
    if group == "G3":
        result.update(D_DISPATCH=edges["callback"]-p2, D_CALLBACK=p3-edges["callback"])
        if row["state"] == "cold":
            result.update(S_PRE_INIT=edges["init"]-p1, S_INIT=edges["init_end"]-edges["init"],
                          S_AFTER_INIT=p2-edges["init_end"])
            boot = t0 + row["b_start_ticks"] * 10**9 // row["clock_hz"] - data["BeforeBoot"]
            result["S_BOOT_EST"] = edges["init"] - boot
    if group == "G4":
        marks = [p3, *data["BusinessMarks"], p4]
        result.update(dict(zip(SPLITS["m04-breakdown.csv"], (b-a for a, b in zip(marks, marks[1:])))))
        result.update(DS_GET=edges["get_end"]-edges["get"], DS_PUT=edges["put_end"]-edges["put"])
    if group == "G5":
        result.update(
            R_PRE_PUBLISH=edges["put_completion"]-p4,
            R_PUBLISH=edges["put_completion_end"]-edges["put_completion"],
            R_AFTER_PUBLISH=edges["get_completion_end"]-edges["put_completion_end"],
            R_CGO_COPY=data["GetReturn"]-edges["get_completion_end"],
            R_DECODE=data["RefRestore"]-data["GetReturn"],
            R_REF_RESTORE=t1-data["RefRestore"],
            R_GET_FULL=edges["get_completion_end"]-edges["get_completion"],
        )
    if min(result.values()) < 0:
        raise ValueError(f"inverted diagnostics: {row['driver_completion']} ({group}) {result}")
    return result


def baseline_csv(name):
    source = subprocess.check_output(["git", "show", f"{PARENT}:{BASELINE}/{name}"], text=True)
    return list(csv.DictReader(io.StringIO(source)))


def a_put_intervals(path):
    """Pair CPutCommon entry and return on a single native thread."""
    starts = {}
    intervals = {}
    for line in path.read_text().splitlines():
        event = re.match(r'^\s*(\d+)/(\d+)\s+(\d+)\.(\d{9}):\s+yr25_\w+:(put|put_end): (.*)$', line)
        if event is None:
            continue
        pid, tid, seconds, nanos, variant, args = event.groups()
        thread = (pid, tid)
        timestamp = int(seconds) * 10**9 + int(nanos)
        if variant == "put":
            object_id = re.search(r'\bobject="([^"]+)"', args)
            if object_id is None or thread in starts:
                raise ValueError(f"invalid CPutCommon entry in {path}: {line}")
            starts[thread] = (object_id.group(1), timestamp)
        else:
            object_id, before = starts.pop(thread)
            if timestamp <= before:
                raise ValueError(f"negative CPutCommon interval in {path}")
            if object_id in intervals:
                raise ValueError(f"duplicate CPutCommon call for {object_id}")
            intervals[object_id] = (before, timestamp)
    if starts:
        raise ValueError(f"unterminated CPutCommon calls in {path}")
    return intervals


def aggregate(run):
    completed = read_jsonl(run / "completed.jsonl")
    balanced = bool(completed and completed[0].get("warmup"))
    if balanced and any(row.get("warmup") != 50 for row in completed):
        raise ValueError("invalid fixed warmup plan")
    expected = [(n, group, 10, 1000 if balanced or group == "G0" else 100)
                for n in range(1, 4) for group in (GROUPS if n % 2 else reversed(GROUPS))]
    if [tuple(row[k] for k in ("round", "group", "cold", "hot")) for row in completed] != expected:
        raise ValueError("formal sample matrix or group order is incomplete")
    values = defaultdict(list)
    identities = set()
    objects = set()
    capture_rows = []
    warmup = []
    samples = []
    for rnd, group, cold, hot in expected:
        folder = run / f"round-{rnd}" / group
        if (folder / "audited-samples.jsonl").exists():
            rows = read_jsonl(folder / "audited-samples.jsonl")
            capture_rows.append(dict(round_id=rnd, probe_group=group,
                                     **json.loads((folder / "capture.json").read_text())))
        else:
            rows = [row for file in sorted(folder.glob("job-*/samples.jsonl")) for row in read_jsonl(file)]
        a_put = a_put_intervals(folder / "perf-decoded.log") if group == "G4" else {}
        for row in rows:
            data = row["data"]
            if row["state"] == "cold":
                for role in ("Worker", "Child"):
                    identity = data[role]
                    key = tuple(identity[k] for k in ("PID", "InstanceID", "RuntimeID"))
                    if key in identities:
                        raise ValueError(f"reused cold identity {key}")
                    identities.add(key)
            for obj in [data["Ref1"], data["Ref2"], data["ChildCompletion"], row["driver_completion"]]:
                if obj in objects:
                    raise ValueError(f"globally reused object {obj}")
                objects.add(obj)
        for state, count in (("cold", cold), ("hot", hot)):
            state_rows = [row for row in rows if row["state"] == state]
            if len(state_rows) != count:
                raise ValueError(f"sample count differs in {folder}/{state}")
            for row in state_rows:
                metrics = intervals(row, group)
                if group == "G4":
                    before, after = a_put[row["data"]["Ref1"]]
                    if after >= row["data"]["T0"]:
                        raise ValueError("A PUT does not precede T0")
                    metrics["PRE_A_PUT_NATIVE"] = after-before
                samples.append(dict(round_id=rnd, probe_group=group, **row, intervals_ns=metrics))
                for metric, value in metrics.items():
                    values[rnd, state, group, metric].append(value)
                    values["all", state, group, metric].append(value)
        log = (folder / "job-10.log").read_text()
        warmup.append(dict(round_id=rnd, probe_group=group,
                           count=sum(row["state"] == "warmup" for row in rows),
                           stable="stable=true" in log))
    if balanced and any(row["count"] != 50 or not row["stable"] for row in warmup):
        raise ValueError("unstable or incomplete fixed warmup")
    stats = [
        dict(round_id=rnd, cold_or_hot=state, probe_group=group, metric=metric,
             status="ESTIMATE" if metric == "S_BOOT_EST" else "MEASURED", sample_count=len(sample),
             **calculate(sample), experiment_version="V2.5")
        for (rnd, state, group, metric), sample in values.items()
    ]
    return stats, samples, capture_rows, warmup


def write(run, destination):
    stats, samples, captures, warmup = aggregate(run)
    destination.mkdir(parents=True, exist_ok=True)
    all_stats = {(r["cold_or_hot"], r["probe_group"], r["metric"]): r
                 for r in stats if r["round_id"] == "all"}
    csv_out(destination / "summary.csv", HEADER, [r for r in stats if r["metric"] == "Total"])
    csv_out(destination / "five-breakdown.csv", HEADER, [
        r for r in stats if r["probe_group"] == "G2" and r["metric"] in {"Total", *(f"M{i:02}" for i in range(1, 6))}
    ])
    for name, metrics in SPLITS.items():
        rows = [r for r in stats if r["metric"] in metrics]
        if name == "pre-breakdown.csv":
            rows.extend(
                dict(round_id="all", cold_or_hot=state, probe_group="G2", metric=metric,
                     status="NOT_MEASURED", sample_count=0, experiment_version="V2.5")
                for state in ("cold", "hot") for metric in ("Driver至A业务入口", "生成10KB")
            )
        csv_out(destination / name, HEADER, rows)
    (destination / "audited-samples.jsonl").write_text("".join(json.dumps(r) + "\n" for r in samples))
    comparison = []
    for name, groups, metrics in (("summary.csv", {"G0", "G2"}, {"Total"}),
                                   ("five-breakdown.csv", {"G2"}, {f"M{i:02}" for i in range(1, 6)})):
        for old in baseline_csv(name):
            group, state, metric = (old[key] for key in ("probe_group", "cold_or_hot", "metric"))
            if old["round_id"] != "all" or group not in groups or metric not in metrics:
                continue
            new = all_stats[state, group, metric]
            base, result = float(old["mean_ms"]), new["mean_ms"]
            comparison.append(dict(state=state, group=group, metric=metric,
                                   v23_mean_ms=base, v25_mean_ms=result,
                                   delta_ms=result-base, change_percent=(result/base-1)*100,
                                   v23_n=old["sample_count"], v25_n=new["sample_count"]))
    csv_out(destination / "language-comparison.csv", list(comparison[0]), comparison)
    matrix = {(r["round_id"], r["cold_or_hot"], r["probe_group"]): r for r in stats if r["metric"] == "Total"}
    overhead = []
    for rnd in (1, 2, 3, "all"):
        for state in ("cold", "hot"):
            for group, ctrl in (("G2", "Control"), ("G3", "Control-G3"), ("G4", "Control"),
                                ("G5", "Control-G5")):
                test, control = matrix[rnd, state, group], matrix[rnd, state, ctrl]
                overhead.append(dict(probe_group=group, cold_or_hot=state, round_id=rnd, control_group=ctrl,
                                     control_n=control["sample_count"], diag_n=test["sample_count"],
                                     control_mean_ms=control["mean_ms"], diag_mean_ms=test["mean_ms"],
                                     overhead_percent=(test["mean_ms"]/control["mean_ms"]-1)*100))
    csv_out(destination / "probe-overhead.csv", list(overhead[0]), overhead)
    counts = [dict(round_id=r["round_id"], group=r["probe_group"], event=event, hits=hits,
                   linked=r["linked"], physical_probes=r["physical_probes"], lost=r["lost_events"],
                   cleanup=r["probes_clean"]) for r in captures for event, hits in r["hits"].items()]
    csv_out(destination / "probe-counts.csv", list(counts[0]), counts)
    csv_out(destination / "probe-inventory.csv", ["group", "event"], [
        dict(group=group, event=event)
        for group, event in sorted({(r["probe_group"], event) for r in captures for event in r["hits"]})
    ])
    verification = dict(
        patched_runtime=True, five_stage_closure=True, formal_samples=len(samples),
        benchmark={"cold": all_stats["cold", "G0", "Total"]["sample_count"],
                   "hot": all_stats["hot", "G0", "Total"]["sample_count"]},
        warmup=warmup, perf_no_lost_events=all(r["lost_events"] == 0 for r in captures),
        probe_cleanup=all(r["probes_clean"] for r in captures),
        overhead_recheck_required=[
            r for r in overhead if r["round_id"]=="all" and r["overhead_percent"]>5
        ],
    )
    (destination / "verification.json").write_text(json.dumps(verification, indent=2) + "\n")
    print(json.dumps(verification, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("summary", type=Path)
    args = parser.parse_args()
    write(args.raw, args.summary)
