# openYuanrong V2.5 — Golang A → Golang B 跨进程函数调用实验

V2.5 当前交付的是实机可行性 PoC。使用未修改的 0.10.0 Go 源码共同构建 POSIX Runtime 和业务插件后，独立 Go Driver 可以通过 Function System 调用 Go A，Go A 再异步调用另一个进程里的 Go B 并同步获取 completion。完整的嵌套输出引用需要对 Go POSIX completion 发布路径打补丁。严格对照的正式采样停在这一门禁。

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

两条执行命令均为 PoC。V2.5 暂无正式采样驱动、五阶段探针套件或 v0.6 报告生成入口。V2.3 的原始采集和离线工具仍在原目录。

[实机证据与清单](../../artifacts/v2.5/20261201-v25-poc/) · [FDR 验收](../../artifacts/v2.5/20261201-v25-poc/source-analysis/fdr.md)
