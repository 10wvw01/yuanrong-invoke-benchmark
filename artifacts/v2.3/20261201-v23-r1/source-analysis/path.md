# openYuanrong V2.3 调用路径核验

V2.3 沿用 V2.2 的源码映射和探针位置。本次采集使用实机 0.10.0 部署，预检实际挂载的探针数见 capture.json。组件术语、源码入口和历史映射见 [V2.2 源码分析](../../../v2.2/20261201-v22-r1/source-analysis/path.md)。

| 边界 | V2.3 预检结果 | 实机证据 |
|---|---|---|
| 冷态创建、就绪与 Invoke | 10 个冷态实测命中本地实例创建。Create 与 Invoke 通过 B 实例关联。 | [G1 结构化事件](../preflight/path-verification/round-1/events.jsonl) |
| Function Proxy 转发 | 冷、热各 10 个样本关联至 B 请求和结果。 | [G1 已验证样本](../preflight/path-verification/round-1/verified-samples.jsonl) |
| B 直接执行 | 冷、热各 10 个样本命中 inline、内建执行器、并发度 1；B 接收和业务线程一致。 | [原生事件窗口](../preflight/path-verification/round-1/native-window.jsonl) |
| Data System 对象链 | 冷、热各 10 个样本验证业务对象 GET、PUT 及 completion 写入和取回；回收期日志单列。 | [Data Worker 引用计数](data-worker-object-matches.log) |
| A 等待与五阶段闭合 | 冷、热各 10 个样本命中阻塞分支并完成纳秒闭合。 | [验收计数](../summary/verification.json) |

P1 映射至原生请求提交入口，P2 映射至实际调用 `FSClient::InvokeAsync` 的指令。ELF 加载段、反汇编、服务符号检查及实际二进制 SHA-256 分别记录在 [探针边界](../environment/probe-boundaries.txt) 和 [运行清单](../manifest.json)。Actor 入出队、套接字传输、Data Worker 逐对象服务端 RPC 保留未测状态。
