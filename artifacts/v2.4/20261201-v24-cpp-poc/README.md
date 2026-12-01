# V2.4 C++ Runtime / Go SO 实机验证

本次采用官方 openYuanrong 0.10.0 C++ SDK wheel 中的 Worker 和共享库，在原实机建立独立的单节点进程部署。启动配置使用独立路径，Python SDK、原有部署及历史实验数据继续保留。 [官方 0.10.0 安装指南](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/docs/source_en/deploy/installation.md)

| 检查 | 结果及证据 |
|---|---|
| Go SO 正确性 | C++ 独立检查程序通过 10240→20480、输入保留、ASCII 输入拒绝和累加结果 200010000。正式构建所用的同一份 SO 反汇编包含逐次累加、比较上界 0x4e20 和回跳。见 `preflight/local-check.txt` 与 `preflight/go-transform-disassembly.txt`。 |
| Hello 调用 | A PID 3958911，B PID 3958960；两次调用同一 B Instance ID 与 Runtime ID，completion ID 各异。见 `preflight/hello.log` 和 Proxy 记录。 |
| C++ 进程证据 | 独立复验的 B PID 3960067。其可执行文件来自官方 C++ SDK，映射包含 `libyr-api.so`、C++ 业务插件和 Go SO。见 `preflight/process-maps.txt` 和 `preflight/identity-recheck.jsonl`。 |
| Data System 业务 | 两次均按引用 GET 输入、PUT 输出并完成 A 侧校验。Python A 持有输入引用，C++ 返回的嵌套引用由 C++ Runtime 附在 completion 上，A 同步 get 后恢复输出引用。三对象 ID 均独立。见 `preflight/business.log`。 |
| 创建及复用 | 业务请求 `71d20bac0c9aaca000` 与 `65d541e7520fdce400` 经 Proxy 转发到同一 B Instance ID `06e65d41-0000-4000-8000-001849b46e1a`。部署及结果转发记录保存在 `preflight/function-proxy.txt`。 |

Go SO 由 Go 1.24.1 使用 CGO 和 `c-shared` 模式构建。C++ Worker 负责 SDK 调用和序列化，Go 函数负责 ASCII 校验、循环与追加。此变体采用 MessagePack ASCII 字符串和跨语言引用 ID，V2.3 采用 Python `Message` 对象及 Python 嵌套引用序列化。两次业务 Smoke 的 T0/T1 原始值仅作流程校验。正式冷、热态采样、协议控制组、六个边界及 v0.5 报告均未执行。

前两次启动尝试分别发现了隔离目录中的 Python 入口解析、以及全局加入 C++ 库路径导致 Python gRPC 标志重复注册的问题。最终配置保留 Python 入口的目录层级，并由元戎按语言为 C++ Worker 设置库路径。
