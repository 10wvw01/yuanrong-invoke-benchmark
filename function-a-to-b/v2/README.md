# A→B 时延实验 V2

从 benchmark 仓库根目录运行。脚本默认使用同级的既有 Python 3.11 虚拟环境，也可通过 `YR_V2_PYTHON` 指定解释器。传入本机 Function Agent PID，使用尚不存在的结果目录。

```bash
function-a-to-b/v2/run.sh --agent-pid 2991349 --diagnostic-only \
  --output artifacts/v2/<diagnostic_id>
function-a-to-b/v2/run.sh --agent-pid 2991349 --native-probes \
  --output artifacts/v2/<run_id>
../.venv/bin/python function-a-to-b/v2/summarize.py artifacts/v2/<run_id>
```

正式入口先在独立作业执行冷、热诊断，再检查 DataSystem 日志和五段时间戳。原生探针复用 V1 的二进制哈希、探针偏移和 perf 时钟校验，需要运行用户已有 tracefs/perf 权限。诊断以 B 请求 ID 和 A PID 关联 P1/P2，以输入、输出 Object ID 关联 B 内打点。B 结构化记录在 P4 后写出，因此诊断 M05 包含这次写出成本。报告工具需要 Matplotlib 来生成 PNG。

每轮冷态作业独立初始化与回收，第 10 个作业保留到预热和 1000 次正式调用完成。稳定性采用第二组与第一组各五个样本中位数的差值除以第一组中位数，并用最近十个值是否处于这十个样本中位数的 0.5–2 倍作为明显异常判断。超过 20 次的预热单独存档。StdDev 为样本标准差，CV 为样本标准差除以均值。所有正式样本通过 SDK 原生日志逐条核对 A/B 执行身份。

## 当前 0.10.0 构建

已接受 KVM。Driver 和 Runtime A/B 以当前普通用户启动。仅 `--native-probes` 对已有的 V1 perf 采集脚本使用 `sudo -n`，用来注册探针、读取本次诊断的 perf 数据及卸载探针。

`run.sh` 核对实际 Python 原生扩展的 SHA-256，编译只在本次实验生效的日志兼容库，并由 `runtime-startup/sitecustomize.py` 在 SDK 初始化前设置静态链接的 DataSystem 日志标志。该工程的 `fnruntime` 包含实际使用的客户端，独立的 `libdatasystem.so` 不是本调用路径。兼容库通过当前进程的加载地址定位审核过的符号，保留独立的客户端日志目录。既有 wheel 和共享服务无需修改。

正式运行结束后，可串行采集重复诊断。以下命令记录 10 对冷态和完成 20 次预热后的热态观测，并用它们生成分段柱状图。

```bash
function-a-to-b/v2/run.sh --agent-pid 2991349 --native-probes --diagnostic-only \
  --diagnostic-jobs 10 --diagnostic-warmup 20 --output artifacts/v2/<diagnostic_id>
../.venv/bin/python function-a-to-b/v2/summarize.py artifacts/v2/<run_id> \
  --diagnostic artifacts/v2/<diagnostic_id>/diagnostic
```
