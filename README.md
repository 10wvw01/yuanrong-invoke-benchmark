# openYuanrong V2.2 单节点嵌套调用性能实验

## openYuanrong V2.5 — Golang A → Golang B 跨进程函数调用实验

V2.5 使用 Go Driver、Go POSIX Worker A/B 和官方 SDK，在隔离的 openYuanrong 0.10.0 单节点进程部署完成三轮修复版实验。Go 1.24.1 共同构建 Runtime 与插件，解决了 V2.4 所遇的插件 ABI 阻塞。独立 Go 补丁通过 Data System 发布带嵌套引用的 completion，确保 B 释放引用后 A 仍能读取 20KB 输出。

| 无探针 Benchmark | V2.3 Mean（ms） | V2.5 Mean（ms） | 变化 | V2.5 有效样本 |
|---|---:|---:|---:|---:|
| 冷态 | 258.694101 | 128.808537 | −50.21% | 30 |
| 热态 | 12.569566 | 8.285736 | −34.08% | 3000 |

冷态 M02 和 M03 均值下降，M04 增至 64.193777 ms。G4 中冷态首次 GET 10KB 均值为 63.484769 ms，所有冷态 B 均有惰性初始化对象客户端的日志。热态 M05 从 4.830767 ms 增至 5.705296 ms。

V2.3 是直接对照基线。结果包含 Go SDK、Runtime、POSIX 帧和 completion 修复的共同影响。同协议 Python 控制未执行。G3 热态探针三轮合并观测 +18.56%，独立补采 +1.51%，两组记录均保留。

[冷态 v0.6](summary/openYuanrong_V2.5_冷态实验报告_v0.6.html) · [热态 v0.6](summary/openYuanrong_V2.5_热态实验报告_v0.6.html) · [正式结果](artifacts/v2.5/20261201-v25-r1/) · [V2.3/V2.5 对照](artifacts/v2.5/20261201-v25-r1/summary/language-comparison.md) · [构建与采样](function-a-to-b/v2.5/README.md) · [FDR 验收](artifacts/v2.5/20261201-v25-r1/source-analysis/fdr.md) · [先前 Runtime PoC](artifacts/v2.5/20261201-v25-poc/)

## openYuanrong V2.3 — B函数累加20000次对照实验

V2.2 是 B 函数累加 1000 次的正式基线。V2.3 将循环增加到 20000 次，实机校验累加和为 200010000。对象大小、资源配置、采样数量、预热规则、探针位置与统计方法沿用 V2.2。两版入口及结果各自归档。

| V2.3 路径 | 职责 |
|---|---|
| [`function-a-to-b/v2.3/`](function-a-to-b/v2.3/) | 独立的 V2.3 实验入口，继续复用 V2 日志兼容层及 V2.1 原生探针配置 |
| [`run.sh`](function-a-to-b/v2.3/run.sh) 与 [`run.py`](function-a-to-b/v2.3/run.py) | 核验 Runtime、隔离输出、运行预检和三轮正式采样 |
| [`workload.py`](function-a-to-b/v2.3/workload.py) | A/B 函数和业务阶段打点 |
| [`probes/`](function-a-to-b/v2.3/probes/) 与 [`analysis/`](function-a-to-b/v2.3/analysis/) | 原生探针分组、请求关联、统计、时序图与报告 |
| [`tests/`](function-a-to-b/v2.3/tests/) | 实机循环验证和归档验收 |

```bash
v=function-a-to-b/v2.3
r="artifacts/v2.3/$(date +%Y%m%d)-v23-r1"
"$v/run.sh" --verify-loop "$r/environment/loop-verification.json"
"$v/run.sh" --profiles path --rounds 1 --output "$r/preflight"
"$v/run.sh" --profiles benchmark basic control function-system function-control \
  data-system completion completion-control --output "$r"
python3 "$v/analysis/analyze.py" "$r" --preflight "$r/preflight"
```

[执行说明](function-a-to-b/v2.3/README.md) · [V2.3 正式结果](artifacts/v2.3/20261201-v23-r1/) · [完整报告 HTML](artifacts/v2.3/20261201-v23-r1/summary/report.html) · [完整报告 Markdown](artifacts/v2.3/20261201-v23-r1/summary/report.md) · [V2.2/V2.3 完整对照](artifacts/v2.3/20261201-v23-r1/summary/loop-comparison.md) · [FDR01–FDR07 验收](artifacts/v2.3/20261201-v23-r1/source-analysis/fdr.md)

| 指标 | V2.2（1000次） | V2.3（20000次） | 增量 | 增幅 |
| --- | --- | --- | --- | --- |
| 冷态 G0 端到端 Mean (ms) | 248.288028 | 258.694101 | 10.406073 | +4.19% |
| 热态 G0 端到端 Mean (ms) | 11.095817 | 12.569566 | 1.473749 | +13.28% |
| 冷态 G2 B02 Mean (ms) | 0.057654 | 0.730853 | 0.673198 | +1167.64% |
| 热态 G2 B02 Mean (ms) | 0.053015 | 0.727790 | 0.674775 | +1272.80% |

G0 为三轮无探针 Benchmark，每版 30 冷、3000 热。G2 B02 为 Worker B 的循环区间，每版 30 冷、300 热。循环区间均值的增量为冷态 0.673198 ms、热态 0.674775 ms。端到端均值分别变化 +4.19% 和 +13.28%。端到端结果包含调度、对象操作、结果等待和两批采样的运行波动。

## 第1章 项目背景及研究目标

本仓库面向自研池化调度预研，研究 openYuanrong 在单节点进程隔离下的无状态函数嵌套调用。研究范围包括冷态创建与调度、热态实例复用与任务分发、跨进程调用和 Object 传递、端到端五阶段时延、低开销插桩，以及自研池化调度的对标口径。仓库包含实验驱动、证据与源码分析。被测系统由上游 openYuanrong 项目维护。

| 版本 | 演进 |
|---|---|
| V2 | 建立 A→B 对象读写的三轮冷热态基线，验证进程隔离与五阶段边界。[代码][v2] · [结果][a2] |
| V2.1 | 细分请求、执行器、对象读写和结果发布，提供全量与精简探针开销参照。[代码][v21] · [结果][a21] |
| V2.2 | 增加 B 的累加负载，验证冷热路径、分组精简探针，形成当前正式实验基线。[代码][v22] · [结果][run] |

数据固定于 [实验基线提交][base] `0c9e95575fce80862771196aa5d86d3c29118935`。编写前目标分支 HEAD 与该基线一致，本次新增根 README。manifest 中的 `environment.git_commit` 是采集启动时工作树的 Git HEAD，当时 V2.2 实现尚未提交。归档与最终代码的 G1 挂载口径差异见第7章。

## 第2章 仓库目录结构及文件职责

### 2.1 根目录结构

```text
yuanrong-invoke-benchmark/
├── README.md            # 项目、探针与复现导读
├── artifacts/           # V2 系列运行证据、统计和报告
├── benchmark.py         # 首阶段串行跨进程 hello 基准
├── function-a-to-b/     # A→B 对象传递实验及 V2 系列代码
├── instance-reuse/      # 实例池和 Runtime 复用验证
├── latency-breakdown/  # 早期热态调用拆解与插桩
├── raw.csv              # 首阶段 hello 原始样本
├── report.md            # 首阶段 hello 统计与证据
└── warmup-benchmark/    # 冷启动、实例复用和预启动对比
```

### 2.2 根目录文件及目录职责

基线 `git ls-tree HEAD` 有 8 项，加入 README 后共 9 项。根目录在基线中没有受 Git 管理的隐藏条目。

| 文件/目录 | 类型 | 主要职责与依赖 | 适用实验版本 | V2.2 运行是否需要 | 入口 |
|---|---|---|---|---|---|
| [README.md](README.md) | 文档 | 导航代码、实验与统计 | 全仓库 | 阅读入口 | [复现](#85-实验复现方法) |
| [artifacts/](artifacts/) | 目录 | 保存证据与统计，V2.2 启动临时编译兼容库并写客户端日志，分析读取 V2.1 历史触发数据 | V2 系列 | 采集需可写输出，历史归档供分析 | [V2.2 产物][run] |
| [benchmark.py](benchmark.py) | 脚本 | 串行调用 hello 诊断包装函数，核验 PID、时钟域和返回值，独占写同目录 CSV | 第一阶段 | 否 | [入口](benchmark.py#L37) |
| [function-a-to-b/](function-a-to-b/) | 目录 | 从初版到 V2.2 的 A/B Runtime 与 Data System 实验，含 V2 公共兼容层及 V2.1 探针配置 | 初版至 V2.2 | 是 | [启动脚本][runsh] |
| [instance-reuse/](instance-reuse/) | 目录 | 三轮独立 Driver 串行调用 A、A、B、B、A，关联 Agent/Proxy 日志验证复用 | 历史实例池实验 | 否 | [驱动](instance-reuse/verify_instance_reuse.py) |
| [latency-breakdown/](latency-breakdown/) | 目录 | 对比 Control 与 Profiling，使用 perf 及 Runtime 钩子拆阶段。V2 的可选原生模式引用这里的脚本 | 早期拆解、V2 | 否 | [驱动](latency-breakdown/benchmark_latency.py) |
| [raw.csv](raw.csv) | CSV | 根 `benchmark.py` 写出的 1101 条数据与四个时间戳，返回字符串包含换行 | 第一阶段 | 否 | [统计说明](report.md) |
| [report.md](report.md) | 文档 | hello 边界、热态统计、预热证据与运行方式 | 第一阶段 | 否 | [报告](report.md) |
| [warmup-benchmark/](warmup-benchmark/) | 目录 | E01～E05 对比冷启动、实例复用、热采样及预启动资格 | 历史预热实验 | 否 | [驱动](warmup-benchmark/benchmark_warmup.py) |

### 2.3 核心目录展开

| 目录 | 下一级内容 |
|---|---|
| [function-a-to-b/](function-a-to-b/) | 初版 [驱动](function-a-to-b/benchmark.py)、[config/](function-a-to-b/config/) 的 InvokeOptions、[evidence/](function-a-to-b/evidence/)、[热样本](function-a-to-b/results.csv)、[冷态与预热样本](function-a-to-b/warmup.csv) 和 [报告](function-a-to-b/report.md)。[V2][v2] 有驱动、负载、分析与 Runtime 启动兼容层。[V2.1][v21] 有驱动、负载、缓冲、关联、[探针](function-a-to-b/v2.1/probes/)、[分析](function-a-to-b/v2.1/analysis/)、[测试](function-a-to-b/v2.1/tests/) 和 [文档](function-a-to-b/v2.1/docs/)。 |
| [instance-reuse/](instance-reuse/) | 驱动、结果 CSV、[evidence/](instance-reuse/evidence/)、报告与实例池源码分析。 |
| [latency-breakdown/](latency-breakdown/) | 驱动、结果 CSV、[instrumentation/](latency-breakdown/instrumentation/) 的 perf 脚本与 sitecustomize、[evidence/](latency-breakdown/evidence/)、报告和关键路径源码分析。 |
| [warmup-benchmark/](warmup-benchmark/) | 驱动、结果 CSV、[evidence/](warmup-benchmark/evidence/)、报告及 Runtime 预启动源码分析。 |
| [artifacts/](artifacts/) | [v2/](artifacts/v2/)、[v2.1/](artifacts/v2.1/) 和 [v2.2/](artifacts/v2.2/) 分版本维护归档及忽略规则。[V2.2 .gitignore](artifacts/v2.2/.gitignore) 排除本机 perf 文件、解码日志、mmap 与中间运行目录。 |

| V2.2 文件 | 职责 |
|---|---|
| [README.md](function-a-to-b/v2.2/README.md) | 子工程入口与 profile 速查。 |
| [workload.py][work] | 定义 A/B 资源、输入输出协议、时间戳、进程身份和数据检查。 |
| [run.py][runner] | 编排作业、冷启动、预热和热采样，协调 perf、共享缓冲、身份检查及日志归档。 |
| [run.sh][runsh] | 检查架构和 Runtime ELF 哈希，编译 V2 日志兼容库，再启动 Driver。 |
| [buffer_marks.py][buffer] | mmap 映射与 `<12Q` 定长记录结构。 |
| [completion_marks.py][completion] | 为 A 的 completion GET 装配 G5 反序列化时间戳。 |
| [probes/record.sh][record] | 加载原生配置，注册 tracefs 事件，perf 采集并清理。 |
| [probes/extra.json][extra] | V2.2 的 8 个新增原生位置。 |
| [probes/symbols.py][symbols] | `nm -nC` 提取 ELF 符号，按偏移定位前置符号，导出相对位置与取参配置。 |
| [analysis/analyze.py][analyze] | 按 ID 和时窗关联事件，换算墙钟，拆分时延并计算统计量。 |
| [analysis/report.py][render] | 生成统计表、Markdown、Mermaid、SVG 和离线 HTML。 |
| [tests/verify_artifacts.py][verify] | 离线检查样本、闭合、图边覆盖和 HTML。 |
| [tests/verify_loop.py][loop] | 在 Driver 中对真实 Data System 执行 B 同一业务函数，验证累计 1000 次及对象内容。 |

### 2.4 历史版本依赖

[run.sh][runsh] 编译 [V2 datasystem_log.cpp](function-a-to-b/v2/datasystem_log.cpp)，并通过 [V2 sitecustomize.py](function-a-to-b/v2/runtime-startup/sitecustomize.py) 配置 Data System 客户端日志。[run.py][runner] 动态导入 [V2 run.py](function-a-to-b/v2/run.py)，复用 `environment`、`stable`、`start_ticks`、`process_env`、`now`、`dump`。加载 V2 模块还会对已导入的当前 `workload` 注册 Cloudpickle 按值序列化。V2.2 自己实现作业、采集和子进程枚举。

[record.sh][record] 和 [symbols.py][symbols] 合并 [V2.1 spec.json][spec] 与 [extra.json][extra]。[report.py][render] 读取 [V2.1 归档][a21] 的原生与 Python 事件，计算历史触发数量。V2.1 的运行脚本与旧钩子仅用于历史实验。

### 2.5 文件协作关系

```mermaid
flowchart TD
  SH["function-a-to-b/v2.2/run.sh"] --> R["function-a-to-b/v2.2/run.py"]
  SH --> S["function-a-to-b/v2/datasystem_log.cpp"]
  SH --> SC["function-a-to-b/v2/runtime-startup/sitecustomize.py"]
  V["function-a-to-b/v2/run.py"] --> R
  R --> W["function-a-to-b/v2.2/workload.py"]
  W --> M["function-a-to-b/v2.2/buffer_marks.py"]
  W --> C["function-a-to-b/v2.2/completion_marks.py"]
  M --> R
  R --> U["function-a-to-b/v2.2/probes/record.sh"]
  R --> N["function-a-to-b/v2.2/probes/symbols.py"]
  N --> NC["environment/native-symbols.json"]
  NC --> H
  P["function-a-to-b/v2.1/probes/spec.json"] --> U
  E["function-a-to-b/v2.2/probes/extra.json"] --> U
  U -->|perf record| B["perf.data"]
  B -->|perf script| R
  R --> F["verified-samples.jsonl、perf-decoded.log"]
  R --> L["job-*/function_proxy.log、function_agent.log、function_master.log"]
  F --> A["function-a-to-b/v2.2/analysis/analyze.py"]
  L --> A
  A --> H["function-a-to-b/v2.2/analysis/report.py"]
  H --> O["summary/summary.csv、cold-sequence.mmd、hot-sequence.mmd、report.html"]
  O --> T["function-a-to-b/v2.2/tests/verify_artifacts.py"]
  R --> Q["function-a-to-b/v2.2/tests/verify_loop.py"]
  Q --> W
```

## 第3章 实验环境及配置

| 项目 | 基线配置 |
|---|---|
| CPU | AMD EPYC 9754 128-Core Processor，来宾机可见 2 个 vCPU |
| 内存 | `MemTotal: 3747732 kB`，采集时 `MemAvailable: 2065408 kB` |
| 虚拟化 | KVM 虚拟机 |
| 系统 | Ubuntu 24.04.4 LTS，Linux 6.8.0-117-generic，x86-64 |
| Python | 3.11.18 |
| openYuanrong | SDK、Runtime、Function System、Data System 均为 0.10.0 |
| 部署 | KVM 来宾机内单节点主机进程部署，非 Kubernetes |
| A/B | 各 400m CPU、256 MB 内存、实例并发度 1、调用重试 0 |
| 调用模式 | `local_mode=False`，串行嵌套调用 |

400m/256 MB 为函数调度资源配置。CPU/内存的主机记录描述 KVM 来宾机可用资源。Worker 为函数实例进程，Runtime 为进程内执行环境。 [manifest][manifest] · [实机进程][host] · [调用配置][work]

## 第4章 实验设计

### 4.1 A/B 业务逻辑

A 将随机字节编码为 10240 字节 ASCII，以 `Message` 封装后 PUT 得到 ref1。记录 T0，执行 `target.invoke([ref1])` 得到 completion，使用 `yr.get(completion)` 同步获取 `[ref2]`，记录 T1 后回读两个业务对象并校验。B 通过 `yr.get(ref1)` 读取 10 KB，校验 bytes、长度与 ASCII，执行下列循环。累加结果留在局部变量。B 追加 10240 字节字符 B，PUT 20 KB 得到 ref2，并返回 `[ref2]`。A 通过 ref2 单独拉取业务数据。 [业务源码][work]

```python
total = 0
for i in range(1, 1001):
    total += i
```

| 引用 | 所指对象 |
|---|---|
| `ref1` | A 创建的 10240 字节原始对象 |
| `ref2` | B 创建的 20480 字节业务对象 |
| `completion` | B 的调用结果对象，内容为 `[ref2]` |

### 4.2 冷态与热态

| 状态 | 对应动作 |
|---|---|
| 冷态 | Worker A 已就绪，B 尚未创建。调用中调度、部署及启动 B、初始化 Runtime。每个作业实例身份独立，基础服务持续运行。 |
| 热态 | A/B 已创建并完成 20～50 次预热。同轮复用同一对实例，每次创建新业务对象。Worker B 的部署与启动发生在前置冷态作业。 |

预热按调用时延判断稳定性。缓存、IPC 通道及 Python 导入未作为独立预热项目计量。

### 4.3 完整业务流程

```mermaid
flowchart TD
  D["Driver 调用 A"] --> A["A 生成数据及 PUT 10 KB"]
  A --> T0["T0 · invoke 前"] --> S["SDK 请求构建"]
  S --> P1["P1 · SubmitFunction 入口"] --> I["冷态创建 B / 热态选择已有实例"]
  I --> P2["P2 · InvokeAsync 调用指令"] --> PX["Function Proxy 转发"]
  PX --> R["Worker B 执行准备"] --> P3["P3 · B 诊断入口"]
  P3 --> G["GET 10 KB 及校验"] --> L["循环累加 1～1000"]
  L --> AP["追加 10 KB"] --> P["PUT 20 KB"]
  P --> P4["P4 · B 业务完成"] --> C["发布 completion"]
  C --> N["转发 CallResult"] --> Y["A 同步获取结果"]
  Y --> T1["T1 · yr.get(completion) 返回"] --> V["校验输入、输出及对象引用"]
  classDef mark fill:#ffdf80,stroke:#714800,color:#262000,stroke-width:2px
  class T0,P1,P2,P3,P4,T1 mark
```

## 第5章 openYuanrong 完整调用路径

### 5.1 组件术语

| 组件 | 职责 |
|---|---|
| Driver | 应用入口进程，发起顶层 A 调用。 |
| Worker | 执行 openYuanrong 函数的实例进程，A/B 有独立身份。 |
| Runtime | Worker 内的原生及 Python 执行环境。 |
| Function Proxy | Function System 的路由服务，转发 Invoke、Call 与结果通知。SDK 的 Python `FunctionProxy` 负责应用侧调用。 |
| Local Scheduler | 本地资源选择与实例调度，本次位于 `function_proxy` 内。 |
| Function Agent | 实例部署和生命周期管理。 |
| Runtime Manager | 负责 Runtime 启动管理，本次位于 `function_agent` 内。 |
| Data System | Object 管理、读写与共享，使用 ObjectRef 关联。 |
| Data Worker | Data System 服务端组件，归档有对象 ID 对应的引用计数证据。 |
| LiteBus Actor | 组件内部的消息处理与交接机制。 |

[官方词汇表][glossary] · [无状态函数指南][stateless] · [源码路径][path] · [组件证据][components]

### 5.2 冷态组件调用

```mermaid
flowchart TD
  A["Worker A"] -->|Create| PX["Function Proxy 入口"]
  subgraph PP["function_proxy 进程"]
    PX --> LS["Local Scheduler · 本地资源选择"]
    REG["连接注册与 Init Call"]
    INV["业务 Invoke 路由"]
    RET["CallResult 转发"]
  end
  subgraph AP["function_agent 进程"]
    AG["Function Agent"] -->|StartInstance| RM["Runtime Manager"]
  end
  LS -->|DeployInstance| AG
  RM -->|创建 Worker| B["Worker B · Runtime 初始化"]
  B -->|连接注册| REG
  REG -->|Init Call| B
  B -->|Init 结果回执| REG
  REG -->|实例就绪确认| A
  A -->|业务 Invoke| INV
  INV -->|Call| B
  B -->|读 ref1、写 ref2 和 completion| DS["Data System"]
  B -->|CallResult| RET
  RET -->|完成通知| A
  A -->|同步读取 completion| DS
```

子图框区分进程和内部模块交接。本批 Create 命中本地资源分配成功分支，未向 Domain Scheduler 转发。Function Master 与 Domain Scheduler 的回收活动位于计时区间外。Create ID 与业务 Request ID 通过 B 的 Instance ID 关联。 [源码分析][path]

### 5.3 热态组件调用

```mermaid
flowchart TD
  A["Worker A · 选择已有 B 实例"] -->|Invoke| PX["Function Proxy"]
  subgraph PP["function_proxy 进程"]
    PX -->|LiteBus 交接| ACT["InstanceProxy Actor"]
    ACT --> RD["RequestDispatcher"]
    RR["完成通知路由"]
  end
  RD -->|Call| B["Worker B · 内置执行器直接运行 Handler"]
  B -->|GET ref1、PUT ref2 与 completion| DS["Data System"]
  B -->|CallResult| RR
  RR -->|完成通知| A
  A -->|同步读取 completion| DS
```

该路径复用已有 B。冷热各 10 次预检均命中内置执行器直接 Handler 分支，B 侧接收与业务 TID 一致，独立业务排队分支未命中。Proxy 内部存在 LiteBus 交接，其独立排队耗时未测。 [验证统计][verification]

### 5.4 完整实测时序图

| 状态 | Mermaid | 离线 HTML | SVG |
|---|---|---|---|
| 冷态 | [cold-sequence.mmd][coldmmd] | [cold-sequence.html][coldhtml] | [cold-sequence.svg][coldsvg] |
| 热态 | [hot-sequence.mmd][hotmmd] | [hot-sequence.html][hothtml] | [hot-sequence.svg][hotsvg] |

[逐边计时、测量状态与证据][edges]

## 第6章 时延测量模型

### 6.1 核心打点

| 点 | 进程 | 实际位置 |
|---|---|---|
| T0 | Worker A | Python `target.invoke([ref1])` 前。 |
| P1 | Worker A | 原生 `TaskSubmitter::SubmitFunction` 入口，`0x8335e0`。 |
| P2 | Worker A | 原生 `SendInvokeReq` 内实际调用 `FSClient::InvokeAsync` 的指令，`0x834216`。 |
| P3 | Worker B | Python 诊断分支入口，环境判断后、导入与打开缓冲区前，后续准备计入 M04。 |
| P4 | Worker B | Python 业务完成并取得 TID 后，`RECORD.pack_into` 和实际返回前，写缓冲及返回尾部计入 M05。 |
| T1 | Worker A | Python `yr.get(completion)` 返回后的下一条计时语句。 |

[机器指令证据][boundaries] · [Python 打点][work] · [原生配置][spec]

### 6.2 五阶段时延拆解

| 阶段 | 名称 | 起止 |
|---|---|---|
| M01 | 异步函数调用请求构建 | T0→P1 |
| M02 | 函数实例调度与选择 | P1→P2 |
| M03 | 实例间调用与 Runtime 执行准备 | P2→P3 |
| M04 | 无状态函数执行 | P3→P4 |
| M05 | 调用结果发布与同步获取 | P4→T1 |

同一样本满足 `T1 - T0 = M01 + M02 + M03 + M04 + M05`。A 的数据生成及初次 PUT 在 T0 前，完整性校验在 T1 后。A 阻塞等待和 B 调度、执行、结果发布重叠，单列观测。热态 M02 是 A 的 Runtime 实例选择区间。M03 含传输、路由、协议处理和执行准备，测量跨度大于纯 IPC。 [阶段定义][analyze]

### 6.3 Benchmark 与 Diagnostic

| 类型 | 用途 | 打点 |
|---|---|---|
| Benchmark | 正式端到端基线 | T0、T1 两个 Python 时间戳，无内部诊断探针 |
| Diagnostic | 阶段、业务与专项诊断 | 同一 T0/T1，增加 P1～P4、业务与专项边界 |

探针开销采用独立 Control 对照。跨批次的正式 Benchmark 与 Diagnostic 均值差仅作描述。

## 第7章 探针设计

### 7.1 设计原则

性能基线与路径诊断分开运行，原生探针按专项启用。保留业务、组件交接及阶段边界，合并价值较低的相邻操作，共用边界继续保留。关键路径的新增诊断通过 mmap 与 perf 缓冲记录，Driver 在调用返回后写实验记录。服务日志沿用既有集群日志级别。

### 7.2 采集与关联

| 类型 | 机制 |
|---|---|
| Python 时间戳 | 使用 `CLOCK_MONOTONIC_RAW`。B 将样本序号、B TID 与 10 个时间戳写入每作业 mmap 的 `<12Q` 记录。前 8 字节存 Driver 写入的当前序号。 |
| uprobe / uretprobe | 按 ELF 文件偏移挂在入口、指令或函数返回。tracefs 注册后用 `perf record --clockid CLOCK_MONOTONIC_RAW`，由 FIFO 控制；解码时检查时钟属性与丢样。 |
| 服务日志 | Proxy、Scheduler、Agent、Runtime Manager 的 UTC 墙钟观测。Master 的回收和 Data Worker 的引用计数另存证据，服务日志观测点独立于 uprobe 计数。 |
| 时钟换算 | 在调用前后各做五次 RAW→REALTIME→RAW 夹取，选最窄夹取，按两锚点线性插值。倒退、超出锚点或漂移越界的记录被拒绝。混合 RAW/墙钟区间须超过估算误差；基线最大估算界限为 139.307 μs。 |

Driver 先用 Trace ID 与 SDK 日志确定业务 Request ID，核对 PID、Instance ID、Runtime ID。分析再用 Request ID、Object ID、PID/TID 和时窗寻找唯一事件。G3 优先匹配业务 Request ID 加 `00` 的 gRPC Message ID 和 Invoke 类型 4。无法唯一关联、顺序冲突或低于混合时钟精度的区间留空。 [采集驱动][runner] · [时钟与关联][analyze] · [验证结果][verification]

### 7.3 实际 ELF 与偏移

使用 x86-64 的 `yr/fnruntime.cpython-311-x86_64-linux-gnu.so`。Build ID 为 `136ebd8bcfab1951fb44700c50d67df6e035bde7`。启动和注册脚本校验 SHA-256 `520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a`。驱动另记录 ELF 路径、Build ID、哈希和 Worker 的映射。符号索引通过 `nm -nC` 按配置偏移查询。当前 ELF 的可执行 LOAD 段从文件偏移和虚拟地址 0 开始。换构建需重新验证文件偏移、符号和取参 ABI。

P1 在入口用 `%si` 提取请求 ID，P2 在指令处用 `%bx`，两者使用 `+0(+0x250(+0(寄存器)))`。下方为实际反汇编的 P2 行，函数参数签名见完整证据。 [反汇编][boundaries] · [符号目录][native]

```text
834216: e8 85 bc d5 ff  call 58fea0 <YR::Libruntime::FSClient::InvokeAsync(std::shared_ptr<YR::Libruntime::InvokeMessageSpec> const&, std::function<void (runtime_service::NotifyRequest const&, YR::Libruntime::ErrorInfo const&)>, int)>
```

### 7.4 分组及触发数量

| 组 | 用途 | 基线挂载 | 当前挂载 | 原生事件/调用 冷 / 热 | Python 字段 冷 / 热 | Python 实际读钟 冷 / 热 |
| --- | --- | --- | --- | --- | --- | --- |
| G0 | 正式端到端，仅 T0/T1 | 0 | 0 | 0 / 0 | 2 / 2 | 2 / 2 |
| G1 | 冷热路径预检 | 46 | 54 | 90 / 71 | 20 / 20 | 18 / 18 |
| G2 | 五阶段与业务耗时 | 2 | 2 | 2 / 2 | 20 / 20 | 18 / 18 |
| G3 | 创建、调度与通信 | 17 | 17 | 45 / 16.02 | 20 / 20 | 19 / 19 |
| G4 | 业务对象访问 | 7 | 7 | 11 / 11 | 20 / 20 | 18 / 18 |
| G5 | completion 发布及取回 | 18 | 18 | 29 / 28 | 22 / 22 | 21 / 21 |

当前合并配置为 V2.1 的 46 项加 V2.2 的 8 项，共 54 个候选位置。当前 `path` 加载全部 54 项，基线预检 G1 实际挂载 46 项。其余各组独立采样，原生事件数统计 A/B PID 在 T0～T1 窗口内的实际触发。Python 导出字段和实际读钟次数分开计数，`gen_end` 与 `put_a_start` 共用一个时间戳，早期批次的 `invoke_return` 与 `get_enter` 也有共享。 [原始分组计数][counts] · [脚本分组][record]

### 7.5 精简策略

历史热态 Mean 小于 0.001 ms 原则上取消独立测量。0.001～0.010 ms 优先撤销内部细项；0.010～0.050 ms 优先合并相邻处理；大于 0.050 ms 优先保留技术价值较高的测量。独立业务操作、核心组件交互、阶段点和待验证路径按证据价值保留。12 项整改针对独立测量，共用边界和部分预检挂载继续保留。

| 历史测量项 | Mean ms | 原边界 | V2.2 处理与归属 |
| --- | --- | --- | --- |
| GIL获取 | 0.005364 | d4/gil | 撤销独立测量且仅预检验证，Runtime 执行准备 D08 |
| C++ Runtime执行准备 | 0.015709 | d3/d4 | 合并，Runtime 执行准备 D08 |
| WLatch | 0.003653 | latch/latch_end | 仅预检，对象创建及写入 PUT02 |
| UnWLatch | 0.008705 | unlatch/u4 | 仅预检，对象发布及收尾 PUT03 |
| Create | 0.020881 | dsput/u2 | 合并并保留对象 ID 锚点，对象创建及写入 PUT02 |
| 数据视图填充 | 0.015773 | copy/u3 | 合并并保留共享结束边界，对象创建及写入 PUT02 |
| 加锁及数据写入 | 0.032907 | u2/u3 | 合并，对象创建及写入 PUT02 |
| PUT SDK收尾 | 0.026439 | u4/b6 | 合并，对象发布及收尾 PUT03 |
| GET对象就绪判断前处理 | 0.038697 | b1/wait_before_end | 合并，GET 10 KB B01 |
| Python返回前开销 | 0.003430 | p4/r1 | 合并并撤销 Python 返回钩子，B 结果处理 R01 |
| RemoveRequest | 0.008869 | remove/remove_end | 仅预检，A 状态和引用计数 R06 |
| completion Create | 0.016169 | dsput/u2 | 合并并保留 completion ID 锚点，完整 completion PUT R02 |

[测量整改依据][remediation] · [原生探针清单][inventory]

### 7.6 开销验证

V2.1 历史全量热态相对开销为 **24.06%**，挂载 46 个原生探针，热态平均触发 71.01 次/调用。V2.2 的 G2/G4 使用 `control`，最终补采的 G3/G5 各有独立 Control。控制组只保留端到端边界。 [V2.1 开销](artifacts/v2.1/20261201-v21-r1/summary/probe-overhead.csv) · [V2.2 开销][overhead]

```text
Overhead = (Diagnostic Mean - Control Mean) / Control Mean × 100%
```

| 诊断组 | 冷态 | 热态 |
| --- | --- | --- |
| G2 | +0.39% | -1.85% |
| G3 | +3.67% | -1.55% |
| G4 | +2.59% | -0.49% |
| G5 | +2.63% | +4.47% |

G2～G5 的冷热合并开销均低于 5%，部分单轮超过 5%，最高为 G3 冷态第 2 轮 8.56%。负差值反映采样波动。G1 只用于路径预检，未单做开销对照。整体开销不用于回减各阶段实测耗时。

### 7.7 全量打点

<details>
<summary>54 个原生候选位置、22 个 Python 导出点、20 个服务日志观测点</summary>

原生位置均属上述 `fnruntime`，符号使用短签名，完整签名、偏移和取参式见 [符号目录][native]。分组列给出当前配置，所有候选均归 G1。正式用途区分时延端点、回退边界、请求匹配和路径证据。历史 G1 实际挂载见 7.4。

| 模块 | 测点索引 |
|---|---|
| 五阶段核心边界 | T0、P1、P2、P3、P4、T1 |
| T0 前准备 | driver、a_entry、gen_start/end、put_a_start/end |
| 冷态实例创建及启动 | create_async、create_ready、runtime_init/end、Create 与部署日志 |
| Invoke 请求发送及接收 | d1、grpcwrite、stream_serialize、d2、px_recv、px_send、px_ack |
| Proxy Actor 交接 | px_recv、px_actor、px_send |
| 执行器及 Runtime 准备 | general、executor、inline、queued、custom、d3、d4 |
| 业务 GET/PUT | get_start/end、put_start/end、dsget、dsget_end、dsput、business_create、u3 |
| 循环累加和数据追加 | loop_start/end、append_start/end |
| completion 发布及 CallResult | completion_alloc、write_buffer_end、dsput、r2、r3、px_result_recv/send |
| 引用计数、就绪及等待 | ready、notify、wait、block、wait_end、wait_before_end；历史引用细分见原生表 |
| 反序列化与 SDK 返回 | get、get_end、decode_start/end、T1 |
| 仅预检或历史位置 | 原生表中仅 G1 的行，以及已撤销的 Python r1 |

#### 原生探针

| 名称 | 类型 | 阶段 | ELF 符号、偏移及位置 | 测量或校验目的 | 分组 | 正式耗时用途 | 代码 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `p1` | uprobe | M01/M02 | `TaskSubmitter::SubmitFunction` · `0x8335e0` · 入口 | 阶段端点 | G1/G2/G3/G4/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L2) |
| `p2` | uprobe | M02/M03 | `TaskSubmitter::SendInvokeReq` · `0x834216` · 指令 +0x256 | 阶段端点 | G1/G2/G3/G4/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L7) |
| `d1` | uprobe | M03 | `FSIntfImpl::Write` · `0x5a9060` · 入口 | D03/D04 发送回退点 | G1/G3 | 是，包含回退边界 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L12) |
| `grpcwrite` | uprobe | M03 | `FSIntfGrpcClientReaderWriter::GrpcWrite` · `0x5e1fa0` · 入口 | D03/D04 优先回退点 | G1/G3 | 是，包含回退边界 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L16) |
| `grpcbatch` | uprobe | M03 | `FSIntfGrpcClientReaderWriter::GrpcBatchWrite` · `0x5e1c20` · 入口 | 历史 gRPC 批量写分支 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L20) |
| `d2` | uprobe | M03 | `InvokeAdaptor::CallHandler` · `0x7fb2f0` · 入口 | D06/D07，B Call Handler 入口 | G1/G3 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L24) |
| `d3` | uprobe | M03 | `InvokeAdaptor::CallHandler 内层 lambda` · `0x7f9440` · 入口 | 核对 B 执行回调路径 | G1/G3 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L28) |
| `d4` | uprobe | M03 | `__pyx_f_2yr_9fnruntime_function_execute_callback` · `0x4b7f60` · 入口 | 核对进入 Cython 回调 | G1/G3 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L32) |
| `gil` | uprobe | M03 | `__pyx_f_2yr_9fnruntime_function_execute_callback` · `0x4b80e1` · 指令 +0x181 | 历史 GIL 获取后边界 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L36) |
| `general` | uprobe | M03 | `GeneralExecutionManager::Handle` · `0x7ad100` · 入口 | D07/D08，通用执行管理入口 | G1/G3 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L40) |
| `executor` | uprobe | M03 | `ExecutionManager::DoHandle` · `0x788fe0` · 入口 | 读取并发数与自定义执行器标志 | G1/G3 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L44) |
| `inline` | uprobe | M03 | `ExecutionManager::DoHandle` · `0x78921f` · 指令 +0x23f | 验证直接执行分支 | G1/G3 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L49) |
| `queued` | uprobe | M03 | `ExecutionManager::DoHandle` · `0x789024` · 指令 +0x44 | 核对执行器排队分支 | G1/G3 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L53) |
| `custom` | uprobe | M03 | `ExecutionManager::DoHandle` · `0x78925d` · 指令 +0x27d | 核对自定义执行器分支 | G1/G3 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L57) |
| `r2` | uprobe | M05 | `FSClient::ReturnCallResult` · `0x590540` · 入口 | R03，B 提交结果通知 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L61) |
| `r3` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x839850` · 入口 | R05/R06，A 收到成功通知，按请求 ID 关联 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L65) |
| `small` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x839d17` · 指令 +0x4c7 | 核对内联小对象结果分支 | G1/G5 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L70) |
| `scale` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x83999a` · 指令 +0x14a | 历史 ScaleDown 调用点 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L75) |
| `scale_end` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x83999c` · 指令 +0x14c | 历史 ScaleDown 调用后 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L79) |
| `remove` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x8399d2` · 指令 +0x182 | 历史 RemoveRequest 前 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L83) |
| `remove_end` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x8399d7` · 指令 +0x187 | 历史 RemoveRequest 后 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L87) |
| `ds_incre` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x83a5bc` · 指令 +0xd6c | 历史 Data System 增加引用前 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L91) |
| `ready` | uprobe | M05 | `WaitingObjectManager::SetReady` · `0x917760` · 入口 | R06/R07，completion 就绪 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L95) |
| `notify` | uprobe | M05 | `WaitingEntity::Notify` · `0x915ff0` · 入口 | 校验 Object ID 对应的等待通知 | G1/G5 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L100) |
| `r4` | uprobe | M05 | `WaitingEntity::Notify` · `0x916220` · 指令 +0x230 | 历史通知内部后续位置 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L105) |
| `wait` | uprobe | M05 | `WaitingObjectManager::WaitUntilReady` · `0x919270` · 入口 | 校验等待入口 | G1/G5 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L109) |
| `block` | uprobe | M05 | `WaitingEntity::Wait` · `0x915c50` · 入口 | A_WAIT，实际阻塞入口 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L113) |
| `wait_end` | uretprobe | M05 | `WaitingObjectManager::WaitUntilReady` · `0x919270` · 返回 | A_WAIT，等待返回 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L117) |
| `wait_before_end` | uretprobe | M05 | `Libruntime::WaitBeforeGet` · `0x85d020` · 返回 | R07，取回前等待结束 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L121) |
| `get` | uprobe | M05 | `Libruntime::GetDataObjects` · `0x862170` · 入口 | completion GET 的身份锚点 | G1/G5 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L125) |
| `dsget` | uprobe | M04/M05 | `datasystem::ObjectClient::Get` · `0xa7a990` · 入口 | GET 入口及业务/结果 Object ID | G1/G4/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L130) |
| `dsput` | uprobe | M04/M05 | `datasystem::ObjectClient::Create` · `0xa7a3a0` · 入口 | 业务 PUT 与 completion PUT 的对象锚点 | G1/G4/G5 | 路径、分支或关联证据 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L135) |
| `latch` | uprobe | M04 | `datasystem::Buffer::WLatch` · `0xa71340` · 入口 | 历史写锁入口 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L140) |
| `copy` | uprobe | M04 | `__pyx_f_2yr_9fnruntime_write2buffer` · `0x4b4504` · 指令 +0x414 | 历史填充调用前 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L144) |
| `u3` | uprobe | M04 | `__pyx_f_2yr_9fnruntime_write2buffer` · `0x4b4506` · 指令 +0x416 | 填充后，PUT02/PUT03 共用边界 | G1/G4 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L148) |
| `seal` | uprobe | M04/M05 | `datasystem::Buffer::Seal` · `0xa70c90` · 入口 | 历史对象封存入口 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L152) |
| `unlatch` | uprobe | M04 | `datasystem::Buffer::UnWLatch` · `0xa72740` · 入口 | 历史解锁入口 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L156) |
| `ds_incre_end` | uprobe | M05 | `TaskSubmitter::HandleSuccessInvokeNotify` · `0x83a5c1` · 指令 +0xd71 | 历史 Data System 增加引用后 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L160) |
| `gref` | uprobe | M04/M05 | `datasystem::ObjectClient::GIncreaseRef` · `0xa7a510` · 入口 | 历史全局引用增加入口 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L164) |
| `get_end` | uretprobe | M05 | `Libruntime::GetDataObjects` · `0x862170` · 返回 | GET 返回，R09_INCLUSIVE 与解码前边界 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L169) |
| `dsget_end` | uretprobe | M04/M05 | `datasystem::ObjectClient::Get` · `0xa7a990` · 返回 | DS_GET / R08 返回 | G1/G4/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L173) |
| `u2` | uretprobe | M04/M05 | `datasystem::ObjectClient::Create` · `0xa7a3a0` · 返回 | 历史 Create 返回 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L177) |
| `latch_end` | uretprobe | M04 | `datasystem::Buffer::WLatch` · `0xa71340` · 返回 | 历史写锁返回 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L181) |
| `seal_end` | uretprobe | M04/M05 | `datasystem::Buffer::Seal` · `0xa70c90` · 返回 | 历史对象封存返回 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L185) |
| `u4` | uretprobe | M04 | `datasystem::Buffer::UnWLatch` · `0xa72740` · 返回 | 历史解锁返回 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L189) |
| `gref_end` | uretprobe | M04/M05 | `datasystem::ObjectClient::GIncreaseRef` · `0xa7a510` · 返回 | 历史全局引用增加返回 | G1 | 否，仅预检 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L193) |
| `create_async` | uprobe | M02 | `FSClient::CreateAsync` · `0x58fd70` · 入口 | S01/S02 及 Create 总区间端点 | G1/G3 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L2) |
| `create_ready` | uprobe | M02 | `NormalInsManager::HandleSuccessCreateNotify` · `0x81abf0` · 入口 | S08_READY 与选择 B 的边界 | G1/G3 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L6) |
| `runtime_init` | uprobe | M02 | `LibruntimeManager::Init` · `0x87fa90` · 入口 | S07 原生初始化开始 | G1/G3 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L10) |
| `runtime_init_end` | uretprobe | M02 | `LibruntimeManager::Init` · `0x87fa90` · 返回 | S07 原生初始化返回 | G1/G3 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L14) |
| `completion_alloc` | uprobe | M05 | `Libruntime::AllocReturnObject` · `0x83efc0` · 入口 | R01/R02，SDK 分配结果对象 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L18) |
| `write_buffer_end` | uretprobe | M05 | `__pyx_f_2yr_9fnruntime_write2buffer` · `0x4b40f0` · 返回 | R02 结束，结果写入与发布完成 | G1/G5 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L22) |
| `business_create` | uprobe | M04 | `Libruntime::CreateDataObject` · `0x850aa0` · 入口 | PUT01/PUT02，业务创建入口 | G1/G4 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L26) |
| `stream_serialize` | uprobe | M03 | `runtime_rpc::StreamingMessage::_InternalSerialize` · `0x942ee2` · 指令 +0x22 | D03/D04 优先端点，提取消息 ID 和类型 | G1/G3 | 是 | [配置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L30) |

#### Python 时间戳

| 名称 | 类型 | 阶段 | 位置 | 目的 | 分组 | 代码 |
| --- | --- | --- | --- | --- | --- | --- |
| `driver` | Python RAW | T0 前 | Driver 调用 A 前 | PRE01 起点 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/run.py#L150-L163) |
| `a_entry` | Python RAW | T0 前 | Worker A 函数入口 | PRE01 结束 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L105-L107) |
| `gen_start` | Python RAW | T0 前 | A 生成数据前后 | PRE02 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L115-L118) |
| `gen_end` | Python RAW | T0 前 | A 生成数据前后 | PRE02 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L115-L118) |
| `put_a_start` | Python RAW | T0 前 | A 初始 PUT 前后 | PRE03，起点与 gen_end 共享 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L118-L120) |
| `put_a_end` | Python RAW | T0 前 | A 初始 PUT 前后 | PRE03，起点与 gen_end 共享 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L118-L120) |
| `t0` | Python RAW | M01 | A 调用 B 前 | 端到端起点 | G0–G5 与 Control | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L124-L125) |
| `t1` | Python RAW | M05 | A GET completion 返回后 | 端到端结束 | G0–G5 与 Control | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L129-L131) |
| `p3` | Python RAW | M03/M04 | B 诊断入口 | 阶段边界 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L89-L98) |
| `p4` | Python RAW | M04/M05 | B 业务完成，写缓冲前 | 阶段边界 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L98-L102) |
| `get_start` | Python RAW | M04 | Worker B business | 业务 GET，B01 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L64-L70) |
| `get_end` | Python RAW | M04 | Worker B business | 业务 GET，B01 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L64-L70) |
| `loop_start` | Python RAW | M04 | Worker B business | 循环累加，B02 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L71-L75) |
| `loop_end` | Python RAW | M04 | Worker B business | 循环累加，B02 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L71-L75) |
| `append_start` | Python RAW | M04 | Worker B business | 追加 bytes，B03 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L76-L78) |
| `append_end` | Python RAW | M04 | Worker B business | 追加 bytes，B03 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L76-L78) |
| `put_start` | Python RAW | M04 | Worker B business | 业务 PUT，B04 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L79-L81) |
| `put_end` | Python RAW | M04 | Worker B business | 业务 PUT，B04 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L79-L81) |
| `invoke_return` | Python RAW | M01–M05 间 | A 提交返回后及同步 GET 前 | 标定 A 路径与 completion GET 时窗 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L124-L130) |
| `get_enter` | Python RAW | M01–M05 间 | A 提交返回后及同步 GET 前 | 标定 A 路径与 completion GET 时窗 | G1–G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L124-L130) |
| `decode_start` | Python RAW | M05 | A 的 SDK deserialize 前后 | R09，仅保留唯一调用 | G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/completion_marks.py#L17-L26) |
| `decode_end` | Python RAW | M05 | A 的 SDK deserialize 前后 | R09，仅保留唯一调用 | G5 | [源码](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/completion_marks.py#L17-L26) |

#### 服务日志观测

业务项以业务 Request ID 精确匹配，冷态项使用 B Instance ID 找到唯一 Create 记录后以 Create ID 关联。结果通知和 Init 回执另校验对应的请求前缀。每项只采唯一匹配，正式子区间由 G3 或 G5 对应统计表发布。Master 回收及 Data Worker 引用计数只作额外路径证据。

| 名称 | 类型 | 阶段 | 观测位置 | 匹配词与计时用途 | 分组 | 代码 |
| --- | --- | --- | --- | --- | --- | --- |
| `px_recv` | 日志 | M03 | Proxy Invoke 接收 | `received Invoke instance`，D04/D05 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L181) |
| `px_actor` | 日志 | M03 | InstanceProxy Actor 接手 | `received call request from`，D05_Actor | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L182) |
| `px_send` | 日志 | M03 | RequestDispatcher 转发 Call | `send Call instance`，D05/D06 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L183) |
| `px_ack` | 日志 | M03 | Proxy 收到 Call ACK | `receive Call response from instance`，仅路径，缺少 B 发送边界 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L184) |
| `px_result_recv` | 日志 | M05 | Proxy 收到 B 结果通知 | `received CallResult request from`，R03/R04 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L185) |
| `px_result_send` | 日志 | M05 | Proxy 转发至 A | `send CallResult to local`，R04/R05 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L186) |
| `create_local` | 日志 | M02 冷态 | 本地分配 B 实例 ID | `generate a new instance id`，S02/S02_LOCAL | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L189) |
| `scheduler` | 日志 | M02 冷态 | 本地资源选择 | `going to schedule instance`，S02_LOCAL/S03 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L189) |
| `deploy_local` | 日志 | M02 冷态 | 本地部署决策 | `start to deploy instance`，S03/S03_DISPATCH | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L190) |
| `deploy_send` | 日志 | M02 冷态 | Proxy 发 DeployInstance | `send request to agent(`，S03_DISPATCH/S04_REQ | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L190) |
| `deploy_recv` | 日志 | M02 冷态 | Agent 收 DeployInstance | `received a deploy instance(`，S04_REQ/S04 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L191) |
| `agent_send` | 日志 | M02 冷态 | Agent 发 StartInstance | `send StartInstance request to`，S04/S05_REQ | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L191) |
| `manager_recv` | 日志 | M02 冷态 | Runtime Manager 收请求 | `begin to start runtime(`，S05_REQ/S05 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L192) |
| `manager_prepare` | 日志 | M02 冷态 | Runtime Executor 准备启动 | `advance to start instanceID(`，S05/S06 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L192) |
| `manager_started` | 日志 | M02 冷态 | Runtime Executor 启动成功 | `start instance success, instanceID(`，S06/S06_RESP | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L193) |
| `agent_response` | 日志 | M02 冷态 | Agent 收启动应答 | `received start instance response`，S06_RESP/S04_RESP | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L194) |
| `deploy_response` | 日志 | M02 冷态 | 部署结果返回本地代理 | `deploy instance(`，S04_RESP/S07_BOOTSTRAP | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L194) |
| `init_send` | 日志 | M02 冷态 | Proxy 发送 Init Call | `send init call to instance(`，S07_REG/S08 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L195) |
| `init_result` | 日志 | M02 冷态 | Create Init Call 结果 | `@initcall`，S08/S08_READY | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L195) |
| `create_done` | 日志 | M02 冷态 | Proxy Create 通知相关记录 | `is create request`，S08_NOTIFY，基线缺独立时延 | G1 路径，G3/G5 相关区间 | [匹配式](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L196) |

历史 Python `r1` 是 [V2.1 FunctionHandler 返回后钩子](function-a-to-b/v2.1/marks.py)，V2.2 已撤销独立计时。当前 R01 为 P4 至 completion 分配入口。A 额外记录 `CLOCK_BOOTTIME` 的 `before_boot_ns` 比对进程启动 tick，Driver 另存时钟校准锚点。两者不计为上述 22 个 Python RAW 导出字段。

</details>

### 7.8 关键源码与精确索引

<details>
<summary>实际代码片段与固定提交行号</summary>

| 主题 | 相对文件 | 固定提交行号 |
| --- | --- | --- |
| B 业务对象读写与累加 | [function-a-to-b/v2.2/workload.py](function-a-to-b/v2.2/workload.py) | [64–86](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L64-L86) |
| P3/P4 与 mmap 写入 | [function-a-to-b/v2.2/workload.py](function-a-to-b/v2.2/workload.py) | [89–102](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L89-L102) |
| A 业务与 T0/T1 | [function-a-to-b/v2.2/workload.py](function-a-to-b/v2.2/workload.py) | [115–140](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/workload.py#L115-L140) |
| mmap 记录布局 | [function-a-to-b/v2.2/buffer_marks.py](function-a-to-b/v2.2/buffer_marks.py) | [5–15](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/buffer_marks.py#L5-L15) |
| P1/P2 原生配置 | [function-a-to-b/v2.1/probes/spec.json](function-a-to-b/v2.1/probes/spec.json) | [2–11](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.1/probes/spec.json#L2-L11) |
| V2.2 新增配置 | [function-a-to-b/v2.2/probes/extra.json](function-a-to-b/v2.2/probes/extra.json) | [2–34](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/extra.json#L2-L34) |
| 原生分组、注册及 perf | [function-a-to-b/v2.2/probes/record.sh](function-a-to-b/v2.2/probes/record.sh) | [7–27](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/record.sh#L7-L27) |
| 日志时钟换算 | [function-a-to-b/v2.2/analysis/analyze.py](function-a-to-b/v2.2/analysis/analyze.py) | [84–102](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L84-L102) |
| 请求与时窗关联 | [function-a-to-b/v2.2/analysis/analyze.py](function-a-to-b/v2.2/analysis/analyze.py) | [122–150](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L122-L150) |
| 五阶段闭合 | [function-a-to-b/v2.2/analysis/analyze.py](function-a-to-b/v2.2/analysis/analyze.py) | [206–210](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/analyze.py#L206-L210) |
| 调用结果反序列化 | [function-a-to-b/v2.2/completion_marks.py](function-a-to-b/v2.2/completion_marks.py) | [10–39](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/completion_marks.py#L10-L39) |
| 驱动下发调用并回收 mmap 记录 | [function-a-to-b/v2.2/run.py](function-a-to-b/v2.2/run.py) | [147–181](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/run.py#L147-L181) |
| 启动与日志兼容层 | [function-a-to-b/v2.2/run.sh](function-a-to-b/v2.2/run.sh) | [6–26](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/run.sh#L6-L26) |
| 符号查询 | [function-a-to-b/v2.2/probes/symbols.py](function-a-to-b/v2.2/probes/symbols.py) | [11–25](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/probes/symbols.py#L11-L25) |
| 报告生成入口 | [function-a-to-b/v2.2/analysis/report.py](function-a-to-b/v2.2/analysis/report.py) | [366–430](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/analysis/report.py#L366-L430) |
| 产物校验 | [function-a-to-b/v2.2/tests/verify_artifacts.py](function-a-to-b/v2.2/tests/verify_artifacts.py) | [13–63](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/tests/verify_artifacts.py#L13-L63) |
| 实机累加核验 | [function-a-to-b/v2.2/tests/verify_loop.py](function-a-to-b/v2.2/tests/verify_loop.py) | [8–39](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/0c9e95575fce80862771196aa5d86d3c29118935/function-a-to-b/v2.2/tests/verify_loop.py#L8-L39) |

**B 业务对象读写与累加**

```python
def business(wrapped, clock=None):
    (ref1,) = wrapped
    require(isinstance(ref1, ObjectRef), "B 未收到 ObjectRef")
    get_start = clock() if clock else None
    data = yr.get(ref1, timeout=60).data
    get_end = clock() if clock else None
    require(type(data) is bytes and len(data) == SIZE and data.isascii(), "B 输入错误")
    loop_start = clock() if clock else None
    total = 0
    for i in range(1, 1001):
        total += i
    loop_end = clock() if clock else None
    append_start = clock() if clock else None
    output = data + APPEND
    append_end = clock() if clock else None
    put_start = clock() if clock else None
    ref2 = yr.put(Message(output))
    put_end = clock() if clock else None
    result = [ref2]
    if clock:
        return result, (get_start, get_end, loop_start, loop_end,
                        append_start, append_end, put_start, put_end)
    return result
```

**P3/P4 与 mmap 写入**

```python
@yr.invoke
def function_b(wrapped):
    path = os.environ.get("YR_V2_DIAGNOSTIC")
    if not path:
        return business(wrapped)
    p3 = raw_ns()
    from buffer_marks import RECORD, open_buffer
    buffer = open_buffer(path)
    sample, = struct.unpack_from("<Q", buffer)
    result, stamps = business(wrapped, raw_ns)
    tid = threading.get_native_id()
    p4 = raw_ns()
    RECORD.pack_into(buffer, 8 + sample * RECORD.size, sample, tid, p3, *stamps, p4)
    return result
```

**A 业务与 T0/T1**

```python
    round_id, sample_id, mode, trace, log_dir, diagnostic = control
    gen_start = raw_ns() if diagnostic else None
    original = b64encode(os.urandom(SIZE * 3 // 4))
    gen_end = put_a_start = raw_ns() if diagnostic else None
    ref1 = yr.put(Message(original))
    put_a_end = raw_ns() if diagnostic else None
    target = function_b.options(options("B", trace, log_dir, diagnostic))
    before_boot_ns = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    a_tid = threading.get_native_id() if diagnostic else None
    t0 = raw_ns()
    completion = target.invoke([ref1])
    invoke_return = raw_ns() if diagnostic else None
    if completion_marks:
        completion_marks.begin()
    get_enter = raw_ns() if diagnostic else None
    result = yr.get(completion, timeout=60)
    t1 = raw_ns()
    decode_start, decode_end = completion_marks.finish() if completion_marks else (None, None)
    require(type(result) is list and len(result) == 1, "B 返回协议应为 [ref2]")
    (ref2,) = result
    require(isinstance(ref2, ObjectRef) and len({ref1.id, ref2.id, completion.id}) == 3, "B 输出引用错误")
    source = yr.get(ref1, timeout=60).data
    output = yr.get(ref2, timeout=60).data
    validated = (type(source) is bytes and type(output) is bytes and source == original
                 and len(output) == SIZE * 2 and output[:SIZE] == original
                 and output[SIZE:] == APPEND)
```

**mmap 记录布局**

```python
RECORD = struct.Struct("<12Q")
B_FIELDS = "sample b_tid p3 get_start get_end loop_start loop_end append_start append_end put_start put_end p4".split()
buffer = None


def open_buffer(path):
    global buffer
    if buffer is None:
        with open(path, "r+b") as stream:
            buffer = mmap.mmap(stream.fileno(), 0)
    return buffer
```

**P1/P2 原生配置**

```json
  "p1": [
    "p",
    8599008,
    "req=+0(+0x250(+0(%si))):ustring"
  ],
  "p2": [
    "p",
    8602134,
    "req=+0(+0x250(+0(%bx))):ustring"
  ],
```

**原生分组、注册及 perf**

```bash
events=/sys/kernel/tracing/uprobe_events
registered=()
cleanup() {
    local event
    for event in "${registered[@]}"; do printf '%s\n' "-:$group/$event" >> "$events"; done
}
trap cleanup EXIT
args=()
while read -r mode event offset fields; do
    printf '%s:%s/%s %s:%s %s\n' "$mode" "$group" "$event" "$binary" "$offset" "$fields" >> "$events"
    registered+=("$event")
    args+=(-e "$group:$event")
done < <(python3 -c 'import json,sys
profiles={"basic":"p1 p2", "function-system":"p1 p2 d1 grpcwrite d2 d3 d4 executor inline queued custom general create_async create_ready runtime_init runtime_init_end stream_serialize", "data-system":"p1 p2 dsput dsget dsget_end business_create u3", "completion":"p1 p2 r2 r3 get get_end ready notify block wait_end wait wait_before_end dsput dsget dsget_end small completion_alloc write_buffer_end", "path":""}
spec=json.load(open(sys.argv[1]))
spec.update(json.load(open(sys.argv[3])))
for name,(mode,offset,*args) in spec.items():
    if sys.argv[2]=="path" or name in profiles[sys.argv[2]].split():
        print(mode,"point_"+name,hex(offset),*args)' "$(dirname "$0")/../../v2.1/probes/spec.json" "$profile" "$(dirname "$0")/extra.json")
perf record --clockid CLOCK_MONOTONIC_RAW -m 128 -D -1 --control="fifo:$directory/control,$directory/ack" \
    -a "${args[@]}" -o "$directory/perf.data"
```

**日志时钟换算**

```python
def raw_from_log(event, row, year):
    before, after = row.get("clock_before"), row.get("clock_after")
    if not before or not after:
        return None, None
    lower, wall1, raw1 = before
    upper, wall2, raw2 = after
    if wall2 <= wall1 or raw2 <= raw1:
        return None, None
    wall_dt = datetime.strptime(f"{year}{event['date']} {event['clock']}", "%Y%m%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
    wall = int(wall_dt.replace(microsecond=0).timestamp()) * 10**9 + wall_dt.microsecond*1000
    if not wall1 <= wall <= wall2:
        return None, None
    delta = abs((wall2-wall1)-(raw2-raw1))
    if delta > (wall2-wall1)*.001 + 2000:
        return None, None
    raw = raw1 + (wall-wall1)*(raw2-raw1)//(wall2-wall1)
    # Quantization, bracket spread and conservative local slew allowance.
    uncertainty = 1000 + max(lower, upper)//2 + int(min(wall-wall1,wall2-wall)*.001)
    return raw, uncertainty
```

**请求与时窗关联**

```python
    def event(label, name, pid, start=t0, end=t1, tid=None, **fields):
        if start is None or end is None:
            return
        found = [e for e in selected if e["event_name"]==name and e["pid"]==pid
                 and start<=e["timestamp_ns"]<=end and (tid is None or tid==e["tid"])
                 and all(e.get(k)==v for k,v in fields.items())]
        if len(found)==1:
            matched[label] = found[0]
            p[label] = found[0]["timestamp_ns"]

    for name in ("p1","p2","r3"):
        event(name,name,a,req=req)
    if "p1" in p and "p2" in p:
        for name in ("create_async","create_ready"):
            event(name,name,a,p["p1"],p["p2"])
    if row["state"]=="cold":
        for name in ("runtime_init","runtime_init_end"):
            event(name,name,b,t0,p.get("p2"))
    event("d2","d2",b,p.get("p2"),p.get("p3"))
    for name in ("d3","d4","executor","inline","queued","custom","general"):
        event(name,name,b,p.get("d2"),p.get("p3"),row["b_tid"])
    for name in ("d1","grpcwrite"):
        event(name,name,a,p.get("p2"),p.get("d2"))
    event("stream_serialize","stream_serialize",a,p.get("p2"),p.get("d2"),msg=req+"00",body="4")
    if "stream_serialize" in p:
        p["submit"] = p["stream_serialize"]
    elif "grpcwrite" in p or "d1" in p:
        p["submit"] = p.get("grpcwrite",p.get("d1"))
    event("business_dsget","dsget",b,p.get("get_start"),p.get("get_end"),row["b_tid"],id=row["input_id"])
```

**五阶段闭合**

```python
    limits = [p.get(name) for name in ("t0","p1","p2","p3","p4","t1")]
    closed = all(v is not None for v in limits) and all(right>=left for left,right in zip(limits,limits[1:]))
    if closed:
        durations.update(zip(STAGES,(r-l for l,r in zip(limits,limits[1:]))))
        assert sum(durations[key] for key in STAGES)==durations["Total"]
```

**调用结果反序列化**

```python
def install():
    global installed
    if installed:
        return
    klass = type(Serialization())
    original = klass.deserialize

    def deserialize(self, buffers):
        if not active:
            return original(self, buffers)
        start = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
        value = original(self, buffers)
        end = clock_gettime_ns(CLOCK_MONOTONIC_RAW)
        stamps.append((start, end))
        return value

    klass.deserialize = deserialize
    installed = True


def begin():
    global active
    stamps.clear()
    active = True


def finish():
    global active
    active = False
    return stamps[0] if len(stamps) == 1 else (None, None)
```

</details>

## 第8章 实验执行及采样策略

### 8.1 采样规模

| 实验 | CLI profile | 每轮冷态 | 每轮热态 | 轮次 |
|---|---|---:|---:|---:|
| 正式基线 | `benchmark` | 10 | 1000 | 3 |
| 路径预检 | `path` | 10 | 10 | 1 |
| 五阶段诊断 | `basic` | 10 | 100 | 3 |
| 函数系统专项 | `function-system` | 10 | 100 | 3 |
| 数据系统专项 | `data-system` | 10 | 100 | 3 |
| 调用结果专项 | `completion` | 10 | 100 | 3 |
| 开销对照 | `control` | 10 | 100 | 3 |

### 8.2 规模依据

3000 个热态基线用于覆盖偶发波动和观察长尾。每个诊断组独立采集 300 个热态正式样本，兼顾平均耗时估计、瓶颈定位和事件与日志处理成本。3000∶300 是本实验的工程选择。单次开销由启用的探针和采集链路决定。研究内部阶段 P99 时应考虑扩大该阶段诊断样本。

### 8.3 冷态与热态运行

每轮前 9 个作业各自创建并回收 A/B。第 10 个保留实例预热与热采样，随后回收。驱动按 PID、Instance ID、Runtime ID、启动 tick 与 SDK 日志核验身份。预热至少 20 次、最多 50 次，最后连续两组各 5 次的中位数差须 ≤ 第一组中位数的 5%，且最近 10 次均落在其总体中位数的 0.5～2 倍。50 次仍不满足则记录未达标并继续采集。分析排除预热样本。 [稳定性实现](function-a-to-b/v2/run.py#L72-L77) · [作业驱动][runner]

### 8.4 统计与数据验证

Mean 为算术平均，Min/Max 为极值，StdDev 为样本标准差。百分位按 `h=(n-1)p` 对相邻排序值线性插值。每项单列有效样本量，缺失值留空。冷态正式样本仅 30 条，P99 仅描述归档样本。

每次验证 ref1、ref2、completion 的 ID 独立，输入 10240 字节、输出 20480 字节。输出前半与输入一致、后半全为 B、原对象保持不变。驱动核验独立作业与同轮复用，离线校验检查有效样本量、身份、阶段闭合和文档产物。 [统计实现][analyze] · [产物验收][verify]

### 8.5 实验复现方法

**环境。** Linux x86-64，同构建的 Python 3.11/openYuanrong 0.10.0，Bash、`g++`、`nm`、`readelf`、`dscli` 及 `systemd-detect-virt`。专项需具备 tracefs 的 `sudo -n` 权限，以及支持 RAW 时钟和 FIFO 控制的 perf。Driver 以普通用户运行。默认解释器为仓库上一级 `.venv/bin/python`，也可设 `YR_V2_PYTHON` 指定符合脚本所用布局的解释器。

**服务。** 准备单节点主机进程部署，使用 `../.venv/bin/yr health` 和 `../.venv/bin/yr status` 检查 Agent、Proxy、Function Master 与 Data Worker，并确认 `/tmp/yr_sessions/latest/logs` 下服务及 SDK 日志可读。驱动连接既有部署。下列 PID 为基线取值，复现时替换为当前进程。 [官方部署指南][deployment] · [实机进程][host]

**采集、生成报告与校验。** 从仓库根目录执行。输出取新路径。一个完整运行如下，`path` 只在第一轮运行，Control 共用。独立运行时只选所需 profiles，例如 `--profiles benchmark`、`--profiles path --rounds 1`、`--profiles function-system control`、`--profiles data-system control` 或 `--profiles completion control`。基线又分别补采 G3/G5 并归档各自 Control，步骤见 [FDR][fdr]。

```bash
v=function-a-to-b/v2.2
out="artifacts/v2.2/repro-$(date -u +%Y%m%dT%H%M%SZ)"
pids=(--agent-pid 2991349 --proxy-pid 2991254 --master-pid 2990401 --data-worker-pid 2990894)

"$v/run.sh" "${pids[@]}" --profiles path benchmark basic control function-system data-system completion \
  --rounds 3 --output "$out"
"$v/run.sh" --verify-loop "$out/environment/loop-verification.json"
python3 "$v/analysis/analyze.py" "$out"
python3 "$v/tests/verify_artifacts.py" "$out"
```

独立采集预检时，正式命令省略 `path`，分析加 `--preflight <预检目录>`，每份预检只传一次。相同环境下的未完成运行可用原参数加 `--resume`，跳过已完成轮次，保留失败尝试并重采未完成轮次。`--smoke` 只跑每轮 1 冷、2 热，产物验收脚本要求正式规模。

**仅复算归档。** 下面使用已发布的 `native-window.jsonl`，无需 live 集群。分析会重写派生事件与结果，先拷贝到临时目录。

```bash
v=function-a-to-b/v2.2
scratch=$(mktemp -d)
cp -a artifacts/v2.2/20261201-v22-r1 "$scratch/"
out="$scratch/20261201-v22-r1"
python3 "$v/analysis/analyze.py" "$out" --published-only
python3 "$v/tests/verify_artifacts.py" "$out"
```

[启动与兼容层][runsh] · [CLI 与恢复][runner] · [分析与报告][analyze] · [验收][verify]

## 第9章 核心实验结果

### 9.1 端到端性能

单位 ms，三轮合并。冷态 P99 仅描述本批样本。

| 状态 | 模式 | 有效 n | Mean | P50 | P95 | P99 |
| --- | --- | --- | --- | --- | --- | --- |
| 冷态 | G0 | 30 | 248.288028 | 249.322886 | 260.076840 | 263.746035 |
| 冷态 | G2 | 30 | 252.239483 | 250.403723 | 260.906916 | 308.149088 |
| 热态 | G0 | 3000 | 11.095817 | 10.740896 | 13.517492 | 17.661788 |
| 热态 | G2 | 300 | 11.139596 | 10.936134 | 12.870869 | 14.635115 |

[端到端统计][summary]

### 9.2 五阶段耗时

| 指标 | 冷态 Mean ms | 热态 Mean ms |
| --- | --- | --- |
| M01 | 2.246110 | 1.255911 |
| M02 | 175.570377 | 0.077053 |
| M03 | 63.718842 | 2.325733 |
| M04 | 4.810331 | 2.975688 |
| M05 | 5.893822 | 4.505211 |
| T0～T1 | 252.239483 | 11.139596 |

五阶段由同一 G2 样本闭合，专项批次的独立均值不叠加为完整调用耗时。 [五阶段统计][five]

### 9.3 主要耗时

- **冷态**。部署响应至原生 Runtime 初始化入口 **149.374452 ms**，是涵盖进程引导和初始化前准备的合并区间，未拆出 Python 导入贡献。B 的 Runtime 执行准备 **61.395091 ms**。 [冷态创建][coldbreak] · [M03][m03]
- **热态**。选择已有实例 **0.077053 ms**，业务 GET 10 KB **0.655609 ms**，PUT 20 KB **2.235899 ms**，Runtime 执行准备 **1.541720 ms**，累计负载 **0.053015 ms**，M05 **4.505211 ms**。 [五阶段][five] · [M03][m03] · [M04][m04] · [M05][m05]

### 9.4 池化调度对标

| 指标 | 冷态 Mean ms | 热态 Mean ms |
| --- | --- | --- |
| T0 至 B 函数入口 | 241.535330 | 3.658698 |
| T0 至 B PUT 完成 | 246.338796 | 6.627435 |
| 完整调用闭环 | 252.239483 | 11.139596 |

三个指标统一从 T0 开始，终点分别为 P3、B 的业务 PUT 返回和 T1。对标自研调度应使用相同起止边界，纯入队耗时的口径更窄。 [对标统计][pool]

### 9.5 实验局限

Proxy、Agent 发布版 ELF 缺少符号，部分组件时延来自既有服务日志观测区间，墙钟换算存在误差界限。Actor 独立排队、Call ACK 实际发送至接收、Data Worker 逐控制消息及 `S08_NOTIFY` 均缺少有效独立测量。图表保留未测状态。 [路径核验][verification] · [逐边证据][edges] · [冷态启动][coldbreak] · [完整报告][report]

## 第10章 实验产物及相关文档

### 10.1 归档结构

```text
artifacts/v2.2/20261201-v22-r1/
├── benchmark/          # 三轮正式冷热态采样
├── diagnostic/         # basic、function-system、data-system、completion
├── environment/        # 环境、版本、二进制、符号与补采记录
├── manifest.json       # 环境、参数、状态与轮次
├── path-verification/  # 冷热预检证据
├── probe-overhead/     # control、function-control、completion-control
├── raw/                # failed-attempts、superseded
├── source-analysis/    # 源码映射、FDR、Data Worker 日志摘录
└── summary/            # 统计、审核样本、图和报告
```

每作业 `samples.jsonl` 与每轮 `verified-samples.jsonl` 是采样输入。`native-window.jsonl` 保存诊断窗口内发布的原生事件。身份 JSON、SDK/服务日志摘要与环境记录是核验证据。`events.jsonl` 与 `audited-samples.jsonl` 为关联后的派生数据，统计和可视化收录于 summary。未筛选的 perf 等文件留在采集主机。分析排除失败及被替代的实验记录。 [归档入口][run]

### 10.2 重要实验产物

| 文件 | 用途 |
| --- | --- |
| [manifest.json](artifacts/v2.2/20261201-v22-r1/manifest.json) | 实验环境、二进制、轮次、运行与补采记录 |
| [report.md](artifacts/v2.2/20261201-v22-r1/summary/report.md) | 完整中文实验报告 |
| [report.html](artifacts/v2.2/20261201-v22-r1/summary/report.html) | 内嵌两图的离线中文报告 |
| [summary.csv](artifacts/v2.2/20261201-v22-r1/summary/summary.csv) | 各组端到端统计 |
| [five-breakdown.csv](artifacts/v2.2/20261201-v22-r1/summary/five-breakdown.csv) | M01～M05 同样本闭合统计 |
| [cold-start-breakdown.csv](artifacts/v2.2/20261201-v22-r1/summary/cold-start-breakdown.csv) | 冷态实例创建与初始化观测 |
| [m03-breakdown.csv](artifacts/v2.2/20261201-v22-r1/summary/m03-breakdown.csv) | 请求分发与 Runtime 执行准备 |
| [m04-breakdown.csv](artifacts/v2.2/20261201-v22-r1/summary/m04-breakdown.csv) | 业务 GET、循环、追加、PUT 及余量 |
| [m05-breakdown.csv](artifacts/v2.2/20261201-v22-r1/summary/m05-breakdown.csv) | completion、通知、等待、获取与反序列化 |
| [put-breakdown.csv](artifacts/v2.2/20261201-v22-r1/summary/put-breakdown.csv) | PUT 三段及 Data System Client GET 子区间 |
| [pre-breakdown.csv](artifacts/v2.2/20261201-v22-r1/summary/pre-breakdown.csv) | T0 前 Driver、数据生成与初始 PUT |
| [component-paths.csv](artifacts/v2.2/20261201-v22-r1/summary/component-paths.csv) | 实际组件参与状态与证据 |
| [probe-inventory.csv](artifacts/v2.2/20261201-v22-r1/summary/probe-inventory.csv) | 符号、位置、分组及历史触发 |
| [probe-counts.csv](artifacts/v2.2/20261201-v22-r1/summary/probe-counts.csv) | 原生挂载与每调用原生/Python 事件 |
| [probe-overhead.csv](artifacts/v2.2/20261201-v22-r1/summary/probe-overhead.csv) | 独立 Control 对照开销 |
| [measurement-remediation.csv](artifacts/v2.2/20261201-v22-r1/summary/measurement-remediation.csv) | 12 项历史测量整改 |
| [sequence-edges.csv](artifacts/v2.2/20261201-v22-r1/summary/sequence-edges.csv) | 每条图边及证据、起止、状态和样本量 |
| [pooling-reference.csv](artifacts/v2.2/20261201-v22-r1/summary/pooling-reference.csv) | 池化调度对标指标 |
| [verification.json](artifacts/v2.2/20261201-v22-r1/summary/verification.json) | 样本、路径、预热及闭合汇总 |
| [comparison.csv](artifacts/v2.2/20261201-v22-r1/summary/comparison.csv) | V2/V2.1 历史基线与当前 Benchmark 比较 |
| [audited-samples.jsonl](artifacts/v2.2/20261201-v22-r1/summary/audited-samples.jsonl) | 关联后的单次样本、边界、判定和耗时 |
| [cold-sequence.mmd](artifacts/v2.2/20261201-v22-r1/summary/cold-sequence.mmd) | 冷态完整 Mermaid 时序图 |
| [cold-sequence.svg](artifacts/v2.2/20261201-v22-r1/summary/cold-sequence.svg) | 冷态矢量时序图 |
| [cold-sequence.html](artifacts/v2.2/20261201-v22-r1/summary/cold-sequence.html) | 冷态独立离线时序图 |
| [hot-sequence.mmd](artifacts/v2.2/20261201-v22-r1/summary/hot-sequence.mmd) | 热态完整 Mermaid 时序图 |
| [hot-sequence.svg](artifacts/v2.2/20261201-v22-r1/summary/hot-sequence.svg) | 热态矢量时序图 |
| [hot-sequence.html](artifacts/v2.2/20261201-v22-r1/summary/hot-sequence.html) | 热态独立离线时序图 |

### 10.3 相关文档

- [V2 代码][v2] · [V2 结果][a2] · [V2.1 代码][v21] · [V2.1 结果][a21] · [V2.2 代码][v22] · [V2.2 结果][run]
- [探针清单][inventory] · [源码分析][path] · [FDR 执行记录][fdr] · [中文离线 HTML][html]
- [冷态图][coldhtml] · [热态图][hothtml] · [官方词汇表][glossary] · [无状态函数指南][stateless] · [固定实验基线][base]

[base]: https://github.com/10wvw01/yuanrong-invoke-benchmark/commit/0c9e95575fce80862771196aa5d86d3c29118935
[v2]: function-a-to-b/v2/
[v21]: function-a-to-b/v2.1/
[v22]: function-a-to-b/v2.2/
[a2]: artifacts/v2/20261201-v2-kvm/
[a21]: artifacts/v2.1/20261201-v21-r1/
[run]: artifacts/v2.2/20261201-v22-r1/
[runsh]: function-a-to-b/v2.2/run.sh
[runner]: function-a-to-b/v2.2/run.py
[work]: function-a-to-b/v2.2/workload.py
[buffer]: function-a-to-b/v2.2/buffer_marks.py
[completion]: function-a-to-b/v2.2/completion_marks.py
[record]: function-a-to-b/v2.2/probes/record.sh
[extra]: function-a-to-b/v2.2/probes/extra.json
[symbols]: function-a-to-b/v2.2/probes/symbols.py
[analyze]: function-a-to-b/v2.2/analysis/analyze.py
[render]: function-a-to-b/v2.2/analysis/report.py
[verify]: function-a-to-b/v2.2/tests/verify_artifacts.py
[loop]: function-a-to-b/v2.2/tests/verify_loop.py
[spec]: function-a-to-b/v2.1/probes/spec.json
[manifest]: artifacts/v2.2/20261201-v22-r1/manifest.json
[host]: artifacts/v2.2/20261201-v22-r1/environment/host.txt
[native]: artifacts/v2.2/20261201-v22-r1/environment/native-symbols.json
[boundaries]: artifacts/v2.2/20261201-v22-r1/environment/probe-boundaries.txt
[path]: artifacts/v2.2/20261201-v22-r1/source-analysis/path.md
[fdr]: artifacts/v2.2/20261201-v22-r1/source-analysis/fdr.md
[glossary]: https://docs.openyuanrong.org/zh-cn/latest/reference/glossary.html
[stateless]: https://docs.openyuanrong.org/zh-cn/latest/multi_language_function_programming_interface/development_guide/stateless_function/index.html
[deployment]: https://docs.openyuanrong.org/zh-cn/latest/deploy/deploy_processes/index.html
[coldmmd]: artifacts/v2.2/20261201-v22-r1/summary/cold-sequence.mmd
[coldhtml]: artifacts/v2.2/20261201-v22-r1/summary/cold-sequence.html
[coldsvg]: artifacts/v2.2/20261201-v22-r1/summary/cold-sequence.svg
[hotmmd]: artifacts/v2.2/20261201-v22-r1/summary/hot-sequence.mmd
[hothtml]: artifacts/v2.2/20261201-v22-r1/summary/hot-sequence.html
[hotsvg]: artifacts/v2.2/20261201-v22-r1/summary/hot-sequence.svg
[edges]: artifacts/v2.2/20261201-v22-r1/summary/sequence-edges.csv
[verification]: artifacts/v2.2/20261201-v22-r1/summary/verification.json
[components]: artifacts/v2.2/20261201-v22-r1/summary/component-paths.csv
[remediation]: artifacts/v2.2/20261201-v22-r1/summary/measurement-remediation.csv
[inventory]: artifacts/v2.2/20261201-v22-r1/summary/probe-inventory.csv
[counts]: artifacts/v2.2/20261201-v22-r1/summary/probe-counts.csv
[overhead]: artifacts/v2.2/20261201-v22-r1/summary/probe-overhead.csv
[summary]: artifacts/v2.2/20261201-v22-r1/summary/summary.csv
[five]: artifacts/v2.2/20261201-v22-r1/summary/five-breakdown.csv
[coldbreak]: artifacts/v2.2/20261201-v22-r1/summary/cold-start-breakdown.csv
[m03]: artifacts/v2.2/20261201-v22-r1/summary/m03-breakdown.csv
[m04]: artifacts/v2.2/20261201-v22-r1/summary/m04-breakdown.csv
[m05]: artifacts/v2.2/20261201-v22-r1/summary/m05-breakdown.csv
[pool]: artifacts/v2.2/20261201-v22-r1/summary/pooling-reference.csv
[report]: artifacts/v2.2/20261201-v22-r1/summary/report.md
[html]: artifacts/v2.2/20261201-v22-r1/summary/report.html
