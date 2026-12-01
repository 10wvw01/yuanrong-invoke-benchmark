# openYuanrong V2.5 — Golang A → Golang B 跨进程函数调用实验

## FDR01 · 分支和历史保护

通过。独立 worktree 从远程 v2.2-benchmark 的 e737018c29876d4fbdf044ad5c79c954fba4cc13 建立。用 git merge-base --is-ancestor 核验 67886ba、bcef802 和 e737018。V2.4 仅用于读取证据。3,399 个受保护文件逐项匹配 SHA-256 并通过 Git diff。指定的五条远程历史分支保持原指针。远程在作业期间出现额外的 v2.3 分支，本任务未向该分支写入。 [历史清单](../environment/history.sha256) · [启动时远程分支](../environment/remote-before.tsv) · [交付前远程分支](../environment/remote-pre-delivery.tsv)

## FDR02 · Go Runtime 可行性

四个 wheel 的安装元数据、yr --version 和 Driver 握手均指向 0.10.0。源码标签解析为元戎 eb5bd9716f77e8fcf03227255587c5cfef6f1b6c、Function System ed739c0ed23fd9135bfa7ea2c0176e523065a965。安装件缺少可证明原发布构建采用完全相同源码的 VCS 元数据。已交叉核查运行版本、构建元数据、Worker 路径和原生库指纹。 [实机版本](../environment/host.txt) · [ELF 与 ldd](../environment/elf.txt)

- **独立 Driver。** yr.Init 以 AutoStart=false 设置 Driver 身份。配置 InCluster=true 对接 Proxy 的 gRPC 连接，并使用独立 Data System 地址。初次走 HTTP 前端协议时，gRPC 端口返回 bad version。切换已有集群配置后初始化成功。 [初次记录](../preflight/driver.log) · [最终日志](../preflight/final-stock-driver.log) · [SDK 配置](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/yr/config_manager.go#L83)
- **Actor。** Function System 用 Runtime Manager 选定端口构造 -grpcAddress，公共配置读入该参数并支持 POSIX_LISTEN_ADDR 回退。Actor InitRuntime 未把读取值赋给 FlagsConfig.Address。ConfigManager 仅从该字段填充 GrpcAddress。调整同一参数或环境变量无法跨过此调用边界。V2.4 已实测端口 0，本次未复跑。Actor 的 ObjectRef 参数分支返回空 Arg，接收端留有 TODO。补传端口不足以解决对象协议。 [启动策略](https://github.com/openeuler-mirror/yuanrong-functionsystem/blob/ed739c0ed23fd9135bfa7ea2c0176e523065a965/functionsystem/src/runtime_manager/config/language/go_strategy.cpp#L34) · [公共配置](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/libruntime/common/config.go#L75) · [Actor 初始化](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/yr/runtime.go#L29) · [ObjectRef 打包](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/yr/utils.go#L60)
- **POSIX 与动态库。** 同一 Go 1.24.1、模块缓存、GCC 和 CGO 参数共同构建 PIE Runtime 与插件，两种构建各有 185 个共有包指纹全部一致。新插件与原 wheel Runtime 仍有 13 项共有指纹不同。最终构建的 runtime/cgo 与原 wheel 均为 dd79e9f262900f84。共同构建解决整套 ABI 匹配，实机执行了 Init 和 Call。Worker 的 LD_LIBRARY_PATH 指向隔离路径，/proc/self/maps 记录插件和原 wheel 的原生库，原生库 SHA-256 为 2621b0c6444c966f9a93210f0270e7ad06cdf6f559dbbfd5848cdc0d21c18bed。 [未修补构建](../preflight/final-stock/elf.txt) · [修复构建](../preflight/final-patch/elf.txt) · [原 wheel 对比](../preflight/rebuilt-plugin-vs-wheel.txt) · [runtime/cgo 指纹](../preflight/runtime-cgo-fingerprint.txt)
- **对象引用阻塞。** Go 调用输入可通过 api.Arg.NestedObjectIDs 注册嵌套引用，原生预处理增引用并绑定到 Request ID。默认 POSIX 调用处理器仅返回字节，completion 分配传入空列表。第一次补丁把 ref2 传给 allocator，CAllocReturnObject 仍强制使用原生内存，CSeal 仍传空列表。该次 B 写入 20,480 字节、返回 CallResult。B 释放自身引用后 Data System 找不到 ref2，A 核验失败。 [请求引用源码](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/src/libruntime/libruntime.cpp#L315) · [C 分配及 Seal](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/api/go/libruntime/cpplibruntime/cpplibruntime.cpp#L1578) · [失败日志](../preflight/patch-alloc/reference-transfer.log)
- **独立修复。** 补丁添加可返回嵌套引用列表的 Go POSIX 处理器。对元戎预分配的独立 completion ID 通过 SDK Put 发布字节和嵌套列表，随后释放 B 的 ref2 所有权。CallResult 仍经 Function System 回传，原生 ACK 路径释放发布端的 completion 引用。A 获取 completion 后增自身 ref2 引用、验证并释放。实机两次均成功，Data System 日志显示 B 先释放 ref2、A 随后获得。补丁仅应用在隔离构建目录。 [补丁](../../../../function-a-to-b/v2.5/patches/posix-nested-completion.patch) · [修复版 Driver](../preflight/final-patch-driver.log) · [引用关联](../preflight/final-patch/correlation.log) · [原生 ACK 路径](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/src/libruntime/invokeadaptor/invoke_adaptor.cpp#L483)

| PoC | 验收 |
|---|---|
| PoC01 | 通过。独立 Go Driver 初始化并完成 Proxy gRPC 握手。 |
| PoC02 | 通过。两个独立 Go Worker 执行 Init 和 Hello。 |
| PoC03 | 通过。全 Go Hello 两段异步 Invoke、同步 Get，Driver 和 A/B PID 各不相同。 |
| PoC04 | 修复版通过两次业务校验。未修复版的嵌套 completion 引用能力缺失。 |
| PoC05 | 修复版取得 A 就绪、B 首次按需创建、热复用和四个 Go 时间点。缺少实机原生 P1/P2 和完整六边界。 |

## FDR03 · 全 Go 工程

已验证 Go Driver/A/B、官方 SDK、Data System PUT/GET、引用生命周期、进程身份和诊断。B 从 1 开始使用 ADDQ 累加，比较 0x4e20 后由 JLE 回跳。使用 go:noinline 保留单独可反汇编函数，有一次额外函数调用成本。两次实机均得到 200010000，A 逐字节校验原对象不变、输出前半段与原数据一致、后半段为字符 B。正式采样驱动、整轮复采和同协议 Python 控制组尚未实现。 [反汇编](../preflight/final-patch/loop-disassembly.txt) · [实现差异](implementation-differences.md)

## FDR04 · 探针和一致性

修复版首次和复用验证均建立 CLOCK_MONOTONIC_RAW 的 T0 ≤ P3 ≤ P4 ≤ T1，按 completion、PID、Instance ID、Runtime ID 和 Request ID 关联。原 P1 为 TaskSubmitter::SubmitFunction 入口，原 P2 为 SendInvokeReq 中调用 FSClient::InvokeAsync 的指令。Go ELF 的 CInvokeByFunctionName 是更早的包装入口。Go CGO ELF 普通符号表已剥离，SendInvokeReq 的执行有请求日志，原生指令偏移未验证。尚未挂载 G0～G5 或 Control 探针，缺少正式 mmap、五阶段闭合、事件丢失率及开销结果。 [ELF 候选](../preflight/candidate-symbols.txt) · [Go 时间戳](../preflight/final-patch/) · [V2.3 原边界](https://github.com/10wvw01/yuanrong-invoke-benchmark/blob/bcef802cc16c1ba8bd53e04fca8088a7177f356c/artifacts/v2.3/20261201-v23-r1/environment/probe-boundaries.txt)

## FDR05 · 正式实验

按门禁停止。业务成功依赖修复版 completion 发布路径，五阶段探针也未通过。各组有效冷态、热态正式样本均为 0。无正式 G1、20～50 次预热稳定性或三轮 Benchmark 结果。 [清单](../manifest.json) · [PoC 创建和复用](../preflight/final-patch/lifecycle.log)

## FDR06 · V2.3 / V2.5 对照

从固定结果提交 bcef802cc16c1ba8bd53e04fca8088a7177f356c 读取 summary.csv 和 five-breakdown.csv，保留原聚合样本数和精度。V2.5 缺少正式样本，端到端、各阶段及专项差异均不可计算。 [基线 CSV](../baseline-reference.csv) · [对照状态](../language-comparison.md)

## FDR07 · v0.6 报告

未生成。V2.3 两份 v0.4 原件保留。正式 HTML、时序图和浏览器渲染验收无输入。

## FDR08 · Git 交付

根 README 和子工程 README 已更新，提交内容为 V2.5 PoC 代码、补丁、证据及说明。 [根 README](../../../../README.md) · [子工程 README](../../../../function-a-to-b/v2.5/README.md)
