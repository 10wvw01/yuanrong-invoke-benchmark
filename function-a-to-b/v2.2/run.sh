#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common/config.sh"
cd "$project/../.."
sdk=$(native_runtime)
check_runtime "$sdk"
mkdir -p -m 700 "$DATASYSTEM_CLIENT_LOG_DIR"
test -w "$DATASYSTEM_CLIENT_LOG_DIR"
export YR_V2_NATIVE_RUNTIME="$(realpath "$sdk")"
build_dir=$(mktemp -d "${TMPDIR:-/tmp}/yr-v22-build.XXXXXXXX")
trap 'rm -f -- "$build_dir/datasystem-log.so"; rmdir "$build_dir"' EXIT
g++ -std=c++17 -O2 -Wall -Wextra -shared -fPIC "$project/common/datasystem_log.cpp" \
    -o "$build_dir/datasystem-log.so" -ldl
export YR_V2_DS_LOG_DIR="$DATASYSTEM_CLIENT_LOG_DIR"
export YR_V2_DS_SHIM="$build_dir/datasystem-log.so"
export YR_V2_STARTUP="$project/common/runtime-startup"
export PYTHONPATH="$YR_V2_STARTUP${PYTHONPATH:+:$PYTHONPATH}"
export YR_LOG_PATH="$DATASYSTEM_CLIENT_LOG_DIR"
export PYTHONDONTWRITEBYTECODE=1
LD_PRELOAD="$YR_V2_DS_SHIM" "$python" "$project/run.py" "$@"
