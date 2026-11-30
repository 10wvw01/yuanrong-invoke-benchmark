# 元戎热态跨进程调用时延拆解

以元戎 0.10.0 的 E04 流程执行 Control 和 Profiling。每组在独立 Driver 中调用 A 创建实例、首次调用 B、串行预热 B 100 次、正式串行采样 B 1000 次。A 和 B 独立定义，使用相同资源和相同返回字符串。SDK 初始化、身份确认、探针装卸及离线关联均位于调用计时区间外。

## 复现

需要 Linux x86-64、运行中的单节点元戎 0.10.0 裸机 wheel 部署、Python 3.11、支持 `--clockid` 和 FIFO 控制的 `perf`，以及可向 tracefs 注册 uprobe 和读取 perf 数据的 sudo 权限。请使用独占测试时段，并从 `yr health` 读取实际单节点 Agent PID。

```bash
cd /home/ubuntu/codes/openyuanrong
source .venv/bin/activate
yr health
yr status
output_dir=$(mktemp -d /tmp/yr-latency-results.XXXXXX)
PYTHONDONTWRITEBYTECODE=1 python benchmark-repo/latency-breakdown/benchmark_latency.py \
  --agent-pid 2991349 --output "$output_dir"
```

默认日志位置是 `/tmp/yr_sessions/latest/logs`。可用 `--log-dir` 指定现有会话的日志目录。脚本使用独占文件创建保护已有结果。两组共享已安装的 wheel，Profiling 在 Driver PID 及其线程上挂两条 perf uprobe。脚本检查 `fnruntime` 的 SHA-256，以保证偏移和 ABI 对应已核对的构建。换用其他构建时需重新由反汇编核对两个文件偏移与 Request ID 的取值位置。

Control 启动后只采 T0、T1。两组都把本目录的 `instrumentation` 加入自己执行实例的 Python 搜索路径；仅 Profiling 通过本次创建选项设置共享缓冲区，触发 `sitecustomize.py` 在该 Runtime 的进程内安装 P3、P4 钩子。该钩子执行原有 handler 的加载和参数解析逻辑，只在业务调用语句前后读取时钟，随后向预分配的 tmpfs 映射写一对时间戳。执行结束后自动注销 uprobe，关闭临时文件与映射。

## 数据

`results.csv` 保留各请求的计时点、Request ID、Trace ID、实例和 Runtime 身份以及校验状态。`*_ns` 是原始纳秒值，`*_ms` 是派生时长。Control 的 P1～P4 和阶段字段为空。正式统计筛选 `run=scoped,phase=formal,status=valid`。每组 A、首次 B 和 100 次热身标记为 `setup`；试采和中止批次的状态及理由见表内记录与报告。原始日志在当前会话目录，仓库中保存了可公开的证据摘录。

- [实验报告](report.md)
- [源码路径与打点依据](元戎端到端调用关键路径源码分析.md)
- [原始数据](results.csv)
- [环境与运行证据](evidence/environment.md)
