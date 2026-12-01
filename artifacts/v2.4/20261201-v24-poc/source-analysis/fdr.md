# openYuanrong V2.4 — Python A → Go B 跨进程函数调用实验

## FDR01 · 基线

通过。目标分支从远程 `e737018` 创建至独立 worktree。该提交新增冷、热两份 v0.4。其祖先 `67886ba` 包含采集代码，`bcef802` 包含正式数据。SHA-256 清单覆盖四版历史代码、数据及四份根目录 HTML。v0.4 两份报告包含内联 CSS、状态配色、KPI、SVG 时序图、五阶段图和 Top5、代码及数据索引。

## FDR02 · 原生 Go 门禁

实机四个 openYuanrong wheel 均为 0.10.0。运行时 wheel 包含 Go 1.24.1、CGO 开启的 PIE `goruntime` 以及 `libcpplibruntime.so`。Python `fnruntime` 指纹与 V2.3 一致。使用已有 wheel 新建隔离的单节点进程部署，由 Function Master 和 Function Proxy 从本地元数据加载唯一 Go URN。原部署继续运行。

| 尝试 | 实测证据 |
|---|---|
| 公开 Python 接口 | Python A 进程 3807258 成功启动。调用 `yr.go_function` 在 A 内报 `AttributeError: Enum LanguageType has no value defined for name 'Go'`。见 `hello-posix.log`，文件名指 Driver 使用的 POSIX gRPC 端口。 |
| 同一代理工厂使用 `Golang` | Proxy 收到创建请求并调度 Go 实例。默认动态链接器找不到 wheel 内的 `libcpplibruntime.so`。见 `runtime-be330000*.out`。 |
| Go Actor 加 wheel 库路径 | Worker B PID 3807960，实例 `6c6f0000-0000-4000-8056-8c73875d09aa`，Runtime `runtime-6c6f0000-0000-4000-8056-8c73875d09aa-00000000e3ef`，创建 Request ID `b4d597d69a94b26600`。进程可执行文件为 wheel 中的 `goruntime`，映射中可见同目录的 `libcpplibruntime.so`。初始化尝试连接 `10.3.0.8:0`，A 获取 completion 超时。 |
| Go POSIX 插件 | 创建 Request ID `83fe42197cf209f300`。Worker B PID 3809508 建立 MessageStream，Proxy 发出初始化 Call。插件匹配到 `go.uber.org/multierr` 指纹差异，初始化回调未加载。 |
| 按发布构建路径和 CC 参数复编 | 第三方包和 Go SDK 包指纹与安装件一致。剩余差异为 `runtime/cgo`，发布版指纹为 `dd79e9f262900f84`，复编为 `967ef99f884479cf`。第二次运行对 `Init` 和 `Hello` 均实际报出该包的插件 ABI 不匹配。另一次加入 GOROOT 路径映射的复编仍有该指纹差异。 |

Actor 的 `yr.InitRuntime` 读取公共配置，但构造 `FlagsConfig` 时未传递 `conf.GrpcAddress`。原生 Libruntime 在 Worker 模式使用由此产生的运行时端口。POSIX 路径把 `conf.GrpcAddress` 传至 Libruntime，并通过 `plugin.Open` 载入用户处理器。以上分别对应实机的端口 0 和插件 ABI 阻塞。

- [Python SDK 0.10.0 调用入口](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/python/yr/apis.py#L1893) · [Python 到原生的语言枚举映射](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/python/yr/fnruntime.pyx#L191)
- [Go Actor 初始化](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/yr/runtime.go#L29) · [Go POSIX 初始化](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/posixsdk/runtime.go#L58) · [Go 插件加载](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/posixsdk/posixhandler.go#L153)
- [Function System 0.10.0 Go 进程入口](https://github.com/openeuler-mirror/yuanrong-functionsystem/blob/ed739c0ed23fd9135bfa7ea2c0176e523065a965/functionsystem/src/runtime_manager/config/language/go_strategy.cpp#L34)

独立重建并使用已提交的 PoC Driver 再次执行。A PID 3816608，实例 `142350c9-b56c-4300-8000-000000007162`，Runtime `runtime-142350c9-b56c-4300-8000-000000007162-3a524d30b314`。B PID 3816663，实例 `9df37fdd-481d-4000-8000-000000287a01`，Runtime `runtime-9df37fdd-481d-4000-8000-000000287a01-00abbe72b154`。Proxy 创建及初始化 Request ID 为 `129574b8b67d07fb00`，A 的 B completion ID 为 `b136b300086ce2ea0000`。已保存进程可执行文件、动态库、Proxy 日志与 Go Worker 的 `runtime/cgo` 错误。见 `preflight/reproduction-*`。归档日志副本清理了行尾空白。

PoC01 未通过，进程已启动，业务符号未执行。PoC02 部分验证，A 提交请求，Proxy 调度 B 并转发初始化 Call，业务 Hello 及结果未完成。PoC03 等待 Hello 通过。PoC04 仅验证按请求创建，热态复用未验证。PoC05 仅验证 A ELF 指纹，六个边界未建立。

### ObjectRef 源码核查

Python SDK 对直接传参的 ObjectRef 生成引用参数。对 `[ref1]` 则序列化外层容器，嵌套的 ObjectRef 和 `Message` 都通过 MessagePack 扩展索引关联 Python 序列化尾部。Go Actor 参数使用 Go MessagePack 直接反序列化，ObjectRef 分支留有 TODO。Go Actor 的返回分配传入空的嵌套引用列表；POSIX 提供原始参数和 Data System API，其默认 completion 分配也传入空的嵌套引用列表。需在可工作的原生 B 上验证引用生命周期、参数帧和结果帧，再判定原协议能否保持。若需换协议，必须使用相同协议增加 Python B 控制组。 [Python SDK 参数打包](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/python/yr/cluster_mode_runtime.py#L786) · [Python 扩展序列化](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/python/yr/serialization/serializers.py#L76) · [Go Actor 参数与返回实现](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/yr/actorhandler.go#L74)

### 独立备选 · C++ Runtime 载入 Go SO

C++ 入口可使用 `YR_INVOKE` 注册处理器，原生加载器支持 `dlopen`。由 C++ 处理器链接 Go `-buildmode=c-shared` 产物，技术上可通过 C ABI 调用 Go 循环和追加逻辑。当前 Runtime wheel 缺少 C++ 策略指定的 `runtime/service/cpp/bin/runtime`。需要同版 C++ Worker、匹配 SDK/ABI，增加 C++ 注册和 C ABI 层，明确 Data System GET/PUT 与引用生命周期由哪一侧负责，并重做测量边界。该路径未部署，也未采样。 [C++ 注册](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/cpp/include/yr/api/yr_invoke.h#L96) · [C++ 动态加载](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/cpp/src/code_manager.cpp#L114) · [C++ Worker 路径](https://github.com/openeuler-mirror/yuanrong-functionsystem/blob/ed739c0ed23fd9135bfa7ea2c0176e523065a965/functionsystem/src/runtime_manager/config/language/cpp_strategy.cpp#L31)

## FDR03–FDR08 · 交付状态

| FDR | 状态及遗留 |
|---|---|
| FDR03 | 保存 Go Hello 和 Python A 复现代码。10KB→20KB B、20000 次循环验证及协议控制实验等待 PoC01。 |
| FDR04 | A 侧 SHA-256 已核对。Go ELF Build ID 和 SHA-256 已归档。真实业务计时边界、mmap 和探针开销等待 PoC01。 |
| FDR05 | 按门禁停止正式采样，各组有效样本数为 0。 |
| FDR06 | 已定位并核对 V2.3 固定提交的 CSV。无 V2.4 数据，端到端、五阶段和专项差异均无法计算。 |
| FDR07 | 按门禁未生成两份 v0.5 HTML。 |
| FDR08 | 更新根目录和 V2.4 PoC README，归档证据，只交付 V2.4 分支。 |
