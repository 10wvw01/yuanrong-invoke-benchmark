#!/bin/bash
set -euo pipefail
native=$(realpath "$1")
out=$(realpath "$2")
shift 2
trace=/sys/kernel/tracing/uprobe_events
group=yr25_precheck_$$
control="$out/control"
ack="$out/ack"
mkfifo "$control" "$ack"
exec 3<>"$control" 4<>"$ack"
events=()
cleanup() {
    if [[ -n ${perf_pid:-} ]]; then
        printf 'stop\n' >&3
        wait "$perf_pid" || true
    fi
    for e in "${events[@]}"; do sudo -n bash -c 'printf "%s\n" "$1" >> "$2"' _ "-:$group/$e" "$trace"; done
    sudo -n cat "$trace" | awk -v group="$group" '$1 ~ (":" group "/") {print}' > "$out/remaining-probes.txt"
    rm -f "$control" "$ack"
    [[ ! -s "$out/remaining-probes.txt" ]]
}
trap cleanup EXIT
[[ $(sha256sum "$native" | cut -d' ' -f1) == 2621b0c6444c966f9a93210f0270e7ad06cdf6f559dbbfd5848cdc0d21c18bed ]]
register() {
    local mode=$1 name=$2 offset=$3 field=${4:-}
    sudo -n bash -c 'printf "%s\n" "$1" >> "$2"' _ "$mode:$group/$name $native:$offset $field" "$trace"
    events+=("$name")
}
register p p1 0x72d880 'request=+0(+0x250(+0(%si))):ustring'
register p p2 0x72e4b6 'request=+0(+0x250(+0(%bx))):ustring'
case ${YR_V25_PROBE_GROUP:-G1} in
    G1|G2) ;;
    DebugM01)
        [[ $(readelf -n "$native" | awk '/Build ID:/ {print $3}') == f33b92ccaf063c1529d25025c0b7003735801a27 ]]
        manifest=$(dirname "$(realpath "$0")")/m01-functions.tsv
        while IFS=$'\t' read -r event offset rest; do
            [[ $event == '# event' ]] && continue
            register p "$event" "0x$offset"
            register r "${event}_end" "0x$offset"
        done < "$manifest"
        ;;

    G3)
        register p init 0x441870
        register r init_end 0x441870
        register p callback 0x1b65d0
        ;;
    G4|G5)
        register p get 0x43d200 'object=+0(+0(%si)):ustring'
        register r get_end 0x43d200
        register p put 0x42f5c0 'object=+0(%si):ustring'
        register r put_end 0x42f5c0
        if [[ $YR_V25_PROBE_GROUP == G5 ]]; then
            register p incref 0x43a030 'object=+0(+0(%si)):ustring'
            register p decref 0x43a740 'object=+0(+0(%si)):ustring'
        fi
        ;;
    *) echo "Unsupported probe group" >&2; exit 2 ;;
esac
printf '%s\n' "${events[@]}" > "$out/probe-inventory.txt"
perf_events=$(printf "$group:%s," "${events[@]}")
extra=()
ring_pages=128
if [[ ${YR_V25_PROBE_GROUP:-G1} == DebugM01 ]]; then
    ring_pages=1024
    extra=(-e sched:sched_switch -e sched:sched_wakeup -e syscalls:sys_enter_futex -e syscalls:sys_exit_futex)
fi
sudo -n perf record "${extra[@]}" --clockid CLOCK_MONOTONIC_RAW -m "$ring_pages" -D -1 --control="fifo:$control,$ack" \
    -a -e "${perf_events%,}" -o "$out/perf.data" > "$out/perf-record.log" 2>&1 &
perf_pid=$!
printf 'enable\n' >&3
read -rt 15 -u 4 reply
[[ $reply == ack ]]
result=0
"$@" > "$out/driver.log" 2>&1 || result=$?
printf 'stop\n' >&3
wait "$perf_pid"
unset perf_pid
sudo -n perf evlist -v -i "$out/perf.data" > "$out/perf-attributes.log"
sudo -n perf script --ns --show-lost-events -i "$out/perf.data" \
    -F trace:pid,tid,time,event,trace > "$out/perf-decoded.log"
sudo -n chown "$(id -u):$(id -g)" "$out/perf.data"
exit "$result"
