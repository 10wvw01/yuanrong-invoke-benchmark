# 实测环境与版本

- 实验时间为 2026-11-30 17:45:10–17:45:11（UTC+8）。
- 宿主机 `VM-0-8-ubuntu`，2 个逻辑 CPU，集群报告 3659 MiB 可分配内存，约 60 GB 系统盘。
- Python 3.11.18。现有 `openyuanrong`、`openyuanrong-datasystem`、`openyuanrong-functionsystem`、`openyuanrong-runtime` 四个 wheel 均为 0.10.0。
- 集群会话 `20261130_112712`，`yr status` 显示一个拓扑节点 `10.3.0.8:22772`，Ready Agent 数为 1。Proxy PID 2991254，Agent PID 2991349。组件运行在宿主机 systemd cgroup，Agent 实例响应的 `containerID` 为空。
- SDK 明确设置 `local_mode=False`。三轮均核对调用方与执行方的主机名和 PID 命名空间一致，PID 不同。
- 未改部署。Agent 可见的启动参数、筛选后的预启动相关环境项、会话部署文件均未显示显式预启动配置。三次创建均命中 `StartInstanceWithoutPrestart`，没有从预启动池领取进程的证据。
- 为源码分析读取两个同名 0.10.0 标签。已安装 wheel 的 `function_proxy.py` 和 `yr_runtime_main.py` 与对应标签文件逐字节一致。未对原生 wheel 二进制做逐字节构建溯源。

| 源码 | 标签 | Commit |
|---|---|---|
| yuanrong | 0.10.0 | `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c` |
| yuanrong-functionsystem | 0.10.0 | `ed739c0ed23fd9135bfa7ea2c0176e523065a965` |

日志选取了实例创建、Runtime 启动、实例与 PID 绑定、Function ID、通信注册、逐请求处理和进程停止事件。Agent 与 Proxy 记录使用 UTC，Runtime 记录使用 UTC+8。先按作业、实例、Runtime、Trace ID 关联事件，再用进程启动 tick 确认进程身份。实验时长来自 Driver 进程的单调时钟。
