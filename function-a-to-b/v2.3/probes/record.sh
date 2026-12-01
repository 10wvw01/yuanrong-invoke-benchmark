#!/usr/bin/env bash
set -euo pipefail
binary=$1 directory=$2 pids=$3 group=$4 profile=$5
[[ $profile =~ ^(path|basic|function-system|data-system|completion)$ ]]
[[ $pids == all && $group =~ ^yr23_[0-9]+$ ]]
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
profiles={"basic":"p1 p2", "function-system":"p1 p2 d1 grpcwrite d2 d3 d4 executor inline queued custom general create_async create_ready runtime_init runtime_init_end stream_serialize", "data-system":"p1 p2 dsput dsget dsget_end business_create u3", "completion":"p1 p2 r2 r3 get get_end ready notify block wait_end wait wait_before_end dsput dsget dsget_end small completion_alloc write_buffer_end", "path":""}
spec=json.load(open(sys.argv[1]))
spec.update(json.load(open(sys.argv[3])))
for name,(mode,offset,*args) in spec.items():
    if sys.argv[2]=="path" or name in profiles[sys.argv[2]].split():
        print(mode,"point_"+name,hex(offset),*args)' "$(dirname "$0")/../../v2.1/probes/spec.json" "$profile" "$(dirname "$0")/extra.json")
perf record --clockid CLOCK_MONOTONIC_RAW -m 128 -D -1 --control="fifo:$directory/control,$directory/ack" \
    -a "${args[@]}" -o "$directory/perf.data"
