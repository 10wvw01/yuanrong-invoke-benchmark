#!/usr/bin/env python3
"""Verify and attribute the one DebugM01 capture using integer raw-clock nanoseconds."""
import argparse
import bisect
import collections
import csv
import gzip
import json
import re
import statistics
import struct
from dataclasses import dataclass, field
from pathlib import Path

EVENT = re.compile(r"^\s*(\d+)/(\d+)\s+(\d+)\.(\d{9}):\s+(\S+):\s*(.*)")
REQUEST = re.compile(r'\brequest="([0-9a-f]{18})"')
SWITCH = re.compile(r":(\d+) \[\d+\] (\S+) ==> .*?:(\d+) \[\d+\]")
WAKE = re.compile(r":(\d+) \[\d+\] CPU:")
FUTEX_OP = re.compile(r"\bop=(FUTEX_[A-Z_0-9]+)")
GO_PACKAGE = "yuanrong.org/kernel/runtime/libruntime/"
GO_CLIB = "api/go/libruntime/clibruntime/clibruntime.go"
GO = (
    ("go_sdk", "-", GO_PACKAGE + "libruntimesdkimpl.(*libruntimeSDKImpl).InvokeByFunctionName",
     "api/go/libruntime/libruntimesdkimpl/libruntimesdkimpl.go", 51),
    ("go_invoke", "go_sdk", GO_PACKAGE + "clibruntime.InvokeByFunctionName", GO_CLIB, 912),
    ("go_meta", "go_invoke", GO_PACKAGE + "clibruntime.cFunctionMeta", GO_CLIB, 1905),
    ("go_args", "go_invoke", GO_PACKAGE + "clibruntime.cArgs", GO_CLIB, 1940),
    ("go_options", "go_invoke", GO_PACKAGE + "clibruntime.cInvokeOptions", GO_CLIB, 2028),
    ("go_cgo", "go_invoke", GO_PACKAGE + "clibruntime._Cfunc_CInvokeByFunctionName", GO_CLIB, 924),
)
FUNCTION_PURPOSE = {'go_sdk': '接收 A 发起的按函数名调用，转交 Go 的 C ABI 封装。',
 'go_invoke': '依次转换元数据、参数和选项，调用原生接口并处理返回值与临时资源。',
 'go_meta': '把 handler、函数 ID 等元数据转换成 C 结构和 C 字符串。',
 'go_args': '构建 C 参数数组，借用 ref1 字节指针，并单独转换嵌套对象 ID。',
 'go_options': '将 CPU、内存、trace ID、委托环境等选项转换成 C 结构。',
 'go_cgo': '通过生成的 CGO 包装器从 Go 进入原生 C ABI。',
 'c_api': '接收 C 参数，构建 C++ 对象，查找当前 Runtime 并调用原生提交方法。',
 'c_meta': '把 C 元数据字段转换为 C++ 字符串和 FunctionMeta。',
 'c_args': '分配 C++ 参数对象，复制 ref1 的标识符字节，并构建嵌套 ID 集合。',
 'c_options': '把 C 选项转换为 C++ InvokeOptions，包括 trace ID 和委托环境键值。',
 'invoke': '生成请求和返回对象 ID，创建 InvokeSpec，校验参数并启动依赖解析。',
 'check': '校验 InvokeSpec 中的并发、资源与调度选项。',
 'preprocess': '整理嵌套引用、检查参数大小，并把对象引用绑定到请求。',
 'incref': '确认 ref1 对象存在并增加本地引用计数。',
 'add_return': '在本地对象存储登记 B 调用的返回对象占位。',
 'push': '把 InvokeSpec 登记到请求管理器，供之后跟踪请求。',
 'resolve': '查找 ref1 等前置依赖并注册就绪回调。',
 'ready': '检查 ref1 的就绪状态。对象已就绪时直接触发回调。',
 'on_ready': '收到依赖完成通知后，将提交闭包交给派发线程池。',
 'enqueue': '在队列锁保护下放入闭包，然后通知线程池。',
 'dispatch': '在派发线程上接续引用检查、请求构建和任务提交。',
 'put_ref': '遍历入参的嵌套引用，检查对象是否已可通过 DataSystem 使用。',
 'also_put': '遍历嵌套对象 ID 集合，对每个对象调用 DoPutToDS。',
 'do_put': '检查对象的存储状态，已在 DataSystem 时提前返回，否则按状态处理。',
 'build_request': '构建 protobuf 请求并填入函数元数据、ref1、嵌套引用和请求 ID。',
 'submit_adaptor': '判断别名和函数组分支，将普通无状态调用交给 TaskSubmitter。'}
BASELINE_US = 144.74031633333334


@dataclass
class Span:
    event: str
    tid: int
    exit_tid: int
    enter: int
    exit: int
    parent: "Span | None" = None
    children: list = field(default_factory=list)


def dump(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def write_csv(path, columns, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def load_manifest():
    path = Path(__file__).resolve().parent.parent / "probes/m01-functions.tsv"
    manifest = {key: (parent, name, file, line) for key, parent, name, file, line in GO}
    for row in csv.reader(path.read_text().splitlines()[1:], delimiter="\t"):
        key, _, parent, name, file, line = row
        manifest[key] = parent, name, file, int(line)
    return manifest


def compact_perf(source, run):
    """Keep the raw binary separately. Build a text view with the events used by this analysis."""
    rows = [json.loads(line) for line in (run / "rows/samples.jsonl").read_text().splitlines()]
    initial = rows[0]["data"]
    process_ids = {initial["Worker"]["PID"], initial["Child"]["PID"]}
    tids = set(map(int, (run / "native-tids.txt").read_text().split()))
    sample_starts = [row["data"]["T0"] for row in rows]
    for phase in ("warmup", "formal"):
        (run / phase).mkdir(exist_ok=True)
    with (source.open() as lines, gzip.open(run / "perf-decoded.log.gz", "wt") as compact,
          gzip.open(run / "warmup/perf-decoded.log.gz", "wt") as warmup,
          gzip.open(run / "formal/perf-decoded.log.gz", "wt") as formal):
        for line in lines:
            if "PERF_RECORD_LOST" in line:
                compact.write(line)
                continue
            match = EVENT.match(line)
            if not match:
                continue
            pid, tid, seconds, nanos, event, payload = match.groups()
            if event.startswith("yr25_") or event.startswith("syscalls:"):
                keep = int(pid) in process_ids
            elif event == "sched:sched_switch":
                switch = SWITCH.search(payload)
                keep = switch is not None and (int(switch[1]) in tids or int(switch[3]) in tids)
            elif event == "sched:sched_wakeup":
                wake = WAKE.search(payload)
                keep = wake is not None and int(wake[1]) in tids
            else:
                keep = False
            if not keep:
                continue
            compact.write(line)
            ns = int(seconds) * 10**9 + int(nanos)
            index = bisect.bisect_right(sample_starts, ns) - 1
            if index >= 0 and ns <= rows[index]["data"]["T1"]:
                (warmup if index < 30 else formal).write(line)


def decode(run, pid, relevant_tids):
    """Collect A's native probes and scheduler events for threads seen on its probe edges."""
    decoded = run / "perf-decoded.log"
    if decoded.exists():
        open_log = decoded.open
    else:
        open_log = lambda: gzip.open(decoded.with_suffix(".log.gz"), "rt")
    probes = collections.defaultdict(list)
    off_start = {}
    wake = {}
    off = collections.defaultdict(list)
    futex_start = {}
    futex = collections.defaultdict(list)
    lost = []
    with open_log() as lines:
        for line in lines:
            if "PERF_RECORD_LOST" in line or " events lost" in line:
                lost.append(line.rstrip())
            match = EVENT.match(line)
            if not match:
                continue
            process, tid, seconds, nanos, event, payload = match.groups()
            ns = int(seconds) * 10**9 + int(nanos)
            tid = int(tid)
            if event.startswith("yr25_") and int(process) == pid:
                key = event.split(":", 1)[1]
                request = REQUEST.search(payload)
                probes[key].append((ns, tid, request[1] if request else None))
            if event == "sched:sched_switch":
                switch = SWITCH.search(payload)
                if not switch:
                    raise ValueError(f"cannot decode sched_switch: {line.rstrip()}")
                prev, state, next_tid = switch.groups()
                prev, next_tid = int(prev), int(next_tid)
                if prev and (relevant_tids is None or prev in relevant_tids):
                    off_start[prev] = (ns, "runnable" if state.startswith("R") else "blocked")
                if next_tid in off_start:
                    start, reason = off_start.pop(next_tid)
                    woken = wake.pop(next_tid, None)
                    if reason == "blocked" and woken is not None and start < woken < ns:
                        off[next_tid].extend(((start, woken, "blocked"), (woken, ns, "runnable")))
                    else:
                        off[next_tid].append((start, ns, reason))
            if event == "sched:sched_wakeup":
                match = WAKE.search(payload)
                if match and int(match[1]) in off_start:
                    wake.setdefault(int(match[1]), ns)
            if event == "syscalls:sys_enter_futex" and int(process) == pid:
                operation = FUTEX_OP.search(payload)
                if operation and operation[1] in {
                    "FUTEX_WAIT", "FUTEX_LOCK_PI", "FUTEX_WAIT_BITSET", "FUTEX_WAIT_REQUEUE_PI", "FUTEX_LOCK_PI2"
                }:
                    futex_start[tid] = ns
            if event == "syscalls:sys_exit_futex" and tid in futex_start:
                futex[tid].append((futex_start.pop(tid), ns))
    return probes, off, futex, lost


def pairs(probes, names):
    output = {}
    for key in names:
        stacks = collections.defaultdict(list)
        found = collections.defaultdict(list)
        events = [(ns, tid, False) for ns, tid, _ in probes[key]]
        events += [(ns, tid, True) for ns, tid, _ in probes[key + "_end"]]
        for ns, tid, exiting in sorted(events):
            if not exiting:
                stacks[tid].append(ns)
            elif stacks[tid]:
                found[tid].append(Span(key, tid, tid, stacks[tid].pop(), ns))
        output[key] = {tid: sorted(spans, key=lambda span: span.enter) for tid, spans in found.items()}
    return output


def points(probes, key, start, end, request):
    return [(ns, tid) for ns, tid, req in probes[key] if start <= ns <= end and req == request]


def go_spans(raw, index, pid):
    spans = {}
    for i, (key, *_) in enumerate(GO):
        endpoints = [struct.unpack_from("<QIIII", raw, ((index - 1) * 12 + 2 * i + phase) * 24)
                     for phase in (0, 1)]
        (start, enter_pid, tid, entry_sample, entry_id), (end, exit_pid, exit_tid, exit_sample, exit_id) = endpoints
        if not (0 < start < end and enter_pid == exit_pid == pid and
                entry_sample == exit_sample == index and (entry_id, exit_id) == (2 * i, 2 * i + 1)):
            raise ValueError(f"missing or invalid Go pair {key}")
        spans[key] = Span(key, tid, exit_tid, start, end)
    return spans


def collect_spans(raw, index, pid, start, p1, submit_tid, probes, native, manifest):
    spans = go_spans(raw, index, pid)
    if spans["go_sdk"].enter < start:
        raise ValueError("SDK entry precedes T0")
    native_call = spans["go_cgo"]
    candidates = [span for span in native["c_api"].get(native_call.tid, ())
                  if native_call.enter <= span.enter < span.exit <= native_call.exit]
    if not candidates and native_call.tid != native_call.exit_tid:
        candidates = [span for thread in native["c_api"].values() for span in thread
                      if native_call.enter <= span.enter < span.exit <= native_call.exit]
    if len(candidates) != 1:
        raise ValueError(f"expected one c_api pair, got {len(candidates)}")
    spans["c_api"] = candidates[0]
    candidates = [span for span in native["dispatch"].get(submit_tid, ())
                  if start <= span.enter <= p1 <= span.exit]
    if len(candidates) != 1:
        raise ValueError(f"expected one dispatch pair on P1 thread, got {len(candidates)}")
    spans["dispatch"] = candidates[0]
    for key, (parent, *_) in manifest.items():
        if key in spans:
            continue
        enclosing = spans[parent]
        candidates = [span for span in native[key].get(enclosing.tid, ())
                      if enclosing.enter <= span.enter < span.exit <= enclosing.exit]
        if len(candidates) != 1:
            raise ValueError(f"expected one {key} pair under {parent}, got {len(candidates)}")
        spans[key] = candidates[0]

    # Native pairs are reused for matching, so copy them before constructing this sample's tree.
    spans = {key: Span(span.event, span.tid, span.exit_tid, span.enter, span.exit)
             for key, span in spans.items()}
    for key, span in spans.items():
        parent = spans.get(manifest[key][0])
        if parent is not None:
            if not parent.enter <= span.enter < span.exit <= parent.exit:
                raise ValueError(f"{key} is outside {parent.event}")
            span.parent = parent
            parent.children.append(span)
    if spans["enqueue"].enter > spans["dispatch"].enter:
        raise ValueError("dispatch callback precedes enqueue entry")
    if not spans["submit_adaptor"].enter < p1 < spans["submit_adaptor"].exit:
        raise ValueError("P1 is outside InvokeAdaptor::SubmitFunction")
    return spans


def subtract(interval, children):
    start, end = interval
    if end <= start:
        return []
    pieces = []
    for left, right in sorted(children):
        if start < min(left, end):
            pieces.append((start, min(left, end)))
        start = max(start, right)
        if start >= end:
            break
    if start < end:
        pieces.append((start, end))
    return pieces


def overlap(left, right):
    return max(0, min(left[1], right[1]) - max(left[0], right[0]))


def exclusive(span, start, end):
    return subtract((max(start, span.enter), min(end, span.exit)),
                    [(child.enter, child.exit) for child in span.children])


def scheduler(pieces, span, off, futex):
    if span.tid != span.exit_tid:
        return {name: None for name in ("OnCPU", "Runnable", "FutexBlocked", "OtherBlocked")}
    totals = dict(OnCPU=sum(b - a for a, b in pieces), Runnable=0, FutexBlocked=0, OtherBlocked=0)
    intervals = off.get(span.tid, ())
    futex_intervals = futex.get(span.tid, ())
    for a, b in pieces:
        index = bisect.bisect_left(intervals, a, key=lambda interval: interval[0])
        for left, right, reason in intervals[max(index - 1, 0):]:
            if left >= b:
                break
            intersection = (max(a, left), min(b, right))
            duration = max(0, intersection[1] - intersection[0])
            totals["OnCPU"] -= duration
            if reason == "runnable":
                totals["Runnable"] += duration
            else:
                in_futex = sum(overlap(intersection, interval) for interval in futex_intervals)
                totals["FutexBlocked"] += in_futex
                totals["OtherBlocked"] += duration - in_futex
    return totals


def disjoint(pieces, start, end):
    changes = collections.defaultdict(list)
    for key, intervals in pieces.items():
        for a, b in intervals:
            changes[a].append((key, 1))
            changes[b].append((key, -1))
    active = collections.Counter()
    durations = collections.Counter()
    changes[end]
    previous = start
    for ns, events in sorted(changes.items()):
        owners = [key for key, count in active.items() if count]
        owner = owners[0] if len(owners) == 1 else ("overlap" if owners else "gap")
        durations[owner] += ns - previous
        for key, delta in events:
            active[key] += delta
        previous = ns
    return durations


def percentile(values, q):
    ordered = sorted(values)
    low, fraction = divmod((len(ordered) - 1) * q, 100)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * fraction / 100


def distribution(values):
    return {"Mean": statistics.mean(values), **{f"P{q}": percentile(values, q) for q in (50, 95, 99)},
            "Max": max(values)}


def us(ns):
    return None if ns is None else ns / 1000


def run_analysis(run, out):
    out.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    rows_path = run / "rows"
    rows = [json.loads(line) for line in (rows_path / "samples.jsonl").read_text().splitlines()]
    raw = (rows_path / "marks.bin.m01").read_bytes()
    first = rows[0]["data"]
    pid = first["Worker"]["PID"]
    tids = {struct.unpack_from("<I", raw, offset + 12)[0] for offset in range(0, len(raw), 24)}
    # Native dispatcher TIDs can be learned from a compact filtered probe log when packaging.
    tid_file = run / "native-tids.txt"
    if tid_file.exists():
        tids.update(map(int, tid_file.read_text().split()))
    else:
        tids = None
    probes, off, futex, lost = decode(run, pid, tids)
    diagnostic_entries = sorted(ns for ns, _, _ in probes["get_rt"])
    benchmarks = collections.defaultdict(list)
    bench_text = (run / "debug-go-overhead.txt").read_text()
    for name, value in re.findall(r"Benchmark(\w+)-\d+\s+\d+\s+([\d.]+) ns/op", bench_text):
        benchmarks[name].append(float(value))
    native = pairs(probes, set(manifest) - {key for key, *_ in GO})
    attributes = (run / "perf-attributes.log").read_text().splitlines()
    inventory = (run / "probe-inventory.txt").read_text().split()
    observed = [line for line in attributes if line.startswith(("yr25_", "sched:", "syscalls:"))]
    clock_ok = len(observed) == len(inventory) + 4 and all(
        line.endswith("use_clockid: 1, clockid: 4") for line in observed
    )
    clean = not (run / "remaining-probes.txt").read_text().strip()
    faults = []
    counts = collections.Counter()
    boundary_counts = collections.Counter()
    go_counts = collections.Counter()
    span_rows, sample_rows = [], []
    queue = []
    extra_probe_hits = []
    phase_rows = {"warmup": [], "formal": []}
    for index, row in enumerate(rows, 1):
        data = row["data"]
        start = data["T0"]
        request = data["ChildCompletion"].removesuffix("00")
        p1_hits = points(probes, "p1", start, data["P3"], request)
        p2_hits = points(probes, "p2", start, data["P3"], request)
        phase = "warmup" if index <= 30 else "formal"
        phase_rows[phase].append(row)
        item = dict(SampleID=index, Phase=phase, PID=pid, T0=start, P1=None, P2=None, P1TID=None,
                    RequestID=request, M01US=None, FunctionCoveredUS=None, UnattributedUS=None,
                    ConcurrentUS=None, Complete=False)
        try:
            if row["index"] != index or row["sequence"] != index - 1 or row["state"] != phase:
                raise ValueError("sample sequence or phase mismatch")
            if (data["Worker"], data["Child"], row["b_start_ticks"]) != (
                    first["Worker"], first["Child"], rows[0]["b_start_ticks"]):
                raise ValueError("A/B runtime identity changed")
            go_spans(raw, index, pid)
            go_counts[phase] += 1
            if len(p1_hits) != 1:
                raise ValueError(f"P1/P2 hit count {len(p1_hits)}/{len(p2_hits)}")
            p1, dispatch_tid = p1_hits[0]
            item.update(P1=p1, P1TID=dispatch_tid, M01US=us(p1 - start))
            boundary_counts[phase] += 1
            if len(p2_hits) != 1:
                raise ValueError(f"P1/P2 hit count {len(p1_hits)}/{len(p2_hits)}")
            p2, _ = p2_hits[0]
            if not start < p1 < p2 < data["P3"] < data["P4"] < data["T1"]:
                raise ValueError("T0/P1/P2/P3/P4/T1 out of order")
            item.update(P1=p1, P2=p2, P1TID=dispatch_tid, M01US=us(p1 - start))
            spans = collect_spans(raw, index, pid, start, p1, dispatch_tid, probes, native, manifest)
            pieces = {key: exclusive(span, start, p1) for key, span in spans.items()}
            durations = disjoint(pieces, start, p1)
            item.update(FunctionCoveredUS=us(p1 - start - durations["gap"]),
                        UnattributedUS=us(durations["gap"]), ConcurrentUS=us(durations["overlap"]),
                        Complete=True)
            queue.append(dict(SampleID=index, EnqueueThread=spans["enqueue"].tid,
                              DispatchThread=dispatch_tid, EnqueueEnterNS=spans["enqueue"].enter,
                              EnqueueExitNS=spans["enqueue"].exit, DispatchEnterNS=spans["dispatch"].enter,
                              HandoffUS=us(spans["dispatch"].enter - spans["enqueue"].exit)))
            if phase == "formal":
                extra_probe_hits.append(bisect.bisect_left(diagnostic_entries, p1) -
                                        bisect.bisect_left(diagnostic_entries, start))
                for key, span in spans.items():
                    parent, name, file, line = manifest[key]
                    clipped = max(0, min(p1, span.exit) - max(start, span.enter))
                    own = sum(b - a for a, b in pieces[key])
                    times = scheduler(pieces[key], span, off, futex)
                    span_rows.append(dict(SampleID=index, PID=pid, TID=span.tid, ExitTID=span.exit_tid,
                                          RequestID=request, Event=key, Function=name, File=file, Line=line,
                                          SpanID=f"{index}:{key}", ParentSpanID=f"{index}:{parent}" if span.parent else "",
                                          EnterNS=span.enter, ExitNS=span.exit, InclusiveUS=us(span.exit - span.enter),
                                          ExclusiveUS=us(sum(b - a for a, b in exclusive(span, span.enter, span.exit))),
                                          M01InclusiveUS=us(clipped), M01ExclusiveUS=us(own),
                                          UnambiguousM01US=us(durations[key]),
                                          **{f"M01{k}US": us(v) for k, v in times.items()}))
            counts[phase] += 1
        except ValueError as error:
            faults.append({"sample": index, "reason": str(error)})
        sample_rows.append(item)
    for phase, records in phase_rows.items():
        path = run / phase
        path.mkdir(exist_ok=True)
        with (path / "samples.jsonl").open("w") as output:
            for row in records:
                output.write(json.dumps(row, separators=(",", ":")) + "\n")
    formal = [row for row in sample_rows if row["Phase"] == "formal"]
    warmup = [row for row in sample_rows if row["Phase"] == "warmup"]
    m01 = [row["M01US"] for row in formal if row["M01US"] is not None]
    warm_m01 = [row["M01US"] for row in warmup]
    medians = [statistics.median(warm_m01[a:b]) if len(warm_m01[a:b]) == b - a
               and None not in warm_m01[a:b] else None for a, b in ((20, 25), (25, 30))]
    difference = abs(medians[1] / medians[0] - 1) if None not in medians else None
    valid = clean and clock_ok and not lost and len(rows) == 1030 and counts["formal"] == 1000 and counts["warmup"] == 30
    diagnostics = dict(valid=valid, executed=len(rows), complete=dict(counts), p1_complete=dict(boundary_counts),
                       go_pairs_complete=dict(go_counts), clock_verified=clock_ok,
                       probes_clean=clean, lost_events=lost, faults=faults,
                       warmup_last_two_medians_us=medians, warmup_relative_difference=difference,
                       warmup_stable=difference is not None and difference <= 0.05,
                       formal_m01=distribution(m01) if m01 else None, baseline_mean_us=BASELINE_US,
                       probe_hits_a={key: len(values) for key, values in probes.items()})
    dump(run / "verification.json", diagnostics)
    observed_mean = statistics.mean(m01) if m01 else None
    dump(out / "probe-overhead.json", dict(
        go_ns_per_operation={name: dict(values=values, median=statistics.median(values))
                             for name, values in benchmarks.items()},
        baseline_mean_us=BASELINE_US, observed_mean_us=observed_mean,
        relative_change=observed_mean / BASELINE_US - 1 if observed_mean is not None else None,
        matched_control=False, native_probe_overhead_us=None,
        discarded_string_constructor_probe_mean_entries_per_complete_formal_sample=(
            statistics.mean(extra_probe_hits) if extra_probe_hits else None
        ),
    ))
    dump(out / "callgraph.json", {key: dict(parent=parent, function=name, file=file, line=line)
                                 for key, (parent, name, file, line) in manifest.items()})
    write_csv(out / "sample-summary.csv", list(sample_rows[0]), sample_rows)
    if queue:
        write_csv(out / "handoff.csv", list(queue[0]), queue)
    if span_rows:
        write_csv(out / "function-spans.csv", list(span_rows[0]), span_rows)
        function_rows = []
        for key, (_, name, file, line) in manifest.items():
            spans = [span for span in span_rows if span["Event"] == key]
            result = dict(Event=key, Function=name, File=file, Line=line, Samples=len(spans))
            for metric in ("Inclusive", "Exclusive", "M01Inclusive", "M01Exclusive"):
                result.update({f"{stat}{metric}US": value for stat, value in
                               distribution([span[f"{metric}US"] for span in spans]).items()})
            for metric in ("UnambiguousM01", "M01OnCPU", "M01Runnable", "M01FutexBlocked", "M01OtherBlocked"):
                values = [span[f"{metric}US"] for span in spans if span[f"{metric}US"] is not None]
                result[f"Mean{metric}US"] = statistics.mean(values) if values else None
            result["SchedulerSamples"] = sum(span["M01OnCPUUS"] is not None for span in spans)
            complete_m01_mean = statistics.mean(row["M01US"] for row in formal if row["Complete"])
            result["M01ExclusivePct"] = 100 * result["MeanM01ExclusiveUS"] / complete_m01_mean
            result["UnambiguousM01Pct"] = 100 * result["MeanUnambiguousM01US"] / complete_m01_mean
            function_rows.append(result)
        by_entry_order = []
        dispatcher = False
        for index, result in enumerate(function_rows, 1):
            key = result["Event"]
            dispatcher = dispatcher or key == "dispatch"
            by_entry_order.append(dict(EntryOrder=index, ThreadRole="dispatch" if dispatcher else "caller",
                                       ParentEvent=manifest[key][0], Purpose=FUNCTION_PURPOSE[key], **result))
        write_csv(out / "function-execution-order.csv", list(by_entry_order[0]), by_entry_order)
        function_rows.sort(key=lambda row: -row["MeanM01ExclusiveUS"])
        write_csv(out / "function-summary.csv", list(function_rows[0]), function_rows)
        fields = ("SampleID", "Function", "SpanID", "ParentSpanID", "M01ExclusiveUS", "UnambiguousM01US",
                  "M01OnCPUUS", "M01RunnableUS", "M01FutexBlockedUS", "M01OtherBlockedUS")
        write_csv(out / "function-exclusive.csv", fields, ({k: row[k] for k in fields} for row in span_rows))
    print(json.dumps({**diagnostics, "faults": faults[:10]}, ensure_ascii=False))
    return 0 if valid else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("analysis", type=Path)
    parser.add_argument("--compact-from", type=Path, help="make decoded text views from a full perf script log")
    args = parser.parse_args()
    if args.compact_from:
        compact_perf(args.compact_from, args.run)
    raise SystemExit(run_analysis(args.run, args.analysis))
