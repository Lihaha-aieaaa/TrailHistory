# TrailHistory × DeepSeek Harness

把已登记项目的 DeepSeek 主会话、子代理、文件变化和验证结果放到 TrailHistory 的本地时间线上。需要先安装 [TrailHistory](https://github.com/Lihaha-aieaaa/TrailHistory/tree/feature/portable-runtime)，选定项目和源码范围。推荐 DSH CLI。桌面聊天新会话的端到端验收尚未完成。已有权限可保留或撤销。要启用 CLI 桥接，在已登记的项目根目录运行 `trail-history clients --enable deepseek`。同一项目的接收权限不能逐一分开 CLI 和桌面事件。

## 安装与更新

**在支持「发现」的客户端安装。** 在 Harness「插件 → 实验性插件」启用「自定义插件索引」，打开「发现 → 添加索引源」。支持 Git 索引的客户端直接粘贴下面的仓库地址。

```text
https://github.com/Lihaha-aieaaa/trailhistory-deepseek-bridge
```

如果客户端只接受 JSON，请粘贴以下地址。

```text
https://raw.githubusercontent.com/Lihaha-aieaaa/trailhistory-deepseek-bridge/main/index.json
```

1. 在「发现」打开 TrailHistory，核对仓库、版本和提交，确认安装并启用。桌面与终端的配置相互独立。
2. 有新版本时刷新同一索引，在已安装的插件里核对并确认更新。需要重启时，先等主会话、子代理和测试结束，再按提示重启当前配置。插件不会自行联网下载、静默替换或重启 Harness。
3. 在已登记项目中运行已有测试，例如 `node --test`。检查「最近事件」和时间线里的模型、测试名称及退出码。安装成功只表示插件已加入，仍需核对事件。

**以前装过的用户**　若已使用手写 YAML 引用本机 `bridge.mjs`，可保持原接法，桥接逻辑随主程序更新。切换前请备份配置，只撤下旧注册项，避免重复记录。用普通 GitHub 地址直接安装的版本没有固定到提交，Harness 可能不提供更新按钮。等所有任务结束，在插件页移除该组合包，再从「发现」安装一次。保留 TrailHistory 本体、项目与数据目录。

**终端**　在 [index.json](index.json) 中选择目标版本的 `source.commit`。以下命令中将 `COMMIT` 换成完整 40 位提交号，以下命令针对 `dsh headless`。如果实际使用其他入口，请先确认对应的配置名称。首次安装、从普通链接切换或切换到新版本可用同一条命令。改用「发现」可避免手动填写提交号。

```sh
dsh plugin --profile headless add 'github:Lihaha-aieaaa/trailhistory-deepseek-bridge#COMMIT'
```

按需卸载可用 `dsh plugin --profile headless remove trailhistory-deepseek-bridge`。安装、升级和卸载都由 Harness 的插件管理器执行。支持热重载的版本在目标安装失败时会尝试恢复旧版本。恢复失败时，在网络恢复后从索引选择先前的固定版本并核对当前配置。不要删除项目、归档或原始对话。

## 更新期间的记录

- 插件只连接本机已安装的记录器。更新插件不会迁移或清空已有留档、提示词、设置和文件保护副本。项目源码监听器独立运行，仍按原有范围和合并间隔工作。
- 主程序 **RC.5 build 7 起**，正常卸载时等待已经收到的事件写入。若轮次仍在进行，协作树标注「桥接可能有缺口」，搜索 `bridge-gap` 可定位。标记不代表任务失败。恢复时仅按客户端报告的会话与轮次继续关联，不根据时间猜测作者或补造退出码。
- 重载窗口内尚未送达的事件、强制退出和断电可能造成遗漏，也可能来不及标记。升级后先看最后一条测试与文件变化，需要时重新运行验证。没有连续性保证。旧版记录器要先升级主程序并重启对应配置才能获得上述保护。
- 操作与升级限制见 [Harness 索引说明](https://deepseek-harness.github.io/deepseek-harness/guide/plugin-market) 与 [插件管理器](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/boot/plugin-manager/README.md)。

## 给执行模型的提示词

在目标项目的时间线上点「复制协作提示词」，或让模型先读[执行指南](https://github.com/Lihaha-aieaaa/TrailHistory/blob/feature/portable-runtime/AGENT_GUIDE.md)。例如 DSH CLI 只负责分工而 Codex CLI 改了代码，子代理按自己的改动填写 `client=codex`、`role=subagent`。主模型汇总已确认的结果，说明哪些检查由它亲自复测，再给出一项下次可验证的改进建议。命令启动失败时不要编造子代理或退出码。

## 数据范围

- 无第三方依赖、安装脚本或自动发布。安装及刷新索引由 Harness 访问 GitHub。已开启的 TrailHistory 私有同步仍按原设置运行。
- 只从本机用户目录的 TrailHistory 安装位置加载桥接模块，不从工作目录找程序。未安装、已卸载、维护中或异常时，修复后须重新加载配置。
- 已启用的项目会处理用户输入、客户端报告的模型与父子关系、工具调用和退出码。桥接不采集助手回复、思考块或整个上下文。TrailHistory 主程序 RC.5 build 11 开发版只将受限的测试计数从工具输出交给记录器，旧版可能传递部分输出到本机记录器。筛查不能识别全部隐私。请先排除私人目录，勿在输入中粘贴凭据。上层目录只支持符合限制的结构化文件编辑线索，不导入外层提示词。
- 无需授予上传、发布、删除或文件恢复权限。诊断时请勿分享密钥、配置、对话或保护副本。

## English

Install TrailHistory first. Use the headless profile for DSH CLI. A fresh desktop chat still needs end-to-end verification. Enable the bridge for a selected project only. In Plugins, enable Custom plugin indexes and add the repository or raw JSON URL above in Discover. Verify the repository and pinned commit before confirming an installation or update. Finish live turns before reloading. Older unpinned installs can switch once via Discover. Keep a single registration per profile. Check a real test event after the upgrade. The local recorder preserves existing history. During a reload some events may be missing. With build 7 or later search for `bridge-gap` in the collaboration tree. No trace publishing is included.

## 开发与验证

本目录与主仓库的 `plugins/deepseek` 保持一致。`node test.mjs` 在临时用户目录验证加载、权限、停用和重载。在主仓库运行 `node tests/bridge.mjs python3` 可测试事件路由。主仓库开发版可用 `python3 -IB tests/harness.py` 在临时账号中验证 headless 插件安装、接收事件、重复注册和卸载。发布时先提交插件代码，再把该次不可变的提交写入索引，保存旧版本以便回退。

[事件处理模块](https://github.com/Lihaha-aieaaa/TrailHistory/blob/feature/portable-runtime/bridge.mjs) · [MITNC-1.1](LICENSE)
