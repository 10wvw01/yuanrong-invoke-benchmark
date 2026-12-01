#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/common/config.sh"
root="${YR_V22_RUNS:-$project/../../runs}/$(date -u +%Y%m%dT%H%M%S%N)-v22"
rounds=3
resume=false
pids=()

while (($#)); do
    case "$1" in
        --output) root=${2:?缺少输出路径}; shift 2 ;;
        --smoke) rounds=1; shift ;;
        --resume) resume=true; shift ;;
        --session|--agent-pid|--proxy-pid|--master-pid|--data-worker-pid)
            pids+=("$1" "${2:?缺少参数值}"); shift 2 ;;
        *) printf '未知选项 %s\n' "$1" >&2; exit 2 ;;
    esac
done
# Keep both flags regardless of their order on the command line.
mode=()
if ((rounds == 1)); then mode+=(--smoke); fi
if "$resume"; then mode+=(--resume); fi
root=$(realpath -m -- "$root")
protected=$(realpath -- "$project/../../artifacts/v2.2/20261201-v22-r1")
case "$root/" in "$protected/"*) echo '禁止写入正式实验目录' >&2; exit 2 ;; esac
if "$resume"; then
    test -f "$root/manifest.json"
else
    mkdir -p -- "$(dirname -- "$root")"
    test ! -e "$root"
fi
scratch=$(mktemp -d "${TMPDIR:-/tmp}/yr-v22-preflight.XXXXXXXX")
trap 'rm -f "$scratch/preflight.json" "$scratch/loop.json"; rmdir "$scratch"' EXIT
"$project/preflight.sh" "${pids[@]}" --output-parent "$root" > "$scratch/preflight.json" || {
    cat "$scratch/preflight.json" >&2
    exit 1
}
if ((rounds == 3)); then
    "$python" - "$scratch/preflight.json" <<'PYCODE'
import json, sys
checks = json.load(open(sys.argv[1]))["checks"]
for label, size in (("部署日志", checks["deployment"]["result"]["log_free_bytes"]),
                    ("采集产物", checks["output"]["result"]["free_bytes"])):
    if size < 512 * 1024**2:
        sys.exit(f"{label}可用空间 {size} 字节，三轮采集至少预留 512 MiB。")
PYCODE
fi
if ! "$resume" || [[ ! -f $root/environment/loop-verification.json ]]; then
    "$project/run.sh" --verify-loop "$scratch/loop.json"
fi
profiles=(path benchmark basic control function-system data-system completion function-control completion-control)
status=0
"$project/run.sh" "${pids[@]}" --output "$root" --rounds "$rounds" --profiles "${profiles[@]}" "${mode[@]}" || status=$?
if [[ -d $root/environment ]]; then
    cp -- "$scratch/preflight.json" "$root/environment/preflight.json"
    if [[ -f $scratch/loop.json ]]; then
        cp -- "$scratch/loop.json" "$root/environment/loop-verification.json"
    fi
fi
if ((status != 0)); then exit "$status"; fi
"$python" "$project/analysis/analyze.py" "$root"
"$python" "$project/analysis/state_report.py" "$root"
"$python" "$project/tests/verify_artifacts.py" "$root"
printf 'Run %s\n' "$root"
