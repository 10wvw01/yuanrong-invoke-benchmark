# 0.10.0 关键路径证据

## 官方术语

Driver 发起调用，Worker 是执行函数的进程，Runtime 是进程内函数运行环境。Function System 管理实例和调度，Data System 提供 Object 管理与共享。ObjectRef 带 Future 语义，跨 Worker 的对象由分布式引用计数管理。SDK FunctionProxy 提供 Python invoke 入口，Function Proxy 是独立函数系统服务。LiteBus Actor 用于组件内部交接。业务 A、B 是独立的无状态函数。
[词汇表](https://docs.openyuanrong.org/zh-cn/latest/reference/glossary.html) · [无状态函数开发指南](https://docs.openyuanrong.org/zh-cn/latest/multi_language_function_programming_interface/development_guide/stateless_function/index.html)

## 源码和入口

| 模块 | 源码及符号 | 核验口径 |
|---|---|---|
| A 请求与实例池 | `src/libruntime/invokeadaptor/task_submitter.cpp`, `TaskSubmitter::SubmitFunction`, `SendInvokeReq` | P1 入口、P2 位于实际 `call FSClient::InvokeAsync` 指令。两个探针直接提取 InvokeSpec 的 Request ID。 |
| Runtime 实例创建 | `normal_ins_manager.cpp`, `NormalInsManager::HandleSuccessCreateNotify`; `fs_client.cpp`, `FSClient::CreateAsync` | 创建与业务的请求 ID 不同。使用 Agent/Proxy 中相同的 Create ID 和 B Instance ID，SDK 日志核对 B Runtime ID。 |
| Local Scheduler | `function_proxy/local_scheduler/instance_control/instance_ctrl_actor.cpp`, `DeployInstance`, `SendInitRuntime`, `SyncCreateResult`; `common/scheduler_framework/framework/framework_impl.cpp`, `SelectFeasible` | 进程内 Actor 执行资源选择，并由本地 `FunctionAgentMgrActor::DeployInstance` 发给 Agent。源码中的 `RetryForwardSchedule` 由本地资源不足或亲和性失败分支进入。本批次本地成功。 |
| Domain Scheduler / Master | `domain_scheduler/*`, `domain_sched_srv_actor.cpp`; `function_master/global_scheduler/global_sched_driver.cpp` | 内嵌 Domain Scheduler 记录回收的 `TryCancelSchedule`。Master 记录 Job Kill。分开考察计时区间和回收期。 |
| Agent | `agent_service_actor.cpp`, `DeployInstance`, `StartRuntime`, `StartInstanceResponse` | 同一部署请求/实例的 Agent 接收、准备、转交 Runtime Manager、接收响应。 |
| Runtime Manager | `runtime_manager.cpp`, `StartInstance`, `CheckHealthForRuntime`; `runtime_executor.cpp`, `StartInstanceWithoutPrestart`, `StartRuntime` | Agent 同进程内的 Manager 与 Executor。可从日志里的 PID、TID、Runtime ID 复核。启动响应之后，Worker 继续导入和初始化。 |
| Function Proxy | `busproxy/invocation_handler/invocation_handler.cpp`, `Invoke`, `CallResultAdapter`; `instance_proxy.cpp`, `Call`; `request_dispatcher.cpp`, `TriggerCall`, `OnCall`, `CallResult` | Invoke 被映射为业务 Call。日志的 Actor 目标、同 Request ID 和 TID 变化证实交接。路由查找包含在阶段观测跨度，队列边界未单独捕获。 |
| B 接收 | `fs_intf_impl.cpp`, `invoke_adaptor.cpp`, `execution_manager.cpp`, `general_execution_manager.cpp` | 收到业务 Call 后命中 inline 入口；对照排队和自定义分支，核验 B TID 与接收 TID 一致。 |
| Data System | `datasystem_object_store.cpp`, `DSCacheObjectStore::CreateBuffer`; `fnruntime.pyx`, `write2buffer`; `worker_oc_service_global_reference_impl.cpp`, `GIncreaseRef`, `GDecreaseRef` | ref1/ref2/completion 按 Object ID 关联客户端。Data Worker 针对同对象有全局引用计数证据，服务端 Create/GET/Seal 的成对控制消息未独立采样。 |
| completion | `invoke_adaptor.cpp`, `InvokeAdaptor::Call`; `fnruntime.pyx`, `AllocReturnObject` 与 `write2buffer`; `task_submitter.cpp`, `HandleSuccessInvokeNotify`; `waiting_object_manager.cpp` | completion 的 Data System 写读均命中同一 ID，并验证同线程边界。源码的 smallobjects 判定结合实际 completion 落库与预检分支探针。 |

`environment/probe-boundaries.txt` 固化 ELF 映射、机器指令与 stripped 服务的 `nm` 结果。`native-symbols.json` 给出挂载点附近的 ELF 函数符号。每个 Worker 的实际映射和进程隔离证据在作业 `identity.json`；服务日志和结构化事件在各轮。源码镜像只用于解释，已加载 ELF 由 Build ID 和 SHA-256 核查。
