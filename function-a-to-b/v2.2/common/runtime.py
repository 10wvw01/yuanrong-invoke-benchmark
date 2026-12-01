"""Shared runtime metadata and sampling helpers."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def start_ticks(pid):
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])


def process_env(pid, key):
    prefix = key.encode() + b"="
    return next((value[len(prefix):].decode() for value in
                 Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
                 if value.startswith(prefix)), None)


def stable(warmup):
    """最后两组中位数差不超过 5%，最近十次均在总体中位数的 0.5–2 倍。"""
    recent = warmup[-10:]
    left, right = statistics.median(recent[:5]), statistics.median(recent[5:])
    center = statistics.median(recent)
    return abs(right - left) <= 0.05 * left and all(center / 2 <= x <= center * 2 for x in recent)


def virtualization():
    command = ["systemd-detect-virt"]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    return result.stdout.strip() or "unknown"


def environment(yr, resources, log_env):
    installed = {name: importlib.metadata.version(name) for name in
                 ("openyuanrong", "openyuanrong-datasystem", "openyuanrong-functionsystem",
                  "openyuanrong-runtime")}
    library = Path(yr.__file__).parent / "libdatasystem.so"
    with library.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    from yr.datasystem.cli import __version__
    from yr.datasystem.cli.common.util import get_commit_id

    commit = get_commit_id()
    build = f"dscli {__version__}"
    if commit != "unknown":
        build += f" (commit: {commit})"
    return dict(python=sys.version.split()[0], packages=installed,
                ds_library=str(library), ds_sha256=digest, dscli_build=build,
                kernel=os.uname().release, os=Path("/etc/os-release").read_text(),
                cpu=next(line.split(":", 1)[1].strip() for line in
                         Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")),
                visible_cpus=os.cpu_count(),
                memory=[line for line in Path("/proc/meminfo").read_text().splitlines()
                        if line.startswith(("MemTotal:", "MemAvailable:"))],
                virtualization=virtualization(), resources=resources,
                log_dir=os.environ[log_env],
                git_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                git_dirty=bool(subprocess.check_output(
                    ["git", "status", "--porcelain", "--untracked-files=no"], text=True).strip()))
