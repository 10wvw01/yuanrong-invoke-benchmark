# V2.3 与 V2.5 实现差异

| 项目 | V2.3 正式实验 | V2.5 正式修复版 |
|---|---|---|
| 语言 | Python Driver / A / B | Go Driver / A / B |
| SDK | Python `yr.init`、`invoke`、`get`、`put` | Go `yr.Init`，SDK `InvokeByFunctionName`、`Get`、`Put`、`GIncreaseRef`、`GDecreaseRef` |
| Runtime | wheel 中的 Python `fnruntime` | 从固定 0.10.0 Go 源码重新构建的 `goruntime`，官方 CGO 库使用 wheel 原件 |
| 注册 | Python SDK 动态函数入口 | Function Master 读取本地元数据，Go POSIX 按 Worker 环境加载共享插件和处理器 |
| 输入及输出数据对象 | Python Message，业务有效载荷 10240 / 20480 字节 | Go SDK Put 业务原始字节，各 10240 / 20480 字节，另有 Libruntime 对象元数据 |
| 调用与 completion | 以 Python MessagePack 扩展及序列化尾部承载嵌套引用 | 调用值携带 47 字节的对象 ID，SDK 的 `NestedObjectIDs` 注册引用。B 结果使用 16 字节帧头与 JSON，修复版用 Data System Put 随 completion 发布 ref2 的引用关系 |
| 平台配置 | 单节点进程部署 | 隔离单节点进程部署，配置 Agent/Proxy 的 `runtime_dir` 及 Worker 本地库搜索路径 |
| 平台修复 | V2.3 基线原件 | Hello 同版源码共同构建。业务 PoC 的独立补丁修改 Go Runtime 中 completion 的发布路径 |
| 测量 | 已建立六边界、五阶段和专项探针 | PoC 校验 T0/P3/P4/T1 使用同一单调时钟域。P1/P2 实机原生边界与正式 mmap 记录待验收 |

修复版保留 ref1、ref2 和 B completion 三个独立对象。验收程序按真实 SDK 引用计数对 ref1 和 ref2 取用及释放。在 POSIX 处理器入口，Go 收到值字节。调用侧的嵌套引用清单由原生 SDK 用于请求期间的生命周期绑定。Go completion 的 SDK 帧字节数根据固定 Go 编码与实际样本值重建统计。Python Message 字节数使用 V2.3 类和 0.10.0 Python 序列化器离线重建。代理的完整线载荷和 Python 嵌套 completion 字节数未实测。同协议 Python 控制组未运行。补丁带来的对象发布路径变化和协议变化都影响对照归因。

[Go SDK 帧字节数](go-sdk-frame-sizes.csv) · [Python Message 离线字节数](python-message-sizes.txt)
