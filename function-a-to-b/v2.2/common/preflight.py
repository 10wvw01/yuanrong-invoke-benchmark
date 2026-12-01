"""Inspect the benchmark host and emit one JSON result."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess

from deployment import ROLES, deployment


EXPECTED = "520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a"


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()


def fingerprint(path):
    with open(path, "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    notes = command("readelf", "-n", str(path))
    build_id = next((line.split()[-1] for line in notes.splitlines() if "Build ID:" in line), None)
    return {"path": str(path), "sha256": digest, "build_id": build_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("python")
    parser.add_argument("client_logs", type=Path)
    parser.add_argument("--session", type=Path, default=os.environ.get("YR_V22_SESSION", "/tmp/yr_sessions/latest"))
    parser.add_argument("--output-parent", type=Path, default=Path.cwd())
    for role in ROLES:
        parser.add_argument("--" + role.replace("_", "-") + "-pid", type=int)
    args = parser.parse_args()
    checks = {}

    def check(name, action):
        try:
            checks[name] = {"ok": True, "result": action()}
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError) as exc:
            error = getattr(exc, "stderr", None) or str(exc)
            checks[name] = {"ok": False, "error": error.strip()}

    def require(condition, message):
        if not condition:
            raise ValueError(message)

    def host():
        require(platform.system() == "Linux" and platform.machine() == "x86_64", "需要 Linux x86_64")
        require(os.geteuid() != 0, "Driver 必须以普通用户运行")
        cpus = len(os.sched_getaffinity(0))
        memory = next(int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
                      if line.startswith("MemAvailable:"))
        require(cpus >= 1 and memory >= 512 * 1024, "可用内存不足 512 MiB")
        return {"cpus": cpus, "memory_available_kib": memory}

    def python_packages():
        result = json.loads(command(args.python, "-c", """
import importlib.metadata as m, json, sys, sysconfig
names = ('openyuanrong', 'openyuanrong-runtime', 'openyuanrong-functionsystem', 'openyuanrong-datasystem')
print(json.dumps(dict(version=list(sys.version_info[:2]), packages={n:m.version(n) for n in names},
                      platlib=sysconfig.get_path('platlib'))))
"""))
        require(result["version"] == [3, 11] and set(result["packages"].values()) == {"0.10.0"},
                "需要 Python 3.11 和 openYuanrong 0.10.0")
        return result

    def runtime():
        sdk = Path(checks["python"]["result"]["platlib"]) / "yr/fnruntime.cpython-311-x86_64-linux-gnu.so"
        binary = fingerprint(sdk)
        require(binary["sha256"] == EXPECTED, f"Runtime SHA-256 不匹配 {binary['sha256']}")
        return binary

    def services():
        pids, logs = deployment(args.session, vars(args))
        worker = Path(f"/proc/{pids['agent']}/exe").resolve().parents[2] / (
            "fnruntime.cpython-311-x86_64-linux-gnu.so")
        worker_binary = fingerprint(worker)
        require(worker_binary["sha256"] == EXPECTED, "Worker Runtime SHA-256 不匹配")
        return {"pids": pids, "logs": str(logs), "log_free_bytes": shutil.disk_usage(logs).free,
                "worker_runtime": worker_binary, "binaries": {
            role: fingerprint(Path(f"/proc/{pid}/exe").resolve()) for role, pid in pids.items()
        }}

    def connectivity():
        pid = checks["deployment"]["result"]["pids"]["data_worker"]
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")
        address = next((item.split("=", 1)[1] for item in argv if item.startswith("-worker_address=")), None)
        require(address is not None, "无法从 Data Worker 确认服务监听地址")
        host_name, port = address.rsplit(":", 1)
        with socket.create_connection((host_name.strip("[]"), int(port)), timeout=3):
            return address

    def logs():
        args.client_logs.mkdir(parents=True, exist_ok=True, mode=0o700)
        require(os.access(args.client_logs, os.W_OK | os.X_OK), "客户端日志目录不可写")
        return str(args.client_logs.resolve())

    def output():
        target = args.output_parent.resolve()
        while not target.exists():
            target = target.parent
        require(target.is_dir() and os.access(target, os.W_OK | os.X_OK), "输出目录不可写")
        return {"parent": str(target), "free_bytes": shutil.disk_usage(target).free}

    check("host", host)
    check("python", python_packages)
    check("runtime", runtime)
    check("deployment", services)
    check("connectivity", connectivity)
    check("client_logs", logs)
    check("output", output)
    check("perf", lambda: command("sudo", "-n", "perf", "stat", "-a", "-e", "cpu-clock", "--", "true"))
    check("tracefs", lambda: command("sudo", "-n", "test", "-w", "/sys/kernel/tracing/uprobe_events"))
    ok = all(item["ok"] for item in checks.values())
    print(json.dumps({"ok": ok, "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
