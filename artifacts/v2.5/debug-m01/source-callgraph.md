# M01 的源码调用链

上游版本为 `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`。Go SDK 行号采用该提交的原始行号，PoC 行号采用采集提交 `63a3c6c`。下图的「实测」表示在 992 个完整热样本中观察到调用边界或配对事件。「源码」表示能从此提交确认调用位置，独立动态时延未知。C/C++ 路径省略公共目录 `src/libruntime/`，C ABI 路径省略 `api/go/libruntime/cpplibruntime/`。

```mermaid
flowchart TD
    T0["Go PoC · poc.Invoke · poc/call.go:92–97<br/>T0 CLOCK_MONOTONIC_RAW · 源码+实测"]
    SDK["Go SDK · libruntimesdkimpl.(*libruntimeSDKImpl).InvokeByFunctionName<br/>api/go/libruntime/libruntimesdkimpl/libruntimesdkimpl.go:51 · 源码+实测"]
    INV["Go SDK · clibruntime.InvokeByFunctionName<br/>api/go/libruntime/clibruntime/clibruntime.go:912 · 源码+实测"]
    GM["Go · clibruntime.cFunctionMeta<br/>clibruntime.go:1905 · 源码+实测"]
    GA["Go · clibruntime.cArgs<br/>clibruntime.go:1940 · 源码+实测"]
    GO["Go · clibruntime.cInvokeOptions<br/>clibruntime.go:2028 · 源码+实测"]
    CG["Go/CGO · clibruntime._Cfunc_CInvokeByFunctionName<br/>clibruntime.go:924（调用点）· 源码+实测"]
    CA["C ABI · CInvokeByFunctionName<br/>cpplibruntime.cpp:848 · 源码+实测"]
    CM["C++ · BuildFunctionMeta · cpplibruntime.cpp:561 · 源码+实测"]
    AA["C++ · BuildInvokeArgs · cpplibruntime.cpp:583 · 源码+实测"]
    CO["C++ · BuildInvokeOptions · cpplibruntime.cpp:702 · 源码+实测"]
    GR["C++ · getLibRuntime · cpplibruntime.cpp:75 · 源码"]
    RM["C++ · YR::Libruntime::LibruntimeManager::GetLibRuntime<br/>libruntime_manager.cpp:432 · 源码"]
    LR["C++ · YR::Libruntime::Libruntime::InvokeByFunctionName<br/>libruntime.cpp:637 · 源码+实测"]
    GID["C++ · YR::utility::IDGenerator::GenRequestId<br/>src/utility/id_generator.cpp:56· 源码"]
    RET["C++ · YR::Libruntime::Libruntime::GenerateReturnObjectIds<br/>libruntime.cpp:383 · 源码"]
    SPEC["C++ · YR::Libruntime::InvokeSpec::InvokeSpec · invoke_spec.cpp:44 · 源码"]
    CK["C++ · YR::Libruntime::Libruntime::CheckSpec<br/>libruntime.cpp:184 · 源码+实测"]
    PP["C++ · YR::Libruntime::Libruntime::PreProcessArgs<br/>libruntime.cpp:315 · 源码+实测"]
    INC["C++ · YR::Libruntime::MemoryStore::IncreaseObjRef<br/>objectstore/memory_store.cpp:536 · 源码+实测"]
    BIND["C++ · YR::Libruntime::MemoryStore::BindObjRefInReq<br/>objectstore/memory_store.cpp:627 · 源码"]
    MR["C++ · YR::Libruntime::MemoryStore::AddReturnObject(vector)<br/>objectstore/memory_store.cpp:1099 · 源码+实测"]
    PUSH["C++ · YR::Libruntime::InvokeAdaptor::PushInvokeSpec<br/>invokeadaptor/invoke_adaptor.cpp:1931 · 源码+实测"]
    RES["C++ · YR::Libruntime::DependencyResolver::ResolveDependencies<br/>dependency_resolver.cpp:21 · 源码+实测"]
    RC["C++ · YR::Libruntime::MemoryStore::AddReadyCallback<br/>objectstore/memory_store.cpp:949 · 源码+实测"]
    DR["C++ · YR::Libruntime::DependencyResolver::ResolveDependencies::{ready callback}::operator()<br/>dependency_resolver.cpp:52 · 源码"]
    RD["C++ · YR::Libruntime::Libruntime::InvokeByFunctionName::{dependency callback}::operator()<br/>libruntime.cpp:701 · 源码+实测"]
    EN["C++ · YR::utility::ThreadPool::Handle · src/utility/thread_pool.cpp:83 · 源码+实测"]
    WK["C++ · YR::utility::ThreadPool::Work · src/utility/thread_pool.cpp:98 · 源码"]
    DI["C++ · YR::Libruntime::Libruntime::InvokeByFunctionName::{dispatch callback}::operator()<br/>libruntime.cpp:680（业务体）、703（派发闭包）· 源码+实测"]
    PUT["C++ · YR::Libruntime::Libruntime::PutRefArgToDs<br/>libruntime.cpp:454 · 源码+实测"]
    AP["C++ · YR::Libruntime::MemoryStore::AlsoPutToDS(unordered_set)<br/>objectstore/memory_store.cpp:514 · 源码+实测"]
    DP["C++ · YR::Libruntime::MemoryStore::DoPutToDS<br/>objectstore/memory_store.cpp:455 · 源码+实测"]
    BR["C++ · YR::Libruntime::InvokeSpec::BuildInstanceInvokeRequest<br/>invoke_spec.cpp:366 · 源码+实测"]
    PB["C++ · YR::Libruntime::InvokeSpec::BuildRequestPbArgs<br/>invoke_spec.h:142 · 源码"]
    PBM["C++ · YR::Libruntime::InvokeSpec::BuildInvokeMetaData<br/>invoke_spec.cpp:480 · 源码"]
    IA["C++ · YR::Libruntime::InvokeAdaptor::SubmitFunction<br/>invokeadaptor/invoke_adaptor.cpp:1332 · 源码+实测"]
    P1["C++ · YR::Libruntime::TaskSubmitter::SubmitFunction<br/>invokeadaptor/task_submitter.cpp:397 · P1 源码+实测"]
    T0 -->|Go 接口方法| SDK -->|直接调用| INV
    INV -->|依次调用 1| GM
    INV -->|依次调用 2| GA
    INV -->|依次调用 3| GO
    INV -->|CGO 调用点| CG -->|runtime.cgocall 和 C trampoline| CA
    CA -->|依次调用 1| CM
    CA -->|依次调用 2| AA
    CA -->|依次调用 3| CO
    CA -->|运行时查找| GR -->|锁内查表| RM
    CA -->|虚表调用| LR
    LR -->|生成请求 ID| GID
    LR -->|生成返回对象 ID| RET
    LR -->|make_shared| SPEC
    LR -->|校验| CK
    LR -->|参数预处理| PP
    PP -->|收集 nested IDs，增加引用| INC
    PP -->|绑定 requestId 与引用| BIND
    LR -->|保存返回对象| MR
    LR -->|登记 InvokeSpec| PUSH
    LR -->|解析依赖| RES -->|注册 ref1 ready 回调| RC -->|已就绪回调| DR -->|onComplete| RD
    RD -->|直接调用| EN
    EN -. 队列投递和条件变量通知 .-> WK
    WK -->|取队列后执行闭包| DI
    DI -->|确认引用可交给 DS| PUT -->|遍历 nested IDs| AP -->|逐 ID 调用| DP
    DI -->|构建 protobuf 请求| BR -->|模板调用| PB -->|ActorApi 元数据| PBM
    DI -->|直接调用| IA -->|普通无状态分支| P1
```

`poc.Invoke` 在 T0 前创建 Go 元数据、参数、选项和环境 JSON。A 是 POSIX handler，给 B 提交的 `api.FunctionMeta.Api` 字段取零值 `ActorApi`（`api/go/libruntime/api/types.go:81`），因此 `BuildRequestPbArgs` 生成元数据参数，`BuildInvokeMetaData` 在 `invoke_spec.cpp:509` 调用 `SerializeAsString`。此处序列化的是 protobuf。采集范围内的 JSON 编解码尚无证据。A 用 `api.Value` 传入 ref1 字节和同一 ID 的 `NestedObjectIDs`。10 KiB payload 已在 T0 前存入 DataSystem。

| 子路径 | 源码核查 |
|---|---|
| Go 字符串、参数、选项 | `clibruntime.go:1905,1940,1977,2028,2278,2336,2383`。函数元数据含 7 次 `C.CString`，包括空字符串字段。参数数组、nested ID 指针数组和 C 字符串发生分配。参数主体 `ByteSliceToCBinaryDataNoCopy` 传 Go 字节指针。选项构建委托环境的键值 C 副本。 |
| C ABI 转换 | `cpplibruntime.cpp:561,583,702`。生成 C++ 字符串、选项 map、参数 vector 和 `DataObject`。`BuildInvokeArgs` 的 `MemoryCopy` 复制 ref1 字符串字节，再独立插入 nested ID 集合。 |
| 原生构建 | `libruntime.cpp:641–667` 生成 request/return IDs、选择 ring、创建并校验 `InvokeSpec`。`CheckSpec` 读选项和资源字段。原生查表可见于 `LibruntimeManager::GetLibRuntime`。功能别名判断在 `invoke_adaptor.cpp:1334`，本次目标是固定 `default/.../$latest`。 |
| 引用与依赖 | `PreProcessArgs` 建索引、整理嵌套引用、执行本地引用更新及 request 绑定。`IncreaseObjectsInDs` 在没有待全局增引用对象时提前返回（`memory_store.cpp:595–608`）。`AddReadyCallback` 对已就绪对象内联触发回调。派发线程仍会通过 `DoPutToDS` 检查 `storeInDataSystem` 并在已有对象时返回。探针到达这些函数，未直接量化分支级 DS 调用。 |
| 排队与锁 | `ThreadPool::Handle` 获取队列锁，`emplace` 并 `notify_one`。`Work` 在条件变量等待后取任务。源码还存在 runtime、引用和依赖状态表锁。持锁和锁竞争是不同事件，本次只有调度/futex 证据。 |
| IPC 与其他分支 | `Libruntime::InvokeByFunctionName` 的非集群引用增加、超大入参转存和首次 DS 物化均有条件。源码不能证明每个分支本次执行，采集也未覆盖每种系统调用。正式请求的发送路径在 P1 后，`TaskSubmitter::SendInvokeReq` 的 P2 单独核验。 |

## P1 核验

已加载的 ELF 首个可执行 LOAD 的 VMA 和文件偏移均为零。库包含导出符号和 `.eh_frame`，隐藏 C++ 函数的原始符号表及对应 `.sym` 文件不可用。以下证据共同识别 P1。

- `.eh_frame` 的 FDE 从 `0x72d880` 开始，入口位于指纹锁定的 RX LOAD。
- `InvokeAdaptor::SubmitFunction` 普通分支在 `0x6ed3a9` 直接调用该入口，与源码 `invoke_adaptor.cpp:1356` 一致。
- 该函数内指令 `0x72db90` 引用 `0x17af738` 的独特日志字面量，与 `task_submitter.cpp:399` 匹配。
- A mmap 的 RX 起址为 `0x76e370600000`，对应 P1 地址 `0x76e370d2d880`。P1/P2 取出的 Request ID 与 Worker A 返回的 B completion 前缀相同。
- P2 `0x72e4b6` 是随后发送路径的指令，FDE 从 `0x72e260` 开始。其配对仅用于验证 P1→P2→P3→P4→T1 的顺序。

库的 SHA256 为 `2621b0c6444c966f9a93210f0270e7ad06cdf6f559dbbfd5848cdc0d21c18bed`，ELF Build ID 为 `f33b92ccaf063c1529d25025c0b7003735801a27`。反汇编与地址证据见 [native-elf.txt](run-1/evidence/native-elf.txt)，实际加载映射见 [runtime-mappings.txt](run-1/evidence/runtime-mappings.txt)。

## 误设探针的更正

采集时 `get_rt` 错标 `0x403e20`。反汇编显示该入口执行 `strlen`、短字符串存储与 `memcpy`，对应从 C 字符串构造 C++ 字符串的辅助函数。转换函数中的多个独立调用和 `uretprobe` 返回地址也支持这一判断。真正的 `getLibRuntime` 在 `0x415930`，由 `CInvokeByFunctionName` 的 `0x43285c` 调用并引用 `GetLibRuntime empty`。离线归因排除了误标事件，后续采集清单移除了该探针。原始事件仍保留，测量扰动仍计入本轮限制。
