# V2.5 M02–M03 函数级时延

## 1. 实验说明

单次 Driver 会话完成 **1,030/1,030 次**业务调用。30 次预热，1,000 次正式采样。A PID **8298**、Proxy PID **7950**、B PID **8403** 全程一致，B 从第 1 次创建后持续复用。第 1 次后挂载 perf。正式期七个区间均有 1,000 条完整边界，已布点函数均能配对，逐样本闭合通过。perf 无 LOST，退出后已清理探针。固定预热稳定性未通过，以下为一次带探针运行的诊断结果。

Linux amd64、2 vCPU、Go 1.24.1、CGO 开启。元戎 0.10.0 源码 `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`，Proxy 0.10.0 标签 `ed739c0ed23fd9135bfa7ea2c0176e523065a965`。A/B 均为 400m、256 MB、并发 1，原业务和 Go POSIX completion 补丁保留。基准 `21cc17efbabe9c16f58a0a0c999917549cf68b3e`，采集提交 `0191bc999b421cbbe3f10e9a0edfedda314914cf`。库指纹、ELF Build ID、A/B Instance ID、Runtime ID 和实际映射见 [元数据](run-1/metadata.json)。

| 预热区间 | 第 21–25 中位数 μs | 第 26–30 中位数 μs |
|---|---:|---:|
| M02 | 104.021 | 88.772 |
| M03-A | 555.290 | 375.826 |
| Proxy 内部 | 395.524 | 338.069 |
| M03-B | 500.895 | 449.419 |
| M03-C | 14.808 | 13.419 |
| M03 | 1493.205 | 1298.213 |

所有区间的相对差异均超过 5%。Go 标记微基准 5 次中位数为 RAW 取时 **191.1 ns**，一对 ENTER/EXIT **544.3 ns**，均零分配。原生探针和调度记录没有匹配 Control，历史与本轮的差异无法分配为探针开销。见 [微基准](run-1/evidence/bench.log)。

## 2. 完整调用链与历史口径

[源码调用链](source-callgraph.md) 展示进程内同步调用、线程派发和两次跨进程通信。本轮 Proxy Invoke 位于处理函数入口，Proxy Call 位于本地客户端方法的实际调用指令，B callback 位于 Go 函数体首标记。

[历史复算](analysis/history-reconciliation.json) 显示，图表的 **804.266422 μs** 是 G2 的 P2→P3，N=3,000。H08 和 H09 来自另一批 G3（N=3,000），以 native PLT 回调为分界。G3 的 **781.652116＋27.866722＝809.518838 μs** 可逐条闭合，比 G2 高 5.252416 μs。历史补采 263.7815、348.0034 μs 来自同一次独立运行的 10 条热态调用，分别使用 Proxy 的 Invoke 日志和 Call 日志。两条日志之间另有 76.2008 μs，Call 日志发生在实际客户端调用之前。计算代码为 `function-a-to-b/v2.5/analysis/summarize.py:87–103` 和 `sequence_supplement.py:73–96`。

## 3. M02 · A 领取已有实例

A 在 `YR::Libruntime::InsManager::GetAvailableIns` 里锁定资源和实例状态，领取可用实例并更新未完成请求计数。该函数平均 **4.902 μs、占 4.17%**。上游 `ScheduleRequest` 还负责取消、降级和实例 ID、lease、路由填充。Proxy 后续另做目标 actor 和就绪判断。

函数并集覆盖 **63.392 μs**，空白 **54.083 μs**。1,000 次的 SubmitFunction 与 ScheduleRequest 均发生在不同 A TID。前者 EXIT 到后者 ENTER 的中位数 **44.141 μs**，其中还有未独立测量的调度准备。

## 4. M03-A · A 调用发送接口至 Proxy Invoke 入口

A 的三个已测函数并集覆盖 **78.940 μs**。其余 **393.878 μs** 可能包含 A 发送队列、传输、Proxy 的入站处理及调度。Proxy 的终点位于 Invoke handler 首指令。底层接收和解码未独立配对，当前无法量化纯 IPC 或每项处理的比例。

## 5. Proxy 内部 · Invoke 入口至 Call 客户端调用点

总计 **412.505 μs**。最大贡献为 `InvocationHandler::Invoke` 的 **166.660 μs（40.40%）**。它包含消息转换之外的 actor 查找、准入、日志及异步投递准备等未进一步拆分的工作。函数并集覆盖 **306.314 μs**，其中不同线程重叠 5.508 μs，另有 **106.191 μs** 空白。Invoke handler 到目标 actor 的 EXIT→ENTER 中位数 **90.372 μs**。

## 6. M03-B · Proxy Call 至 B Go callback

这一段 **562.655 μs**，为四段中最长。Proxy 侧实测并集 **139.694 μs**，是 `TriggerCall` 进入客户端调用后的区间，含客户端、Future 注册与缓存迁移。B 侧实测并集 **156.998 μs**，包括去重与投递、初始化状态处理、C 参数和返回槽准备。整体空白 **269.370 μs**，跨函数重叠 **17.547 μs**。实际 wire 发送、反序列化和 IPC 尚缺独立指标。

B 的 HandleCallRequest、ProcessCallRequest、FunctionExecutionWrapper 发生在不同 TID。ProcessCallRequest EXIT 到包装器 ENTER 的中位数 **91.572 μs**，覆盖执行池交接和未测原生准备。缺少队列 ready 和 dequeue 边界来确定纯等待。

## 7. M03-C · Go callback 至 P3

四项 Go 参数适配合计 **17.200 μs**。其中 GoArgs **5.887 μs**，GoDataObject **6.258 μs**。POSIX FunctionExecute 与 CallWithRefsHandler 间接调用点合计 Exclusive **6.734 μs**。1,000 次均进入 completion 补丁中的 CallWithRefsHandler。Handler 在初始化时绑定，稳态源码路径没有逐次反射或插件符号查找。Go callback 至 P3 的直接调用链没有新的显式 goroutine 投递，OS 线程离核事件无法单独解释 Go 调度器行为。

## 8. 时延总览

| 区间 | N | Mean μs | P50 μs | P95 μs | P99 μs | Max μs |
|---|---:|---:|---:|---:|---:|---:|
| M02 | 1000 | 117.475 | 96.256 | 196.921 | 301.614 | 975.721 |
| M03-A | 1000 | 472.819 | 441.486 | 691.965 | 1099.986 | 2347.257 |
| Proxy 内部 | 1000 | 412.505 | 377.586 | 578.052 | 1098.630 | 2410.832 |
| M03-B | 1000 | 562.655 | 500.855 | 898.214 | 1856.490 | 2902.866 |
| M03-C | 1000 | 35.901 | 15.159 | 162.950 | 419.542 | 767.030 |
| M03-DISPATCH | 1000 | 1447.979 | 1351.988 | 2072.795 | 3172.875 | 5864.618 |
| M03（P2→P3） | 1000 | 1483.880 | 1380.490 | 2155.583 | 3190.612 | 5881.906 |

| 区间（本轮均值降序） | 历史 Mean μs | 本轮 Mean μs | 最大已测函数 | Mean Exclusive μs | 占比 |
|---|---:|---:|---|---:|---:|
| M03-B | 348.003 | 562.655 | `RequestDispatcher::TriggerCall` 后半程 | 139.694 | 24.83% |
| M03-A | 263.782 | 472.819 | `FSIntfImpl::InvokeAsync` | 65.459 | 13.84% |
| M02 | 81.771 | 117.475 | `TaskSubmitter::SubmitFunction` | 26.279 | 22.37% |
| M03-C | 27.867 | 35.901 | `clibruntime.GoFunctionExecution` | 9.223 | 25.69% |

同一请求逐样本满足 M03-A＋Proxy 内部＋M03-B＝M03-DISPATCH，且 M03-DISPATCH＋M03-C＝M03。全部 1,000 条正式样本通过闭合。

## 9. 瓶颈与可验证的优化点

- **A**。拆 SubmitFunction 与 ScheduleRequest 的交接、资源键构造和锁内队列工作。领取可用实例本身仅占 M02 的 4.17%。
- **Proxy**。拆 InvocationHandler::Invoke 的 actor 查找和投递，以及 TriggerCall 内的选项复制、RecordInvokeMetrics 与客户端发送。需为这些子调用补独立边界后再比较收益。
- **B Runtime**。拆 InvokeAdaptor::CallHandler、ExecutionManager::DoHandle 和 InvokeAdaptor::ParseRequest。保留去重、初始化检查及引用生命周期。
- **B Go**。验证 GoArgs 和 GoDataObject 的描述数组是否可复用，并核对 POSIX hook 是否使用所有已转换的元数据。需保持 Go/C 缓冲生命周期与 completion 语义。

线程切换估算显示，`SubmitFunction`、Proxy 的 `InvocationHandler::Invoke`、发送后的 `TriggerCall` 均以在 CPU 时间为主。`FSIntfImpl::InvokeAsync` 的 65.459 μs 分为在 CPU 34.810 μs、可运行等待 30.650 μs。其他离核没有 futex、锁、条件变量或 syscall 分类证据。空白区间保留，未在用户态函数间分配。**采集完整性通过，预热稳定性和全链路函数归因验收未通过。**

## 10. 对 Pheromone-mini 的启示

核查本机 Pheromone-mini `e598385b316b10ef96d6e0349f2e30fe56873611`。TriggerInit（`api/api.go:46`）可预校验并固化函数查找、不可变调用描述和合法路由候选。热路径只附加请求身份与动态引用。`internal/engine/router.go:179` 已直接调用 TaskPool.TryEnqueue，保持同进程直接交接可避免新增一层消息转换和派发。跨进程仍需身份授权、传输边界、流控和观测。保留 `internal/contract/types.go:89–92` 的原子容量检查、任务描述所有权及引用生命周期。

[阶段统计](analysis/stage-summary.csv) · [函数统计](analysis/function-summary.csv) · [逐样本](analysis/sample-summary.csv) · [函数 Span](analysis/function-spans.csv) · [线程交接](analysis/handoffs.csv) · [验收](run-1/verification.json)

## 附表 · 各阶段已测函数排名

Exclusive 以同批阶段时间为分母，扣除已配对同步子函数。不同线程的重叠单独保留。下表全部为 1,000 样本，未测函数无排名。

### M02

| 函数与源码 | 做什么 | Mean Inclusive μs | Mean Exclusive μs | 占比 | 在 CPU μs | 可运行等待 μs | 其他离核 μs |
|---|---|---:|---:|---:|---:|---:|---:|
| `YR::Libruntime::TaskSubmitter::SubmitFunction` · `src/libruntime/invokeadaptor/task_submitter.cpp:397` | 按资源条件找调度器，锁内将请求放入队列并通知调度线程 | 26.279 | 26.279 | 22.369% | 20.272 | 6.006 | 0.000 |
| `YR::Libruntime::TaskSubmitter::SendInvokeReq` · `src/libruntime/invokeadaptor/task_submitter.cpp:565` | 准备 Invoke 上下文、实例信息及回调 | 23.503 | 23.503 | 20.007% | 13.190 | 10.313 | 0.000 |
| `YR::Libruntime::TaskSubmitter::ScheduleRequest` · `src/libruntime/invokeadaptor/task_submitter.cpp:599` | 从请求队列取出候选，检查取消或降级，并填充实例及路径信息 | 37.643 | 9.238 | 7.863% | 8.718 | 0.519 | 0.000 |
| `YR::Libruntime::InsManager::GetAvailableIns` · `src/libruntime/invokeadaptor/instance_manager.cpp:194` | 锁内领取处于可用状态的实例并更新未完成计数 | 4.902 | 4.902 | 4.173% | 4.532 | 0.370 | 0.000 |

### M03-A

| 函数与源码 | 做什么 | Mean Inclusive μs | Mean Exclusive μs | 占比 | 在 CPU μs | 可运行等待 μs | 其他离核 μs |
|---|---|---:|---:|---:|---:|---:|---:|
| `YR::Libruntime::FSIntfImpl::InvokeAsync` · `src/libruntime/fsclient/fs_intf_impl.cpp:444` | 构建追踪和 WiredRequest，登记请求并提交消息 | 65.459 | 65.459 | 13.844% | 34.810 | 30.650 | 0.000 |
| `YR::Libruntime::FSClient::InvokeAsync` · `src/libruntime/fsclient/fs_client.cpp:87` | 转发至 Function System 接口实现 | 72.890 | 7.430 | 1.572% | 6.261 | 1.170 | 0.000 |
| `YR::Libruntime::TaskSubmitter::SendInvokeReq` · `src/libruntime/invokeadaptor/task_submitter.cpp:565` | 准备 Invoke 上下文、实例信息及回调 | 78.940 | 6.051 | 1.280% | 4.714 | 1.336 | 0.000 |

### Proxy

| 函数与源码 | 做什么 | Mean Inclusive μs | Mean Exclusive μs | 占比 | 在 CPU μs | 可运行等待 μs | 其他离核 μs |
|---|---|---:|---:|---:|---:|---:|---:|
| `functionsystem::InvocationHandler::Invoke` · `functionsystem/src/function_proxy/busproxy/invocation_handler/invocation_handler.cpp:61` | 读取 Invoke，转换消息、查询目标 actor 并投递 | 174.328 | 166.660 | 40.402% | 126.618 | 39.965 | 0.077 |
| `functionsystem::busproxy::InstanceProxy::Call` · `functionsystem/src/function_proxy/busproxy/instance_proxy/instance_proxy.cpp:54` | 在目标 actor 上选择本地派发路径并调用 dispatcher | 137.494 | 85.575 | 20.745% | 72.017 | 12.773 | 0.785 |
| `functionsystem::busproxy::RequestDispatcher::TriggerCall` · `functionsystem/src/function_proxy/busproxy/instance_proxy/request_dispatcher.cpp:138` | 查缓存并准备本地发送，随后调用客户端和登记结果回调 | 51.919 | 51.919 | 12.586% | 43.880 | 7.957 | 0.081 |
| `functionsystem::InvokeRequestToCallRequest` · `functionsystem/src/function_proxy/busproxy/invocation_handler/invocation_handler.cpp:34` | 从 Invoke 构造 Call，移动参数和返回 ID 并复制选项 | 7.669 | 7.669 | 1.859% | 6.703 | 0.966 | 0.000 |

### M03-B

| 函数与源码 | 做什么 | Mean Inclusive μs | Mean Exclusive μs | 占比 | 在 CPU μs | 可运行等待 μs | 其他离核 μs |
|---|---|---:|---:|---:|---:|---:|---:|
| `functionsystem::busproxy::RequestDispatcher::TriggerCall` · `functionsystem/src/function_proxy/busproxy/instance_proxy/request_dispatcher.cpp:138` | 查缓存并准备本地发送，随后调用客户端和登记结果回调 | 139.694 | 139.694 | 24.828% | 113.850 | 25.743 | 0.101 |
| `YR::Libruntime::FSIntf::ProcessCallRequest` · `src/libruntime/fsclient/fs_intf.cpp:145` | 检查已初始化状态，确认接收并调用执行适配器 | 95.404 | 95.404 | 16.956% | 52.328 | 39.829 | 3.247 |
| `YR::Libruntime::FSIntf::HandleCallRequest` · `src/libruntime/fsclient/fs_intf.cpp:131` | 按请求 ID 检查重复，再投递到 B 接收工作线程 | 51.644 | 51.644 | 9.179% | 13.640 | 38.004 | 0.000 |
| `FunctionExecutionWrapper` · `api/go/libruntime/cpplibruntime/cpplibruntime.cpp:375` | 构造 C 参数和返回槽，调用 Go trampoline | 24.480 | 24.480 | 4.351% | 14.840 | 8.076 | 1.564 |

### M03-C

| 函数与源码 | 做什么 | Mean Inclusive μs | Mean Exclusive μs | 占比 | 在 CPU μs | 可运行等待 μs | 其他离核 μs |
|---|---|---:|---:|---:|---:|---:|---:|
| `yuanrong.org/kernel/runtime/libruntime/clibruntime.GoFunctionExecution` · `api/go/libruntime/clibruntime/clibruntime.go:2581` | 执行 C 到 Go 对象适配并调用 POSIX hook | 35.901 | 9.223 | 25.690% | 4.736 | 3.562 | 0.925 |
| `yuanrong.org/kernel/runtime/libruntime/clibruntime.GoDataObject` · `api/go/libruntime/clibruntime/clibruntime.go:2540` | 创建返回对象描述，转换对象 ID 并保留 native 指针 | 6.258 | 6.258 | 17.431% | 2.814 | 2.930 | 0.514 |
| `yuanrong.org/kernel/runtime/libruntime/clibruntime.GoArgs` · `api/go/libruntime/clibruntime/clibruntime.go:2528` | 为 C 入参创建 Go Arg 切片，借用字节指针 | 5.887 | 5.887 | 16.397% | 2.371 | 2.384 | 1.132 |
| `(*posixHandlers).CallWithRefsHandler (indirect callsite)` · `api/go/posixsdk/posixhandler.go:237` | 间接调用预绑定的 CallWithRefsHandler | 7.936 | 5.192 | 14.463% | 4.143 | 0.897 | 0.152 |
| `yuanrong.org/kernel/runtime/libruntime/clibruntime.GoFunctionMeta` · `api/go/libruntime/clibruntime/clibruntime.go:2506` | 把 C 元数据字段转成 Go 字符串和结构 | 4.268 | 4.268 | 11.889% | 1.662 | 1.547 | 1.060 |
| `yuanrong.org/kernel/runtime/worker.BusinessBCompat` · `function-a-to-b/v2.5/worker/business.go:160` | 进入业务函数并取得原有 P3 时钟 | 2.744 | 2.744 | 7.643% | 1.747 | 0.624 | 0.373 |
| `yuanrong.org/kernel/runtime/posixsdk.(*posixHandlers).FunctionExecute` · `api/go/posixsdk/posixhandler.go:228` | 按 InvokeType 进入已注册的业务 Handler | 9.478 | 1.542 | 4.294% | 0.933 | 0.287 | 0.322 |
| `yuanrong.org/kernel/runtime/libruntime/clibruntime.GoInvokeType` · `api/go/libruntime/clibruntime/clibruntime.go:2523` | 把原生调用类型转换为 Go 枚举 | 0.787 | 0.787 | 2.193% | 0.484 | 0.304 | 0.000 |
