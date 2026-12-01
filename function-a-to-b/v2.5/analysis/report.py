"""Render V2.5 reports using the fixed V2.3 v0.4 stylesheet and section anchors."""

import argparse
import csv
from html import escape
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree

from summarize import METRICS, SPLITS, baseline_csv, csv_out

REPO = "https://github.com/10wvw01/yuanrong-invoke-benchmark"
TEMPLATE_COMMIT = "e737018c29876d4fbdf044ad5c79c954fba4cc13"
STATE = {"cold": "冷态", "hot": "热态"}
PALETTE = {"cold": "#cc7938", "hot": "#477fc5"}
LANES = ["Driver", "Worker A", "Function Proxy", "Local Scheduler",
         "Function Agent", "Runtime Manager", "Worker B", "Data System"]
SECTIONS = [
    ("environment", "01 · 实验环境与测量口径"),
    ("design", "02 · 实验设计与完整调用路径"),
    ("sequence", "03 · 完整时序图"),
    ("charts", "04 · M01～M05 整体与阶段 Top5"),
    ("summary", "实验总结"),
    ("appendix", "附录 · 代码与打点"),
]
STAGE_ITEMS = {
    "M01": ("G2", ("M01",)),
    "M02": ("G3", ("S_PRE_INIT", "S_INIT", "S_AFTER_INIT")),
    "M03": ("G3", ("D_DISPATCH", "D_CALLBACK")),
    "M04": ("G4", tuple(SPLITS["m04-breakdown.csv"])),
    "M05": ("G5", tuple(m for m in SPLITS["m05-breakdown.csv"] if m != "R_GET_FULL")),
}
EDGE_COLUMNS = ["edge_id", "cold_or_hot", "stage", "sender", "receiver", "operation", "metric",
                "mean_ms", "p50_ms", "p95_ms", "p99_ms", "sample_count", "probe_group",
                "measurement_status", "evidence", "experiment_version"]


def table(headers, rows):
    cells = lambda tag, row: "<tr>" + "".join(f"<{tag}>{value}</{tag}>" for value in row) + "</tr>"
    return ('<div class="tablewrap"><table><thead>' + cells("th", headers)
            + "</thead><tbody>" + "".join(cells("td", row) for row in rows) + "</tbody></table></div>")


def read_csv(path):
    with path.open(encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def git_file(commit, path):
    return subprocess.check_output(["git", "show", f"{commit}:{path}"], text=True)


def kpi(label, value, detail):
    return f'<div class="kpi"><span>{label}</span><strong>{value}</strong><small>{detail}</small></div>'


def bars(state, heading, rows, maximum):
    return '<div class="chart"><h3>' + heading + "</h3>" + "".join(
        '<div class="baritem"><b>' + escape(label) + "</b>"
        + "".join(
            f'<div class="barrow focus"><span class="barlabel">{version}</span><div class="track">'
            f'<div class="bar {state}" style="width:{value/maximum*100:.5f}%"></div></div>'
            f'<span class="value">{value:.6f} ms</span></div>'
            for version, value in values
        )
        + "</div>" for label, values in rows
    ) + "</div>"


def new_edges(state, stats):
    entries = [
        ("计时外", "Driver", "Worker A", "异步 Invoke A、同步 Get A completion", "", ""),
        ("计时外", "Worker A", "Worker A", "生成 10KB 随机 ASCII", "", ""),
        ("计时外", "Worker A", "Data System", "A PUT 10KB 原生调用，取得 ref1", "G4", "PRE_A_PUT_NATIVE"),
        ("M01", "Worker A", "Worker A", "T0 至原生任务提交入口 P1", "G2", "M01"),
    ]
    if state == "cold":
        entries.extend([
            ("M02", "Worker A", "Function Proxy", "按需创建 B 实例", "", ""),
            ("M02", "Function Proxy", "Local Scheduler", "本地资源选择", "", ""),
            ("M02", "Function Proxy", "Function Agent", "部署 B 的请求", "", ""),
            ("M02", "Function Agent", "Runtime Manager", "启动 Go Worker B", "", ""),
            ("M02", "Runtime Manager", "Worker B", "创建进程并加载 Go POSIX 插件", "", ""),
            ("M02", "Worker B", "Worker B", "Go 原生 CInit 入口至返回", "G3", "S_INIT"),
        ])
    else:
        entries.append(("M02", "Worker A", "Worker A", "复用同一 B 实例", "G2", "M02"))
    entries.extend([
        ("M03", "Worker A", "Function Proxy", "原生分发调用 P2", "", ""),
        ("M03", "Function Proxy", "Worker B", "转发 Call，Go Runtime 接收", "", ""),
        ("M03", "Worker A", "Worker B", "P2 经 Proxy 到 Go 执行回调的合计", "G3", "D_DISPATCH"),
        ("M03", "Worker B", "Worker B", "Go 执行回调至 B 业务入口 P3", "G3", "D_CALLBACK"),
        ("M04", "Worker B", "Data System", "GET 10KB", "G4", "B_GET"),
        ("M04", "Worker B", "Worker B", "校验 ASCII", "G4", "B_CHECK"),
        ("M04", "Worker B", "Worker B", "累加 20,000 次", "G4", "B_LOOP"),
        ("M04", "Worker B", "Worker B", "追加 10KB 字符 B", "G4", "B_APPEND"),
        ("M04", "Worker B", "Data System", "PUT 20KB，取得 ref2", "G4", "B_PUT"),
        ("M05", "Worker B", "Data System", "发布包含 ref2 管理关系的独立 completion", "G5", "R_PUBLISH"),
        ("M05", "Worker B", "Function Proxy", "发送 CallResult", "", ""),
        ("M05", "Function Proxy", "Worker A", "回传结果就绪通知", "", ""),
        ("M05", "Worker A", "Data System", "同步 Get completion（含等待）", "G5", "R_GET_FULL"),
        ("M05", "Worker A", "Worker A", "Go 帧及 JSON 解码", "G5", "R_DECODE"),
        ("M05", "Worker A", "Data System", "恢复 ref2 引用，至 T1", "G5", "R_REF_RESTORE"),
        ("计时外", "Worker A", "Data System", "校验原对象及输出，移交 ref2 至 Driver", "", ""),
    ])
    rows = []
    for i, (stage, sender, receiver, operation, group, metric) in enumerate(entries, 1):
        row = stats.get((state, group, metric), {})
        rows.append(dict(edge_id=f"{state[0].upper()}{i:02}", cold_or_hot=state,
                         stage=stage, sender=sender, receiver=receiver, operation=operation, metric=metric,
                         **{key: row.get(key, "") for key in ("mean_ms", "p50_ms", "p95_ms", "p99_ms", "sample_count")},
                         probe_group=group, measurement_status="MEASURED" if row else "NOT_MEASURED",
                         evidence="audited-samples.jsonl" if row else "组件日志与源码路径",
                         experiment_version="V2.5"))
    return rows


def edge_label(row):
    mean = row["mean_ms"]
    result = row["operation"] + (f" · {float(mean):.6f} ms" if mean != "" else " · 未测")
    return result + (" · 补采" if row["probe_group"] == "补采" else "")


def sequence_svg(rows):
    x_map = {name: 105 + i * 198 for i, name in enumerate(LANES)}
    height = 90 + len(rows) * 49
    colors = {"计时外": "#f4f5f7", "M01": "#ebeef2", "M02": "#ffedd5", "M03": "#dbeafe",
              "M04": "#dcfce7", "M05": "#f3e8ff"}
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="完整时序图" '
        f'viewBox="0 0 1620 {height}" style="min-width:1328px">',
        '<defs><marker id="arrow" markerHeight="7" markerWidth="7" orient="auto-start-reverse" '
        'refX="9" refY="5" viewBox="0 0 10 10"><path d="M0 0 L10 5 L0 10 z" fill="#344c65"/></marker></defs>',
        f'<rect width="1620" height="{height}" fill="white"/>',
    ]
    for i, row in enumerate(rows):
        y = 79 + i * 49
        svg.append(f'<rect x="12" y="{y}" width="1596" height="48" rx="6" fill="{colors[row["stage"]]}"/>')
    for lane, x in x_map.items():
        svg.extend([
            f'<rect x="{x-91}" y="20" width="182" height="37" rx="6" fill="#eef3f8" stroke="#dce4ed"/>',
            f'<text x="{x}" y="44" text-anchor="middle" fill="#24445f" font-size="15" font-weight="bold">{escape(lane)}</text>',
            f'<path d="M{x} 57 V{height-15}" opacity=".8" stroke="#8896a7" stroke-dasharray="5 5"/>',
        ])
    for i, row in enumerate(rows):
        y = 106 + i * 49
        a, b = (x_map[row[role]] for role in ("sender", "receiver"))
        label = escape(edge_label(row))
        if a == b:
            svg.append(f'<path d="M{a} {y-2} h48 v14 h-48" fill="none" stroke="#344c65" marker-end="url(#arrow)"/>')
        else:
            svg.append(f'<path d="M{a} {y+10} H{b}" stroke="#344c65" marker-end="url(#arrow)"/>')
        label_x = max(305, min(1290, (a+b)//2))
        svg.append(f'<text data-edge="{row["edge_id"]}" x="{label_x}" y="{y-8}" text-anchor="middle" '
                   f'fill="#1f2f43" font-size="14">{label}</text>')
    svg.append("</svg>")
    return "".join(svg)


def svg_files(run, state, rows):
    output = run / "summary"
    s = sequence_svg(rows)
    xml = ElementTree.fromstring(s)
    assert len([x for x in xml.iter() if x.get("data-edge")]) == len(rows)
    (output / f"{state}-sequence.svg").write_text(s + "\n")
    mermaid = ["sequenceDiagram", *(f"participant L{i} as {label}" for i, label in enumerate(LANES))]
    for row in rows:
        a, b = (LANES.index(row[role]) for role in ("sender", "receiver"))
        mermaid.append(f"L{a}->>L{b}: {edge_label(row)}")
    (output / f"{state}-sequence.mmd").write_text("\n".join(mermaid) + "\n")
    (output / f"{state}-sequence.html").write_text(
        f'<!DOCTYPE html><meta charset="utf-8"><title>V2.5 {STATE[state]}时序</title>{s}\n')
    return s


def prep(run):
    summary = run / "summary"
    all_stats = {}
    for name in ("summary.csv", "five-breakdown.csv", *SPLITS):
        for row in read_csv(summary / name):
            if row["round_id"] == "all" and row["status"] in ("MEASURED", "ESTIMATE"):
                all_stats[row["cold_or_hot"], row["probe_group"], row["metric"]] = row
    edges = []
    for state in STATE:
        rows = new_edges(state, all_stats)
        svg_files(run, state, rows)
        edges.extend(rows)
    csv_out(summary / "sequence-edges.csv", EDGE_COLUMNS, edges)
    paths = [
        ("Driver", "Go SDK Driver", "driver/main.go", "SDK 初始化及调用", "Go Driver 日志"),
        ("Worker A", "Go POSIX Runtime", "worker/business.go", "BusinessA", "A PID、实例、请求和 completion"),
        ("Function Proxy", "Invoke / CallResult", "invocation_handler.cpp", "转发 A/B 调用与结果", "目标 Request ID 的服务日志"),
        ("Local Scheduler", "本地调度", "local_sched_actor.cpp", "资源选择", "冷态创建及部署日志"),
        ("Function Agent", "部署", "function_agent_mgr_actor.cpp", "DeployInstance", "实例和 PID"),
        ("Runtime Manager", "Go Runtime 启动", "go_strategy.cpp", "BuildArgs", "Worker exe 及启动时序"),
        ("Worker B", "Go POSIX Runtime", "worker/business.go", "BusinessBCompat", "B PID、实例和四个 Go 边界"),
        ("Data System", "对象存储", "api/go/libruntime/clibruntime/clibruntime.go", "Put / Get", "ref1、ref2、completion 及原生探针"),
    ]
    csv_out(summary / "component-paths.csv", ["component", "module", "source", "operation", "evidence"], [
        dict(zip(("component", "module", "source", "operation", "evidence"), path)) for path in paths])
    compare = read_csv(summary / "language-comparison.csv")
    comp_header = "| 状态 | 组别 | 指标 | V2.3 Mean（ms） | V2.5 Mean（ms） | Δ（ms） | 增幅 |"
    lines = ["# V2.3 与 V2.5 修复版对照", "",
             "V2.3 CSV 取自固定结果提交。V2.5 使用 Go POSIX completion 嵌套引用补丁，语言、SDK、Runtime、编码及对象发布路径共同变化。",
             "", comp_header, "|---|---|---|---:|---:|---:|---:|"]
    for row in compare:
        lines.append(f"| {STATE[row['state']]} | {row['group']} | {row['metric']} | "
                     f"{float(row['v23_mean_ms']):.6f} | {float(row['v25_mean_ms']):.6f} | "
                     f"{float(row['delta_ms']):+.6f} | {float(row['change_percent']):+.2f}% |")
    lines.extend(["", "## 专项均值", "",
                  "| 状态 | 指标 | V2.3（ms） | V2.5（ms） | 口径 |",
                  "|---|---|---:|---:|---|"])
    baseline_special = {}
    for file in ("cold-start-breakdown.csv", "m03-breakdown.csv", "m04-breakdown.csv"):
        for old in baseline_csv(file):
            if old["round_id"] == "all" and old["mean_ms"]:
                baseline_special[old["cold_or_hot"], old["metric"]] = float(old["mean_ms"])
    tracked = [
        ("S07_BOOTSTRAP", "G3", "S_BOOT_EST", "进程启动 tick 量化，Go 包括同样位于 CInit 前的插件加载"),
        ("S07", "G3", "S_INIT", "Go CGO 原生初始化"),
        ("D08", "G3", "D_CALLBACK", "运行时准备口径有差异，Go 为原生回调至业务入口"),
        ("B02", "G4", "B_LOOP", "实际循环 1～20000，含一次无法内联的调用"),
        ("B01", "G4", "B_GET", "业务 GET 10KB"),
        ("B04", "G4", "B_PUT", "业务 PUT 20KB"),
    ]
    for state in STATE:
        for old, group, new, note in tracked:
            val = all_stats.get((state, group, new))
            if val and (state, old) in baseline_special:
                lines.append(f"| {STATE[state]} | {METRICS[new]} | {baseline_special[state, old]:.6f} | "
                             f"{float(val['mean_ms']):.6f} | {note} |")
    lines.extend(["", "Go 结果发布、原生 Get、Go 解码、恢复 ref2 的均值见 [M05 专项](m05-breakdown.csv)。"
                  "V2.3 的 GIL、Cython 回调等操作不适用于 V2.5。"])
    (summary / "language-comparison.md").write_text("\n".join(lines) + "\n")
    csv_out(summary / "pooling-reference.csv", ["state", "diagnostic_group", "metric", "mean_ms", "sample_count"], [
        dict(state=state, diagnostic_group="G2", metric=metric,
             mean_ms=all_stats[state, "G2", metric]["mean_ms"],
             sample_count=all_stats[state, "G2", metric]["sample_count"])
        for state in STATE for metric in ("Total", "M02")])
    ver = json.loads((summary / "verification.json").read_text())
    rechecks = read_csv(summary / "probe-overhead-recheck.csv") if (summary / "probe-overhead-recheck.csv").exists() else []
    csv_out(summary / "measurement-remediation.csv", ["group", "state", "issue", "original_percent", "recheck_percent"], [
        dict(group=r["probe_group"], state=r["cold_or_hot"], issue="合并均值超过5%",
             original_percent=r["overhead_percent"],
             recheck_percent=next((x["overhead_percent"] for x in rechecks
                                   if (r["probe_group"], r["cold_or_hot"]) == (x["probe_group"], x["cold_or_hot"])), ""))
        for r in ver["overhead_recheck_required"]])
    (summary / "report.md").write_text(
        "# openYuanrong V2.5 修复版\n\n"
        "三个独立轮次采集全 Go 跨进程链，按 V2.3 的样本矩阵和正序、逆序、正序执行。"
        "结果反映使用修复版 Go POSIX 的整体栈。\n\n"
        "[分布](summary.csv) · [五阶段](five-breakdown.csv) · [语言栈对照](language-comparison.md) · "
        "[冷态时序](cold-sequence.html) · [热态时序](hot-sequence.html) · [校验](verification.json)\n"
    )
    (summary / "report.html").write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>openYuanrong V2.5 修复版</title>'
        '<h1>openYuanrong V2.5 修复版</h1>'
        '<p><a href="cold-sequence.html">冷态时序</a> · <a href="hot-sequence.html">热态时序</a> · '
        '<a href="summary.csv">实验分布</a> · <a href="language-comparison.csv">语言栈对照</a> · '
        '<a href="verification.json">验收记录</a></p></html>\n'
    )
    return all_stats


def report_version(reports, *, next_version=False):
    numbers = []
    for path in reports.glob("openYuanrong_V2.5_*实验报告_v*.html"):
        match = re.fullmatch(r"openYuanrong_V2\.5_(?:冷态|热态)实验报告_v(\d+)\.(\d)\.html", path.name)
        if match:
            numbers.append(int(match[1]) * 10 + int(match[2]))
    number = max(numbers, default=5) + int(next_version)
    return f"v{number // 10}.{number % 10}"


def render(run, state, stats, code, result, reports, version, sequence=None, sequence_commit=None):
    label = STATE[state]
    template_name = f"summary/openYuanrong_V2.3_{label}实验报告_v0.4.html"
    original = git_file(TEMPLATE_COMMIT, template_name)
    styles = re.findall(r"<style\b[^>]*>.*?</style>", original, flags=re.S)
    if not styles:
        raise ValueError("the fixed report template has no CSS")
    root = run / "summary"
    verify = json.loads((root / "verification.json").read_text())
    warmup_ok = sum(r["stable"] for r in verify["warmup"])
    balanced = all(r["count"] == 50 for r in verify["warmup"])
    sampling = ("各组每轮固定预热 50 次，达到稳定阈值后采集 1,000 个正式热样本。"
                if balanced else "G0 每轮 1,000 个热样本，诊断及 Control 每轮 100 个，末个作业预热 20～50 次。")
    overhead = [r for r in read_csv(root / "probe-overhead.csv")
                if r["round_id"] == "all" and r["cold_or_hot"] == state]
    rechecks = read_csv(root / "probe-overhead-recheck.csv") if (root / "probe-overhead-recheck.csv").exists() else []
    comp = {r["metric"]: r for r in read_csv(root / "language-comparison.csv")
            if r["state"] == state and r["group"] == "G2"}
    uninstrumented = next(r for r in read_csv(root / "language-comparison.csv")
                          if r["state"] == state and r["group"] == "G0")
    stats_for = lambda group, metric: stats[state, group, metric]
    bench = stats_for("G0", "Total")
    basic = stats_for("G2", "Total")
    body = {}
    body["environment"] = (
        '<div class="grid">'
        + kpi("T0–T1 无探针 Mean", f'{float(bench["mean_ms"]):.6f} ms', f'{bench["sample_count"]} 个有效样本')
        + kpi("T0–T1 有探针 Mean", f'{float(basic["mean_ms"]):.6f} ms', f'G2 · {basic["sample_count"]} 个有效样本')
        + "</div>"
        "<p>AMD EPYC 9754 · 2 vCPU · Ubuntu 24.04.4 LTS · Linux x86_64 · 元戎 0.10.0 单节点进程部署。"
        "Go 1.24.1、GCC、CGO。P1/P2 perf 与 Go 使用 CLOCK_MONOTONIC_RAW。"
        "三轮串行，每组每轮 10 个冷样本。"
        f"{sampling}24 组轮次中 {warmup_ok} 组达到稳定阈值。失败尝试与原始数据均保留。</p>"
        "<h3>正式 Benchmark 分布（ms）</h3>"
        + table(["组别", "n", "Min", "Mean", "P50", "P95", "P99", "Max", "样本标准差"], [
            [group, row["sample_count"], *(f"{float(row[key]):.6f}" for key in
              ("min_ms", "mean_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms", "stddev_ms"))]
            for group, row in (("G0", bench), ("G2", basic))])
    )
    body["design"] = (
        '<div class="flow">'
        '<div class="flowstage"><b>Go Driver / Worker A</b><span>A、B 各 400m / 256MB，并发 1，重试 0</span></div>'
        '<div class="down">↓</div><div class="flowstage"><b>A 写入 ref1</b><span>7680 随机字节 Base64 编码为 10240 字节 ASCII</span></div>'
        '<div class="down">↓</div><div class="mark">T0 · A 异步 Invoke B</div>'
        '<div class="down">↓</div><div class="flowstage"><b>Function System / Go Worker B</b>'
        '<span>GET 10KB，累加 1～20000，追加 10KB，PUT 20KB 并返回 ref2</span></div>'
        '<div class="down">↓</div><div class="flowstage"><b>独立 completion / Data System</b>'
        '<span>B 发布 completion 与 ref2 的嵌套关系，A 同步 Get、解码并恢复引用</span></div>'
        '<div class="down">↓</div><div class="mark">T1 · A 的 Go 结果适配返回</div></div>'
        "<p>补丁仅用于隔离 Go POSIX 构建。A 按逐字节核验 ref1 保持原样、ref2 输出正确，"
        "并把 ref2 作为受管理引用移交给 Driver。POSIX 帧由 16 字节头与 JSON 记录构成。</p>"
    )
    sequence_dir = sequence or root
    sequence_caption = (
        "标有补采的连线取自独立诊断的 10 冷、10 热样本，各显示对应状态的 Mean。"
        "其余连线沿用原正式结果。外层总计及跨组件合计与其他区间有重叠，勿相加。"
        if sequence else
        "已测连线标注本次 Mean。组件日志只证明路径时标记为未测。不同专项间的区间可能重叠。"
    )
    body["sequence"] = (
        f'<p class="caption">{sequence_caption}</p>'
        f'<div class="diagram">{(sequence_dir / (state+"-sequence.svg")).read_text().strip()}</div>'
    )
    stage_rows = [(f"{m} · {METRICS[m]}", [
        ("V2.3", float(comp[m]["v23_mean_ms"])), ("V2.5", float(comp[m]["v25_mean_ms"]))])
        for m in STAGE_ITEMS]
    body["charts"] = bars(state, f"{label}五阶段 Mean 耗时", stage_rows,
                          max(value for _, versions in stage_rows for _, value in versions))
    for stage, (group, metrics) in STAGE_ITEMS.items():
        ranked = sorted(
            [(metric, float(stats_for(group, metric)["mean_ms"])) for metric in metrics
             if (state, group, metric) in stats],
            key=lambda row: (-row[1], row[0]),
        )[:5]
        if not ranked:
            body["charts"] += f"<h3>{stage} · Top5</h3><p>该状态无可排序的等价细分区间。</p>"
            continue
        body["charts"] += bars(state, f"{stage} · Top {len(ranked)} / 最多 5 项",
                               [(METRICS[m], [("V2.5", v)]) for m, v in ranked], ranked[0][1])
    body["charts"] += ('<p class="caption">每阶段从该专项的非重复、可独立排序区间按 Mean 降序选择。'
                       "含阻塞等待的全量 Get 和量化的进程启动估计与其他条目重叠，单列于专项表。"
                       "跨专项 Mean 不用于重建端到端。</p>")
    old_g0 = next(r for r in baseline_csv("summary.csv") if
                  r["round_id"] == "all" and r["cold_or_hot"] == state and r["probe_group"] == "G0"
                  and r["metric"] == "Total")
    stage_detail = (
        f'冷启动的 M02 从 {float(comp["M02"]["v23_mean_ms"]):.6f} ms 到 '
        f'{float(comp["M02"]["v25_mean_ms"]):.6f} ms，M03 从 '
        f'{float(comp["M03"]["v23_mean_ms"]):.6f} ms 到 {float(comp["M03"]["v25_mean_ms"]):.6f} ms。'
        f'M04 增加至 {float(comp["M04"]["v25_mean_ms"]):.6f} ms，G4 的冷态 Go GET 10KB 均值 '
        f'{float(stats_for("G4", "B_GET")["mean_ms"]):.6f} ms。全部冷态 B 均记录了对象客户端首次初始化，'
        "各次初始化的独立耗时未测。"
        if state == "cold" else
        f'G2 M05 从 {float(comp["M05"]["v23_mean_ms"]):.6f} ms 增至 '
        f'{float(comp["M05"]["v25_mean_ms"]):.6f} ms。G4 的热态循环均值 '
        f'{float(stats_for("G4", "B_LOOP")["mean_ms"]):.6f} ms。'
    )
    body["summary"] = (
        '<p class="conclusion">'
        f'无探针 Mean 从 {float(uninstrumented["v23_mean_ms"]):.6f} ms '
        f'变为 {float(uninstrumented["v25_mean_ms"]):.6f} ms（{float(uninstrumented["change_percent"]):+.2f}%）。'
        f'G2 Mean 变化 {float(comp["Total"]["change_percent"]):+.2f}%。</p>'
        f'<p>{stage_detail} 无探针 P99 从 {float(old_g0["p99_ms"]):.6f} ms 变为 '
        f'{float(bench["p99_ms"]):.6f} ms，样本最大值从 {float(old_g0["max_ms"]):.6f} ms '
        f'变为 {float(bench["max_ms"]):.6f} ms。</p>'
        '<p>本次差异同时包含 Go SDK、Go Runtime、序列化与修复版 completion 路径。'
        '未执行同协议 Python 控制实验，语言的独立贡献不可估计。Python GIL 和 Cython 回调不适用。</p>'
        + table(["专项", "Control", "合并平均变化", "独立复核"], [[
            r["probe_group"], r["control_group"], f'{float(r["overhead_percent"]):+.2f}%',
            next((f'{float(x["overhead_percent"]):+.2f}%' for x in rechecks
                  if (x["probe_group"], x["cold_or_hot"]) == (r["probe_group"], state)), "无需或未进行")
        ] for r in overhead])
    )
    code_files = ["driver/matrix.go", "worker/business.go", "poc/call.go",
                  "poc/marks.go", "probes/record-path.sh", "patches/posix-nested-completion.patch"]
    source_prefix = "function-a-to-b/v2.5/"
    source_index = [[path, f'<a href="{REPO}/blob/{code}/{source_prefix}{path}">{code[:12]}</a>'] for path in code_files]
    results_index = [[path, f'<a href="{REPO}/blob/{result}/{run.as_posix()}/summary/{path}">{result[:12]}</a>']
                     for path in ["summary.csv", "five-breakdown.csv", "verification.json", "sequence-edges.csv",
                                  "m04-breakdown.csv", "m05-breakdown.csv", "probe-overhead.csv"]]
    if sequence:
        results_index.extend([[f"时序补采 {path}",
                               f'<a href="{REPO}/blob/{sequence_commit}/{sequence.as_posix()}/{path}">'
                               f'{sequence_commit[:12]}</a>']
                              for path in ("sequence-edges.csv", "audited-edges.jsonl", "sequence-verification.json")])
    loop = re.search(r"func loopTotal\(\) int64 \{.*?\n\}", git_file(code, source_prefix+"worker/business.go"), re.S)
    if loop is None:
        raise ValueError("loop source missing")
    body["appendix"] = (
        table(["边界", "打点"], [["T0", "Go A 调用 B 的 Invoke 前"],
                               ["P1", "libcpplibruntime.so · 0x72d880 · TaskSubmitter::SubmitFunction"],
                               ["P2", "libcpplibruntime.so · 0x72e4b6 · 调用 FSClient::InvokeAsync 的指令"],
                               ["P3 / P4", "B 业务入口 / PUT 完成后，编码与返回前"],
                               ["T1", "A 适配层同步 Get、解码、恢复引用完成后"]])
        + f"<h3>关键代码</h3><pre>{escape(loop.group())}</pre>"
        + "<h3>固定代码及结果索引</h3>" + table(["文件", "Commit"], source_index + results_index)
    )
    title = f"openYuanrong V2.5 {label}实验报告 {version}"
    nav = "<nav>" + "".join(f'<a href="#{key}">{heading}</a>' for key, heading in SECTIONS) + "</nav>"
    sections = "".join(f'<section id="{key}"><h2>{heading}</h2>{body[key]}</section>' for key, heading in SECTIONS)
    page = ('<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{title}</title>{''.join(styles)}</head><body><main>"
            f'<header><div class="eyebrow">openYuanrong · Go POSIX 修复版 · {version}</div>'
            f"<h1>{title}</h1><p>Golang A → Golang B 跨进程函数调用</p>{nav}</header>"
            + sections + f"<footer>采集代码 {code[:12]} · 结果 {result[:12]} · V2.3 v0.4 版式</footer>"
            "</main></body></html>\n")
    assert re.findall(r"<style\b[^>]*>.*?</style>", page, flags=re.S) == styles
    path = reports / f"openYuanrong_V2.5_{label}实验报告_{version}.html"
    with path.open("x", encoding="utf-8") as output:
        output.write(page)
    print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--code")
    parser.add_argument("--result")
    parser.add_argument("--sequence", type=Path, help="Supplemental sequence directory")
    parser.add_argument("--sequence-commit", help="Fixed commit containing the sequence evidence")
    parser.add_argument("--reports", type=Path, default=Path("summary"))
    args = parser.parse_args()
    if bool(args.sequence) != bool(args.sequence_commit):
        parser.error("provide both --sequence and --sequence-commit")
    stats = prep(args.run)
    if args.code and args.result:
        version = report_version(args.reports, next_version=True)
        for state in STATE:
            render(args.run, state, stats, args.code, args.result, args.reports, version, args.sequence, args.sequence_commit)
    elif args.code or args.result:
        parser.error("provide both --code and --result to render HTML")
