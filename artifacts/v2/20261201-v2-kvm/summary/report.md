# YuanRong A→B 跨进程调用时延实验 V2

**验收完成。** 三轮分别完成 10 次冷态、20 次基准预热和 1000 次热态。3090 次计划调用及 6 次额外预热全部通过数据校验。冷态合并 Mean 为 **281.312 ms**，热态 Mean 为 **11.657 ms**，热态 P50 为 **11.279 ms**，P99 为 **19.347 ms**。独立诊断表明，冷态主要耗在提交后等待实例和调度的 M02，热态已测最大区间为结果返回 M05。

## 1. 环境与运行证据

| 项目 | 实测 |
|---|---|
| 正式运行 | 2026-12-01 00:33:31 至 00:35:27（UTC+8） |
| 基线 Git | `78f5a06b0752c9f519880a64e1448027fbf00888`，V2 为本地增量 |
| 主机 | 用户接受的单节点 KVM，Ubuntu 24.04.4 LTS，Linux 6.8.0-117-generic，x86-64 |
| 机器可见资源 | AMD EPYC 9754，2 个逻辑 CPU，内存 3.57 GiB，开始时可用约 2.13 GiB |
| 软件 | Python 3.11.18，openYuanrong、Runtime、FunctionSystem、DataSystem wheel 均为 0.10.0 |
| DataSystem 构建 | dscli build `18bbb2051f2ef7390d0b6c8086d644a53b09284d`。实际 Python 调用路径内的静态链接客户端随 `fnruntime` 发布，SHA-256 为 `520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a` |
| A/B 配置 | 各 400m、256 MB，实例并发 1，框架重试 0。Agent 原生启动日志核实资源值 |
| 基础服务 | 共享会话 `20261130_112712`，Agent PID 2991349，DataSystem Worker PID 2990894，运行前后 PID 保持一致 |

[运行 Manifest](../manifest.json) · [主机证据](../environment/host-and-sdk.txt) · [实际加载二进制与反汇编](../environment/loaded-datasystem-init.txt)

每轮第 10 次冷态之后保留的进程如下。每轮证据中有全部 10 个作业的 PID、Instance ID、Runtime ID、启动 tick 和退出结果。

| 轮次 | A/B PID | A Instance ID | B Instance ID | A/B 启动 tick |
|---|---|---|---|---|
| 1 | 3247272 / 3247354 | `45259f66-0000-4000-8000-4fd15e57f44a` | `5bbb1d10-4aab-4600-8000-0000006790c5` | 1595702998 / 1595703032 |
| 2 | 3249679 / 3249757 | `870a47dc-7e47-4e78-8000-00000000a2da` | `78fdc4c8-becc-4e18-b800-000000000044` | 1595706791 / 1595706815 |
| 3 | 3252004 / 3252082 | `6a890000-0000-4000-be90-3071f4db6223` | `ddf07489-0000-4000-8000-d94f77c6ff82` | 1595710393 / 1595710417 |

30 个独立 SDK 作业产生 60 个不同的 PID、Instance ID 和 Runtime ID。Agent 各次记录均有按需启动和空容器 ID 的启动应答，A/B 与 Driver 位于同一个节点和 PID、time、UTS 命名空间。A 就绪时无 B，B 的启动 tick 与首次调用前的 `CLOCK_BOOTTIME` 核对通过。正式业务 Trace ID 逐条匹配 A/B 的执行日志。每次作业 finalize 后，相应进程均已回收。 [第一轮](../round-1/runtime-evidence.json) · [第二轮](../round-2/runtime-evidence.json) · [第三轮](../round-3/runtime-evidence.json) · [交付核对](verification.json)

## 2. 实验设计和代码整改

- A 生成 10240 字节 ASCII，经 `yr.put` 写入 DataSystem。沿用嵌套引用参数 `target.invoke([ref1])`，使 B 收到可显式读取的 `ref1`。B 获取原始 10240 字节，追加 10240 字节，写入 20480 字节并只返回 `[ref2]`。
- A 在 invoke 前取 T0，在 `yr.get(completion, timeout=60)` 返回后立即取 T1。A 启动、数据生成、初始 PUT，以及 T1 后验证原始对象、输出前缀和后缀均在计时窗口之外。Driver 接收结果引用和采样记录。
- 400m 是 SDK 的毫核单位。每个函数使用不同的 `YR_V2_ROLE`，0.10.0 的 `RequestResource` 将环境变量纳入实例池资源键。正式 B 热路径保留业务操作及 `[ref2]`，身份通过 Agent、原生日志和 `/proc` 核对。
- 每轮 10 次冷态各有独立作业。前 9 次冷态后回收 A/B，第 10 次的 A/B 连续完成预热和热态。最近两组各 5 次的中位数差以第一组为基准，要求在 5% 内，最近 10 次都在其总体中位数的 0.5–2 倍内。
- `workload.py` 实现业务协议和诊断打点，`run.py` 管理预检、进程生命周期和采样，`run.sh` 管理实验启动。日志兼容由 `datasystem_log.cpp` 和 `runtime-startup/sitecustomize.py` 实现，`summarize.py` 生成最近秩统计、诊断均值和图表。

### DataSystem 与 P1/P2 整改

最初通过独立 `libdatasystem.so` 定位到初始化顺序问题。继续检查实际进程映射后发现，本调用路径使用的是 `fnruntime` 中的静态链接客户端。反汇编确认其 `ObjectClient::Init` 同样先调用 `InitKvMetrics`，后调用实现层 Init。

实验专用启动模块在 SDK 初始化前，为这个已校验 SHA-256 的原生扩展设置 DataSystem 日志标志。兼容库同时保留进程内的 `DATASYSTEM_CLIENT_LOG_DIR`，避免框架日志初始化覆盖它。它保持现有客户端初始化控制流，通过提前设置路径消除问题。Driver 和 A/B 的日志都确认实际使用指定的 700 权限目录，预检记录显示该目录的 `kv_metrics.log` 有新增内容。正式和诊断归档均未出现根目录指标日志权限错误。已安装 SDK 与共享服务保持原部署。 [目录与 SDK 证据](../environment/host-and-sdk.txt) · [预检运行身份及日志](../diagnostic/runtime-evidence-01.json) · [客户端日志证据](../environment/smoke-datasystem-client-logs.txt) · [Agent 资源证据](../environment/smoke-agent-resources.txt) · [上游初始化顺序修复](https://github.com/openeuler-mirror/yuanrong-datasystem/commit/c8c70855653923a79ba6185c0841701535dd7877)

仅诊断阶段使用 `sudo -n` 运行现有 perf 采集脚本，探针只附着到 A 的 PID。Driver 和 A/B 保持普通用户身份。P1 为 `TaskSubmitter::SubmitFunction` 入口，P2 为 `ScheduleRequest` 选实例后，在 `SendInvokeReq` 中调用 `FSClient::InvokeAsync` 前。按 A PID 和原生 B 请求 ID 关联。perf 事件属性实测为 `use_clockid: 1, clockid: 4`，P3/P4、B1–B6、T0/T1 都使用同一节点的 `CLOCK_MONOTONIC_RAW`。预检两次调用及补采 20 次分析样本的五段闭合误差均为 0 ns。实验后检查没有残留的 V2 uprobe。 [采集属性](../diagnostic/perf-attributes.log) · [预检原始采样](../diagnostic/timing-breakdown.csv) · [TaskSubmitter 源码](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/src/libruntime/invokeadaptor/task_submitter.cpp)

## 3. 正式结果

### 冷态

| 轮次 | 次数 | Mean (ms) | Median (ms) | Min (ms) | Max (ms) | StdDev (ms) |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 10 | 334.008 | 297.306 | 239.911 | 555.608 | 107.900 |
| 2 | 10 | 254.929 | 257.714 | 234.212 | 268.192 | 10.921 |
| 3 | 10 | 255.000 | 249.315 | 241.476 | 281.674 | 13.039 |
| 合并 | 30 | 281.312 | 257.401 | 234.212 | 555.608 | 71.688 |

第一轮的冷态离散明显较高。按 Trace ID 对照 A 的 SDK 原生完成日志，三轮冷态 scheduler time 均值依次为 245.7、176.0、177.4 ms，第一轮最慢的三个样本分别记录 451、330、293 ms 的 scheduler time。原生日志为整数毫秒，证据指向第一轮的调度等待更长，具体宿主资源原因未采集到。30 条样本完整保留，冷态不计算 P99。 [冷态原始样本](cold-samples.csv)

### 预热

| 轮次 | 基准次数 | 基准 Mean (ms) | 额外次数 | 最终状态 |
|---|---:|---:|---:|---|
| 1 | 20 | 22.270 | 3 | 第 23 次稳定 |
| 2 | 20 | 11.635 | 0 | 第 20 次稳定 |
| 3 | 20 | 10.857 | 3 | 第 23 次稳定 |
| 合并 | 60 | 14.921 | 6 | 三轮均通过 |

[第一轮基准](../round-1/warmup.csv) · [第一轮额外](../round-1/warmup-extra.csv) · [第二轮基准](../round-2/warmup.csv) · [第三轮基准](../round-3/warmup.csv) · [第三轮额外](../round-3/warmup-extra.csv)

### 热态

| 轮次 | 次数 | Min | Mean | P50 | P90 | P95 | P99 | Max | StdDev | CV |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1000 | 9.254 | 11.992 | 11.476 | 14.114 | 16.631 | 20.570 | 30.352 | 2.337 | 19.49% |
| 2 | 1000 | 9.163 | 11.442 | 11.173 | 12.863 | 13.879 | 18.671 | 22.110 | 1.593 | 13.92% |
| 3 | 1000 | 9.372 | 11.537 | 11.214 | 13.081 | 13.713 | 18.730 | 23.853 | 1.589 | 13.77% |
| 合并 | 3000 | 9.163 | 11.657 | 11.279 | 13.225 | 14.875 | 19.347 | 30.352 | 1.888 | 16.19% |

时延单位为 ms，原始采样保留 ns。StdDev 采用样本标准差，CV 为 StdDev/Mean。每轮 P50、P90、P95、P99 取升序第 500、900、950、990 项，合并样本取第 1500、2700、2850、2970 项。热态三轮均值最大差为 0.549 ms，占合并 Mean 的 4.71%，低于 5% 预警阈值。第一轮 P95/P99 高于后两轮。第一轮最慢三次的 SDK scheduler time 为 0–1 ms，invoke time 为 18–25 ms，B 原生调用耗时为 12–18 ms。这些窗口不能进一步定位热尾根因。未删除慢样本。 [总表](summary.csv) · [三轮对比](comparison.csv) · [第一轮热态](../round-1/results.csv) · [第二轮热态](../round-2/results.csv) · [第三轮热态](../round-3/results.csv)

## 4. 独立诊断时延拆解

正式采样结束后另起 10 个串行诊断作业，每个作业取一次冷态、在同一对 A/B 上执行 20 次诊断预热，再取一次热态。下表针对 10 冷、10 热，采用各段均值占各阶段总均值的比例。

| 阶段 | 冷态 Mean (ms) | 冷态占比 | 热态 Mean (ms) | 热态占比 |
|---|---:|---:|---:|---:|
| M01 SDK 请求构建 | 2.568 | 1.06% | 1.173 | 9.67% |
| M02 调度及实例选择 | 165.186 | 68.16% | 0.069 | 0.57% |
| M03 跨进程分发及执行准备 | 64.197 | 26.49% | 2.411 | 19.86% |
| M04 B 函数执行 | 4.037 | 1.67% | 3.348 | 27.58% |
| M05 结果返回 | 6.369 | 2.63% | 5.139 | 42.33% |
| 合计 | 242.357 | 100% | 12.140 | 100% |

![冷态与热态五段时延占比](latency-breakdown.png)

| M04 子阶段 | 冷态 Mean (ms) | 冷态 M04 占比 | 热态 Mean (ms) | 热态 M04 占比 |
|---|---:|---:|---:|---:|
| GET 10 KiB | 1.262 | 31.25% | 0.670 | 20.00% |
| 追加 10 KiB | 0.005 | 0.11% | 0.004 | 0.12% |
| PUT 20 KiB | 2.486 | 61.58% | 2.407 | 71.90% |
| B 其他开销 | 0.284 | 7.05% | 0.267 | 7.97% |

M03 包含从发起 InvokeAsync 到 B 函数入口的跨进程分发和执行准备。纯 IPC 仍缺少独立打点。M04 含诊断身份处理，M05 含 P4 之后的诊断 JSONL 写出，五段用于理解调用路径，实际正式总时延以无探针 CSV 为准。各百分比因四舍五入可能有微小误差。 [诊断纳秒原始样本](diagnostic-samples.csv) · [分段统计](breakdown-summary.csv) · [诊断重复 Manifest](../diagnostic-repeats/manifest.json)

## 5. 正确性、稳定性和结论

1. 冷态 M02 平均 165.186 ms，占 68.16%，主要是提交后等待调度和新实例。M03 再占 26.49%。30 个正式冷态样本均证明 B 进程新建。
2. 热态最大已测区间为 M05，平均 5.139 ms，占 42.33%。这个判断基于受诊断记录开销影响的 10 次热态重复。
3. 按 P2 到 P3 的实际边界，跨进程分发加执行准备平均为冷态 64.197 ms、热态 2.411 ms。纯传输时延无法从这组打点分离。
4. GET/PUT 占 B 执行约 93%（冷态）及 92%（热态），PUT 是其中较大的操作。两者约占热态端到端诊断时延 25.3%，归因范围主要在 B 函数内部。
5. 正式冷态和热态合并 Mean 相差 269.655 ms，冷转热下降 **95.86%**。这包括实例复用和预热后的共同效果。60 次基准预热的 Mean 为 14.921 ms。
6. 热态均值通过稳定性门槛，第一轮热尾更宽，冷态也存在明显轮间差异。3096 次正式及预热处理全部校验成功，业务异常与进程身份冲突均为 0。
7. 用户给出的 V1 历史值为冷态 Mean 169.327 ms、实例预热后首次 Mean 2.601 ms、热态 Mean 1.851 ms、P50 1.749 ms、P99 3.565 ms。仓库另有早期大负载 A→B 实验（单次冷态 242.793 ms、百次热态 Mean 11.133 ms）。V2 改了 CPU 配置、数据量、返回协议、预热和重复设计，并使用经接受的 KVM 环境。历史差值无法单独归因于某项代码或调度优化。

## 6. 复现命令

在确认匹配 remote 的现有 `benchmark-repo` 内执行。以下是本次正式运行与汇总命令。

```bash
../.venv/bin/python -V
../.venv/bin/dscli --version
../.venv/bin/yr health
function-a-to-b/v2/run.sh --agent-pid 2991349 --native-probes \
  --output artifacts/v2/20261201-v2-kvm
function-a-to-b/v2/run.sh --agent-pid 2991349 --native-probes --diagnostic-only \
  --diagnostic-jobs 10 --diagnostic-warmup 20 \
  --output artifacts/v2/20261201-v2-kvm/diagnostic-repeats
../.venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir \
  --target /tmp/yr-v2-plot-deps matplotlib
PYTHONPATH=/tmp/yr-v2-plot-deps MPLCONFIGDIR=/tmp/yr-v2-mpl-cache \
  ../.venv/bin/python function-a-to-b/v2/summarize.py artifacts/v2/20261201-v2-kvm \
  --diagnostic artifacts/v2/20261201-v2-kvm/diagnostic-repeats/diagnostic
```

早期诊断中保留了日志兼容尝试的失败输出。最后确认实际客户端链接位置、通过全部预检后，正式运行一次完成。V1 历史报告、原始 CSV 和源文件保持原样。 原始运行日志、perf 二进制和前期试验目录保存在实验主机。
