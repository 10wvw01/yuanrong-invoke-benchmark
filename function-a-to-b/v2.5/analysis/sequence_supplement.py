"""Join a supplementary Go timing run to same-request POSIX service logs."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re

from report import EDGE_COLUMNS, sequence_svg
from summarize import calculate, csv_out, read_jsonl

STAMP = re.compile(r"^[IWEF](\d{4}) (\d\d:\d\d:\d\d)\.(\d{6}) ")
REQUEST = re.compile(r"[|\]]([0-9a-f]{18})\|")


def log_time(line, year, zone):
    stamp = STAMP.match(line)
    if stamp is None:
        raise ValueError("log line has no supported timestamp")
    day, time, micros = stamp.groups()
    date = datetime.strptime(f"{year}{day} {time}", "%Y%m%d %H:%M:%S").replace(tzinfo=zone)
    return int(date.timestamp()) * 10**9 + int(micros) * 1000


def zone(text):
    sign = -1 if text[0] == "-" else 1
    return timezone(sign * timedelta(hours=int(text[1:3]), minutes=int(text[3:])))


def exactly(lines, phrase, *identifiers):
    found = [line for line in lines if phrase in line and all(x in line for x in identifiers)]
    if len(found) != 1:
        raise ValueError(f"expected one {phrase!r} for {identifiers!r}, got {len(found)}")
    return found[0]


def logs_from(directory, pattern):
    return [line.rstrip() for path in sorted(directory.glob(pattern))
            for line in path.read_text(errors="replace").splitlines()]


def measure(row, proxy, agent, runtime, year, service_zone, runtime_zone):
    data = row["data"]
    a, b = (data[key] for key in ("Worker", "Child"))
    request = data["ChildCompletion"][:-2]
    a_instance, b_instance = a["InstanceID"], b["InstanceID"]
    timing = row["timing"]
    before, after = timing["Before"], timing["After"]
    offsets = [stamp["Wall"] - (stamp["RawBefore"] + stamp["RawAfter"]) // 2
               for stamp in (before, after)]
    error_bound = abs(offsets[1] - offsets[0]) + max(stamp["RawAfter"] - stamp["RawBefore"]
                                                   for stamp in (before, after))
    if error_bound > 50_000:
        raise ValueError(f"clock anchor drift exceeded 50 us for {request}: {error_bound} ns")

    def to_raw(wall):
        distance = after["Wall"] - before["Wall"]
        if not before["Wall"] <= wall <= after["Wall"]:
            raise ValueError(f"event outside clock anchors for {request}")
        offset = offsets[0] + (wall - before["Wall"]) * (offsets[1] - offsets[0]) // distance
        return wall - offset

    evidence = {}

    def event(name, lines, phrase, *ids, utc=service_zone):
        line = exactly(lines, phrase, *ids)
        evidence[name] = line
        return to_raw(log_time(line, year, utc))

    def service(name, phrase, *ids):
        return event(name, proxy, phrase, *ids)

    native = row["native"]
    key = request
    incoming = service("proxy_invoke", "received Invoke instance(", key, b_instance)
    dispatch = service("proxy_to_b", "send Call instance(", key, b_instance)
    b_done = event("b_execution_done", runtime[b["RuntimeID"]],
                   "call elapsed time:", request, utc=runtime_zone)
    result_received = service("proxy_call_result", "received CallResult request", key, b_instance)
    result_sent = service("proxy_to_a", "send CallResult to local", key, a_instance)
    a_callback = event("a_notify_handler", runtime[a["RuntimeID"]],
                       "check if invoke is abnormal notify request code 0", request, utc=runtime_zone)
    points = data["SequenceMarks"]
    bounds = {
        "SEQ_DRIVER": (timing["DriverStart"], timing["DriverResult"]),
        "SEQ_GENERATE": (points["GenerateStart"], points["GenerateEnd"]),
        "SEQ_INVOKE": (native["p2"], incoming),
        "SEQ_CALL": (dispatch, native["callback"]),
        "SEQ_RESULT": (b_done, result_received),
        "SEQ_NOTIFY": (result_sent, a_callback),
        "SEQ_RETURN_A": (data["T1"], timing["DriverResult"]),
    }
    if not (timing["DriverStart"] < points["GenerateStart"] < points["GenerateEnd"] < data["T0"]
            < native["p2"] < incoming < dispatch < native["callback"] < data["P3"]
            < data["P4"] <= b_done < result_received < result_sent < a_callback
            < data["T1"] < points["Validated"] < timing["DriverResult"]):
        raise ValueError(f"request timeline out of order for {request}: {bounds}")
    if row["state"] == "cold":
        deploy = exactly(proxy, "send request to agent(", f"deploying instance({b_instance})")
        create_request = REQUEST.search(deploy).group(1)
        create_key = create_request
        # Some lines start directly with the request ID after the logger prefix.
        ids = (create_request,)
        create = service("proxy_create", "receive a create instance request from", create_key, a_instance)
        schedule_start = service("schedule_start", "start instance schedule", *ids)
        schedule_end = service("schedule_done", "instance schedule complete, resCode: 0", *ids)
        evidence["deploy_send"] = deploy
        deploy_sent = to_raw(log_time(deploy, year, service_zone))
        deploy_received = event("agent_deploy", agent, "received a deploy instance(", *ids, b_instance)
        start_sent = event("agent_start", agent, "send StartInstance request", *ids, b_instance)
        start_received = event("manager_start", agent, "begin to start runtime(", *ids, b["RuntimeID"])
        plugin = to_raw(points["PluginReadyWall"])
        if not (data["T0"] < native["p1"] < create < schedule_start < schedule_end
                < deploy_sent < deploy_received < start_sent < start_received < plugin
                < native["init"] < native["init_end"] < native["p2"]):
            raise ValueError(f"cold create timeline out of order for {request} / {create_request}")
        bounds.update(SEQ_CREATE=(native["p1"], create), SEQ_SCHEDULE=(schedule_start, schedule_end),
                      SEQ_DEPLOY=(deploy_sent, deploy_received), SEQ_START=(start_sent, start_received),
                      SEQ_PLUGIN=(start_received, plugin))
    return dict(state=row["state"], request=request, driver_completion=row["driver_completion"],
                worker=a, child=b, timing=timing, go_points=points, native=native,
                clock_bound_ns=error_bound, bounds_ns=bounds, logs=evidence)


ITEMS = {
    "异步 Invoke A": ("SEQ_DRIVER", "Driver 发起 A 至同步 Get A completion 返回（外层总计）"),
    "生成": ("SEQ_GENERATE", "Go 生成并编码 10KB ASCII"),
    "按需创建": ("SEQ_CREATE", "A 原生提交 P1 至 Proxy 收到创建请求"),
    "本地资源": ("SEQ_SCHEDULE", "本地调度开始至资源选择完成"),
    "部署 B": ("SEQ_DEPLOY", "Proxy 发出部署请求至 Agent 接收"),
    "启动 Go": ("SEQ_START", "Agent 发出 StartInstance 至 Runtime Manager 开始处理"),
    "创建进程": ("SEQ_PLUGIN", "Runtime Manager 开始启动至 B Go 插件包初始化"),
    "原生分发调用": ("SEQ_INVOKE", "A 原生 P2 至 Proxy 收到 Invoke"),
    "转发 Call，": ("SEQ_CALL", "Proxy 发出 Call 至 B Go 执行回调（含接收后准备）"),
    "发送 CallResult": ("SEQ_RESULT", "B 原生执行完成日志至 Proxy 收到 CallResult（含提交准备）"),
    "回传结果": ("SEQ_NOTIFY", "Proxy 转发 CallResult 至 A 原生通知处理入口日志"),
    "校验原对象": ("SEQ_RETURN_A", "T1 后 A 校验对象并返回，至 Driver 获取 A completion"),
}


def generate(capture, baseline, logs, year, service_zone, runtime_zone):
    proxy = logs_from(logs / "function_system", "*-function_proxy*.log*")
    agent = logs_from(logs / "function_system", "*-function_agent*.log*")
    raw = [row for row in read_jsonl(capture / "raw/audited-samples.jsonl")
           if row["state"] in ("cold", "hot")]
    runtime = {}
    for row in raw:
        for role in ("Worker", "Child"):
            name = row["data"][role]["RuntimeID"]
            if name not in runtime:
                runtime[name] = logs_from(logs, f"*-{name}.log*")
    audited = [measure(row, proxy, agent, runtime, year, service_zone, runtime_zone) for row in raw]
    if Counter(row["state"] for row in audited) != {"cold": 10, "hot": 10}:
        raise ValueError("expected 10 cold and 10 hot supplemental observations")
    (capture / "audited-edges.jsonl").write_text("".join(json.dumps(row) + "\n" for row in audited))
    values = defaultdict(list)
    for row in audited:
        for metric, (lo, hi) in row["bounds_ns"].items():
            values[row["state"], metric].append(hi - lo)
    with baseline.open() as source:
        edges = list(csv.DictReader(source))
    for edge in edges:
        if edge["measurement_status"] != "NOT_MEASURED":
            continue
        key = next(prefix for prefix in ITEMS if edge["operation"].startswith(prefix))
        metric, label = ITEMS[key]
        samples = values[edge["cold_or_hot"], metric]
        stats = calculate(samples)
        edge.update(operation=label, metric=metric, probe_group="补采",
                    measurement_status="MEASURED", evidence="audited-edges.jsonl",
                    sample_count=len(samples),
                    **{name: stats[name] for name in ("mean_ms", "p50_ms", "p95_ms", "p99_ms")})
        if metric == "SEQ_RETURN_A":
            edge["receiver"] = "Driver"
    csv_out(capture / "sequence-edges.csv", EDGE_COLUMNS, edges)
    for state in ("cold", "hot"):
        selected = [edge for edge in edges if edge["cold_or_hot"] == state]
        (capture / f"{state}-sequence.svg").write_text(sequence_svg(selected) + "\n")
    summary = dict(cold=10, hot=10, supplemented_edges=sum(edge["probe_group"]=="补采" for edge in edges),
                   remaining_unmeasured=sum(edge["measurement_status"]=="NOT_MEASURED" for edge in edges),
                   max_clock_anchor_bound_ns=max(row["clock_bound_ns"] for row in audited))
    (capture / "sequence-verification.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("logs", type=Path)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--service-offset", default="+0000")
    parser.add_argument("--runtime-offset", default="+0800")
    args = parser.parse_args()
    generate(args.capture, args.baseline, args.logs, args.year,
             zone(args.service_offset), zone(args.runtime_offset))
