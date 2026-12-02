#!/usr/bin/env python3
"""Verify independent M02/M03 windows and attribute paired spans."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import csv
import gzip
from dataclasses import dataclass, field
import json
from pathlib import Path
from itertools import islice
import re
import struct

from debug_m01 import disjoint, distribution, dump, overlap, subtract, us, write_csv

LINE = re.compile(r"\s*(\d+)/(\d+)\s+(\d+)\.(\d{9}):\s+yr25_m03_\d+:([a-z0-9_]+):\s*(.*)")
REQ = re.compile(r'\brequest="([0-9a-f]{18})"')
SWITCH = re.compile(r"\s*.*?\s+(\d+)\s+\[[-\d]+\]\s+(\d+)\.(\d{9}): PERF_RECORD_SWITCH (IN|OUT)(?: (preempt))?")
LINKS = {"schedule":"submit", "proxy_in":"intf_invoke", "actor_call":"proxy_in",
         "handle_call":"trigger", "process_call":"handle_call", "exec_wrapper":"process_call",
         "go_callback":"exec_wrapper"}
RUNTIME_PKG = "yuanrong.org/kernel/runtime/"
CLIB = "api/go/libruntime/clibruntime/clibruntime.go"
POSIX = "api/go/posixsdk/posixhandler.go"
GO = (
    ("go_callback", RUNTIME_PKG + "libruntime/clibruntime.GoFunctionExecution", CLIB, 2581),
    ("go_meta", RUNTIME_PKG + "libruntime/clibruntime.GoFunctionMeta", CLIB, 2506),
    ("go_type", RUNTIME_PKG + "libruntime/clibruntime.GoInvokeType", CLIB, 2523),
    ("go_args", RUNTIME_PKG + "libruntime/clibruntime.GoArgs", CLIB, 2528),
    ("go_returns", RUNTIME_PKG + "libruntime/clibruntime.GoDataObject", CLIB, 2540),
    ("go_posix", RUNTIME_PKG + "posixsdk.(*posixHandlers).FunctionExecute", POSIX, 228),
    ("go_handler", "(*posixHandlers).CallWithRefsHandler (indirect callsite)", POSIX, 237),
    ("go_business", "yuanrong.org/kernel/runtime/worker.BusinessBCompat",
     "function-a-to-b/v2.5/worker/business.go", 160),
)
PURPOSE = {
    "submit": "按资源条件找调度器，锁内将请求放入队列并通知调度线程",
    "schedule": "从请求队列取出候选，检查取消或降级，并填充实例及路径信息",
    "available": "锁内领取处于可用状态的实例并更新未完成计数",
    "send_invoke": "准备 Invoke 上下文、实例信息及回调",
    "fs_invoke": "转发至 Function System 接口实现",
    "intf_invoke": "构建追踪和 WiredRequest，登记请求并提交消息",
    "proxy_in": "读取 Invoke，转换消息、查询目标 actor 并投递",
    "convert": "从 Invoke 构造 Call，移动参数和返回 ID 并复制选项",
    "actor_call": "在目标 actor 上选择本地派发路径并调用 dispatcher",
    "trigger": "查缓存并准备本地发送，随后调用客户端和登记结果回调",
    "handle_call": "按请求 ID 检查重复，再投递到 B 接收工作线程",
    "process_call": "检查已初始化状态，确认接收并调用执行适配器",
    "exec_wrapper": "构造 C 参数和返回槽，调用 Go trampoline",
    "go_callback": "执行 C 到 Go 对象适配并调用 POSIX hook",
    "go_meta": "把 C 元数据字段转成 Go 字符串和结构",
    "go_type": "把原生调用类型转换为 Go 枚举",
    "go_args": "为 C 入参创建 Go Arg 切片，借用字节指针",
    "go_returns": "创建返回对象描述，转换对象 ID 并保留 native 指针",
    "go_posix": "按 InvokeType 进入已注册的业务 Handler",
    "go_handler": "间接调用预绑定的 CallWithRefsHandler",
    "go_business": "进入业务函数并取得原有 P3 时钟",
}
STAGES = {
    "M02": ("p1", "p2"),
    "M03-A": ("p2", "proxy_in"),
    "Proxy": ("proxy_in", "proxy_send"),
    "M03-B": ("proxy_send", "go_callback"),
    "M03-C": ("go_callback", "p3"),
    "M03-DISPATCH": ("p2", "go_callback"),
    "M03": ("p2", "p3"),
}
STAGE_SPANS = {
    "M02": ("submit", "schedule", "available", "send_invoke"),
    "M03-A": ("send_invoke", "fs_invoke", "intf_invoke"),
    "Proxy": ("proxy_in", "convert", "actor_call", "trigger"),
    "M03-B": ("trigger", "handle_call", "process_call", "exec_wrapper"),
    "M03-C": tuple(row[0] for row in GO),
}
PARENTS = {
    "available": "schedule", "send_invoke": "schedule", "fs_invoke": "send_invoke",
    "intf_invoke": "fs_invoke", "convert": "proxy_in", "trigger": "actor_call",
    "exec_wrapper": "process_call", "go_meta": "go_callback", "go_type": "go_callback",
    "go_args": "go_callback", "go_returns": "go_callback", "go_posix": "go_callback",
    "go_handler": "go_posix", "go_business": "go_handler",
}


@dataclass
class Span:
    name: str
    pid: int
    tid: int
    enter: int
    exit: int
    request: str = ""
    exit_tid: int = 0
    children: list = field(default_factory=list)
    parent: str = ""


def describe(run):
    info = {}
    for role, key, _, _, _, name, file, line in csv.reader(
            (run / "probe-inventory.tsv").read_text().splitlines(), delimiter="\t"):
        info[key] = role, name, file, int(line)
    info.update({key: ("B", name, file, line) for key, name, file, line in GO})
    return info


def decode(run, pids):
    events = defaultdict(list)
    lost, switches = [], defaultdict(list)
    path = run / "perf-decoded.log"
    stream = path.open() if path.exists() else gzip.open(path.with_suffix(".log.gz"), "rt")
    with stream:
        return decode_stream(stream, pids, events, lost, switches)


def decode_stream(stream, pids, events, lost, switches):
    for line in stream:
        if "PERF_RECORD_LOST" in line:
            lost.append(line.strip())
        if "PERF_RECORD_SWITCH" in line:
            switch = SWITCH.match(line)
            if switch:
                tid, sec, ns, direction, preempt = switch.groups()
                switches[int(tid)].append((int(sec)*10**9+int(ns), direction, bool(preempt)))
        match = LINE.match(line)
        if not match:
            continue
        pid, tid, sec, ns, key, body = match.groups()
        if int(pid) in pids:
            req = REQ.search(body)
            events[key].append((int(sec)*10**9+int(ns), int(pid), int(tid), req[1] if req else ""))
    return events, lost, switches


def off_cpu(switches):
    for tid, records in switches.items():
        out = None
        spans = []
        for ns, direction, preempt in sorted(set(records)):
            if direction == "OUT":
                out = ns, preempt
            elif out:
                if out[0] < ns:
                    spans.append((out[0], ns, out[1]))
                out = None
        yield tid, spans


def cpu_time(pieces, span, off):
    if span.tid != span.exit_tid or span.tid not in off:
        return dict(OnCPUUS=None, RunnableUS=None, OtherOffCPUUS=None, BlockedUS=None)
    total = sum(b-a for a,b in pieces)
    runnable = other = 0
    events = off[span.tid]
    for a,b in pieces:
        index = max(0, bisect_left(events, a, key=lambda event: event[0])-1)
        for left,right,preempt in islice(events, index, None):
            if left >= b:
                break
            ns = overlap((a,b),(left,right))
            if preempt:
                runnable += ns
            else:
                other += ns
    return dict(OnCPUUS=us(total-runnable-other), RunnableUS=us(runnable), OtherOffCPUUS=us(other), BlockedUS=None)



def pair(events, inventory):
    spans = defaultdict(list)
    unmatched = Counter()
    for name in inventory:
        stacks = defaultdict(list)
        for ns, pid, tid, request, end in sorted(
                [(*e, False) for e in events[name]] + [(*e, True) for e in events[name+"_end"]]):
            stack = stacks[pid, tid]
            if not end:
                stack.append((ns, request))
            elif stack:
                begin, request = stack.pop()
                spans[name].append(Span(name, pid, tid, begin, ns, request, tid))
            else:
                unmatched[name] += 1
        unmatched[name] += sum(map(len, stacks.values()))
    return spans, {key: n for key, n in unmatched.items() if n}


def unique(items):
    return items[0] if len(items) == 1 else None


def select(spans, begin, end, pid, tid=None, includes=None):
    return unique([s for s in spans if s.pid == pid and begin <= s.enter <= end
                   and (tid is None or s.tid == tid)
                   and (includes is None or s.enter <= includes <= s.exit)])


def go_spans(raw, index, request, pid):
    offset = (index - 1)*320
    if raw[offset:offset+18] != request.encode("ascii"):
        return {}
    spans = {}
    for i, (key, *_) in enumerate(GO):
        start, p1, tid = struct.unpack_from("<QII", raw, offset+24+i*32)
        end, p2, exit_tid = struct.unpack_from("<QII", raw, offset+40+i*32)
        if p1 == p2 == pid and 0 < start < end:
            spans[key] = Span(key, pid, tid, start, end, request, exit_tid)
    return spans


def correlate(data, index, raw, events, spans, ids):
    a, p, b = ids
    request = data["ChildCompletion"].removesuffix("00")
    t0, p3 = data["T0"], data["P3"]
    bounds = {"p3": p3}
    found = go_spans(raw, index, request, b)
    go_callback = found.get("go_callback")
    if go_callback and t0 < go_callback.enter < p3 and go_callback.exit <= data["T1"]:
        bounds["go_callback"] = go_callback.enter
    else:
        found = {}
    submit = unique([s for s in spans["submit"] if s.pid == a and s.request == request and t0 <= s.enter <= p3])
    p2 = unique([e for e in events["p2"] if e[1] == a and e[3] == request and t0 <= e[0] <= p3])
    if submit:
        bounds["p1"] = submit.enter
        found["submit"] = submit
    if p2:
        ns, _, tid, _ = p2
        bounds["p2"] = ns
        for key in ("schedule", "send_invoke"):
            found[key] = select(spans[key], submit.enter if submit else t0, ns, a, tid, ns)
        for key in ("available",):
            parent = found.get("schedule")
            if parent:
                found[key] = select(spans[key], parent.enter, ns, a, tid)
        for key in ("fs_invoke", "intf_invoke"):
            parent = found.get(PARENTS[key])
            if parent:
                found[key] = select(spans[key], ns, parent.exit, a, tid)
    pr = unique([e for e in events["proxy_req"] if e[1] == p and e[3] == request and t0 <= e[0] <= p3])
    if pr:
        handler = select(spans["proxy_in"], t0, pr[0], p, pr[2], pr[0])
        if handler:
            bounds["proxy_in"] = handler.enter
            found["proxy_in"] = handler
            found["convert"] = select(spans["convert"], handler.enter, handler.exit, p, handler.tid)
    trigger = unique([s for s in spans["trigger"] if s.pid == p and s.request == request and t0 <= s.enter <= p3])
    if trigger:
        found["trigger"] = trigger
        found["actor_call"] = select(spans["actor_call"], t0, trigger.enter, p, trigger.tid, trigger.enter)
        send = unique([e for e in events["proxy_send"]
                       if e[1] == p and e[2] == trigger.tid and trigger.enter <= e[0] <= trigger.exit])
        if send:
            bounds["proxy_send"] = send[0]
    if go_callback and "go_callback" in bounds:
        plt = unique([e for e in events["callback_plt"] if e[1] == b and e[2] == go_callback.tid
                      and bounds.get("proxy_send", t0) <= e[0] <= go_callback.enter])
        if plt:
            ns, _, tid, _ = plt
            found["exec_wrapper"] = select(spans["exec_wrapper"], bounds.get("proxy_send", t0), ns, b, tid, ns)
            found["handle_call"] = select(spans["handle_call"], bounds.get("proxy_send", t0), ns, b)
            receiver = found["handle_call"]
            if receiver:
                found["process_call"] = select(spans["process_call"], receiver.enter, ns, b)
    result = {k: Span(s.name, s.pid, s.tid, s.enter, s.exit, s.request, s.exit_tid)
              for k, s in found.items() if s}
    for key, span in result.items():
        parent = result.get(PARENTS.get(key))
        if parent and parent.pid == span.pid and parent.tid == span.tid and (
                parent.enter <= span.enter < span.exit <= parent.exit):
            parent.children.append(span)
            span.parent = parent.name
    return request, bounds, result


def aggregate(run, out):
    out.mkdir(parents=True, exist_ok=True)
    source = run / "rows"
    identity = json.loads((run / "process-identities.json").read_text())
    rows = [json.loads(line) for line in (source / "samples.jsonl").read_text().splitlines()]
    raw = (source / "marks.bin.m03").read_bytes()
    ids = identity["a"]["PID"], identity["proxy_pid"], identity["b"]["PID"]
    info = describe(run)
    inventory = [row[1] for row in csv.reader((run / "probe-inventory.tsv").read_text().splitlines(), delimiter="\t")
                 if row[3] == "pair"]
    events, lost, switches = decode(run, ids)
    native, unmatched = pair(events, inventory)
    scheduler = dict(off_cpu(switches))
    per_stage = defaultdict(list)
    span_rows, row_out, gaps, process_rows, handoffs = [], [], [], [], []
    first_order = ("p1", "p2", "proxy_in", "proxy_send", "go_callback", "p3")
    for index, row in enumerate(rows, 1):
        data = row["data"]
        assert (row["index"] == index and row["sequence"] == index-1 and
                data["Worker"] == identity["a"] and data["Child"] == identity["b"])
        request, bounds, spans = correlate(data, index, raw, events, native, ids)
        observed = [bounds[k] for k in first_order if k in bounds]
        ordered = all(a < b for a, b in zip(observed, observed[1:]))
        sample = dict(SampleID=index, RequestID=request, Phase=row["state"],
                      **{key: bounds.get(key) for key in first_order})
        missing = [key for key in first_order if key not in bounds]
        for stage, (left, right) in STAGES.items():
            interval = ordered and left in bounds and right in bounds
            total = bounds[right]-bounds[left] if interval else None
            sample[stage] = us(total)
            if index > 30 and interval:
                per_stage[stage].append(total)
            if not interval or stage not in STAGE_SPANS:
                continue
            start, end = bounds[left], bounds[right]
            chosen = [spans[k] for k in STAGE_SPANS[stage] if k in spans]
            pieces = {}
            per_process = defaultdict(dict)
            for span in chosen:
                clip = max(span.enter, start), min(span.exit, end)
                if clip[0] >= clip[1]:
                    continue
                pieces[span.name] = subtract(clip, [(s.enter, s.exit) for s in span.children])
                if index > 30:
                    role, function, file, line = info[span.name]
                    per_process[role][span.name] = pieces[span.name]
                    link = LINKS.get(span.name) if not span.parent else None
                    span_rows.append(dict(SampleID=index, RequestID=request, Stage=stage, Process=role,
                                          PID=span.pid, TID=span.tid, ExitTID=span.exit_tid, Event=span.name, Function=function,
                                          File=file, Line=line, SpanID=f"{index}:{span.name}",
                                          ParentSpanID=f"{index}:{span.parent}" if span.parent else "",
                                          SpanLink=f"{index}:{link}" if link in spans else "",
                                          EnterNS=span.enter, ExitNS=span.exit, InclusiveUS=us(clip[1]-clip[0]),
                                          ExclusiveUS=us(sum(b-a for a,b in pieces[span.name])), StageUS=us(total),
                                          **cpu_time(pieces[span.name], span, scheduler)))
            coverage = disjoint(pieces, start, end)
            if index > 30:
                for role, intervals in per_process.items():
                    local = disjoint(intervals, start, end)
                    process_rows.append(dict(SampleID=index, Stage=stage, Process=role,
                                             WallCoveredUS=us(total-local["gap"]), ConcurrentUS=us(local["overlap"])))
                gaps.append(dict(SampleID=index, Stage=stage, TotalUS=us(total),
                                 UnattributedUS=us(coverage["gap"]), ConcurrentUS=us(coverage["overlap"])))
        if ordered and index > 30:
            for label, left, right in (("A scheduler","submit","schedule"),
                                       ("Proxy actor","proxy_in","actor_call"),
                                       ("B receiver","handle_call","process_call"),
                                       ("B executor","process_call","exec_wrapper")):
                if left in spans and right in spans:
                    first, following = spans[left], spans[right]
                    handoffs.append(dict(SampleID=index, RequestID=request, Handoff=label,
                                         FromTID=first.tid, ToTID=following.tid,
                                         FromExitNS=first.exit, ToEnterNS=following.enter,
                                         SignedGapUS=us(following.enter-first.exit)))
        sample["Complete"] = ordered and not missing and all(key in spans for keys in STAGE_SPANS.values() for key in keys)
        sample["MissingBoundaries"] = ",".join(missing)
        row_out.append(sample)
    stage_rows, warmup = [], {}
    for stage in STAGES:
        values = list(map(us, per_stage[stage]))
        stage_rows.append(dict(Stage=stage, Samples=len(values), CoveragePct=len(values)/10,
                               **{key+"US": value for key, value in
                                  (distribution(values) if values else dict.fromkeys(("Mean","P50","P95","P99","Max"))).items()}))
        before = [r[stage] for r in row_out[20:25]]
        after = [r[stage] for r in row_out[25:30]]
        if len(before) == len(after) == 5 and None not in before+after:
            med_a, med_b = sorted(before)[2], sorted(after)[2]
            warmup[stage] = dict(before=med_a, after=med_b, stable=abs(med_b/med_a-1)<=0.05)
        else:
            warmup[stage] = None
    by_function = defaultdict(list)
    for span in span_rows:
        by_function[span["Stage"], span["Process"], span["PID"], span["Event"], span["Function"], span["File"], span["Line"]].append(span)
    summary = []
    def mean_metric(rows, key):
        values = [s[key] for s in rows if s[key] is not None]
        return sum(values)/len(values) if values else None
    for (stage, role, pid, event, function, file, line), rows_for_function in by_function.items():
        stats = distribution([s["ExclusiveUS"] for s in rows_for_function])
        summary.append(dict(Stage=stage, Process=role, PID=pid, Function=function, File=file, Line=line, Purpose=PURPOSE[event],
                            Samples=len(rows_for_function),
                            MeanInclusiveUS=sum(s["InclusiveUS"] for s in rows_for_function)/len(rows_for_function),
                            **{key+"ExclusiveUS": value for key, value in stats.items()},
                            StageContributionPct=100*sum(s["ExclusiveUS"] for s in rows_for_function)/
                            sum(s["StageUS"] for s in rows_for_function),
                            **{k: mean_metric(rows_for_function,k) for k in
                               ("OnCPUUS","RunnableUS","OtherOffCPUUS","BlockedUS")}))
    summary.sort(key=lambda row: (list(STAGES).index(row["Stage"]), -row["MeanExclusiveUS"]))
    write_csv(out/"stage-summary.csv", list(stage_rows[0]), stage_rows)
    write_csv(out/"sample-summary.csv", list(row_out[0]), row_out)
    if handoffs:
        write_csv(out/"handoffs.csv", list(handoffs[0]), handoffs)
    if span_rows:
        write_csv(out/"function-spans.csv", list(span_rows[0]), span_rows)
        write_csv(out/"function-summary.csv", list(summary[0]), summary)
        for stage in ("M02", "M03-A", "Proxy", "M03-B", "M03-C"):
            rows = [r for r in summary if r["Stage"] == stage][:10]
            write_csv(out/(stage.lower().replace("-","")+"-top-functions.csv"), list(summary[0]), rows)
        write_csv(out/"unattributed-time.csv", list(gaps[0]), gaps)
        totals = defaultdict(list)
        for row in process_rows:
            totals[row["Stage"],row["Process"]].append(row)
        process_summary = [dict(Stage=stage, Process=role, Samples=len(rows),
                                MeanWallCoveredUS=mean_metric(rows,"WallCoveredUS"),
                                MeanConcurrentUS=mean_metric(rows,"ConcurrentUS"))
                           for (stage,role),rows in totals.items()]
        write_csv(out/"process-breakdown.csv", list(process_summary[0]), process_summary)
    attributes = (run/"perf-attributes.log").read_text().splitlines()
    clock = [line for line in attributes if line.startswith("yr25_m03_")]
    expected_events = len(info) - len(GO) + len(inventory)
    audit = dict(executed=len(row_out), formal_complete=sum(r["Complete"] for r in row_out[30:]),
                 lost=lost, switch_records=sum(map(len,switches.values())), warmup=warmup, unmatched=unmatched,
                 native_hits={k:len(v) for k,v in events.items()},
                 raw_clock_verified=len(clock)==expected_events and all("clockid: 4" in line for line in clock),
                 probes_clean=not (run/"remaining-probes.txt").read_text().strip())
    formal = row_out[30:]
    audit["stage_boundary_counts"] = {key: len(values) for key, values in per_stage.items()}
    audit["dispatch_closure_count"] = sum(
        all(r[key] is not None for key in ("M03-A","Proxy","M03-B","M03-DISPATCH","M03-C","M03")) and
        abs(r["M03-A"]+r["Proxy"]+r["M03-B"]-r["M03-DISPATCH"]) < 1e-8 and
        abs(r["M03-DISPATCH"]+r["M03-C"]-r["M03"]) < 1e-8 for r in formal
    )
    for phase, subset in (("warmup",row_out[:30]),("formal",formal)):
        folder = run / phase
        folder.mkdir(exist_ok=True)
        with (folder/"samples.jsonl").open("w") as stream:
            for row in subset:
                stream.write(json.dumps(row,ensure_ascii=False)+"\n")
        dump(folder/"verification.json", dict(rows=len(subset), complete=sum(row["Complete"] for row in subset),
                                              observed={key: sum(row[key] is not None for row in subset)
                                                        for key in STAGES}, warmup=warmup if phase=="warmup" else None))
    audit["acquisition_complete"] = (audit["executed"] == 1030 and audit["formal_complete"] == 1000
                                      and audit["dispatch_closure_count"] == 1000 and not lost and not unmatched
                                      and audit["raw_clock_verified"] and audit["probes_clean"])
    dump(run/"event-loss.json", dict(perf_lost_records=lost, unmatched_native_pairs=unmatched))
    dump(run/"verification.json", audit)
    dump(out/"callgraph.json", {k:dict(process=r,function=f,file=p,line=l,parent=PARENTS.get(k))
                               for k,(r,f,p,l) in info.items()})
    return audit


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    print(json.dumps(aggregate(args.run,args.output),ensure_ascii=False))
