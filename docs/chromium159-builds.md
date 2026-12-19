# Chromium 159.0.8154.58 六平台构建

源码目标统一为 `159.0.8154.58`（提交 `dddaafb376caed960222ec039fe068737c3bb2db`），ungoogled core 为 `a0d83e70ad876025e7727266318c9e8d23b98a3b`。

> 状态：补丁只在官方源码上做过逐条回放，**没有编译、链接或运行过**。发布资产、SDK 默认下载和 Docker 标签仍指向旧版本。

## 来源

| 平台 | 平台配置来源 | 构建方式 |
|---|---|---|
| Windows x64 / ARM64 | 官方 `159.0.8154.58-1.1`，`c1ce31f871301152b3f3bd7b298fbdd1bcc03add` | 源码构建，x64 主机；入口 `build-win-{x64,arm64}-159-fresh.yml`，需明确把 `use_upstream_cache` 设为 false |
| macOS x64 / ARM64 | 官方 `159.0.8154.58-1.1`，`74f46527e541c176e5237e8e7069c954211f4ec6` | 恢复 `build/upstream-cache.json` 固定的上游源码和中间产物；缓存过期或身份不符即停止 |
| Linux x64 / ARM64 | 官方 `159.0.8154.58-2`，`30be1fbf9fb2923fd9442c1ace559d5370ebb450` | 源码构建，x64 主机；`use_upstream_cache` 必须为 false |

Linux 不用上游缓存：上游产物写死了它容器里的绝对路径和一份没有记录版本的 Rust，无法在别处安全复用。改用 Chromium 官方的 clang 与 Rust 工具链（其中已含 Crubit），因此 GN 参数覆盖为 `rust_crubit_root = "//third_party/rust-toolchain"`、`added_rust_stdlib_libs = []`。ARM64 在 x64 主机上交叉编译，同时安装 amd64 与 arm64 sysroot。

平台补丁把 `esbuild` 和 `tsc` 写死在 `/usr/bin`。精简源码包里没有它们，`tools/linux159_tools.py` 会按固定哈希下载 Chromium 指定的版本（esbuild 0.28.2、TypeScript 7.0.2），CI 再把它们链接过去；本地构建时脚本只提示命令，不改系统目录。

## 补丁

原 224 个基础补丁及各历史版本清单字节不变。159 有 58 个重基的覆盖补丁，加上各平台附加补丁后：Windows 278、macOS 274、Linux 272。哈希由 `build/patch-selection-159.json` 和 `patches/chromium159/manifest.json` 固定。

```bash
python3 patches/chromium159-verification/verify.py
```

该脚本在官方源文件上依次应用 core、平台和 Chromix 补丁，再完整反向、正向各一遍，六种情形（三平台 × 是否做域名替换）的结果记录在 `patches/chromium159-verification/verified.json`。

`0273` 修正 `0266` 中写错的字符串函数名（首次编译发现），单独追加而不改旧补丁，这样已编译的检查点可以接着用。`0274` 同样追加：网页未设语速时按 1 倍计算（Linux x64 成品实测发现慢了 3 倍）。`0275`、`0276` 让 SOCKS5 UDP 中继真正生效：页面进程原先读不到开关；本构建没有 mDNS，所以走代理时不给网页本机候选地址，避免暴露本机 IP。`0277` 在 Linux 上默认保留软件 WebGL（SwiftShader），159 上游取消了它。`0278`–`0285` 在无头模式和软件渲染时给网页一块按种子随机的显卡。

### 从检查点续编

修复只追加补丁时，`tools/append159_patches.py` 把旧提交的检查点推进到当前补丁列表：旧补丁、源码版本和准备脚本必须逐字节不变，只应用新增补丁，其余文件保留时间戳，Ninja 只重编受影响的部分。改动旧补丁则必须从头编译。

- Linux / macOS：`build-{linux,macos}-{x64,arm64}.yml` 填 `resume_run_id`、`resume_tree_stage`、`resume_attempt` 和完整的 `resume_artifact_ids`；Linux 仍要 `use_upstream_cache=false`，macOS 仍要 `true`。
- Windows：`build-win-{x64,arm64}-159-fresh.yml` 填 `resume_run_id`，自动选该次运行最后一个完整检查点。

## 行为变化

- 不加参数时每次启动都是新的随机指纹，运行期间不变；`--fingerprint=<seed>` 固定，`--fingerprint=off` 关闭。
- 声明的系统与宿主不同时，媒体设备、语音、平台认证器和音频输出按声明的系统回答。
- `font-family: system-ui` 等系统字体关键字按声明的系统解析。
- 单个 `socks5://` 代理下，WebRTC UDP 走代理的 UDP 中继。

取值和限制见 [fingerprint-flags.md](fingerprint-flags.md)。同一浏览器里的多个 context 仍共用一份指纹。

## 尚未验证

- 六个平台的编译、链接和启动，以及 GitHub 上缓存的实际可用性。
- PowerShell 构建脚本（本机没有 `pwsh`）。
- SOCKS5 UDP 中继与真实代理的互通。
