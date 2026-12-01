# openYuanrong V2.2 冷热态嵌套调用实验

在仓库根目录运行。入口复用 V2 日志兼容库，加载已有 0.10.0 Python 3.11 构建。入口核验原生 Runtime 的 SHA-256。探针入口要求既有 tracefs/perf 权限，通过 `sudo -n` 启动独立采集进程。Driver 和 Worker 保持普通用户身份。默认 PID 对应已验证的部署，使用其他同版本部署时须核查服务 PID 和 ELF。

```bash
function-a-to-b/v2.2/run.sh --agent-pid 2991349 --profiles path --rounds 1 \
  --output artifacts/v2.2/<preflight-id>
function-a-to-b/v2.2/run.sh --agent-pid 2991349 \
  --profiles benchmark basic control function-system data-system completion \
  --output artifacts/v2.2/<run-id>
python3 function-a-to-b/v2.2/analysis/analyze.py artifacts/v2.2/<run-id> \
  --preflight artifacts/v2.2/<preflight-id>
```

输出目录须为新路径。采集失败后用原参数加 `--resume`，已完成轮次由 manifest 确认，未完成的轮次保存在 `raw/failed-attempts` 后完整复采。每轮只保留第 10 个冷态作业供预热和热态采样。对象及实例身份校验失败的样本仍保留在作业原始数据内。

`run.sh --verify-loop <new-verification.json>` 在 Driver 中对同一版业务函数逐行核验 1000 次循环，使用实机 Data System 作输入和输出校验。该核验独立于采样。

| Profile | 作用 |
|---|---|
| benchmark | G0，10 冷、1000 热，无原生探针 |
| path | G1，10 冷、10 热，分支和标识预检 |
| basic | G2，两处原生边界与 mmap 业务时间戳 |
| function-system | G3，创建、就绪、消息 ID、接收和执行 |
| data-system | G4，三个连续 PUT 区间与对象 ID 验证 |
| completion | G5，结果发布、取回与等待解除，额外测 Python 反序列化 |
| control | G0-control，10 冷、100 热，用于同轮开销比较 |

正式基线与诊断的样本、轮次及稳定性可通过 `manifest.json` 和 `identity.json` 审核。报告工具使用 Python 标准库。采集入口从经校验的 ELF 生成 `environment/native-symbols.json`。分析端读取本机 `perf-decoded.log`，发布数据包含按请求匹配的结构化事件和用于审核事件数的 A/B 窗口。

本次开销复测与闭合结果见 [中文报告](../../artifacts/v2.2/20261201-v22-r1/summary/report.md) 和 [FDR 执行记录](../../artifacts/v2.2/20261201-v22-r1/source-analysis/fdr.md)。
