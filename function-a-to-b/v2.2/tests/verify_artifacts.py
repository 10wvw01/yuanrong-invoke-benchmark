"""Verify the captured V2.2 deliverables without access to the live cluster."""
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys
from xml.etree import ElementTree

STAGES = [f"M{i:02}" for i in range(1,6)]


def main(root):
    summary = root/"summary"
    smoke = json.loads((root/"manifest.json").read_text()).get("smoke", False)
    result = json.loads((summary/"verification.json").read_text())
    assert result["benchmark_counts"] == ({"cold":1,"hot":2} if smoke else {"cold":30,"hot":3000})
    assert result["manifest_status"] == "capture-complete"
    assert not result["unstable_warmup"]
    assert json.loads((root/"environment/loop-verification.json").read_text())["iterations"]==1000
    for state in ("cold","hot"):
        counts = result["path_counts"][state]
        for key in ("samples","proxy","inline","native_same_tid","completion_put","completion_get","blocked"):
            assert counts[key]==((1 if state=="cold" else 2) if smoke else 10), (state,key,counts)
        for group in ("G2","G3","G4","G5"):
            count = result["diagnostic_counts"][group][state]
            assert count["attempted"]==count["closed"]==((1 if state=="cold" else 2) if smoke else (30 if state=="cold" else 300))
    counts = Counter()
    with (summary/"audited-samples.jsonl").open() as stream:
        for line in stream:
            row=json.loads(line)
            profile=row["profile"]
            counts[profile,row["round_id"],row["state"]]+=1
            assert row["A"]!=row["B"]
            elapsed=row["durations"]
            if row["verdict"].get("five_closed"):
                assert elapsed["Total"]==sum(elapsed[s] for s in STAGES)
                assert min(elapsed[s] for s in STAGES)>=0
                assert elapsed["B05"]+sum(elapsed[f"B{i:02}"] for i in range(1,5))==elapsed["M04"]
    assert smoke or all(counts["benchmark",i,"cold"]==10 and counts["benchmark",i,"hot"]==1000 for i in (1,2,3))

    with (summary/"sequence-edges.csv").open() as stream:
        edges=list(csv.DictReader(stream))
    for state in ("cold","hot"):
        names=set()
        mmd=(summary/f"{state}-sequence.mmd").read_text()
        assert "sequenceDiagram" in mmd and "T1：yr.get(completion) 返回，结束计时" in mmd
        assert not re.search(r"\b(?:P[1-4]|C[01])\b",mmd)
        for edge in (edge for edge in edges if edge["cold_or_hot"]==state):
            edge_id=edge["edge_id"]
            assert edge_id not in names and re.search(rf"->>[^\n]+: {edge_id} ",mmd)
            names.add(edge_id)
            if edge["measurement_status"]=="NOT_MEASURED":
                assert not edge["mean_ms"] and "未测" in edge["evidence"]
            else:
                assert float(edge["mean_ms"])>0 and int(edge["sample_count"])>0
        arrow_count=sum("->>" in line for line in mmd.splitlines())
        assert arrow_count==len(names)
        svg=summary/f"{state}-sequence.svg"
        ElementTree.parse(svg)
        assert svg.read_text().strip() in (summary/f"{state}-sequence.html").read_text()
        assert svg.read_text().strip() in (summary/"report.html").read_text()
    report=(summary/"report.html").read_text()
    assert not re.search(r'(?:src=|<link[^>]+href=)["\x27]https?://',report)
    print(f"PASS: {sum(counts.values())} 样本，{len(edges)} 条时序横线，两个离线 SVG/HTML")


if __name__=="__main__":
    main(Path(sys.argv[1]))
