#!/usr/bin/env bash
set -euo pipefail
binary=$1 directory=$2 pids=$3 group=$4 profile=$5
[[ $profile == all || $profile == m05 ]]
[[ $pids =~ ^[0-9]+,[0-9]+$ && $group =~ ^yr21_[0-9]+$ ]]
[[ $(sha256sum "$binary" | cut -d' ' -f1) == 520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a ]]
events=/sys/kernel/tracing/uprobe_events
registered=()
cleanup() {
    local event
    for event in "${registered[@]}"; do printf '%s\n' "-:$group/$event" >> "$events"; done
}
trap cleanup EXIT
args=()
while read -r mode event offset fields; do
    printf '%s:%s/%s %s:%s %s\n' "$mode" "$group" "$event" "$binary" "$offset" "$fields" >> "$events"
    registered+=("$event")
    args+=(-e "$group:$event")
done < <(python3 -c 'import json,sys
keep={"p1","p2","r2","r3","notify","r4","wait_before_end","get","dsput","dsget"}
for name,(mode,offset,*args) in json.load(open(sys.argv[1])).items():
    if sys.argv[2]=="all" or name in keep:
        print(mode,"point_"+name,hex(offset),*args)' "$(dirname "$0")/spec.json" "$profile")
perf record --clockid CLOCK_MONOTONIC_RAW -m 128 -D -1 --control="fifo:$directory/control,$directory/ack" \
    -p "$pids" "${args[@]}" -o "$directory/perf.data"
