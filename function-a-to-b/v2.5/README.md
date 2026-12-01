# openYuanrong V2.5 — Golang A → Golang B 跨进程函数调用实验

V2.5 修复版已完成正式采样。未修改的 0.10.0 Go 源码共同构建可完成 Go Driver → Go A → Go B 的跨进程 Hello。完整业务需要 Go POSIX completion 发布补丁，故正式结果的范围为使用补丁的 Go 语言栈与 V2.3 Python 语言栈对照。

## 构建和运行

使用 Linux amd64、Go 1.24.1、GCC、GNU binutils 和实机四个 0.10.0 wheel。构建脚本从源码仓库的固定 0.10.0 提交提取 `api/go` 和依赖锁定文件。Runtime、插件和 Driver 共用同一个模块工作目录、Go 工具链和 CGO 配置。下面从本目录执行。将示例路径替换为本机已安装的 SDK、源码和工具链位置。

```bash
export GO=/path/to/go1.24.1/bin/go
export CC=gcc
export YR=/path/to/venv/bin/yr
source_repo=/path/to/yuanrong-source
service=/path/to/venv/lib/python3.11/site-packages/yr/runtime/service
work=$(mktemp -d /tmp/yr25-build.XXXXXXXX)

./build.sh "$source_repo" "$service" "$work/stock"
python3 compare_fingerprints.py "$work/stock/service/go/bin/goruntime" "$work/stock/plugin/hello.so"
./run.sh "$work/stock"

YR_V25_PATCHED=1 ./build.sh "$source_repo" "$service" "$work/patched"
python3 compare_fingerprints.py "$work/patched/service/go/bin/goruntime" "$work/patched/plugin/hello.so"
YR_V25_PATCHED=1 ./run.sh "$work/patched"
"$GO" tool objdump -s '^yuanrong.org/kernel/runtime/worker.loopTotal$' "$work/patched/plugin/hello.so"
```

`build.sh` 将自建 Go Runtime 和原 wheel 的 `libcpplibruntime.so` 放入隔离的运行目录。`run.sh` 通过 CLI 配置项覆盖 Proxy 和 Agent 的 `runtime_dir`，注册 A/B 本地函数元数据，并从新会话查询 Function Proxy 和 Data System 地址。脚本退出时停止该会话，日志保留在输出的 `GO_POC_SESSION` 目录。元戎随 wheel 提供的 Python CLI 用于部署和停止服务。Driver、A、B、对象读写和诊断都由 Go 实现。

- `driver/main.go` 负责独立 Driver 初始化、调用、进程身份验证和修复版复用检查。
- `worker/` 包含 Hello 和 10KB→20KB 业务。`poc/` 包含官方 SDK 调用、POSIX 结果帧和单调原始时钟适配。
- `patches/` 是独立的 Go POSIX 修复补丁，默认构建保持上游源码。
- `compare_fingerprints.py` 静态核对共有 Go ABI 指纹，实际加载由 Worker 日志和闭环结果验证。

## 修复版采样和报告

以下命令也从本目录执行。路径预检用两个经库指纹锁定的原生探针、Go mmap 和 Request ID 核验。正式采集的独立 Go 作业负责调度、回收、预热及写入原始记录。探针需要可访问 perf 和 tracefs 的权限。

```bash
export YR_V25_PATCHED=1
mkdir "$work/path"
./probes/record-path.sh "$work/patched/service/go/bin/libcpplibruntime.so" \
  "$work/path" ./run.sh "$work/patched" "$work/path"
python3 analysis/verify_path.py "$work/path"
./run.sh "$work/patched" --smoke "$work/smoke"
mkdir "$work/formal"
./run.sh "$work/patched" --formal "$work/formal/raw"
```

创建正式结果目录后再运行 `--formal`，原始输出目录本身须为新路径。此处 `"$work/formal"` 是结果根目录。场景组按 V2.3 正序、逆序、正序运行，单组失败时保留诊断目录并从该组首个冷态作业复采。正式路径包含 24 个组轮次。正式采集各组每轮均为 10 冷、50 次固定预热和 1000 热。第 50 次后按原稳定判据验收。预热独立记录。正式采集因环境故障中断时，可用 `--resume` 指向已有原始输出目录，从下一组继续。

离线汇总从仓库根目录运行。根据核验结果选择超过 5% 的组做独立开销复核。

```bash
project=function-a-to-b/v2.5
run=artifacts/v2.5/20261201-v25-balanced
python3 "$project/analysis/summarize.py" "$run/raw" "$run/summary"
python3 "$project/analysis/report.py" "$run"
```

如从新实验生成两份报告，先固定真实采集代码与结果 Commit，再给 `analysis/report.py` 同时传递 `--code` 和 `--result`。生成器读取 `summary/` 中的最高版本号，冷、热报告共用递增 0.1 的新版本，并以独占创建方式保存。V2.3 基线 CSV 和 CSS 由 Git 固定提交提供，浅克隆需先获取基线历史。V2.3 基线 CSV 和 CSS 由 Git 固定提交提供，浅克隆需先获取基线历史。统计使用逐样本闭合及 Type 7 百分位。G3/G4/G5 采用 Go 可核实的专项边界，单组件传输、原生对象服务内部 RPC 等未测区间见时序及 FDR。

[正式结果](../../artifacts/v2.5/20261201-v25-balanced/) · [冷态 v0.9](../../summary/openYuanrong_V2.5_冷态实验报告_v0.9.html) · [热态 v0.9](../../summary/openYuanrong_V2.5_热态实验报告_v0.9.html) · [实机 PoC](../../artifacts/v2.5/20261201-v25-poc/)
