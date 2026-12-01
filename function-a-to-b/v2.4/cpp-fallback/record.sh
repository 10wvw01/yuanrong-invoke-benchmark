#!/usr/bin/env bash
set -euo pipefail
sdk=$1
worker=$2
worker_hash=$3
offset=$4
out=$5
group=$6
extra=$7
[[ $group =~ ^yr24_[0-9]+$ ]]
[[ $offset =~ ^0x[[:xdigit:]]+$ ]]
[[ $(sha256sum "$sdk" | cut -d' ' -f1) == 520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a ]]
[[ $(sha256sum "$worker" | cut -d' ' -f1) == "$worker_hash" ]]
events=/sys/kernel/tracing/uprobe_events
names=()
options=()
cleanup() {
    for name in "${names[@]}"; do
        printf '%s\n' "-:$group/$name" >> "$events"
    done
}
trap cleanup EXIT
add() {
    local kind=$1 name=$2 target=$3
    shift 3
    printf '%s\n' "$kind:$group/$name $target $*" >> "$events"
    names+=("$name")
    options+=(-e "$group:$name")
}
add p p1 "$sdk:0x8335e0" 'req=+0(+0x250(+0(%si))):ustring'
add p p2 "$sdk:0x834216" 'req=+0(+0x250(+0(%bx))):ustring'
add p p3 "$worker:$offset"
add r p4 "$worker:$offset"
while IFS=$'\t' read -r kind name binary digest position fields; do
    [[ $kind =~ ^[pr]$ && $name =~ ^[a-z0-9_]+$ && $position =~ ^0x[[:xdigit:]]+$ ]]
    [[ $(sha256sum "$binary" | cut -d' ' -f1) == "$digest" ]]
    add "$kind" "$name" "$binary:$position" "$fields"
done < "$extra"
perf record --clockid CLOCK_MONOTONIC_RAW -m 128 -D -1 \
    --control="fifo:$out/control,$out/ack" -a "${options[@]}" -o "$out/perf.data"
