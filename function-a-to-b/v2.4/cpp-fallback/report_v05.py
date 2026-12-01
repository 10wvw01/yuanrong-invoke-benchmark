"""Render the C++ Runtime variant in the V2.3 v0.4 report styles."""

import argparse
import csv
import json
from html import escape
from pathlib import Path
import re

STATES = {"cold": ("冷态", "预热前"), "hot": ("热态", "预热后")}
STAGES = dict(M01="异步调用请求构建", M02="函数实例调度与选择", M03="实例间调用与 Runtime 执行准备",
              M04="无状态函数执行", M05="调用结果发布与同步获取")
REPO = "https://github.com/10wvw01/yuanrong-invoke-benchmark/blob"
CODE = "function-a-to-b/v2.4/cpp-fallback"
G3_LABELS = {
    "P2_to_cpp_receive": "A 发送至 C++ 接收",
    "cpp_receive_to_call_handler": "接收至调用处理器",
    "cpp_call_handler_to_executor": "调用处理器至执行器",
    "cpp_executor_to_function_lookup": "执行器至函数查找",
    "cpp_lookup_to_P3": "函数查找至 FunctionB",
    "P1_to_cpp_init_entry": "P1 至 C++ 初始化入口",
    "cpp_init_entry_to_P2": "C++ 初始化入口至 P2",
}
G4_LABELS = {"get": "C++ GET 10KB", "loop": "Go 循环累加", "put": "C++ PUT 20KB"}
G5_LABELS = {
    "P4_to_B_return_call": "B 返回至提交结果",
    "B_return_call_to_B_result": "B 结果提交入口",
    "B_result_to_A_result_handler": "B 提交至 A 结果处理器",
    "A_result_handler_to_A_wait_end": "A 结果处理器至等待解除",
    "A_wait_end_to_A_get_end": "等待解除至原生 Get 返回",
    "A_get_end_to_T1": "原生 Get 返回至 T1",
}


def read(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def table(header, rows):
    columns = "".join(f"<th>{escape(str(value))}</th>" for value in header)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>" for row in rows)
    return f'<div class="tablewrap"><table><thead><tr>{columns}</tr></thead><tbody>{body}</tbody></table></div>'


def chart(title, rows, state, baseline=None):
    scale = max([value for _, value in rows] + (baseline or []), default=0)
    result = [f'<div class="chart"><h3>{escape(title)}</h3>']
    if rows:
        result.append(f'<div class="axis">统一线性尺度 · 0 ～ {scale:.6f} ms</div>')
    for index, (label, value) in enumerate(rows):
        result.append(f'<div class="baritem"><b>{escape(label)}</b>')
        series = (("Mean", value),) if baseline is None else (("V2.3", baseline[index]), ("V2.4", value))
        for name, duration in series:
            result.append(f'<div class="barrow focus"><span class="barlabel">{name}</span><div class="track">'
                          f'<div class="bar {state}" style="width:{100 * duration / scale:.8f}%"></div></div>'
                          f'<span class="value">{duration:.6f} ms</span></div>')
        result.append("</div>")
    if not rows:
        result.append('<p class="caption">本阶段无已验收的独立子区间。</p>')
    return "".join(result) + "</div>"


def measurements(rows, labels):
    return [(label, float(row["mean_ms"])) for key, label in labels.items()
            for row in rows if row["interval"] == key and row["mean_ms"]
            and row["matched"] == row["total"]]


def sequence(cold, values, template, g4, g5):
    participants = ("Python A", "Function Proxy", "Runtime Manager", "C++ Worker B", "Go SO", "Data System")
    x = [146, 410, 674, 938, 1202, 1466]
    edges = [(0, 0, f"T0 → P1 请求构建 {values['M01']:.6f} ms", "#ebeef2")]
    if cold:
        edges.extend(((0, 1, "冷态请求实例 · 未单测", "#ffedd5"), (1, 2, "部署 C++ Worker · 未单测", "#ffedd5"),
                      (2, 3, "启动与初始化 · 边界见 G3", "#ffedd5")))
    else:
        edges.append((0, 1, "复用已就绪实例 · 未单测", "#ffedd5"))
    edges.extend(((0, 1, f"P1 → P2 调度与实例选择 {values['M02']:.6f} ms（合并）", "#ffedd5"),
                  (1, 3, f"P2 → P3 调用及执行准备 {values['M03']:.6f} ms（合并）", "#dbeafe"),
                  (3, 5, f"GET 原始对象 {g4['get']:.6f} ms（SDK 合并）", "#dcfce7"),
                  (3, 4, f"Go 计算及追加 {g4['go']:.6f} ms（C ABI 合并）", "#dcfce7"),
                  (4, 4, f"Go 逐次累加 {g4['loop']:.6f} ms（上项子区间）", "#dcfce7"),
                  (3, 5, f"PUT 输出对象 {g4['put']:.6f} ms（SDK 合并）", "#dcfce7"),
                  (3, 3, f"P4 至 B 结果提交入口 {g5['P4_to_B_return_call']:.6f} ms", "#f3e8ff"),
                  (3, 0, f"B 提交至 A 结果处理器 {g5['B_result_to_A_result_handler']:.6f} ms（合并）", "#f3e8ff"),
                  (0, 0, f"P4 → T1 结果发布与同步获取 {values['M05']:.6f} ms（合并）", "#f3e8ff")))
    height = 108 + len(edges) * 72
    marker = re.search(r"<defs>.*?</defs>", template, re.S)[0].replace("markerheight", "markerHeight") \
        .replace("markerwidth", "markerWidth").replace("refx", "refX").replace("refy", "refY") \
        .replace("viewbox", "viewBox")
    parts = [f'<div class="diagram"><svg aria-label="完整时序图" role="img" style="min-width:1328px" '
             f'viewBox="0 0 1620 {height}" xmlns="http://www.w3.org/2000/svg">{marker}'
             f'<rect fill="white" height="{height}" width="1620"/>']
    for i, (_, _, _, color) in enumerate(edges):
        y = 82 + i * 72
        parts.append(f'<rect fill="{color}" height="70" rx="6" stroke="#e0e5eb" width="1596" x="12" y="{y}"/>')
    for center, name in zip(x, participants):
        parts.append(f'<rect x="{center-111}" y="22" width="222" height="40" rx="6" fill="#e7eef6" stroke="#b5c4d4"/>'
                     f'<text x="{center}" y="47" font-size="16" fill="#243e58" text-anchor="middle">{name}</text>'
                     f'<line x1="{center}" x2="{center}" y1="63" y2="{height-10}" stroke="#9daebf" stroke-dasharray="5 4"/>')
    for i, (start, end, label, _) in enumerate(edges):
        y = 126 + i * 72
        left, right = x[start], x[end]
        if left == right:
            parts.append(f'<path d="M {left} {y} h 85 v 18 h -85" fill="none" stroke="#344c65" marker-end="url(#arrow)"/>')
            center = left + (155 if left < 300 else 45)
        else:
            parts.append(f'<line x1="{left}" x2="{right}" y1="{y}" y2="{y}" stroke="#344c65" marker-end="url(#arrow)"/>')
            center = (left + right) // 2
        parts.append(f'<text x="{center}" y="{y-12}" font-size="15" fill="#243e58" text-anchor="middle">{escape(label)}</text>')
    return "".join(parts) + '</svg></div><p class="caption">连线取自 G2、G4、G5 各自的样本。未单独测量的部署连线只标示顺序。</p>'


def render(run, code_commit, result_commit, root, state):
    label, qualifier = STATES[state]
    template = (root / "summary" / f"openYuanrong_V2.3_{label}实验报告_v0.4.html").read_text()
    styles = "".join(re.findall(r"<style[^>]*>.*?</style>", template, re.S))
    nav = re.search(r"<nav>.*?</nav>", template, re.S)[0]
    g0 = [row for row in read(run / "summary.csv") if row["round_id"] == "all" and row["state"] == state][0]
    g2 = [row for row in read(run / "diagnostic/G2/samples/summary.csv")
          if row["round_id"] == "all" and row["state"] == state][0]
    stages = {row["stage"]: float(row["mean_ms"]) for row in read(run / "summary/five-breakdown.csv")
              if row["round"] == "all" and row["state"] == state}
    groups = [[row for row in read(run / "summary" / name) if row["state"] == state]
              for name in ("runtime-preparation-breakdown.csv", "m04-breakdown.csv", "m05-breakdown.csv")]
    g3, g4, g5 = [{row["interval"]: float(row["mean_ms"]) for row in rows if row["mean_ms"]}
                  for rows in groups]
    keys = ("mean", "p50", "p95", "p99", "min", "max", "stddev")
    distribution = table(["口径", "样本", *[key.upper() for key in keys]],
                         [(title, row["sample_count"], *[f'{float(row[key + "_ms"]):.6f}' for key in keys])
                          for title, row in (("G0 无探针", g0), ("G2 有探针", g2))])
    comp = [row for row in read(run / "summary/language-comparison-g0.csv") if row["state"] == state]
    comparison = table(["指标（ms）", "V2.3 G0", "V2.4 G0", "变化"],
                       [(row["metric"].upper(), f'{float(row["v23_ms"]):.6f}', f'{float(row["v24_ms"]):.6f}',
                         f'{float(row["change_percent"]):+.2f}%') for row in comp])
    chart_items = [[], measurements(groups[0], dict(list(G3_LABELS.items())[5:])),
                   measurements(groups[0], dict(list(G3_LABELS.items())[:5])),
                   measurements(groups[1], G4_LABELS), measurements(groups[2], G5_LABELS)]
    stage_comparison = {row["metric"]: float(row["v23_ms"]) for row in read(run / "summary/language-comparison.csv")
                        if row["state"] == state and row["metric"] in STAGES}
    charts = chart(f"{label}五阶段 Mean 对照", [(f"{stage} {STAGES[stage]}", value) for stage, value in stages.items()],
                   state, [stage_comparison[stage] for stage in stages])
    for stage, items in zip(STAGES, chart_items):
        top = sorted(items, key=lambda item: item[1], reverse=True)[:5]
        charts += chart(f"{stage} · Top {len(top)} / 最多 5 项", top, state)
    source = f"{REPO}/{code_commit}/{CODE}"
    result = f"{REPO}/{result_commit}/{run.relative_to(root)}"
    captures = [("G0", run / "manifest.json")]
    captures.extend((group, run / "diagnostic" / group / "samples/manifest.json") for group in ("G2", "G3", "G4", "G5"))
    capture_ids = " · ".join(f'{group} {json.loads(file.read_text())["code_commit"][:7]}' for group, file in captures)
    python_control = [row for row in read(run / "probe-overhead/Python-Control/summary.csv")
                      if row["round_id"] == "all" and row["state"] == state][0]
    overhead = table(["组", "对照组", "变化"], [(row["group"], row["control"],
                       f'{float(row["change_percent"]):+.2f}%')
                      for row in read(run / "summary/probe-overhead.csv") if row["state"] == state])
    kpis = "".join(f'<div class="kpi"><span>T0～T1 平均时延（{mode}）</span>'
                   f'<strong>{float(row["mean_ms"]):.3f} ms</strong><small>n = {row["sample_count"]} · 三轮</small></div>'
                   for mode, row in (("无探针", g0), ("有探针", g2)))
    biggest = max(stages, key=stages.get)
    cold = state == "cold"
    precondition = "A 就绪后在 T0 后创建 C++ B，随后加载 Go SO。" if cold else "第十个冷态作业保留 A/B，预热达到稳定判据后串行采样。"
    warmups = "、".join(str(row["warmup"]) for row in json.loads((run / "summary/verification.json").read_text()).values())
    warm_panel = ("<b>计时前已就绪</b><div class=\"warm-items\"><span>Driver / SDK 初始化</span>"
                  "<span>Function System、Data System</span><span>Python Worker A</span></div>"
                  if cold else "<b>第十个冷态作业保留 A/B</b><div class=\"warm-items\">"
                  f"<span>预热 {warmups} 次为 G0 各轮实测</span><span>正式热样本均复用对应实例</span></div>")
    return f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/><meta content="width=device-width,initial-scale=1" name="viewport"/>
<title>openYuanrong V2.4 {label}实验报告 v0.5</title>{styles}</head>
<body><main><header><div class="eyebrow">openYuanrong V2.4 · v0.5 · C++ Runtime / Go SO</div>
<h1>{label}（{qualifier}）跨进程嵌套调用实验报告</h1>
<p>Python A → Function Proxy → C++ Worker B → Go SO</p>{nav}</header>
<div class="grid headline-grid">{kpis}</div>
<p class="caption headline-note">G0 与 G2 使用不同样本组，阶段时间取自 G2。</p>
<section id="environment"><h2>01 · 实验环境与测量口径</h2>
<p>AMD EPYC 9754，2 vCPU，Ubuntu 24.04.4 LTS，Python 3.11.18，openYuanrong 0.10.0。B 使用官方 C++ Runtime，Go 业务库由 Go 1.24.1 以 CGO c-shared 构建。A、B 各 400m CPU、256MB，并发度 1、重试 0。单节点进程部署。</p>
<h3>正式 Benchmark 分布（ms）</h3>{distribution}{comparison}</section>
<section id="design"><h2>02 · 实验设计与完整调用路径</h2>
<p>{precondition} A 生成 10KB ASCII 并 PUT。调用仅传递引用 ID。C++ B 通过 Data System GET，Go 循环累加 20000 次并追加 10KB，C++ PUT 输出并返回引用。A 在 T1 后校验两个对象。采集使用 CLOCK_MONOTONIC_RAW。</p>
<div class="flow"><div class="warm-panel prewarm">{warm_panel}</div>{''.join(f'<div class="flowstage" style="background:{color}"><b>{stage} · {STAGES[stage]}</b></div>' for stage, color in zip(STAGES, ("#ebeef2", "#ffedd5", "#dbeafe", "#dcfce7", "#f3e8ff")))}</div></section>
<section id="sequence"><h2>03 · 完整时序图</h2>{sequence(cold, stages, template, g4, g5)}</section>
<section id="charts"><h2>04 · M01～M05 整体与阶段 Top5</h2><div class="legend"><span><i class="key {state}"></i>{label}</span></div>{charts}</section>
<section id="summary"><h2>实验总结</h2>
<p>G2 最大阶段为 {biggest}，均值 {stages[biggest]:.6f} ms。G3 的 P2→P3 均值 {g3["P2_to_P3"]:.6f} ms，其中 C++ 接收至 FunctionB 入口 {g3["P2_to_P3"] - g3["P2_to_cpp_receive"]:.6f} ms。V2.3 的 Python D08 和本次 C++ 路径边界存在差异。</p>
<p>G4 的 Go 循环均值 {g4["loop"]:.6f} ms，C++ GET {g4["get"]:.6f} ms，C++ PUT {g4["put"]:.6f} ms。G0 的均值下降且 P95、P99 上升。Runtime、协议及实机负载同时变化。</p>
<p>Python 控制组均值 {float(python_control["mean_ms"]):.6f} ms。控制组匹配数据和入参协议，completion 继续采用 Python 嵌套引用编码。</p></section>
<section id="appendix"><h2>附录 · 代码与打点</h2>
<h3>A.1 六个关键边界</h3>
<p>T0、T1 由 A 记录。P1/P2 为 Python SDK 原生入口，P3/P4 为 C++ FunctionB 入口及返回。Go 循环由两个独立指令地址测量，G4 按实际 ELF 解析位置。</p>
<h3>A.2 探针与对照组</h3>{overhead}
<p><a href="{result}/diagnostic/G2/probe-inventory.json">G2 探针</a> · <a href="{result}/diagnostic/G3/probe-inventory.json">G3 探针</a> · <a href="{result}/diagnostic/G4/probe-inventory.json">G4 探针</a> · <a href="{result}/diagnostic/G5/probe-inventory.json">G5 探针</a></p>
<h3>A.3 代码及实验结果索引</h3>
<p><a href="{source}/smoke.py">Python A 和协议控制</a> · <a href="{source}/bridge/worker.cpp">C++ Worker</a> · <a href="{source}/function_b.go">Go B</a> · <a href="{source}/build.sh">编译</a> · <a href="{source}/prepare_cluster.py">部署</a> · <a href="{source}/diagnostics.py">采集及闭合</a> · <a href="{source}/specialty.py">原生探针位置</a> · <a href="{result}/summary/five-breakdown.csv">五阶段数据</a> · <a href="{result}/summary/language-comparison-g0.csv">新旧数据对照</a></p>
</section><footer>采集代码 {capture_ids} · 实验结果 {result_commit[:7]} · V2.4 C++ Runtime / Go SO</footer></main></body></html>
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("code_commit")
    parser.add_argument("result_commit")
    args = parser.parse_args()
    root = Path.cwd()
    for state, (label, _) in STATES.items():
        destination = root / "summary" / f"openYuanrong_V2.4_{label}实验报告_v0.5.html"
        destination.write_text(render(args.run.resolve(), args.code_commit, args.result_commit, root, state))
