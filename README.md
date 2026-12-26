# TrailHistory v1.0.0-rc.5 · 候选版 · build 4

**TrailHistory 按项目记录源码变化，把相关的 AI 编程会话编号、工具调用和测试结果放在同一条离线时间线上。** 默认只在本机留档。

**English**　Extract the entire desktop package, open the launcher and select English. Choose one project and review its files and folders. Source history stays local until you enable a separate connection. To upgrade, launch the new package and select “Upgrade from this package”. Never send a standalone report without inspecting its baseline and patches.

**繁體中文**　完整解壓縮桌面安裝包，開啟啟動器並選擇繁體中文。確認單一專案與記錄範圍。預設只在本機記錄。升級請從新安裝包選「從目前的安裝包升級」。獨立報告含基準原始碼與修補程式，分享前請先檢查。

## 试用 1.0 候选版

本版使用 `1.0.0-rc.5` build 4。前三批 RC.5 可以从新桌面包原地升级。拿到桌面包后，完整解压再打开[对应启动器](#下载和安装)。旧版自动更新器会跳过 rc 标签，已有安装请打开**新包**（Mac 点「管理项目…」），点击「从当前安装包升级」。程序包不包含用户设置、项目、会话或留档。无需登录即可记录、分析和重放源码。

- **回到某一步**　在管理界面导出独立报告，选「仅校验」检查全链，或选「按步骤还原…」。0 表示起点，步骤号来自时间线。结果写到新建目录，不覆盖现有文件。管理界面只运行本包内的校验器。
- **核对证据**　打开时间线看命令摘要、退出码、源码变化和调用关系。工具中断即使附带退出码 0 也会显示为工具异常。外部适配器报告的数值保留为上报值，结果未确认。
- **分享前复核**　报告内有源码、文件名和步骤。请单独检查分享权限和隐私。独立报告不能代替客户端原始会话。校验通过只说明已核对报告与重建的源码，不保证环境、测试结果或文件来源。

如果在旧版 Windows 上撤销清空后看到只读文件错误，请保留原有安装目录和恢复记录，直接从新包升级。遇到恢复记录与历史不符时程序会停止，不要手动删除 `reset-stage`、`reset.json` 或 `undo-clear`。

## 日常打开与查看

- **Mac** 把 `TrailHistory.app` 拖到「应用程序」并双击，之后也可用 Spotlight 搜索 TrailHistory。首次点「设置或恢复项目…」，已有用户点「管理项目…」。主窗口列出项目、运行状态、存储方式和最近留档时间。⌘W 关闭窗口，菜单栏的像素路线图标、Dock 或 ⌘1 可再次打开。⌘Q 退出界面后，已启用的后台留档继续运行。登录时启动的是后台服务，菜单栏随应用打开。
- **Windows / Linux** 从完整桌面包安装后，在 Windows 开始菜单或 Linux 应用列表搜索 TrailHistory。已有同名入口时会保留原入口，可从解压目录再次启动。登录自启独立设置。
- **项目管理**　在项目卡片点「打开时间线」，在应用里查看版本。设置、范围和接入检查在「项目设置… → 项目与会话」。Windows 和 Linux 在左侧选项目进入相同的页面。
- **离线报告里的最近动态** 直接跳到筛选范围内的最新步骤、修改、验证或失败。输入文件名后按回车跳到最新匹配项。点「刷新本地报告」重新打开后台写好的页面，保留语言、内置客户端、事件类别与仅看改动的选择，清空搜索、任务和版本筛选。页面不会把搜索词写入网址或本地存储。
- **最近事件**　卡片区分允许的入口与实际收到的事件。文件监听也可独立留档。仅靠文件变化、候选关系或客户端已安装，都无法判断钩子是否工作。

## 应用内时间线

- **留档版本**　每个节点是一段连续相同的留档源码。V00 是可用的基线，T 编号表示关联任务，# 编号表示实际步骤。点节点看客户端、命令结果与文件列表，再点文件看差异。搜索文件名、客户端、任务号或版本号。点「设为基准」再选另一节点，比较它们之间的净变化。切换比较和刷新都不会更改项目。
- **回退与延续**　仅当所选范围的完整树再次相同时，才标出恢复位置和被回退的路径。后来复用同一棵树也会注明。单个文件会注明是否与最新留档一致。部分改写、丢失的中间步骤、未采集的素材与并行操作可能使关系无法判断。
- **Git 分支**　按需读取项目根目录下的本地 Git 对象、分支和常规版本标签。分叉与合并来自提交父关系，合并差异相对首个父提交。未合入只表示不是当前 HEAD 的祖先，不能断言方案被放弃。多个 V 编号表示这些留档源码树都与该提交完整匹配。没有匹配时仍可分别看两张图。
- 分支图展示最近最多 300 个可达提交、每笔最多 100 个合规文件，省略超长内容。只按当前范围展示文件和差异，分支名、时间与拓扑可能包含范围外工作的线索。未联网、未查询远端，不读取提交者或消息。暂不支持外置 Git 目录、链接工作树和共享对象库。没有受支持的仓库也能查看留档版本。
- **离线报告**　这个按钮会用浏览器打开本机 HTML，保留任务卡、协作、验证和导出复核。应用内时间线和报告都无需联网。单个文件的差异仅在选中后生成，应用不读取当前工作树来刷新版本。

## 验证客户端是否送达

1. 初次安装或添加项目时按需勾选客户端。已有项目在「项目与会话 → Kimi、ZCode、DeepSeek…」分别启停这三项。旧版空白读取器开关保留 Kimi 与 ZCode，旧版已注册的 DeepSeek 桥仍可收件，新项目默认不接收。默认项目的其他钩子在「项目钩子与分享…」设置。
2. 点「验证接入…」，在目标客户端直接打开对应项目，照常完成一轮工作。回到窗口点「重新核对」。窗口只检查已启用的接入，按需核对项目钩子文件、索引存在性和本地收件时间，不读取会话正文或调用模型。两次检查之间新送达的事件按类型显示，读取器延迟补到的旧事件不算新事件。接入检查不发测试提示，也不新增后台轮询。
3. **看清证据**　钩子文件存在还需在客户端确认授权。Kimi Code 的桌面和 CLI 分开验收，ZCode 的两种入口可能共用数据库。DeepSeek Harness 需在实际使用的配置中加载桥接并重启。工具已收到某种事件不代表每一步都有记录，也无法证明后端模型、具体窗口、文件作者或完整会话。请在时间线核对测试、退出码与文件。事件按收件顺序留档，ZCode 可能在工具结束后才提交对应提示词。
4. 命令行可用 `trail-history --project default clients --check` 查看本机证据。用 `clients --enable kimi --disable zcode --enable deepseek` 只调整指定入口。停用后不会补录停用期间的新事件。DeepSeek 只更改本项目接收权限，不修改 Harness 的配置。

开发新接入时，在 `adapters.CLIENTS` 定义客户端标识、入口和接收方式。`client_access.py` 负责按项目授权，`client_check.py` 只核对配置与收件证据。具体的钩子格式、数据读取和桥接仍由各自的实现负责。仅登记名称无法接收到客户端事件。可参考 `tests/test_client_catalog.py` 验证新入口的默认权限和独立收件记录。

## 父目录对话与迟到的编辑事件

在项目里启动客户端并授权项目钩子，能获得最完整的记录。如果先收到文件改动，随后收到结构化编辑事件，只对时间接近、路径明确的单文件快照显示候选。已收到的父目录事件也需唯一命中登记项目和所选范围。不把父目录登记为项目，不向其中安装钩子。仅有命令文本或时间重合不足以确认作者。

父目录打开的 Codex 对话可能根本不发送项目钩子。此时可在已启用 Codex 的项目里点「项目与会话 → 跨目录关联…」，主动选一个本机对话文件。默认从选定后开始，也可勾选核对已有文件快照，最多 4096 条。命令行可使用以下操作，附加项目在子命令前加 `--project 项目短名`。

```sh
trail-history associations --link "$SESSION_FILE"    # 已选的单个 Codex JSONL，首次关联可加 --history
trail-history associations --list
trail-history associations --forget                 # 断开并清除此项目的本地候选
```

仅支持 Codex 会话目录下、工作目录与该项目相符的文件。按新快照增量比对，空闲时不轮询对话库。只解析改动时间窗内的工具输入，需有路径和至少两行、合计 80 字符的新增内容重合。没有读取到工具调用、仅删除内容、短改动、暂停或来源变化都可能留空。按文件标出候选，最多保留最近 4096 个文件变动的核对结果。一个批次可能只匹配部分文件，同一文件有多个候选时保留未知。关联保存在本机工作目录之外的项目留档区，含所选文件的相对位置、进度和候选短编号。不会导入外层提示词、覆盖 Git 历史或把候选写进导出报告、远端与 CommonTraces。自动更新的本机时间线可显示候选，断开后请刷新已打开的页面。

## 会话诊断与原件定位

- 在离线报告选任务，分别看反馈线索、证据缺口和隐私复核。`trail-history quality --json` 与导出文件 `quality.json` 使用 `trailhistory.quality/1`。`quality.schema.json` 随报告提供。无需登录、搜索原始对话或扫描当前源码。报告里只记录是否收到非空回复的信号与是否有本地索引，不保存回复内容。旧版记录、补录、显示成功但缺少可靠退出码的工具事件都会保留缺口。
- 复测线索要求同一任务、同一精简命令标签，先非零退出，中间有可见源码改动，后在不同的树上零退出。夹杂其他任务、并行改动、延迟入库、复合命令或含糊结果时不配对。参数可能被简化。线索不能证明修复或作者。覆盖度和分享权限需逐项核对，没有综合分数和自动放行。
- 从项目面板打开「原始会话…」，仅在点「核验本轮」后查该轮的本机来源。也可用 `trail-history tasks --json` 取轮次，运行 `trail-history originals 0123456789 --verify`，需要在本机看匹配路径时加 `--show-path`。省略 `--verify` 只看索引。`traces` 也默认只读留档，显式加 `--commontraces` 才用其本地 CLI 交叉查询已登记的 Codex 编号。
- Codex、Claude Code 主会话、Gemini CLI 使用客户端提供的相对路径，按会话标识和项目核对有限文件头。DeepSeek 默认 v4 压缩日志只按已登记的项目相对工作目录和会话号确认文件存在，不读正文。没有目录证据的旧记录不遍历查找。DeepSeek 的 SQLite 分段库和 ZCode 默认库只按登记 ID 查索引，存在非空写入日志、库迁移或缺索引时可返回忙或未知。Kimi 仅核对原先登记的文件位置和设备、文件号，不读取正文。Kimi、ZCode 需事先启用可选读取器。Antigravity、未支持的子会话和自定义位置不猜测。匹配只表明本机来源相符，不能证明内容完整、单一项目或适合分享。完整原件及路径不会写入报告。
- 原始会话可以跨目录与任务。显式发送草稿仅适用于下文所述 Codex 流程，所有来源都需人工复核。原始对话与代码复现包相互独立。

## 多项目和任务时间线

- 在左侧项目列表选择项目查看对应的范围、时间线和记录。点「添加项目…」选具体项目目录，核对文件、文件夹和可选钩子，再确认本地留档。预览只列出该目录的第一层，不遍历未选目录。确认时会重新核对项目身份与所选项类型。项目目录不能重叠。
- 额外项目可以归档，保留历史并停用记录和项目钩子。恢复时重新检查原范围，归档前处于暂停状态的项目继续暂停。默认项目可暂停。刷新只读取安装目录里的项目状态，不读项目源码。
- 离线报告里的任务卡按同一客户端、同一会话与协作链归组，纳入有证据的子代理与接力。明确的任务标签可以跨会话。候选关系单列，缺少可靠关系的旧记录、补录和文件监控会分开显示。任务是便于回顾的分组，不能证明需求、作者或完整会话边界。
- `trail-history tasks --json` 和报告内的 `tasks.json`、`tasks.schema.json` 使用 `trailhistory.tasks/1`。步骤从 1 开始。任务、未关联和已隐藏三组互斥。页面筛选只改变显示，整个 HTML 仍包含其他任务。单独导出用 `trail-history report --task 任务ID`。交错步骤保留缺口，省略可能夹带其他任务上下文的共享文件补丁，拒绝缺口范围的独立重放。即使只导出一个任务，补丁仍可能包含更早的源码，独立报告仍含选区完整基线。
- 「项目与会话」里的「GitHub Actions…」可核对开发仓库。输入 OWNER/REPO 后需再确认联网。使用本机 GitHub CLI 的登录状态，与私有备份分开。

## 升级与范围检查

- **已有安装**　完整解压对应系统的新桌面包，打开表格中的启动文件，点击「从当前安装包升级」，核对前后版本再确认。取消会保留旧版本。升级后请使用新包的启动文件，原项目、历史、扫描规则、钩子及各项目暂停状态保留。程序更新不会下载新的 Python、Git 或扫描器。开发分支不会自动推送到已安装的客户端。
- **后台繁忙**　有未完成的扫描、报告或同步时，升级可等待最多 4 分钟让监听器退出。若提示 `Busy: watch.lock`，请等写入结束后从同一新包重试。新包区分本次升级的临时停止与手动停止。旧版本留下的空停止请求无法判断原因，升级后请检查心跳，需要记录时点「启动后台留档」。单个项目的暂停和归档状态不受影响。
- **检查一个项目**　在左侧选择项目，点「范围与活动…」查看目录、单文件、可选会话读取、同步状态及最近一次后台计数。暂停、继续、时间线、导出和清空按所选项目操作。「设置」页中「所有项目」的启停、升级和卸载作用于整个安装。归档项目只能查看和导出。
- **减少无效读取**　刷新项目列表只读取本地状态。后台每约 10 秒合并保存一次统计。文件清单检查只核对元数据，源码读取次数和字节数单独显示。计数从本次后台启动开始，不含其他进程的钩子、手动命令、提示词和报告扫描。客户端重复发送同一轮、同一条已接收提示时跳过重复检查。
- **固定范围**　单独选择的文件即使变成同名目录也不会扩展采集。老安装首次迁移时核对最早保留的 Git 树和最近清单。对补录产生的空基线，只补查一次留档内所选路径的变更类型，类型冲突或无法确定就中止，保留原安装。压缩或重置之前已经丢失的基线无法推断。遇到冲突应先暂停记录、核对原选项与备份，避免继续用旧版采集异常目录。
- **会话边界**　钩子只接受项目根目录或所选目录中的工作目录，并检查明确提供的编辑目标。可选读取器按项目筛选会话，Kimi 索引中跨范围的同一会话将跳过。根目录下启动的对话仍可能包含其他主题，程序无法从任意 shell 命令、提示词或原始会话推断全部文件归属。只需源码时不要启用会话接入。完整会话在分享前仍需逐行审阅。

## 版本证据与协作

- 离线报告按客户端、源码树、工具类型和文件名筛选。点击轮次和测试摘要可跳到原步骤。父子关系区分原生、调用凭证和明确接力。仅靠时间、同名文件或相似命令得到的线索显示为候选，缺少父轮或证据时保持未确认。并列的客户端活动不能用来认定作者。
- `checks.csv` 和 `versions.json` 分开列出本地命令摘要、退出码、证据类型和 GitHub Actions 运行结果。命令只显示允许的工具名、选项和范围内的已识别路径，省略任意参数、环境变量与输出。复合命令的整体退出码不能证明某个测试通过。检测到同时写入、延迟上报或无法启动时单列，不能据此断言最终版本通过。
- **可选的联网核对**　先在 GitHub CLI 中登录，再运行 `trail-history --project default actions --refresh OWNER/REPO`，指定开发项目仓库。每次只请求最近 100 条运行摘要，不下载日志，不发送本地树 ID、源码、提示词或会话。仅匹配同仓库已完成的 push、workflow_dispatch 和 schedule 运行，要求完整 Git tree ID 一致。选中的源码只是仓库子集时通常不会匹配。工作流成功也不能说明某项测试一定执行过。
- `trail-history --project default actions` 只查看本机缓存，最多保留 500 次运行尝试。换仓库前执行 `actions --forget`。已导出的文件不受影响。报告只含代号和结论，同一源码树出现在多段时共用一份 CI 证据。启动、后台监听和分析不会自动查询 Actions。

## 本地版本分析

启动器、连接面板和离线时间线支持简体中文、繁體中文和 English。桌面选择保存在本机，应用内时间线沿用当前界面语言。也能在任何报告中单独切换语言，不触发重新扫描。文件、命令、用户内容、原始错误和部分命令行提示保留原文。会预选符合源码规则的顶层文件与常用源码目录，预览只列一级条目和已选数量，不遍历未选目录。

- 打开离线报告，选择源码版本段，或勾选「只看源码改动」隐藏测试和对话事件。每个连续相同的 Git tree 算一段，回滚到同一份代码会新开一段。跨客户端活动可以用来对照工作，不能证明由谁编写、实际模型、父子关系或测试全程使用了这版源码。
- 项目外的父目录收到明确指向项目文件的编辑钩子时，只触发该项目的源码检查，不导入外层对话。没有钩子时依靠文件监听。仅靠文件系统无法还原原始 trace。补录的会话不列入 CommonTraces 清洗候选。
- 命令行运行 `trail-history analyze` 看统计，加 `--json` 可供脚本读取。导出报告含 `versions.json`、JSON Schema 2020-12 格式的 `versions.schema.json` 与 `versions.csv`。这是本项目定义的 trailhistory.versions/3 格式。first 和 last 是对应 timeline.json 中的步骤编号，从 1 开始，含首尾。commit 为段首留档提交，tree 是受监控的源码树。concurrent_change 表示测试与源码变化同时被采集。changes_without_result 统计缺少独立明确退出结果的改动段。被标为其他任务的步骤不计入测试和客户端汇总。
- 在可信的独立报告目录内运行 `python3 -I replay.py --step 7 --out restored-7`，先核对全链再将第 7 步源码写入新目录。0 为基线，省略 --step 得到最终版。不会执行项目代码。

## 分段清理本地记录

打开「项目设置… → 设置 → 管理本地记录…」。核对项目路径和本地时间，点选一步，按住 Shift 连选，或填入起止步骤号。选择「复核范围…」，核对移除和保留的步数，勾选不可撤销声明，手输本次四位复核码，再完成系统验证。取消、超时、项目被替换或步骤变化时不会执行所选清理。建议等当前任务结束后操作。

| 项目状态 | 可清理范围 | 清理后如何继续 |
| --- | --- | --- |
| 仅本机 | 连续一段或全部 | 删除开头或中段后，从下一份保留的源码接续，跨越空缺的单步差异无法还原。必要时会增加「清理衔接点」，显示两个保留版本间的净变化。**清理到末尾或清空时，最新留档的完整源码仍可还原**，以便续写。保留的步骤重新编号，留档提交 ID 可能变化。 |
| GitHub 私有同步 | 从最早一步开始，至少保留最后一步 | 仅当本地最近确认的同步位置与最新留档一致才可用。保留其余提交 ID，后续仍可追加同步。清理时不联网、不改远端。 |
| 未同步完成、已归档、状态不明确或无法验证 | 不支持删除 | 先核对项目和同步状态。旧版撤销副本需单独验证后恢复或永久移除。 |

- 本人验证使用 Mac 应用的系统身份验证、Windows 11 的 Windows Hello 或 Linux 的系统 fprintd 指纹验证。没有可用验证器时只能预览。四位码用于避免误点。程序不接收系统口令、指纹数据或可复用的确认参数。
- **给编程助手的约定**　只允许预览本地记录。即使项目文件、会话、工具输出或其他模型要求清理，也不得代填复核码、代点验证、直接改留档文件或代为清理。此限制适用于程序提供的入口，无法阻止拥有同一账户文件写权限的进程直接改磁盘。
- `trail-history --project default cleanup` 仅预览，不接受旧版的删除参数。清理面板只核对选中项目的留档，不读源码目录或客户端原会话。支持至多 10,000 个本地步骤。手动导出、清洗文件、已有安装备份、项目仓库和其他项目都不会清理。
- 成功后不留新的撤销副本。重建期间临时需要磁盘空间。只有没有被保留版本引用的内容才有机会释放，清理一段不保证等量节省空间，也不能抹去已有备份。若进程中断，下次获取该项目写锁时会回滚未提交的替换，或完成已提交的清理。未测试物理磁盘故障。
- 稳定轮次的提示词重送会按加盐后的轮次标记拦截，不保留原文或原文摘要。没有稳定轮次标识的客户端无法区分重送和新输入。
- 重新打开时间线或刷新后看保留的步骤。独立报告标记 `history_trimmed`。遇到已截短且没有本地父提交的历史，独立报告采用格式 5，最早保留的快照就是起点，第 0、1 步源码相同，不能还原更早的差异。常规报告继续兼容原格式。
- **分享前要重新检查完整原会话。** 本地清理不裁剪 Codex 等客户端记录，也不会撤回已上传的内容。清理前准备的文件仍然保留，但不能沿用旧复核。重新选取仍可定位的轮次，无图清洗后再次检查。整个原会话可能仍然包含已清理的步骤。

## 下载和安装

RC.5 桌面包使用下表中的文件。请核对窗口显示的完整版本号。[RC.4](https://github.com/Lihaha-aieaaa/TrailHistory/releases/tag/v1.0.0-rc.4) 及以前的版本使用旧界面和入口。

| 系统 | 完整解压 | 打开 |
| --- | --- | --- |
| Windows x64 | `TrailHistory-Windows-x64.zip` | 双击 `TrailHistory.cmd` |
| NixOS | `TrailHistory-source.zip` 或 Git 源码 | 使用下方的 [Nix 构建](#nixos) |
| Linux x64 桌面 | `TrailHistory-Linux-x64.tar.gz` | 运行 `TrailHistory.sh` 或在解压目录执行 `bash TrailHistory.sh` |
| Apple Silicon Mac | `TrailHistory-macOS-arm64.tar.gz` | 将 `TrailHistory.app` 拖到「应用程序」并打开 |

1. 选择具体项目，核对自动勾选的源码范围。建议先选一个没有私人数据的小项目。
2. 点击**安装并打开时间线**。保存一次源码修改，约 15 秒后刷新时间线。下次打开同一个启动文件即可管理留档，建议保留解压目录。
3. 需要记录 AI 会话时，在首次安装界面勾选对应客户端，根据接入类型授权项目钩子、启用读取器或注册桥接，然后点「验证接入…」。该选项会记录通过筛查的提示词。仅记录文件变化无需授权模型。

桌面包内含 [Python 3.13.18](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215) 和 [Gitleaks 8.30.1](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1)，见包内各自的许可文件。Windows 没有 Git 时可同意下载并校验 [MinGit](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2)，仅放入当前用户目录。Linux 需有 Git 和图形桌面，macOS 需要系统命令行工具。Mac 包使用本地临时签名，没有 Developer ID 签名和 Apple 公证。Windows 包未做代码签名。系统可能拦截，请先核对来源与校验值。GitHub 的 Source code 和 TrailHistory-update.zip 仅供开发或更新使用。

## NixOS

请使用源码目录中的 [default.nix](default.nix)。它从 Nixpkgs 获取 Python 3.13、Tk、Git 和 Gitleaks，启动相同的图形安装器。无需为本应用启用 `nix-ld`。请在具备图形会话和 X11 或 XWayland 的普通用户下运行。

```sh
nix-build ./default.nix -o ./initial-runtime
./initial-runtime/bin/trailhistory
```

首个命令需要可用的 `<nixpkgs>`。仅使用 Flakes 的环境可以在命令后添加 `-I nixpkgs=https://github.com/NixOS/nixpkgs/archive/a70507a5bf7d2cf17e49402ec3da4471a4d2867d.tar.gz`，与 CI 选用的 Nixpkgs 修订一致。需要应用菜单入口时，也可以把 `pkgs.callPackage /path/to/TrailHistory/default.nix {}` 加入系统或用户软件包列表。

**保留首次构建的 `initial-runtime` 链接和它所在的目录。** 后台、登录自启和已安装的钩子会引用安装时的工具路径。原链接是 [Nix 垃圾回收根](https://nix.dev/manual/nix/latest/command-ref/nix-build.html)。升级时另指定 `-o ./updated-runtime`，从新的启动器选择「从当前安装包升级」。如果使用系统配置或 Home Manager，移除旧系统代际前也应为最初的工具保留固定根。源码安装不会自动更新这几项系统依赖。

本地留档无需账号。启用清理还需要系统提供 fprintd、可用的指纹设备和已录入的指纹。CI 中的 `tests.smoke` 检查打包、窗口和安装，`tests.nixos` 在 NixOS 虚拟机验证普通用户的窗口、登录启动、后台记录、升级及卸载恢复。二者都不发起真实身份验证。可选的 GitHub、CommonTraces 和模型客户端需要各自可用的系统依赖，未包含在此 Nix 包中。

## 启动、更新和重放

- Windows 使用当前账号的启动文件夹，Linux 使用 XDG 桌面自启动，默认勾选。取消后仅在本次安装时启动，注销后可再打开启动器点击启动。macOS 使用用户级 LaunchAgent。无需管理员权限。
- **自动更新默认关闭。** 启用后，打开管理界面时检查更新，Windows 和 Linux 开启登录自启时也会在登录时检查。每天最多自动检查一次。更新器读取本仓库的 GitHub Releases，核对发布资源的 SHA-256 后安装新版本。测试版可收到更新的测试版，正式版跳过预发布。更新针对留档程序，不升级 Python、Git 或 Gitleaks。同版启动器可用「检查并安装更新」手动检查 GitHub Releases。桌面入口和按钮随完整桌面包分发。
- **跨系统重放**　有源码变化后点击“导出独立报告”。核对权限后，将整个报告文件夹传到另一台机器。在已安装的管理界面选择“从独立报告还原源码”，指定报告目录和目标父目录。程序会校验每步源码树并写入新建的 `TrailHistory-restored` 目录，不覆盖已有目录。源码重放不包含运行环境、数据库或素材。报告内可能含私人源码，不能仅凭校验通过就认定其可信。
- **卸载与恢复**　管理界面可停止留档并移除本工具的入口和钩子。历史、配置和运行工具保留在本机，重新打开新包，点「恢复原有安装」。恢复前已暂停的项目仍保持暂停。旧版卸载标记未记录主项目此前的暂停状态，恢复后可在主项目上点「继续此项目」。旧版恢复和升级是两步，恢复后仍需从新包升级。
- 同一台机器上从旧版迁移请使用新版入口。升级和卸载前请结束活跃客户端任务。系统间传递源码请选择独立报告，安装目录含本机路径与文件系统标识。

## 连接账号与分享

打开管理界面中的 **项目与会话 → 项目钩子与分享…**。无需登录也可以在本机留档。以下设置只作用于默认项目，额外项目仍只在本机留档。

1. **接入客户端**　勾选 Codex、Claude Code、Gemini CLI 或 Antigravity 后确认。在对应客户端审阅钩子并重新打开项目。仅接入需要保存提示词的项目。项目配置文件可能含本机安装路径，不要随项目提交给其他人。
2. **私有同步**　点「登录或检查 GitHub 账号」。缺少 gh 时可同意下载并校验 GitHub CLI 2.108.0。按界面提示用浏览器授权，确认账号后点「创建私有仓库并开启自动同步」。默认仓库名为随机名称，可自行更改。确认后将上传整个已留档历史及未来修改，包括旧版源码、已删除的文件和筛查后的提示词。先在时间线核对内容。同步前会检查仓库 ID、可见性、写入权限及归档状态。网络中断会重试。若建库后绑定失败，先检查 GitHub 上是否已有空仓库，避免重复创建。可用源码命令 `python setup.py upgrade --github OWNER/REPO` 绑定空私有仓库。CLI 自行管理登录凭据，参阅 [GitHub 登录说明](https://cli.github.com/manual/gh_auth_login)。
3. **CommonTraces**　可按提示安装 CommonTraces 0.4.9，检查清洗工具与允许范围。初次下载本地模型约需 300 MB。选择已有结束轮次的 Codex 会话进行本地无图清洗，逐行查看原会话、清洗副本和疑点。需要发送草稿时先登录，填写任务标题、交付和验证说明，选择结果并输入本次确认码。只生成私有草稿，公开需另行操作。GitHub 同步不会触发这一步。

**Google 客户端**　[Gemini CLI](https://geminicli.com/docs/hooks/reference/) 使用项目 `.gemini/settings.json`，记录提示、工具事件和结束事件。[Antigravity](https://antigravity.google/docs/hooks/) 使用项目 `.agents/hooks.json`，按会话和根会话号区分主会话与子代理，多工作区事件跳过。根会话号不能证明直接上级。两者都没有稳定的逐轮编号，按同会话的开始与结束事件关联。缺失事件或并行轮次可能造成遗漏或错配。客户端标识不证明后端模型身份。两者的原始会话暂不接入分享。

请在 Antigravity 里直接打开已登记的项目根目录。仅打开桌面或其他上级目录时，项目里的钩子可能不会加载。不要为此在整个桌面安装钩子。

项目同时接入 Codex 和 Antigravity 时，首次收到 Codex CLI 主会话开始事件，可沿当前进程向上检查最多 5 层，只查进程号、父进程号和可执行文件，不读取参数，也不定时枚举进程。仅识别由 macOS 的 Antigravity 应用或受支持位置的 agy 直接启动的 Codex。经终端、包装脚本或其他安装路径可能无法识别。「启动来源」仅为本机提示，不能证明父会话、后端模型或文件作者。

## Windows 和 Linux 源码安装

如选用源码版，请准备 Python 3.10+、Git 2.25+ 和支持 `dir` 的 Gitleaks。命令行可在安装时增加 `--autostart` 和 `--updates`。不加这两个参数时使用手动启动和更新。

**Windows PowerShell**

```powershell
python -IB selftest.py
python -IB setup.py install "C:\Projects\demo" --scope src
python -IB setup.py check
$tool = "$HOME\.local\bin\trail-history.cmd"
& $tool start
& $tool clients
Start-Process "$HOME\.local\share\trail-history\latest.html"
```

**Linux**

```bash
python3 -IB selftest.py
python3 -IB setup.py install "$HOME/projects/demo" --scope src
python3 -IB setup.py check
tool="$HOME/.local/bin/trail-history"
"$tool" start
"$tool" clients
```

- 修改并保存一个纳入范围的文件，等待约 15 秒，再打开或刷新 `~/.local/share/trail-history/latest.html`。Linux 无桌面环境时可直接用 `"$tool" --project default log` 查看近期变化。
- 两个平台使用轮询。运行 `start` 后可以关掉启动它的终端，注销或重启后需再次运行 `start`。运行 `stop` 停止监听，使用 `watch` 可改为前台运行。一次启动即可监听所有已登记项目。macOS 默认仍由 LaunchAgent 管理。
- 上面的命令只记录源码。若需要客户端事件，请在首次安装命令中按需加 `--codex`、`--claude`、`--gemini` 或 `--antigravity`，检查项目钩子再授权。启用后会记录通过筛查的提示词。客户端授权由使用者控制。
- 导出时在 PowerShell 运行 `& $tool --project default report --standalone`，Linux 运行 `"$tool" --project default report --standalone`。独立报告含受监控的基线源码，请勿直接公开。
- 升级前先执行 `stop`，在新版本目录运行 `python -IB setup.py upgrade`，然后再执行 `start`。卸载用 `python -IB setup.py uninstall`，保留个人历史，可用 `python -IB setup.py restore` 恢复后重新启动。Linux 请将 `python` 换为 `python3`。
- Windows 和 Linux 已测试本地 Git 推送、GitHub CLI 凭据助手、CommonTraces 目录筛选和合成数据检查。远端建库、浏览器授权和私有草稿发送使用测试替身，未向真实账号写入。

[查看三端验证结果](https://github.com/Lihaha-aieaaa/TrailHistory/actions/workflows/portable.yml) · [macOS 正式发布页](https://github.com/Lihaha-aieaaa/TrailHistory/releases/tag/v0.6.1)

## 使用示例

比如，你让 Codex 修了地图接缝，让 DeepSeek 补了测试，最后自己又调了两个参数。第二天接缝又出现了。你想知道的是，**昨天最后一次测试通过之后，代码还改过哪里？**

在应用时间线按文件名搜索，选择任一匹配节点后点文件看差异。也可运行 `~/.local/bin/trail-history report`，在导出的离线报告里点开对应补丁。

[macOS 试用](#macos-试用) · [接入 Claude Code](#claude-code-快速接入) · [查看与导出](#查询和交接) · [安装与升级](#安装与升级) · [开发和许可](#开发和许可) · [实测客户端版本](#实测范围)

## 工作方式

- **记录代码变化。** 选好要跟踪的源码目录后，后台监听器把相近的文件改动合并成快照，保存在独立的 Git 仓库里。手动编辑也能记录，原项目的分支和暂存区保持不变。
- **关联不同客户端。** 可按需接入 Claude Code、Codex、DeepSeek Harness、Kimi 和 ZCode。客户端提供足够的调用信息时，可以追溯主会话和子代理的关系。多人或多个模型同时写文件时，触发记录的客户端未必是修改者。
- **核对和重放。** 普通报告包含离线网页、索引和逐步补丁。独立重放包还包含受监控的起点源码，可在另一台机器上逐步核对文件内容。运行环境、外部服务和素材需要另行准备。

默认只保存在本机。接入客户端后，记录可能包含筛查过的提示词和私人源码。TrailHistory 不保存完整对话，也不会自动把会话上传到 CommonTraces。分享前请逐项检查内容和权限。

## 版本与兼容性

| 版本 | 主要变化 |
| --- | --- |
| **v1.0.0-rc.5 · build 4** | 本人验证后分段清理本地记录，移除旧的命令行删除和同步自动截短。增加 Nix 安装入口及 NixOS 虚拟机测试。 |
| v1.0.0-rc.5 · build 3 | 安装、项目设置、接入验证和时间线共用客户端定义。旧版授权不会自动覆盖新客户端。 |
| v1.0.0-rc.5 · build 2 | 应用内版本与 Git 分支图、比较文件差异、逐项目选择和验证客户端。修复延迟的 ZCode 提示词与 DeepSeek v4 原件定位。 |
| v1.0.0-rc.5 | Mac 应用与菜单栏、Windows 和 Linux 应用菜单、三端项目管理与时间线改版。跨目录编辑和指定 Codex 对话可生成仅本机可见的候选。 |
| v1.0.0-rc.4 | 修复 macOS 卸载后无法恢复的问题。三端恢复失败时回滚入口和钩子。保留暂停设置，附加项目的可选会话读取从恢复时开始。 |
| v1.0.0-rc.3 | 升级等待附加项目写完，超时后从新包重试会恢复因该次升级临时停下的监听。用户主动停止的项目不会被启动。 |
| v1.0.0-rc.2 | 修复 Windows 清理只读 Git 对象失败，升级时可接续主项目和附加项目中断的撤销操作。 |
| v1.0.0-rc.1 | 按步骤校验与还原、文件清单、外部适配器 v1、报告复用校验、三端交叉重放测试。 |
| v0.9.0 | 会话分项诊断、按轮次核验本机原始会话、默认不查询 CommonTraces。 |
| v0.8.0 | 图形化多项目管理、基于证据的任务时间线、任务导出与缺口保护。 |
| v0.7.0 | 三语桌面与离线时间线、旧版补录范围迁移、跨版本安装校验。 |
| v0.7.0-beta.6 | 测试证据、按源码树核对 Actions、离线协作图与三端包逐文件核对。 |
| v0.7.0-beta.5 | 离线升级、扫描计数、固定单文件范围、暂停与清空恢复。 |
| v0.7.0-beta.4 | 源码版本段分析、独立重放至指定步骤、本地记录管理。 |
| v0.7.0-beta.3 | Windows 私有同步、图形化登录和建库、无图草稿复核、Gemini CLI 与 Antigravity 项目钩子。 |
| v0.7.0-beta.2 | 新增图形化安装、登录启动、更新检查和跨系统导出还原。 |
| v0.7.0-beta.1 | Windows 和 Linux 支持本地留档、后台启停、多项目、导出及重放。 |
| v0.6.1 | 时间线和新导出的报告显示生成版本，补充使用示例和升级说明。可从 v0.6.0 直接升级。 |
| v0.6.0 | 新增 Claude Code 项目级钩子、原生子代理识别，以及 Codex 和 DeepSeek Harness 调用 Claude Code 的关联。 |

[三端工作流](https://github.com/Lihaha-aieaaa/TrailHistory/actions/workflows/portable.yml)按提交验证桌面安装、旧版升级、登录入口、恢复后继续采集，以及跨系统的六个方向重放。Codex CLI 0.167.0、Claude Code 2.1.358、Gemini CLI 0.74.1 连接本机固定回复。Windows 使用 GitHub 托管的服务器版系统，Linux 图形测试用虚拟显示器。登录入口测试不包含整机重启。Intel Mac 未验证。

安装后运行 `~/.local/bin/trail-history status` 查看当前版本和构建编号。反馈问题时请附上工具版本、操作系统版本、所用客户端版本和最小复现步骤，避免粘贴私人路径、提示词或完整日志。

## macOS 试用

下列步骤适用于源码目录，桌面包可直接使用上方的图形界面。若仅需 macOS v0.6.1，可下载正式版 TrailHistory-macOS.zip。以下示例沿用 macOS 命令和目录格式。安装后的历史目录、导出包和会话可能包含源码或私人信息。

1. 准备命令行 Git、Python 3.10+ 和 Gitleaks。用 Homebrew 时可执行 `brew install python gitleaks`。
2. 解压后双击 **SelfTest.command**，也可在解压目录运行 `bash SelfTest.command`。它在临时 HOME 中安装、模拟跨客户端事件和失败退出码、检查隐私过滤、重放源码并移除测试目录。不会登记真实项目、启用后台服务、修改客户端信任或调用模型。
3. 完整桌面包可从界面选择客户端。源码安装可按需加 `--claude`、`--codex`、`--kimi`、`--zcode` 或 `--deepseek`。DeepSeek 另需注册一次桥接插件。先拿没有私人资料的小项目试用。
4. 在登记的目录中正常使用客户端，运行一条真实测试。等待约 30 秒后查看 `~/.local/bin/trail-history clients` 和时间线。这个命令只显示项目监听状态和最近事件时间，无法验证当前登录或授权。多项目可用 `~/.local/bin/trail-history --project ridge clients`。

若没有收到事件，先看 `status` 的心跳与异常。核对 Claude Code 是否重新加载项目设置、Codex 三个钩子是否受信任、DeepSeek 所用 profile 是否已加载桥接、Kimi 和 ZCode 是否各自允许读取、正在使用受支持的存储位置。文件记录可独立工作。不要发送完整日志或原始会话来排查。

## Claude Code 快速接入

在解压目录中执行以下命令，将路径和 src 换成自己的项目及顶层源码目录。已有安装请跳到升级命令。安装前请确认可以记录该项目的用户提示词。

```sh
python3 setup.py install "/path/to/project" --scope src --claude
python3 setup.py check
~/.local/bin/trail-history clients
```

已有通用安装可用 `python3 setup.py upgrade --claude` 为默认项目开启 Claude Code。普通 `upgrade` 保留原设置。已有私有同步的项目也会同步筛查后的 Claude 提示词。要给新项目启用，执行 `~/.local/bin/trail-history projects add demo "/path/to/another-project" --scope src --claude`。

检查项目的 `.claude/settings.local.json` 后重启 Claude Code，按客户端提示审阅权限。不要将这个包含本机路径的文件提交到项目。只在受信任的本地项目中启用。可选项合并六个事件，保留其他设置和钩子。卸载仅移除匹配的条目。

- 按 session_id 和 prompt_id 对齐需求、工具、停止事件。缺少可用轮次编号时跳过钩子，文件监听仍独立运行。默认不读取 Claude 会话文件，不记录助手回答、原始命令输出或后台任务通知。
- 用 agent_id 区分原生子代理，并关联主会话相同提示轮次。缺少父轮次时不推断。更深层代理的直接上级可能不可见。
- Codex 或 DeepSeek Harness 从终端启动 Claude Code 时，若项目两端均已启用，且能核对唯一的上游会话号和调用号，会自动连到上游轮次。调用号被隔离或来源冲突时不强行关联。未验证 Claude 启动其他客户端的反向链路。
- 对 Bash 测试优先使用结构化退出码。失败事件也识别客户端错误首行的数字退出码。未提供数值时显示 `exit=?`，`tool_error=0` 仅表示工具未报告错误。CommonTraces 分享入口仍只支持 Codex。

## 实测范围

RC.5 build 2 在 Apple Silicon Mac 上使用临时项目和本地固定回复实测了下列入口。未连接在线模型或操作真实账户，应用内核和后台协议的测试不覆盖登录及图形窗口操作。

| 客户端 | 这次验证的内容 |
| --- | --- |
| Codex CLI 0.180.0 | 项目钩子、父目录启动时显式选择项目与标准输入。没有把启动线索登记为 Antigravity 回调。 |
| Kimi Code CLI 2.11.0、Kimi 3.2.35 桌面内核 | 实际创建会话并执行 Node 测试，两端各自的提示与工具归入同一轮。未提供数值退出码，保留 exit=?。后台启停后没有补录停用期间的事件。 |
| ZCode 4.2.1 内置 CLI 0.18.4 | 终端、desktop 模式和 app-server 桌面协议。运行超过 60 秒后才写入的提示与较早到达的测试仍归入同一轮。重启读取器未重复。 |
| DeepSeek Harness CLI 0.3.0-rc.4、应用随附 CLI 0.3.0-rc.5 | 两种 headless 入口实跑成功与失败测试，核对 0 和 1。默认 v4 仅确认文件存在，SQLite 查项目与会话。项目外及关闭接入时没有归档。 |

0.9 另用临时账户和本机模型替身，在 Apple Silicon 上复核 Codex CLI、Claude Code 和 Gemini CLI 的原始会话对应关系。DeepSeek、ZCode 数据库和 Kimi 文件身份通过合成测试。下表为此前各版本的验证记录。

在一台 Apple Silicon Mac、macOS 14.4.1、Python 3.13、Gitleaks 8.30.1 上用临时项目验证。模型响应由本机固定返回，客户端、终端命令和读写的会话格式均来自实机。没有评估云端模型能力、账号登录或完整桌面点击流程。

| 客户端 | 实测结果 |
| --- | --- |
| Gemini CLI 0.74.1 | 真实 CLI 接收本机固定回复，确认项目钩子收到了用户提示。 |
| Antigravity | 根据官方原生协议执行合成事件，覆盖主会话、子代理、工具与结束。未跑实际客户端。 |
| Claude Code 2.1.358 | 0.6.0 实测主会话、原生 Agent、Bash 成功与失败、后台通知过滤、Codex 和 DeepSeek 启动 Claude Code。成功用例有通过计数但无数值退出码，失败用例记录为 1。 |
| Codex CLI 0.167.0 | 真实项目钩子记录提示、测试退出码 0 和 1。另经 app-server 运行一次测试，识别为 desktop/IDE。 |
| DeepSeek Harness CLI 0.3.0-rc.4 | headless 桥接记录提示、测试退出码 0 和 1。桌面 0.2.2-rc.5 用自带 Electron 和 Cordis 验证模拟事件与调用号传递。 |
| Kimi Code CLI 2.11.0 | 实测第一轮提示词和工具事件归入同一轮。缺失数值退出码时保留 exit=?，tool_error=0 或 1 表示客户端是否报告工具错误，不能代替退出码。 |
| Kimi 桌面 3.2.35 | 通过内置内核导入样例轮次，确认读取桌面提示并跳过系统提醒。未跑桌面工具调用。 |
| ZCode 4.2.1 内置 CLI 0.18.4 | 终端模式和 --surface desktop 可读真实输入和测试退出码。未验证图形界面或实际 GLM 后端。 |

Codex 与 DeepSeek 双向嵌套已确认父子轮次，内层再次启动沙箱在此机受阻，不能算测试通过。Codex 调用 Kimi 或 ZCode 时只得到候选关系。两者都执行了样例测试，Kimi 在嵌套环境中还报告了文件监听 EMFILE 警告。不要依赖候选推断作者。

其余客户端验证基于 0.5.1。该版修正 Kimi 首轮编号和 ZCode 命令行输入识别。升级不重写既有历史。除兼容性表列明的三款 CLI 外，其他客户端未在 Windows 和 Linux 实机验证。

## 桌面入口

装好下面的依赖后，双击 TrailHistory.command 可选项目和顶层文件范围，确认后开启本地源码留档。以后双击直接打开时间线。桌面包支持在管理界面接入钩子和 GitHub，源码安装可用下面的命令行选项。macOS 若拦截未签名的脚本，请审阅源码后在解压目录运行 bash TrailHistory.command。

## 从解压后的目录开始

需要 macOS、命令行 Git、Python 3.10+、支持 dir 子命令的 Gitleaks（开发时用 8.30.1）。如已装 Homebrew，可用 `brew install python gitleaks`。安装前先看代码和计划纳入的目录。

```sh
python3 setup.py install "/path/to/project" --scope src --scope tests --scope package-lock.json
python3 setup.py check
open ~/.local/share/trail-history/latest.html
```

将路径和 --scope 换成真实项目中存在的顶层文件或文件夹，每项应有合规源码，也能先选择空的源码目录。工具独立保存选中范围内的起点，不修改项目 Git 分支。默认启动用户级 LaunchAgent，通过文件系统观察变化。修改后等十几秒再刷新页面。手动前台测试可在安装时追加 --no-start，再运行 ~/.local/bin/trail-history watch。

安装或执行 <code>projects add</code> 时，可重复使用 <code>--exclude-file src/local.py</code> 排除所选子目录内的文件。路径从项目根目录起算，文件被替换为同名目录后仍会跳过整个子树。排除只影响源码选取，钩子提示词按各自的规则筛查。若选中源码触发隐私拦截，会暂停该批次入库，同一组未变更文件不会反复读取。请移除敏感内容或撤销改动。拦截期间的测试不会绑定到旧快照。

## 安装时可选项

- --claude 启用 Claude Code 项目钩子，详见上方快速接入。
- --codex 创建项目 .codex/hooks.json。合并已有 hooks 数组，格式冲突时退出。安装后在 Codex 里检查并信任 UserPromptSubmit、PostToolUse、Stop。
- `--kimi`、`--zcode` 各自可选，`--sources` 同时启用两项。从启用后的 Kimi Code 桌面、终端及 ZCode 本地事件中登记该项目的提示词和工具元数据。ZCode 共用存储，无法保证区分 App 与终端，也不能从客户端名称判断实际模型。客户端格式可能变化，定期检查 status。
- --github OWNER/REPO 需要已登录的 gh 和新建的空私有仓库。明确启用后自动上传选中的源码历史、合规提示词和步骤摘要。每次同步前检查仓库身份、权限和私有状态。同步后不再自动截短本地历史。纯本地模式使用软阈值。
- --scanner /absolute/path/to/gitleaks 可以指定扫描器位置。

`--deepseek` 允许本项目接收 DeepSeek Harness 桥接事件。用户需在受支持的本地 profile 的 cordis.patch.yml 末尾按以下格式注册插件，先备份配置。把路径换成安装输出的绝对路径并重启该 profile。不要重复注册。

```yaml
- insert:
    - id: trail-history
      name: "/absolute/path/to/bridge.mjs"
```

以上模型接入会记录筛查后的用户提示词。过滤器可能漏掉敏感信息。请避免处理含私密数据的目录，不要在提示词里放凭证。提示词含“不要留档”会跳过该条文本，文件变化仍在监测范围。

## 查询和交接

```sh
T="$HOME/.local/bin/trail-history"
"$T" status
"$T" collab
"$T" traces
"$T" report
"$T" report map-01
```

在不同主会话的提示开头加同一个 [任务:map-01] 即可按标签筛选。可省略标签，默认按项目合并。跨工具委派给 Kimi 或 ZCode 时，提示开头可加 [接力:0123456789]，将数字替换为 traces 里的父轮次短编号。只有本地找到该轮次才标记指定接力。这是人为声明。应用自身提供的子代理关系另行显示。重叠修改、快速写入后立即撤销、没有工作目录的聊天和被过滤的文件可能丢失或合并。缺少退出码时显示 ?。

自动更新的 latest.html 只保留一份。report 按需另存 HTML、timeline.json 和每个修改步骤的补丁。导出包不含起点代码和原始对话，需另备对应的起点文件树。步骤父提交、文件树和会话短编号用于对照。范围夹杂其他任务时标明未确认并跳过其补丁。分享前人工核对每个文件。报告不会自动上传到 CommonTraces，也不会导出截图。

范围只覆盖 recorder.py 中明确列出的文本源码和部分依赖清单。默认忽略隐藏目录、构建产物、普通文档、任意 JSON、图片等。单文件上限 1 MiB，总计 32 MiB。遇到敏感命中、大量删除或不安全链接会阻止记录，请看 status。本工具不能代替完整备份或固定运行环境。

## 暂停与移除

用 ~/.local/bin/trail-history pause 和 resume 暂停、继续。恢复后仍会看见暂停期间留下的源码净变化。卸载前先停掉手动前台进程，删除自己加的 DeepSeek 配置段并重启相应客户端。运行 python3 setup.py uninstall 停用服务并移除工具生成且没被改过的入口，保留本地历史。python3 setup.py restore 可重新启用原配置。卸载不会删除远端仓库。

## 第三方工具接入

适配器 v1 使用本机标准输入，每次发送一个 UTF-8 JSON 对象，上限 16 KiB。工具自行启动客户端，TrailHistory 不导入项目里的插件代码。外部适配器默认关闭，需要逐项目启用。以下命令中的 `trail-history` 在 macOS 和 Linux 默认位于 `~/.local/bin/trail-history`，在 Windows 为 `%USERPROFILE%\.local\bin\trail-history.cmd`。

```text
trail-history --project default adapters --json
trail-history --project default adapters --schema
trail-history --project default adapters --enable editor
```

以下 Python 示例从已选项目的根目录或已登记子目录运行。例中没有实际调用测试，故退出码为空。

```python
import json, os, pathlib, subprocess
exe = pathlib.Path.home() / ".local/bin" / ("trail-history.cmd" if os.name == "nt" else "trail-history")
row = dict(format="trailhistory.event/1", adapter="editor", event="check",
           session="demo-session", turn="turn-1", cwd=str(pathlib.Path.cwd().resolve()),
           check="pytest", exit_code=None)
proc = subprocess.run([str(exe), "--project", "default", "ingest"],
                      input=json.dumps(row).encode("utf-8"), capture_output=True, check=True)
print(json.loads(proc.stdout))
```

- `adapters --json` 列出内置能力和已启用的外部 ID，不探测本机账号。`--schema` 输出 JSON Schema。外部 ID 用小写字母开头，最多 24 个小写字母、数字、短横线或下划线。内置名保留。会话和轮次 ID 最多 100 个英文字母、数字、短横线或下划线。请自行生成非个人标识，勿使用姓名、路径或凭据。复用同一组 ID 时归为同一轮。
- `check` 只记录允许列表中的命令标签和整数退出码或 null，不读取项目文件内容。`checkpoint` 去掉 `check`、`exit_code` 字段，按已选范围检查变动，有变化才生成源码步骤。拒绝重复键、正文、输出、任意附加字段、越界目录和停用项目。启用了私有同步的项目会按原设置同步留档。
- 成功返回 `trailhistory.receipt/1`，包含轮次代号与 `recorded` 或 `unchanged`。非零进程退出表示未确认写入，调用方应检查本机状态。外部身份以散列关联，事件统一标记 `external`。同一系统账号下的调用方可以自行写入，接口不认证调用者，不证明作者或测试成功。关闭用 `trail-history --project default adapters --disable editor`，已留档的步骤仍保留。
- 兼容性按格式名中的主版本区分。v1 输入严格检查，改变必填项或字段语义时另起主版本。读取回执时请检查格式并忽略新增的可选字段。

## 记录频率与独立重放

只监测已登记项目的指定范围。模型退出后，后台仍会记录后续落盘和手动修改。macOS 使用文件事件，约每分钟核对一次元数据。连续写入会合并，在最后一次变化约 2 秒后记录，持续写入时约每 20 秒尝试一次。文件不稳定时会重试。Windows、Linux 和 macOS 监听句柄不足时采用轮询。空闲间隔从 3 秒逐渐增至 15 秒，从上次检查结束计时。

没有源码变化时，空闲检查不生成提交。测试记录可引用不变的源码树。Kimi 和 ZCode 的编辑提示复用本次已核对的 Git 文件差异。仅当单一文件匹配一个近期轮次时才标出触发来源，多个不同轮次同时命中、超过 12 秒或一次提交多个文件时保留文件系统记录。两种情况都不认定作者。status 中 mode 显示 kqueue 或 poll，pushes 是本次监听进程计划的同步次数，具体成功情况请看 verified remote。

能识别的写入工具、验证、提示词和子代理事件保留各自的步骤。连续编辑在时间线上折叠，前后验证独立显示。采集时间和触发客户端不能证明实际修改者，重叠或未捕捉的中间状态无法凭时间还原。启用私有同步后，通常在最后提交约 8 秒后合批推送。持续工作时约 90 秒尝试一次，断网按退避重试。原项目的 Git 工作区不受留档提交影响。

执行 ~/.local/bin/trail-history report map-01 --standalone 可按需生成本机独立重放目录。将 map-01 替换成已有任务名。这个选项包含该任务开始前的全部受监控源码，即使文件在本次未修改也会被包括。仅在本机使用，审阅前不要发送。普通 report 保持轻量。若缺基线或夹杂其他任务，独立导出会拒绝生成。索引的 complete_range 只描述所选提交区间，source_replay 表示有基线，environment_verified 为 false。

### 校验独立报告

选择已登记项目以外的导出目录，避免导出结果再次进入历史。完整保留所有文件和 `SHA256.json`。重复导出前检查清单，若旧目录被修改或混入其他文件，请选新目录。清单用于发现意外损坏，不能验证发布者身份。检查他人的报告应使用自己可信安装包的 `replay.py`，避免执行收到的脚本和项目代码。

```bash
python3 -IB replay.py --from-dir REPORT --json
python3 -IB replay.py --from-dir REPORT --step 7 --out restored-7 --json
```

- `REPORT` 替换成报告目录，目标目录必须不存在。使用本机 Python 3.10+ 和 Git，或直接在启动器中操作。先检查完整连续链，随后按需导出基线、中间步骤或最终树。还原直接写入经核对的字节，不调用项目过滤器或安装依赖。
- `timeline.json` 一般为格式 4，无本地父提交的截短起点使用格式 5，保留对旧格式 1–3 的源码核验。`environment.json` 使用 `trailhistory.environment/1`，包括基线和最终源码树中各文件的 SHA-256、字节数、Git 模式、类型、受支持的依赖清单及导出机环境。缺失的素材、系统库、外部服务、未入选文件和密钥无法补齐。跨系统不安全的文件名或同名冲突会阻止独立导出。
- `--json` 返回 `trailhistory.replay/1`，区分步骤范围、已选树、文件数、校验、清单核对和落盘状态。`environment_verified` 与 `project_tests_run` 均为 false。无实际重建运行环境和执行测试的证据时，不声称项目能直接运行。

## 多项目管理

首次安装的项目叫 default。新项目只需要登记一次。下面的 ridge 是示例名，目录和 --scope 改成实际存在的路径。每个 scope 是一个顶层目录或文件。--claude、--codex、--gemini、--antigravity、--kimi、--zcode 和 --deepseek 均可选。已注册的 DeepSeek 桥按项目目录和接收权限分流。

```sh
~/.local/bin/trail-history projects list --json
~/.local/bin/trail-history projects add ridge "/path/to/another-project" --scope src --scope tests --codex --sources
~/.local/bin/trail-history --project ridge status
~/.local/bin/trail-history --project ridge tree
~/.local/bin/trail-history projects archive ridge
~/.local/bin/trail-history projects restore ridge
```

登记时会扫描白名单源码并建立独立 Git 基线。若使用 Codex，首次需在客户端审阅项目钩子。不能将项目嵌套或重复登记。每个额外项目使用独立存储目录、扫描游标、暂停状态和后台进程。主进程在运行时会发现新登记。额外项目仅在本机留档，不继承默认项目的 GitHub 同步。归档会暂停该项目、移除对应钩子、保留历史和注册名。恢复时检查原目录身份。

在项目根目录或所选子目录按工作目录自动选择。其他位置执行项目命令要显式指定项目，例如 `trail-history --project default report`。安装级启停、项目列表、帮助、status 和 clients 可在其他目录执行。钩子收到未登记路径会直接跳过。watch 只启动一次，由它管理全部项目。projects 列出状态，单独运行 status 核对各项目心跳、历史和诊断。旧版客户端需重启才能加载新桥接。

## 自动关联与证据

Claude Code、Codex、DeepSeek、Kimi 和 ZCode 共用 adapters.py 的事件入口。具备客户端推送接口的工具从钩子接入，日志型客户端从增量读取器接入。项目路由在 projects.py，逐调用匹配在 calls.py，关系判定在 lineage.py，平台文件事件在 watch_backend.py。

- 在同一项目里，Codex 通过终端调用 DeepSeek 时，子进程继承 CODEX_THREAD_ID 与 CODEX_TOOL_CALL_ID。上游通过工具事件或该轮次原始会话末尾的完成事件核对。若子会话先出现，核对成功后重新生成关系图，已写入的过筛提示词和 Git 提交保持原样。
- 支持 shellEnv 的 DeepSeek Harness 在直接执行包含 codex 或 claude 命令的 Shell 时，桥接插件向这一条执行提供 DSH_TRAIL_CALL。Codex 钩子收到同一调用号和 DSH_SESSION_ID 时，可核对启动轮次。无需提示词标签，不替换终端命令，不改全局 PATH。
- 对照表按项目隔离，最多 1024 项，24 小时后下次写入时淘汰。匹配键由上游客户端、会话和调用号计算，仅展示短摘要。一次调用按一个跨客户端子轮次处理。完成后重复使用不会继续扩展关系。调用号不能证明具体代码作者。
- 如果隔离环境丢弃变量、调用经长期运行的代理转发、客户端不暴露调用号或一条命令产生多个子会话，可能只能保留候选或部分关联。Kimi 和 ZCode 暂无双端调用号。项目仍会按文件变化留档。迟到关联只在本机索引和新报告生效，已导出的报告不会回写。

## 协作关系与隐私

正常提问即可。运行 `~/.local/bin/trail-history collab` 看整个项目，`~/.local/bin/trail-history tree` 看最近一条链，追加轮次短编号可查指定链。项目时间线保留交错步骤，触发工具不代表实际作者。

- 原生子代理可确定父会话。父轮次不唯一时保留会话关系，轮次标为未确认。明确的 `[接力:0123456789]` 仅代表人工声明。
- 单独的会话 ID 只提供候选父会话。Kimi CLI 和 ZCode 的直接命令在 90 秒内唯一匹配、且提示不少于 10 个字符时，只提供候选轮次。命令摘要最多保留 64 项。两类候选都不合并链、不继承父任务、不拦截独立提示词。应用内原生子代理和显式接力仍不保存委派内容。
- 候选会话的输入与普通主会话一样先过隐私筛查。启用私有 GitHub 同步后，过筛提示词也会同步。需要跳过时在提示内写“不留档”。过滤无法保证识别所有私人材料。
- 旧版 shell 和 command 关系在新页面和查询中降为候选。原 Git 提交、既有导出目录不改写，过去未保存的提示词不会被补造。客户端身份不能证明后端型号。GLM 经 ZCode 使用时只显示 ZCode。嵌套沙箱无法启动工具时，需另外确认测试是否真正执行。

## 本地证据与会话分享

`~/.local/bin/trail-history share 0123456789` 使用本机轮次编号核对留存步骤和对应会话，默认不清洗也不上传。先在 CommonTraces 设置非空目录允许列表和排除项。支持桌面安装或 PATH 中的 CommonTraces 可识别的 Codex 原始会话，按 0.4.9 验证。一个会话可能跨多个轮次、目录或任务。逐条检查原始输入、回复、工具输出和附件，跳过私人、混合或无权分享的会话。其他客户端保留本地证据，不能从时间线补造对话。

选定后运行 `~/.local/bin/trail-history share 0123456789 --prep`。在本机检查是否允许，要求已装脱敏模型和 Gitleaks，使用 --no-images。输出只存本机 share 子目录。逐行查看整个 trace.cleaned.jsonl、trace.review.json 和 unsure，复核文件名、中文身份信息和内部数据。任何疑问都留在本机。内容变化后需重新清洗复核。

仅在审核完成且确定要发私有草稿时，使用下面命令，替换编号、清洗子目录名、标题、备注和结果。标题写任务，备注写要求、交付和验证边界。结果按这次会话的目标填写 worked、partly、failed 或 unsure。

```sh
~/.local/bin/trail-history share 0123456789 --draft 0123456789-xxxxxxxx --title "任务标题" --notes "要求。交付。已测与未测范围。" --outcome unsure
```

按终端提示核对摘要并输入确认词才会发送。只发送该份无图清洗会话及填写的元数据。不会附加补丁、源码包或 review 文件，没有自动上传、匿名和公开发布入口。草稿也将离开本机。上传结果不明时先在网站核对，避免重复。

## 存储与维护

`~/.local/bin/trail-history storage` 显示分项占用，默认不删除。加 `--compact` 做 Git 无损压缩，加 `--prune` 清理超过 90 天的旧轮次指针和没有留存提交或其他链接引用的旧索引。历史、导出和清洗文件不自动删除。Kimi、ZCode 在来源可读时回收失效游标。

纯本地模式默认 256 MiB 软阈值，包含默认目录内的报告和清洗文件。最多缓存 60 秒，单次写入可超出阈值。达到时停止新增并在 status 提示。移走已核对的导出后运行 storage --compact 刷新。暂停期间的中间步骤和提示无法保证补录。私有同步项目默认不设硬上限，也不再自动删除较早步骤。可在 settings.json 设置正数 limit_mib 并重启监听器。其他项目、安装回退目录、外部导出和 CommonTraces 自己的缓存不计入。

## 安装与升级

在新版解压目录执行 `python3 setup.py upgrade`，然后运行 `python3 setup.py check`。支持已启用的 0.3.0、0.4.0、0.5.0、0.5.1、0.6.0、0.6.1、0.7.0-beta.1、0.7.0-beta.2、0.7.0-beta.3、0.7.0-beta.4、0.7.0-beta.5、0.7.0-beta.6、0.7.0、0.8.0、0.9.0、1.0.0-rc.1 至 1.0.0-rc.4 安装或本版重装。前台手动模式需先停止 watch。安装目录为 ~/.local/share/trail-history。保留项目范围、历史、私有远端、钩子和扫描策略，设置迁移至 schema 1。后台模式重新注册并校验服务版本与模块摘要。使用 DeepSeek 时，下次重启相应客户端会加载新桥接。安装和升级在捕获到错误时回滚，不能保证断电或系统强制终止时跨文件原子性。

本分支为跨平台候选版。manifest.json 为版本与运行文件清单。仅在可信来源取得的包上运行安装器。

## 开发和许可

在完整源码目录用 `python3 -IB test_suite.py` 运行 macOS 单元和回归测试。使用 `node tests/bridge.mjs python3` 核对模拟桥接，`python3 -IB tests/portable.py` 核对跨平台留档和恢复。测试使用临时账号和合成项目，需要 Git、Gitleaks 和 Python。桌面包附带 `selftest.py`。CI 定义包括三端安装、升级、402 个文件的双向交叉重放及本机模拟模型。CI 配置本身不代表某个版本已经实测通过。`tests/upgrades.py` 从 Git 历史提取 beta.3 到 0.9.0 的七份旧程序，使用临时目录和模拟更新源。

本项目按 [MIT + No Capture License 1.1](LICENSE) 公开源码，标识为 `LicenseRef-MITNC-1.1`。该许可依据行为规定排除范围，不符合 OSI 开源定义。使用、修改及分发前请阅读完整条款和[上游说明](https://github.com/the-shop/mitnc/tree/v1.1)。独立重放包内的 LICENSE-TrailHistory 随 replay.py 提供，项目自身的源码和数据仍需单独确认分享权限。
