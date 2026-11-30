# 实验环境与 SDK 核对

| 项目 | 实际记录 |
|---|---|
| 执行日期 | 2026-11-30（UTC+8），正式作业约 23:06:31–23:06:35 |
| Linux 与硬件 | Linux 6.8.0-117-generic，x86_64，2 个逻辑 CPU，3.6 GiB 可见内存，59 GiB 根文件系统 |
| Python | 既有虚拟环境 Python 3.11.18 |
| 安装版本 | `openyuanrong`、`openyuanrong-datasystem`、`openyuanrong-functionsystem`、`openyuanrong-runtime` 均为 0.10.0 |
| 运行模式 | `yr.init(yr.Config(local_mode=False))`，单节点 CLUSTER_MODE，串行 |
| FunctionSystem | 既有 master 会话 `20261130_112712`，Function Master PID 2990401，Proxy PID 2991254，Agent PID 2991349 |
| DataSystem | Master PID 2990443，Worker PID 2990894 |
| 进程隔离 | Agent 启动 A、B 的日志均含空 `containerID()`，A、B 与 Driver 同 PID 命名空间 |
| Runtime 预启动 | 实际 Agent 参数无 `runtime_prestart_config`，正式日志对 A、B 均走 `StartInstanceWithoutPrestart` |
| 实际资源配置 | A 为 300m / 256 MB，B 为 400m / 256 MB，二者均设并发 1、重试 0 |
| 采样后 | `yr.finalize()` 后轮询 Agent 子进程，A/B 均退出；`yr health` 确认既有组件及 PID 保持运行 |

## 源码和安装包

核对本地镜像的 0.10.0 标签，以及虚拟环境中实际导入的 `yr` 文件。元戎标签解析到 `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`，FunctionSystem 标签解析到 `ed739c0ed23fd9135bfa7ea2c0176e523065a965`。使用既有部署和原生调度。 [元戎版本树](https://github.com/openeuler-mirror/yuanrong/tree/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c) · [FunctionSystem 版本树](https://github.com/openeuler-mirror/yuanrong-functionsystem/tree/ed739c0ed23fd9135bfa7ea2c0176e523065a965)

`RequestResource` 比较底层 Function ID、语言、CPU、内存和并发等属性。普通无状态实例选择使用该资源键，业务函数名本身无法区分池。实验让 A、B 使用不同的 CPU 请求。FunctionSystem 的 `runtime_executor.cpp` 先查询预启动进程池，查询结果为空时调用 `StartInstanceWithoutPrestart`。实验用实际 Agent 日志和 Linux PID 核实该路径。 [资源键](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/src/libruntime/invoke_spec.cpp#L579) · [实例管理](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/src/libruntime/invokeadaptor/instance_manager.cpp) · [Runtime 启动路径](https://github.com/openeuler-mirror/yuanrong-functionsystem/blob/ed739c0ed23fd9135bfa7ea2c0176e523065a965/functionsystem/src/runtime_manager/executor/runtime_executor.cpp#L500)

| API 核对项 | 实际 SDK 语义和实验用法 |
|---|---|
| Msg PUT | 安装包 `yr/apis.py` 的 `put` 将 Python 对象交给 DataSystem，返回 `yr.object_ref.ObjectRef`。 |
| 参数及自动解引用 | `yr/cluster_mode_runtime.py` 的 `_package_python_args` 将顶层 ObjectRef 标为 `is_ref=True`。实验传入 `[ref1]`，整个列表走序列化，嵌套引用 ID 由 SDK 登记。B 解包后验证引用类型和 ID。 |
| B 显式 GET | B 调用 `yr.get(ref1, timeout=60)` 获取 Msg1，完成拼接后调用 `yr.put`。 |
| 完成与业务引用 | B 将 `[ref2]` 连同身份和已收到的 ref1 ID 返回。A 先 `yr.get(completion)` 获取调用结果并取 T1，再拆出 ref2 并单独 GET。A 给 Driver 的完成结果也保留嵌套 ref2。 |
| 生命周期 | `yr/object_ref.py` 的 `__reduce__` 与序列化器记录嵌套引用，SDK 重建引用并管理计数。`ObjectRef.__del__` 请求递减全局引用计数。A 在校验后释放输入及 B 完成句柄，B 的本地引用随调用返回释放，Driver 每次消费结果后丢弃 ref2。DataSystem 负责回收，实验不测量后台回收时间。 |

探针第一次因使用未从 `yr` 顶层导出的类型名称在 A 失败，修正为从 `yr.object_ref` 导入后，两次独立探针调用均通过。探针作业 `job-8774497b` 的 A/B PID 是 3215862/3215942。A 检查 B 收到的 ref1 ID 与 PUT 返回一致，以及两次返回的 ref2 均能显式 GET 和校验。正式作业使用新的 Driver 会话。 [首次探针错误](probe-first-error.log) · [成功探针进程](probe-process-info.log) · [成功探针事件](probe-runtime-events.log)

Driver 初始化日志出现无法写入 `/kv_metrics.log` 的权限消息，随后探针和正式作业均通过，存取结果与进程检查均有效。系统日志里的内网 IP、主机标识和本地绝对路径已替换占位符。 [正式 Driver 日志](driver-stderr.log)
