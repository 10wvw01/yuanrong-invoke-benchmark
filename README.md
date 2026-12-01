# openYuanrong V2.5 — Golang A → Golang B 跨进程函数调用实验

本分支包含 V2.5 Go 实现、用于统计与报告的离线工具、实测数据及版本化报告。
最新复跑为 20261201-v25-balanced，使用 openYuanrong 0.10.0、Go 1.24.1 共同构建的 Go POSIX Runtime 与插件，在隔离的单节点进程部署完成三轮正式实验。Go completion 补丁通过 Data System 保活嵌套引用，原生 C/C++ 库沿用发行版。三轮中每组每轮 10 冷、50 次固定预热、1000 热。

| 无探针 Benchmark | V2.3 Mean（ms） | V2.5 Mean（ms） | 变化 | V2.5 有效样本 |
|---|---:|---:|---:|---:|
| 冷态 | 258.694101 | 126.300979 | -51.18% | 30 |
| 热态 | 12.569566 | 7.946429 | -36.78% | 3000 |

本轮 G2 冷态 M04 为 63.751708 ms，G4 冷态首次 GET 10KB 为 60.017332 ms，G2 热态 M05 为 4.605666 ms。

V2.3 的对照 CSV 和报告 CSS 由离线脚本从固定 Git 提交读取。本次性能差异包含 Go SDK、Runtime、POSIX 帧和 completion 修复的影响。同协议 Python 控制未执行。

[冷态 v0.9](summary/openYuanrong_V2.5_冷态实验报告_v0.9.html) · [热态 v0.9](summary/openYuanrong_V2.5_热态实验报告_v0.9.html) · [最新结果](artifacts/v2.5/20261201-v25-balanced/) · [V2.3/V2.5 对照](artifacts/v2.5/20261201-v25-balanced/summary/language-comparison.md) · [构建与采样](function-a-to-b/v2.5/README.md) · [FDR 验收](artifacts/v2.5/20261201-v25-balanced/source-analysis/fdr.md) · [前一次 V2.5 结果](artifacts/v2.5/20261201-v25-r2/) · [Runtime PoC](artifacts/v2.5/20261201-v25-poc/)

[时序补采数据及复算方法](artifacts/v2.5/20261201-v25-sequence/)
