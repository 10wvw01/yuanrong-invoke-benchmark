# 元戎 V2.5 M02–M03 函数归因

[报告](report.md) · [源码调用链](source-callgraph.md) · [打点设计](instrumentation-design.md)

单次 1,030 次调用的 Go 原始采样保存在 `run-1/rows`。perf binary 与压缩解码日志跨预热和正式期共用一份，包含按 PID 捕获的全部事件。第 1 次业务调用只记录到 Go 侧和原有 P3 数据，perf 在这次调用之后挂载。阶段化 JSONL 和验收数据位于 `run-1/warmup`、`run-1/formal`。

从仓库根目录复算。

```bash
project=function-a-to-b/v2.5
out=artifacts/v2.5/debug-m02-m03
python3 "$project/analysis/debug_m03.py" "$out/run-1" "$out/analysis"
python3 "$project/analysis/audit_m03_history.py" artifacts/v2.5
```

要从 perf binary 独立复核解码。

```bash
perf script --ns --show-lost-events --show-switch-events \
  -i artifacts/v2.5/debug-m02-m03/run-1/perf.data \
  -F trace:pid,tid,time,event,trace
```

本轮使用 `YR_V25_PATCHED=1 YR_V25_DEBUG_M03=1 ./build.sh SOURCE WHEEL_RUNTIME_SERVICE BUILD`，再用 `YR_V25_PATCHED=1 ./run.sh BUILD --debug-m03 OUTPUT` 启动采样。需使用固定版本 Go 工具链和 wheel，且 perf 和 tracefs 可通过无交互 sudo 访问。正式采样仅执行一轮。
