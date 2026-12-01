# openYuanrong V2.2 单节点嵌套调用性能实验

## openYuanrong V2.5 — Golang A → Golang B 跨进程函数调用实验

V2.5 使用 Go Driver、Go POSIX Worker A/B 和官方 SDK，在隔离的 openYuanrong 0.10.0 单节点进程部署完成三轮修复版实验。Go 1.24.1 共同构建 Runtime 与插件，解决了 V2.4 所遇的插件 ABI 阻塞。独立 Go 补丁通过 Data System 发布带嵌套引用的 completion，确保 B 释放引用后 A 仍能读取 20KB 输出。

| 无探针 Benchmark | V2.3 Mean（ms） | V2.5 Mean（ms） | 变化 | V2.5 有效样本 |
|---|---:|---:|---:|---:|
| 冷态 | 258.694101 | 128.808537 | −50.21% | 30 |
| 热态 | 12.569566 | 8.285736 | −34.08% | 3000 |

冷态 M02 和 M03 均值下降，M04 增至 64.193777 ms。G4 中冷态首次 GET 10KB 均值为 63.484769 ms，所有冷态 B 均有惰性初始化对象客户端的日志。热态 M05 从 4.830767 ms 增至 5.705296 ms。

V2.3 是直接对照基线。结果包含 Go SDK、Runtime、POSIX 帧和 completion 修复的共同影响。同协议 Python 控制未执行。G3 热态探针三轮合并观测 +18.56%，独立补采 +1.51%，两组记录均保留。

[冷态 v0.6](summary/openYuanrong_V2.5_冷态实验报告_v0.6.html) · [热态 v0.6](summary/openYuanrong_V2.5_热态实验报告_v0.6.html) · [正式结果](artifacts/v2.5/20261201-v25-r1/) · [V2.3/V2.5 对照](artifacts/v2.5/20261201-v25-r1/summary/language-comparison.md) · [构建与采样](function-a-to-b/v2.5/README.md) · [FDR 验收](artifacts/v2.5/20261201-v25-r1/source-analysis/fdr.md) · [先前 Runtime PoC](artifacts/v2.5/20261201-v25-poc/)
