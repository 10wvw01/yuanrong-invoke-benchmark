#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
output=
if [[ ${1:-} == --verify-loop ]]; then
    output=${2:-}
else
    args=("$@")
    for ((i = 0; i < ${#args[@]}; i++)); do
        case ${args[i]} in
            --output) output=${args[i+1]:-} ;;
            --output=*) output=${args[i]#--output=} ;;
        esac
    done
fi
if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    exec "${YR_V2_PYTHON:-$PWD/../.venv/bin/python}" -B function-a-to-b/v2.3/run.py --help
fi
output=$(realpath -m -- "${output:?请指定 V2.3 产物路径}")
prefix="$PWD/artifacts/v2.3/"
relative=${output#"$prefix"}
if [[ $relative == "$output" || ! ${relative%%/*} =~ ^[0-9]{8}-v23-r[1-9][0-9]*$ ]]; then
    printf '%s\n' 'V2.3 产物路径须位于 artifacts/v2.3/<YYYYMMDD>-v23-r<N>/' >&2
    exit 1
fi
run_root="$prefix${relative%%/*}"
export DATASYSTEM_CLIENT_LOG_DIR="$run_root/datasystem-client-logs"
mkdir -p "$DATASYSTEM_CLIENT_LOG_DIR"
chmod 700 "$DATASYSTEM_CLIENT_LOG_DIR"
test -w "$DATASYSTEM_CLIENT_LOG_DIR"
python="${YR_V2_PYTHON:-$PWD/../.venv/bin/python}"
sdk=$("$python" -B -c 'import sysconfig; from pathlib import Path; print(Path(sysconfig.get_path("platlib")) / "yr" / "fnruntime.cpython-311-x86_64-linux-gnu.so")')
expected=520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a
if [[ $(uname -m) != x86_64 ]] || ! printf '%s  %s\n' "$expected" "$sdk" | sha256sum --check --status; then
    printf '%s\n' 'V2 DataSystem shim requires the reviewed 0.10.0 x86-64 Runtime binary.' >&2
    exit 1
fi
export YR_V2_NATIVE_RUNTIME="$(realpath "$sdk")"
build_dir=$(mktemp -d "$run_root/.datasystem-build.XXXXXXXX")
trap 'rm -f -- "$build_dir/datasystem-log.so"; rmdir "$build_dir"' EXIT
g++ -std=c++17 -O2 -Wall -Wextra -shared -fPIC function-a-to-b/v2.3/support/datasystem_log.cpp \
    -o "$build_dir/datasystem-log.so" -ldl
export YR_V2_DS_LOG_DIR="$DATASYSTEM_CLIENT_LOG_DIR"
export YR_V2_DS_SHIM="$build_dir/datasystem-log.so"
export YR_V2_STARTUP="$PWD/function-a-to-b/v2.3/support/runtime-startup"
export PYTHONPATH="$YR_V2_STARTUP${PYTHONPATH:+:$PYTHONPATH}"
export YR_LOG_PATH="$DATASYSTEM_CLIENT_LOG_DIR"
export PYTHONDONTWRITEBYTECODE=1
LD_PRELOAD="$YR_V2_DS_SHIM" "$python" "$PWD/function-a-to-b/v2.3/run.py" "$@"
