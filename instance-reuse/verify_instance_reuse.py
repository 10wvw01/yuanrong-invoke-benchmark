"""Run three fresh Yuanrong Driver sessions and correlate their runtime events."""

import argparse
import csv
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import yr


def process_start_ticks():
    stat = Path("/proc/self/stat").read_text()
    return int(stat.rsplit(")", 1)[1].split()[19])


def runtime_identity():
    return (
        os.environ["INSTANCE_ID"],
        os.environ["YR_RUNTIME_ID"],
        process_start_ticks(),
        socket.gethostname(),
        os.readlink("/proc/self/ns/pid"),
    )


@yr.invoke
def function_a():
    return "Hello A", os.getpid(), threading.get_native_id(), runtime_identity()


@yr.invoke
def function_b():
    return "Hello B", os.getpid(), threading.get_native_id(), runtime_identity()


def agent_children(agent_pid):
    tasks = Path(f"/proc/{agent_pid}/task")
    children = set()
    for task in tasks.iterdir():
        try:
            children.update((task / "children").read_text().split())
        except FileNotFoundError:
            continue
    return ",".join(sorted(children, key=int))


def run_round(round_number, agent_pid):
    client = yr.init(yr.Config(local_mode=False))
    initial_children = agent_children(agent_pid)
    caller_pid = os.getpid()
    caller_domain = socket.gethostname(), os.readlink("/proc/self/ns/pid")
    steps = [("A", function_a), ("A", function_a), ("B", function_b),
             ("B", function_b), ("A", function_a)]
    rows = []
    try:
        for step, (label, function) in enumerate(steps, 1):
            trace = f"{client.job_id}-reuse-E{step:02d}"
            target = function.options(yr.InvokeOptions(trace_id=trace, retry_times=0))
            boot_before_ns = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
            start_ns = time.perf_counter_ns()
            result = yr.get(target.invoke(), timeout=60)
            elapsed_ns = time.perf_counter_ns() - start_ns
            value, pid, tid, identity = result
            instance, runtime, ticks, hostname, pid_namespace = identity
            if value != f"Hello {label}" or pid == caller_pid:
                raise RuntimeError(f"Unexpected result for {trace}: {result!r}")
            if (hostname, pid_namespace) != caller_domain:
                raise RuntimeError(f"Unexpected host or PID namespace for {trace}")
            rows.append(dict(
                round=round_number, step=f"E{step:02d}", function=label,
                job_id=client.job_id, trace_id=trace, caller_pid=caller_pid,
                instance_id=instance, runtime_id=runtime, pid=pid, tid=tid,
                process_start_ticks=ticks, clock_ticks_per_second=os.sysconf("SC_CLK_TCK"),
                call_boot_before_ns=boot_before_ns, duration_ms=f"{elapsed_ns / 1e6:.6f}",
                initial_agent_children=initial_children, return_value=value,
            ))
    finally:
        yr.finalize()
    return rows


def read_log(path):
    return path.read_text(errors="replace").splitlines()


def correlate(rows, log_dir, evidence):
    service = log_dir / "function_system"
    agent = read_log(next(service.glob("*-function_agent.log")))
    proxy = read_log(next(service.glob("*-function_proxy.log")))
    function_ids = {}
    processes = set()
    for row in rows:
        instance = row["instance_id"]
        pid = row["pid"]
        runtime_lines = read_log(log_dir / f'{row["job_id"]}-{row["runtime_id"]}.log')
        calls = [line for line in runtime_lines if row["trace_id"] in line
                 and f'func name: function_{row["function"].lower()},' in line]
        if len(calls) != 1:
            raise RuntimeError(f'Expected one Runtime call log for {row["trace_id"]}: {calls}')
        key = row["job_id"], instance
        new_instance = key not in function_ids
        if new_instance:
            deploy = [i for i, line in enumerate(proxy)
                      if "DeployInstanceResp" in line and f"instance({instance})" in line
                      and f"pid:{pid} " in line and "code:0 " in line]
            if len(deploy) != 1:
                raise RuntimeError(f"Expected one matching deployment response for {instance}")
            index = deploy[0]
            creation = [line for line in proxy if "TryGenerateNewInstance" in line
                        and f"id({instance})" in line]
            starts = [line for line in agent if "StartInstanceWithoutPrestart" in line
                      and f"instanceID({instance})" in line]
            bindings = [line for line in agent if "StartInstanceResponse" in line
                        and f"instance({instance})" in line and f"pid({pid})" in line]
            streams = [i for i, line in enumerate(proxy) if "MessageStream" in line
                       and f"instance({instance})" in line and row["runtime_id"] in line]
            deployments = [i for i, line in enumerate(proxy[:index])
                           if f"start to deploy instance({instance})" in line]
            if not (creation and starts and bindings and streams and deployments):
                raise RuntimeError(f"Incomplete creation evidence for {instance}")
            deploy_thread = proxy[deployments[-1]].split()[2]
            billing_lines = [line for line in proxy[deployments[-1]:streams[0]]
                             if "SetBillingMetrics" in line and line.split()[2] == deploy_thread]
            if len(billing_lines) != 1:
                raise RuntimeError(f"Ambiguous Function ID for {instance}")
            billing = re.search(r" of function: (\S+)$", billing_lines[0])
            if billing is None:
                raise RuntimeError(f"Function ID missing for {instance}")
            function_ids[key] = billing.group(1)
            for line in [*creation, *starts, *bindings, proxy[index], *billing_lines, proxy[streams[0]]]:
                evidence.write(line + "\n")
        row["function_id"] = function_ids[key]
        process = pid, row["process_start_ticks"]
        ticks_before_call = row["call_boot_before_ns"] * row["clock_ticks_per_second"] // 10**9
        row["new_process"] = (
            process not in processes
            and row["process_start_ticks"] >= ticks_before_call
            and str(pid) not in row["initial_agent_children"].split(",")
        )
        processes.add(process)
        row["new_instance"] = new_instance
        evidence.write(calls[0] + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-pid", type=int, required=True)
    parser.add_argument("--log-dir", type=Path, default=Path("/tmp/yr_sessions/latest/logs"))
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--round", type=int, choices=range(1, 4), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.round is not None:
        print(json.dumps(run_round(args.round, args.agent_pid)))
        return

    evidence_path = args.output / "evidence" / "runtime-events.log"
    csv_path = args.output / "results.csv"
    if evidence_path.exists() or csv_path.exists():
        parser.error("Choose an output directory without existing results")
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for number in range(1, 4):
        output = subprocess.check_output([
            sys.executable, str(Path(__file__).resolve()), "--agent-pid", str(args.agent_pid),
            "--round", str(number),
        ], text=True)
        rows.extend(json.loads(output))
    with evidence_path.open("x") as evidence:
        correlate(rows, args.log_dir, evidence)
    with csv_path.open("x", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
