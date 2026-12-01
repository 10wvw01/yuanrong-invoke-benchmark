"""Check v0.5 CSS, SVG, anchors, fixed source links and chart scales."""

import argparse
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote
from xml.etree import ElementTree

from report_v05 import STATES, render


def verify(run, code, results):
    output = {}
    root = Path.cwd()
    for state, (label, _) in STATES.items():
        path = root / "summary" / f"openYuanrong_V2.4_{label}实验报告_v0.5.html"
        template = root / "summary" / f"openYuanrong_V2.3_{label}实验报告_v0.4.html"
        value = path.read_text()
        style = r"<style[^>]*>.*?</style>"
        assert re.findall(style, template.read_text(), re.S) == re.findall(style, value, re.S)
        assert value == render(run.resolve(), code, results, root, state)
        svg, = re.findall(r"<svg\b.*?</svg>", value, re.S)
        ElementTree.fromstring(svg)
        link_targets = re.findall(r'href="([^"]*)"', value)
        anchors = re.findall(r'<section id="([^"]+)"', value)
        assert len(anchors) == len(set(anchors)) == 6
        assert {link[1:] for link in link_targets if link.startswith("#")} == set(anchors)
        links = [link for link in link_targets if link.startswith("https://")]
        for link in links:
            revision, filename = unquote(link.split("/blob/", 1)[1]).split("/", 1)
            subprocess.run(["git", "cat-file", "-e", f"{revision}:{filename}"], check=True)
        charts = re.findall(r'<div class="chart">(.*?)(?=<div class="chart">|</section>)', value, re.S)
        assert len(charts) == 6
        for index, chart in enumerate(charts):
            bars = [(float(width), float(ms)) for width, ms in re.findall(
                    r'width:([\d.]+)%.*?class="value">([\d.]+) ms', chart, re.S)]
            if index:
                assert len(bars) <= 5
                assert [ms for _, ms in bars] == sorted((ms for _, ms in bars), reverse=True)
            if bars:
                maximum = max(ms for _, ms in bars)
                assert all(abs(width - 100 * ms / maximum) < 0.02 for width, ms in bars)
        output[state] = dict(css_equal=True, svg_valid=True, charts=len(charts), fixed_git_links=len(links),
                             source_csv_verified=True, anchors=len(anchors))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("code")
    parser.add_argument("results")
    args = parser.parse_args()
    print(json.dumps(verify(args.run, args.code, args.results), indent=2))
