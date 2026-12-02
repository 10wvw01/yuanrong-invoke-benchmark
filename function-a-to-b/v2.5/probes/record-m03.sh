#!/usr/bin/env bash
set -euo pipefail
native=$(realpath "$1")
root=$(realpath "$2")
shift 2
manifest=$(dirname "$(realpath "$0")")/m03-functions.tsv
proxy=$YR_V25_M03_PROXY_EXE
trace=/sys/kernel/tracing/uprobe_events
group=yr25_m03_$$
events=()
cleanup() {
    local name
    if [[ -n ${perf_pid:-} ]]; then
        printf 'stop\n' >&3
        wait "$perf_pid" || true
    fi
    if [[ -n ${driver_pid:-} ]]; then
        kill "$driver_pid" 2>/dev/null || true
        wait "$driver_pid" 2>/dev/null || true
    fi
    for name in "${events[@]}"; do
        sudo -n bash -c 'printf "%s\n" "$1" >> "$2"' _ "-:$group/$name" "$trace"
    done
    sudo -n cat "$trace" | awk -v group="$group" '$1 ~ (":" group "/")' > "$root/remaining-probes.txt"
    [[ ! -s "$root/remaining-probes.txt" ]]
}
trap cleanup EXIT
register() {
    local mode=$1 name=$2 file=$3 offset=$4 fetch=$5
    [[ $fetch != - ]] || fetch=
    sudo -n bash -c 'printf "%s\n" "$1" >> "$2"' _ "$mode:$group/$name $file:0x$offset $fetch" "$trace"
    events+=("$name")
}
check_elf() {
    local file=$1 sha=$2 id=$3
    [[ $(sha256sum "$file" | cut -d' ' -f1) == "$sha" ]]
    [[ $(readelf -n "$file" | awk '/Build ID:/ {print $3}') == "$id" ]]
}
check_elf "$native" 2621b0c6444c966f9a93210f0270e7ad06cdf6f559dbbfd5848cdc0d21c18bed f33b92ccaf063c1529d25025c0b7003735801a27
check_elf "$proxy" dbc5b1b1a6588490ad703263fdff383f47f4b45bc13a6907982be6fe83d673ae 43d0a17d214bb0dd5174bfb40f12b5c858c95933
while IFS=$'\t' read -r role name offset mode fetch source; do
    file=$native
    [[ $role != Proxy ]] || file=$proxy
    register p "$name" "$file" "$offset" "$fetch"
    if [[ $mode == pair ]]; then
        register r "${name}_end" "$file" "$offset" -
    fi
done < "$manifest"
cp "$manifest" "$root/probe-inventory.tsv"
[[ ${1:-} != --probe-preflight ]] || exit 0
"$@" >"$root/driver.log" 2>&1 &
driver_pid=$!
rows=$root/rows
for ((attempt=0; attempt<600; attempt++)); do
    [[ ! -f "$rows/process-identities.json" ]] || break
    kill -0 "$driver_pid"
    sleep 0.1
done
pids=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["a"]["PID"],d["proxy_pid"],d["b"]["PID"],sep=",")' "$rows/process-identities.json")
cp "$rows/process-identities.json" "$root/"
for pid in ${pids//,/ }; do
    awk -v native="$native" -v proxy="$proxy" '$6==native || $6==proxy' "/proc/$pid/maps" > "$root/maps-$pid.txt"
    [[ -s "$root/maps-$pid.txt" ]]
done
mkfifo "$root/control" "$root/ack"
exec 3<>"$root/control" 4<>"$root/ack"
events_arg=$(printf "$group:%s," "${events[@]}")
sudo -n perf record --clockid CLOCK_MONOTONIC_RAW -m 512 -D -1 --switch-events \
    --control="fifo:$root/control,$root/ack" -p "$pids" -e "${events_arg%,}" \
    -o "$root/perf.data" > "$root/perf-record.log" 2>&1 &
perf_pid=$!
printf 'enable\n' >&3
read -rt 15 -u 4 ack
[[ $ack == ack ]]
touch "$rows/perf-active"
status=0
wait "$driver_pid" || status=$?
unset driver_pid
printf 'stop\n' >&3
wait "$perf_pid"
unset perf_pid
sudo -n chown "$(id -u):$(id -g)" "$root/perf.data"
perf evlist -v -i "$root/perf.data" > "$root/perf-attributes.log"
perf script --ns --show-lost-events --show-switch-events -i "$root/perf.data" \
    -F trace:pid,tid,time,event,trace > "$root/perf-decoded.log"
unlink "$root/control"
unlink "$root/ack"
exit "$status"
