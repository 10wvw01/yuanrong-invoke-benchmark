# V2.5 M01 函数级采集

唯一一次运行完成 1,030 次调用，正式期完整关联 992/1,000。基于完整样本的诊断、失败验收和优化候选见 [报告](report.md)。固定源码和 P1 证据见 [调用链](source-callgraph.md)，计时与配对见 [打点设计](instrumentation-design.md)。

[按函数进入顺序排列的统计](analysis/function-execution-order.csv) 包括线程角色、父调用、源码位置及 Inclusive / Exclusive 分布。

当前目录保留一份跨越两个阶段的原始 perf 数据，方便复查事件丢失与跨阶段状态。按阶段的文本和 JSONL 位于 `run-1/warmup`、`run-1/formal`。两段文本为分析视图，时间按样本窗口裁剪。`run-1/perf-decoded.log.gz` 保留分析相关的完整事件流和所有 perf 丢失记录。全系统原始事件以无损 `perf.data.zst` 保存。

从仓库根目录复核已保存的采集数据。

```bash
project=function-a-to-b/v2.5
experiment=artifacts/v2.5/debug-m01
python3 "$project/analysis/debug_m01.py" "$experiment/run-1" "$experiment/analysis"
```

脚本生成表格后以状态 1 退出，对应本次采集验收失败。要独立解码原始 perf 文件，可执行以下命令。

```bash
run=artifacts/v2.5/debug-m01/run-1
zstd -d "$run/raw/perf.data.zst" -o /tmp/debug-m01-perf.data
perf script --ns --show-lost-events -i /tmp/debug-m01-perf.data \
  -F trace:pid,tid,time,event,trace > /tmp/debug-m01-perf-decoded.log
```

新采集模式使用 V2.5 相同 wheel、编译工具链和 POSIX 补丁。以下仅说明如何启用该模式。采集提交和交付提交之间的改动记录见打点设计。

```bash
cd function-a-to-b/v2.5
export GO=/path/to/go1.24.1/bin/go
export YR_V25_PATCHED=1
export PATH=/path/to/venv/bin:$PATH
YR_V25_DEBUG_M01=1 ./build.sh "$source_repo" "$runtime_service" "$new_build"
./run.sh "$new_build" --debug-m01 "$new_output"
python3 analysis/debug_m01.py "$new_output" "$new_output/analysis"
```
