# 打点与归因设计

## 采样控制

独立的 `--debug-m01` 模式复用 V2.5 的 Driver、`BusinessA`、`BusinessBCompat` 和 completion 修复。Driver 先发一条已有的 A ready 控制消息，启动并核验 A PID。该控制消息只返回 A 身份，随后从 SampleID 1 开始连续执行 1,030 次 A→B。B 由第 1 次调用创建。第 1–30 次为预热，第 31–1,030 次为正式采样。每次校验相同的 A/B PID、Instance ID、Runtime ID 和进程启动 ticks，以及独立 PID、Runtime ID、Instance ID、相同的时钟命名空间、实际 native mmap 路径与业务输出。采集结束后停止同一会话。

Go 记录启用条件为 Debug 构建以及 A 的 `DebugM01` 运行时配置。A 在 T0 前读已有 marks 文件的序号并选择对应预分配槽，完成后撤销选择。映射在 A Init 时打开并预触页。单个串行 A→B 调用预留 12 条事件，每条 24 字节，按 little-endian 存放 raw 纳秒、PID、TID、SampleID、事件 ID。事件 ID 的奇偶表示 EXIT/ENTER，事件对和父关系从分析器清单恢复。记录使用 `CLOCK_MONOTONIC_RAW` 和 `gettid`，无同步文本日志、单条事件分配或额外网络请求。

优化保持开启。Go 构建物显示 `cFunctionMeta`、`cArgs`、`cInvokeOptions` 仍有独立符号和调用。上游 SDK 方法可以被内联，Debug 版因新增 defer 可见独立符号。CGO 从 Go 调用点包围生成的 wrapper，包含 CGO 进入和返回间隙，实际 native C ABI 入口独立捕获。测量不要求固定 Go OS 线程，记录跨 TID 的两端，并保守处理此类 Go CPU 估算。

## 原生事件和时间分解

P1/P2 沿用原偏移和取 Request ID 规则。其余原生函数入口及返回从指定库的 ELF/FDE、调用目标与源码匹配。perf 以 RAW 时钟捕获，解析 P1、P2 与同一 A PID 的 B completion ID。同步父子关系需满足源码调用关系和时间包含关系，原生子函数还需与父函数在同一 TID。派发线程从 P1 的 TID 回溯 dispatch，独立于调用线程的同步栈。函数真正的 ENTER/EXIT 可越过 P1。归因列以 T0–P1 裁剪并保留原始函数完整时长。

Exclusive Time 减去已测同步子函数区间的并集。它包含本函数及其未单独测量的子操作。跨线程重叠计为独立的并行区间，在 `UnambiguousM01US` 中不分给任何函数。逐样本的 M01 可用单一函数覆盖、并行重叠和空白区间三项闭合。派发延迟由 `dispatch ENTER − enqueue EXIT` 辅助观察，负值表示线程并行，不能当作负的等待时间。调度用 switch、wakeup 和 futex 事件估算相同 TID 的在 CPU、可运行等待、futex 阻塞和其他阻塞。缺事件可能把等待计入在 CPU。Go 的线程驻留也不能观察同线程上短暂切换的其他 goroutine。

唯一一次正式采集使用 128 页每 CPU 的环形缓冲，包含一个误标的字符串构造探针。保留 [实际采集清单](run-1/evidence/captured-probes.tsv)。仪器修订将 Debug 模式环扩至 1,024 页并移除该探针。修订后只做静态和离线验证。保持本轮原始数据及缺失记录。
