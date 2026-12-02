#!/usr/bin/env bash
set -euo pipefail
if [[ $# < 1 || $# > 3 ]]; then
    echo "Usage: $0 BUILD_DIRECTORY [PATH_PRECHECK_OUTPUT | --smoke OUTPUT | --formal OUTPUT | --resume OUTPUT | --recheck OUTPUT | --debug-m01 OUTPUT | --debug-m03 OUTPUT]" >&2
    exit 2
fi
yr_command=${YR:-yr}
if [[ ${2:-} == --debug-m01 ]]; then
    [[ $# == 3 && ${YR_V25_PATCHED:-0} == 1 && -f "$1/debug-m01-build" ]]
    root=$(realpath -m "$3")
    mkdir -p "$(dirname "$root")"
    mkdir "$root"
fi
if [[ ${2:-} == --debug-m03 ]]; then
    [[ $# == 3 && ${YR_V25_PATCHED:-0} == 1 && -f "$1/debug-m03-build" ]]
    root=$(realpath -m "$3")
    mkdir -p "$(dirname "$root")"
    mkdir "$root"
fi
out=$(realpath "$1")
driver=${YR_V25_DRIVER:-$out/driver}
[[ -x "$out/service/go/bin/goruntime" && -x "$driver" ]]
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
if [[ $# == 3 ]]; then
    [[ ${YR_V25_PATCHED:-0} == 1 ]]
    here=$(cd "$(dirname "$0")" && pwd)
    if [[ $2 == --debug-m03 ]]; then
        printf '%s\n' "$session" > "$root/session-path.txt"
        export YR_V25_WORKLOAD_PROFILE=DebugM03
        YR_V25_M03_PROXY_PID=$(ss -H -ltnp "sport = :$bus" | sed -n 's/.*"function_proxy",pid=\([0-9]*\),.*/\1/p' | sort -u)
        [[ $YR_V25_M03_PROXY_PID =~ ^[0-9]+$ ]]
        export YR_V25_M03_PROXY_PID
        YR_V25_M03_PROXY_EXE=$(readlink -f "/proc/$YR_V25_M03_PROXY_PID/exe")
        export YR_V25_M03_PROXY_EXE
        "$here/probes/record-m03.sh" "$LD_LIBRARY_PATH/libcpplibruntime.so" "$root" "$driver" \
            --server "$ip:$bus" --data-system "$ip:$ds" --library "$LD_LIBRARY_PATH" \
            --debug-m03 "$root/rows"
        exit
    fi
    if [[ $2 == --debug-m01 ]]; then
        printf '%s\n' "$session" > "$root/session-path.txt"
        cp "$out"/debug-go-{version,overhead}.txt "$root/"
        export YR_V25_WORKLOAD_PROFILE=DebugM01
        YR_V25_PROBE_GROUP=DebugM01 "$here/probes/record-path.sh" \
            "$LD_LIBRARY_PATH/libcpplibruntime.so" "$root" "$driver" \
            --server "$ip:$bus" --data-system "$ip:$ds" --library "$LD_LIBRARY_PATH" \
            --debug-m01 "$root/rows"
        exit
    fi
    if [[ $2 == --recheck ]]; then
        root=$(realpath -m "$3")
        mkdir "$root"
        read -r -a diagnostics <<<"${YR_V25_RECHECK_GROUPS:?Set YR_V25_RECHECK_GROUPS}"
        for profile in "${diagnostics[@]}"; do
            case $profile in
                G2|G4) control=Control ;;
                G3) control=Control-G3 ;;
                G5) control=Control-G5 ;;
                *) exit 2 ;;
            esac
            mkdir "$root/$profile"
            common=(--server "$ip:$bus" --data-system "$ip:$ds" --library "$LD_LIBRARY_PATH")
            for capture in "$control" "$profile"; do
                directory="$root/$profile/$capture"
                command=("$driver" "${common[@]}" --capture-group "$capture" --output "$directory")
                if [[ $capture == "$profile" ]]; then
                    command=("$here/probes/record-path.sh" "$LD_LIBRARY_PATH/libcpplibruntime.so" "$directory" "${command[@]}")
                fi
                for attempt in {1..12}; do
                    mkdir "$directory"
                    if YR_V25_PROBE_GROUP=$capture "${command[@]}" > "$directory/capture.log" 2>&1; then
                        break
                    fi
                    if [[ $attempt == 12 ]]; then
                        echo "Recheck failed for $profile/$capture; see $directory/capture.log" >&2
                        exit 1
                    fi
                    mv "$directory" "$directory.attempt-$attempt.failed"
                    printf 'GO_RECHECK_RETRY %s %s attempt=%s\n' "$profile" "$capture" "$attempt"
                done
            done
            printf 'GO_RECHECK_COMPLETE %s %s\n' "$profile" "$control"
        done
        exit
    fi
    mode=()
    case $2 in
        --smoke) mode+=(--smoke) ;;
        --formal) ;;
        --resume) mode+=(--resume) ;;
        *) exit 2 ;;
    esac
    "$driver" --server "$ip:$bus" --data-system "$ip:$ds" \
        --library "$LD_LIBRARY_PATH" --matrix "$(realpath -m "$3")" \
        --probe-runner "$here/probes/record-path.sh" "${mode[@]}"
    exit
fi
timeout 25 "$driver" --server "$ip:$bus" --data-system "$ip:$ds" --init-only
args=()
if [[ ${YR_V25_PATCHED:-0} == 1 ]]; then args+=(--business); fi
timeout 35 "$driver" --server "$ip:$bus" --data-system "$ip:$ds" --library "$LD_LIBRARY_PATH" "${args[@]}"

if [[ $# == 2 ]]; then
    [[ ${YR_V25_PATCHED:-0} == 1 ]]
    precheck=$(realpath "$2")
    [[ -d $precheck ]]
    for index in {1..10}; do
        hot=0
        if [[ $index == 10 ]]; then hot=10; fi
        timeout 120 "$driver" --server "$ip:$bus" --data-system "$ip:$ds" \
            --library "$LD_LIBRARY_PATH" --path-job "$precheck/job-$index" \
            --hot-count "$hot" > "$precheck/job-$index.log" 2>&1
    done
fi
