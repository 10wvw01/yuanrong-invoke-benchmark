# openYuanrong V2.3 — B函数累加20000次对照实验

V2.3 继承 V2.2 的业务对象、资源配置、探针位置、采样和统计方法。B 的循环由 1000 次增加到 20000 次，累加和为 200010000。

在仓库根目录运行。所需日志兼容层和探针配置已随 V2.3 一起提供。实验需要已有的 openYuanrong 0.10.0 单节点部署、匹配的 Python 3.11 Runtime ELF，以及 `sudo -n` 的 tracefs/perf 采集权限。Driver 和 Worker 使用普通用户运行。PID 默认值对应本次部署，其他部署须通过 `--agent-pid`、`--proxy-pid`、`--master-pid` 和 `--data-worker-pid` 指定。运行命令前，将下面四个 PID 环境变量设为对应服务的实际进程号。

```bash
v=function-a-to-b/v2.3
r="artifacts/v2.3/$(date +%Y%m%d)-v23-r2"
# 同一天重新采集时，递增末尾的运行编号。
export YR_V2_PYTHON=/path/to/venv/bin/python
"$v/run.sh" --verify-loop "$r/environment/loop-verification.json"
pids=(--agent-pid "$AGENT_PID" --proxy-pid "$PROXY_PID"
      --master-pid "$MASTER_PID" --data-worker-pid "$DATA_WORKER_PID")
"$v/run.sh" "${pids[@]}" --profiles path --rounds 1 --output "$r/preflight"
"$v/run.sh" "${pids[@]}" --profiles benchmark basic control function-system function-control \
  data-system completion completion-control --output "$r"
python3 "$v/analysis/analyze.py" "$r" --preflight "$r/preflight"
python3 "$v/tests/verify_artifacts.py" "$r"
```

| Profile | 每轮作用 |
|---|---|
| path | G1，10 冷、10 热，分支和标识预检，单轮 |
| benchmark | G0，10 冷、1000 热，无原生探针 |
| basic | G2，10 冷、100 热，两处原生边界和 mmap 业务时间戳 |
| function-system | G3，10 冷、100 热，创建、就绪、消息 ID、接收和执行 |
| data-system | G4，10 冷、100 热，三个连续 PUT 区间和对象 ID |
| completion | G5，10 冷、100 热，结果发布、取回、等待解除和 Python 反序列化 |
| control、function-control、completion-control | 各 10 冷、100 热，用于相应的同轮开销比较 |

正式采集运行三轮。每轮只保留第 10 个冷态作业用于预热和热态采样。采集失败后用原参数加 `--resume`，已完成轮次从 manifest 恢复，未完成轮次迁入 `raw/failed-attempts` 后复采。循环验证追踪实际 B 业务函数，并通过实机 Data System 校验输入和输出。

采集和验证只接受 V2.3 运行目录内的输出，客户端日志与临时兼容库也位于该目录。分析可用 `--published-only` 从归档的原生事件窗口复算。报告生成使用 analysis/reference 内随 V2.3 提供的对照统计。累加对照取自 V2.2 正式归档（提交 0c9e955），探针计数取自 V2.1 正式归档。

本次正式实验及独立开销补采的执行记录见 [FDR01–FDR07](../../artifacts/v2.3/20261201-v23-r1/source-analysis/fdr.md)。实测结果见 [完整报告](../../artifacts/v2.3/20261201-v23-r1/summary/report.html) 与 [V2.2/V2.3 对照](../../artifacts/v2.3/20261201-v23-r1/summary/loop-comparison.md)。
