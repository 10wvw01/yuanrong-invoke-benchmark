"""Write the local function metadata consumed by Function Master and Proxy."""

import json
import sys
from pathlib import Path

out = Path(sys.argv[1]).resolve()
name = "0-v24-benchmark-go"
metadata = {
    "funcMetaData": {
        "name": name, "version": "$latest", "tenantId": "default",
        "functionVersionUrn": f"sn:cn:yrk:default:function:{name}:$latest",
        "handler": "Hello", "runtime": "go1.13", "timeout": 60,
    },
    "codeMetaData": {"storage_type": "local", "code_path": str(out / "plugin")},
    "resourceMetaData": {"cpu": 400, "memory": 256},
    "extendedMetaData": {
        "instance_meta_data": {"minInstance": 0, "concurrentNum": 1, "cacheInstance": 0},
    },
}
(out / "executor-meta" / "hello.json").write_text(json.dumps(metadata, indent=2) + "\n")
