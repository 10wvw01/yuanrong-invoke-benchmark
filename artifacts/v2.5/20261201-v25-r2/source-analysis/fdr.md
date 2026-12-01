# V2.5 Go POSIX 修复版复跑验收



FDR01 清理提交仅在目标分支移除历史实验的工作树文件。V2.3 对照 CSV 和 v0.4 样式仍通过原固定提交读取。

FDR02 使用同一套 Go 1.24.1 工具链重建 POSIX Runtime 和插件，ABI 校验通过。原生 C/C++ 动态库指纹与前次 V2.5 一致。

FDR03 Go Driver、A、B、对象读取写入、受管理的嵌套引用及 20,000 次循环均再次验证。

FDR04 原生 P1/P2 和 RAW 时钟使用实机指纹校验，套用六边界闭合、Request ID 与 mmap 完成标记门禁。

FDR05 三轮正序、逆序、正序，5,340 个正式样本。24/24 组达到热态预热稳定判据。

FDR06 从固定 V2.3 结果提交重读 CSV，按 Type 7 统计并生成对照。

FDR07 根目录两份 v0.6 通过新结果 Commit 生成。报告验收记录随报告提交。

FDR08 采集清理、结果和报告分别提交。



[ABI 核验](../preflight/abi.log) · [路径预检](../preflight/path/verification.json) · [正式验证](../summary/verification.json) · [服务日志](../diagnostic/log-verification.json) · [端到端和专项对照](../summary/language-comparison.md)



V2.5 保留 Go POSIX completion 补丁，测量反映完整语言栈变化，部分服务内部区间缺少等价探针。Go 进程启动估计使用 10ms 量化的进程启动 tick。

一条 Proxy 转发日志的 Runtime 字段为空，已按同一 Request ID 用 Proxy 的 Instance ID、A 原生发送日志、B 运行日志及 CallResult 交叉确认。见 diagnostic/proxy-runtime-field-crosscheck.log。



[独立开销复核](../summary/probe-overhead-recheck.csv)
