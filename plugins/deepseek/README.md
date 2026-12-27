# TrailHistory × DeepSeek Harness

让已接入 TrailHistory 的项目在时间线上看到 DeepSeek 的会话、子代理和验证结果。插件只加载随 TrailHistory 安装的本地桥接模块，版本跟随本机记录器。

## 在 Harness 中安装

1. 先安装 [TrailHistory](https://github.com/Lihaha-aieaaa/TrailHistory/tree/feature/portable-runtime)，登记项目和源码范围，在项目的客户端选项里启用 DeepSeek Harness。推荐 RC.5 build 6 或更新版本。
2. 打开 DeepSeek Harness 的「插件」页，选择从 GitHub 安装，粘贴下面的仓库地址，核对来源后确认启用。若已手工配置本地 bridge.mjs，请保留原接法，或备份并移除那一项后再切换。不要同时注册两次。
3. 若提示重启，重新打开当前配置。在已登记项目里新开会话，让模型运行一项已有测试。检查 TrailHistory 的「最近事件」和时间线里是否出现 DeepSeek 与测试结果。仅看到插件已安装无法证明收到事件。

```text
https://github.com/Lihaha-aieaaa/trailhistory-deepseek-bridge
```

终端用户可指定平时使用的配置，例如 tui。桌面和终端的配置各自独立。

```sh
dsh plugin --profile tui add github:Lihaha-aieaaa/trailhistory-deepseek-bridge
```

需要卸载时可运行 `dsh plugin --profile tui remove trailhistory-deepseek-bridge`。桌面可在插件页停用或卸载。停用插件不会删除 TrailHistory 的来源历史，也不会关闭已有的源码监听器。

## 本机数据范围

- 无第三方依赖、构建脚本、账号、联网调用或自动发布。安装时 Harness 会访问 GitHub。本机 TrailHistory 原有的私有同步设置仍生效。
- 仅从用户目录下的 TrailHistory 安装位置加载本地桥接，不从工作目录寻找可执行文件。支持桌面已选中的本地数据目录。未安装、已卸载、维护中或安装异常时不挂接事件，检查安装后重新加载配置。
- 已接入项目的本地记录器会处理用户输入、客户端报告的模型与父子关系、工具调用、有限的输出片段和退出码。归档前有筛查，不能保证识别全部隐私。请先排除私人目录，勿在输入中粘贴凭据。上层目录只支持符合限制的结构化文件编辑线索，不导入外层提示词。没有明确证据时不推断真实作者。
- 无需授予上传、发布、删除或文件恢复权限。诊断时只分享脱敏后的状态和版本，不要发送配置、密钥、对话或保护副本。

## 开发与验证

本目录与独立仓库的文件一致。运行 `node test.mjs` 可在临时用户目录检查插件加载、路径限制、停用和故障处理。事件路由测试在 TrailHistory 主仓库，运行 `node tests/bridge.mjs python3`。安装完成后还需在已接入的项目验证一次实际事件。

## English

Install TrailHistory locally and enable DeepSeek Harness for a selected project. Paste the GitHub URL above into the Harness plugin installer, enable the bundle and reload the profile. Run a test from that project and verify its receipt in the timeline. Use only one registration per profile. Missing or invalid installations leave recording inactive. This bundle loads the local recorder's bridge and does not publish traces. Existing private synchronization settings still apply.

[Bridge implementation](https://github.com/Lihaha-aieaaa/TrailHistory/blob/feature/portable-runtime/bridge.mjs) · [MITNC-1.1](LICENSE)
