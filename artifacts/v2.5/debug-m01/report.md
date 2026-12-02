# V2.5 M01 函数级时延报告

## 结果

一次 Driver 会话、同一对 A/B Runtime 完成了 **1,030/1,030 次** A→B 调用。正式阶段 1,000 条结果均有 T0 和完整的 Go 打点，**992 条**具有 P1、P2 和可配对的关键原生函数。perf 报告 **7 个丢失块，共 42,294 条事件**。预热稳定性也未通过。正式采样验收失败，以下数字用于诊断这次带探针的运行。

在这 992 条样本中，单个函数的 M01 Mean Exclusive 最大值为 **31.413 μs、11.68%**，对应 `YR::Libruntime::Libruntime::InvokeByFunctionName`（`src/libruntime/libruntime.cpp:637`）。其仅由该函数独占的 M01 墙钟时间为 **31.141 μs、11.58%**。调度事件估算其中约 27.695 μs 在 CPU 上，3.718 μs 为可运行等待。此结果把重测范围缩小到请求 ID、`InvokeSpec` 创建及未进一步分解的调用。**历史 144.740 μs 的最大函数贡献仍未得到验证**，因为缺少完整、稳定且探针扰动可控的样本。

## 环境和采样

元戎 0.10.0，源码 `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`，Go 1.24.1 Linux amd64、CGO 开启，Linux 6.8.0-117-generic。采集提交 `63a3c6cefae6e4cf26c5c96cbf7cf8456534cc3e` 基于 `256b1a294242b6d0e81daf2afcfc593938818768`。沿用 POSIX completion 补丁。每个函数 CPU 400m、内存 256 MB、并发 1、重试 0。原生库 SHA256 为 `2621b0c6444c966f9a93210f0270e7ad06cdf6f559dbbfd5848cdc0d21c18bed`，Build ID 为 `f33b92ccaf063c1529d25025c0b7003735801a27`。

Driver PID **457334**。A PID **457395**，B PID **457498**，第 1 次创建 B。A/B 的 Instance ID、Runtime ID 及进程启动 ticks 全程一致。采集后已停止会话，两进程已退出。A 在 T0 前 PUT 10 KiB，B GET、校验、累加 20,000 次并 PUT 20 KiB。精确进程身份、构建和 mmap 证据见 [元数据](run-1/metadata.json) 和 [实际映射](run-1/evidence/runtime-mappings.txt)。

| 预热 | M01 中位数 |
|---|---:|
| 21–25 | 276.236 μs |
| 26–30 | 235.869 μs |
| 相对差异 | 14.61% |

固定阈值为 5%。第 31 次按计划开始正式采样，未增补预热。热态稳定性无法确认。

| M01（μs） | N | Mean | P50 | P95 | P99 |
|---|---:|---:|---:|---:|---:|
| 历史 H04 | 3,000 | 144.740 | 124.948 | 252.257 | 502.904 |
| Debug 可关联样本 | 992 | 269.028 | 237.258 | 446.367 | 821.582 |

正式期缺少 P1/P2 的 SampleID 为 402、403、405、406、669、670、672、673。它们仍保留在 [逐样本表](analysis/sample-summary.csv)。现场 perf 丢失证据、RAW 时钟、完整性和探针清理记录见 [verification.json](run-1/verification.json)。另行运行次数为零。

## 函数 Top 10

表中区间均裁剪到 T0–P1，按逐函数 Mean Exclusive 排序。独占值扣除已配对的同步子函数，可能包含未打点子函数和另一线程并行的部分。占比的分母为相同 992 次调用的 M01 Mean。CPU 列为调度事件估算。完整函数 Inclusive、Exclusive 的均值、P50、P95、P99、Max，及严格去重占比见 [function-summary.csv](analysis/function-summary.csv)。

| 排名 | 函数和源码 | Mean Inclusive μs | Mean Exclusive μs | M01 占比 | 估算在 CPU μs |
|---:|---|---:|---:|---:|---:|
| 1 | `YR::Libruntime::Libruntime::InvokeByFunctionName` · `src/libruntime/libruntime.cpp:637` | 88.143 | 31.413 | 11.68% | 27.695 |
| 2 | `CInvokeByFunctionName` · `api/go/libruntime/cpplibruntime/cpplibruntime.cpp:848` | 152.618 | 21.242 | 7.90% | 18.795 |
| 3 | `BuildFunctionMeta` · `api/go/libruntime/cpplibruntime/cpplibruntime.cpp:561` | 20.940 | 20.940 | 7.78% | 18.440 |
| 4 | `YR::Libruntime::InvokeSpec::BuildInstanceInvokeRequest` · `src/libruntime/invoke_spec.cpp:366` | 20.317 | 20.317 | 7.55% | 18.196 |
| 5 | `BuildInvokeArgs` · `api/go/libruntime/cpplibruntime/cpplibruntime.cpp:583` | 13.772 | 13.772 | 5.12% | 12.128 |
| 6 | `YR::Libruntime::InvokeAdaptor::SubmitFunction` · `src/libruntime/invokeadaptor/invoke_adaptor.cpp:1332` | 11.700 | 11.700 | 4.35% | 10.388 |
| 7 | `YR::utility::ThreadPool::Handle` · `src/utility/thread_pool.cpp:83` | 11.168 | 11.168 | 4.15% | 8.445 |
| 8 | `YR::Libruntime::Libruntime::PreProcessArgs` · `src/libruntime/libruntime.cpp:315` | 14.679 | 11.100 | 4.13% | 9.975 |
| 9 | `yuanrong.org/kernel/runtime/libruntime/clibruntime.InvokeByFunctionName` · `api/go/libruntime/clibruntime/clibruntime.go:912` | 182.785 | 9.483 | 3.52% | 8.358 |
| 10 | `yuanrong.org/kernel/runtime/libruntime/clibruntime._Cfunc_CInvokeByFunctionName` · `api/go/libruntime/clibruntime/clibruntime.go:924` | 161.905 | 9.287 | 3.45% | 8.374 |

`Libruntime::InvokeByFunctionName` 的主要实测子区间是 `DependencyResolver::ResolveDependencies`（Inclusive 27.682 μs）、`Libruntime::PreProcessArgs`（14.679 μs）、`MemoryStore::AddReturnObject`（6.282 μs）和 `Libruntime::CheckSpec`（5.442 μs）。依赖解析含 `ThreadPool::Handle` 投递。上表对应的完整父子关系见 [调用链](source-callgraph.md) 和 [逐函数区间](analysis/function-spans.csv)。

## 等待与未归因区间

992 次中，enqueue 与 P1 均发生于同一个 A 进程的不同 TID。enqueue EXIT 到 dispatch ENTER 的差值中位数 **30.607 μs**、均值 **40.035 μs**，51 次 dispatch 在 enqueue EXIT 前启动。该差值包括派发、调度和可并行执行的前后半程，无法直接解释为锁等待或纯排队。

平均 M01 的 269.028 μs 由 **230.966 μs** 单一函数覆盖、**5.538 μs** 跨线程重叠和 **32.524 μs** 无函数区间覆盖组成。调度估算中，排首位的函数以在 CPU 为主，且前十中只有 Go wrapper 及 CGO 区间观察到少量重合的 futex 阻塞。系统级丢失影响在 CPU 与等待的区分。探针陷入内核的执行也包含在其所在采集区间内。当前证据无法进一步区分内核执行、锁自旋、所有系统调用与 DataSystem IPC 的贡献。运行时发送请求的 P2 在 M01 之后，早于 P1 的条件性 DataSystem 分支仍需单独证明。

## 开销与代码优化候选

Go 辅助微基准的 5 次中位数为单次 RAW 时钟 **206.6 ns**、定长写入 **4.358 ns**、ENTER/EXIT 一组 **569.9 ns**，每次均为零分配。该测试覆盖 Go 记录，原生 uprobe 成本未独立测量。运行均值比历史 H04 高 **124.288 μs（85.87%）**。本次误设的 `0x403e20` 探针在每个完整正式样本的 M01 内平均命中 **18.88 次入口**，还设置了对应返回探针。将它归入 `getLibRuntime` 会误导函数排名，分析已排除这组区间并保留事件。由此引入的扰动以及其他探针和运行环境因素无法从历史差值中拆开。尤其是 `BuildFunctionMeta` 和 `BuildInvokeArgs` 内会多次进入这个字符串构造辅助函数。详情见 [probe-overhead.json](analysis/probe-overhead.json)。

| 具体位置 | 源码支持的验证方向 |
|---|---|
| `Libruntime::InvokeByFunctionName` · `libruntime.cpp:641–655` | 单独测 `GenRequestId`、`GenerateReturnObjectIds` 和 `InvokeSpec` 构造，核实返回 ID 与选项复制各占多少，再考虑就地构造或移动所有权。 |
| `BuildFunctionMeta` · `cpplibruntime.cpp:561` 与 `clibruntime.cFunctionMeta` · `clibruntime.go:1905` | 评估稳定元数据和空字段的 Go→C→C++ 重复分配。保持空值、命名空间和跨调用所有权语义。 |
| `BuildInvokeArgs` · `cpplibruntime.cpp:583–601` | 测 ref1 字节到 C++ `DataObject` 的复制及 nested ID 集合构建。基于 ref1 同时承担 value 与依赖关系判断的事实验证合并分配，保留异步生命周期及引用计数。 |
| `InvokeSpec::BuildInstanceInvokeRequest` · `invoke_spec.cpp:366` | 分开测 `BuildInvokeMetaData` 与参数 protobuf 构建。固定 function meta 中可复用的字段与每次变化的 InvocationMeta 有明确源码边界。 |
| `ThreadPool::Handle` · `thread_pool.cpp:83` | 用队列入队完成、唤醒和取队列的精确边界验证交接成本。当前差值无法决定是否值得优化队列路径。 |

后续采集配置已移除误设探针并扩大 perf 缓冲。未运行第二轮；P1 缺失、预热不稳、无匹配控制组及隐藏符号的证据限制均保留。
