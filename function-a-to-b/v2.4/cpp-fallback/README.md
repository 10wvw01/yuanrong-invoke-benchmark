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
