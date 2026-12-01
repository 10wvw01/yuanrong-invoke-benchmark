"""Build audit tables from serial samples, native probes and calibrated component logs."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sys
from statistics import mean, stdev

sys.dont_write_bytecode = True

EVENT = re.compile(r"\s*(\d+)/(\d+)\s+(\d+)\.(\d+):\s*yr23_\d+:point_(\w+):\s*(.*)")
GLOG = re.compile(r"^[IWEF](\d{4}) (\d\d:\d\d:\d\d\.\d{6}) (\d+) ([^]]+)\] (\d+),([^]]+)\]")
STAGES = [f"M{i:02}" for i in range(1, 6)]
PY_A = "t0 t1 a_entry gen_start gen_end put_a_start put_a_end invoke_return get_enter decode_start decode_end".split()
PY_B = "p3 p4 get_start get_end loop_start loop_end append_start append_end put_start put_end".split()


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def output_csv(path, rows, fields=None):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fields or list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def span(points, start, end):
    left, right = points.get(start), points.get(end)
    if left is not None and right is not None and right > left:
        return right - left
    return None


def stats(values):
    values = sorted(v / 1e6 for v in values if v is not None)
    n = len(values)

    def quantile(p):
        h = (n - 1) * p
        lo = math.floor(h)
        return values[lo] + (h-lo)*(values[math.ceil(h)]-values[lo])

    metrics = [min(values), mean(values), quantile(.5), quantile(.95), quantile(.99),
               max(values), stdev(values) if n>1 else None] if n else [None]*7
    return {"sample_count":n, **dict(zip("min_ms mean_ms p50_ms p95_ms p99_ms max_ms stddev_ms".split(),metrics))}


def native_by_pid(path, published=None):
    data = defaultdict(list)
    if path.exists():
        with path.open() as stream:
            for line in stream:
                match = EVENT.match(line)
                if match:
                    pid, tid, s, ns, name, fields = match.groups()
                    data[int(pid)].append(dict(pid=int(pid),tid=int(tid),event_name=name,
                        timestamp_ns=int(s)*10**9+int(ns.ljust(9,"0")),
                        **{k:v.strip('"') for k,v in re.findall(r'(\w+)=("[^"]*"|\S+)', fields)}))
    elif published and published.exists():
        for event in read_jsonl(published):
            fields = {key: value for key,value in event.items()
                      if key in ("pid","tid","event_name","timestamp_ns","req","id","msg","body","custom","concurrency")}
            data[fields["pid"]].append(fields)
    return data


def service_log(job):
    data = []
    for name in ("function_proxy","function_agent","function_master"):
        path = job / f"{name}.log"
        if path.exists():
            for line in path.read_text().splitlines():
                match = GLOG.match(line)
                if match:
                    date, clock, tid, file, pid, symbol = match.groups()
                    data.append(dict(raw=line,tid=int(tid),pid=int(pid),component=name,
                                     source_file=file,source_symbol=symbol,date=date,clock=clock))
    return data


def raw_from_log(event, row, year):
    before, after = row.get("clock_before"), row.get("clock_after")
    if not before or not after:
        return None, None
    lower, wall1, raw1 = before
    upper, wall2, raw2 = after
    if wall2 <= wall1 or raw2 <= raw1:
        return None, None
    wall_dt = datetime.strptime(f"{year}{event['date']} {event['clock']}", "%Y%m%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
    wall = int(wall_dt.replace(microsecond=0).timestamp()) * 10**9 + wall_dt.microsecond*1000
    if not wall1 <= wall <= wall2:
        return None, None
    delta = abs((wall2-wall1)-(raw2-raw1))
    if delta > (wall2-wall1)*.001 + 2000:
        return None, None
    raw = raw1 + (wall-wall1)*(raw2-raw1)//(wall2-wall1)
    # Quantization, bracket spread and conservative local slew allowance.
    uncertainty = 1000 + max(lower, upper)//2 + int(min(wall-wall1,wall2-wall)*.001)
    return raw, uncertainty


def record(row, meta, native, logs, run_id, year, driver_pid):
    p = {}
    durations = {"Total":row["duration_ns"]}
    if row["profile"] in ("benchmark", "control", "function-control", "completion-control"):
        return dict(durations=durations, verdict={}, points={}, events=[], window=[], native_count=0, python_count=2, python_clock_count=2)
    for name in PY_A + PY_B + ["driver"]:
        value = row.get(name+"_ns")
        if value and (name not in PY_B or row["b_record_valid"]):
            p[name] = value

    a, b = row["A"], row["B"]
    t0, t1 = p["t0"], p["t1"]
    req, obj = row["request_b"], row["completion_id"]
    selected = [e for pid in (a,b) for e in native[pid] if t0<=e["timestamp_ns"]<=t1]
    matched = {}
    uncertainties = {}

    def event(label, name, pid, start=t0, end=t1, tid=None, **fields):
        if start is None or end is None:
            return
        found = [e for e in selected if e["event_name"]==name and e["pid"]==pid
                 and start<=e["timestamp_ns"]<=end and (tid is None or tid==e["tid"])
                 and all(e.get(k)==v for k,v in fields.items())]
        if len(found)==1:
            matched[label] = found[0]
            p[label] = found[0]["timestamp_ns"]

    for name in ("p1","p2","r3"):
        event(name,name,a,req=req)
    if "p1" in p and "p2" in p:
        for name in ("create_async","create_ready"):
            event(name,name,a,p["p1"],p["p2"])
    if row["state"]=="cold":
        for name in ("runtime_init","runtime_init_end"):
            event(name,name,b,t0,p.get("p2"))
    event("d2","d2",b,p.get("p2"),p.get("p3"))
    for name in ("d3","d4","executor","inline","queued","custom","general"):
        event(name,name,b,p.get("d2"),p.get("p3"),row["b_tid"])
    for name in ("d1","grpcwrite"):
        event(name,name,a,p.get("p2"),p.get("d2"))
    event("stream_serialize","stream_serialize",a,p.get("p2"),p.get("d2"),msg=req+"00",body="4")
    if "stream_serialize" in p:
        p["submit"] = p["stream_serialize"]
    elif "grpcwrite" in p or "d1" in p:
        p["submit"] = p.get("grpcwrite",p.get("d1"))
    event("business_dsget","dsget",b,p.get("get_start"),p.get("get_end"),row["b_tid"],id=row["input_id"])
    event("business_dsget_end","dsget_end",b,p.get("business_dsget"),p.get("get_end"),row["b_tid"])
    event("business_dsput","dsput",b,p.get("put_start"),p.get("put_end"),row["b_tid"],id=row["output_id"])
    if "business_dsput" in p:
        event("business_create","business_create",b,p.get("put_start"),p["business_dsput"],row["b_tid"])
        event("publish_start","u3",b,p["business_dsput"],p.get("put_end"),row["b_tid"])
    event("r2","r2",b,p.get("p4"),t1,row["b_tid"])
    event("completion_dsput","dsput",b,p.get("p4"),p.get("r2",t1),row["b_tid"],id=obj)
    if "completion_dsput" in p:
        event("completion_alloc","completion_alloc",b,p.get("p4"),p["completion_dsput"],row["b_tid"])
        event("completion_put_end","write_buffer_end",b,p["completion_dsput"],p.get("r2",t1),row["b_tid"])
    event("completion_get","get",a,p.get("get_enter"),t1,row["a_tid"],id=obj)
    for name in ("block","wait","wait_end","wait_before_end","get_end"):
        event("a_"+name,name,a,p.get("completion_get"),t1,row["a_tid"])
    event("completion_dsget","dsget",a,p.get("a_wait_before_end"),t1,row["a_tid"],id=obj)
    if "completion_dsget" in p:
        event("completion_dsget_end","dsget_end",a,p["completion_dsget"],t1,row["a_tid"])
    if "r3" in p:
        tid = matched["r3"]["tid"]
        for name in ("small","ready","notify"):
            event(name,name,a,p["r3"],t1,tid,id=obj)

    cold = row["state"]=="cold"
    instance = meta["B"]["instance_id"]
    create_lines = [e for e in logs if f"generate a new instance id({instance})" in e["raw"]]
    create_id = create_lines[0]["raw"].split("|")[-2] if len(create_lines)==1 else None
    filtered = [e for e in logs if re.search(r"(?<![\w-])"+re.escape(req)+r"(?![\w-])",e["raw"])]
    if cold and create_id:
        filtered.extend(e for e in logs if re.search(r"(?<![\w-])"+re.escape(create_id)+r"(?![\w-])",e["raw"]))
    evidence = {}
    log_specs = {
        "px_recv":"|received Invoke instance",
        "px_actor":"|received call request from",
        "px_send":"|send Call instance",
        "px_ack":"|receive Call response from instance",
        "px_result_recv":f"]{req}|received CallResult request from",
        "px_result_send":f"]{req}|send CallResult to local",
    }
    if cold and create_id:
        log_specs.update(create_local="|generate a new instance id", scheduler="|going to schedule instance",
            deploy_local="|start to deploy instance", deploy_send="|send request to agent(",
            deploy_recv="|received a deploy instance(", agent_send="|send StartInstance request to",
            manager_recv="|begin to start runtime(", manager_prepare="|advance to start instanceID(",
            manager_started="|start instance success, instanceID(",
            agent_response="|received start instance response", deploy_response="|deploy instance(",
            init_send="|send init call to instance(", init_result=f"]{create_id}@initcall|received CallResult",
            create_done=f"]{create_id}|request from {instance} is create request")
    for label, text in log_specs.items():
        candidates = [e for e in filtered if text in e["raw"]]
        if len(candidates)==1:
            evidence[label] = candidates[0]
            stamp, err = raw_from_log(candidates[0],row,year)
            if stamp is not None:
                p[label] = stamp
                uncertainties[label] = err

    limits = [p.get(name) for name in ("t0","p1","p2","p3","p4","t1")]
    closed = all(v is not None for v in limits) and all(right>=left for left,right in zip(limits,limits[1:]))
    if closed:
        durations.update(zip(STAGES,(r-l for l,r in zip(limits,limits[1:]))))
        assert sum(durations[key] for key in STAGES)==durations["Total"]
    # Log observations are taken at source statements. Network and actor queue
    # boundaries between statements are included in the observed interval.
    definitions = {
        "PRE01":("driver","a_entry"),"PRE02":("gen_start","gen_end"),"PRE03":("put_a_start","put_a_end"),
        "D03":("p2","submit"),"D04":("submit","px_recv"),"D05":("px_recv","px_send"),
        "D06":("px_send","d2"),"D07":("d2","general"),"D08":("general","p3"),
        "D04-D06":("submit","d2"),"D05_Actor":("px_recv","px_actor"),"DISPATCH":("t0","p3"),
        "B01":("get_start","get_end"),"B02":("loop_start","loop_end"),
        "B03":("append_start","append_end"),"B04":("put_start","put_end"),
        "PUT01":("put_start","business_create"),"PUT02":("business_create","publish_start"),
        "PUT03":("publish_start","put_end"),"DS_GET":("business_dsget","business_dsget_end"),
        "PRODUCTION":("t0","put_end"),"B_COMPLETE":("t0","p4"),
        "R01":("p4","completion_alloc"),"R02":("completion_alloc","completion_put_end"),
        "R03":("r2","px_result_recv"),"R04":("px_result_recv","px_result_send"),
        "R05":("px_result_send","r3"),"R06":("r3","ready"),"R07":("ready","a_wait_before_end"),
        "R08":("completion_dsget","completion_dsget_end"),"R09_INCLUSIVE":("a_get_end","t1"),
        "R09":("decode_start","decode_end"),"R_DECODE_PREP":("a_get_end","decode_start"),
        "R_DECODE_TAIL":("decode_end","t1"),
        "R_SRC_TAIL":("completion_put_end","r2"),"R_FETCH_PREP":("a_wait_before_end","completion_dsget"),
        "R_FETCH_TAIL":("completion_dsget_end","a_get_end"),"R03-R05":("r2","r3"),"A_WAIT":("a_block","a_wait_end"),
    }
    if cold:
        definitions.update({
            "S01":("p1","create_async"),"S02":("create_async","create_local"),
            "S02_LOCAL":("create_local","scheduler"),"S03":("scheduler","deploy_local"),
            "S03_DISPATCH":("deploy_local","deploy_send"),"S04_REQ":("deploy_send","deploy_recv"),
            "S04":("deploy_recv","agent_send"),"S05_REQ":("agent_send","manager_recv"),
            "S05":("manager_recv","manager_prepare"),"S06":("manager_prepare","manager_started"),
            "S06_RESP":("manager_started","agent_response"),"S04_RESP":("agent_response","deploy_response"),
            "S07":("runtime_init","runtime_init_end"),"S07_BOOTSTRAP":("deploy_response","runtime_init"),
            "S07_REG":("runtime_init_end","init_send"),"S08":("init_send","init_result"),
            "S08_READY":("init_result","create_ready"),"S08_NOTIFY":("create_done","create_ready"),
            "S_CREATE":("create_async","create_ready"),"S_READY_INVOKE":("create_ready","p2")})
    for key,(start,end) in definitions.items():
        value = span(p,start,end)
        if value is not None:
            # Split across the wall/RAW domains only with an accepted conversion.
            # Same-format glog to glog spans share the clock offset.
            if (start in uncertainties) != (end in uncertainties):
                if value <= uncertainties.get(start,0)+uncertainties.get(end,0):
                    continue
            if key.startswith("S") and "p1" in p and "p2" in p:
                if not (p["p1"]<=p[start]<p[end]<=p["p2"]):
                    continue
            durations[key] = value
    if closed:
        durations.update(D01=durations["M01"],D02=durations["M02"])
    business = ("B01","B02","B03","B04")
    if all(key in durations for key in business):
        durations["COMPUTE"] = durations["B02"]+durations["B03"]
        durations["DATA"] = durations["B01"]+durations["B04"]
        if closed:
            remaining = durations["M04"]-sum(durations[k] for k in business)
            if remaining>=0:
                durations["B05"] = remaining
    for keys, output in [(("R01","R02","R03-R05","R06","R07","R08","R09"),"R10")]:
        if closed and all(k in durations for k in keys):
            pairs = [(p[definitions[k][0]],p[definitions[k][1]]) for k in keys]
            if all(right<=next_left for (_,right),(next_left,_) in zip(pairs,pairs[1:])):
                durations[output] = durations["M05"]-sum(durations[k] for k in keys)

    proof = dict(five_closed=closed, proxy=all(k in evidence for k in ("px_recv","px_actor","px_send")),
                 result_proxy=all(k in evidence for k in ("px_result_recv","px_result_send")),
                 local_creation=all(k in evidence for k in ("scheduler","deploy_send","deploy_recv","manager_recv",
                                                            "manager_started","init_send","init_result")),
                 inline="inline" in matched, native_same_tid="d2" in matched and matched["d2"]["tid"]==row["b_tid"],
                 queued="queued" in matched, executor=matched.get("executor",{}).get("concurrency"),
                 custom=matched.get("executor",{}).get("custom"),
                 executor_concurrency_1=matched.get("executor",{}).get("concurrency")=="1",
                 executor_builtin=matched.get("executor",{}).get("custom")=="0",
                 completion_put="completion_dsput" in p, completion_get="completion_dsget" in p,
                 data_put="business_dsput" in p, data_get="business_dsget" in p, small="small" in p,
                 blocked="a_block" in p, already_ready=("ready" in p and p["ready"]<=p["get_enter"]))
    context = dict(experiment_version="V2.3",run_id=run_id,round_id=row["round_id"],sample_id=row["sample_id"],
                   experiment_mode="diagnostic",cold_or_hot=row["state"],probe_group=row["profile"],
                   trace_id=row["trace_b"],request_id=req,clock_domain="CLOCK_MONOTONIC_RAW")
    log_events = [dict(context,**e,event_name=name,timestamp_ns=p.get(name),
                       associated_create_request=create_id if name.startswith(("create","manager","deploy","agent","init","scheduler")) else None,
                       source_clock="CLOCK_REALTIME_GLOG_UTC",calibration_error_ns=uncertainties.get(name),
                       instance_id=instance,runtime_id=meta["B"]["runtime_id"],object_id=None)
                  for name,e in evidence.items()]
    full_events = []
    for name in PY_A + PY_B + ["driver"]:
        if name not in p:
            continue
        role = "B" if name in PY_B else "A"
        object_id = (row["input_id"] if name.startswith("get_") and role=="B" else
                     row["output_id"] if name.startswith("put_") and role=="B" else
                     obj if name in ("invoke_return","get_enter","t1") else None)
        full_events.append(dict(context,event_name=name,timestamp_ns=p[name],component="Driver" if name=="driver" else f"Worker {role}",
             pid=driver_pid if name=="driver" else meta[role]["pid"],
             tid=driver_pid if name=="driver" else row[f"{role.lower()}_tid"],
             instance_id=None if name=="driver" else meta[role]["instance_id"],
             runtime_id=None if name=="driver" else meta[role]["runtime_id"],object_id=object_id,
             trace_id=row["trace_a"] if role=="A" else row["trace_b"],
             request_id=row["request_a"] if role=="A" else req))
    python_count = len(full_events)
    python_clock_count = len({event["timestamp_ns"] for event in full_events})
    for label,e in matched.items():
        role = "A" if e["pid"]==a else "B"
        full_events.append(dict(context,**e,measurement_label=label,component=f"Worker {role}",
                               object_id=e.get("id"),instance_id=meta[role]["instance_id"],
                               runtime_id=meta[role]["runtime_id"]))
    matched_ids = {id(value):label for label,value in matched.items()}
    window = [dict(experiment_version="V2.3",run_id=run_id,round_id=row["round_id"],sample_id=row["sample_id"],
                   job_id=row["job_id"],probe_group=row["profile"],cold_or_hot=row["state"],
                   clock_domain="CLOCK_MONOTONIC_RAW",association_label=matched_ids.get(id(e)),
                   **e) for e in selected]
    return dict(durations=durations,verdict=proof,points=p,events=full_events+log_events,window=window,
                native_count=len(selected),python_count=python_count,python_clock_count=python_clock_count,create_request=create_id,
                log_calibration_error_max_ns=max(uncertainties.values(),default=None))


def scan(root, preflight, summary, published_only=False):
    data = []
    for base in (preflight,root):
        if base is None:
            continue
        manifest = json.loads((base/"manifest.json").read_text())
        year = manifest["started"][:4]
        for table in sorted(base.rglob("verified-samples.jsonl")):
            if base == root and preflight is not None and table.is_relative_to(preflight):
                continue
            if "raw" in table.relative_to(base).parts:
                continue
            folder = table.parent
            rows = read_jsonl(table)
            capture = folder/"capture.json"
            if rows[0]["profile"] not in ("benchmark", "control", "function-control", "completion-control") and not capture.exists():
                continue
            native = native_by_pid(folder/"perf-decoded.log" if not published_only else folder/"unpublished",
                                   folder/"native-window.jsonl")
            attrs = folder/"perf-attributes.log"
            group_match = re.search(r"(?m)^yr23_(\d+):", attrs.read_text()) if attrs.exists() else None
            driver_pid = int(group_match[1]) if group_match else None
            jobs = {}
            for path in sorted(folder.glob("job-*/identity.json")):
                meta = json.loads(path.read_text())
                jobs[meta["job_id"]] = (path.parent,meta,service_log(path.parent))
            with (folder/"events.jsonl").open("w") as output, (folder/"native-window.jsonl").open("w") as raw:
                for row in rows:
                    if row["state"]=="warmup":
                        continue
                    job,meta,logs = jobs[row["job_id"]]
                    result = record(row,meta,native,logs,root.name,year,driver_pid)
                    for e in result.pop("window"):
                        print(json.dumps(e,ensure_ascii=False),file=raw)
                    for e in result.pop("events"):
                        print(json.dumps(e,ensure_ascii=False),file=output)
                    data.append(dict(result,experiment_version="V2.3",profile=row["profile"],state=row["state"],
                                     job_id=row["job_id"],sample_id=row["sample_id"],round_id=row["round_id"],
                                     trace_b=row["trace_b"],source=str(job.relative_to(root)),
                                     warmup_stable=meta.get("warmup_stable"),A=row["A"],B=row["B"]))
    with (summary/"audited-samples.jsonl").open("w") as output:
        for value in data:
            print(json.dumps(value,ensure_ascii=False),file=output)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--preflight",type=Path)
    parser.add_argument("--published-only",action="store_true")
    args = parser.parse_args()
    allowed = Path(__file__).resolve().parents[3] / "artifacts/v2.3"
    root = args.root.resolve()
    if root.parent != allowed or not re.fullmatch(r"\d{8}-v23-r[1-9][0-9]*", root.name):
        parser.error("请选择 artifacts/v2.3/<YYYYMMDD>-v23-r<N>/")
    if args.preflight is None and (root/"preflight/manifest.json").is_file():
        args.preflight = root/"preflight"
    if args.preflight is not None:
        args.preflight = args.preflight.resolve()
        if not args.preflight.is_relative_to(root) or args.preflight == root:
            parser.error("预检须位于同一个 V2.3 运行目录中")
    for run in (root, args.preflight):
        if run is None:
            continue
        manifest = json.loads((run/"manifest.json").read_text())
        if manifest.get("experiment_version") != "V2.3" or manifest["status"] != "capture-complete":
            parser.error(f"V2.3 采集尚未完整结束 {run}")
    summary = root/"summary"
    if summary.is_symlink():
        parser.error("summary 须为 V2.3 运行目录内的实际子目录")
    summary.mkdir(exist_ok=True)
    data = scan(root,args.preflight,summary,args.published_only)
    from report import build
    build(root,summary,data,args.preflight)


if __name__=="__main__":
    main()
