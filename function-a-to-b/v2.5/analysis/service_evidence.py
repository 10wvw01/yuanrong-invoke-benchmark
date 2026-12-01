"""Match formal samples to persisted Function System and Data System logs."""

import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import re
import subprocess
import tempfile

from summarize import read_jsonl

REQUEST = re.compile(r"\b[a-f0-9]{18}\b")
INSTANCE = re.compile(r"\b[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\b")
AUTH_FIELDS = re.compile(r"\b(token|password|credential|signature|access_key|secret_key)\s*[:=]\s*"
                         r"(?:\"[^\"]*\"|[^\s,]+)", re.I)


def write_gz(path, lines):
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as out:
        for line in lines:
            line = line.rstrip()
            lowered = line.lower()
            if any(term in lowered for term in ("token", "password", "credential", "signature", "access_key", "secret_key")):
                line = AUTH_FIELDS.sub(r'\1="***"', line)
            out.write((line + "\n").encode())


def matched_lines(paths, keys):
    if not paths or not keys:
        return
    with tempfile.TemporaryDirectory(prefix="yr25-log-filter-") as folder:
        patterns = Path(folder) / "keys.txt"
        patterns.write_text("\n".join(sorted(keys)) + "\n")
        args = ["rg", "--no-filename", "--color", "never", "--no-heading",
                "--fixed-strings", "-f", str(patterns), "--", *(str(path) for path in paths)]
        with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, errors="replace") as process:
            yield from process.stdout
            if process.wait() not in (0, 1):
                raise RuntimeError(f"log filter failed for {paths}")


def collect(root, logs):
    audited = read_jsonl(root / "summary/audited-samples.jsonl")
    by_a = {row["driver_completion"][:-2]: row["data"]["Worker"] for row in audited}
    by_b = {row["data"]["ChildCompletion"][:-2]: row["data"]["Child"] for row in audited}
    instances = {x["InstanceID"] for x in (*by_a.values(), *by_b.values())}
    objects = {row["data"][k] for row in audited for k in ("Ref1", "Ref2", "ChildCompletion")}
    cold_b = {row["data"]["Child"]["InstanceID"] for row in audited if row["state"] == "cold"}
    first_get = Counter()
    called = set()
    returned = set()
    deployed = set()
    evidence = root / "diagnostic"
    evidence.mkdir(exist_ok=True)
    for component in ("function_proxy", "function_agent", "function_master"):
        paths = sorted((logs / "function_system").glob(f"*-{component}*.log*"))
        if not paths:
            raise ValueError(f"missing component log for {component}")

        def lines():
            for line in matched_lines(paths, set(by_a) | set(by_b) | instances):
                if "send Call instance" in line:
                    called.update(req for req in REQUEST.findall(line)
                                  if req in by_b and by_b[req]["RuntimeID"] in line)
                if "received CallResult request" in line:
                    returned.update(req for req in REQUEST.findall(line)
                                    if req in by_b and by_b[req]["InstanceID"] in line)
                if "deploy instance" in line and "message:start instance success" in line:
                    deployed.update(set(INSTANCE.findall(line)) & cold_b)
                yield line

        write_gz(evidence / f"{component}.log.gz", lines())
    checked_runtime_ids = set()

    def worker_lines():
        for row in audited:
            if row["state"] != "cold":
                continue
            child = row["data"]["Child"]
            name = child["RuntimeID"]
            if name in checked_runtime_ids:
                raise ValueError(f"repeated cold B runtime id {name}")
            checked_runtime_ids.add(name)
            for path in logs.glob(f"*-{name}.log*"):
                for line in path.open(errors="replace"):
                    if "success to init ds object client" in line and f"{child['PID']},DoInitOnce]" in line:
                        first_get[row["probe_group"]] += 1
                        yield line
    write_gz(evidence / "cold-b-object-client-init.log.gz", worker_lines())

    def datasystem_lines():
        paths = sorted(path for path in (logs / "data_system").glob("*/datasystem_worker.INFO*.log*")
                       if path.is_file())
        for line in matched_lines(paths, objects):
            if "[Ref]" in line or "publish" in line.lower() or "seal" in line.lower():
                yield line
    write_gz(evidence / "datasystem-objects.log.gz", datasystem_lines())
    result = dict(formal_b_requests=len(by_b), proxy_call_matched=len(called),
                  proxy_call_result_matched=len(returned), cold_b_deploy_matched=len(deployed),
                  cold_b_object_client_init=dict(first_get))
    (evidence / "log-verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("session_logs", type=Path)
    args = parser.parse_args()
    collect(args.run, args.session_logs)
