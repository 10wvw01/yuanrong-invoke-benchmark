"""Resolve a single process deployment using its session metadata."""
import json
from pathlib import Path


ROLES = {
    "agent": ("function_agent", "function_agent"),
    "proxy": ("function_proxy", "function_proxy"),
    "master": ("function_master", "function_master"),
    "data_worker": ("ds_worker", "datasystem_worker"),
}


def deployment(session, overrides):
    session = Path(session).resolve(strict=True)
    entries = json.loads((session / "session.json").read_text())["components"]
    pids = {}
    for role, (component, binary) in ROLES.items():
        registered = int(entries[component]["pid"])
        pid = overrides.get(role + "_pid") or registered
        if pid != registered or Path(f"/proc/{pid}/exe").resolve(strict=True).name != binary:
            raise ValueError(f"{role} PID {pid} 与指定部署 {session} 不匹配")
        pids[role] = pid
    logs = session / "logs"
    if not (logs / "function_system").is_dir():
        raise ValueError(f"部署日志目录不可用 {logs}")
    return pids, logs
