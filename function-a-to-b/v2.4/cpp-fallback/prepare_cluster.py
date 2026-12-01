"""Prepare file paths for a separate single-node C++ Worker smoke cluster."""

import argparse
import json
from pathlib import Path

import yr

FUNCTION = "0-v24-benchmark-cpp"
URN = f"sn:cn:yrk:default:function:{FUNCTION}:$latest"


def prepare(root, wheel, build):
    service = Path(yr.__file__).parent / "runtime/service"
    cpp = wheel / "runtime/service/cpp"
    for path in (cpp / "bin/runtime", build / "plugin/libv24_worker.so"):
        if not path.is_file():
            raise FileNotFoundError(path)

    staged = root / "yr/runtime/service"
    metadata_dir = root / "executor-meta"
    staged.mkdir(parents=True)
    (root / "yr/main").symlink_to(service.parents[1] / "main", target_is_directory=True)
    metadata_dir.mkdir()
    for path in service.iterdir():
        if path.name != "cpp":
            (staged / path.name).symlink_to(path, target_is_directory=True)
    (staged / "cpp").symlink_to(cpp, target_is_directory=True)
    metadata = {
        "funcMetaData": {
            "name": FUNCTION, "version": "$latest", "tenantId": "default",
            "functionVersionUrn": URN, "handler": "Hello", "runtime": "cpp11",
            "timeout": 60,
        },
        "codeMetaData": {"storage_type": "local", "code_path": str(build / "plugin")},
        "resourceMetaData": {"cpu": 400, "memory": 256},
        "extendedMetaData": {
            "instance_meta_data": {"minInstance": 0, "concurrentNum": 1, "cacheInstance": 0}
        },
    }
    (metadata_dir / "hello.json").write_text(json.dumps(metadata, indent=2) + "\n")
    config = [f"[values]\nfaas_root = {json.dumps(str(root))}\n"]
    for name in ("function_proxy", "function_agent"):
        config.append(
            f"[{name}.args]\n"
            f"runtime_dir = {json.dumps(str(staged))}\n"
            f"runtime_config_dir = {json.dumps(str(cpp / 'config'))}\n"
        )
    (root / "config.toml").write_text("\n".join(config))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cluster_directory", type=Path)
    parser.add_argument("extracted_wheel_yr_directory", type=Path)
    parser.add_argument("built_worker_directory", type=Path)
    args = parser.parse_args()
    prepare(args.cluster_directory.resolve(), args.extracted_wheel_yr_directory.resolve(),
            args.built_worker_directory.resolve())
