# V2.4 C++ Runtime / Go B · 正式 G0

本轮使用 Python A 经 Function Proxy 调用 openYuanrong 0.10.0 C++ Worker，由 Worker 加载 Go SO。路径预检通过 10 冷、10 热。正式无探针 G0 共三轮，各 10 冷、1000 热。三轮预热在第 38、22、36 次达到 V2.3 稳定判据，预热数据排除在正式统计之外。每个样本验证输入和输出、三对象身份、A/B 实例身份及 B 请求转发。

| 状态 | V2.3 Mean（ms） | V2.4 Mean（ms） | 均值变化 | V2.3 P95（ms） | V2.4 P95（ms） |
|---|---:|---:|---:|---:|---:|
| 冷态 | 258.694 | 242.324 | −6.33% | 278.871 | 350.281 |
| 热态 | 12.570 | 11.198 | −10.91% | 15.159 | 19.441 |

两种状态的均值和中位数均下降，P95、P99 和样本标准差上升。此对照同时包含 B Runtime、C++/Go C ABI、跨语言 MessagePack 协议和采集时主机负载的差异。实机采集期间存在其他独立 Function Proxy 进程。现有结果支持描述观测差异，Go、Runtime 或主机负载的单独影响仍需控制组验证。

预检早期尝试的失败证据位于 `raw/failed-attempts`，包括日志读取时序和一次冷态 B 提前退出。正式样本来自预检整轮通过后的独立采集。正式 G2–G5、探针对照组、M01–M05 闭合及两份 v0.5 HTML 待验收。

- [G0 分轮和汇总统计](../summary.csv)
- [与 bcef802 基线的逐指标对照](language-comparison-g0.csv)
- [样本与身份复核](verification.json)
- [实机环境](../environment/host-during-capture.txt)
