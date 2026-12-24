<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/lockup-dark.svg">
    <img width="360" src="docs/assets/readme/lockup-light.svg" alt="AlphaLattice">
  </picture>
</p>

<h3 align="center">你的美股投委会，就在 Claude Code 或 Codex 里。</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/cover-zh-dark.png">
    <img width="100%" src="docs/assets/readme/cover-zh-light.png" alt="左侧在 Codex 或 Claude Code 里询问某日持仓，右侧的内置浏览器显示仓位变化和投委会的异议。">
  </picture>
</p>

<p align="center">在对话里说出一个美股交易日，就能在内置浏览器里查看当天的持仓、变化和异议。<br>数据保存在本机，仓位由 AlphaLattice 计算。你的 AI 读公司申报文件，分四个角色复核组合。</p>

<p align="center"><strong>自定义因子和模型 · 可查申报原文 · 保留异议 · 记住你的纠正 · 中英双语 · 开源</strong></p>

<p align="center">
  <a href="#开始使用"><strong>开始使用</strong></a> &nbsp;·&nbsp; <a href="https://xinglin-li.github.io/alphalattice/example/report-zh.html"><strong>看一份真实报告</strong></a> &nbsp;·&nbsp; <a href="docs/public-source/README.md"><strong>文档</strong></a> &nbsp;·&nbsp; <a href="README.md"><strong>English</strong></a><br>
  <sub>图为 0.3 工作台预览，数据来自 2026-12-21 的真实报告。仅作示例，不构成投资建议，也不是当前持仓。</sub>
</p>

<p align="center">
  <a href="LICENSE"><img alt="Apache 2.0" src="https://img.shields.io/badge/License-Apache_2.0-blue.svg"></a>
  <a href="docs/public-source/getting-started.md"><img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB.svg"></a>
  <a href="docs/public-source/getting-started.md"><img alt="uv, locked" src="https://img.shields.io/badge/uv-locked-261230.svg"></a>
  <a href="https://github.com/wilsonfreitas/awesome-quant"><img alt="Mentioned in Awesome Quant" src="https://awesome.re/mentioned-badge.svg"></a>
</p>

## 开始使用

先装好 [uv](https://docs.astral.sh/uv/getting-started/installation/)，再用 Claude Code 或 Codex 打开一个新建的空文件夹。

正式支持 Windows。macOS 和 Linux 已测试安装和离线首次使用。

**Claude Code**（2.1.275 或更高版本）

依次发送三条消息。如果第二条之后收到终端命令，先在这个文件夹里运行，再发第三条。

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```
```text
/alphalattice:start
```
```text
给我 2026 年 12 月 22 日的持仓，要复核过的。
```

**Codex**

先发送安装请求。

```text
按 https://github.com/xinglin-li/alphalattice 的 README 里 "For AI agents" 一节，在这个文件夹里装好 AlphaLattice。
```

安装完成后，**在同一文件夹里新开会话**。如果提示是否信任该文件夹，请选择信任。接着发送下面的请求。

```text
给我 2026 年 12 月 22 日的持仓，要复核过的。
```

首次使用时，你来决定是否允许每天自动联网取数据、由谁阅读申报文件，以及投委会是否每天开会。随时可以改。

<details>
<summary>从终端手动启动</summary>

在这个文件夹里打开 PowerShell，运行下方命令。它会[从 PyPI 安装 0.2.16](https://pypi.org/project/alphalattice/0.2.16/)，按锁定版本安装依赖并启动本地服务。打开终端显示的工作台链接，使用期间不要关闭终端。

macOS 和 Linux 用户请看[安装说明](docs/public-source/install.md)。完整命令见[运行手册（英文）](.agents/skills/alphalattice-research/references/operating.md)。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.2.16 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

</details>

## For AI agents

If the user asks you to install or use AlphaLattice, follow these steps in the folder they opened. Do not clone this repository, build it or run `uv sync`. Those are development steps and cannot start a first run. If you already cloned this repository into that folder, delete that clone first.

“Positions” means research holdings for a specific date in AlphaLattice. Never open an account or use a brokerage tool.

1. **Download.** You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Run the command below in PowerShell or Bash. Repeat until it ends with `READY`. On macOS and Linux, use `curl` in place of `curl.exe`.

```text
curl.exe -fL --retry 5 --retry-all-errors -O https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-0.2.16-py3-none-any.whl -O https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt -O https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt -o alphalattice-codex.toml https://raw.githubusercontent.com/xinglin-li/alphalattice/v0.2.16/.codex/config.toml ; uvx --isolated --managed-python --python 3.14 --from alphalattice==0.2.16 --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt python -c "print('READY')"
```

2. **Set up only after `READY`.** Run the following as one command. End it with the flag for your host, `--host codex` or `--host claude-code`.

```text
mkdir .codex ; cp alphalattice-codex.toml .codex/config.toml ; uvx --offline --isolated --managed-python --python 3.14 --from alphalattice==0.2.16 --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . configure --host codex
```

3. **End your turn as soon as you see `LOCAL_DECLARATIONS_VALIDATED`**, regardless of any other steps offered. The guide, specialists and local server load only at session startup. Tell the user to open a new session in the same folder, trust the folder if prompted and paste their request there. Provide the request ready to paste, with their date and in their language. The report uses that language. For example, `Positions for December 22, 2026, reviewed.` or `给我 2026 年 12 月 22 日的持仓，要复核过的。`
4. In the new session, read the project’s `AGENTS.md` in full and follow it. Pass the user’s request and date through unchanged.
5. Ask the user whether to fetch fresh data online each day, who should read the filings and whether the committee should meet daily. Never answer for them.
6. In that session, if a command is refused, run the command shown in the refusal.
7. Never open the AlphaLattice database directly or promise a return.

## 你可以这样问它

### 要一份组合

```text
给我 2026 年 12 月 22 日的持仓，要复核过的。
```

示例策略通常从约 500 家美国大公司里选出一百多家。报告列出各股占比、比前一天增减了多少，以及哪些公司需要留意。

### 问它凭什么

```text
哪几家有异议？把依据给我看。
```

每条异议都写明提出者和理由，引用申报文件时附上原文。无人回应的异议也会保留。

<a id="two-ways-to-use-alphalattice"></a>

### 第二天接着用

```text
给我下一个交易日的持仓，要复核过的。
```

在同一文件夹新开会话，发这句话就能用新数据更新原组合。上次没做完的工作会接着做。

### 问一个研究问题

```text
上个月涨得最多的股票，接下来还会涨吗？
```

用本机数据检验这些股票在 1、5 或 21 个交易日后的表现。有证据就列出来，没有或拿不准也会说明。每次尝试都能回查。

### 加一个你自己的因子

```text
帮我加一个因子：过去 20 天里上涨天数的占比。再检验一下它有没有用。
```

AlphaLattice 自带 53 个因子。添加新因子时，AI 会写出公式，检查是否用到未来数据，再用历史数据检验。你也可以[添加模型（英文）](docs/public-source/extending.md)。

### 翻以前的研究

```text
我们以前试过动量吗？结论是什么？
```

研究和你让 AI 记下的经验都留在工作区。换会话、换 AI 都能接着用。

## 一份报告里有什么

报告是一个 HTML 文件，用浏览器就能打开。结论、要点和理由用你提问的语言写，展开后的申报文件详情可能是英文。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/report-zh-dark.png">
    <img width="100%" src="docs/assets/readme/report-zh-light.png" alt="报告首屏列出投委会结论、要留意的公司及申报文件、有异议的持仓和复核覆盖范围。">
  </picture>
  <br><sub>真实报告节选，持仓日为 2026-12-23，由 Codex（GPT-6 Luna）生成。仅作示例，不构成投资建议。</sub>
</p>

| 报告栏目 | 你会看到 |
| --- | --- |
| **结论** | 投委会的决定、保留意见及理由 |
| **要留意** | 申报文件里的风险、涉及的仓位和原文 |
| **有异议** | 谁建议减持或避开，有没有人回应 |
| **持仓** | 各股占比、前十大持仓合计占比 |
| **变化** | 新增、增持、减持和退出名单 |
| **未读** | 无新申报的公司和未能读取的文件 |

## 它怎么工作

1. **准备数据。** 下载行情和申报文件，按批次保存在本机。
2. **计算因子，训练模型。** 示例策略每季度用过去约五年的数据重训一次，只用当时已有的行情。
3. **构建组合。** 按评分选股，按规则分配仓位，计入交易成本并估算风险。
4. **阅读文件。** 你的 AI 逐家查看新提交的申报文件，找出可能影响持仓的事项。
5. **开投委会。** 四个角色分别从组合管理、选股、风险和复核的角度提出意见，再相互质询。
6. **出报告。** 你拿到结论、异议和依据，自己决定如何使用。

## 为什么每个数都查得到

- **数字由软件计算。** AI 可以质疑仓位、说明理由，但改不了数字。
- **每份组合都标明行情截止时间。** 之后的价格不参与计算。如果复核引用了持仓日后发布的文件，报告会注明。
- **首轮独立评审。** 各角色提交意见后才能看到其他人的看法。
- **方法变更会生成新编号。** 旧结果保留原始数据、方法和版本。
- **复核范围一目了然。** 哪家公司没有新申报，哪份文件没能读，报告都会列明。
- **你的纠正会按原话保存。** 升级后仍能查到。

详见[设计原则（英文）](docs/public-source/design-principles.md)。

## 决定权在你手里

- **首次授权最长 24 小时。** 首次请求允许软件准备数据、按规则处理数据问题、联网、在额度内获取申报文件并启用组合。每一步都会告知你。工作完成、中途放弃或超时，授权随即结束。
- **每天联网须经你同意。** 只问一次，授权持续到你叫停为止。默认每家公司最多获取 3 份申报文件，每份不超过 10 MB，合计最多 600 份、3 GB。
- **投委会可以拒绝为整个组合背书**，也能把决定留给你。它改不了数字。
- **你随时可以叫停。** 直接告诉 AI，或在「持仓」页操作。
- 需要你确认的事项见[这份清单（英文）](AGENTS.md#what-only-a-person-decides)。

## 工作台

在 Codex 或 Claude Code 的内置浏览器里，能查看持仓、变化、复核意见、研究记录和任务进度。工作台支持中英文。

链接丢失时，运行 `alphalattice --workspace <workspace> workbench link` 获取新链接。后台服务无任务且空闲 15 分钟后会自动停止，下次使用时再启动。也可设置为[常驻后台（英文）](docs/public-source/cli.md#background-host-residency)。

## 开始之前

- 正式支持 **Windows**。在 macOS 上先运行 `brew install libomp` 安装 OpenMP。
- 使用自己的 **Claude Code 或 Codex** 账号，用量另行计费。
- **首次使用**会下载 Python 3.14、锁定版本的依赖、行情和申报文件。下载其他内容前会先问你。
- **后台服务的内存预算为 10 GB。** 请给系统和编程工具另留内存，并为程序、数据和工作区预留磁盘空间。
- **工作区的数据和结果**可备份并恢复到新文件夹。默认保留最近 7 份备份，详见[数据和维护（英文）](docs/public-source/data-and-care.md)。

## 时间和费用

以下是 0.2.16 在一台 Windows 台式机上的实测结果。每种情况各跑一次，其他工作基本暂停。费用按服务商公开标价折算。

| 任务 | Claude Code（Haiku） | Codex（GPT-6 Luna） |
| --- | --- | --- |
| 首次研究，含投委会报告 | 33.4 分钟，$1.54 | 41.9 分钟，$0.32 |
| 日常更新，含持仓复核 | 10.9 分钟，$0.44 | 12.4 分钟，$0.06 |

后台服务的内存预算为 10 GB。各次测量的条件见[发行说明（英文）](docs/public-source/release-notes.md)。

## 它不能告诉你什么

- **示例策略只演示完整流程。** 它不代表推荐，也不能证明这套方法能赚钱。
- **历史表现会偏高。** 研究从今天的公司名单出发，漏掉了早年倒闭或被剔除的公司。
- **默认只纳入有约十年行情的股票。** Palantir、CrowdStrike 和 Arm 等较新的公司因此不在其中。
- **复核只读公司向美国证监会（SEC）提交的文件，不读新闻。** 文件数量有上限。超过 10 MB 的文件会跳过，报告里会注明是哪家公司。
- **研究持仓不构成投资建议或下单指令。** AlphaLattice 从不替你交易。

## 0.2.16：现已提供

**当前版本为 0.2.16。** 新工作区在本机计算复权价格，对同一交易日重复研究会得到一致的持仓。持仓股行情延迟时，软件会标明情况，沿用上次收盘价继续更新。硬盘长期离线也不会触发工作区结果和备份的自动删除。详见 [0.2.16 发行说明（英文）](docs/public-source/release-notes.md#0216)。

从 0.2.13 或更高版本[升级（英文）](docs/public-source/upgrading.md#upgrade-from-02152)可沿用原数据和工作区。更早版本请[新建文件夹（英文）](docs/public-source/upgrading.md#start-with-fresh-data-on-0210)，旧工作区仍用原版本打开。

## 文档

以下文档为英文，安装说明附有中文。

| 文档 | 内容 |
| --- | --- |
| [安装说明](docs/public-source/install.md) | 安装、启动和卸载 |
| [入门](docs/public-source/getting-started.md) | 首次使用的准备工作和需要回答的问题 |
| [研究流程](docs/public-source/research-flows.md) | 研究、持仓、复核和经验记录 |
| [数据和维护](docs/public-source/data-and-care.md) | 更新、备份、存储 |
| [扩展](docs/public-source/extending.md) | 因子、模型和插件 |
| [隐私](docs/public-source/privacy.md) | 记录了什么，怎么关掉 |
| [命令行](docs/public-source/cli.md) | 解读命令输出，继续已保存的请求 |
| [AI 和角色](docs/public-source/agents.md) | 目标、会话和角色分工 |
| [下载和数据条款](docs/public-source/third-party-and-data.md) | 模型和数据来源的条款 |
| [全部文档](docs/public-source/README.md) | 完整目录 |

## 路线图

0.2.16 是 0.2 的最后一个版本。

- **0.3** 计划支持在 Claude Code 或 Codex 里一步安装，还能先试用几分钟，看看报告。工作台和报告会像首图那样在对话旁打开。AI 把你的策略写成代码，平台用历史数据检验。经你同意后，策略每天自动运行，数据不全就停下来通知你。
- **0.4** 计划支持一次筛选全部因子。每个结果都会列出尝试次数，并用调整后的夏普比率（Deflated Sharpe Ratio）和回测过拟合概率（PBO）评估运气的影响。最后用一段此前没看过的数据检验。历史研究会按当时的指数成分股计算，并引入公司财务数据。
- **0.5** 计划让你自选股票范围、运行时间、风险模型和数据源。
- **后续计划**包括宏观数据的首次发布值（ALFRED）、经你同意后读取新闻、多策略组合和稳定版 1.0。

大家在 [issue](https://github.com/xinglin-li/alphalattice/issues) 中的需求决定开发顺序。新功能先上 `next` 分支。

## 遇到问题

告诉你的 AI「报告问题」。它会运行 `alphalattice problem report --output "<workspace>/output/<session>/report.json"`，先给你看报告，得到同意后才发送。

你也可以自行[提交 issue](https://github.com/xinglin-li/alphalattice/issues)。请写明操作步骤、期望结果和实际情况，并去掉私人信息。安全漏洞请按[安全说明（英文）](SECURITY.md)私下报告。

## 参与和联系

改代码前请先读[贡献指南（英文）](CONTRIBUTING.md)。较大的改动请先开 issue。项目如何决策，见[治理说明（英文）](GOVERNANCE.md)。

从源码运行时，依次执行 `uv sync --locked --all-extras` 和 `uv run python scripts/build_local_web_ui.py --product`，再按[入门（英文）](docs/public-source/getting-started.md)启动。

AlphaLattice 由 Xinglin Li 创建并维护。可通过 [LinkedIn](https://www.linkedin.com/in/xinglin-li-381571139/) 或 [xinglin789@outlook.com](mailto:xinglin789@outlook.com) 联系。项目自 2026-08-06 起在私有仓库开发，公开仓库的提交从中导出。

## 声明和许可

AlphaLattice 提供研究结果，不发交易指令，也不下单。历史研究不构成投资建议，不保证未来收益。复核只说明检查范围和局限，不代表推荐买卖。

软件采用 [Apache-2.0](LICENSE) 许可。第三方材料见 [NOTICE](NOTICE)。下载的数据和模型各有[独立条款（英文）](docs/public-source/third-party-and-data.md)，软件许可不授予数据使用权。

Last checked: 2026-12-23 against 0.2.16 at develop `b427c08e0028fd70cdb85d9916fbdef4e600fdfc`
