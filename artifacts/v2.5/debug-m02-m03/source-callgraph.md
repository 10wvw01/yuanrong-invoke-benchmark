# M02、M03 源码与实机调用链

Runtime/Go 源码 `openeuler-mirror/yuanrong@eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`。Proxy 源码 `openeuler-mirror/yuanrong-functionsystem@ed739c0ed23fd9135bfa7ea2c0176e523065a965`（两个仓库均为 0.10.0 标签）。图中 C++「配对」表示 uprobe/uretprobe 实测，Go「配对」表示入口/退出或调用点 mmap 记录。标「源码」的节点已检查源码，独立函数时长没有证据。固定 PID 见 [process-identities.json](run-1/process-identities.json)，每个配对的完整文件和行号见 [probe-inventory.tsv](run-1/probe-inventory.tsv) 和 [callgraph.json](analysis/callgraph.json)。

```mermaid
flowchart TB
  subgraph A["A · PID 8298"]
    P1["C++ YR::Libruntime::TaskSubmitter::SubmitFunction<br/>src/libruntime/invokeadaptor/task_submitter.cpp:397 · P1 · 配对"]
    WR["C++ YR::Libruntime::TaskSchedulerWrapper::Notify<br/>src/libruntime/invokeadaptor/task_scheduler.cpp:94 · 源码"]
    SC["C++ YR::Libruntime::TaskSubmitter::ScheduleRequest<br/>src/libruntime/invokeadaptor/task_submitter.cpp:599 · 配对"]
    GET["C++ YR::Libruntime::InsManager::GetAvailableIns<br/>src/libruntime/invokeadaptor/instance_manager.cpp:194 · 配对"]
    SI["C++ YR::Libruntime::TaskSubmitter::SendInvokeReq<br/>src/libruntime/invokeadaptor/task_submitter.cpp:565 · 配对"]
    P2["C++ SendInvokeReq → FSClient::InvokeAsync<br/>task_submitter.cpp:584 · P2 · 指令探针"]
    FS["C++ YR::Libruntime::FSClient::InvokeAsync<br/>src/libruntime/fsclient/fs_client.cpp:87 · 配对"]
    IF["C++ YR::Libruntime::FSIntfImpl::InvokeAsync<br/>src/libruntime/fsclient/fs_intf_impl.cpp:444 · 配对"]
    WRITE["C++ YR::Libruntime::FSIntfImpl::TryDirectWrite<br/>src/libruntime/fsclient/fs_intf_impl.cpp:1303 · 源码"]
    P1 --> WR
    WR -. A 内异步调度 .-> SC
    SC --> GET
    SC --> SI --> P2 --> FS --> IF --> WRITE
  end
  subgraph P["Function Proxy · PID 7950"]
    I["C++ functionsystem::InvocationHandler::Invoke<br/>busproxy/invocation_handler/invocation_handler.cpp:61 · Proxy 收到 Invoke · 配对"]
    CC["C++ functionsystem::InvokeRequestToCallRequest<br/>busproxy/invocation_handler/invocation_handler.cpp:34 · 配对"]
    W["C++ functionsystem::busproxy::InstanceProxyWrapper::Call<br/>busproxy/instance_proxy/instance_proxy.cpp:761 · 源码"]
    AC["C++ functionsystem::busproxy::InstanceProxy::Call<br/>busproxy/instance_proxy/instance_proxy.cpp:54 · 配对"]
    DC["C++ functionsystem::busproxy::RequestDispatcher::Call<br/>busproxy/instance_proxy/request_dispatcher.cpp:73 · 源码"]
    TR["C++ functionsystem::busproxy::RequestDispatcher::TriggerCall<br/>busproxy/instance_proxy/request_dispatcher.cpp:138 · 配对"]
    PS["C++ TriggerCall → dataInterfaceClient_->Call<br/>busproxy/instance_proxy/request_dispatcher.cpp:175 · Proxy 发出 Call · 指令探针"]
    BC["C++ functionsystem::BaseClient::Call<br/>common/posix_client/base_client.cpp:131 · 源码"]
    I --> CC
    I --> W
    W -. Proxy actor 异步投递 .-> AC
    AC --> DC --> TR --> PS --> BC
  end
  subgraph B["B · PID 8403"]
    RE["C++ YR::Libruntime::FSIntfImpl::RecvCallRequest<br/>src/libruntime/fsclient/fs_intf_impl.cpp:945 · 源码"]
    HC["C++ YR::Libruntime::FSIntf::HandleCallRequest<br/>src/libruntime/fsclient/fs_intf.cpp:131 · 配对"]
    PC["C++ YR::Libruntime::FSIntf::ProcessCallRequest<br/>src/libruntime/fsclient/fs_intf.cpp:145 · 配对"]
    HA["C++ YR::Libruntime::InvokeAdaptor::CallHandler<br/>src/libruntime/invokeadaptor/invoke_adaptor.cpp:356 · 源码"]
    GE["C++ YR::Libruntime::GeneralExecutionManager::Handle / ExecutionManager::DoHandle<br/>src/libruntime/invokeadaptor/general_execution_manager.cpp:21 / execution_manager.cpp:41 · 源码"]
    GP["C++ FuncExecSubmitHook → Go clibruntime.GoFunctionExecutionPoolSubmit<br/>cpplibruntime.cpp:460 / clibruntime.go:2666 · 源码"]
    CE["C++ CFunctionExecution<br/>api/go/libruntime/cpplibruntime/cpplibruntime.cpp:1656 · 源码"]
    IC["C++ YR::Libruntime::InvokeAdaptor::Call / ParseRequest<br/>src/libruntime/invokeadaptor/invoke_adaptor.cpp:720 / :691 · 源码"]
    FW["C++ FunctionExecutionWrapper<br/>api/go/libruntime/cpplibruntime/cpplibruntime.cpp:375 · 配对"]
    PLT["ELF GoFunctionExecution@plt → cgo 生成 trampoline<br/>cpplibruntime.cpp:410 · 指令探针"]
    CB["Go clibruntime.GoFunctionExecution<br/>api/go/libruntime/clibruntime/clibruntime.go:2581 · 源码首标记 · 配对"]
    META["Go clibruntime.GoFunctionMeta<br/>clibruntime.go:2506 · 配对"]
    TY["Go clibruntime.GoInvokeType<br/>clibruntime.go:2523 · 内联调用点配对"]
    AR["Go clibruntime.GoArgs<br/>clibruntime.go:2528 · 调用点配对"]
    RET["Go clibruntime.GoDataObject<br/>clibruntime.go:2540 · 配对"]
    POS["Go posixsdk.(*posixHandlers).FunctionExecute<br/>api/go/posixsdk/posixhandler.go:228 · 配对"]
    CR["Go (*posixHandlers).CallWithRefsHandler<br/>posixhandler.go:237 加 completion 补丁 · 间接调用点配对"]
    P3["Go worker.BusinessBCompat<br/>function-a-to-b/v2.5/worker/business.go:160 · 配对 · P3 在 :166"]
    RE --> HC
    HC -. callReceiver 队列 .-> PC
    PC --> HA --> GE --> GP
    GP -. Go 工作池交接 .-> CE
    CE --> IC --> FW --> PLT --> CB
    CB --> META
    CB --> TY
    CB --> AR
    CB --> RET
    CB --> POS --> CR --> P3
  end
  WRITE -. A 到 Proxy · Invoke stream，传输/解码未拆分 .-> I
  BC -. Proxy 到 B · Call stream，传输/解码未拆分 .-> RE
```

Proxy 路径的相对目录基于 `functionsystem/src/function_proxy/`。Go 动态符号使用完整包前缀 `yuanrong.org/kernel/runtime/`。B 的 callback 先适配元数据、调用类型、参数和返回对象，再执行 POSIX hook。绑定 `CallWithRefsHandler` 的插件符号在初始化阶段加载（`posixhandler.go:91–135` 及 completion 补丁）。按调用采到的是静态 POSIX hook 和该函数字段的间接调用。GoArgs 为 C 字节构建借用切片，不在回调里 GET 10 KiB 或重建嵌套引用树。B 的业务 GET 在 P3 后。

P1 的 FDE 起点为 `0x72d880`，`InvokeAdaptor::SubmitFunction` 的 `0x6ed3a9` 调用指向该入口。P2 的 `0x72e4b6` 是 `TaskSubmitter::SendInvokeReq` 内到 `FSClient::InvokeAsync` 的 CALL 指令，FDE 起点 `0x72e260`。它位于消息提交之前。历史 G3 的 `0x1b65d0` 反汇编跳向动态符号 `GoFunctionExecution`，本轮以 Go 函数体首标记为主边界，保留 PLT 探针辅助区分 CGO 进入时间。

Proxy 收到 Invoke 的边界使用 `InvocationHandler::Invoke` FDE 入口 `0x668c70`，该函数体包含历史日志字符串引用 `0x669663`，Request ID 在同一调用内通过 `0x66960c` 提取。Proxy 发出 Call 使用 `TriggerCall` 内部真实客户端调用指令 `0x654b58`（源码 175 行）。历史 170 行日志之后仍有统计记录、时间表和调用选项处理。175 行位于客户端内部写出之前。Proxy 与 Runtime 的可执行 ELF 段均满足 VMA 等于文件偏移。原始 `.sym` 文件未随 wheel 提供，已打点 C++ 函数用精确 ELF 指纹、FDE、指令引用与源码交叉识别。底层收发、protobuf 传输编解码以及未定址的子调用没有独立动态时长。详见 [ELF 与反汇编](run-1/evidence/native-elf.txt)。
