"""Verify the captured V2.3 deliverables without access to the live cluster."""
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
    result = json.loads((summary/"verification.json").read_text())
    assert result["benchmark_counts"] == {"cold":30,"hot":3000}
    assert result["manifest_status"] == "capture-complete"
    assert not result["unstable_warmup"]
    manifest = json.loads((root/"manifest.json").read_text())
    loop = json.loads((root/"environment/loop-verification.json").read_text())
    assert manifest["experiment_version"] == "V2.3" and manifest["parent_version"] == "V2.2"
    assert manifest["code_commit"] == manifest["environment"]["git_commit"]
    assert re.fullmatch(r"[0-9a-f]{40}", manifest["code_commit"])
    assert manifest["experiment_variant"] == "loop20000"
    assert manifest["baseline_loop_iterations"] == 1000
    assert manifest["baseline_commit"] == "0c9e95575fce80862771196aa5d86d3c29118935"
    assert manifest["baseline_run"] == "artifacts/v2.2/20261201-v22-r1/"
    assert loop["check"] == "PASS" and loop["iterations"] == manifest["loop_iterations"] == 20000
    assert loop["total"] == manifest["expected_loop_total"] == 200010000
    for state in ("cold","hot"):
        counts = result["path_counts"][state]
        for key in ("samples","five_closed","proxy","result_proxy","inline","native_same_tid",
                    "executor_concurrency_1","executor_builtin","data_put","data_get",
                    "completion_put","completion_get","blocked"):
            assert counts[key]==10, (state,key,counts)
        if state == "cold":
            assert counts["local_creation"] == 10
        for group in ("G2","G3","G4","G5"):
            count = result["diagnostic_counts"][group][state]
            assert count["attempted"]==count["closed"]==(30 if state=="cold" else 300)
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
    profiles = ("benchmark", "basic", "function-system", "data-system", "completion",
                "control", "function-control", "completion-control")
    expected = Counter({(profile, round_id, state): (
                        10 if state == "cold" else 1000 if profile == "benchmark" else 100)
                        for profile in profiles for round_id in (1, 2, 3) for state in ("cold", "hot")})
    expected.update({("path", 1, "cold"): 10, ("path", 1, "hot"): 10})
    assert counts == expected, counts
    with (summary/"probe-overhead.csv").open() as stream:
        controls = {"G2": "G0-control", "G3": "G0-control-G3",
                    "G4": "G0-control", "G5": "G0-control-G5"}
        overhead = list(csv.DictReader(stream))
        assert len(overhead) == 32
        for row in overhead:
            assert row["control_group"] == controls[row["probe_group"]]
            assert int(row["control_n"]) == int(row["diag_n"]) == (
                (10 if row["cold_or_hot"] == "cold" else 100) * (3 if row["round_id"] == "all" else 1))
    with (summary/"loop-comparison.csv").open() as stream:
        comparison = csv.DictReader(stream)
        assert comparison.fieldnames == ["指标", "V2.2（1000次）", "V2.3（20000次）", "增量", "增幅"]
        assert len(list(comparison)) == 20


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
