# V2.2 无状态函数嵌套调用

从仓库根目录执行。软件准备、部署选择、权限和离线复核的完整步骤见 [复现手册](../../REPRODUCE.md)。

```bash
d=function-a-to-b/v2.2
bash "$d/setup.sh"
bash "$d/preflight.sh"
bash "$d/run_all.sh" --smoke
bash "$d/run_all.sh"
```

入口使用 Python 3.11 与 0.10.0 wheel，核验 Driver 和 Worker Runtime 的 SHA-256。编译并加载 `common/` 的 Data System 日志兼容库。部署 PID 由指定 session 的进程归属确定。只有采集子进程使用既有非交互式提权权限。

| Profile | 用途 |
|---|---|
| benchmark | G0 无原生探针，10 冷、1000 热 |
| path | G1 全路径，10 冷、10 热，仅一轮 |
| basic | G2 两处原生边界与 mmap 时间戳 |
| function-system | G3 创建、就绪、消息 ID、接收和执行 |
| data-system | G4 连续 PUT 区间与对象 ID 验证 |
| completion | G5 结果发布、取回、等待解除和反序列化 |
| control | G2、G4 同轮开销对照 |
| function-control | G3 独立开销对照 |
| completion-control | G5 独立开销对照 |

每个正式诊断和对照组每轮 10 冷与 100 热，三轮正序、逆序、正序。Smoke 每组 1 冷与 2 热。新采集使用独立 Run ID，失败后用原命令加 `--resume`。已有正式数据只在副本中复算。

`probes/` 保存指纹绑定的探针目录与采集脚本。`analysis/` 读取已验证样本、原生窗口和服务日志，输出统计与离线报告。`tests/` 验证业务循环和采集产物。历史数据见 [正式报告](../../artifacts/v2.2/20261201-v22-r1/summary/report.md)。
