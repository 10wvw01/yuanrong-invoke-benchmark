"""Associate events with SDK request IDs, a unique in-flight call and native TIDs."""
from collections import Counter
import json
from pathlib import Path

GROUPS = {
    "m03": "p2 d1 d2 d3 d4 p3",
    "m04": "p3 b1 b2 b3 b4 b5 b6 p4",
    "get": "b1 g1 g2 b2",
    "put": "b5 u1 u2 u3 u4 b6",
    "m05": "p4 r1 r2 r3 r4 r5 t1",
}


def correlate(folder, rows, events, calls, proxy, a_pid, b_pid):
    rows_path = folder / "segments.jsonl"
    events_path = folder / "raw-events.jsonl"
    counts = Counter()
    claimed = set()
    with rows_path.open("x") as result, events_path.open("x") as raw:
        for row in rows:
            t0, t1 = row["t0_ns"], row["t1_ns"]
            request = calls[row["trace_b"]]["request_id"]
            completion = row["completion_id"]
            timestamps = {key.removesuffix("_ns"): value for key,value in row.items()
                          if key.endswith("_ns") and value and key not in ("duration_ns","before_boot_ns")}
            selected = [(i,e) for i,e in enumerate(events) if t0<=e["timestamp_ns"]<=t1]
            points = {}
            def get(name,pid,start=t0,end=t1,tid=None,**fields):
                hits=[e for _,e in selected if e["probe_name"]==name and e["pid"]==pid
                      and start<=e["timestamp_ns"]<=end and (tid is None or e["tid"]==tid)
                      and all(e.get(k)==v for k,v in fields.items())]
                if len(hits)==1:
                    return hits[0]
                return None

            def set_point(key,event):
                if event is not None:
                    timestamps[key]=event["timestamp_ns"]
                    points[key]=event

            for p in ("p1","p2","r3"):
                set_point(p,get(p,a_pid,req=request))
            for p in ("d2","d3","d4","general","executor","inline","queued","custom","gil"):
                set_point(p,get(p,b_pid,end=row["p3_ns"],tid=row["b_tid"]))
            if "p2" in timestamps and "d2" in timestamps:
                for name in ("d1","grpcwrite","grpcbatch"):
                    set_point(name,get(name,a_pid,timestamps["p2"],timestamps["d2"]))
                if "d1" not in timestamps and "grpcwrite" in points:
                    set_point("d1",points["grpcwrite"])
            b_tid=row["b_tid"]
            for name in ("u2","u3","u4","latch","latch_end","copy","seal","seal_end","unlatch"):
                set_point(name,get(name,b_pid,row["b5_ns"],row["b6_ns"],b_tid))
            set_point("business_dsput",get("dsput",b_pid,row["b5_ns"],row["b6_ns"],b_tid,
                                          id=row["output_id"]))
            if "business_dsput" in points:
                set_point("u1",points["business_dsput"])
            set_point("business_dsget",get("dsget",b_pid,row["b1_ns"],row["b2_ns"],b_tid,
                                          id=row["input_id"]))
            if "business_dsget" in points:
                set_point("dsget_end",get("dsget_end",b_pid,timestamps["business_dsget"],row["b2_ns"],b_tid))
            for label,pid,tid,start,end,native_id in (
                ("g",b_pid,b_tid,row["b1_ns"],row["b2_ns"],row["input_id"]),
                ("r",a_pid,row["a_tid"],row["a1_ns"],t1,completion)):
                start_event=get("get",pid,start,end,tid,id=native_id)
                set_point(label+"get",start_event)
                if start_event:
                    begin=start_event["timestamp_ns"]
                    set_point(label+"wait",get("wait",pid,begin,end,tid))
                    set_point(label+"waitend",get("wait_end",pid,begin,end,tid))
                    set_point(label+"1" if label=="g" else "r5",
                              get("wait_before_end",pid,begin,end,tid))
                    set_point(label+"2" if label=="g" else "rgetend",
                              get("get_end",pid,begin,end,tid))
            set_point("r2",get("r2",b_pid,row["r1_ns"],t1,b_tid))
            if "r3" in points:
                thread=points["r3"]["tid"]
                start=timestamps["r3"]
                for name in ("small","ready","notify"):
                    set_point(name,get(name,a_pid,start,t1,thread,id=completion))
                if "notify" in points:
                    set_point("r4",get("r4",a_pid,timestamps["notify"],t1,thread))
                for name in ("scale","scale_end","remove","remove_end","ds_incre","ds_incre_end"):
                    set_point(name,get(name,a_pid,start,timestamps.get("r4",t1),thread))
            segments={}
            invalid=[]
            for group,boundaries in GROUPS.items():
                names=boundaries.split()
                stamps=[timestamps.get(k) for k in names]
                if None in stamps or stamps!=sorted(stamps):
                    invalid.append(group)
                    continue
                seg=[b-a for a,b in zip(stamps,stamps[1:])]
                if group=="m04":
                    seg=[seg[1],seg[3],seg[5],seg[0]+seg[2]+seg[4]+seg[6]]
                segments[group]=seg
                counts[group]+=1
            if all(key in timestamps for key in ("p1","p2","p3","p4")):
                limits=[t0,*[timestamps[k] for k in ("p1","p2","p3","p4")],t1]
                if limits==sorted(limits):
                    segments["five"]=[b-a for a,b in zip(limits,limits[1:])]
                    counts["five"]+=1
            def span(end,start):
                if end in timestamps and start in timestamps and timestamps[end]>=timestamps[start]:
                    return timestamps[end]-timestamps[start]
                return None
            aux={key:span(end,start) for key,end,start in (
                ("create","u2","u1"),("wlatch","latch_end","latch"),("copy","u3","copy"),
                ("seal","seal_end","seal"),("unwlatch","u4","unlatch"),
                ("switch_gil","gil","d4"),("scale","scale_end","scale"),
                ("remove","remove_end","remove"),("blocking_wait","rwaitend","rwait"),
                ("dispatch","p3","t0"),("production","b6","t0"),("b_execution","b6","p3"),
                ("a_get","t1","a1"),("total","t1","t0"),("native_send","d2","grpcwrite"),
                ("dsget","dsget_end","business_dsget"),("ds_incre","ds_incre_end","ds_incre"))}
            for label,pid,tid,begin,end,target in (
                ("completion_create",b_pid,b_tid,row["r1_ns"],timestamps.get("r2",t1),"dsput"),
                ("completion_fetch",a_pid,row["a_tid"],timestamps.get("r5",row["a1_ns"]),t1,"dsget"),
                ("nested_b_ref",b_pid,b_tid,row["r1_ns"],timestamps.get("r2",t1),"gref"),
                ("nested_a_ref",a_pid,row["a_tid"],timestamps.get("r5",row["a1_ns"]),t1,"gref")):
                event=get(target,pid,begin,end,tid,id=(completion if target!="gref" else row["output_id"]))
                set_point(label,event)
                if event:
                    ret_name={"dsput":"u2","dsget":"dsget_end","gref":"gref_end"}[target]
                    ret=get(ret_name,pid,event["timestamp_ns"],end,tid)
                    set_point(label+"_end",ret)
                    aux[label]=span(label+"_end",label)
            for name in ("seal","u4"):
                set_point("completion_"+name,get(name,b_pid,row["r1_ns"],timestamps.get("r2",t1),b_tid))
            set_point("completion_seal_end",get("seal_end",b_pid,row["r1_ns"],timestamps.get("r2",t1),b_tid))
            aux["completion_seal"]=span("completion_seal_end","completion_seal")
            for key in ("input_decode","business_encode","return_encode","return_decode"):
                aux[key]=span(key+"_end",key+"_start")
            completion_put=any(e.get("id")==completion and e["probe_name"]=="dsput"
                               and e["pid"]==b_pid for _,e in selected)
            completion_get=any(e.get("id")==completion and e["probe_name"]=="dsget"
                               and e["pid"]==a_pid for _,e in selected)
            matches=[line for line in proxy if f"{row['trace_b']}|{request}|" in line]
            verdict=dict(proxy=any("received Invoke" in line for line in matches)
                         and any("send Call instance" in line for line in matches),
                         executor=points.get("executor",{}).get("concurrency"),
                         use_custom=points.get("executor",{}).get("custom"),
                         inline="inline" in points, general="general" in points,
                         same_tid="d2" in points and points["d2"]["tid"]==b_tid,
                         queued="queued" in points, small="small" in points,
                         completion_put=completion_put,completion_get=completion_get,
                         business_dsput="business_dsput" in points,
                         business_dsget="business_dsget" in points,
                         blocked="block" in [e["probe_name"] for _,e in selected
                                             if e["pid"]==a_pid and e["tid"]==row["a_tid"]])
            counts["valid"]+=int(not invalid and "five" in segments)
            for key,value in verdict.items():
                if isinstance(value,bool) and value:
                    counts[key]+=1
            context=dict(run_id=folder.parent.name,round_id=row["round_id"],sample_id=row["sample_id"],
                         trace_id=row["trace_b"],request_id=request,completion_id=completion,
                         input_id=row["input_id"],output_id=row["output_id"])
            print(json.dumps(dict(context,segments=segments,invalid=invalid,aux=aux,
                                  verdict=verdict,timestamps_ns=timestamps)),file=result)
            for i,e in selected:
                claimed.add(i)
                print(json.dumps(dict(context,**e,runtime_id=calls[row["trace_a" if e["pid"]==a_pid
                                                                     else "trace_b"]]["runtime_id"],
                                      object_id=e.get("id"),clock_source="CLOCK_MONOTONIC_RAW")),file=raw)
            py_names=("t0","a0","a1","t1","p3","b1","b2","b3","b4","b5","b6","p4","r1")
            measured=tuple(k for k in timestamps if k.endswith(("_start","_end")) and
                           k.split("_")[0] in ("input","business","return"))
            for name in py_names + measured:
                runtime = calls[row["trace_a" if name in ("t0","a0","a1","t1","return_decode_start","return_decode_end") else "trace_b"]]
                object_id = (row["input_id"] if name in ("b1","b2") else
                             row["output_id"] if name in ("b5","b6") else None)
                print(json.dumps(dict(context,probe_name=name,timestamp_ns=timestamps[name],
                                      pid=runtime["pid"],tid=row["a_tid" if runtime["pid"]==a_pid else "b_tid"],
                                      runtime_id=runtime["runtime_id"],object_id=object_id,
                                      clock_source="CLOCK_MONOTONIC_RAW")),file=raw)
    counts["native_parsed"]=len(events)
    counts["native_outside_formal_windows"]=len(events)-len(claimed)
    return dict(counts)
