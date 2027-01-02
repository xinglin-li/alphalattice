<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/lockup-dark.svg">
    <img width="360" src="docs/assets/readme/lockup-light.svg" alt="AlphaLattice">
  </picture>
</p>

<h3 align="center">你提出问题，AI 完成研究。</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/cover-zh-dark.webp">
    <img width="100%" src="docs/assets/readme/cover-zh-light.webp" alt="左侧在 Codex 或 Claude Code 里提问：在美国大公司里，买入过去一年涨幅最大的股票，能跑赢等权持有吗？试八个版本，每次只改一个条件。右侧是工作台里的研究报告：八个版本均未通过；最好的一个年化超额 15.7%，t 值 2.53，略低于临界值 2.54。">
  </picture>
  <br><sub>图示取自一次 Codex 实际研究。表述经整理，回测结束后另行提示生成结论。八个版本使用 2017–2025 年行情，含幸存者偏差。本例不构成投资建议。</sub>
</p>

<p align="center"><strong>策略回测与超额收益检验 · 逐项可核查的研究依据</strong><br>支持 Claude Code 和 Codex。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/firm-zh-dark.svg">
    <img width="100%" src="docs/assets/readme/firm-zh-light.svg" alt="研究流程示意：用户提出研究请求，由 Claude Code 或 Codex 协调数据、研究、组合、风险与资料五个部门，各部门分别提供报告。">
  </picture>
</p>

<p align="center"><strong>持仓与风险报告 · 公告原文与独立复核 · 本地研究记录</strong><br>研究数据保存在本机，持仓由软件计算。支持标普 500 和纳斯达克 100，也可按代码查询美国、香港、沪深、伦敦和东京上市的股票及 ETF。AlphaLattice 不下单，研究结果不构成投资建议。</p>

<p align="center"><strong>自定义因子与模型 · 异议及纠正记录 · 中英双语 · 开源</strong></p>

<p align="center">
  <a href="#开始使用"><strong>开始使用</strong></a> &nbsp;·&nbsp; <a href="https://alphalattice.dev/example/report-zh.html"><strong>查看真实报告</strong></a> &nbsp;·&nbsp; <a href="https://alphalattice.dev/docs/zh/"><strong>文档</strong></a> &nbsp;·&nbsp; <a href="README.md"><strong>English</strong></a>
</p>

<p align="center">
  <a href="LICENSE"><img alt="Apache 2.0" src="https://img.shields.io/badge/License-Apache_2.0-blue.svg"></a>
  <a href="docs/public-source/getting-started.md"><img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB.svg"></a>
  <a href="docs/public-source/getting-started.md"><img alt="uv, locked" src="https://img.shields.io/badge/uv-locked-261230.svg"></a>
  <a href="https://github.com/wilsonfreitas/awesome-quant"><img alt="Mentioned in Awesome Quant" src="https://awesome.re/mentioned-badge.svg"></a>
</p>

## 开始使用

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后，请在 Claude Code 或 Codex 中打开一个新建的空文件夹。Windows 为正式支持的平台。macOS 和 Linux 已完成安装与离线首次使用验证。

**Claude Code 2.1.275 或更高版本**

依次发送以下三条消息。第二条消息若返回终端命令，请先在当前文件夹运行该命令，再发送持仓请求。

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

```text
/alphalattice:start
```

```text
用 AlphaLattice 从纳斯达克 100 帮我建一个投资组合，给我看最近一个交易日的持仓和复核结果。
```

**Codex**

请先提交安装请求。

```text
按 https://github.com/xinglin-li/alphalattice 的 README 里 "For AI agents" 一节，在这个文件夹里装好 AlphaLattice。
```

在 Codex 终端或 ChatGPT 桌面应用中，也可选择[安装插件](docs/public-source/install.md#codex)。

安装完成后，请在**同一文件夹内开启新会话**。插件方式无需将文件夹设为受信任。若采用项目配置，请按 Codex 提示操作。随后发送持仓请求。

```text
用 AlphaLattice 从纳斯达克 100 帮我建一个投资组合，给我看最近一个交易日的持仓和复核结果。
```

首次使用只需确认一项决定，即是否启用每日更新。获准后，AlphaLattice 在规定上限内下载行情及公告，最多由三个辅助智能体并行阅读公告。智能体用量计入你的账号。首次研究结束后，AlphaLattice 运行期间可在每个交易日自动更新。此项设置可随时更改。

**五分钟试用**

如需先查看流程，可改用以下请求。

```text
带我试用五分钟。
```

试用按历史涨幅排列纳斯达克 100 成分股，由智能体复核前八名并出具报告。首次试用会下载行情、公告与两个小型检索模型。试用结束后，该次联网权限随即关闭。排名仅用于展示流程。

<details>
<summary>从终端手动启动</summary>

Windows（PowerShell）：

```powershell
irm https://alphalattice.dev/install.ps1 | iex
```

macOS 与 Linux：

```bash
curl -LsSf https://alphalattice.dev/install.sh | sh
```

请在新终端进入一个新的空文件夹，然后运行 `alphalattice serve`。系统要求、停止与卸载步骤见[安装说明（英文）](docs/public-source/install.md#in-a-terminal)。

</details>

## For AI agents

If the user asks you to install or use AlphaLattice, follow these steps in the folder they opened. Do not clone this repository, build it or run `uv sync`. Those are development steps and cannot start a first run. If that folder holds a clone of this repository, leave it as it is and ask the user to open a new, empty folder.

“Positions” means research holdings for a specific date in AlphaLattice. Never open an account or use a brokerage tool.

1. **Download.** You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Run the command below in PowerShell or Bash. Repeat until it ends with `READY`. On macOS and Linux, use `curl` in place of `curl.exe`.

```text
curl.exe -fL --retry 5 --retry-all-errors -O https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-0.3.4.1-py3-none-any.whl -O https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-requirements.txt -O https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-overrides.txt ; uvx --isolated --managed-python --python 3.14 --from alphalattice==0.3.4.1 --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt python -c "import os; print('READY' if os.path.isfile('alphalattice-0.3.4.1-py3-none-any.whl') else 'RUN IT AGAIN')"
```

2. **Set up only after `READY`.** Run the command below with `--host codex` or `--host claude-code` for your app. Setup preserves existing settings.

```text
uvx --offline --isolated --managed-python --python 3.14 --from alphalattice==0.3.4.1 --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . configure --host codex
```

3. **End your turn as soon as you see `LOCAL_DECLARATIONS_VALIDATED`**, regardless of any other steps offered. The guide, specialists and local server load only at session startup. Tell the user to open a new session in the same folder, trust the folder if prompted and paste their request there. Provide the request ready to paste in their language, with the list and the day they named, if they named any. The report uses that language. For example, `Use AlphaLattice to build a Nasdaq-100 portfolio and show its positions for the latest trading day, reviewed.` or `用 AlphaLattice 从纳斯达克 100 帮我建一个投资组合，给我看最近一个交易日的持仓和复核结果。`
4. In the new session, read the project’s `AGENTS.md` in full and follow it. Pass the user’s request and date through unchanged.
5. The first use asks the user one question: whether to keep the workspace up to date each day. Pass on their own answer. Never answer for them.
6. In that session, if a command is refused, read what the refusal says. Where it offers a command, run that one.
7. Never open the AlphaLattice database directly or promise a return.

## 可直接提出的研究请求

### 查询经复核的持仓

```text
用 AlphaLattice 从纳斯达克 100 帮我建一个投资组合，给我看最近一个交易日的持仓和复核结果。
```

首份持仓为纳斯达克 100 中的二十家公司，采用等权配置。选股规则位于一个简短的 Python 文件中，可查看或修改。若指定标普 500，则由两个已训练的模型从约 500 家公司中选出一百余家。报告列明各股权重、较前一交易日的变动，以及需要关注的公司。

### 查阅异议及其依据

```text
哪几家有异议？把依据给我看。
```

异议条目列明提出意见的成员与具体理由。涉及公告时，可查阅所引用的原文。尚无回应的异议也会保留在报告中。

<a id="two-ways-to-use-alphalattice"></a>

### 更新下一交易日的持仓

```text
给我下一个交易日的持仓，要复核过的。
```

在同一文件夹内开启新会话，即可按更新后的数据继续原组合。前次尚未完成的研究也可继续执行。

### 检验一个市场假设

```text
上个月涨得最多的股票，接下来还会涨吗？
```

AlphaLattice 使用本机数据计算这些股票在随后 1、5 或 21 个交易日的表现。结果列出支持证据、数据缺失与无法确定的情形。每次尝试均可查询。

也可在空文件夹直接询问个股，例如查询英伟达（NVDA）的近期走势。该问题已授权读取英伟达与本次查询有关的公开行情，无需另行确认。

### 检验自编策略

```text
在美国大公司里，买过去一年涨得最多的，能不能跑赢等权持有全部？试八个版本，每次只改一处。
```

智能体将各版本写成独立的 Python 文件。AlphaLattice 按历史行情逐日回测，以同期等权持有同一股票名单为基准，检验超额收益是否达到统计显著。尝试次数越多，检验所需的临界值越高。页首示例使用 2017–2025 年行情，以等权持有为基准，七个版本领先，一个落后，八个版本均未通过显著性检验。策略经检验后，可在你确认时纳入每日更新，并在对应交易日运行。后续结果与该策略自身的历史区间对照。

同一请求可提交多个版本，由智能体按指定取值生成策略，或使用已有文件。AlphaLattice 分别报告各版本结论、尝试次数与检验日期范围。可以沿用工作区名单，也可选择支持的指数、行业、自选代码或成交额排名。已有评分列的表格也可用于生成策略。参见[策略文件与多版本检验](docs/public-source/extending.md#a-strategy-of-your-own)。

### 添加研究因子

```text
帮我加一个因子：过去 20 天里上涨天数的占比。再检验一下它有没有用。
```

AlphaLattice 提供 53 个内置因子。新增因子时，智能体编写公式，检查是否引用了当时尚不可取得的数据，再以历史数据开展检验。也可[添加模型（英文）](docs/public-source/extending.md)。

可导入自有 CSV，或通过网页接口、OpenBB、AKShare、CCXT 获取行情及时间序列。请让智能体[添加数据源（英文）](docs/public-source/plugins.md#add-a-source-of-data)。数据保存后可直接查询。

### 查阅既有研究

```text
我们以前试过动量吗？结论是什么？
```

工作区保存全部研究，包括未通过检验的结果，以及你要求智能体保留的经验。在**研究记录**页可按名称或编号查阅。更换智能体应用时，请打开同一工作区，并指定原研究的编号。

## 报告可查阅哪些内容

工作台可打开报告，也可将报告保存为单个 HTML 文件后用浏览器查阅。结论、要点与理由采用提问语言。展开后的公告详情可能保留英文。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/report-zh-dark.webp">
    <img width="100%" src="docs/assets/readme/report-zh-light.webp" alt="报告首屏：投委会的结论是“通过，有保留意见”，下面是需要关注的五家公司，每家列出风险、权重和对应的公告。">
  </picture>
  <br><sub>真实报告节选，持仓日为 2026-12-28，由 Codex（GPT-6 Luna）生成。仅作示例，不构成投资建议。</sub>
</p>

| 报告栏目 | 可查阅内容 |
| --- | --- |
| **结论** | 投委会的决定、保留意见及依据 |
| **关注** | 公告涉及的风险、对应持仓权重及原文 |
| **有异议** | 建议减持或退出的成员、理由及答复 |
| **全部持仓** | 个股权重、前十大合计权重，以及新增、增持、减持和退出情况 |
| **未查阅** | 未提交所查阅类别报告的公司，以及无法读取的公告或公告清单 |

## 研究如何完成

1. **准备数据。** 将行情与公告分批下载并保存在本机。
2. **计算因子并训练模型。** 以标普 500 的示例策略为例，每季度使用过去约五年、截至当时已可取得的行情重新训练。
3. **构建组合。** 按评分筛选股票，依规则确定权重，并估算风险和交易成本。
4. **阅读公告。** 智能体逐家公司检查新公告，识别可能影响持仓的事项。
5. **进行投委会复核。** 首次使用时，组合管理、选股、风险与复核四个角色先分别提交独立意见，再就分歧质询。其后按日复核新公告，需要时可再次召开投委会。
6. **出具报告。** 报告列出结论、异议与依据，供你自行决定如何使用。

## 研究采用哪些检验标准

- **计入全部尝试。** 在此检验的每个版本，以及你告知的其他尝试，均计入次数。入选策略须达到与该次数对应的临界值，方可认定其超额收益具有统计显著性。
- **使用决策时点已可取得的数据。** 行情以决策日收盘为准，公告以 SEC 接收时间为准。报告列明公告复核截止时间。
- **采用同一名单的持有基准。** 将策略与同期持续持有同一股票名单的表现比较，两者按同一原则计入交易成本。
- **考虑收益时段重叠。** 按 21 天分段估计误差，以反映重叠时段收益之间的相关性，不高估证据强度。
- **结论与证据强度一致。** 证据未达到检验标准时，报告注明未能确认显著差异。

[查阅研究步骤及对应代码](docs/public-source/methods.zh-CN.md)

## 如何核查报告数字

- **结果可复算。** 持仓、收益与风险数字由软件计算。智能体可提出质疑与理由，计算结果保持原样。
- **时点可追溯。** 组合记录标明行情截止时间。较晚的行情不参与计算，复核引用持仓日后发布的文件时会注明。
- **首轮意见独立。** 各成员提交首轮意见后，才可查看其他成员的意见。
- **版本可区分。** 方法变更会生成新编号，既有结果仍附原始数据、方法与版本。
- **范围可核对。** 报告注明哪些公司未提交所查阅类别的报告，以及哪些公告或公告清单未能读取。
- **纠正可查阅。** 你对研究所作的纠正按原话保存，升级后仍可查阅。

详见[设计原则（英文）](docs/public-source/design-principles.md)。

## 哪些决定由你作出

- **首次授权最长 24 小时。** 授权用于准备数据、在规则内处理数据问题、联网、在上限内下载公告及启用组合。每一步均说明进展，数据问题影响结果时会单独提示。工作完成、放弃或超时后，授权结束。
- **具名查询授权一次公开数据读取。** 点明公司、基金或指数时，AlphaLattice 仅为当前问题读取相关公开数据。传输内容与接收方见[隐私说明](https://alphalattice.dev/docs/zh/guide/handbook/privacy/)。
- **每日联网由你批准。** 一次批准后，授权持续至你撤回。默认每家公司最多下载 3 份公告，单份不超过 20 MB，合计上限为 600 份、3 GB。
- **超出规则且涉及持仓的数据问题由你决定。** 每次更新默认按规则处理最多 10 个问题，涉及股票不超过 2%。超出这一范围时，智能体可在目标仍有效时处理不涉及现有或拟持有股票的问题。若无法核实持仓，仍需由你确认。
- **投委会可以拒绝认可整份组合，或将决定提交给你。** 复核不改变计算结果。
- **策略接受你设定的上限。** 个股、行业及单日增持和减持上限约束每次调整。回撤超过上限时暂停增持，经你确认后才恢复。记录列明哪些调整受上限影响，可用 `strategy limits` 查看当前设置。
- **可随时停止策略或每日更新。** 请向智能体提出停止请求，或在**设置**页关闭**每日更新**。关闭联网也会停止更新。
- 其他需确认的决定见[授权清单（英文）](AGENTS.md#what-only-a-person-decides)。

## 工作台

Claude Code 和 Codex 桌面应用可在对话旁的内置浏览器中打开工作台。使用终端时，智能体会给出可用浏览器打开的链接。在 [Orca](docs/public-source/agent-apps.md#what-we-saw-in-each-app) 中，可从其终端运行 Claude Code，再在内置浏览器中打开该链接。工作台提供中文和英文。

[OpenCode、VS Code 和 Cursor（英文）](docs/public-source/agent-apps.md#what-we-saw-in-each-app)各有接入配置。OpenCode 已在 Windows 验证首次使用流程，验证时使用脚本代替模型。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/overview-zh-dark.webp">
    <img width="100%" src="docs/assets/readme/overview-zh-light.webp" alt="总览页：策略与标普 500 的走势、AI 每天完成的工作、当天的调仓，以及投委会的复核。">
  </picture>
  <br><sub>图为总览，组合和复核来自 2026-12-28 的真实报告。曲线是扣除成本后的回测，含幸存者偏差。仅作示例，不构成投资建议。</sub>
</p>

| 页面 | 可查阅内容 |
| --- | --- |
| **总览** | 策略与基准的走势，基准为标普 500 或策略使用的名单。另可查阅当日调仓、复核、已完成的工作及待确认事项。运行中的策略低于自身历史区间时会显示提示。 |
| **回测** | 各次策略检验的结果、t 值与对应临界值。尝试次数增加时，临界值相应提高。 |
| **因子检验** | 各因子的 t 值，以及是否达到临界值。 |
| **模型** | 模型由哪些策略使用，模型评分与随后收益是否一致。 |
| **策略** | 策略及基准走势、回撤、换手与成本。评分卡列明检验结论、尝试次数及日期范围。 |
| **持仓**和**调仓** | 各股权重以及当日新增、增持、减持和退出情况。选中公司可查阅历次持仓及变动理由。 |
| **风险提示** | 投委会结论、需关注的公司及有关公告原文。 |
| **风险分析** | 各公司和行业的风险贡献、个股联动情况，以及以往大幅下跌对当前持仓的影响。 |
| **研究记录** | 历次研究的结论、步骤、耗时和报告。**运行统计**列明每日完成情况、用时与中断原因。 |
| **评估** | 可采纳、要求重做或弃用待审阅的研究、因子检验与回测。附加说明会按原话转交智能体。 |
| **经验** | 历次研究形成的经验及其来源，后续研究是否支持各条经验，以及你对未来研究的长期要求。 |
| **团队** | 研究成员、所用技能、历次版本变更，以及对应版本完成的研究。 |
| **插件** | 工具、策略、因子、模型、数据源与知识的用途及权限。**使用统计**列出调用次数、耗时与拒绝原因。 |
| **数据** | 行情与公告更新到哪一天，以及数据是否完整。 |

可在**设置**中管理每日更新、联网、语言与外观。按 Ctrl K 可按名称查找其他页面、任务和研究。

若需重新取得工作台链接，请运行 `alphalattice --workspace "<workspace>" workbench link`。后台服务没有待办事项且空闲 15 分钟时会停止，并在下次使用时重新启动。也可将其设为[常驻后台（英文）](docs/public-source/cli.md#background-host-residency)。

## 开始之前

- 正式支持 **Windows**。
- 请使用自己的 **Claude Code 或 Codex** 账号。模型用量由服务商另行计费。
- 首次使用需要下载 Python 3.14、锁定版本的依赖、行情和公告。下载其他内容前会征求你的同意。
- 后台服务的内存预算为 **10 GB**。还需为操作系统与编程工具保留内存，并为程序、数据及工作区预留磁盘空间。
- 工作区数据与结果可备份并恢复到新文件夹。经检验的策略所用的表格可随备份保存，缺失的表格会在恢复结果中列明。默认保留最近 7 份备份。详见[数据和维护（英文）](docs/public-source/data-and-care.md)。

## 时间和费用

以下均为同一台 Windows 台式机的单次测量结果。第一项于 2027 年 1 月 1 日用 0.3.4 测得，当时其他工作占用了约 95% 的处理器；第二项测于 0.3.3，最后一项测于 0.3.0，此后未复测。在空文件夹中，从说出第一句话到得到第一个回答，连同安装，Claude Code 在 0.3.4 上用时 106 秒。费用按服务商公布的价格折算。

| 任务 | Claude Code（Haiku） | Codex（GPT-6 Luna） |
| --- | --- | --- |
| 首次研究，含投委会报告（纳斯达克 100） | 13.4 分钟，$0.35 | 18.4 分钟，$0.11 |
| 日常更新，含持仓复核 | 2.7 分钟，$0.26 | 5.9 分钟，$0.07 |
| 同一问题下检验八个策略版本 | 11.4 分钟，$0.32 | 14.9 分钟，$0.05 |

后台服务的内存预算为 10 GB。各次测量的条件见[发行说明（英文）](docs/public-source/release-notes.md)。

## 如何理解结果的局限

- **示例策略仅用于展示研究流程。** 示例不构成推荐，亦不能证明策略能够获得未来收益。
- **幸存者偏差可能抬高历史表现。** 标普 500 研究从当前名单出发，遗漏较早倒闭或被剔除的公司。原本达到通过标准的结果须列为“无法判断”。纳斯达克 100 的非训练策略按各交易日当时的成分股检验。训练策略仍使用当前名单，报告会注明。因子可在任一名单上检验；训练模型须使用已按标普 500 准备的工作区。
- **行情历史有最低要求。** 标普 500 名单只纳入有约十年行情的股票，包括 Palantir、CrowdStrike 与 Arm 在内的较新公司未纳入。纳斯达克 100 名单要求两年记录。
- **复核范围为提交给美国证监会（SEC）的文件。** 新闻不在范围内。文件数设有上限，超过 20 MB 的文件会跳过，报告注明所涉及的公司。
- **研究持仓不构成投资建议或下单指令。** AlphaLattice 不执行交易。

## 常见问题

### AlphaLattice 与实验记录工具有何区别

实验记录工具用于查看智能体完成的步骤。AlphaLattice 还提供用于研究的数据、比较基准和检验方法，并为策略的历史表现给出经过核查的结论。

批量检验 30 个版本后，仅凭表现最优的版本不足以认定结果显著。AlphaLattice 在每个版本首次启动检验时计入一次，智能体申报的在脚本中比较过的版本一并计入；次数越多，临界值越高。版本由文件、所读取的已保存表格行和股票名单共同确定。用虚构数据试运行不计入，未申报的尝试无从得知。

若你正在开发智能体应用，主要需要查阅各个执行步骤，可采用实验记录工具。

如需在 MLflow 或其他 OpenTelemetry 接收端查阅已完成研究的步骤，请在启动后台服务前设置 `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`。导出字段及接收端配置见[隐私说明（英文）](docs/public-source/privacy.md#optional-trace-export)。

## 0.3.4.1：现已提供

**当前版本为 0.3.4.1。** 它修复了 0.3.4 无法在应用中打开旧工作区、也无法完成其升级的问题。在新的空文件夹中提问，即可得到回答。账户对账单可以直接交给智能体，投资所得与转入的资金分开计算。

在别处看到的策略，无论是文章、代码、持仓表还是收益曲线，都可以在扣除交易成本后检验。第一个策略之外，可以再启用一个；策略文件也可以指定受支持的港股名单。智能体还可以查询其他市场的报价，读取你自己的数据库，并在编写的 Python 脚本中使用完整的数据表。详见 [0.3.4.1 发行说明（英文）](docs/public-source/release-notes.md#0341)。

自 0.2.13 或更高版本[升级（英文）](docs/public-source/upgrading.md#upgrade-to-0341)时，可继续使用既有数据与工作区。0.2.10 至 0.2.12 请[先升级到 0.2.13（英文）](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0212)。若使用更早版本，请[新建文件夹（英文）](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#start-with-fresh-data-on-0210)，原工作区仍由原版本打开。

## 文档

[中文文档站](https://alphalattice.dev/docs/zh/)提供使用指南、接口参考、研究方法及案例。以下为可在 GitHub 查阅的文档。

| 文档 | 内容 |
| --- | --- |
| [安装说明](docs/public-source/install.md) | 安装、启动与卸载 |
| [入门](docs/public-source/getting-started.md) | 首次使用的准备与确认事项 |
| [研究流程](docs/public-source/research-flows.md) | 研究、持仓、复核及经验记录 |
| [研究方法](docs/public-source/methods.zh-CN.md) | 因子、模型、组合与策略的检验方法 |
| [数据和维护](docs/public-source/data-and-care.md) | 数据更新、备份及存储 |
| [扩展](docs/public-source/extending.md) | 策略、因子、模型与插件 |
| [隐私](docs/public-source/privacy.md) | 记录范围、数据传输与关闭方式 |
| [命令行](docs/public-source/cli.md) | 读取命令结果与继续已保存的请求 |
| [AI 和角色](docs/public-source/agents.md) | 研究目标、会话及成员分工 |
| [下载和数据条款](docs/public-source/third-party-and-data.md) | 模型与数据来源的适用条款 |
| [全部文档](docs/public-source/README.md) | 文档目录 |

## 路线图

当前版本为 0.3.4.1。

- **扩展市场覆盖。** 策略现已可持有受支持的港股名单。下一步完善港股研究的其余环节，再拓展至其他市场。
- **提供收益归因。** 分析市场、行业和选股对收益的贡献，并识别策略何时开始偏离历史表现。
- **后续计划。** 经你批准后读取新闻，并支持在同一组合中使用多个策略。

开发顺序参考用户在 [issue](https://github.com/xinglin-li/alphalattice/issues) 中提交的需求。新功能先进入 `next` 分支。

## 遇到问题

请向智能体提出「报告问题」。智能体会运行 `alphalattice problem report --output "<workspace>/output/<session>/report.json"`，先呈交报告供你审阅，经你同意后发送。

也可自行[提交 issue](https://github.com/xinglin-li/alphalattice/issues)。请注明操作步骤、预期结果及实际情况，并移除个人信息。安全漏洞请按[安全说明（英文）](SECURITY.md)私下报告。

## 参与和联系

修改代码前，请阅读[贡献指南（英文）](CONTRIBUTING.md)，其中说明了从源码运行的过程。较大改动请先提出 issue。项目决策方式见[治理说明（英文）](GOVERNANCE.md)。

AlphaLattice 由 Xinglin Li 创建并维护。可通过 [LinkedIn](https://www.linkedin.com/in/xinglin-li/) 或 [hello@alphalattice.dev](mailto:hello@alphalattice.dev) 联系。项目自 2026-08-06 起在私有仓库开发，公开仓库的提交从中导出。

## 声明和许可

AlphaLattice 提供研究结果，不发出交易指令，亦不下单。历史研究不构成投资建议，也不保证未来收益。复核说明检查范围及局限，不构成买卖建议。

软件采用 [Apache-2.0](LICENSE) 许可。第三方材料见 [NOTICE](NOTICE)。数据和模型各自适用[独立条款（英文）](docs/public-source/third-party-and-data.md)，软件许可不授予数据使用权。

Last checked: 2027-01-01 against 0.3.4.1 at develop `94651f763dab908aa0530a8dc03ec117baafec1c`
