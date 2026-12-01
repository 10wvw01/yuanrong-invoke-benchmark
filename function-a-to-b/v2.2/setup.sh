#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common/config.sh"
start=false
if [[ ${1:-} == --start && $# == 1 ]]; then
    start=true
elif (($#)); then
    printf '%s\n' '用法 setup.sh [--start]' >&2
    exit 2
fi
[[ $(uname -sm) == 'Linux x86_64' ]] || { echo '需要 Linux x86_64' >&2; exit 1; }
for command in python3.11 gcc g++ readelf objdump perf sha256sum git; do
    command -v "$command" >/dev/null
done
if [[ ! -x "$python" ]]; then
    python3.11 -m venv "${YR_V22_VENV:-$project/.venv}"
fi
"$python" -c 'import sys; assert sys.version_info[:2] == (3, 11)'
if [[ -n ${YR_V22_WHEELHOUSE:-} ]]; then
    "$python" -m pip install --find-links "$YR_V22_WHEELHOUSE" -r "$project/requirements.txt"
else
    "$python" -m pip install -r "$project/requirements.txt" -r "$project/common/official-wheels.txt"
fi
"$python" -m pip check
sdk=$(native_runtime)
check_runtime "$sdk"
sha256sum "$sdk"
readelf -n "$sdk" | awk '/Build ID:/'
if "$start"; then
    prefix="${YR_V22_DEPLOY_DIR:-/tmp/yr_sessions}"
    if pgrep -x function_agent >/dev/null || [[ -e $prefix/latest ]]; then
        printf '%s\n' '检测到已有进程部署，请设置 YR_V22_SESSION 后复用。' >&2
        exit 1
    fi
    "$(dirname "$python")/yr" start --master --log-dir-prefix "$prefix"
    printf 'export YR_V22_SESSION=%q\n' "$prefix/latest"
fi
printf 'Python %s\n已有进程部署请配置 YR_V22_SESSION。独占测试机可运行 %s start --master。\n' "$python" "$(dirname "$python")/yr"
