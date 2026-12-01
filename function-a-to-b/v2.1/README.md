# 元戎 V2.1 关键路径诊断

在 benchmark 仓库根目录执行，默认 Python 为上级目录的既有 `.venv`。脚本复用 V2 的 SDK 哈希和 DataSystem 日志兼容修复，依赖本地 0.10.0 会话、x86-64、perf、tracefs、g++，以及本机已授权的 `sudo -n`。仅独立 perf 采集器提权。Driver、Runtime A/B 使用普通用户。输出目录须不存在。

```bash
function-a-to-b/v2.1/run.sh --preflight-only --output artifacts/v2.1/<smoke>
function-a-to-b/v2.1/run.sh --agent-pid 2991349 --output artifacts/v2.1/<run>
function-a-to-b/v2.1/run.sh --profile m05 --output artifacts/v2.1/<run>/lean-m05
path_to_python function-a-to-b/v2.1/analysis/summarize.py artifacts/v2.1/<run>
```

最后一步的 Python 需能导入 Matplotlib。采集器的原始 perf、SDK 全量运行日志、未脱敏 Proxy 日志与失败预检记录在实验主机保存。发布数据包含 Request/Trace ID、Object ID、TID、Runtime ID、原始采样、结构化事件和脱敏的 Proxy/Agent 证据。

[源码分析](docs/关键路径源码分析.md) · [实验设计](docs/实验设计方案.md)
