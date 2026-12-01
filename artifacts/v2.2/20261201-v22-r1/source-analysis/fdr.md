# V2.2 FDR 执行记录

路径中的 `$v` 为 `function-a-to-b/v2.2`，`$r` 为 `artifacts/v2.2/20261201-v22-r1`。命令从仓库根执行。

| 阶段 | 完成内容和实际命令 | 关键证据与当前问题 | 验收 |
|---|---|---|---|
| FDR01 | `git log -3 --oneline`、`git switch -c v2.2-benchmark`、`ps -p 2990377,2990379,2990401,2990443,2990894,2991254,2991349 -o pid,ppid,comm`、`nm /proc/2991254/exe /proc/2991349/exe`、`objdump -dC --start-address=0x83420e --stop-address=0x834220 <fnruntime.so>`。读取官方术语、V2/V2.1 实验代码与报告，遍历历史 CSV 与 JSONL。 | 基线 `410498f`，运行版本 0.10.0；参见 environment 中历史读取计数、Build ID、ELF 哈希及机器指令。Proxy、Agent 发布 ELF 均已剥离符号。 | 通过 |
| FDR02 | `$v/run.sh --profiles path --rounds 1 --output artifacts/v2.2/20261201-v22-preflight` | 10 冷、10 热均关联至 B 请求、对象、B 进程。轮转前一份 Proxy 日志补齐一个冷态记录。Actor 入出队尚无独立事件。 | 核心路径通过，队列边界部分核验 |
| FDR03 | 编译/装载沿用 V2 的日志路径兼容层。新增 B 循环、mmap 及探针分组。后续执行 `$v/run.sh --verify-loop "$r/environment/loop-verification.json"` 验证实际业务算法。 | 循环执行 1000 次。保留 P1/P2 机器边界及 P3/P4 业务边界。12 项处置见探针清单与报告。 | 通过 |
| FDR04 | `$v/run.sh --profiles benchmark basic control function-system data-system completion --output "$r"`，包括为修复第三轮进程快照漏读而执行同参数加 `--resume`。 | Benchmark 30 冷、3000 热。G2 30 冷、300 热。同样本五段闭合。SDK 日志显示首次失败样本有独立 Worker B，原始记录及整轮复采证据保留。 | 通过 |
| FDR05 | 初次分组采集后，另执行 `$v/run.sh --profiles completion control --output artifacts/v2.2/20261201-v22-completion-detail-r2`（第三轮因采集脚本退出异常而加 `--resume` 复采）及 `$v/run.sh --profiles function-system control --output artifacts/v2.2/20261201-v22-function-detail`。 | G3 按完整业务消息 ID 测量收发逻辑边界；G5 记录 completion 反序列化。G2–G5 合并开销低于 5%，部分单轮超过。Data Worker 控制消息及 Call ACK 纯传输仍未测。 | 关键专项通过，部分边界未测 |
| FDR06 | `python3 "$v/analysis/analyze.py" "$r"`。核对同样本阶段、原始对象和身份，输出统计、Mermaid、SVG 与离线 HTML。 | sequence-edges.csv 所有横线有可追溯的边界和 Mean 或未测原因。 | 通过 |
| FDR07 | 生成中文实验报告。执行 `git diff --cached --check`、结构化产物验收及敏感信息扫描，独立分支提交；推送结果由 Git 操作回执给出。 | 报告包含五阶段与开销、历史对比、池化参考和未测限制。 | 交付物通过 |

正式样本基线和异常批次保持独立。具体失败保存在 `raw/failed-attempts`。两次精确边界补采取代的诊断结果保存在 `raw/superseded`，未纳入最终专项统计。原始 perf 文件和整份未筛选的 SDK/Data System 日志在采样主机留存。
