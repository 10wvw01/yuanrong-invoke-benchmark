# V2.2 独立交付验收记录

**交付状态为待验收，当前部分可复现。** 已完成独立代码验证、公开归档离线复算和复用已有部署的实机 Smoke。三轮正式实机采集及对应 Gate 6 尚未完成。

## 环境与版本

Ubuntu 24.04.4 LTS、Linux 6.8.0-117-generic、x86_64、KVM、AMD EPYC 9754、2 vCPU。GCC 13.3、binutils 2.42、perf 6.8.12。独立 worktree 为 `/dev/shm/yuanrong-v22-release`，新建 CPython 3.11 虚拟环境为 `/dev/shm/v22-venv`。复用现有单节点主机进程部署，新增测试使用独立客户端日志和 Run 目录。

采集时工作树从 `ff36dff83c6f2821b0c20417970a390d0f3c8041` 建立，Smoke 使用提交前的交付工作树。原正式数据基线为 `0c9e95575fce80862771196aa5d86d3c29118935`。Driver 与 Worker Runtime SHA-256 为 `520438c67a65b9cb1e6fe5732e9b12880a16ff59b332da06d8a144565cdea64a`，Build ID 为 `136ebd8bcfab1951fb44700c50d67df6e035bde7`。从官方对象存储下载的四个 wheel 流式 SHA-256 均与安装使用的预存 wheel 一致。

## Gate

| Gate | 结果 | 证据 |
|---|---|---|
| 1 工程独立性 | 通过 | 删除旧目录后的 worktree 可解析 Python、Shell、JSON 并导入公共模块。基础和新增探针配置与交付基线逐字节一致，record 分组定义不变。历史统计从源提交和源 SHA-256 重新计算后一致。 |
| 2 正式数据离线复核 | 通过 | `--published-only` 在副本复算 5360 个样本和 79 条时序连线。端到端、五阶段、冷态启动、专项、探针数量、开销、逐连线 CSV 逐字节一致。路径参与结果一致，重新生成的历史组件表在缺少结构化服务 PID 时引用原运行记录。失败列表的遍历顺序可能不同。整机未筛选的原始 perf 数据不在公开归档内。 |
| 3 环境独立性 | 部分通过 | 新 venv 安装、四包版本、Driver/Worker ELF、进程 PID、Data Worker 连通性、日志目录和非交互式 perf/tracefs 实测通过。全新系统部署未执行。|
| 4 实机 Smoke | 通过 | `smoke-independent-2` 在新 venv 复用已有部署采集。业务校验、进程隔离、冷态创建、热态复用、1000 次循环和样本校验通过。G2/G3/G4/G5 各 1 冷、2 热并逐样本精确闭合。路径验证也为 1 冷、2 热。共 27 条样本，79 条时序连线，两份独立离线 HTML 与综合报告生成成功。手工读取 tracefs 未发现本次探针残留。 |
| 5 三轮正式实机 | 未通过 | 执行完整入口后在容量检查阶段退出，部署日志目录所在根盘可用 6,623,232 字节；新虚拟环境使用的 tmpfs 余量也低于为正式采集预留的容量。没有启动正式采样，无正式 Run ID 或有效正式复现样本。 |
| 6 正式复现产物 | 未验证 | Smoke 产物通过验收。三轮样本、正式开销和正式报告尚待重跑。 |

同一部署的正式历史路径预检实际挂载 46 个原生点，新 Smoke 的当前配置候选合计并实际挂载 54 个。G2/G3/G4/G5 实挂分别为 2、17、7、18 个。历史正式归档保持原样。

## 已执行命令

```bash
d=function-a-to-b/v2.2
export YR_V22_VENV=/dev/shm/v22-venv
export YR_V22_CLIENT_LOGS=/dev/shm/v22-client
export TMPDIR=/dev/shm
YR_V22_WHEELHOUSE=/home/ubuntu/codes/openyuanrong/.wheelhouse PIP_NO_CACHE_DIR=1 bash "$d/setup.sh"
bash "$d/preflight.sh" --output-parent /dev/shm
bash "$d/run_all.sh" --smoke --output /dev/shm/v22-live/smoke-independent-2
bash "$d/run_all.sh" --smoke --resume --output /dev/shm/v22-live/smoke-independent-2
bash "$d/run_all.sh" --output /dev/shm/v22-live/formal-blocked
python3 "$d/analysis/analyze.py" /dev/shm/v22-offline/20261201-v22-r1 --published-only
python3 "$d/tests/verify_artifacts.py" /dev/shm/v22-offline/20261201-v22-r1
python3 "$d/analysis/analyze.py" /dev/shm/v22-live/smoke-independent-2
python3 "$d/tests/verify_artifacts.py" /dev/shm/v22-live/smoke-independent-2
python3 "$d/analysis/state_report.py" /dev/shm/v22-live/smoke-independent-2
sha256sum --quiet -c SHA256SUMS
```

Smoke 初次尝试定位并修复了跨虚拟环境的 Runtime 路径、业务模块序列化和新增控制组离线识别的问题。最终采集与离线产物校验分步通过。完整产物临时保存于上述 Run 目录，`/dev/shm` 的文件在重启后丢失。

## 原正式实验与实机 Smoke

两次运行的样本规模与机器负载不同。下表用于记录结果，不用于判定正式性能、尾延迟或探针开销达标。正式复现列均待采。

| 指标 | 原正式实验 | 实机 Smoke | 差值 |
|---|---:|---:|---:|
| 冷 · Benchmark MEAN (ms) | 248.288028 | 286.211558 | +37.923530 |
| 冷 · Benchmark P50 (ms) | 249.322886 | 286.211558 | +36.888673 |
| 冷 · Benchmark P95 (ms) | 260.076840 | 286.211558 | +26.134718 |
| 冷 · Benchmark P99 (ms) | 263.746035 | 286.211558 | +22.465523 |
| 热 · Benchmark MEAN (ms) | 11.095817 | 13.721961 | +2.626145 |
| 热 · Benchmark P50 (ms) | 10.740896 | 13.721961 | +2.981066 |
| 热 · Benchmark P95 (ms) | 13.517492 | 14.496270 | +0.978777 |
| 热 · Benchmark P99 (ms) | 17.661788 | 14.565097 | -3.096691 |
| 冷 · M01 Mean (ms) | 2.246110 | 2.370596 | +0.124486 |
| 冷 · M02 Mean (ms) | 175.570377 | 228.872520 | +53.302143 |
| 冷 · M03 Mean (ms) | 63.718842 | 64.731210 | +1.012368 |
| 冷 · M04 Mean (ms) | 4.810331 | 6.561528 | +1.751197 |
| 冷 · M05 Mean (ms) | 5.893822 | 6.521162 | +0.627340 |
| 热 · M01 Mean (ms) | 1.255911 | 1.145377 | -0.110535 |
| 热 · M02 Mean (ms) | 0.077053 | 0.099006 | +0.021953 |
| 热 · M03 Mean (ms) | 2.325733 | 2.935365 | +0.609632 |
| 热 · M04 Mean (ms) | 2.975688 | 2.964647 | -0.011040 |
| 热 · M05 Mean (ms) | 4.505211 | 5.078717 | +0.573506 |
| 冷 · T0 至 B 入口 Mean (ms) | 241.535330 | 295.974326 | +54.438996 |
| 冷 · T0 至 B PUT 完成 Mean (ms) | 246.338796 | 302.527505 | +56.188709 |
| 冷 · T0 至 T1 Mean (ms) | 252.239483 | 309.057016 | +56.817533 |
| 热 · T0 至 B 入口 Mean (ms) | 3.658698 | 4.179748 | +0.521050 |
| 热 · T0 至 B PUT 完成 Mean (ms) | 6.627435 | 7.139416 | +0.511981 |
| 热 · T0 至 T1 Mean (ms) | 11.139596 | 12.223112 | +1.083516 |
| 冷 · G2 开销 (%) | 0.39 | 19.65 | +19.26 |
| 冷 · G3 开销 (%) | 3.67 | -0.38 | -4.05 |
| 冷 · G4 开销 (%) | 2.59 | 7.43 | +4.84 |
| 冷 · G5 开销 (%) | 2.63 | 3.10 | +0.46 |
| 热 · G2 开销 (%) | -1.85 | 0.95 | +2.80 |
| 热 · G3 开销 (%) | -1.55 | 47.91 | +49.46 |
| 热 · G4 开销 (%) | -0.49 | -5.57 | -5.08 |
| 热 · G5 开销 (%) | 4.47 | -5.91 | -10.39 |

组件路径验证中，原正式预检为 10 冷、10 热，Smoke 为 1 冷、2 热。两批的 Proxy 转发、B 同线程直接执行、completion PUT/GET 及阻塞证据分别覆盖各自的全部预检样本。Smoke 的高开销点须以三轮正式样本复测后分析。
