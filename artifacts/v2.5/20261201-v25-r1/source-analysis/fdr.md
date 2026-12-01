# V2.5 修复版验收

| FDR | 实机结果与限制 |
|---|---|
| FDR01 | 从 V2.3 v0.4 所在的 e737018 建立独立 worktree。历史路径使用 PoC 阶段的 SHA-256 清单核验。 |
| FDR02 | 未修改的 0.10.0 Go 源码共同构建 POSIX Runtime 与插件并通过 Hello。修复版通过独立 Go completion 补丁解决嵌套对象保活，官方 CGO 和原生 C/C++ 库沿用发行版本。 |
| FDR03 | Go Driver/A/B、SDK、Data System、对象及进程身份和结果验证已实现。两层 completion 独立，B 和 A 均向上游移交受管理的 ref2。Python CLI 用于部署，业务执行与记录由 Go 完成。 |
| FDR04 | P1/P2 在实际 Go CGO ELF 上重新定位。Request ID、PID 与 Go 时间戳关联合格，mmap 由序号及原子完成标志保护。G3/G4/G5 测量了 Go 可验证区间，部分 Python 或服务内部细分缺少等价边界。 |
| FDR05 | 10 冷、10 热路径预检通过，预热 20 次稳定。三轮正序、逆序、正序，正式矩阵 5,340 条。G0 为 30 冷、3,000 热，G2/G3/G4/G5 与三组 Control 各 30 冷、300 热。诊断样本闭合，perf 无丢失。 |
| FDR06 | 从固定 bcef802 读取 V2.3 CSV。端到端、五阶段、专项均值和分布对照以 ms 输出，百分位使用 Type 7 和样本标准差。 |
| FDR07 | 两份 v0.6 沿用固定 v0.4 CSS，引用独立采集和结果 Commit。时序图连线仅在有对应实测区间时标记数值。 |
| FDR08 | 交付分支为 v2.5-go-benchmark。独立提交采集代码、结果和报告。 |

## P1、P2 与专项映射

CGO 库的可执行加载段虚拟地址和文件偏移相同。P1 0x72d880 由函数展开信息与 SubmitFunction 独有日志字符串交叉恢复。P2 0x72e4b6 位于 SendInvokeReq 内，调用 FSClient::InvokeAsync。被调函数 0x487b40 从 FSClient 取 fsIntf 并用原 request、callback、timeout 下发，和 0.10.0 源码对应。两处均从 InvokeSpec 读取 Request ID，再与 B completion 和 A PID 联合匹配。原生线程可以不同。 [反汇编](../environment/probe-disassembly.txt) · [路径预检](../preflight/path/verification.json)

G3 观测 CInit、C++ 到 Go 执行回调。G4 测量 Go GET、校验、循环、追加、PUT 及对应 native Get/Put，另外提取 A 原生 PUT 10KB。G5 观测 B 发布 completion、A 同步 Get、Go 解码与恢复引用。CGO 返回 CErrorInfo 使用隐藏返回指针，对象 ID 实参通过 RSI 读取。原 Python GIL 和 Cython 回调不适用。服务内部 Actor 排队、各组件单独传输和 Data System 内部 RPC 未有等价探针。 [计数](../summary/probe-counts.csv) · [时序边界](../summary/sequence-edges.csv)

## 实测变化与可比性

G0 冷态均值从 258.694101 ms 降至 128.808537 ms，热态从 12.569566 ms 降至 8.285736 ms。G2 冷态 M02、M03 下降，M04 从 5.752744 ms 增至 64.193777 ms。G4 的冷态 Go GET 10KB 均值为 63.484769 ms，热态为 0.749378 ms。冷态 B 日志均有 Data System 对象客户端首次初始化记录，源码显示首次对象访问走惰性初始化。单独的客户端初始化耗时未测。热态 M05 从 4.830767 ms 增至 5.705296 ms。以上不同诊断组的均值各自独立。

G3 热态三轮合并观测为 +18.56%，超过 5% 目标。独立对照复核为 +1.51%，原样本完整保留。复核没有消除三轮原结果对负载波动的敏感性。 [原始开销](../summary/probe-overhead.csv) · [独立复核](../summary/probe-overhead-recheck.csv) · [服务关联](../diagnostic/log-verification.json)

修复保留元戎调度与受管理的对象语义，改变了 Go POSIX completion 发布路径。V2.5 结果反映 SDK、序列化、Runtime 与补丁共同组成的语言栈变化。同协议 Python 控制未运行。进程启动至 CInit 的估计使用 10ms 分辨率的进程启动 tick，因与其他调度区间重叠，未纳入 Top5。 [实现差异](implementation-differences.md) · [对照表](../summary/language-comparison.md)
