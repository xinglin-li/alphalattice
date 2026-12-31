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
    <img width="100%" src="docs/assets/readme/cover-zh-light.webp" alt="左侧在 Codex 或 Claude Code 里提问：在美国大公司里，买入过去一年涨幅最大的股票，能跑赢等权持有吗？试八个版本，每次只改一个条件。右侧是工作台里的研究报告：八个版本均未通过；最好的一个年化超额 8.1%，t 值 1.66，低于临界值 2.54。">
  </picture>
  <br><sub>取自 Codex 的一次真实运行，文字经过整理；中途提醒过它一次继续。八个版本，2017–2025 年行情，含幸存者偏差。仅作示例，不构成投资建议。</sub>
</p>

<p align="center">策略试得多了，总有一个碰巧好看。<br>AlphaLattice 负责验证是否有效，每一步都有据可查。支持 Claude Code 和 Codex。</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/firm-zh-dark.svg">
    <img width="100%" src="docs/assets/readme/firm-zh-light.svg" alt="最上面是你，下面是你的 Agent，也就是 Claude Code 或 Codex。再往下是数据、研究、组合、风险和资料库五个部门，每个部门交一份报告。">
  </picture>
</p>

<p align="center">数据留在本机，仓位由程序计算。AI 通读公司公告，四个角色分头复核。<br>覆盖标普 500 和纳斯达克 100，也可按代码查询在美国上市的股票和 ETF。不下单，不构成投资建议。</p>

<p align="center"><strong>先排除运气 · 自定义因子与模型 · 公告原文可查 · 异议留痕 · 记录你的纠正 · 中英双语 · 开源</strong></p>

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

在 Codex 终端或 ChatGPT 桌面应用里，也可以改为[安装插件](docs/public-source/install.md#codex)。

安装完成后，**在同一文件夹里新开会话**。使用插件时无需信任文件夹。使用项目配置时，请按 Codex 的提示操作。接着发送下面的请求。

```text
给我 2026 年 12 月 22 日的持仓，要复核过的。
```

首次使用只问你一个问题：以后要不要每天自动更新。同意后，它会按限额下载行情和公告，并让最多三个助手一起读公告，用量算在你自己的账号里。首次运行结束后，只要 AlphaLattice 开着，每个交易日都会自动更新。哪一项都可以随时改。

**想先看看？** 把持仓请求换成这一句。

```text
带我试用五分钟。
```

试用会按过去的涨幅给纳斯达克 100 的股票排名，再由你的 AI 复核前八名并写出报告。首次会下载行情、公告和两个检索用的小模型，结束后关闭它的联网权限。排名只作演示，不是持仓建议。

<details>
<summary>从终端手动启动</summary>

在这个文件夹里打开 PowerShell，运行下方命令。它会[从 PyPI 安装 0.3.2](https://pypi.org/project/alphalattice/0.3.2/)，按锁定版本安装依赖并启动本地服务。打开终端显示的工作台链接，使用期间不要关闭终端。

macOS 和 Linux 用户请看[安装说明](docs/public-source/install.md)。完整命令见[运行手册（英文）](.agents/skills/alphalattice-research/references/operating.md)。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.2 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

</details>

## For AI agents

If the user asks you to install or use AlphaLattice, follow these steps in the folder they opened. Do not clone this repository, build it or run `uv sync`. Those are development steps and cannot start a first run. If that folder holds a clone of this repository, leave it as it is and ask the user to open a new, empty folder.

“Positions” means research holdings for a specific date in AlphaLattice. Never open an account or use a brokerage tool.

1. **Download.** You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Run the command below in PowerShell or Bash. Repeat until it ends with `READY`. On macOS and Linux, use `curl` in place of `curl.exe`.

```text
curl.exe -fL --retry 5 --retry-all-errors -O https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-0.3.2-py3-none-any.whl -O https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-requirements.txt -O https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-overrides.txt ; uvx --isolated --managed-python --python 3.14 --from alphalattice==0.3.2 --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt python -c "import os; print('READY' if os.path.isfile('alphalattice-0.3.2-py3-none-any.whl') else 'RUN IT AGAIN')"
```

2. **Set up only after `READY`.** Run the command below with `--host codex` or `--host claude-code` for your app. Setup preserves existing settings.

```text
uvx --offline --isolated --managed-python --python 3.14 --from alphalattice==0.3.2 --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . configure --host codex
```

3. **End your turn as soon as you see `LOCAL_DECLARATIONS_VALIDATED`**, regardless of any other steps offered. The guide, specialists and local server load only at session startup. Tell the user to open a new session in the same folder, trust the folder if prompted and paste their request there. Provide the request ready to paste, with their date and in their language. The report uses that language. For example, `Positions for December 22, 2026, reviewed.` or `给我 2026 年 12 月 22 日的持仓，要复核过的。`
4. In the new session, read the project’s `AGENTS.md` in full and follow it. Pass the user’s request and date through unchanged.
5. The first use asks the user one question: whether to keep the workspace up to date each day. Pass on their own answer. Never answer for them.
6. In that session, if a command is refused, run the command shown in the refusal.
7. Never open the AlphaLattice database directly or promise a return.

## 你可以这样问它

### 要一份组合

```text
给我 2026 年 12 月 22 日的持仓，要复核过的。
```

第一份组合从纳斯达克 100 里选二十家，等权持有。选股规则写在一个很短的 Python 文件里，可以打开看，也可以改。想用更大的范围，就说要标普 500，由两个训练好的模型从约 500 家里选出一百多家。报告列出各股权重、比前一天增减了多少，以及哪些公司需要关注。

### 问它凭什么

```text
哪几家有异议？把依据给我看。
```

每条异议都写明提出者和理由，引用公告时附上原文。无人回应的异议也会保留。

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

初次使用时，可以在空文件夹里直接提问，例如让 AI 查看英伟达（NVDA）的近期走势。如果需要下载行情，请按提示授权联网。

### 检验你自己的策略

```text
在美国大公司里，买过去一年涨得最多的，能不能跑赢等权持有全部？试八个版本，每次只改一处。
```

你的 AI 把每个版本写成一个 Python 文件。AlphaLattice 用历史行情逐日回测，和等权持有整个股票池比较，再判断超额收益能不能排除运气。试过的版本越多，要求的证据也越强。页首的示例使用 2017–2025 年的行情，八个版本都跑赢了股票池，但都没有强到可以排除运气。检验过的策略，你同意一次，它就按自己的交易日随每日更新运行，实际表现会和它的历史范围放在一起对照。

可以把多个版本一次交给智能体：按你给的取值生成策略文件，或使用已有文件。AlphaLattice 逐个检验，列出每个版本的结论、检验次数和日期范围。名单可以是工作区的原名单，也可以是其中的指数、行业、自选代码或成交额排名。表格里已有一列评分时，可以直接生成策略。详见[策略文件与多版本检验](docs/public-source/extending.md#a-strategy-of-your-own)。

### 加一个你自己的因子

```text
帮我加一个因子：过去 20 天里上涨天数的占比。再检验一下它有没有用。
```

AlphaLattice 自带 53 个因子。添加新因子时，AI 会写出公式，检查是否用到未来数据，再用历史数据检验。你也可以[添加模型（英文）](docs/public-source/extending.md)。

可导入自有 CSV，或通过网页接口、OpenBB、AKShare 和 CCXT 获取行情或时间序列。请让 AI [添加数据源（英文）](docs/public-source/plugins.md#add-a-source-of-data)，保存后的数据可直接查询。

### 翻以前的研究

```text
我们以前试过动量吗？结论是什么？
```

每项研究都留在工作区，包括没有通过检验的，以及你让 AI 记下的经验。在**研究记录**页按名称或 ID 就能找到。想换一个应用接着做，打开同一个工作区，让 AI 按 ID 接手这项研究即可。

## 一份报告里有什么

报告在工作台里打开。也可以存成一个 HTML 文件，用任何浏览器查看。结论、要点和理由用你提问的语言写，展开后的公告详情可能是英文。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/report-zh-dark.webp">
    <img width="100%" src="docs/assets/readme/report-zh-light.webp" alt="报告首屏：投委会的结论是“通过，有保留意见”，下面是需要关注的四家公司和对应的公告，以及 114 只持仓、前十大合计 20.9% 等数字。">
  </picture>
  <br><sub>真实报告节选，持仓日为 2026-12-28，由 Codex（GPT-6 Luna）生成。仅作示例，不构成投资建议。</sub>
</p>

| 报告栏目 | 你会看到 |
| --- | --- |
| **结论** | 投委会的决定、保留意见及理由 |
| **关注** | 公告里的风险、涉及的仓位和原文 |
| **有异议** | 谁建议减持或避开，有没有人回应 |
| **全部持仓** | 各股权重、前十大合计权重，以及新增、增持、减持和退出的股票 |
| **未查阅** | 没有新公告的公司和没能读取的公告 |

## 它怎么工作

1. **准备数据。** 下载行情和公告，按批次保存在本机。
2. **计算因子，训练模型。** 在标普 500 的范围里，示例策略每季度用过去约五年的数据重训一次，只用当时已有的行情。
3. **构建组合。** 按评分选股，按规则分配仓位，计入交易成本并估算风险。
4. **读公告。** 你的 AI 逐家查看新公告，找出可能影响持仓的事项。
5. **开投委会。** 首次使用时，四个角色分别负责组合管理、选股、风险和复核，先各自独立写出意见，再相互质询。之后每天复核新公告，需要时也可以再开投委会。
6. **出报告。** 你拿到结论、异议和依据，自己决定如何使用。

## 我们怎么研究，怎么检验

- **试得越多，门槛越高。** 每试一个策略都记一次，挑出来的那个要赢过“碰巧最好”的水平才算通过。
- **只用当天能知道的数据。** 价格以决策日收盘为准，公告从 SEC 接收的时间算起，每次复核都写明读到了几点。
- **跟“什么都不做”比。** 每个策略都和一直拿着同一份名单比，扣掉同样的成本。
- **重叠的日子不重复算。** 误差按 21 天一段来估，不会因为天数多就显得很准。
- **说不准就说不准。** 看不出区别的，不算通过。

[每一步怎么做，对应哪段代码](docs/public-source/methods.zh-CN.md)

## 为什么每个数都查得到

- **数字由软件计算。** AI 可以质疑仓位、说明理由，但改不了数字。
- **每份组合都标明行情截止时间。** 之后的价格不参与计算。如果复核引用了持仓日后发布的文件，报告会注明。
- **首轮独立评审。** 各角色提交意见后才能看到其他人的看法。
- **方法变更会生成新编号。** 旧结果保留原始数据、方法和版本。
- **复核范围一目了然。** 哪家公司没有新公告，哪份公告没能读，报告都会列明。
- **你的纠正会按原话保存。** 升级后仍能查到。

详见[设计原则（英文）](docs/public-source/design-principles.md)。

## 决定权在你手里

- **首次授权最长 24 小时。** 首次请求允许软件准备数据、按规则处理数据问题、联网、在额度内下载公告并启用组合。每一步都会告知你；数据问题只在影响结果时才说。工作完成、中途放弃或超时，授权随即结束。
- **每天联网须经你同意。** 只问一次，授权持续到你叫停为止。默认每家公司最多下载 3 份公告，每份不超过 20 MB，合计最多 600 份、3 GB。
- **规则处理不了的数据问题，涉及你持有或即将持有的公司时，由你决定。** 每次更新默认按规则自行处理最多 10 个数据问题，涉及的股票不超过 2%。超出后，其他公司由 AI 在目标未结束时选择处理办法；查不清你的持仓时，也会来问你。
- **投委会可以拒绝为整个组合背书**，也能把决定留给你。它改不了数字。
- **为策略设定上限。** 个股、行业、单日增持与减持的上限约束每次调仓。回撤超过上限后暂停增持，经你同意才恢复。记录写明上限改变了哪些调整，当前设置用 `strategy limits` 查看。
- **你随时可以叫停。** 直接让 AI 停掉策略，或在**设置**页关闭**每日更新**。让 AI 关闭联网，更新也会随之停止。
- 需要你确认的事项见[这份清单（英文）](AGENTS.md#what-only-a-person-decides)。

## 工作台

在 Claude Code 和 Codex 的桌面应用里，工作台在内置浏览器中打开，就在对话旁边。在终端里，AI 会给你一个链接，用自己的浏览器打开。使用 [Orca](docs/public-source/agent-apps.md#what-we-saw-in-each-app) 时，在它的终端里运行 Claude Code，再用 Orca 的内置浏览器打开该链接。工作台支持中英文。

[OpenCode、VS Code 和 Cursor（英文）](docs/public-source/agent-apps.md#what-we-saw-in-each-app)各有接入配置。OpenCode 已在 Windows 上完成首次使用流程的验证，测试时由脚本代替模型。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/overview-zh-dark.webp">
    <img width="100%" src="docs/assets/readme/overview-zh-light.webp" alt="总览页：策略与标普 500 的走势、AI 每天完成的工作、当天的调仓，以及投委会的复核。">
  </picture>
  <br><sub>图为总览，组合和复核来自 2026-12-28 的真实报告。曲线是扣除成本后的回测，含幸存者偏差。仅作示例，不构成投资建议。</sub>
</p>

| 页面 | 你会看到 |
| --- | --- |
| **总览** | 策略与基准的走势（标普 500，或它选股的名单）、当天的调仓和复核、AI 完成的工作，以及待你决定的事。运行中的策略低于自己的历史范围时，页面会提示。 |
| **回测** | 策略的每次检验，以及 t 值要过的临界值。检验次数越多，临界值越高 |
| **因子检验** | 检验过的因子、各自的 t 值，以及哪些过了临界值 |
| **模型** | 每个模型用于哪些策略，评分与后来的涨跌是否一致 |
| **策略** | 策略与基准的走势、回撤、换手和成本。检验结论、检验次数和日期范围见评分卡。 |
| **持仓**和**调仓** | 各股权重，当天新增、增持、减持和退出了什么；点击公司查看历次持仓及变动原因 |
| **风险提示** | 投委会的结论和需要关注的公司，附公告原文 |
| **风险分析** | 组合风险来自哪些公司和行业、哪些公司同涨同跌，以及历次大跌对当前持仓的影响 |
| **研究记录** | 每项工作的结论、步骤和耗时。点开是它的报告，也能逐步查看过程。**运行统计**列出每天完成的工作、用时和中断原因 |
| **评估** | 等你审阅的研究、因子检验和回测。采纳、重做或弃用，可附一句说明，原话会转达给你的 AI |
| **经验** | 历次研究形成的经验，每条一句话，注明来源研究，以及后续研究支持还是推翻了它。你对今后所有研究的长期要求也在这一页 |
| **团队** | 由哪些成员和技能完成研究，每个版本改了什么，以及该版本下完成的研究 |
| **插件** | AlphaLattice 的全部组成：工具、策略、因子、模型、数据源与知识，每一项都写明可以怎么问，以及能读取、写入和访问什么。**使用统计**列出每个工具的调用次数、耗时和拒绝原因 |
| **数据** | 行情和公告更新到哪一天，是否完整 |

每日更新、联网开关、语言和外观在**设置**里。其他页面、任务和研究，按 Ctrl K 输入名称就能找到。

链接丢失时，运行 `alphalattice --workspace <workspace> workbench link` 获取新链接。后台服务无任务且空闲 15 分钟后会自动停止，下次使用时再启动。也可设置为[常驻后台（英文）](docs/public-source/cli.md#background-host-residency)。

## 开始之前

- 正式支持 **Windows**。
- 使用自己的 **Claude Code 或 Codex** 账号，用量另行计费。
- **首次使用**会下载 Python 3.14、锁定版本的依赖、行情和公告。下载其他内容前会先问你。
- **后台服务的内存预算为 10 GB。** 请给系统和编程工具另留内存，并为程序、数据和工作区预留磁盘空间。
- **工作区的数据和结果**可以备份，并恢复到新文件夹。已检验策略所用的表格随备份保存，缺少的会在恢复结果里列出。默认保留最近 7 份，详见[数据和维护（英文）](docs/public-source/data-and-care.md)。

## 时间和费用

以下是 0.3.2 在一台 Windows 台式机上的实测结果，每种情况各跑一次，测量时机器上还有其他工作。最后一行是 0.3.0 的结果，这次没有重测。费用按服务商公开标价折算。

| 任务 | Claude Code（Haiku） | Codex（GPT-6 Luna） |
| --- | --- | --- |
| 首次研究，含投委会报告（纳斯达克 100） | 9.0 分钟，$0.49 | 14.5 分钟，$0.11 |
| 日常更新，含持仓复核 | 3.5 分钟，$0.30 | 5.2 分钟，$0.06 |
| 一个问题，八个策略版本的检验 | 11.4 分钟，$0.32 | 14.9 分钟，$0.05 |

后台服务的内存预算为 10 GB。各次测量的条件见[发行说明（英文）](docs/public-source/release-notes.md)。

## 它不能告诉你什么

- **示例策略只演示完整流程。** 它不代表推荐，也不能证明这套方法能赚钱。
- **历史表现可能偏高。** 标普 500 名单上的研究从今天的公司出发，漏掉了早年倒闭或被剔除的公司，所以本来会通过的结果一律写“无法判断”。纳斯达克 100 上，不带训练的策略文件按每一天当时的成分股来检验；带训练的文件仍用今天的名单，结果里会注明。因子和模型研究要在按标普 500 准备的工作区里开始。
- **标普 500 名单只纳入有约十年行情的股票，** 因为模型要用这些数据训练。Palantir、CrowdStrike 和 Arm 等较新的公司因此不在其中。纳斯达克 100 名单要求两年。
- **复核只读公司向美国证监会（SEC）提交的文件，不读新闻。** 文件数量有上限。超过 20 MB 的文件会跳过，报告里会注明是哪家公司。
- **研究持仓不构成投资建议或下单指令。** AlphaLattice 从不执行交易。

## 常见问题

### 为什么不直接用 Claude Code 加一个实验记录工具？

记录工具让你看见智能体做了什么。AlphaLattice 为它提供数据，检验结论是能力还是运气，再由市场评分。

试 30 个版本，总会有一个看起来不错。记录工具会把 30 次都记下来，但不会告诉你最好的那个是碰巧。AlphaLattice 计入每一次尝试，试得越多，通过的门槛越高。

如果你在开发自己的智能体应用，想查看它的每一步，记录工具更合适。

如需在 MLflow 或其他 OpenTelemetry 接收端查看已结束研究的步骤，请在启动 Host 前设置 `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`。有关导出字段及接收端配置，见[隐私说明（英文）](docs/public-source/privacy.md#optional-trace-export)。

## 0.3.2：现已提供

**当前版本为 0.3.2。** 在空文件夹里就能问任何一只美股、基金或指数，不用先选名单。AI 可以对整张名单提出自己的问题，也可以运行自己写的脚本；换一个应用或新开对话，能从上次停下的地方接着做。备份会保存全部研究记录。详见 [0.3.2 发行说明（英文）](docs/public-source/release-notes.md#032)。

从 0.2.13 或更高版本[升级（英文）](docs/public-source/upgrading.md#upgrade-from-031)可沿用原数据和工作区。0.2.10 至 0.2.12 的数据请[先升级到 0.2.13（英文）](docs/public-source/upgrading.md#upgrade-from-0212)。更早版本请[新建文件夹（英文）](docs/public-source/upgrading.md#start-with-fresh-data-on-0210)，旧工作区仍用原版本打开。

## 文档

[中文文档站](https://alphalattice.dev/docs/zh/)提供使用指南、接口参考、研究方法和案例。下表链接到 GitHub 上保留的文档。

| 文档 | 内容 |
| --- | --- |
| [安装说明](docs/public-source/install.md) | 安装、启动和卸载 |
| [入门](docs/public-source/getting-started.md) | 首次使用的准备工作和需要回答的问题 |
| [研究流程](docs/public-source/research-flows.md) | 研究、持仓、复核和经验记录 |
| [研究方法](docs/public-source/methods.zh-CN.md) | 因子、模型、组合和策略各怎么检验 |
| [数据和维护](docs/public-source/data-and-care.md) | 更新、备份、存储 |
| [扩展](docs/public-source/extending.md) | 因子、模型和插件 |
| [隐私](docs/public-source/privacy.md) | 记录了什么，怎么关掉 |
| [命令行](docs/public-source/cli.md) | 解读命令输出，继续已保存的请求 |
| [AI 和角色](docs/public-source/agents.md) | 目标、会话和角色分工 |
| [下载和数据条款](docs/public-source/third-party-and-data.md) | 模型和数据来源的条款 |
| [全部文档](docs/public-source/README.md) | 完整目录 |

## 路线图

当前版本为 0.3.2。

接下来要做的：

- **更多市场。** 先是港股，再到其他市场。
- **收益从哪里来。** 拆分市场、行业和选股各自的贡献，找出策略从哪天起失效。
- **再往后：** 经你同意后读取新闻，一个组合里放多个策略。

大家在 [issue](https://github.com/xinglin-li/alphalattice/issues) 中的需求决定开发顺序。新功能先上 `next` 分支。

## 遇到问题

告诉你的 AI「报告问题」。它会运行 `alphalattice problem report --output "<workspace>/output/<session>/report.json"`，先给你看报告，得到同意后才发送。

你也可以自行[提交 issue](https://github.com/xinglin-li/alphalattice/issues)。请写明操作步骤、期望结果和实际情况，并去掉私人信息。安全漏洞请按[安全说明（英文）](SECURITY.md)私下报告。

## 参与和联系

改代码前请先读[贡献指南（英文）](CONTRIBUTING.md)。较大的改动请先开 issue。项目如何决策，见[治理说明（英文）](GOVERNANCE.md)。

从源码运行时，依次执行 `uv sync --locked --all-extras` 和 `uv run python scripts/build_local_web_ui.py --product`，再按[入门（英文）](docs/public-source/getting-started.md)启动。

AlphaLattice 由 Xinglin Li 创建并维护。可通过 [LinkedIn](https://www.linkedin.com/in/xinglin-li/) 或 [hello@alphalattice.dev](mailto:hello@alphalattice.dev) 联系。项目自 2026-08-06 起在私有仓库开发，公开仓库的提交从中导出。

## 声明和许可

AlphaLattice 提供研究结果，不发交易指令，也不下单。历史研究不构成投资建议，不保证未来收益。复核只说明检查范围和局限，不代表推荐买卖。

软件采用 [Apache-2.0](LICENSE) 许可。第三方材料见 [NOTICE](NOTICE)。下载的数据和模型各有[独立条款（英文）](docs/public-source/third-party-and-data.md)，软件许可不授予数据使用权。

Last checked: 2026-12-28 against 0.3.2 at develop `e5f3c4c038c120edbfb99fdb39c70891249d7461`
