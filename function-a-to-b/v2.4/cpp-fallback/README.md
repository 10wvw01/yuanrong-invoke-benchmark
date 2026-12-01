# V2.4 C++ Runtime / Go SO 备用方案

调用路径为 Python A → Function Proxy → openYuanrong C++ Worker → Go C ABI。C++ 处理函数通过 `YR_INVOKE` 注册，运行时由元戎调度。C++ 负责 Data System GET、PUT 和引用生命周期，进程内的 Go SO 校验 ASCII、累加 1～20000 并追加 10240 个字符 B。Go 的单次累加结果写入 C ABI 输出槽，独立正确性程序读取该值。Worker 业务处理器不读取或输出累加和。

## 构建与验证

激活现有 openYuanrong 0.10.0 Python 环境，提供 Go 1.24.1、支持 C++17 的 GCC 和 `unzip`。使用官方 0.10.0 Linux x86_64 C++ SDK wheel 中的本机 ELF 和头文件。此处解包到隔离目录，继续使用原有 Python 3.11 SDK。 [0.10.0 安装指南](https://github.com/openeuler-mirror/yuanrong/blob/eb5bd9716f77e8fcf03227255587c5cfef6f1b6c/docs/source_en/deploy/installation.md#install-yuanrong-with-pip)

在目标 Git worktree 根目录执行。省略构建命令的 C++ SDK 参数时，脚本只构建 Go SO 和本地 C ABI 正确性程序。

```bash
v=function-a-to-b/v2.4/cpp-fallback
poc=$(mktemp -d)
sdk=openyuanrong_cpp_sdk-0.10.0-cp39-cp39-manylinux_2_34_x86_64.whl
base=https://openyuanrong.obs.cn-southwest-2.myhuaweicloud.com/release/0.10.0/openeuler/x86_64
curl --fail --location --output "$poc/$sdk" "$base/$sdk"
unzip -q "$poc/$sdk" -d "$poc/wheel"
"$v/build.sh" "$poc/bridge" "$poc/wheel/yr/cpp"
python "$v/prepare_cluster.py" "$poc/cluster" "$poc/wheel/yr" "$poc/bridge"
yr -c "$poc/cluster/config.toml" start --master --log-dir-prefix "$poc/sessions"

mkdir "$poc/driver-logs"
export YR_LOG_PATH="$poc/driver-logs"
info="$poc/sessions/yr_current_master_info"
python "$v/smoke.py" "$info"
python "$v/smoke.py" "$info" --business
yr stop --log-dir-prefix "$poc/sessions"
```

业务 Smoke 使用跨语言 MessagePack 字符串对象，调用只传递引用 ID，C++ SDK 恢复 `ObjectRef<std::string>`。A 在同步 get 返回后恢复输出 ObjectRef，再独立 GET 和校验原对象及新对象。V2.3 Python `Message` 及其嵌套引用封装与这条路径存在协议差异。性能对照需增加相同协议下的控制组，并单独报告 C++ Runtime、跨语言封装及 C ABI 的影响。

## 正式无探针组 G0

在上述隔离部署中，先加 `--preflight` 验证 10 次冷态、10 次热态的业务路径，再使用新的输出目录执行正式采样。正式组共三轮，每轮 10 个独立冷态作业，仅第十个作业保留实例并进入预热与 1000 次热态采样。采集器沿用 V2.3 的预热判据、T0/T1 计时口径和样本标准差。路径预检核查 Function Proxy 日志、Worker ELF 和实例身份。该入口覆盖无探针组，原生探针、专项控制组和完整报告需要独立验收。

```bash
# agent_pid 取上述隔离部署启动日志中的 function_agent PID
proxy_log=$(find "$poc/sessions/latest/logs/function_system" -name '*function_proxy.log')
runtime="$poc/wheel/yr/runtime/service/cpp/bin/runtime"
common=(--master-info "$info" --proxy-log "$proxy_log" --agent-pid "$agent_pid" --cpp-runtime "$runtime")
python "$v/benchmark.py" "${common[@]}" --preflight --output "$poc/preflight"
run="artifacts/v2.4/$(date +%Y%m%d)-v24-r1"
python "$v/benchmark.py" "${common[@]}" --output "$run"
```

## 五阶段诊断 G2

使用与 G0 相同的 C++ Worker 插件。P1/P2 沿用经 SHA-256 核验的 Python ELF 探针及 Request ID。P3/P4 分别是 C++ `FunctionB` 的入口和返回，覆盖 C++ GET、Go 计算及 C++ PUT。G2 以此定义 M04，因此测量边界包括 C++ 包装。通过 Proxy Request ID、A/B PID、运行时身份及串行调用窗口关联，所有阶段统一使用 `CLOCK_MONOTONIC_RAW`。

```bash
sdk=$(python -c 'import yr.fnruntime as m; print(m.__file__)')
python "$v/diagnostics.py" --sdk "$sdk" --worker "$poc/bridge/plugin/libv24_worker.so" \
  --output "$poc/diagnostic-preflight" --preflight -- "${common[@]}"
python "$v/diagnostics.py" --sdk "$sdk" --worker "$poc/bridge/plugin/libv24_worker.so" \
  --output "$poc/diagnostic-basic" -- "${common[@]}"
python "$v/benchmark.py" "${common[@]}" --profile control --output "$poc/basic-control"
```

专项采集在相同入口补充 `--profile function-system`、`--profile data-system` 或 `--profile completion`，并传入 `--cpp-library` 和 `--go-library` 指向本轮 Worker 加载的两个运行时库。专项首轮先用 `--preflight` 核验事件，再以独立输出目录运行正式组。用 `summarize_diagnostics.py G3|G4|G5 VERIFIED_JSONL OUTPUT_CSV` 汇总，缺失与重复事件不计入相应子区间均值。采集器保留每个区间的匹配数与总数。

`benchmark.py --profile control --python-protocol-control` 使用 Python B，匹配 10KB/20KB 的 MessagePack ASCII 数据对象和入参引用 ID。Python B 的 completion 由 Python Runtime 返回嵌套 ObjectRef，C++ 使用其自身的嵌套引用编码，因此这一控制组只匹配数据对象与入参协议。
