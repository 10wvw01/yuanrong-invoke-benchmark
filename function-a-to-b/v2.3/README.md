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

## 目录与文件说明

实验从 `run.sh` 进入，由 `run.py` 调度采样、`workload.py` 执行 A → B。采集完成后，用 `analysis/analyze.py` 生成统计与报告，再用 `tests/verify_artifacts.py` 检查产物。

### 顶层文件

| 文件 | 作用 |
|---|---|
| `README.md` | 说明真机运行条件、执行命令、采集模式、目录结构和实验结果入口。 |
| `run.sh` | 真机启动入口。核对 Runtime 二进制，编译 Data System 日志兼容库，设置环境变量，再启动 `run.py`。 |
| `run.py` | 组织冷态作业、预热与串行热态采样，按采集模式启停探针，记录进程身份、样本和运行清单，并支持恢复未完成的采集。 |
| `workload.py` | 定义 A 和 B 两个无状态函数。A 写入 10 KB 并调用 B。B 读取数据，在 `business()` 中累加整数 1 至 20000，结果为 `200010000`，随后追加 10 KB 并写回 20 KB。 |
| `buffer_marks.py` | 定义 B 通过内存映射文件写出的定长记录，保存读取、累加、追加和写回的时间点，由 Driver 在 T1 后导出。 |
| `completion_marks.py` | 在 A 通过 SDK 取回 B 的完成结果期间，单独测量 Python 反序列化耗时。 |
| `capture_support.py` | 记录 SDK、主机和 Git 版本，读取进程启动时间及环境变量，并判断预热是否稳定。 |

### 子目录和文件

| 目录或文件 | 作用 |
|---|---|
| `probes/` | 定义并采集 Runtime 原生探针，用于观察 Python 调用内部的执行路径。 |
| `probes/base.json` | 基础探针表，记录 Runtime ELF 偏移、探针类型和需要提取的字段。 |
| `probes/extra.json` | 补充探针表，覆盖实例创建与就绪、Runtime 初始化、完成结果分配和流序列化等位置。 |
| `probes/record.sh` | 按采集模式选点，通过 tracefs 注册 uprobe、启动 `perf record`，并在退出时清理已注册的探针。 |
| `probes/symbols.py` | 用 `nm` 将探针偏移映射到 Runtime 函数符号，供报告说明探针位置。 |
| `support/` | 存放 Driver 和 Runtime 启动时使用的 Data System 日志兼容组件。 |
| `support/datasystem_log.cpp` | 编译为通过 `LD_PRELOAD` 加载的共享库，在 Data System 指标初始化前配置日志目录，处理 `/kv_metrics.log` 写权限问题。 |
| `support/runtime-startup/` | Python 启动配置目录，由实验入口加入 `PYTHONPATH`。 |
| `support/runtime-startup/sitecustomize.py` | 在 `yr.init()` 前核对实际加载的 Runtime 路径，并调用兼容库配置日志目录。 |
| `analysis/` | 将样本、探针事件和组件日志转换为统计表与实验报告。 |
| `analysis/analyze.py` | 分析入口。关联样本、原生探针事件和组件日志，计算分段耗时并检查路径闭合。支持用 `--published-only` 从归档复算。 |
| `analysis/report.py` | 生成统计汇总、探针开销对照、V2.2/V2.3 比较，以及 Mermaid、SVG 和 HTML 时序图。 |
| `analysis/reference/` | 存放独立复算 V2.3 报告所需的历史对照输入。 |
| `analysis/reference/loop-baseline.csv` | V2.2 的 1000 次累加基线，用于计算 V2.3 冷态和热态耗时的变化。 |
| `analysis/reference/measurement-remediation.csv` | 记录测量问题的处理方式及对应指标，供生成报告中的测量说明。 |
| `analysis/reference/probe-counts.json` | V2.1 的探针数与事件计数，供报告对照探针覆盖。 |
| `tests/` | 存放实机业务校验和离线产物校验脚本。 |
| `tests/verify_loop.py` | 由 `run.sh --verify-loop` 调用。通过实机 Data System 执行实际 B 业务函数，核对 20000 次迭代、累加和 `200010000`、原对象及输出内容。 |
| `tests/verify_artifacts.py` | 离线核对冷态和热态样本数、五段耗时闭合、探针对照表和时序图一致性。 |

正式实测数据位于 [`artifacts/v2.3/20261201-v23-r1/`](../../artifacts/v2.3/20261201-v23-r1/)，独立的冷态和热态 HTML 报告位于仓库根目录的 [`summary/`](../../summary/)。
