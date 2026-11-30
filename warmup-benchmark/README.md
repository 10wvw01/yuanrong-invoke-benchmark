# 元戎单机跨进程调用预热对比

基于已运行的元戎 0.10.0 单节点裸机集群，使用 Python 3.11 和 `yr.Config(local_mode=False)`。A、B 是各自独立定义的无状态函数，使用相同默认资源配置、关闭调用重试、返回同一固定字符串。SDK 初始化在计时区间外。每个调用完整取回结果后，才发出下一调用。

| 项目 | 执行方式 |
|---|---|
| E01 | 20 个独立 Driver 分别首次调用 A。每轮 SDK 初始化后等待 Agent 子进程清空，校验新实例、新 Runtime 及按需启动路径。 |
| E02 | 在独立会话验证预启动领取前提。候选 Python 进程全部退出，未发起 A。 |
| E03 | 每轮 E01 后第一次调用 B，逐条校验与 A 的 Instance ID、Runtime ID、PID 和启动 tick 一致。 |
| E04 | 最后一轮 E03 所在实例再执行 100 次 B，接着串行采样 1000 次 B。逐次对照执行日志，并在序列末核对进程启动 tick。 |
| E05 | 在独立会话追踪预启动请求、创建和退出。进程创建的 INFO 日志用来诊断，缺少从请求到真正可领取状态的单调时钟区间。 |

## 正式采样

使用可读 Agent、Proxy 和 Runtime INFO 日志的宿主机账户。确认集群只有一个 Ready Agent，测试期间保持集群空闲，从 `yr health` 获取实际 Agent PID。默认日志来自 `/tmp/yr_sessions/latest/logs`。示例中的 PID 对应本次采样。

```bash
cd /home/ubuntu/codes/openyuanrong
source .venv/bin/activate
yr health
yr status
script="$PWD/benchmark-repo/warmup-benchmark/benchmark_warmup.py"
output_dir=$(mktemp -d /tmp/yr-warmup-results.XXXXXX)
python "$script" --agent-pid 2991349 --output "$output_dir"
```

脚本以独占创建方式保护结果目录，每轮启动新 Driver。所有计时结束后等待 FunctionSystem 的异步 INFO 日志落盘，再关联每个 Trace ID。正式采样的两项输出是 `results.csv` 和 `evidence/runtime-events.log`。归档 CSV 额外保留本轮试采与预启动验证记录。

## 独立验证 Runtime 预启动

在正式采样结束后执行。临时会话使用独立日志和状态目录，随机策略避开已占用的组件端口。退出此命令块时只停止临时会话。

```bash
(
  source /home/ubuntu/codes/openyuanrong/.venv/bin/activate
  isolated=$(mktemp -d /tmp/yr-prestart-check.XXXXXX)
  trap 'yr stop --log-dir-prefix "$isolated"' EXIT
  yr start --master --block false --port-policy random --log-dir-prefix "$isolated" \
    -s 'function_agent.args.runtime_prestart_config="{\"python3.11\":{\"prestartCount\":1}}"'
  yr health --log-dir-prefix "$isolated"
  sleep 32
  rg -a 'prestart|RecycleSubProcess|execute final cmd:' \
    "$isolated"/latest/logs/function_system/*-function_agent.log
  python "$script" --check-wheel-entry
)
```

直接入口检查只通过 stdin 发送第一帧 `{}\n`，保留管道打开并等待子进程。它与独立会话验证均没有业务调用。使用完毕后可在临时目录查看原始日志。

## 数据口径

E01、E03、E04 用 `perf_counter_ns()` 计算从 `invoke()` 前到 `yr.get()` 返回的时长并换算为 ms。PID 启动时间来自 Linux `/proc/<pid>/stat` 的第 22 字段，`boot_before_ns` 为调用前的 `CLOCK_BOOTTIME` 诊断值，转换为 tick 后用于判断创建顺序。A 和 B 均只返回指定字符串，身份读取与关联均在计时区间外执行。

`run=formal,status=valid` 进入统计。`setup` 是 100 次 B 预热。有解析或日志落盘问题的试采批次保留为 `invalid` 或 `excluded`。E05 的三次启动尝试保留为 `invalid`，`blocked` 表示未发起 E02 的业务调用。缺失的计时字段留空。

- [报告与结论](report.md)
- [Runtime 预启动源码分析](Runtime预启动机制源码分析.md)
- [原始数据](results.csv)
- [实验环境](evidence/environment.md)
- [关键运行日志](evidence/runtime-events.log)
