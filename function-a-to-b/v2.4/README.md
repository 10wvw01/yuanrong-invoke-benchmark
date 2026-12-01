# openYuanrong V2.4 — Python A → Go B 跨进程函数调用实验

本目录保存原生 Go Runtime 可行性 PoC。单节点 openYuanrong 0.10.0 可调度 Go 进程，实测 Actor 路径初始化端口为 0，POSIX 路径在 `plugin.Open` 遇到发布二进制的 `runtime/cgo` 包指纹不匹配。详见 [FDR 核查记录](../../artifacts/v2.4/20261201-v24-poc/source-analysis/fdr.md)。

## 复现 Hello 门禁

使用实机 openYuanrong 0.10.0 Python 环境、Go 1.24.1、GCC 和带 `0.10.0` 标签的元戎源码仓库。构建脚本使用该标签的 Go SDK 模块和依赖。以下命令在仓库根目录运行，设置 `GO` 为 Go 1.24.1 可执行文件并将 `yuanrong-mirror` 路径指向源码镜像。

```bash
v=function-a-to-b/v2.4
poc_root=$(mktemp -d)
"$v/go-worker/build.sh" ../yuanrong-mirror "$poc_root/build"
yr start --master --log-dir-prefix "$poc_root/sessions" -s "values.faas_root=\"$poc_root/build\""
info="$poc_root/sessions/yr_current_master_info"
ip=$(sed -n 's/.*local_ip:\([^,]*\).*/\1/p' "$info")
bus=$(sed -n 's/.*bus:\([^,]*\).*/\1/p' "$info")
ds=$(sed -n 's/.*ds-worker:\([^,]*\).*/\1/p' "$info")
export YR_LOG_PATH="$poc_root"
python "$v/poc.py" --server "$ip:$bus" --data-system "$ip:$ds" --mode posix
yr stop --log-dir-prefix "$poc_root/sessions"
```

`--mode unmodified-sdk` 核查公开接口。 `--mode actor-no-libraries` 复现默认链接器问题。 `--mode actor` 在 B 配置 wheel 库路径后检查连接。默认 `--mode posix` 通过同一语言代理配置 Go 初始化及业务处理器。

用 `python function-a-to-b/v2.4/compare_fingerprints.py GORUNTIME PLUGIN_SO` 对照 ELF 包指纹。排查顺序为 Driver 的 `bus` gRPC 端口、Proxy 创建 Request ID、Worker stdout、共享库加载和 Go 插件指纹。 [实机环境与日志](../../artifacts/v2.4/20261201-v24-poc/)

完整实验入口、跨语言数据协议、探针挂载、统计及报告生成等待 Hello、ObjectRef 验收和六边界验证。当前复现命令只运行 PoC。

## C++ Runtime 备用方案

备用方案已通过实机 Hello、实例复用及 10KB→20KB 业务 Smoke。 [代码与复现命令](cpp-fallback/README.md) · [验证证据](../../artifacts/v2.4/20261201-v24-cpp-poc/README.md)
