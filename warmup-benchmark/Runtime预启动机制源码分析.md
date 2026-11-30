# Python 3.11 Runtime 预启动机制

当前元戎 0.10.0 裸机 wheel 组合支持通过 Function Agent 配置发起 Python 3.11 Runtime 预启动。独立会话跑到了进程创建和进程池登记的代码路径，三个候选先后退出。该组合未形成可领取、可执行调用的 Python Runtime 预热能力。

## 配置及启动链路

FunctionSystem tag `0.10.0` 对应 `ed739c0ed23fd9135bfa7ea2c0176e523065a965`。定位路径均相对于源码根目录。 [FunctionSystem 源码](https://atomgit.com/openeuler/yuanrong-functionsystem)

| 源码 | 行号 | 行为 |
|---|---:|---|
| `functionsystem/src/runtime_manager/config/flags.cpp` | 112 | `runtime_prestart_config` 是 JSON 字符串，默认 `{}`。 |
| `functionsystem/src/runtime_manager/executor/executor.cpp` | 311 | 对各语言项读取 `prestartCount`，整数范围限定在 0–100，异步初始化进程池。 |
| `functionsystem/src/runtime_manager/executor/runtime_executor.cpp` | 2080、2128 | 裸机执行器按语言创建进程。Python 的解释器按语言名查找，独立会话实际找到虚拟环境里的 `python3.11`。 |
| 同上 | 2159 | 设置 `IS_PRESTART=1` 等启动环境，创建带 stdin 管道的进程，先发出 `{}\n` 作为 TLS 配置帧，随后登记进程并监视退出。 |
| 同上 | 500、2242 | 创建实例时按语言领取候选，检查其进程退出 Promise、摘除已选项，然后发送实例级环境。无候选时走 `StartInstanceWithoutPrestart`。 |

wheel CLI 可用 `yr start -s` 设置 `function_agent.args.runtime_prestart_config`，其 TOML 值为字符串，传到独立 Agent 的实参为 `--runtime_prestart_config={"python3.11":{"prestartCount":1}}`。主实验部署的 Agent argv 中没有该参数，且启动区间没有子 Runtime。隔离验证在同一宿主机用另一会话和独立的 Agent 运行。 [部署证据](evidence/runtime-events.log)

## stdin 晚绑定协议与 wheel 入口

`StartRuntimeByRuntimeID` 通过 `litebus::Exec::CreateExec` 建立 stdin 管道。`StartPrestartRuntimeByRuntimeID` 创建进程后先写单行 TLS JSON，当前路径的内容是空对象。创建实例时 Runtime Manager 用已领到的 Runtime ID 生成且合并实例环境，通过同一管道写第二行 JSON 并加换行，长度上限为 102400 字节。该协议需要 Runtime 消费两帧，并在实例参数生效后以绑定的身份初始化服务。第二帧写入成功会更新 Runtime ID 到 PID 的映射并记录 `start instance success, instanceID(...) runtimeID(...) PID(...)`。

裸机 wheel 由 `executor.h` 的 `GetInstallationType` 通过二进制安装路径识别，Agent 实测输出 `RuntimeManager installation type: WHEEL`。`GetPythonBuildArgsForPrestart` 选择 `runtime_dir/../../main/yr_runtime_main.py`，传入 `--rt_server_address`、`--deploy_dir /dcache`、`--runtime_id` 和 `--log_level`。按需路径也选择这个入口。 [Agent 启动实参](evidence/runtime-events.log)

元戎 tag `0.10.0` 对应 `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`。已安装的 `yr/main/yr_runtime_main.py` 与该 tag 下 `api/python/yr/main/yr_runtime_main.py` 逐字节一致。该入口没有参数解析和 stdin 读取，直接读取环境及可选的 `YR_ENV_FILE`，再执行 `init(configure())`。该环境文件是 `KEY=VALUE` 文本，由 `api/python/yr/common/utils.py` 读取，属于独立的环境加载路径。元戎源码的 `src/dto/config.h` 声明了整数 `IS_PRESTART`；声明本身不提供读取两帧的入口流程。 [元戎源码](https://atomgit.com/openeuler/yuanrong)

直接运行同一入口时，使用 `IS_PRESTART=1` 并保留 stdin 打开，只发送第一帧。进程未等待实例环境，进入 SDK 初始化，因 `DATASYSTEM_ADDR` 为 `None` 在地址校验处抛出 `TypeError`，随后以退出码 1 结束。隔离会话的 Agent 同样观察到三个预启动子进程以退出码 1 结束。轮转后的 Agent 日志只记录子进程退出状态，入口检查的异常栈来自单独复核。 [运行证据](evidence/runtime-events.log)

## 可领取与成功绑定的证据

`prestart instance success` 在子进程创建和第一帧写入之后、放入队列前打印。它证明进程和管道已创建。退出监控检查存活状态，源码没有在此处等待解释器消费第一帧的应用层确认。Agent 或集群健康也只能确认组件本身健康。

有效 E02 应在 A 前观察尚未绑定实例的候选 Runtime ID、PID 和进程启动时间，确认候选已处于可领取状态。领取后，要核对预启动日志与实例绑定日志中的 Runtime ID、PID 和启动时间，确认同一进程注册对应 Instance ID 并执行 A。E05 应止于确认可领取的时刻，并以同一单调时钟记录启动请求和就绪事件。此次三个候选均退出，领取未发生，因而两项都没有有效样本。Agent 日志的墙钟时间只用于事件顺序和故障定位。 [运行证据](evidence/runtime-events.log)

## 函数实例池

SDK `src/libruntime/invokeadaptor/task_submitter.cpp` 调用 `InsManager::GetAvailableIns` 按 `RequestResource` 取得逻辑实例；`instance_manager.cpp` 管理该资源键下的可用槽位。A 和 B 使用相同部署资源和语言，底层 Python 服务可处理不同业务 callable。E03、E04 的所有正式样本都关联到各自 A 的同一逻辑实例及按需启动的 Runtime。逻辑实例已就绪与解释器预先创建是两个不同的生命周期阶段。 [已有实例池分析](../instance-reuse/元戎实例池与Runtime复用机制源码分析.md)
