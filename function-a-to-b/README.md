# 单机双 Runtime 跨进程函数调用

在单节点裸机进程隔离集群上测量从 A 提交 B 到 A 获取 B 完成结果的时延。B 通过 DataSystem 读取 100 KiB ASCII 文本，追加 100 KiB，写入新对象并返回引用。按 1 次冷态、10 次完整业务预热和 100 次正式采样串行执行。

## 环境要求

- Linux，2 核和 4 GB 级内存，Python 3.11。
- 元戎 Python SDK、Runtime、FunctionSystem 和 DataSystem 均为 0.10.0。
- 单节点进程隔离的元戎集群已运行，Python Runtime 未配置预启动，Function Agent 与 Driver 位于同一 PID 命名空间。
- `config/app_config.json` 由 Driver 读取并直接传给 SDK `InvokeOptions`，A、B 分别使用 300m 和 400m CPU，内存各 256 MB，实例并发均为 1，重试次数为 0。

## 复现

激活安装了上述 wheel 的 Python 3.11 环境。在本目录运行。根据 `yr health` 的 Function Agent PID 和会话日志目录填写变量。输出目录需为新路径。先运行探针，确认其两个 Runtime 均退出，再启动正式作业。

```bash
yr health
agent_pid=2991349
log_dir=/tmp/yr_sessions/latest/logs
work_dir=$(mktemp -d)
script="$PWD/benchmark.py"

(
  cd "$work_dir"
  python "$script" --agent-pid "$agent_pid" --log-dir "$log_dir" --probe --output probe >probe.log 2>&1 &&
  python "$script" --agent-pid "$agent_pid" --log-dir "$log_dir" --output formal >formal.log 2>&1
)
printf '%s\n' "$work_dir"
```

探针执行两次完整链路，检查输入和输出引用、数据内容、启动时间、进程隔离及复用。正式运行将过程证据写入 `formal/evidence/`，并在所有验收检查、SDK 清理通过后生成 CSV。运行失败时查看对应的驱动日志与过程记录。

- [正式原始数据](results.csv) 包含 100 个正式样本。[冷态与预热数据](warmup.csv) 包含 1 个冷态和 10 个预热样本。
- CSV 保留请求 trace、B 完成对象 ID、两份业务数据对象 ID、进程身份、校验结果和纳秒时间戳。`duration_ns` 是统计输入。
- [报告](report.md) 给出流程、计时边界与最近秩统计。[环境与 API 核对](evidence/environment.md) 记录安装、配置与探针结论。
