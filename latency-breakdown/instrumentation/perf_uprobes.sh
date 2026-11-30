#!/usr/bin/env bash
# 使用 perf_event_attr.clockid 采集内核生成的 CLOCK_MONOTONIC_RAW 时间戳。
set -euo pipefail
action=$1
directory=$2
group=$3
[[ $group =~ ^yr_lb_[a-zA-Z0-9]+$ ]]
events=/sys/kernel/tracing/uprobe_events
case $action in
  record)
    binary=$(realpath "$4")
    driver=$5
    [[ $driver =~ ^[0-9]+$ ]]
    [[ $binary != *[[:space:]]* ]]
    [[ $(sha256sum "$binary" | cut -d' ' -f1) == 520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a ]]
    registered=()
    cleanup() {
      local event
      for event in "${registered[@]}"; do
        printf '%s\n' "-:$group/$event" >> "$events"
      done
    }
    trap cleanup EXIT
    printf 'p:%s/p1 %s:0x8335e0 req=+0(+0x250(+0(%%si))):ustring\n' "$group" "$binary" >> "$events"
    registered+=(p1)
    printf 'p:%s/p2 %s:0x834216 req=+0(+0x250(+0(%%bx))):ustring\n' "$group" "$binary" >> "$events"
    registered+=(p2)
    # 由 benchmark 的唯一目录同步启动和结束，perf 落盘发生在异步消费者。
    timeout --signal=INT 90s perf record -p "$driver" --clockid CLOCK_MONOTONIC_RAW -m 256 -D -1 \
      --control="fifo:$directory/perf.control,$directory/perf.ack" \
      -e "$group:p1" -e "$group:p2" -o "$directory/perf.data"
    ;;
  decode)
    perf script --ns -i "$directory/perf.data" -F trace:pid,tid,time,event,trace
    ;;
  attributes) perf evlist -v -i "$directory/perf.data" ;;
  *) exit 2 ;;
esac
