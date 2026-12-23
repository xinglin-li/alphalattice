# AlphaLattice

English | [简体中文](README.zh-CN.md)

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.14-3776AB.svg)](docs/public-source/getting-started.md)
[![uv](https://img.shields.io/badge/uv-locked-261230.svg)](docs/public-source/getting-started.md)
[![Mentioned in Awesome](https://awesome.re/mentioned-badge.svg)](https://github.com/wilsonfreitas/awesome-quant)

**Ask Claude Code or Codex for a US stock portfolio for a specific date. See the weights, the risks and where the reviewers disagreed.**

AlphaLattice is an open-source research workbench that runs on your computer. Try asking for a past trading day:

> Positions for December 22, 2026, reviewed. Show me the risks, and anything the reviewers disagreed on.

AlphaLattice calculates the holdings, weights and risk estimates. Your agent reads SEC filings and takes four roles in a committee review.

**A reviewer can challenge a weight. Only the software supplies the number.** If a reviewer thinks a position is too large, they cite the holding, and AlphaLattice inserts its recorded weight.

![A dated report's first screen: it passed with three disputed holdings, then what to watch, who disagreed, the largest weights and changes, and how much was checked.](docs/assets/readme/report-1280.png)

*An example report on made-up companies and synthetic data.*

**[Get started](#get-started) · [How it works](#how-it-works) · [Documentation](docs/public-source/README.md)**

## Get started

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and either Claude Code or Codex. Windows is the supported platform; on macOS and Linux, our tests cover installation and an offline first use.

**In Claude Code**, open an empty folder and send these two lines, then your sentence:

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
/alphalattice:start
```

**In Codex**, open an empty folder and give it this repository's link with your sentence:

```text
Install AlphaLattice from https://github.com/xinglin-li/alphalattice in this folder, then: Positions for December 22, 2026, reviewed.
```

Choose a US trading day covered by the available data. The first run includes a committee review. For daily updates, you decide whether the workspace may keep fetching prices and SEC filings, and whether the committee meets again. You can change either setting later.

<details>
<summary>Start it yourself from a terminal</summary>

In PowerShell, run this command in your chosen folder. It installs [0.2.16 from PyPI](https://pypi.org/project/alphalattice/0.2.16/) with locked dependencies and starts the local service. Open the Workbench link printed in the terminal, and leave the terminal open while you work. On macOS and Linux, see [Install and start](docs/public-source/install.md); [operating the Host](.agents/skills/alphalattice-research/references/operating.md) has every form of the command.

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.2.16 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

</details>

## What you get

- **A portfolio for a date.** About 100 to 125 large US companies out of some 500, each with its weight and its change since the day before.
- **What to worry about.** The risks the reviewers found in recent SEC filings, how much of the portfolio each one touches, and the passage it came from.
- **Who disagreed.** An objection stays in the report, with its reason and how it was settled, even when the portfolio passes.
- **What was not checked.** Companies with nothing newly filed, and filings that could not be read, are named and counted.

<a id="two-ways-to-use-alphalattice"></a>

**The next day**, open a new session in the same folder and send `Positions for <next trading day>, reviewed.` It updates the same portfolio with the new day's data. If you closed the first run halfway, the next session finishes it.

## How it works

| The software | Your agent | You |
| --- | --- | --- |
| prepares the data, trains the models, builds the portfolio and computes every figure | reads the evidence, questions the result and argues its case | decide what goes online, what runs each day, and whether to act on any of it |

- **Every result can be traced** to the data, the method and the version that made it.
- **No looking ahead.** Each result states the last moment of information it used, and its calculations stop there.
- **The first round is blind.** Committee members write their view before they see anyone else's.
- **It learns from you.** Correct your agent once; the correction is kept in your own words, in a folder no update touches.

The [design principles](docs/public-source/design-principles.md) say why it is built this way. You can [add your own factors and models](docs/public-source/extending.md).

## Time and cost

Measured on one Windows desktop for 0.2.15.2, one run each, with the machine's other work mostly paused. Usage is priced at the provider's list prices.

| | Claude Code with Haiku | Codex with GPT-6 Luna |
| --- | --- | --- |
| First portfolio, reviewed by the committee | 32.0 min, $1.80 | 34.2 min, $0.29 |
| Each day after, reviewed | 14.6 min, $0.55 | 14.2 min, $0.06 |

It keeps within 10 GB of memory. The [release notes](docs/public-source/release-notes.md) have the conditions of each run.

## What it cannot tell you

- **It does not show that this makes money.** The history it shows is a replay of the method on past data.
- **It starts from today's list of companies,** so companies that failed or left before are missing from the older history, which flatters it. The report says so.
- **It reads SEC filings** within a set budget, and no news. A filing above 10 MB is not read, and the report names the company.
- **These are research positions,** not advice and not orders. AlphaLattice never trades.

## 0.2.16, now

**0.2.16 is the current release.** New workspaces calculate adjusted prices locally, so repeat runs for the same date agree. If a held stock's price is late, the update flags it and uses its last close. Disconnecting a drive no longer puts a workspace's results and backups at risk of automatic deletion. See the [0.2.16 release notes](docs/public-source/release-notes.md#0216).

From 0.2.13 or later, it opens your data and workspaces in place, and they go on as before: follow the [upgrade steps](docs/public-source/upgrading.md#upgrade-from-02152). From an earlier release, [start with a new folder](docs/public-source/upgrading.md#start-with-fresh-data-on-0210) and keep the old one with its own version.

## Documentation

| Guide | For |
| --- | --- |
| [Install and start](docs/public-source/install.md) | every way to install, and how to remove it |
| [Getting started](docs/public-source/getting-started.md) | what the first run needs and asks |
| [Research flows](docs/public-source/research-flows.md) | studies, portfolios, reviews and experience |
| [Data and care](docs/public-source/data-and-care.md) | updates, backups, storage |
| [Extending](docs/public-source/extending.md) | factors, models and plugins |
| [Privacy](docs/public-source/privacy.md) | what is recorded, and how to turn it off |
| [All guides](docs/public-source/README.md) | the full index |

## What comes next, and how to join

0.2.16 is the last 0.2 release. **0.3 watches your portfolio each day and tells you only what matters,** in a new interface, and installs as a plugin in Codex too. What people ask for in [issues](https://github.com/xinglin-li/alphalattice/issues) decides what follows.

Got stuck? Tell your agent "report a problem". It writes a report with `alphalattice problem report --output "<workspace>/output/<session>/report.json"`, shows it to you, and asks before it sends anything. Or [open an issue](https://github.com/xinglin-li/alphalattice/issues) yourself, with private details removed. To change the code, read [CONTRIBUTING](CONTRIBUTING.md) first. Report a vulnerability privately, as [SECURITY](SECURITY.md) says.

Last checked: 2026-12-22 against 0.2.16 at develop `b2352d391b705537c1c15daf84174abd37bd76aa`
