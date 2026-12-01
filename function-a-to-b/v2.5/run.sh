#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: $0 BUILD_DIRECTORY" >&2
    exit 2
fi
yr_command=${YR:-yr}
out=$(realpath "$1")
[[ -x "$out/service/go/bin/goruntime" && -x "$out/driver" ]]
mkdir -p "$out/executor-meta"
session=$(mktemp -d /tmp/yr25.XXXXXXXX)
printf "GO_POC_SESSION %s\n" "$session"
mkdir "$session/driver-logs"
for role in a b a-data b-data; do
    handler="Hello${role^^}"
    case $role in
        a-data) handler=BusinessA ;;
        b-data) handler=BusinessBCompat ;;
    esac
cat > "$out/executor-meta/hello-$role.json" <<META
{
  "funcMetaData": {
    "name": "0-v25-benchmark-go-$role", "version": "\$latest", "tenantId": "default",
    "functionVersionUrn": "sn:cn:yrk:default:function:0-v25-benchmark-go-$role:\$latest",
    "handler": "$handler", "runtime": "go1.13", "timeout": 60
  },
  "codeMetaData": {"storage_type": "local", "code_path": "$out/plugin"},
  "resourceMetaData": {"cpu": 400, "memory": 256},
  "extendedMetaData": {"instance_meta_data": {"minInstance": 0, "concurrentNum": 1, "cacheInstance": 0}}
}
META
done
trap '"$yr_command" stop --log-dir-prefix "$session" >"$session/stop.log" 2>&1' EXIT
"$yr_command" start --master --log-dir-prefix "$session" \
    -s "values.faas_root=\"$out\"" \
    -s "function_proxy.args.runtime_dir=\"$out/service\"" \
    -s "function_agent.args.runtime_dir=\"$out/service\"" > "$session/start.log" 2>&1
info="$session/yr_current_master_info"
ip=$(sed -n 's/.*local_ip:\([^,]*\).*/\1/p' "$info")
bus=$(sed -n 's/.*bus:\([^,]*\).*/\1/p' "$info")
ds=$(sed -n 's/.*ds-worker:\([^,]*\).*/\1/p' "$info")
export LD_LIBRARY_PATH="$out/service/go/bin"
export YR_LOG_PATH="$session/driver-logs"
timeout 25 "$out/driver" --server "$ip:$bus" --data-system "$ip:$ds" --init-only
args=()
if [[ ${YR_V25_PATCHED:-0} == 1 ]]; then args+=(--business); fi
timeout 35 "$out/driver" --server "$ip:$bus" --data-system "$ip:$ds" --library "$LD_LIBRARY_PATH" "${args[@]}"
