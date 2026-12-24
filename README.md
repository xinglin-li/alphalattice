<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/lockup-dark.svg">
    <img width="360" src="docs/assets/readme/lockup-light.svg" alt="AlphaLattice">
  </picture>
</p>

<h3 align="center">Your own investment committee in Claude Code or Codex.</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/cover-en-dark.png">
    <img width="100%" src="docs/assets/readme/cover-en-light.png" alt="On the left, a request for holdings in Codex or Claude Code. On the right, the in-app browser shows the weights, changes and committee objections.">
  </picture>
</p>

<p align="center">Ask for a US stock portfolio by date. See holdings, changes and objections in the in-app browser.<br>AlphaLattice stores data and computes weights locally. Your agent reads filings and fills four committee roles.</p>

<p align="center"><strong>Custom factors &amp; models · Cited filings · Recorded dissent · Saved corrections · English &amp; Chinese · Open source</strong></p>

<p align="center">
  <a href="#get-started"><strong>Get started</strong></a> &nbsp;·&nbsp; <a href="https://xinglin-li.github.io/alphalattice/example/report-en.html"><strong>See a real report</strong></a> &nbsp;·&nbsp; <a href="docs/public-source/README.md"><strong>Docs</strong></a> &nbsp;·&nbsp; <a href="README.zh-CN.md"><strong>简体中文</strong></a><br>
  <sub>0.3 Workbench preview with data from a real report for 2026-12-21. This example is neither investment advice nor a current portfolio.</sub>
</p>

<p align="center">
  <a href="LICENSE"><img alt="Apache 2.0" src="https://img.shields.io/badge/License-Apache_2.0-blue.svg"></a>
  <a href="docs/public-source/getting-started.md"><img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB.svg"></a>
  <a href="docs/public-source/getting-started.md"><img alt="uv, locked" src="https://img.shields.io/badge/uv-locked-261230.svg"></a>
  <a href="https://github.com/wilsonfreitas/awesome-quant"><img alt="Mentioned in Awesome Quant" src="https://awesome.re/mentioned-badge.svg"></a>
</p>

## Get started

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then open a new, empty folder in Claude Code or Codex.

We support Windows. On macOS and Linux, we’ve tested installation and an offline first run.

**Claude Code** (2.1.275 or later)

Send these three messages in order. If Claude Code gives you a terminal command after the second message, run it in this folder before sending the third.

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```
```text
/alphalattice:start
```
```text
Positions for December 22, 2026, reviewed.
```

**Codex**

Send this message to install AlphaLattice.

```text
Set up AlphaLattice in this folder as "For AI agents" in the README of https://github.com/xinglin-li/alphalattice says.
```

Once Codex confirms setup, **start a new session in the same folder**. Trust the folder if prompted, then send the following request.

```text
Positions for December 22, 2026, reviewed.
```

On your first run, you decide whether to allow daily downloads, who reads the filings and whether the committee meets daily. You can change your answers later.

<details>
<summary>Start AlphaLattice from a terminal</summary>

Run the command below in PowerShell from your chosen folder. It installs [0.2.16 from PyPI](https://pypi.org/project/alphalattice/0.2.16/) with locked dependencies and starts the local service. Open the Workbench link it prints and keep the terminal open while you work.

For macOS and Linux, see [Install and start](docs/public-source/install.md). The [Host operating guide](.agents/skills/alphalattice-research/references/operating.md) lists all command variants.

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

## What you can say to it

### Ask for a portfolio

```text
Positions for December 22, 2026, reviewed.
```

The example strategy usually selects just over a hundred stocks from about 500 large US companies. The report shows each weight, its change since the previous day and the companies to watch.

### Ask why

```text
Which holdings are disputed, and why? Show me the evidence.
```

Each objection names the reviewer, explains the concern and quotes any filing it draws on. Unanswered objections stay in the report.

<a id="two-ways-to-use-alphalattice"></a>

### Come back the next day

```text
Positions for the next trading day, reviewed.
```

Start a new session in the same folder. This request updates the same portfolio with fresh data. If you stopped partway through a run, your agent finishes it.

### Ask a research question

```text
Do last month's biggest gainers keep rising?
```

AlphaLattice checks what happened 1, 5 or 21 trading days later using data on your computer. It shows the evidence and flags missing or inconclusive results. You can review every attempt.

### Add a factor of your own

```text
Add a factor: the share of rising days in the last 20. Then test whether it helps.
```

AlphaLattice includes 53 factors. For a new one, your agent writes the formula, checks for look-ahead bias and tests it on historical data. You can also [add your own models](docs/public-source/extending.md).

### Look up earlier research

```text
Have we tried momentum before? What did we conclude?
```

Your workspace keeps your studies and the lessons you asked the agent to remember. You can pick up where you left off, even in a new session or with a different agent.

## What a report holds

Your agent delivers a single HTML file. Open it in any browser. The verdict, headlines and reasons are in the language of your request. The longer notes on a filing may stay in English.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/report-en-dark.png">
    <img width="100%" src="docs/assets/readme/report-en-light.png" alt="The portfolio passed with six disputed holdings. The report lists three companies to watch, links to their filings and shows how much of the portfolio was reviewed.">
  </picture>
  <br><sub>Excerpt from a real report for 2026-12-23, generated by Claude Code with Haiku. This example does not constitute investment advice.</sub>
</p>

| Report section | What you’ll find |
| --- | --- |
| **Verdict** | The committee’s decision, reasons and reservations |
| **To watch** | Risks in filings, affected weights and source passages |
| **Disputed** | Who suggested reducing or avoiding a stock and who replied |
| **Holdings** | Each holding’s weight and the top ten combined |
| **Changes** | New positions, increases, reductions and exits |
| **Gaps** | Companies with no new filings and files that couldn’t be read |

## How it works

1. **Collect data.** AlphaLattice downloads prices and filings to your computer and records each batch.
2. **Calculate factors and train models.** The example strategy retrains quarterly on about five years of data, using only prices available at the time.
3. **Build the portfolio.** AlphaLattice selects stocks by score, assigns weights by rule, accounts for trading costs and estimates risk.
4. **Read filings.** Your agent checks each company’s new filings for events that could affect holdings.
5. **Convene the committee.** Four roles cover portfolio management, stock selection, risk and review. Each writes independently before the group debates the findings.
6. **Deliver the report.** You get the verdict, objections and evidence. You decide what to do next.

## Why you can check every figure

- **The software computes every figure.** Your agent can challenge a weight and explain why, but can’t change it.
- **Prices have a cutoff.** Each portfolio states the cutoff and uses no later prices. Reports flag any filings used in the review that came out after the holdings date.
- **Reviewers work independently at first.** Each submits a view before seeing anyone else’s.
- **Each method change gets a new ID.** Earlier results retain their original data, method and version.
- **Coverage gaps are listed.** Reports name companies with no new filings and identify unreadable documents.
- **Corrections survive upgrades.** The agent saves them in your own words.

See the [design principles](docs/public-source/design-principles.md) for details.

## You stay in charge

- **Initial permission lasts up to 24 hours.** Your first request authorizes AlphaLattice to prepare data, resolve data issues by rule, go online, fetch filings within budget and activate the portfolio. It reports each step. Permission ends when the work finishes, is abandoned or times out.
- **Daily downloads require your consent.** Your agent asks once. Approval lasts until you withdraw it. Default limits are 3 filings per company and 10 MB each, up to 600 filings and 3 GB overall.
- **The committee can decline to endorse the entire portfolio** or leave a decision to you. It can’t change the numbers.
- **Stop at any time** through your agent or the **Portfolio** page.
- [See which decisions require your approval](AGENTS.md#what-only-a-person-decides).

## The Workbench

Open the Workbench in the browser built into Codex or Claude Code. Track tasks, check holdings and changes, and revisit reviews and studies in English or Chinese.

Run `alphalattice --workspace <workspace> workbench link` for a fresh link. With no work pending, the background service stops after 15 idle minutes and restarts when needed. You can also [keep it running](docs/public-source/cli.md#background-host-residency).

## Before you start

- **Windows** is the supported platform. On macOS, install OpenMP first with `brew install libomp`.
- Use your own **Claude Code or Codex** account. Your provider bills usage separately.
- **The first run** downloads Python 3.14, locked dependencies, prices and filings. Your agent asks before downloading anything else.
- **The background service has a 10 GB memory budget.** Leave extra memory for your OS and coding app, plus disk space for AlphaLattice, its data and your workspace.
- You can **back up workspace data and results** and restore them to a new folder. The latest 7 backups are kept by default. See [Data and care](docs/public-source/data-and-care.md).

## Time and cost

We measured 0.2.16 on one Windows desktop, with one run per case and most other work paused. Costs use each provider’s published rates.

| Task | Claude Code with Haiku | Codex with GPT-6 Luna |
| --- | --- | --- |
| First portfolio and committee report | 33.4 min, $1.54 | 41.9 min, $0.32 |
| Daily update and review | 10.9 min, $0.44 | 12.4 min, $0.06 |

The background service has a 10 GB memory budget. See the [release notes](docs/public-source/release-notes.md) for test conditions.

## What it cannot tell you

- **The built-in strategy is an example.** It illustrates the full workflow without recommending the strategy or proving it profitable.
- **Survivorship bias inflates historical results.** Studies start from today’s list of companies, which omits those that failed or dropped out earlier.
- **The default screen requires about ten years of price history.** That excludes newer companies such as Palantir, CrowdStrike and Arm.
- **Reviews cover SEC filings only.** They exclude news and cap the number of filings. Files over 10 MB are skipped. The report names the affected companies.
- **These holdings are for research only.** They are neither investment advice nor orders. AlphaLattice never trades.

## 0.2.16, now

**0.2.16 is the current release.** New workspaces calculate adjusted prices locally, so repeat runs for the same date produce the same holdings. If a holding’s price is late, AlphaLattice flags it and updates the portfolio using the previous close. Leaving a drive disconnected no longer triggers automatic deletion of workspace results or backups. See the [0.2.16 release notes](docs/public-source/release-notes.md#0216).

From 0.2.13 or later, follow the [upgrade steps](docs/public-source/upgrading.md#upgrade-from-02152) to keep using your existing data and workspaces. For earlier versions, [start in a new folder](docs/public-source/upgrading.md#start-with-fresh-data-on-0210) and use the original version to open the old one.

## Documentation

| Guide | Topics |
| --- | --- |
| [Install and start](docs/public-source/install.md) | Installation, startup and removal |
| [Getting started](docs/public-source/getting-started.md) | First-run requirements and questions |
| [Research flows](docs/public-source/research-flows.md) | Studies, portfolios, reviews and saved lessons |
| [Data and care](docs/public-source/data-and-care.md) | Updates, backups and storage |
| [Extending](docs/public-source/extending.md) | Factors, models and plugins |
| [Privacy](docs/public-source/privacy.md) | What gets recorded and how to turn it off |
| [Command line](docs/public-source/cli.md) | Reading command output and resuming saved requests |
| [Agents](docs/public-source/agents.md) | Goals, sessions and specialist roles |
| [Downloads and data terms](docs/public-source/third-party-and-data.md) | Terms for models and data sources |
| [All guides](docs/public-source/README.md) | Full index |

## Roadmap

0.2.16 is the last 0.2 release.

- **0.3** will put the Workbench and report beside your conversation, as shown in the opening image. Plans include one-step installation in Claude Code or Codex and a short trial to preview a report. Your agent will write your strategy as code. AlphaLattice will test it on past data and run it daily with your approval. If data is incomplete, AlphaLattice will pause and tell you.
- **0.4** will screen all factors in one request. Each result will show the number of attempts and use the deflated Sharpe ratio and the probability of backtest overfitting (PBO) to assess the role of chance. A final test will use previously unseen data. Historical studies will use the actual index members for each date. We’ll also add company financials.
- **0.5** will let you choose your stock universe, schedule, risk model and data source.
- **Later plans** include macroeconomic data as first published (ALFRED), news with your consent, multiple strategies in one portfolio and a stable 1.0 release.

Requests in [issues](https://github.com/xinglin-li/alphalattice/issues) set the priorities. New features appear first on the `next` branch.

## Got stuck?

Tell your agent “report a problem” to have it run `alphalattice problem report --output "<workspace>/output/<session>/report.json"`. It shows you the report and sends it only with your approval.

You can also [open an issue](https://github.com/xinglin-li/alphalattice/issues). Include your steps, the expected result and what happened. Remove private details first. Report vulnerabilities privately as described in [SECURITY](SECURITY.md).

## Join in

Read [CONTRIBUTING](CONTRIBUTING.md) before changing the code. Open an issue before starting a larger change. [GOVERNANCE](GOVERNANCE.md) explains how the project makes decisions.

To run from source, use `uv sync --locked --all-extras` followed by `uv run python scripts/build_local_web_ui.py --product`. Then follow [Getting started](docs/public-source/getting-started.md).

Xinglin Li created and maintains AlphaLattice. Get in touch on [LinkedIn](https://www.linkedin.com/in/xinglin-li-381571139/) or by email at [xinglin789@outlook.com](mailto:xinglin789@outlook.com). Development began privately on 2026-08-06. Public commits contain changes exported from that work.

## Disclaimer and license

AlphaLattice produces research results. It never issues trading instructions or places orders. Historical research is neither investment advice nor a guarantee of future returns. A completed review records what was checked and the limits of those checks. It does not recommend a trade.

AlphaLattice is licensed under [Apache-2.0](LICENSE). [NOTICE](NOTICE) lists third-party material. Downloaded data and models have [their own terms](docs/public-source/third-party-and-data.md). The software license grants no rights to the data.

Last checked: 2026-12-23 against 0.2.16 at develop `b427c08e0028fd70cdb85d9916fbdef4e600fdfc`
