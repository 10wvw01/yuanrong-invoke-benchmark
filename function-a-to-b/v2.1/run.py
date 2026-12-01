"""Run paired V2.1 diagnostics against the existing single-node agent."""
import argparse
import csv
import importlib.metadata
import json
import mmap
import os
from pathlib import Path
import re
import select
import shutil
import statistics
import subprocess
import sys
import time

from marks import RECORD, SERIAL, STATUS, STRIDE
from workload import LOG_ENV, RESOURCES, function_a, options, require, yr

HERE = Path(__file__).resolve().parent
LOGS = Path("/tmp/yr_sessions/latest/logs")
POINTS = "p3 b1 b2 b3 b4 b5 b6 p4 r1".split()
CALL = re.compile(r"\]\s*(\d+),[^\n]*?\](job-[^,]+),(runtime-[^\]]+)\]func name: function_([ab]),[^\n]*?request id: (\S+), trace id: (\S+)")
EVENT = re.compile(r"\s*(\d+)/(\d+)\s+(\d+)\.(\d+):\s+yr21_\d+:point_(\w+):\s*(.*)")


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def csv_row(path, row):
    with path.open("a", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(row), lineterminator="\n")
        if stream.tell() == 0:
            writer.writeheader()
        writer.writerow(row)


def children(pid):
    ids = set()
    for thread in Path(f"/proc/{pid}/task").iterdir():
        try:
            ids.update(map(int, (thread / "children").read_text().split()))
        except FileNotFoundError:
            pass
    return ids


def proc_identity(pid):
    fields = {}
    for v in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
        key, _, val = v.partition(b"=")
        if key in (b"INSTANCE_ID", b"YR_RUNTIME_ID", b"YR_V2_ROLE", LOG_ENV.encode()):
            fields[key.decode()] = val.decode()
    return dict(pid=pid, **fields,
                start_ticks=int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]),
                pid_ns=os.readlink(f"/proc/{pid}/ns/pid"), time_ns=os.readlink(f"/proc/{pid}/ns/time"),
                uts_ns=os.readlink(f"/proc/{pid}/ns/uts"))


def stable(values):
    a, b = statistics.median(values[-10:-5]), statistics.median(values[-5:])
    m = statistics.median(values[-10:])
    return abs(a - b) <= a * .05 and all(m / 2 <= x <= m * 2 for x in values[-10:])


class Capture:
    def __init__(self, folder, a, b, profile):
        self.folder = folder
        self.profile = profile
        self.group = f"yr21_{os.getpid()}"
        for name in ("control", "ack"):
            os.mkfifo(folder / name, 0o600)
        self.control = os.open(folder / "control", os.O_RDWR)
        self.ack = os.open(folder / "ack", os.O_RDWR)
        self.log = (folder / "perf-record.log").open("w")
        self.process = subprocess.Popen(
            ["sudo", "-n", str(HERE / "probes/record.sh"), os.environ["YR_V2_NATIVE_RUNTIME"],
             str(folder), f"{a},{b}", self.group, profile], stdout=self.log, stderr=subprocess.STDOUT)

    def enable(self):
        os.write(self.control, b"enable\n")
        require(select.select([self.ack], [], [], 12)[0] and b"ack" in os.read(self.ack, 128),
                "perf 启用失败，详见 perf-record.log")

    def close(self):
        try:
            os.write(self.control, b"stop\n")
            require(self.process.wait(timeout=20) == 0, "perf 退出失败")
        finally:
            for fd in (self.control, self.ack):
                os.close(fd)
            self.log.close()
            for name in ("control", "ack"):
                (self.folder / name).unlink()

    def decode(self):
        binary = str(self.folder / "perf.data")
        attributes = subprocess.check_output(["sudo", "-n", "perf", "evlist", "-v", "-i", binary], text=True)
        (self.folder / "perf-attributes.log").write_text(attributes)
        lines = [line for line in attributes.splitlines() if line.startswith(self.group)]
        require(len(lines) == (10 if self.profile == "m05" else len(json.loads((HERE / "probes/spec.json").read_text())))
                and all("use_clockid: 1, clockid: 4" in line for line in lines), "时钟验证失败")
        decoded = subprocess.check_output(
            ["sudo", "-n", "perf", "script", "--ns", "--show-lost-events", "-i", binary,
             "-F", "trace:pid,tid,time,event,trace"], text=True, errors="replace")
        (self.folder / "perf-decoded.log").write_text(decoded)
        require(not re.search(r"PERF_RECORD_LOST|LOST \d+|lost \d+ events", decoded, re.I), "perf 丢事件")
        events = []
        for match in EVENT.finditer(decoded):
            pid, tid, sec, ns, probe, info = match.groups()
            fields = {key: value.strip('"') for key, value in
                      re.findall(r'(\w+)=("[^"]*"|[^\s]+)', info)}
            events.append(dict(pid=int(pid), tid=int(tid), probe_name=probe,
                               timestamp_ns=int(sec)*10**9 + int(ns.ljust(9, "0")), **fields))
        return events


def runtime_logs(job, folder):
    content = "\n".join(path.read_text(errors="replace")
                        for path in LOGS.glob(f"{job}-runtime-*.log"))
    (folder / "runtime-native.log").write_text(content)
    return {m[6]: dict(pid=int(m[1]), runtime_id=m[3], request_id=m[5]) for m in CALL.finditer(content)}


def proxy_logs(traces, folder):
    trace_ids = set(traces)
    lines = []
    for path in (LOGS / "function_system").glob("*-function_proxy.log*"):
        if path.suffix == ".gz":
            continue
        with path.open(errors="replace") as stream:
            for line in stream:
                parts = line.partition(",function_proxy]")[2].split("|", 2)
                if len(parts) == 3 and parts[0] in trace_ids:
                    lines.append(line)
    (folder / "proxy-request-matches.log").write_text("".join(lines))
    return lines


def run_round(folder, round_id, args, count, preflight=False):
    folder.mkdir()
    mapping = folder / "python-buffer.bin"
    with mapping.open("xb") as f:
        f.truncate(STATUS.size + (count + 10) * STRIDE)
    log = os.environ[LOG_ENV]
    old = children(args.agent_pid)
    client = yr.init(yr.Config(local_mode=False))
    rows = []
    events = []
    results = {}
    try:
        prepared = function_a.options(options("A", f"{client.job_id}-prepare", log, str(mapping)))
        a = yr.get(prepared.invoke(), timeout=90)
        a_pid = a["pid"]
        require(children(args.agent_pid) - old == {a_pid}, "A 就绪时进程集合错误")
        index = 0
        def call(mode, sample, enabled=False):
            nonlocal index
            trace = f"{client.job_id}-v21-{index:04d}-{mode}"
            index += 1
            STATUS.pack_into(shared, 0, int(enabled), sample)
            target = function_a.options(options("A", trace+"-a", log, str(mapping)))
            (output,), row = yr.get(target.invoke(
                (round_id, sample, "diagnostic" if enabled else mode, trace+"-b",
                 log, str(mapping))), timeout=120)
            row.update(mode=mode, trace_a=trace+"-a")
            csv_row(folder / f"{mode}.csv", row)
            require(output.id == row["output_id"] and row["validated"]
                    and (row["input_bytes"],row["output_bytes"]) == (10240,20480), "业务校验失败")
            rows.append(row)
            return row
        with mapping.open("r+b") as source, mmap.mmap(source.fileno(), 0) as shared:
            call("setup", 0)
            new = children(args.agent_pid) - old - {a_pid}
            require(len(new) == 1, "B 进程不唯一")
            b_pid = new.pop()
            identities = [proc_identity(pid) for pid in (a_pid,b_pid)]
            for key in ("pid_ns","time_ns","uts_ns"):
                require(identities[0][key] == identities[1][key], "Runtime 命名空间不一致")
            for key in ("INSTANCE_ID","YR_RUNTIME_ID"):
                require(identities[0][key] != identities[1][key], "Runtime 身份复用")
            binary = os.environ["YR_V2_NATIVE_RUNTIME"]
            for pid in (a_pid,b_pid):
                require(binary in Path(f"/proc/{pid}/maps").read_text(), "Runtime 加载的二进制不符")
            results.update(job_id=client.job_id,A=identities[0],B=identities[1])
            order = ["diagnostic"] if preflight else (
                ["diagnostic","benchmark"] if round_id==2 else ["benchmark","diagnostic"])
            warm=[]
            for sample in range(1, 51):
                warm.append(call("warmup", sample)["duration_ns"])
                if sample>=20 and stable(warm):
                    break
            results["warmup_count"] = len(warm)
            require(stable(warm), "达到 50 次后预热仍不稳定")
            results["order"] = order
            for mode in order:
                if mode=="benchmark":
                    for i in range(1,6):
                        call("switch", i)
                    for i in range(1,count+1):
                        call(mode,i)
                else:
                    capture = Capture(folder,a_pid,b_pid,args.profile)
                    try:
                        capture.enable()
                        for i in range(1,6):
                            call("switch", count+i, True)
                        for i in range(1,count+1):
                            row=call(mode,i,True)
                            observed=RECORD.unpack_from(shared, STATUS.size+i*STRIDE)
                            require(observed[0]==i and observed[-1]>0, "Python 返回记录缺失")
                            row.update(zip((name+"_ns" for name in POINTS), observed[2:]))
                            row["b_tid"]=observed[1]
                            serial = SERIAL.unpack_from(shared,STATUS.size+i*STRIDE+RECORD.size)
                            row.update(zip((f"{key}_{side}_ns" for key in
                                            ("input_decode","business_encode","return_encode","return_decode")
                                            for side in ("start","end")),serial))
                            csv_row(folder / "python-timing.csv",row)
                            results.setdefault("python",[]).append(row)
                    finally:
                        capture.close()
                    events=capture.decode()
            require(children(args.agent_pid)-old=={a_pid,b_pid},"Runtime 集合变化")
    finally:
        yr.finalize()
        until=time.monotonic()+15
        while children(args.agent_pid)-old and time.monotonic()<until:
            time.sleep(.1)
        results["remaining"]=sorted(children(args.agent_pid)-old)
        dump(folder / "runtime-evidence.json",{k:v for k,v in results.items() if k!="python"})
    require(not results["remaining"],"Runtime 清理失败")
    calls=runtime_logs(client.job_id,folder)
    for row in rows:
        require(calls[row["trace_a"]]["pid"]==a_pid and calls[row["trace_b"]]["pid"]==b_pid,
                "独立 SDK 执行日志身份核验失败")
    proxy=proxy_logs([x["trace_b"] for x in rows],folder)
    from correlate import correlate
    counts=correlate(folder,results["python"],events,calls,proxy,a_pid,b_pid)
    results["verification"]=counts
    for pid in (a_pid,b_pid,os.getpid()):
        candidate=Path(log)/f"ds_client_{pid}.INFO.log"
        require(candidate.exists() and log in candidate.read_text(errors="replace"),f"DataSystem 日志证据缺失 {pid}")
    results["datasystem_log_dir"]=log
    require((Path(log)/"kv_metrics.log").is_file(),"kv_metrics 文件缺失")
    dump(folder/"runtime-evidence.json",{k:v for k,v in results.items() if k!="python"})
    return results["verification"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--agent-pid",type=int,default=2991349)
    parser.add_argument("--preflight-only",action="store_true")
    parser.add_argument("--profile",choices=("all","m05"),default="all")
    args=parser.parse_args()
    root=args.output.resolve()
    root.mkdir(parents=True)
    versions={name:importlib.metadata.version(name) for name in
              ("openyuanrong","openyuanrong-runtime","openyuanrong-functionsystem","openyuanrong-datasystem")}
    manifest=dict(status="FAIL", resources=RESOURCES, versions=versions, python=sys.version,
                  boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                  os=os.uname().release, memory=[x for x in Path("/proc/meminfo").read_text().splitlines()
                                                 if x.startswith(("MemTotal","MemAvailable"))],
                  virtualization=subprocess.check_output(["systemd-detect-virt"],text=True).strip(),
                  git=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                  profile=args.profile,rounds=[])
    try:
        require(os.geteuid()!=0 and sys.version_info[:2]==(3,11)
                and set(versions.values())=={"0.10.0"},"实验版本或身份错误")
        manifest["preflight"]=run_round(root/"preflight",0,args,10,True)
        require(manifest["preflight"]["valid" if args.profile=="all" else "m05"]==10,"预检关键事件未完整核验")
        if not args.preflight_only:
            for i in range(1,4 if args.profile=="all" else 2):
                manifest["rounds"].append(run_round(root/f"round-{i}",i,args,100))
        manifest["status"]="PASS"
    finally:
        dump(root/"manifest.json",manifest)


if __name__=="__main__":
    main()
