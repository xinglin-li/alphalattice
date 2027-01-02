<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/lockup-dark.svg">
    <img width="360" src="docs/assets/readme/lockup-light.svg" alt="AlphaLattice">
  </picture>
</p>

<h3 align="center">You ask the question. Your agent runs the research.</h3>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/cover-en-dark.webp">
    <img width="100%" src="docs/assets/readme/cover-en-light.webp" alt="On the left, a question in Codex or Claude Code: does buying the past year’s winners beat holding every large US company? On the right, the report in the Workbench: eight versions tested, none passed. The best one beat the list by 15.7 points a year, and its t value of 2.53 stays just under the threshold of 2.54.">
  </picture>
  <br><sub>A real study: 8 tests on 2017–2025 prices, with survivorship bias. The question and the answer are edited from the run; Codex was reminded to write its conclusion. An example, not investment advice.</sub>
</p>

<p align="center">Try enough strategies and one will look good by chance. AlphaLattice checks whether it was skill or luck,<br>and keeps every step on record. Works in Claude Code and Codex.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/firm-en-dark.svg">
    <img width="100%" src="docs/assets/readme/firm-en-light.svg" alt="You are at the top and your agent, Claude Code or Codex, is under you. Under it are five departments, Data, Research, Portfolio, Risk and Library, each with the report it hands in.">
  </picture>
</p>

<p align="center">AlphaLattice stores its data and computes every weight on your computer. Your agent reads the filings.<br>It covers the S&P 500 and Nasdaq-100. You can also ask about shares and ETFs by ticker, in the US and in Hong Kong, mainland China, London and Tokyo. It never trades, and nothing it says is investment advice.</p>

<p align="center"><strong>Strategies judged against luck · Custom factors &amp; models · Cited filings · Recorded dissent · Saved corrections · English &amp; Chinese · Open source</strong></p>

<p align="center">
  <a href="#get-started"><strong>Get started</strong></a> &nbsp;·&nbsp; <a href="https://alphalattice.dev/example/report-en.html"><strong>See a real report</strong></a> &nbsp;·&nbsp; <a href="https://alphalattice.dev/docs/"><strong>Docs</strong></a> &nbsp;·&nbsp; <a href="README.zh-CN.md"><strong>简体中文</strong></a>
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
Use AlphaLattice to build a Nasdaq-100 portfolio and show its positions for the latest trading day, reviewed.
```

**Codex**

Send this message to install AlphaLattice.

```text
Set up AlphaLattice in this folder as "For AI agents" in the README of https://github.com/xinglin-li/alphalattice says.
```

In the Codex terminal or the ChatGPT desktop app, you can [install the plugin](docs/public-source/install.md#codex) instead.

Once Codex confirms setup, **start a new session in the same folder**. The plugin needs no folder trust. For project configuration, follow Codex's prompt. Then send the following request.

```text
Use AlphaLattice to build a Nasdaq-100 portfolio and show its positions for the latest trading day, reviewed.
```

The first run asks you one question: whether to keep the workspace up to date each day. A yes lets AlphaLattice download prices and filings within a set budget, and lets up to three helpers of your agent read the filings on your own plan. After the first run, AlphaLattice then updates the workspace by itself each trading day while it is running. You can change any part later.

**Want a look first?** Send this in place of the portfolio request.

```text
Show me a five-minute trial.
```

The trial ranks the Nasdaq-100 stocks by past return. Your agent then reviews the first eight and writes a report. It downloads prices, filings and two small search models the first time, and closes its network access when it ends. The ranking is an illustration, not a list of positions to hold.

<details>
<summary>Start AlphaLattice from a terminal</summary>

Windows, in PowerShell:

```powershell
irm https://alphalattice.dev/install.ps1 | iex
```

Mac and Linux:

```bash
curl -LsSf https://alphalattice.dev/install.sh | sh
```

Then open a new terminal in a new, empty folder and run `alphalattice serve`. [Install and start](docs/public-source/install.md#in-a-terminal) lists what your computer needs and how to stop or remove it.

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

## What you can say to it

### Ask for a portfolio

```text
Use AlphaLattice to build a Nasdaq-100 portfolio and show its positions for the latest trading day, reviewed.
```

Your first portfolio holds twenty companies of the Nasdaq-100 in equal parts, chosen by one short Python file you can open and change. Ask for the S&P 500 instead, and two trained models choose just over a hundred companies from about 500. The report shows each weight, its change since the previous day and the companies to watch.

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

You can start with a stock question in an empty folder. Ask your agent “How has NVDA done lately?” It reads NVDA’s public prices for that question and answers.

### Judge a strategy of your own

```text
Does buying the past year's biggest winners beat holding every large US company? Try eight versions, changing one thing at a time.
```

Your agent writes each version as one Python file. AlphaLattice backtests it day by day over past prices, compares it with holding every stock in its universe at equal weight, and says whether its excess return can be told from luck. Every version you test raises the bar.

In the 2017–2025 run shown above, seven of the eight versions finished ahead of the equal-weight benchmark after costs, one finished behind, and none passed the significance test. Say yes to one that was judged, and it runs on its own trading days with your daily update, its results beside the range its own past leads you to expect.

Give the agent the versions together. AlphaLattice can generate files from the values you specify or judge files you already wrote. It runs the set as one Task and reports the verdict, try count and date range for each judged version, with reasons for any refused versions. Each file can use the same list or select a supported index, industry, set of tickers or group of the most traded names from data the workspace holds. You can also start from a score column in a saved table. See [strategy files and version sets](docs/public-source/extending.md#a-strategy-of-your-own).

### Add a factor of your own

```text
Add a factor: the share of rising days in the last 20. Then test whether it helps.
```

AlphaLattice includes 53 factors. For a new one, your agent writes the formula, checks for look-ahead bias and tests it on historical data. You can also [add your own models](docs/public-source/extending.md).

To inspect prices or series from your own CSV, a web endpoint, OpenBB, AKShare or CCXT, ask your agent to add a [data source](docs/public-source/plugins.md#add-a-source-of-data). The saved rows are available to query.

### Look up earlier research

```text
Have we tried momentum before? What did we conclude?
```

Your workspace keeps every study, the ones that failed included, and the lessons you asked the agent to remember. Find them on the **Research log** page by name or ID. To continue an open study in another app, open the same workspace and ask the agent to take up that study by its ID.

## What a report holds

The report opens in the Workbench. You can also save it as one HTML file that opens in any browser. The verdict, headlines and reasons are in the language of your request. The longer notes on a filing may stay in English.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/report-en-dark.webp">
    <img width="100%" src="docs/assets/readme/report-en-light.webp" alt="The portfolio passed, with reservations. The report lists the companies to watch, each with its risk, its weight and the filing behind it.">
  </picture>
  <br><sub>Excerpt from a real report for 2026-12-28, generated by Claude Code with Haiku. This example does not constitute investment advice.</sub>
</p>

| Report section | What you’ll find |
| --- | --- |
| **Verdict** | The committee’s decision, reasons and reservations |
| **Watch** | Risks in filings, affected weights and source passages |
| **Disputed** | Who suggested reducing or avoiding a stock and who replied |
| **All holdings** | Each weight, the top ten combined, and what is new, increased, reduced or exited |
| **Not read** | Companies that filed none of the reports read here, and files or filing lists that couldn’t be read |

## How it works

1. **Collect data.** AlphaLattice downloads prices and filings to your computer and records each batch.
2. **Calculate factors and train models.** On the S&P 500 list, the example strategy retrains quarterly on about five years of data, using only prices available at the time.
3. **Build the portfolio.** AlphaLattice selects stocks by score, assigns weights by rule, accounts for trading costs and estimates risk.
4. **Read filings.** Your agent checks each company’s new filings for events that could affect holdings.
5. **Convene the committee.** On a first use, four roles cover portfolio management, stock selection, risk and review. Each writes independently before the group debates the findings. Later days carry a review of the new filings, and the committee too when you ask for it.
6. **Deliver the report.** You get the verdict, objections and evidence. You decide what to do next.

## How we research, and how we test

- **The more you try, the higher the bar.** Every version tested here is counted, along with those you say you tried elsewhere. The best one has to beat what luck alone would give the best of that many.
- **Only what was known that day.** Prices stand as of the close of the day a decision is made. A filing counts from the time the SEC accepted it, and each review says how late it read.
- **Measured against doing nothing.** Each strategy is compared with simply holding the same list, after the same costs.
- **Overlapping days are allowed for.** Errors are estimated over blocks of 21 days, so days that share the same returns do not pass for more evidence than they hold.
- **"We cannot tell" is an answer.** A result no different from luck says so.

[What is done at each step, and the code that does it](docs/public-source/methods.md)

## Why you can check every figure

- **The software computes every figure.** Your agent can challenge a weight and explain why, but can’t change it.
- **Prices have a cutoff.** Each portfolio states the cutoff and uses no later prices. Reports flag any filings used in the review that came out after the holdings date.
- **Reviewers work independently at first.** Each submits a view before seeing anyone else’s.
- **Each method change gets a new ID.** Earlier results retain their original data, method and version.
- **Coverage gaps are listed.** Reports name the companies that filed none of the reports read here, and the documents and filing lists that could not be read.
- **Corrections survive upgrades.** The agent saves them in your own words.

See the [design principles](docs/public-source/design-principles.md) for details.

## You stay in charge

- **Initial permission lasts up to 24 hours.** Your first request authorizes AlphaLattice to prepare data, resolve data issues by rule, go online, fetch filings within budget and activate the portfolio. Your agent tells you each step, and a data issue only when it changes the result. Permission ends when the work finishes, is abandoned or times out.
- **Your question is the permission to look something up.** Name a company, a fund or an index, and AlphaLattice reads its public data for that question alone. [What goes out, and to whom](docs/public-source/privacy.md).
- **Daily downloads require your consent.** Your agent asks once. Approval lasts until you withdraw it. Default limits are 3 filings per company and 20 MB each, up to 600 filings and 3 GB overall.
- **A data issue no rule settles is yours to decide when it touches a company you hold or are about to hold.** By default, each update settles up to 10 data issues touching at most 2% of the stocks by rule. Past that, your agent chooses for the other companies while its goal is open. You are also asked when your holdings cannot be checked.
- **The committee can decline to endorse the entire portfolio** or leave a decision to you. It can’t change the numbers.
- **Set limits for strategies in this workspace.** Caps on stock and sector weights and on daily buys and sells constrain proposed trades. A drawdown pause stops purchases until you approve resumption. The record shows what the limits changed. Set them through your agent or read them with `strategy limits`.
- **Stop at any time.** Tell your agent to stop the strategy, or turn **Daily update** off in **Settings**. Asking your agent to turn the network off ends it too.
- [See which decisions require your approval](AGENTS.md#what-only-a-person-decides).

## The Workbench

In the Claude Code and Codex desktop apps, the Workbench opens in the built-in browser, beside your conversation. In a terminal, your agent gives you a link to open in your own browser. In [Orca](docs/public-source/agent-apps.md#what-we-saw-in-each-app), run Claude Code in its terminal and open that link in Orca's browser. It speaks English and Chinese.

[OpenCode, VS Code and Cursor](docs/public-source/agent-apps.md#what-we-saw-in-each-app) have app-specific setup. The OpenCode first-use check on Windows used a script in place of a model.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/overview-en-dark.webp">
    <img width="100%" src="docs/assets/readme/overview-en-light.webp" alt="The Overview. The strategy beside the S&P 500, the work the agent completed each day, the day’s rebalance and the committee’s review.">
  </picture>
  <br><sub>The Overview, with a real portfolio and review for 2026-12-28. The curve is a backtest after costs, with survivorship bias. An example, not investment advice.</sub>
</p>

| Page | What you’ll find |
| --- | --- |
| **Overview** | Your strategy beside its benchmark, the S&P 500 or the stock list it picks from. See the day’s rebalance and review, completed work and pending decisions. The page calls out a running strategy below its historical range. |
| **Backtests** | Every test of a strategy and the threshold its t value has to clear, which rises with each test |
| **Factor tests** | The factors tested, the t value of each and which ones clear the threshold |
| **Models** | The strategies each model serves and whether its scores agreed with later returns |
| **Strategies** | A strategy's return beside its benchmark, with drawdown, turnover and costs. Read its backtest verdict, tries and date range in the scorecard. |
| **Holdings** and **Rebalance** | Each weight, and what is new, increased, reduced or exited. Open a company for its own history and reasons |
| **Risks** | The committee’s verdict and the companies to watch, with the filings behind them |
| **Risk analysis** | Which companies and Sectors carry your holdings’ risk, which move together, and what each past fall would have cost |
| **Research log** | The conclusion, steps and time of every piece of work. Each opens its report, and you can go through what was done step by step. **Activity** counts what finished each day, how long it took and what stopped |
| **Evaluation** | The finished research, factor tests and backtests that wait for you. Adopt one, ask for it again or drop it, with a sentence if you like, and your agent is told in your words |
| **Experience** | What past research taught, one sentence a lesson: whether a later study supported or refuted it, and which study it came from. A second tab holds your standing directions for all research |
| **Team** | Who does the research and by which instructions: each member and skill, what every version changed and the studies done under it |
| **Plugins** | Everything AlphaLattice is made of: its tools, strategies, factors, models, data sources and knowledge, with what to ask of each and what it may read, write or reach. **Usage** counts each tool’s calls and says why some were refused |
| **Data** | How recent and complete your prices and filings are |

**Settings** holds the daily update, network access, the language and the appearance. Press Ctrl K to find any other page, task or study by name.

Run `alphalattice --workspace "<workspace>" workbench link` for a fresh link. With no work pending, the background service stops after 15 idle minutes and restarts when needed. You can also [keep it running](docs/public-source/cli.md#background-host-residency).

## Before you start

- **Windows** is the supported platform.
- Use your own **Claude Code or Codex** account. Your provider bills usage separately.
- **The first run** downloads Python 3.14, locked dependencies, prices and filings. Your agent asks before downloading anything else.
- **The background service has a 10 GB memory budget.** Leave extra memory for your OS and coding app, plus disk space for AlphaLattice, its data and your workspace.
- You can **back up workspace data and results** and restore them to a new folder. A backup can carry saved tables that judged strategies use, with any missing tables named in the restore. The latest 7 backups are kept by default. See [Data and care](docs/public-source/data-and-care.md).

## Time and cost

Each row was measured once with each app, on one Windows desktop. The first was measured with 0.3.4 on January 1, 2027, while other work kept the processors about 95% busy; the second with 0.3.3 and the last with 0.3.0, and not again since. From the first sentence in an empty folder to the first answer, with the installation, Claude Code took 106 seconds on 0.3.4. Costs use each provider’s published rates.

| Task | Claude Code with Haiku | Codex with GPT-6 Luna |
| --- | --- | --- |
| First portfolio and committee report, Nasdaq-100 | 13.4 min, $0.35 | 18.4 min, $0.11 |
| Daily update and review | 2.7 min, $0.26 | 5.9 min, $0.07 |
| One question, eight strategies judged | 11.4 min, $0.32 | 14.9 min, $0.05 |

The background service has a 10 GB memory budget. See the [release notes](docs/public-source/release-notes.md) for test conditions.

## What it cannot tell you

- **The built-in strategy is an example.** It illustrates the full workflow without recommending the strategy or proving it profitable.
- **Survivorship bias inflates historical results.** On the S&P 500 list, studies start from today's companies, which omits those that failed or dropped out earlier, so a result that would have passed there reads Undetermined. On the Nasdaq-100 a strategy file that does not learn is judged on the companies the index held on each day; one that learns reads today's list, and the result says so. A factor can be tested on any list; training a model needs a workspace that holds the S&P 500.
- **The S&P 500 list requires about ten years of price history,** because its models learn from it. That excludes newer companies such as Palantir, CrowdStrike and Arm. The Nasdaq-100 list requires two years.
- **Reviews cover SEC filings only.** They exclude news and cap the number of filings. Files over 20 MB are skipped. The report names the affected companies.
- **These holdings are for research only.** They are neither investment advice nor orders. AlphaLattice never trades.

## Questions people ask

### Why not Claude Code with an experiment tracker?

A tracker shows you what your agent did. AlphaLattice gives it the data, checks whether a result is skill or luck, and lets the market grade it.

Try thirty versions and one will look good. A tracker records all thirty and will not tell you that the best one was chance. AlphaLattice counts each version once, when its test first starts, along with those your agent says it compared in scripts. The more there are, the higher the bar. A version is the file, the saved table rows it reads and the list of stocks. A check on made-up days adds none, and a try nobody tells of is not known.

If you are building an agent app of your own and want to see each step it takes, a tracker is the better tool for that.

To see the steps of a finished study in MLflow or another OpenTelemetry receiver, set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` before starting the Host. See [which fields are exported and how to configure the receiver](docs/public-source/privacy.md#optional-trace-export).

## 0.3.4.1, now

**0.3.4.1 is the current release.** It opens workspaces made before 0.3.4 in your app again and finishes their upgrade, which 0.3.4 itself could not. Ask in a new, empty folder and the answer comes at once. Hand over an account statement and see what the investments made, apart from the money you paid in.

A strategy you saw somewhere, as a post, a script, a table of positions or a curve of returns, is tested after trading costs. A second strategy can run beside the first, and a strategy file can name a supported Hong Kong list. Your agent can also quote shares in other markets, read your own database, and use whole tables in its Python scripts. See the [0.3.4.1 release notes](docs/public-source/release-notes.md#0341).

From 0.2.13 or later, follow the [upgrade steps](docs/public-source/upgrading.md#upgrade-to-0341) to keep using your existing data and workspaces. Data from 0.2.10 to 0.2.12 goes [through 0.2.13 first](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0212). From an earlier version, [start in a new folder](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#start-with-fresh-data-on-0210) and use the original version to open the old one.

## Documentation

[Read the documentation site](https://alphalattice.dev/docs/) for guides, method and command reference, and worked examples. The links below open the Markdown on GitHub.

| Guide | Topics |
| --- | --- |
| [Install and start](docs/public-source/install.md) | Installation, startup and removal |
| [Getting started](docs/public-source/getting-started.md) | First-run requirements and questions |
| [Research flows](docs/public-source/research-flows.md) | Studies, portfolios, reviews and saved lessons |
| [Methods](docs/public-source/methods.md) | How factors, models, portfolios and strategies are tested |
| [Data and care](docs/public-source/data-and-care.md) | Updates, backups and storage |
| [Extending](docs/public-source/extending.md) | Factors, models and plugins |
| [Privacy](docs/public-source/privacy.md) | What gets recorded and how to turn it off |
| [Command line](docs/public-source/cli.md) | Reading command output and resuming saved requests |
| [Agents](docs/public-source/agents.md) | Goals, sessions and specialist roles |
| [Downloads and data terms](docs/public-source/third-party-and-data.md) | Terms for models and data sources |
| [All guides](docs/public-source/README.md) | Full index |

## Roadmap

0.3.4.1 is the current release.

Still to come:

- **More markets.** A strategy can already hold a supported Hong Kong list. The rest of the work on Hong Kong comes next, then other markets.
- **Where a return came from.** The market, the industry or the choice of stocks, and when a strategy stopped working.
- **Later:** news with your consent and several strategies in one portfolio.

Requests in [issues](https://github.com/xinglin-li/alphalattice/issues) set the priorities. New features appear first on the `next` branch.

## Got stuck?

Tell your agent “report a problem” to have it run `alphalattice problem report --output "<workspace>/output/<session>/report.json"`. It shows you the report and sends it only with your approval.

You can also [open an issue](https://github.com/xinglin-li/alphalattice/issues). Include your steps, the expected result and what happened. Remove private details first. Report vulnerabilities privately as described in [SECURITY](SECURITY.md).

## Join in

Read [CONTRIBUTING](CONTRIBUTING.md) before changing the code; it also has the steps for running from source. Open an issue before starting a larger change. [GOVERNANCE](GOVERNANCE.md) explains how the project makes decisions.

Xinglin Li created and maintains AlphaLattice. Get in touch on [LinkedIn](https://www.linkedin.com/in/xinglin-li/) or by email at [hello@alphalattice.dev](mailto:hello@alphalattice.dev). Development began privately on 2026-08-06. Public commits contain changes exported from that work.

## Disclaimer and license

AlphaLattice produces research results. It never issues trading instructions or places orders. Historical research is neither investment advice nor a guarantee of future returns. A completed review records what was checked and the limits of those checks. It does not recommend a trade.

AlphaLattice is licensed under [Apache-2.0](LICENSE). [NOTICE](NOTICE) lists third-party material. Downloaded data and models have [their own terms](docs/public-source/third-party-and-data.md). The software license grants no rights to the data.

Last checked: 2027-01-01 against 0.3.4.1 at develop `94651f763dab908aa0530a8dc03ec117baafec1c`
