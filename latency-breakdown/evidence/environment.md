# 环境和构建证据

| 项目 | 实测记录 |
|---|---|
| 日期与时段 | 2026-11-30（UTC+8），正式采样约 21:04:18–21:04:24。 |
| 系统 | Ubuntu 24.04.4 LTS，Linux 6.8.0-117-generic，x86-64，2 vCPU，约 3.6 GiB 可见内存，约 59 GiB 系统文件系统。 |
| SDK | Python 3.11.18；`openyuanrong`、`openyuanrong-runtime`、`openyuanrong-functionsystem`、`openyuanrong-datasystem` wheel 均为 0.10.0。 |
| 参考源码 | 元戎 `eb5bd9716f77e8fcf03227255587c5cfef6f1b6c`；FunctionSystem `ed739c0ed23fd9135bfa7ea2c0176e523065a965`。 |
| Cython 扩展 | `fnruntime.cpython-311-x86_64-linux-gnu.so`，SHA-256 `520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a`。 |
| Python handler | 安装文件 SHA-256 `4217504ce1f199c115d9851dab47c7c4594c8d01f245a05015684be747cdf782`，与 0.10.0 标签文件逐字节一致。 |
| 探针 | perf 6.8.12；两个 tracefs uprobe 事件都确认 `use_clockid: 1, clockid: 4`，共采集 2204 个 P1/P2 事件；Runtime 采集 1102 对 P3/P4。 |
| 部署 | CLUSTER_MODE；原裸机会话 `20261130_112712`，一个 Ready Agent（PID 2991349），无预启动配置。 |

| 组 | Job ID | Driver PID | Runtime PID | Instance ID | Runtime ID | 启动 tick |
|---|---|---:|---:|---|---|---:|
| Control | `job-cbf6e86e` | 3179485 | 3179537 | `0bc5dd1e-bb25-4c50-8000-00000000abc9` | `runtime-0bc5dd1e-bb25-4c50-8000-00000000abc9-05faf2418ba6` | 1594446278 |
| Profiling | `job-73b9fa10` | 3179603 | 3179667 | `0895e44a-8cd3-4b59-8000-00000000fc1d` | `runtime-0895e44a-8cd3-4b59-8000-00000000fc1d-00000095efde` | 1594446575 |

每组 A 之前 Agent 子进程为空。A、首次 B 和正式采样结束时均核对 PID、time、UTS 命名空间和进程启动 tick。所有请求使用其 Trace ID 从 Runtime 原生日志取得执行身份和 Request ID。两组均采用 A 创建实例后的按需启动路径。日志已去除宿主机地址、主机名及本地工作区路径。

采集使用现有 wheel 和会话，未重新编译或替换已安装组件。临时钩子随实验 Runtime 退出，perf 控制 FIFO、映射及探针结束后清理。原会话的组件持续 RUNNING，Agent 无实验遗留子进程。 [运行日志](runtime-events.log)
