"""Build independent cold and hot reports from audited statistics."""
import argparse
import csv
from html import escape
import json
from pathlib import Path

from report import html_table

STAGES = {
    "M01": ("T0 → P1 · SDK 提交前", ()),
    "M02": ("P1 → P2 · 选择实例与准备调用", ("cold-start-breakdown",)),
    "M03": ("P2 → P3 · 分发与执行准备", ("m03-breakdown",)),
    "M04": ("P3 → P4 · B 业务", ("m04-breakdown",)),
    "M05": ("P4 → T1 · 结果发布与获取", ("m05-breakdown",)),
}
MARKS = (
    ("T0", "A 调用 target.invoke 前"),
    ("P1", "A Runtime SubmitFunction 入口"),
    ("P2", "A Runtime InvokeAsync 调用指令"),
    ("P3", "B 业务入口"),
    ("P4", "B 业务完成，返回前"),
    ("T1", "A 的 yr.get(completion) 返回"),
)
CSS = """
body{background:#f3f6fa;color:#132337;font:16px/1.6 system-ui,sans-serif;margin:0}
header{color:white;background:#173858;padding:2.5rem max(4vw,1rem)}
main{max-width:1280px;margin:auto;padding:1rem}
section{background:white;border-radius:12px;padding:1.4rem;margin:1rem 0}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{text-align:left;padding:.45rem;border-bottom:1px solid #d7e1ec}
th{background:#e7f0f8}.scroll{overflow:auto}figure{margin:.5rem 0}
.bar{display:grid;grid-template-columns:minmax(6rem,1fr) 3fr 8rem;gap:1rem;align-items:center}
meter{width:100%;accent-color:#135d9c}code{overflow-wrap:anywhere}
"""


def csv_rows(summary, name):
    with (summary / (name + ".csv")).open(newline="") as stream:
        return list(csv.DictReader(stream))


def chart(rows):
    measured = [(row["metric"], float(row["mean_ms"])) for row in rows if row["mean_ms"]]
    if not measured:
        return "<p>该阶段暂无可用的独立子区间统计。</p>"
    maximum = max(max(value for _, value in measured), 1e-9)
    return "".join(
        f'<figure class="bar"><figcaption>{escape(metric)}</figcaption>'
        f'<meter min="0" max="{maximum}" value="{value}">{value}</meter>'
        f'<span>{value:.6f} ms</span></figure>'
        for metric, value in measured
    )


def build(root, state):
    summary = root / "summary"
    manifest = json.loads((root / "manifest.json").read_text())
    title = f"openYuanrong V2.2 {'冷态' if state == 'cold' else '热态'}实验报告"

    def merged(name):
        return [r for r in csv_rows(summary, name) if r["round_id"] == "all" and r["cold_or_hot"] == state]

    five = merged("five-breakdown")
    bench = [r for r in merged("summary") if r["probe_group"] == "G0"]
    numbers = ("sample_count", "mean_ms", "p50_ms", "p95_ms", "p99_ms")
    data = html_table(["指标", "n", "Mean (ms)", "P50 (ms)", "P95 (ms)", "P99 (ms)"],
                      [(r["metric"], *(r[key] for key in numbers)) for r in bench])
    sections = [
        f"<section><h2>端到端性能</h2>{data}</section>",
        "<section><h2>六个关键打点</h2>" + html_table(("打点", "边界"), MARKS) + "</section>",
        '<section class="scroll"><h2>完整时序图</h2>' +
        (summary / f"{state}-sequence.svg").read_text() + "</section>",
        "<section><h2>五阶段整体耗时</h2>" + chart([r for r in five if r["metric"] in STAGES]) + "</section>",
    ]
    for stage, (label, reports) in STAGES.items():
        rows = [row for name in reports for row in merged(name) if row["mean_ms"]]
        top = sorted(rows, key=lambda row: float(row["mean_ms"]), reverse=True)[:5]
        sections.append(f"<section><h2>{stage} {label} · Top 5</h2>{chart(top)}</section>")
    probes = csv_rows(summary, "probe-inventory")
    sections.append('<section class="scroll"><h2>全量打点与符号索引</h2>' +
                    html_table(("名称", "符号", "ELF 偏移", "位置", "组"),
                               [(p["probe"], p["symbol"], p["offset"], p["position"], p["groups"])
                                for p in probes]) + "</section>")
    edges = [r for r in csv_rows(summary, "sequence-edges") if r["cold_or_hot"] == state]
    sections.append('<section class="scroll"><h2>时序连线索引</h2>' +
                    html_table(list(edges[0]), [list(row.values()) for row in edges]) + "</section>"
                    if edges else "")
    commit = escape(manifest["environment"]["git_commit"])
    dirty = " · 包含未提交修改" if manifest["environment"].get("git_dirty") else ""
    source_rows = (
        ("T0/T1、P3/P4、A/B 对象流", "workload.py"),
        ("P1/P2 与基础原生取参", "probes/base.json"),
        ("专项原生打点", "probes/extra.json"),
        ("mmap 记录与结果反序列化", "buffer_marks.py"),
        ("结果反序列化打点定义", "completion_marks.py"),
        ("作业身份与采样证据", "run.py"),
        ("阶段统计与逐样本关联", "analysis/analyze.py"),
    )
    sections.append("<section><h2>关键源码索引</h2>" + html_table(("位置", "文件"),
                    [(label, f"function-a-to-b/v2.2/{path}") for label, path in source_rows])
                    + f"<p>采集时 Git HEAD <code>{commit}</code>{dirty}。</p></section>")
    run_id = escape(manifest["run_id"])
    mode = "Smoke" if manifest.get("smoke") else "正式采样"
    page = (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>{title}</title><style>{CSS}</style><body><header><h1>{title}</h1>"
            f"<p>{mode} · Run <code>{run_id}</code> · Commit <code>{commit}</code></p></header>"
            f"<main>{''.join(sections)}</main></body></html>")
    (summary / f"{state}-report.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    protected = Path(__file__).resolve().parents[3] / "artifacts/v2.2/20261201-v22-r1"
    if args.root.resolve() == protected or protected in args.root.resolve().parents:
        parser.error("请在正式数据的副本上生成报告")
    for state in ("cold", "hot"):
        build(args.root, state)
