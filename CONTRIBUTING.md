# 参与 TrailHistory 开发

文档改进、可复现的问题和小范围修复都欢迎。提交前请阅读[许可条款](LICENSE)。可能泄露数据或绕过授权的问题请按[安全报告指引](SECURITY.md)私下反馈。

## 第一次运行

在可信的完整源码目录运行。准备 Python 3.10 或更新版本、支持 `git init -b` 的 Git 和支持 `dir` 的 [Gitleaks](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1)，把三个命令加入 `PATH`。CI 使用 Python 3.13 和 Gitleaks 8.30.1。以下快检无需安装 TrailHistory、登录账号、配置模型或执行 `pip install`。

```sh
python3 -IB dev.py
```

Windows 可用 `py -3.13 -IB dev.py`。如提示缺少依赖，在同一终端核对 `git --version` 和 `gitleaks version`。

默认快检核对发行信息、提示词隐私、质量报告和源码选择。涉及留档的测试使用临时账号目录、合成项目和本地 Git。请勿在源码目录创建真实的 `settings.json`。测试隔离不能防止恶意代码，运行外来分支前请先审阅改动。

## 定位问题

以质量报告为例，修改前先复现，修改后用同一条命令检查。可以指定模块、类或单个用例。

```sh
python3 -IB dev.py test_quality.Signals
python3 -IB dev.py test_quality test_privacy
```

从 RC.9 起，完整测试、加密备份与真实客户端脚本需要 PyNaCl。完整桌面包已带对应平台的依赖。源码测试请使用独立的 Python 3.13 环境。示例中的虚拟环境位于项目外，Windows 对应的解释器在 `Scripts` 中。

```sh
python3.13 -m venv ../trailhistory-env
source ../trailhistory-env/bin/activate
python3 -IB -m pip install --require-hashes --only-binary=:all: -r requirements-backups.txt
python3 -IB dev.py test_vault test_vault_jobs test_reader_turns
```

macOS 完整回归用 `python3 -IB test_suite.py`。改动客户端桥接、安装器或重放流程时，请参考[开发和许可](README.md#开发和许可)选择对应测试。

### 日常检查与发布验收

推送到 `feature/portable-runtime` 或提交 PR 会在 Linux 上运行 Quick checks。每次都保留默认快检，并验证拒录、隐私拦截、项目隔离、范围变更、备份撤权、独立恢复、发送回执和清理中断恢复。使用固定版本的 Gitleaks 和经哈希校验的备份依赖。日志中的 `Daily checks` 显示本次范围。

| 变更 | 追加的检查 |
| --- | --- |
| 仅修改根目录四份指南（docs） | 无 |
| 图标、语言、主面板或指定的界面测试（ui） | 配色、语言模板、复核面板。主面板还会检查客户端授权、讨论关联和健康状态 |
| 其他改动（extended） | 界面检查和 Linux、Windows 发布时共用的回归清单，在 Linux 上执行 |

以 `ci_checks.py` 的文件清单为准，混合改动取较大范围。比较整个推送或 PR，改名同时检查新旧路径。找不到基准或差异为空时走 extended。安装上面的备份依赖后，可用 `python3 -IB dev.py --ci-base "$(git rev-parse HEAD^)"` 检查最近一次提交。只比较已提交内容。

准备发布时，核对候选提交后执行以下命令。只把候选提交快进推送到专用验收分支，无需修改 `main`、打标签或创建版本。

```sh
git push origin HEAD:refs/heads/ci/release
```

核对 [Portable archive checks](https://github.com/Lihaha-aieaaa/TrailHistory/actions/workflows/portable.yml) 的提交 SHA 与候选一致。完整验收包含三端安装包、桌面、旧版升级、客户端回环、NixOS、六向源码重放和独立讨论恢复。只使用这次完整验收通过的安装包。候选有改动时重新推送，原提交重试可在 Actions 重跑失败任务。验收不会自动发布、上传个人轨迹或替换本机程序。

### 原始讨论与客户端

先用合成原件核对读取范围、校验摘要和撤权。涉及共享解析器时一并回归投稿转换。

```sh
python3 -IB dev.py test_discussion test_discussion_clients test_trace_sources
python3 -IB dev.py test_health test_bound_archive test_task_index
```

RC.11 专项可运行 `python -IB dev.py test_scope_update test_publication test_collaboration_graph test_table_theme`。范围测试在临时登记项目上执行。核验测试替换 HTTPS 传输，检查发出的请求、响应大小、消息摘要、撤权和冲突。协作图使用合成多层调用。表格配色测试不创建桌面窗口。切勿为了测试向真实站点提交样本。

RC.10 的健康统计、授权和任务测试使用隔离项目。合成会话可模拟跨目录绑定、增长、截断、撤权与拒录。复现时请用合成片段，不要将本机真实会话、索引或副本放入测试目录。

如已安装可信的客户端，可在 POSIX 终端用下列脚本实测。只指定要验证的入口即可。脚本会启动真实 CLI，使用临时账号目录、合成项目和回环模型服务。无需提供账号密钥。ZCode 要用应用随附的脚本和配套配置，Node 需在 PATH 中。Harness 安装本地插件包时也会调用 pnpm，运行前可用 `pnpm --version` 核对。Linux CI 使用 Node 24.22.3、pnpm 11.25.0 和 DSH 0.4.0-rc.2。

```sh
python3 -IB tests/other_clients.py --dsh "$(command -v dsh)"
python3 -IB tests/other_clients.py --kimi "$(command -v kimi)"
python3 -IB tests/other_clients.py --zcode-cli /path/to/Resources/glm/zcode.cjs
```

定位失败时，先分清原件是否可用、轮次是否唯一、项目是否仍有权限。记录失败用例名、客户端版本和复现所需的合成字段。备份窗口的桌面测试 `tests/vault_desktop.py` 在临时账户分别检查系统默认、深色和浅色主题，验证真实控件的配色、行选择、解密、隐藏和小窗口操作。桌面操作和迁移用例见 `tests/desktop.py`、`tests/timeline_desktop.py` 与 `tests/upgrades.py --desktop`，会占用前台，宜在独立桌面运行。Actions 里作业零步取消时先核对运行器注释。由此跳过的重放方向仍待验收。

## 提交改动

- 问题报告请写明系统、版本和构建号，给出最短的合成复现步骤、预期结果和实际结果。
- 一次拉取请求解决一个问题，说明变更原因、影响范围、运行过的命令与结果，以及未测的平台或场景。修复缺陷时附上能复现的回归测试。
- 不提交真实会话、提示词、私有源码、设置、凭据、留档或导出的报告。日志和截图请只保留经过核对的必要片段。
