# 元戎函数实例池与 Runtime 进程复用

本实验在已有的 openYuanrong 0.10.0 单节点裸机集群运行。脚本依次启动三个全新的 Driver，每轮在同一会话内串行执行 A、A、B、B、A。A、B 是独立定义的 Python 无状态函数，使用同样的默认资源配置，关闭调用重试。

## 复现

在目标宿主机上用现有虚拟环境运行。脚本需要读取同一集群的 Function Agent、Function Proxy 和 Runtime INFO 日志。`--agent-pid` 取自 `yr health`。示例中的 PID 是实测时的值，如集群已重启需替换。

```bash
cd /home/ubuntu/codes/openyuanrong
.venv/bin/yr health
.venv/bin/yr status
output_dir=$(mktemp -d /tmp/yr-instance-reuse.XXXXXX)
cd "$output_dir"
/home/ubuntu/codes/openyuanrong/.venv/bin/python \
  /home/ubuntu/codes/yuanrong-invoke-benchmark/instance-reuse/verify_instance_reuse.py \
  --agent-pid 2991349 --output "$output_dir"
```

脚本面向本次观察到的按需启动路径，要求每轮的实际创建事件可与 Agent 和 Proxy 日志匹配。输出为 `results.csv` 和 `evidence/runtime-events.log`。当前归档日志末尾还补录了三条 Runtime 停止事件。耗时从 `invoke()` 前到 `yr.get()` 返回，单位为 ms。函数返回中携带的进程启动 tick 是 Linux 原始计数，另有开机后调用开始的原始纳秒值，用于判断进程身份与创建顺序。

- [实机报告](report.md)
- [源码分析](元戎实例池与Runtime复用机制源码分析.md)
- [原始结果](results.csv)
- [实验环境](evidence/environment.md)
- [运行日志摘录](evidence/runtime-events.log)
