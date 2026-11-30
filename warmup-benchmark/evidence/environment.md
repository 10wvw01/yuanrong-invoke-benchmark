# 实验环境

| 项目 | 记录 |
|---|---|
| 时间 | 2026-11-30（UTC+8）。正式调用约 19:55:20–19:55:43，随后验证独立会话的预启动。 |
| 宿主机 | Ubuntu 24.04.4 LTS，Linux 6.8.0-117-generic，x86_64。2 vCPU，约 3.6 GiB 可见内存，系统盘 59 GiB 文件系统。 |
| Python | 3.11.18，现有虚拟环境。 |
| 安装包 | `openyuanrong`、`openyuanrong-datasystem`、`openyuanrong-functionsystem`、`openyuanrong-runtime` 均为 0.10.0 wheel。 |
| 参考源码 | 元戎 `0.10.0` → `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`；FunctionSystem `0.10.0` → `ed739c0ed23fd9135bfa7ea2c0176e523065a965`。 |
| Python 入口 SHA-256 | `d565ac776c5065c505a17597dcc4046fa752e94a6057bb9b2ca592321d28b988`，与元戎 0.10.0 源码入口一致。 |
| 正式会话 | `20261130_112712`，一个 Ready Agent，Agent PID 2991349。独立 Function Agent、Proxy，既有配置未传 `runtime_prestart_config`。 |
| 预启动验证会话 | `20261130_195543`，独立日志和状态目录，随机端口分配，Agent PID 3149095，`runtime_prestart_config={"python3.11":{"prestartCount":1}}`。 |
| 应用 | CLUSTER_MODE，两函数使用默认相同资源，无状态，无重试。严格串行；本任务最多一个业务请求在途。 |
| 时钟 | 调用耗时使用 `perf_counter_ns()`；进程启动诊断使用 `CLOCK_BOOTTIME` 与 `SC_CLK_TCK=100`。日志时间只用于顺序和身份核对。 |

主实验沿用已运行的集群，未改动 wheel、元戎底层源码或已有基线文件。正式采样后启动独立会话，验证完使用其独立会话目录停止该会话，确认六个独立组件进程消失。既有会话仍为 RUNNING，组件 PID 保持原值。日志中的主机名、IP 与本地安装路径已替换。正式全程以 Agent 子进程和作业日志判断测试自身隔离状态，没有采集其他作业的全局队列深度。 [关键运行日志](runtime-events.log)
