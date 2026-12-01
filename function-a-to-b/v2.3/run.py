"""Run serial V2.3 samples in independent cold jobs."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import mmap
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import time
import traceback

from buffer_marks import B_FIELDS, RECORD
import workload as w

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("v2_runner", HERE.parent / "v2/run.py")
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)
UNINSTRUMENTED = {"benchmark", "control", "function-control", "completion-control"}


def profile_directory(profile):
    if profile == "benchmark":
        return "benchmark"
    if profile == "path":
        return "path-verification"
    if profile in UNINSTRUMENTED:
        return f"probe-overhead/{profile}"
    return f"diagnostic/{profile}"


LOGS = Path("/tmp/yr_sessions/latest/logs")
EVENT = re.compile(r"\s*(\d+)/(\d+)\s+(\d+)\.(\d+):\s*yr23_\d+:point_(\w+):\s*(.*)")
CALL = re.compile(r"\]\s*(\d+),[^\n]*?\](job-[^,]+),(runtime-[^\]]+)\]func name: function_([ab]),[^\n]*?request id: (\S+), trace id: (\S+)")


def append(path, value):
    with path.open("a") as stream:
        print(json.dumps(value, ensure_ascii=False), file=stream)


@contextmanager
def capture(folder, profile):
    if profile in UNINSTRUMENTED:
        yield
        return
    for name in ("control", "ack"):
        os.mkfifo(folder / name, 0o600)
    control = os.open(folder / "control", os.O_RDWR)
    ack = os.open(folder / "ack", os.O_RDWR)
    try:
        with (folder / "perf-record.log").open("w") as stream:
            process = subprocess.Popen(
                ["sudo", "-n", str(HERE / "probes/record.sh"), os.environ["YR_V2_NATIVE_RUNTIME"],
                 str(folder), "all", f"yr23_{os.getpid()}", profile],
                stdout=stream, stderr=subprocess.STDOUT)
            try:
                os.write(control, b"enable\n")
                w.require(select.select([ack], [], [], 15)[0] and b"ack" in os.read(ack, 128),
                          "perf 启用失败，见 perf-record.log")
                yield
            finally:
                os.write(control, b"stop\n")
                w.require(process.wait(timeout=20) == 0, "perf 退出失败")
    finally:
        os.close(control)
        os.close(ack)
        for name in ("control", "ack"):
            (folder / name).unlink()


def decode(folder):
    binary = str(folder / "perf.data")
    attrs = subprocess.check_output(["sudo", "-n", "perf", "evlist", "-v", "-i", binary], text=True)
    (folder / "perf-attributes.log").write_text(attrs)
    event_lines = [line for line in attrs.splitlines() if line.startswith("yr23_")]
    w.require(event_lines and all("use_clockid: 1, clockid: 4" in line for line in event_lines),
              "perf 时钟核验失败")
    output = subprocess.check_output(
        ["sudo", "-n", "perf", "script", "--ns", "--show-lost-events", "-i", binary,
         "-F", "trace:pid,tid,time,event,trace"], text=True, errors="replace")
    (folder / "perf-decoded.log").write_text(output)
    w.require(not re.search(r"PERF_RECORD_LOST|LOST \d+|lost \d+ events", output, re.I), "perf 丢事件")
    by_pid = defaultdict(list)
    for match in EVENT.finditer(output):
        pid, tid, sec, ns, name, fields = match.groups()
        by_pid[int(pid)].append(dict(pid=int(pid), tid=int(tid), event_name=name,
                                    timestamp_ns=int(sec)*10**9 + int(ns.ljust(9, "0")),
                                    **{k: v.strip('"') for k,v in re.findall(r'(\w+)=("[^"]*"|\S+)', fields)}))
    return by_pid, len(event_lines)


def anchor():
    """Bracket REALTIME with RAW. Record scheduling error for the conversion."""
    pairs = []
    for _ in range(5):
        lo = w.raw_ns()
        wall = time.time_ns()
        hi = w.raw_ns()
        pairs.append((hi-lo,wall,(lo+hi)//2))
    return min(pairs)


def children(parent):
    """Use PPid from each process stat. /task/*/children can omit live children."""
    children_pids = set()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            fields = (proc / "stat").read_text().rsplit(")",1)[1].split()
            if int(fields[1]) == parent and fields[0] != "Z":
                children_pids.add(int(proc.name))
        except (FileNotFoundError, ProcessLookupError):
            continue
    return children_pids


def identify(pid, role):
    env = {key: legacy.process_env(pid, key) for key in ("INSTANCE_ID", "YR_RUNTIME_ID", "YR_V2_ROLE")}
    w.require(env["YR_V2_ROLE"] == role and all(env.values()), "Runtime 角色或 ID 不符")
    binary = os.environ["YR_V2_NATIVE_RUNTIME"]
    mappings = [line for line in Path(f"/proc/{pid}/maps").read_text().splitlines() if line.endswith(binary)]
    w.require(mappings and any(" r-xp " in line for line in mappings), "Runtime ELF 映射不符")
    namespaces = {key: os.readlink(f"/proc/{pid}/ns/{key}") for key in ("pid","time","uts")}
    w.require(all(value == os.readlink(f"/proc/self/ns/{key}") for key,value in namespaces.items()),
              "Runtime 命名空间不一致")
    return dict(pid=pid, instance_id=env["INSTANCE_ID"], runtime_id=env["YR_RUNTIME_ID"],
                process_start_ticks=legacy.start_ticks(pid), namespace=namespaces, mappings=mappings)


def job(args, folder, profile, round_id, index, hot_count, seen):
    old = children(args.agent_pid)
    job_dir = folder / f"job-{index:02d}"
    job_dir.mkdir()
    mapping = job_dir / "marks.bin"
    diagnostic = profile not in UNINSTRUMENTED
    rows = []
    info = dict(round_id=round_id, cold_sample=index, preexisting_agent_children=sorted(old), status="failed")
    client = None
    log_dir = os.environ[w.LOG_ENV]
    if diagnostic:
        with mapping.open("xb") as stream:
            stream.truncate(8 + (hot_count + 52) * RECORD.size)
    try:
        client = w.yr.init(w.yr.Config(local_mode=False))
        info["job_id"] = client.job_id
        prefix = f"{client.job_id}-v23"
        marks = str(mapping) if diagnostic else ""
        a = w.function_a.options(w.options("A", prefix+"-prepare", log_dir, marks, profile=="completion"))
        a_pid = w.yr.get(a.invoke(), timeout=90)["pid"]
        info["A"] = identify(a_pid, "A")
        w.require(children(args.agent_pid) - old == {a_pid}, "A 就绪时已有额外 Runtime")

        with mapping.open("r+b") if diagnostic else open(os.devnull, "rb") as stream:
            shared = mmap.mmap(stream.fileno(), 0) if diagnostic else None
            try:
                def call(state, sample):
                    sequence = len(rows)
                    trace = f"{prefix}-{state}-{sample:04d}"
                    target = w.function_a.options(w.options("A", trace+"-a", log_dir, marks, profile=="completion"))
                    if diagnostic:
                        struct.pack_into("<Q", shared, 0, sequence)
                    control = (round_id,sample,state,trace+"-b",log_dir,marks)
                    clock_before = anchor() if profile in ("path","function-system","completion") else None
                    driver = w.raw_ns() if diagnostic else None
                    try:
                        (output,), row = w.yr.get(target.invoke(control), timeout=120)
                    except Exception:
                        append(job_dir / "samples.jsonl", dict(state=state, sample_id=sample,
                               trace_a=trace+"-a", trace_b=trace+"-b", error=traceback.format_exc()))
                        raise
                    clock_after = anchor() if clock_before else None
                    row.update(trace_a=trace+"-a", profile=profile, driver_ns=driver,
                               clock_before=clock_before, clock_after=clock_after,
                               state=state, job_id=client.job_id)
                    if diagnostic:
                        record = dict(zip(B_FIELDS, RECORD.unpack_from(shared, 8 + sequence * RECORD.size)))
                        row["b_record_valid"] = record.pop("sample") == sequence and record["p4"] > 0
                        row["b_tid"] = record.pop("b_tid")
                        row.update({key+"_ns": value for key,value in record.items()})
                    append(job_dir / "samples.jsonl", row)
                    w.require(row["validated"] and output.id == row["output_id"] and row["duration_ns"] > 0,
                              "端到端业务校验失败")
                    ids = {row[key] for key in ("input_id","output_id","completion_id")}
                    w.require(len(ids) == 3 and not ids & seen, "样本内或样本间对象 ID 重复")
                    seen.update(ids)
                    rows.append(row)
                    return row["duration_ns"]

                call("cold", index)
                new = children(args.agent_pid) - old - {a_pid}
                info["after_cold_agent_children"] = sorted(new | {a_pid} | old)
                w.require(len(new) == 1, "冷态调用没有产生唯一新 B Runtime")
                b_pid = new.pop()
                info["B"] = identify(b_pid, "B")
                for key in ("pid","instance_id","runtime_id"):
                    ids = {info[role][key] for role in ("A","B")}
                    w.require(len(ids) == 2 and not ids & seen, "作业实例身份复用")
                    seen.update(ids)
                w.require(info["B"]["process_start_ticks"] >= rows[0]["before_boot_ns"] *
                          os.sysconf("SC_CLK_TCK") // 10**9, "B 在 T0 前已启动")
                if hot_count:
                    warm = []
                    for i in range(1, 51):
                        warm.append(call("warmup", i))
                        if i >= 20 and legacy.stable(warm):
                            break
                    info.update(warmup_count=len(warm), warmup_stable=legacy.stable(warm))
                    for i in range(1, hot_count+1):
                        call("hot", i)
                w.require(children(args.agent_pid)-old == {a_pid,b_pid}, "实例集合改变")
            finally:
                if shared is not None:
                    shared.close()
        info["status"] = "workload-passed"
    except Exception:
        info["error"] = traceback.format_exc()
        raise
    finally:
        try:
            if client:
                w.yr.finalize()
                deadline = time.monotonic()+15
                while children(args.agent_pid)-old and time.monotonic()<deadline:
                    time.sleep(.1)
                info["remaining"] = sorted(children(args.agent_pid)-old)
            info["counts"] = {state: sum(row["state"] == state for row in rows) for state in ("cold","warmup","hot")}
        finally:
            legacy.dump(job_dir / "identity.json", info)

    w.require(not info["remaining"], "作业结束后 Runtime 未退出")
    calls = defaultdict(list)
    job_id = client.job_id
    with (job_dir/"sdk-calls.log").open("w") as output:
        for path in LOGS.glob(f"{job_id}-runtime-*.log"):
            for line in path.open(errors="replace"):
                match = CALL.search(line)
                if match:
                    pid, _, runtime, role, request, trace = match.groups()
                    calls[trace].append(dict(pid=int(pid), runtime_id=runtime, request_id=request, role=role))
                    print(line.rstrip(),file=output)
    for row in rows:
        for role in ("A","B"):
            hit = calls[row[f"trace_{role.lower()}"]]
            w.require(len(hit) == 1 and all(hit[0][key] == info[role][key] for key in ("pid","runtime_id")),
                      f"{role} 缺少独立 SDK 执行证据 {hit}")
            row[f"request_{role.lower()}"] = hit[0]["request_id"]
    if profile in ("path","function-system","completion"):
        request_keys = {row["request_b"] for row in rows} | {row["trace_b"] for row in rows}
        runtime_keys = {info["B"][key] for key in ("runtime_id","instance_id")}
        for source in ("function_proxy","function_agent","function_master"):
            with (job_dir / f"{source}.log").open("w") as output:
                for path in (LOGS / "function_system").glob(f"*-{source}.log"):
                    for line in path.open(errors="replace"):
                        if not any(key in line for key in runtime_keys) and not any(
                                field in request_keys for field in line.partition(f",{source}]")[2].split("|", 3)[:3]):
                            continue
                        if re.search(r"token|secret|credential|authorization|access.?key|password", line, re.I):
                            continue
                        print(line.rstrip(), file=output)
    info["status"] = "verified"
    legacy.dump(job_dir / "identity.json", info)
    for row in rows:
        row.update(A=info["A"]["pid"], B=info["B"]["pid"])
        append(folder / "verified-samples.jsonl", row)
    return rows


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-loop":
        test_spec = importlib.util.spec_from_file_location("verify_loop", HERE/"tests/verify_loop.py")
        test = importlib.util.module_from_spec(test_spec)
        test_spec.loader.exec_module(test)
        destination = Path(sys.argv[2])
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("x") as stream:
            json.dump(test.verify(),stream,indent=2)
            stream.write("\n")
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--agent-pid", type=int, default=2991349)
    parser.add_argument("--proxy-pid", type=int, default=2991254)
    parser.add_argument("--master-pid", type=int, default=2990401)
    parser.add_argument("--data-worker-pid", type=int, default=2990894)
    parser.add_argument("--profiles", nargs="+", choices=("path", "basic", "function-system", "data-system", "completion", *sorted(UNINSTRUMENTED)), required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = args.output.resolve()
    w.require(args.resume == (root/"manifest.json").is_file(),
              "已有采集记录请用 --resume，首次采集请使用新路径")
    root.mkdir(parents=True,exist_ok=True)
    metadata = legacy.environment()
    metadata["native_binaries"] = {}
    for name, path in {"fnruntime": os.environ["YR_V2_NATIVE_RUNTIME"],
                       "agent": f"/proc/{args.agent_pid}/exe",
                       "proxy": f"/proc/{args.proxy_pid}/exe",
                       "master": f"/proc/{args.master_pid}/exe",
                       "data_worker": f"/proc/{args.data_worker_pid}/exe"}.items():
        path = Path(path).resolve()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        notes = subprocess.check_output(["readelf","-n",str(path)],text=True)
        metadata["native_binaries"][name] = dict(path=str(path), sha256=digest,
                  build_id=next((line.split()[-1] for line in notes.splitlines() if "Build ID:" in line),None))
    experiment = dict(experiment_version="V2.3", parent_version="V2.2",
                      experiment_variant="loop20000", loop_iterations=20000,
                      expected_loop_total=200010000, baseline_loop_iterations=1000,
                      baseline_commit="0c9e95575fce80862771196aa5d86d3c29118935",
                      baseline_run="artifacts/v2.2/20261201-v22-r1/",
                      code_commit=metadata["git_commit"])
    manifest = dict(**experiment, run_id=root.name, environment=metadata, clock_domain="CLOCK_MONOTONIC_RAW",
                    status="incomplete", completed=[], started=legacy.now(), argv=sys.argv)
    seen = set()
    if args.resume:
        previous = json.loads((root/"manifest.json").read_text())
        w.require(all(previous[key] == value for key, value in experiment.items()),
                  "恢复前实验代码或配置已变化")
        w.require(metadata["native_binaries"]==previous["environment"]["native_binaries"],
                  "恢复前运行环境二进制已变化")
        manifest["started"] = previous["started"]
        manifest["completed"] = previous["completed"]
        manifest["attempts"] = previous.get("attempts",[]) + [{k:previous.get(k) for k in ("argv","ended","error")}]
        for item in manifest["completed"]:
            branch = profile_directory(item["profile"])
            folder = root / branch / f"round-{item['round_id']}"
            for path in folder.glob("job-*/identity.json"):
                identity = json.loads(path.read_text())
                seen.update(identity[role][key] for role in ("A","B") for key in ("pid","instance_id","runtime_id"))
            for line in (folder/"verified-samples.jsonl").open():
                sample = json.loads(line)
                seen.update(sample[key] for key in ("input_id","output_id","completion_id"))
    try:
        w.require(os.geteuid()!=0 and set(metadata["packages"].values())=={"0.10.0"}, "版本或用户不匹配")
        environment = root/"environment"
        environment.mkdir(exist_ok=True)
        symbols_spec = importlib.util.spec_from_file_location("probe_symbols", HERE/"probes/symbols.py")
        symbols = importlib.util.module_from_spec(symbols_spec)
        symbols_spec.loader.exec_module(symbols)
        legacy.dump(environment/"native-symbols.json", symbols.catalog(os.environ["YR_V2_NATIVE_RUNTIME"]))
        for number in range(1,args.rounds+1):
            order = args.profiles if number % 2 else list(reversed(args.profiles))
            for profile in order:
                if profile=="path" and number!=1:
                    continue
                branch = profile_directory(profile)
                folder = root / branch / f"round-{number}"
                if any(x["profile"]==profile and x["round_id"]==number for x in manifest["completed"]):
                    continue
                if folder.exists():
                    failures = root/"raw"/"failed-attempts"
                    failures.mkdir(parents=True,exist_ok=True)
                    folder.rename(failures/f"{profile}-round-{number}-attempt-{time.time_ns()}")
                folder.mkdir(parents=True)
                hot = {"path":10,"benchmark":1000}.get(profile,100)
                cold = 1 if args.smoke else 10
                print(f"{legacy.now()} {profile} round={number}", flush=True)
                with capture(folder, profile):
                    for index in range(1,cold+1):
                        job(args,folder,profile,number,index,
                            (2 if args.smoke else hot) if index==cold else 0,seen)
                if profile not in UNINSTRUMENTED:
                    _, count = decode(folder)
                    legacy.dump(folder/"capture.json",dict(physical_probes=count, lost_events=0))
                manifest["completed"].append(dict(profile=profile,round_id=number,cold=cold,hot=2 if args.smoke else hot))
                legacy.dump(root/"manifest.json",manifest)
        manifest["status"]="capture-complete"
    except Exception:
        manifest["error"]=traceback.format_exc()
        raise
    finally:
        manifest["ended"]=legacy.now()
        legacy.dump(root/"manifest.json",manifest)


if __name__ == "__main__":
    main()
