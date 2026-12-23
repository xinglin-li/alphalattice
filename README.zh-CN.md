# AlphaLattice

[English](README.md) | 简体中文

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.14-3776AB.svg)](docs/public-source/getting-started.md)
[![uv](https://img.shields.io/badge/uv-locked-261230.svg)](docs/public-source/getting-started.md)
[![Mentioned in Awesome](https://awesome.re/mentioned-badge.svg)](https://github.com/wilsonfreitas/awesome-quant)

**给 Claude Code 或 Codex 一个日期，看看那天的美股研究组合。哪些股票入选了？各占多少？评审对哪些持仓有异议？**

AlphaLattice 是在你电脑上运行的开源量化研究软件。可以先试一个过去的交易日：

> 给我 2026 年 12 月 22 日的持仓，要复核过的。告诉我有哪些风险，评审有什么不同意见。

AlphaLattice 算出持仓、占比和风险估计。你的 AI 阅读公司向美国证监会提交的文件，再分别从选股、风险、复核和组合管理四个角度讨论持仓。

**评审可以质疑占比，但改不了数字。** 比如，评审认为某只股票占比过高，只需指出是哪只股票，报告里的占比由软件从计算记录中填入。

![某日报告的首屏：结论为通过，三只持仓有异议；下面依次是要留意的持仓、谁提出异议、占比最大和变动最大的持仓，以及已查的比例。](docs/assets/readme/report-1280-zh.png)

*示例报告，公司和数据都是虚构的。*

**[开始使用](#开始使用) · [它怎么工作](#它怎么工作) · [全部文档（英文）](docs/public-source/README.md)**

## 开始使用

你需要 [uv](https://docs.astral.sh/uv/getting-started/installation/)，以及 Claude Code 或 Codex。正式支持 Windows；macOS 和 Linux 上，我们测试了安装和离线首次使用。

**用 Claude Code：** 打开一个空文件夹，先发这两行，再发你的那句话：

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
/alphalattice:start
```

**用 Codex：** 打开一个空文件夹，把仓库地址和你的要求一起发给它：

```text
请在这个文件夹里安装 AlphaLattice：https://github.com/xinglin-li/alphalattice ，然后给我 2026 年 12 月 22 日的持仓，要复核过的。
```

请选择数据覆盖范围内的美股交易日。首次使用会召开投委会。以后每天更新时，能否持续联网获取行情和申报文件、是否再开投委会，都由你决定，随时可以改。

<details>
<summary>想自己在终端里启动</summary>

在选好的文件夹里打开 PowerShell，运行下面的命令。它会[从 PyPI 安装 0.2.16](https://pypi.org/project/alphalattice/0.2.16/)，按锁定的版本安装依赖，并启动本地服务。打开终端显示的工作台链接，使用期间保持终端开启。macOS 和 Linux 见[安装说明](docs/public-source/install.md)；命令的各种写法见[运行手册](.agents/skills/alphalattice-research/references/operating.md)（英文）。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.2.16 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

</details>

## 你会得到什么

- **某一天的持仓。** 从约 500 家美国大公司里选出 100 到 125 家，列出各占多少，以及和前一天相比的变化。
- **要留意什么。** 复核从近期文件里发现的风险、涉及多少仓位，以及原文出处。
- **谁不同意。** 就算结论是通过，异议也会留在报告里，写明理由和最后怎么处理。
- **哪些没查到。** 近期没有新文件的公司、没能读出来的文件，都会点名并计数。

<a id="two-ways-to-use-alphalattice"></a>

**第二天起**，在同一个文件夹里打开新会话，说一句“给我下一个交易日的持仓，要复核过的”，它就用当天的新数据更新同一份持仓。如果第一次做到一半关掉了，下次打开会接着做完。

## 它怎么工作

| 软件 | 你的 AI | 你 |
| --- | --- | --- |
| 准备数据、训练模型、构建持仓，算出每一个数字 | 读依据、提出质疑、说明理由 | 决定能不能联网、每天自动做什么，以及要不要照着做 |

- **每个结果都能追溯**到当时用的数据、方法和版本。
- **不偷看未来。** 每个结果都写明用到哪一刻的信息为止，计算也只用到那里。
- **第一轮互相看不到。** 委员会成员先各自写下意见，再看别人的。
- **它会记住你的纠正。** 你纠正一次，它就用你的原话记下来，放在升级也不会动的文件夹里。

为什么这样设计，见[设计原则（英文）](docs/public-source/design-principles.md)。你也可以[加入自己的因子和模型（英文）](docs/public-source/extending.md)。

## 时间和费用

以下是 0.2.15.2 在一台 Windows 台式机上的实测，每种各跑一次，期间电脑的其他工作基本暂停。费用按服务商的公开价格计算。

| | Claude Code（Haiku） | Codex（GPT-6 Luna） |
| --- | --- | --- |
| 第一次，到委员会报告 | 32.0 分钟，$1.80 | 34.2 分钟，$0.29 |
| 之后每天，到复核后的持仓 | 14.6 分钟，$0.55 | 14.2 分钟，$0.06 |

内存占用控制在 10 GB 以内。每次测量的具体条件见[发行说明（英文）](docs/public-source/release-notes.md)。

## 它不能告诉你什么

- **它没有证明这样能赚钱。** 报告里的历史表现，是把方法放回过去的数据里重算出来的。
- **它从今天的公司名单出发，** 早年倒闭或被剔除的公司不在里面，所以历史表现会偏好看。报告里会写明。
- **它只读美国证监会的公司文件，** 有数量上限，不读新闻。超过 10 MB 的文件不读，报告会写明是哪家公司。
- **给出的是研究持仓，** 不是投资建议，也不是下单指令。AlphaLattice 从不替你交易。

## 0.2.16：现已提供

**当前版本为 0.2.16。** 新建工作区会在本地计算复权价格，让同一天的重复研究得到一致的持仓。遇到持仓股票的行情迟到，软件会标明情况，沿用上次收盘价继续更新。拔下硬盘后，工作区的结果和备份也不会因长期离线而自动删除。详见 [0.2.16 发行说明（英文）](docs/public-source/release-notes.md#0216)。

从 0.2.13 或更新的版本升级，原来的数据和工作区可以直接打开，照旧使用，步骤见[升级说明（英文）](docs/public-source/upgrading.md#upgrade-from-02152)。更早的版本请[用新文件夹开始（英文）](docs/public-source/upgrading.md#start-with-fresh-data-on-0210)，旧文件夹继续用原来的版本打开。

## 文档

以下文档为英文，安装说明附有中文。

| 文档 | 内容 |
| --- | --- |
| [安装说明](docs/public-source/install.md) | 各种安装方式，以及怎么卸载 |
| [入门](docs/public-source/getting-started.md) | 第一次使用需要什么、会问什么 |
| [研究流程](docs/public-source/research-flows.md) | 研究、持仓、复核和经验记录 |
| [数据和维护](docs/public-source/data-and-care.md) | 更新、备份、存储 |
| [扩展](docs/public-source/extending.md) | 因子、模型和插件 |
| [隐私](docs/public-source/privacy.md) | 记录了什么，怎么关掉 |
| [全部文档](docs/public-source/README.md) | 完整目录 |

## 接下来，以及怎么参与

0.2.16 是 0.2 的最后一个版本。**0.3 会每天替你看着持仓，只把要紧的事告诉你，** 界面全新设计，在 Codex 里也能作为插件安装。再往后做什么，由大家在 [issue](https://github.com/xinglin-li/alphalattice/issues) 里提的需求决定。

遇到问题，对你的 AI 说一句“报告问题”就行。它会用 `alphalattice problem report --output "<workspace>/output/<session>/report.json"` 写好报告给你看，你同意才会发出去。也可以自己[提交 issue](https://github.com/xinglin-li/alphalattice/issues)，记得去掉私人信息。想改代码，请先看[贡献指南（英文）](CONTRIBUTING.md)。安全漏洞请按[安全说明（英文）](SECURITY.md)私下报告。

Last checked: 2026-12-22 against 0.2.16 at develop `b2352d391b705537c1c15daf84174abd37bd76aa`
