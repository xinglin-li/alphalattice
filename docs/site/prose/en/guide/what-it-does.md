---
title: What it does
description: Everything AlphaLattice can do, how to ask for it, and how far each part goes.
---

# What it does

You ask in Claude Code, Codex or another agent app. Your agent does the research with AlphaLattice.
The result, the data and every step stay on your computer, and the Workbench shows them in your
browser beside the conversation. Your agent app does the thinking on your own account, so your
questions and the text it reads go to that app's model.

| You want to | What it does today |
| --- | --- |
| [Know how a stock, fund or index has done](#ask) | Answers at once for any US name, with no list to choose first |
| [Test an investment idea](#research) | Backtests it day by day, up to 30 versions at once, and says whether the lead is significant |
| [Have research positions each day](#daily) | Updates every trading day, and reviews them against SEC filings when you ask |
| [See the risk and set limits](#risk) | Shows where the risk sits and what past falls would have cost |
| [Build on earlier research](#record) | Records every step, and hands each lesson to the next study |
| [Add something of your own](#extend) | Strategies, factors, models, data sources and scripts |

To see it first, run `alphalattice demo`, or say "Show me a five-minute trial." Read
[what it does not do](#not-yet) before you decide. Functions name the version that brought them; those
without one are older than 0.3.0.

![The Overview page: the strategy beside the S&P 500, the day's rebalance, the review and what the agent finished.](../assets/overview-dark.webp){ .shot data-light="../assets/overview-light.webp" }

## Whom it is for {#who}

- **Private investors.** You ask in your own words and need no code, since your agent writes it.
- **Professionals.** Every rule, figure and step can be opened and checked, and you can add strategies, factors
  and models of your own.

Each workspace belongs to one person on one computer. There is no shared account for a team. A company may use
AlphaLattice too: see [May a company use it?](https://alphalattice.dev/docs/guide/handbook/third-party-and-data.md#commercial-use)

## Answer a question {#ask}

Ask in a new folder. Naming a company, a fund or an index is enough: AlphaLattice reads what is public of it
for that question and asks nothing first. Prices come from Yahoo Finance; filings and company figures come
from the SEC.

Your agent answers in the conversation, with the figures, the days they rest on and what they cannot tell.
Up to five names are set side by side. A question alone draws no chart. Strategies and positions have pages
of their own in the Workbench, with curves and tables.

### How has it done? {#ask-performance}

```text
How has Rocket Lab done this year?
```

Returns, volatility and drawdown beside the S&P 500 fund, with the days the answer rests on and what
they cannot tell. Since 0.3.1; any symbol outside your lists since 0.3.2.

### Which did better, and is it real? {#ask-compare}

```text
Did JPMorgan really do better than Bank of America?
```

Compares returns and volatility over the same days and tests whether the difference is significant.
Too few days give no verdict. Since 0.3.1.

### What does it move with? {#ask-relate}

How closely a stock follows the market or its sector, whether that changed lately, and how it behaved
when the market fell hard. Moving together is not a cause. Since 0.3.1.

### How far may it move next? {#ask-range}

```text
How far may Apple move next week?
```

A price range for the next day, week or month, checked against the close when it is due. It gives no
direction and no price target. Since 0.3.1.

### Does a gap between two prices close? {#ask-gap}

Tests whether the gap closes and shows what followed once the ratio was fixed. Choose the two names
before you look at their prices. It needs three years of prices the two share. A stock or fund outside
your list comes with ten years; a company of your list is read from the two years and more that the
workspace prepared, so two of those cannot be answered yet. Since 0.3.3.

### What did the company earn? {#ask-figures}

Twenty figures from revenue and profit to shares, as they were public on the day your question is
about. A restated value stands beside the one it replaced. Since 0.3.2.

### What do the filings say? {#ask-filings}

```text
Which companies on my list say they depend on one customer?
```

Searches the full text of SEC filings for your whole list, opens up to 25 of them, and gives each
company's own sentence with its date and link. It names the companies it could not speak for. Since 0.3.0.

### Ask the data in SQL {#ask-sql}

Prices, companies, index members and filings on your computer answer one read-only query. An export
holds up to five million rows. Since 0.3.1.

## Research an idea {#research}

### Test a signal {#research-table}

```text
Do last month's largest losers come back?
```

Works through the history of one stock, a few or a whole list, step by step. The answer says what followed the signal, how sure that is and what in the data could
mislead. A signal that only a later day could have known is refused. Since 0.3.2; since 0.3.3 it can hold
size, beta or industry fixed and say what is left of the signal.

### Test a strategy {#research-strategy}

```text
Does buying last year's biggest winners beat holding the whole list? Try eight versions, one change at a time.
```

Your agent writes the idea as one Python file. AlphaLattice runs it day by day over the past, beside
holding every name of the list in equal parts, and tests whether the excess return is significant. The
more versions were tried, the higher the critical value. The most recent year stays unread, so that
nobody tunes to it. Since 0.3.0.

- **Many versions at once:** say what should vary, and one request writes and tests up to 30. It goes on
  while your app is closed, and after a stop. Since 0.3.3.
- **A list of your own:** the S&P 500, the Nasdaq-100 or the Dow, an industry, 30 to 400 companies you name,
  or the most traded. Since 0.3.3.
- **A plan before the first look:** a study can say how many versions it will try and what lead would matter.
  Its end is read beside the plan, and going past it needs a reason. Since 0.3.3.
- **From a table to a strategy:** a column of scores becomes a strategy with one command and no code. Since 0.3.3.
- **The same verdict again:** a kept verdict is worked out again from a backup alone, with no network, and
  says whether it is the same. Since 0.3.2.

[Test a strategy's excess return](strategy-lead.md) explains how to read the result.

### Test factors and train models {#research-factors}

53 factors come with it, each with the paper it is from. Test whether one predicts the returns that
follow, train a model that scores stocks, and see whether its forecasts came true. Factor and
Alpha model studies run on the S&P 500 only. A model file of your own is tested on the list it names.

### Research with a script {#research-script}

Your agent can write a Python script that joins AlphaLattice's commands with any library installed
here. It runs as a process of its own on your computer, and each run and each version it compared is
recorded. It is no sandbox: it can do what any script you run can do. Since 0.3.2.

## Research positions each day {#daily}

### The first portfolio {#daily-first}

```text
Positions for December 22, 2026, reviewed.
```

By default it takes the Nasdaq-100: it prepares the data, runs one short strategy file, reviews the
holdings against their filings, holds a committee and writes the report. Measured once on 0.3.3, that
took 9.6 minutes and $0.48 with Claude Code and Haiku, and 17.0 minutes and $0.15 with Codex and GPT-6
Luna. You can ask for some 500 companies and two trained models instead.

### An update every trading day {#daily-update}

After one yes, prices and positions are updated each trading day while AlphaLattice runs. The report
names what is new, added to, trimmed and gone, and a change of the index's members is taken on its day.
Days missed while the computer was asleep or off are
[worked out later](https://alphalattice.dev/docs/guide/handbook/getting-started.md#each-trading-day).
Measured once on 0.3.3, the next day's update took 2.7 minutes with Claude Code and Haiku, and 5.9 with
Codex and GPT-6 Luna.

### Filing review and committee {#daily-review}

Several agents share the new filings of the companies held and list each risk with the weight it touches.
A chief risk officer and a committee then question them and conclude, with a link to the filing's own words
behind each point. By default at most 3 filings a company are read, 600 in all and 3 GB.

A first use holds one committee. After that it convenes when you ask, or every day if you turn that on; it is
off by default. A committee gives its view and changes no number of the portfolio.

### Run your own strategy {#daily-own}

A strategy that has been tested can run each day after your yes, beside the others. One that did not pass can
be started too: the question states its verdict, and you decide. **Strategies** sets its
record since then against the range of its past, and names the day from which it falls short. Since 0.3.1.

![The Strategies page: the return curve, the drawdown, the rules and how it runs.](../assets/strategies-dark.webp){ .shot data-light="../assets/strategies-light.webp" }

## Risk and limits {#risk}

### Risk analysis {#risk-analysis}

Expected volatility, beta and the loss of a bad day; which companies and sectors carry most of the risk,
which holdings move together, and what each past fall would cost today's holdings. It also shows the days
on which the risk model was wrong. Since 0.3.1.

![The Risk analysis page: volatility, value at risk, and risk by company and by sector.](../assets/risk-dark.webp){ .shot data-light="../assets/risk-light.webp" }

### Limits you set {#risk-limits}

Set four: the weight of one company, the weight of one sector, the turnover of a day and the deepest fall.
Every strategy's trades are held to them, and a day that met one says which and what it changed. What stands
past a limit already is not added to and is not sold for it; past the deepest fall a strategy only sells until
you let it buy again. Your
agent may tighten a limit; setting, widening or removing one needs your yes. Since 0.3.3.

## Records and lessons {#record}

### Research log {#record-log}

Every study, backtest, factor test and daily update has a record: the question, the conclusion, the
evidence, its limits and what to do next. **Steps** shows each step's input, output and time, and which
were refused. Since 0.3.0.

![A record's steps: each step on the left, its input and output in the middle, the evaluation on the right.](../assets/steps-dark.webp){ .shot data-light="../assets/steps-light.webp" }

### Your evaluation {#record-evaluation}

**Evaluation** lists the finished work that waits for you. Adopt it, ask for it again or drop it, with a
sentence of your reasons. Your agent gets your words, and later research near it reads them first. Since 0.3.3.

### Lessons and directions {#record-lessons}

A study ends with up to three lessons, and the next one near it begins by reading them. Say once how you
want research done, such as "stay away from the very volatile ones", and every later study follows it.
Since 0.3.1.

### Go on in another app {#record-handover}

Say "go on with yesterday's research" in another app or a new conversation. Your agent says what is done,
what failed and what is left, and continues. Since 0.3.2.

### Who does the research {#record-team}

**Team** lists the agents that take part and the instructions each works under. Every version of an instruction
is kept, and each study names the one it ran under. Since 0.3.2.

You can [change what each is told](https://alphalattice.dev/docs/guide/handbook/research-flows.md#change-what-your-agents-are-told).
An upgrade leaves your changes alone.

## Add your own {#extend}

| Part | What you can add | Limit today |
| --- | --- | --- |
| Strategy | One Python file; can run each day once it has been tested | Long positions only |
| Factor | A formula or code of your own, with sample data and a test | Tested on the S&P 500 |
| Model | A file that scores every stock each day | Tested by whether its scores rank the returns that follow |
| Data source | Prices or figures from another provider; no code to fetch them where OpenBB, akshare or ccxt reads it already | Can be asked about; strategies and models do not read it yet |

**Plugins** lists everything there is and what each may read, write and reach. See
[Extend AlphaLattice](https://alphalattice.dev/docs/guide/handbook/extending.md).

## Apps and systems {#apps}

| App | How far it was tested |
| --- | --- |
| Claude Code, Codex | First use and the next day's update with a real model, before each release |
| Orca | One first use, with Claude Code inside it |
| DeepSeek Harness, OpenCode | The whole way with a script in the model's place |
| VS Code, Cursor | Can be set up; no first use with a real model yet |

Windows is supported. On macOS and Linux, installation and an offline first run are tested. A Mac needs Apple
silicon and macOS 14 or later; AlphaLattice does not install on an Intel Mac. Your agent app
uses its own account: AlphaLattice charges nothing and calls no model itself. In VS Code, Cursor and
DeepSeek Harness your agent works by commands, since AlphaLattice's tools are not connected there yet.

## Which language it writes in {#languages}

AlphaLattice writes in English and Chinese. In the conversation, your agent answers in the language you
write in. A report you save is in the language of your question; longer notes on a filing may stay in English.

The Workbench opens in English. Choose the language in **Settings**, and its pages follow. What you and
your agent wrote stays as it was written. After the service restarts, you may have to choose again.

## Where your data stays {#data}

The workspace, prices, research and backups are on your computer. A backup can be restored on another one.
A question you ask reads the public data of the names in it; a list, a first use and the daily update ask you
first. Each access is recorded, and you can turn the network off at any time.
Research can run with the network off, and everything one data source brought can be deleted. A new version
opens a workspace of 0.2.13 or later as it is. See
[Data and care](https://alphalattice.dev/docs/guide/handbook/data-and-care.md) and [Privacy](https://alphalattice.dev/docs/guide/handbook/privacy.md).

## What it does not do {#not-yet}

- It connects to no broker and places no order. Its positions are research, not investment advice.
- It does not promise to beat the market. See [Is this better than an index fund?](index-fund.md)
- Its own prices are daily and cover US stocks and funds only: no crypto, no mainland Chinese or Hong Kong
  shares, and no intraday prices.
- A data source of your own can bring in daily prices from Shanghai, Shenzhen, Beijing and the coin
  exchanges. You can query them, and no study or strategy reads them yet. See
  [Let a library do the asking](https://alphalattice.dev/docs/guide/handbook/plugins.md#let-a-library-do-the-asking).
- It holds long positions only, with no shorting and no leverage.
- Factor and model studies do not run on the Nasdaq-100 yet.
- A filing larger than 20 MB is not read, and the report names the company.
- It writes in English and Chinese only. See [which language it writes in](#languages).
