"""Check versioned reports against committed templates, statistics and edge data."""

import argparse
import csv
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree

from report import STATE, TEMPLATE_COMMIT, edge_label, git_file, report_version


class Structure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.links = []
        self.bars = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "section":
            self.ids.append(data.get("id"))
        if tag == "a":
            self.links.append(data["href"])
        if tag == "div" and data.get("class", "").startswith("bar "):
            self.bars.append(float(re.fullmatch(r"width:([0-9.]+)%", data["style"]).group(1)))


def verify(run, reports, version, sequence=None):
    sequence = sequence or run / "summary"
    result = {}
    for state, name in STATE.items():
        path = reports / f"openYuanrong_V2.5_{name}实验报告_{version}.html"
        old = git_file(TEMPLATE_COMMIT, f"summary/openYuanrong_V2.3_{name}实验报告_v0.4.html")
        new = path.read_text()
        css = r"<style\b[^>]*>.*?</style>"
        assert re.findall(css, old, re.S) == re.findall(css, new, re.S)
        parser = Structure()
        parser.feed(new)
        assert parser.ids == ["environment", "design", "sequence", "charts", "summary", "appendix"]
        assert parser.bars and min(parser.bars) >= 0 and max(parser.bars) <= 100
        assert all(link[1:] in parser.ids for link in parser.links if link.startswith("#"))
        linked = 0
        for link in parser.links:
            if "/blob/" not in link:
                continue
            rev, file = link.split("/blob/", 1)[1].split("/", 1)
            assert re.fullmatch(r"[a-f0-9]{40}", rev)
            subprocess.run(["git", "cat-file", "-e", f"{rev}:{file}"], check=True)
            linked += 1
        assert linked
        chart_matches = re.findall(r'<div class="chart">.*?(?=<div class="chart">|<p class="caption">)', new, re.S)
        for chart in chart_matches:
            values = [float(value) for value in re.findall(r'class="value">([0-9.]+) ms', chart)]
            widths = [float(width) for width in re.findall(r'class="bar (?:cold|hot)" style="width:([0-9.]+)%', chart)]
            assert values and len(values) == len(widths)
            maximum = max(values)
            assert all(math.isclose(width, value / maximum * 100, abs_tol=.015)
                       for value, width in zip(values, widths))
            if re.search(r"<h3>M\d+ · Top", chart):
                assert values == sorted(values, reverse=True)
        parsed_svg = re.search(r"<svg\b.*?</svg>", new, re.S).group()
        standalone = (sequence / f"{state}-sequence.svg").read_text().strip()
        assert parsed_svg == standalone
        svg_nodes = {el.get("data-edge"): el.text for el in ElementTree.fromstring(parsed_svg).iter()
                     if el.get("data-edge")}
        with (sequence / "sequence-edges.csv").open() as stream:
            selected = [row for row in csv.DictReader(stream) if row["cold_or_hot"] == state]
        assert svg_nodes == {r["edge_id"]: edge_label(r) for r in selected}
        with (run / "summary" / "summary.csv").open() as stream:
            rows = [r for r in csv.DictReader(stream) if
                    r["cold_or_hot"] == state and r["round_id"] == "all"
                    and r["probe_group"] in ("G0", "G2")]
        for row in rows:
            assert all(f'{float(row[key]):.6f}' in new
                       for key in ("min_ms", "mean_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms", "stddev_ms"))
        result[state] = dict(css_matches=True, section_anchors=len(parser.ids), chart_bars=len(parser.bars),
                             verified_svg_edges=len(svg_nodes), fixed_git_links=linked)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("reports", type=Path)
    parser.add_argument("--sequence", type=Path, help="Supplemental sequence directory")
    parser.add_argument("--version", help="Report version to check (defaults to the latest)")
    args = parser.parse_args()
    print(json.dumps(verify(args.run, args.reports, args.version or report_version(args.reports), args.sequence), indent=2))
