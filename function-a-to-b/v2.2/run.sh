#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export DATASYSTEM_CLIENT_LOG_DIR="$PWD/artifacts/v2.2/datasystem-client-logs"
mkdir -p "$DATASYSTEM_CLIENT_LOG_DIR"
chmod 700 "$DATASYSTEM_CLIENT_LOG_DIR"
test -w "$DATASYSTEM_CLIENT_LOG_DIR"
python="${YR_V2_PYTHON:-$PWD/../.venv/bin/python}"
sdk="$(dirname "$python")/../lib/python3.11/site-packages/yr/fnruntime.cpython-311-x86_64-linux-gnu.so"
expected=520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a
if [[ $(uname -m) != x86_64 ]] || ! printf '%s  %s\n' "$expected" "$sdk" | sha256sum --check --status; then
    printf '%s\n' 'V2 DataSystem shim requires the reviewed 0.10.0 x86-64 Runtime binary.' >&2
    exit 1
fi
export YR_V2_NATIVE_RUNTIME="$(realpath "$sdk")"
build_dir=$(mktemp -d "$PWD/artifacts/v2.2/.datasystem-build.XXXXXXXX")
trap 'rm -- "$build_dir/datasystem-log.so"; rmdir "$build_dir"' EXIT
g++ -std=c++17 -O2 -Wall -Wextra -shared -fPIC function-a-to-b/v2/datasystem_log.cpp \
    -o "$build_dir/datasystem-log.so" -ldl
export YR_V2_DS_LOG_DIR="$DATASYSTEM_CLIENT_LOG_DIR"
export YR_V2_DS_SHIM="$build_dir/datasystem-log.so"
export YR_V2_STARTUP="$PWD/function-a-to-b/v2/runtime-startup"
export PYTHONPATH="$YR_V2_STARTUP${PYTHONPATH:+:$PYTHONPATH}"
export YR_LOG_PATH="$DATASYSTEM_CLIENT_LOG_DIR"
export PYTHONDONTWRITEBYTECODE=1
LD_PRELOAD="$YR_V2_DS_SHIM" "$python" "$PWD/function-a-to-b/v2.2/run.py" "$@"
