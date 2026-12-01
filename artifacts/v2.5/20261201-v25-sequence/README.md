# V2.5 时序图补采

在隔离部署中使用 G3 原生探针和 Go Sequence 时间戳补采 10 个冷态及 10 个热态样本。按 Request ID 关联调用，经 B Instance ID 关联冷态创建请求，并检查 PID、Runtime ID 和事件顺序。日志的实时时钟通过每个样本前后的墙钟与 RAW 时钟锚点转换。最大时钟锚点误差界为 3914 ns。

两份图原先的 19 处未测连线均有对应实测区间。图中列明每个补采区间的起止边界。Proxy 发送至 B 回调包含 Runtime 准备，B 执行完成日志至 Proxy 收到 CallResult 包含结果提交，Driver 外层调用和 T1 后返回区间也包含各自标注的工作。相互重叠的区间应独立阅读。端到端 KPI 与 M01～M05 仍引用原正式实验。

`audited-edges.jsonl` 保存逐样本边界、标识和所用日志行。用归档的日志和原始采样记录可重建 CSV 和两份 SVG。从仓库根目录执行：

```bash
d=artifacts/v2.5/20261201-v25-sequence
python3 function-a-to-b/v2.5/analysis/sequence_supplement.py "$d" \
  artifacts/v2.5/20261201-v25-balanced/summary/sequence-edges.csv "$d/logs" --year 2026
```
