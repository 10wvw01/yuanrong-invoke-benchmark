# openYuanrong V2.3 — B函数累加20000次对照实验

命令从仓库根目录执行。下文的 `$v` 为 `function-a-to-b/v2.3`，`$r` 为 `artifacts/v2.3/20261201-v23-r1`。

| 阶段 | 实际操作 | 验收证据 |
|---|---|---|
| FDR01 | 在 `v2.2-benchmark` 快进至 `ff36dff`，取得仓库根目录两份 v0.3 报告。读取 V2.2 正式基线，记录历史目录文件清单和 SHA-256，核对实机 0.10.0、服务 PID、ELF 和探针位置。 | [环境](../environment/host.txt) · [ELF 边界](../environment/probe-boundaries.txt) · [历史保护清单](protected-before.json) |
| FDR02 | `$v/run.sh --profiles path --rounds 1 --output "$r/preflight"`。G1 挂载 54 个原生探针，冷、热各 10 个；代理转发、本地创建、直接执行、对象链和 A 等待由请求、线程或对象 ID 校验。 | [路径分析](path.md) · [预检 manifest](../preflight/manifest.json) |
| FDR03 | 复制 V2.2 完整代码至 V2.3，B 的循环范围改为 1～20000。先提交采集代码，再用 `$v/run.sh --verify-loop "$r/environment/loop-verification.json"` 在实机 Data System 校验每次累加和输出。 | [循环验证](../environment/loop-verification.json) · [采集代码 Commit](../manifest.json) |
| FDR04 | `$v/run.sh --profiles benchmark basic control function-system function-control data-system completion completion-control --output "$r"`。无探针 G0 三轮共 30 冷、3000 热；G2 共 30 冷、300 热，同一样本五段纳秒闭合。 | [采集清单](../manifest.json) · [统计](../summary/summary.csv) · [五阶段](../summary/five-breakdown.csv) |
| FDR05 | G3、G4 和 G5 各三轮 30 冷、300 热，正式 Control 按轮次匹配。以相同配置另运行 `$v/run.sh --profiles data-system control completion completion-control --output "$r/raw/overhead-recheck"`，复核 G4、G5 开销。 | [正式开销](../summary/probe-overhead.csv) · [补采开销](../summary/probe-overhead-recheck.csv) · [补采 manifest](../raw/overhead-recheck/manifest.json) |
| FDR06 | `python3 "$v/analysis/analyze.py" "$r" --preflight "$r/preflight"`，以归档中的已匹配事件窗口做独立复算。79 条时序连线具有实测边界或未测原因。 | [冷热时序证据](../summary/sequence-edges.csv) · [V2.2/V2.3 对照](../summary/loop-comparison.md) |
| FDR07 | `python3 "$v/tests/verify_artifacts.py" "$r"` 通过 5360 个正式及预检样本验收。原 V2.2 入口通过隔离的实机循环验证和 Benchmark smoke。比对前后文件清单及 SHA-256，校验 README 链接和提交范围。 | [验收计数](../summary/verification.json) · [V2.2 独立入口检查](../environment/v22-entry-check.log) · [校验日志](../environment/verification.log) · [完整报告](../summary/report.html) |

V2.2 入口检查使用原脚本及代码，临时工作路径将日志映射至 `raw/v22-entry-check`。检查包含 1000 次累加、1 冷和 2 热，仅作入口验收。专项开销补采、预检及正式数据可由各自 manifest 区分。现场 perf 二进制、全量解码日志、共享内存文件和客户端日志保存在运行主机；归档保留已验证样本、筛选日志、原生事件窗口、统计和报告。

历史校验包含 V2.2 代码、V2.2 数据、根目录 summary、其他历史实验目录及已有 V2.2 release 工作树的两份 v0.3 HTML。可从仓库根执行 `sudo -n /usr/bin/python3 "$r/source-analysis/protected-inventory.py"` 获取相同格式的路径、文件类型、权限和 SHA-256。
