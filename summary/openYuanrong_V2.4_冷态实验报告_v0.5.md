# openYuanrong V2.4 冷态实验报告 v0.5

冷态（预热前）跨进程嵌套调用实验报告

Python A → Function Proxy → C++ Worker B → Go SO

[原始 HTML 报告](openYuanrong_V2.4_冷态实验报告_v0.5.html)

| 测量口径 | 平均时延 | 样本 |
| --- | --- | --- |
| T0～T1 平均时延（无探针） | 242.324 ms | n = 30 · 三轮 |
| T0～T1 平均时延（有探针） | 165.437 ms | n = 30 · 三轮 |

G0 与 G2 使用不同样本组，阶段时间取自 G2。

## 01 · 实验环境与测量口径

AMD EPYC 9754，2 vCPU，Ubuntu 24.04.4 LTS，Python 3.11.18，openYuanrong 0.10.0。B 使用官方 C++ Runtime，Go 业务库由 Go 1.24.1 以 CGO c-shared 构建。A、B 各 400m CPU、256MB，并发度 1、重试 0。单节点进程部署。

### 正式 Benchmark 分布（ms）

| 口径 | 样本 | MEAN | P50 | P95 | P99 | MIN | MAX | STDDEV |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G0 无探针 | 30 | 242.323971 | 227.745017 | 350.280801 | 431.903672 | 164.694011 | 457.453438 | 63.623023 |
| G2 有探针 | 30 | 165.436639 | 166.535210 | 173.561118 | 178.072818 | 148.812764 | 179.782999 | 6.878777 |

| 指标（ms） | V2.3 G0 | V2.4 G0 | 变化 |
| --- | --- | --- | --- |
| MEAN | 258.694101 | 242.323971 | -6.33% |
| P50 | 255.556458 | 227.745017 | -10.88% |
| P95 | 278.871077 | 350.280801 | +25.61% |
| P99 | 316.172186 | 431.903672 | +36.60% |
| MIN | 231.860941 | 164.694011 | -28.97% |
| MAX | 330.873978 | 457.453438 | +38.26% |
| STDDEV | 18.048594 | 63.623023 | +252.51% |

## 02 · 实验设计与完整调用路径

A 就绪后在 T0 后创建 C++ B，随后加载 Go SO。 A 生成 10KB ASCII 并 PUT。调用仅传递引用 ID。C++ B 通过 Data System GET，Go 循环累加 20000 次并追加 10KB，C++ PUT 输出并返回引用。A 在 T1 后校验两个对象。采集使用 CLOCK_MONOTONIC_RAW。

**计时前已就绪**

- Driver / SDK 初始化
- Function System、Data System
- Python Worker A

1. M01 · 异步调用请求构建
2. M02 · 函数实例调度与选择
3. M03 · 实例间调用与 Runtime 执行准备
4. M04 · 无状态函数执行
5. M05 · 调用结果发布与同步获取

## 03 · 完整时序图

```mermaid
sequenceDiagram
    participant WorkerA as Python A
    participant Proxy as Function Proxy
    participant Manager as Runtime Manager
    participant WorkerB as C++ Worker B
    participant GoLib as Go SO
    participant DataSystem as Data System
    WorkerA->>WorkerA: T0 → P1 请求构建 0.313243 ms
    WorkerA->>Proxy: 冷态请求实例 · 未单测
    Proxy->>Manager: 部署 C++ Worker · 未单测
    Manager->>WorkerB: 启动与初始化 · 边界见 G3
    WorkerA->>Proxy: P1 → P2 调度与实例选择 94.923994 ms（合并）
    Proxy->>WorkerB: P2 → P3 调用及执行准备 1.161237 ms（合并）
    WorkerB->>DataSystem: GET 原始对象 62.747388 ms（SDK 合并）
    WorkerB->>GoLib: Go 计算及追加 0.428393 ms（C ABI 合并）
    GoLib->>GoLib: Go 逐次累加 0.020643 ms（上项子区间）
    WorkerB->>DataSystem: PUT 输出对象 1.730948 ms（SDK 合并）
    WorkerB->>WorkerB: P4 至 B 结果提交入口 1.537050 ms
    WorkerB->>WorkerA: B 提交至 A 结果处理器 1.082941 ms（合并）
    WorkerA->>WorkerA: P4 → T1 结果发布与同步获取 4.965140 ms（合并）
```

连线取自 G2、G4、G5 各自的样本。未单独测量的部署连线只标示顺序。

## 04 · M01～M05 整体与阶段 Top5

### 冷态五阶段 Mean 对照

统一线性尺度 · 0 ～ 175.951444 ms

| 阶段或操作 | 序列 | 耗时 |
| --- | --- | --- |
| M01 异步调用请求构建 | V2.3 | 2.354925 ms |
| M01 异步调用请求构建 | V2.4 | 0.313243 ms |
| M02 函数实例调度与选择 | V2.3 | 175.951444 ms |
| M02 函数实例调度与选择 | V2.4 | 94.923994 ms |
| M03 实例间调用与 Runtime 执行准备 | V2.3 | 61.439209 ms |
| M03 实例间调用与 Runtime 执行准备 | V2.4 | 1.161237 ms |
| M04 无状态函数执行 | V2.3 | 5.752744 ms |
| M04 无状态函数执行 | V2.4 | 64.073025 ms |
| M05 调用结果发布与同步获取 | V2.3 | 6.042034 ms |
| M05 调用结果发布与同步获取 | V2.4 | 4.965140 ms |

### M01 · Top 0 / 最多 5 项

本阶段无已验收的独立子区间。

### M02 · Top 2 / 最多 5 项

统一线性尺度 · 0 ～ 81.754379 ms

| 阶段或操作 | 序列 | 耗时 |
| --- | --- | --- |
| P1 至 C++ 初始化入口 | Mean | 81.754379 ms |
| C++ 初始化入口至 P2 | Mean | 15.867692 ms |

### M03 · Top 5 / 最多 5 项

统一线性尺度 · 0 ～ 0.836728 ms

| 阶段或操作 | 序列 | 耗时 |
| --- | --- | --- |
| A 发送至 C++ 接收 | Mean | 0.836728 ms |
| 接收至调用处理器 | Mean | 0.661587 ms |
| 函数查找至 FunctionB | Mean | 0.194076 ms |
| 调用处理器至执行器 | Mean | 0.051716 ms |
| 执行器至函数查找 | Mean | 0.030250 ms |

### M04 · Top 3 / 最多 5 项

统一线性尺度 · 0 ～ 62.747388 ms

| 阶段或操作 | 序列 | 耗时 |
| --- | --- | --- |
| C++ GET 10KB | Mean | 62.747388 ms |
| C++ PUT 20KB | Mean | 1.730948 ms |
| Go 循环累加 | Mean | 0.020643 ms |

### M05 · Top 5 / 最多 5 项

统一线性尺度 · 0 ～ 1.537050 ms

| 阶段或操作 | 序列 | 耗时 |
| --- | --- | --- |
| B 返回至提交结果 | Mean | 1.537050 ms |
| 等待解除至原生 Get 返回 | Mean | 1.100679 ms |
| B 提交至 A 结果处理器 | Mean | 1.082941 ms |
| A 结果处理器至等待解除 | Mean | 0.701280 ms |
| 原生 Get 返回至 T1 | Mean | 0.438649 ms |

## 实验总结

G2 最大阶段为 M02，均值 94.923994 ms。G3 的 P2→P3 均值 1.774358 ms，其中 C++ 接收至 FunctionB 入口 0.937629 ms。V2.3 的 Python D08 和本次 C++ 路径边界存在差异。

G4 的 Go 循环均值 0.020643 ms，C++ GET 62.747388 ms，C++ PUT 1.730948 ms。G0 的均值下降且 P95、P99 上升。Runtime、协议及实机负载同时变化。

Python 控制组均值 251.435671 ms。控制组匹配数据和入参协议，completion 继续采用 Python 嵌套引用编码。

## 附录 · 代码与打点

### A.1 六个关键边界

T0、T1 由 A 记录。P1/P2 为 Python SDK 原生入口，P3/P4 为 C++ FunctionB 入口及返回。Go 循环由两个独立指令地址测量，G4 按实际 ELF 解析位置。

### A.2 探针与对照组

| 组 | 对照组 | 变化 |
| --- | --- | --- |
| G2 | Control | -2.44% |
| G3 | G3-Control | +1.39% |
| G4 | Control | -1.23% |
| G5 | G5-Control | +1.96% |

[G2 探针](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/61e5d74e39f1e643199edaa9719190df76afd095/artifacts/v2.4/20261201-v24-r1/diagnostic/G2/probe-inventory.json) · [G3 探针](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/61e5d74e39f1e643199edaa9719190df76afd095/artifacts/v2.4/20261201-v24-r1/diagnostic/G3/probe-inventory.json) · [G4 探针](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/61e5d74e39f1e643199edaa9719190df76afd095/artifacts/v2.4/20261201-v24-r1/diagnostic/G4/probe-inventory.json) · [G5 探针](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/61e5d74e39f1e643199edaa9719190df76afd095/artifacts/v2.4/20261201-v24-r1/diagnostic/G5/probe-inventory.json)

### A.3 代码及实验结果索引

[Python A 和协议控制](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/8aea3c2b87115fb8e5db04749ac598d28d1a3d28/function-a-to-b/v2.4/cpp-fallback/smoke.py) · [C++ Worker](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/8aea3c2b87115fb8e5db04749ac598d28d1a3d28/function-a-to-b/v2.4/cpp-fallback/bridge/worker.cpp) · [Go B](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/8aea3c2b87115fb8e5db04749ac598d28d1a3d28/function-a-to-b/v2.4/cpp-fallback/function_b.go) · [编译](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/8aea3c2b87115fb8e5db04749ac598d28d1a3d28/function-a-to-b/v2.4/cpp-fallback/build.sh) · [部署](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/8aea3c2b87115fb8e5db04749ac598d28d1a3d28/function-a-to-b/v2.4/cpp-fallback/prepare_cluster.py) · [采集及闭合](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/8aea3c2b87115fb8e5db04749ac598d28d1a3d28/function-a-to-b/v2.4/cpp-fallback/diagnostics.py) · [原生探针位置](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/8aea3c2b87115fb8e5db04749ac598d28d1a3d28/function-a-to-b/v2.4/cpp-fallback/specialty.py) · [五阶段数据](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/61e5d74e39f1e643199edaa9719190df76afd095/artifacts/v2.4/20261201-v24-r1/summary/five-breakdown.csv) · [新旧数据对照](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/61e5d74e39f1e643199edaa9719190df76afd095/artifacts/v2.4/20261201-v24-r1/summary/language-comparison-g0.csv)

采集代码 G0 88ba2d3 · G2 7841c6a · G3 8aea3c2 · G4 8aea3c2 · G5 8aea3c2 · 实验结果 61e5d74 · V2.4 C++ Runtime / Go SO
