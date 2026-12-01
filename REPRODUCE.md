# openYuanrong V2.2 复现手册

## 主机与依赖

使用 Linux x86_64、glibc 2.34 或更新版本、CPython 3.11、Git、Bash、C/C++ 编译器、binutils、perf 和内核 tracefs。历史主机为 KVM 的 Ubuntu 24.04.4 LTS、Linux 6.8.0-117-generic、2 vCPU、约 3.6 GiB 内存，使用 GCC 13.3、binutils 2.42 和 perf 6.8.12。部署日志和采集目录各预留至少 512 MiB，若在同一文件系统，应为两者分别预算，可用空间建议超过 1 GiB。

以普通账户执行 Driver 和 Worker。采集子进程必须能通过现有授权非交互式使用 perf 和 tracefs。预检实际运行 `sudo -n perf stat`，检查 `uprobe_events` 写权限。采集脚本还会验证绑定的 ELF，挂载后按本次组名清理。使用由主机管理员管理的权限策略，保持现有系统安全设置。

## 安装与部署

```bash
d="$PWD/function-a-to-b/v2.2"
export YR_V22_VENV="$PWD/.venv"
bash "$d/setup.sh"
```

四个 0.10.0 wheel 的来源与 SHA-256 见 [官方 wheel 配置](function-a-to-b/v2.2/common/official-wheels.txt)。实机从预存 wheel 安装，另从官方对象存储逐个下载验证了相同 SHA-256，其他 Python 依赖由配置的索引安装。可通过 `YR_V22_WHEELHOUSE` 指定已有 wheel 目录。驱动与部署中使用的 Runtime 均须匹配 SHA-256 `520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a`，Build ID 为 `136ebd8bcfab1951fb44700c50d67df6e035bde7`。服务 ELF 的历史指纹见 [正式 manifest](artifacts/v2.2/20261201-v22-r1/manifest.json)。[openYuanrong 官方安装指南](https://docs.openyuanrong.org/zh-cn/latest/deploy/installation.html)

已有同一账户启动的单节点主机进程部署可直接复用。使用 `YR_V22_SESSION` 或 `--session` 指定带有 `session.json` 的目录，默认 `/tmp/yr_sessions/latest`。显式 PID 必须匹配该部署的角色，可用 `--agent-pid`、`--proxy-pid`、`--master-pid`、`--data-worker-pid`。选择自定义 session 时还须按部署配置 SDK 使用的 `YR_SERVER_ADDRESS`、`YR_DS_ADDRESS`，避免 SDK 连接默认部署。部署主机只运行本次测试的 Worker 作业，Runner 会检查 Agent 下的新进程是否为预期的一对实例。

在专用实验主机，可用 `bash "$d/setup.sh" --start` 安装并执行 `yr start --master`。可用 `YR_V22_DEPLOY_DIR` 调整部署日志根目录，并按脚本提示设置 session。此路径已核对 0.10.0 CLI 参数，全新部署实测状态见 [验收记录](REPRODUCE-VERIFICATION.md)。

## 预检、Smoke 与完整实验

```bash
bash "$d/preflight.sh" --output-parent "$PWD"
bash "$d/run_all.sh" --smoke --output "$PWD/runs/smoke-v22"
bash "$d/run_all.sh" --output "$PWD/runs/formal-v22"
```

输出目录为新路径。省略 `--output` 会生成新的 Run ID。用 `YR_V22_CLIENT_LOGS` 配置普通用户可写的客户端日志目录。默认位于 `${XDG_STATE_HOME:-$HOME/.local/state}/yuanrong-v22/client-logs`。以原命令、原输出路径和原采样模式加 `--resume` 恢复。Runner 跳过 manifest 中已完成的轮次，未完成批次移入 `raw/failed-attempts/`，整轮重采。

完整实验每轮 Benchmark 采 10 冷与 1000 热，各诊断和控制组采 10 冷与 100 热，共三轮，另做一次 10 冷与 10 热路径预检。仅每轮最后一个冷态作业保留用于 20～50 次预热和后续热采样。连续两组各五次的中位数差不超过 5%，最近十次均落在总体中位数的 0.5～2 倍范围。预热在统计外，达到 50 次仍不稳定会记录并使验收失败。Smoke 每个 profile 采 1 冷与 2 热。

## 单项实验

```bash
mkdir -p "$PWD/runs"
bash "$d/run.sh" --verify-loop "$PWD/runs/loop-check.json"
bash "$d/run.sh" --profiles path --rounds 1 --output "$PWD/runs/path-check"
bash "$d/run.sh" --profiles benchmark basic control function-system function-control data-system completion completion-control --rounds 3 --output "$PWD/runs/capture"
python3 "$d/analysis/analyze.py" "$PWD/runs/capture" --preflight "$PWD/runs/path-check"
python3 "$d/analysis/state_report.py" "$PWD/runs/capture"
```

路径预检、Benchmark、G2 五阶段、G3 函数系统、G4 数据系统、G5 调用结果的设计见 [子工程](function-a-to-b/v2.2/README.md)。G2/G4 使用同轮 `control`，G3/G5 各有专用无探针 control。均值开销按同轮或同组合并的控制均值计算。

## 正式数据离线复核与报告

```bash
sha256sum --quiet -c SHA256SUMS
copy=$(mktemp -d)
cp -a artifacts/v2.2/20261201-v22-r1 "$copy/"
r="$copy/20261201-v22-r1"
python3 "$d/analysis/analyze.py" "$r" --published-only
python3 "$d/tests/verify_artifacts.py" "$r"
python3 "$d/analysis/state_report.py" "$r"
```

分析会重写副本的派生事件和报告。公开归档包含筛选后的原生事件窗口与服务日志，可重算正式统计。现场的完整 `perf.data`、未筛选的全系统事件流和全部客户端日志仍需访问采集主机。浏览器可直接打开新输出下的 `summary/report.html`、`summary/cold-report.html` 和 `summary/hot-report.html`，时序 SVG 嵌入 HTML，同目录也有 Mermaid 源文件。根目录 [summary](summary/) 保留原 v0.3 报告。

## 验收与常见故障

| 现象或门禁 | 核查方式 |
|---|---|
| ELF 指纹不符 | 核对 wheel 及 Worker 部署的 Runtime，其他构建须独立验证探针偏移和取参 |
| PID 不匹配 | 检查 session 路径、部署状态、Driver/Worker 账户以及 SDK 连接地址 |
| perf 或 tracefs 检查失败 | 从预检 JSON 和 `perf-record.log` 定位既有权限、内核挂载及 perf 错误 |
| 冷态进程树或热态预热验证失败 | 查看对应作业 `identity.json` 与 manifest，保持其他作业与采集隔离，再按原模式重采 |
| 样本与时间戳 | 正式 Benchmark 30 冷和 3000 热，每个诊断组 30 冷和 300 热，检查五阶段逐样本纳秒闭合 |
| 业务、关联和采集 | 验证 1000 次循环、对象身份、进程隔离、冷热路径、探针命中、丢失和清理 |
| 开销 | 使用原对照组公式，分别报告冷热态的合并均值开销，目标 5% |
| 报告 | 核查统计、逐连线 CSV、完整 Mermaid/SVG 和冷热态独立 HTML |

Smoke 通过后进入正式采样。最终以 [复现验收记录](REPRODUCE-VERIFICATION.md) 的逐项结论为准。
