import hashlib
import json
import os
import stat
from pathlib import Path

roots = [p for p in (*Path("function-a-to-b").iterdir(), *Path("artifacts").iterdir(),
                  Path("summary"), Path("instance-reuse"), Path("latency-breakdown"),
                  Path("warmup-benchmark")) if p.name != "v2.3"]
# Include other checked-out copies of the protected HTML reports.
release = Path("/dev/shm/yuanrong-v22-release/summary")
if release.is_dir():
    roots.append(release)
records = []
for root in sorted(roots):
    for path in sorted([root, *root.rglob("*")]):
        mode = path.lstat().st_mode
        record = {"path": str(path), "mode": oct(mode)}
        if stat.S_ISLNK(mode):
            record["target"] = os.readlink(path)
        elif stat.S_ISREG(mode):
            with path.open("rb") as stream:
                record["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        records.append(record)
print(json.dumps(records, ensure_ascii=False, indent=2))
