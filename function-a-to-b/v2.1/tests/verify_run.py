"""Verify an observed V2.1 run without generating sample data."""
import csv
import json
from pathlib import Path
import sys


root = Path(sys.argv[1])
manifest = json.loads((root/"manifest.json").read_text())
assert manifest["status"] == "PASS" and manifest["preflight"]["valid"] == 10
assert len(manifest["rounds"]) == 3
runtime_ids, instances, pids, object_ids = set(), set(), set(), set()
for idx, counts in enumerate(manifest["rounds"], 1):
    folder = root/f"round-{idx}"
    assert all(counts[key] == 100 for key in
               ("valid","five","m03","m04","m05","get","put","proxy","inline",
                "completion_put","completion_get","same_tid","business_dsget","business_dsput"))
    evidence = json.loads((folder/"runtime-evidence.json").read_text())
    assert not evidence["remaining"]
    assert evidence["order"] == (["diagnostic","benchmark"] if idx == 2 else ["benchmark","diagnostic"])
    for role in ("A","B"):
        process = evidence[role]
        for key, seen in (("pid", pids), ("INSTANCE_ID", instances), ("YR_RUNTIME_ID", runtime_ids)):
            assert process[key] not in seen
            seen.add(process[key])
    for phase, count in (("benchmark",100),("diagnostic",100),("warmup",20),("switch",10)):
        with (folder/f"{phase}.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == count
        for row in rows:
            assert row["validated"] == "True"
            assert (row["input_bytes"],row["output_bytes"]) == ("10240","20480")
            assert int(row["t1_ns"])-int(row["t0_ns"]) == int(row["duration_ns"]) > 0
            for key in ("input_id","output_id","completion_id"):
                assert row[key] not in object_ids
                object_ids.add(row[key])
    for line in (folder/"segments.jsonl").read_text().splitlines():
        row = json.loads(line)
        assert not row["invalid"]
        assert row["verdict"]["executor"] == "1" and row["verdict"]["use_custom"] == "0"
        assert not row["verdict"]["queued"] and not row["verdict"]["small"]
        t = row["timestamps_ns"]
        spans = {"five":("t0","t1"),"m03":("p2","p3"),"m04":("p3","p4"),
                 "get":("b1","b2"),"put":("b5","b6"),"m05":("p4","t1")}
        assert set(row["segments"]) == set(spans)
        for key,(a,b) in spans.items():
            assert sum(row["segments"][key]) == t[b]-t[a]
            assert min(row["segments"][key]) >= 0
print("Verified 10 preflight calls, 600 formal samples, 300 full paths, and 6 independent runtimes.")
