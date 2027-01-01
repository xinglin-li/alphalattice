# What it does

Everything AlphaLattice can do, and how far each part goes.

You ask in Claude Code, Codex or another agent app. Your agent does the research, and the result opens in the Workbench beside the conversation. Each name below leads to a page on how to ask and how to read the result.

For a first look, tell your agent: "Show me a five-minute trial."

![The Workbench: a strategy beside the S&P 500, and the day's work.](../assets/overview-dark.webp)

## Whom it is for

- **Private investors.** You ask in your own words and need no code, since your agent writes it.
- **Professionals.** Every rule, figure and step can be opened and checked, and you can add strategies, factors and models of your own.

Each workspace belongs to one person on one computer. There is no shared account for a team. A company may use AlphaLattice too: see [Commercial use](handbook/third-party-and-data.md#commercial-use).

## Ask a question

| Function | What it does | Since |
| --- | --- | --- |
| [Performance](../ask/performance.md) | Return, volatility, drawdown | 0.3.1 |
| [Comparison](../ask/compare.md) | Tests a lead for chance | 0.3.1 |
| [Moves with](../ask/moves-with.md) | The market or its sector | 0.3.1 |
| [Likely range](../ask/range.md) | Prices up to a month ahead | 0.3.1 |
| [Price gap](../ask/price-gap.md) | Whether two prices converge | 0.3.3 |
| [Figures](../ask/company-figures.md) | Reported numbers, as known then | 0.3.2 |
| [Filings](../ask/filings.md) | Quotes from SEC filings | 0.3.0 |
| [SQL](../ask/sql.md) | Queries and exports | 0.3.1 |

## Test an idea

| Function | What it does | Since |
| --- | --- | --- |
| [Signals](../research/signal.md) | What follows an event | 0.3.2 |
| [Strategies](../research/strategy.md) | Backtests of [versions](../research/versions.md) on [any list](../research/lists.md) | 0.3.0 |
| [Strategies you found](../research/outside.md) | Tests a post, a script, a table of positions or a curve | 0.3.4 |
| [Factors](../research/factors.md) | Measures that predict returns | 0.1.0 |
| [Scripts](../research/scripts.md) | Python for the rest | 0.3.2 |

## Positions each day

| Function | What it does | Since |
| --- | --- | --- |
| [First portfolio](../positions/first.md) | From data to a reviewed report | 0.1.0 |
| [Daily update](../positions/daily-update.md) | Prices, positions and changes | 0.2.0 |
| [Filing review](../positions/review.md) | Risks found in what you hold | 0.2.0 |
| [Your strategy](../positions/own-strategy.md) | Runs a tested strategy each day | 0.3.1 |

## Risk and limits

| Function | What it does | Since |
| --- | --- | --- |
| [Risk analysis](../risk/analysis.md) | Its sources, and past falls | 0.3.1 |
| [Limits](../risk/limits.md) | Caps on weight, turnover, loss | 0.3.3 |

## Records and lessons

| Function | What it does | Since |
| --- | --- | --- |
| [Research log](../record/log.md) | Conclusion, evidence, steps | 0.3.0 |
| [Activity](../record/counts.md) | What finished, stopped, was refused | 0.3.4 |
| [Evaluation](../record/evaluation.md) | Your word on finished work | 0.3.3 |
| [Lessons](../record/lessons.md) | What the next study reads first | 0.3.1 |
| [Go on](../record/go-on.md) | In another app or conversation | 0.3.2 |
| [Team](../record/team.md) | Who worked, on what instructions | 0.3.2 |

## Add your own

| Part | What it is | Since |
| --- | --- | --- |
| [Strategy](../extend/strategy.md) | One Python file, run each day | 0.3.0 |
| [Factor](../extend/factor.md) | A formula of prices and volume | 0.1.0 |
| [Model](../extend/model.md) | A file that scores every stock | 0.3.1 |
| [Data](../extend/data-source.md) | Prices or series from elsewhere | 0.3.2 |

## What it does not do

- It connects to no broker and places no order. Nothing here is investment advice.
- It does not promise to beat the market. See [Is this better than an index fund?](index-fund.md)
- Studies use daily data of the US market. A strategy holds long positions only, in US companies or in [a prepared Hong Kong list](https://alphalattice.dev/docs/reference/extending-workspace/#hong-kong-names). Other markets can be [asked about](../ask/performance.md#markets), and their shares [compared](../ask/compare.md#markets).
- Studies of factors and models do not read a data source of your own yet. A strategy file can read a table kept from it. A file of your own scores [can be tested](../extend/data-source.md#scores).
- Studies of factors and models do not run on the Nasdaq-100 yet. A factor can still be tested there, with every company ranked beside the whole list.
- A filing larger than 20 MB is not read, and the report names the company.
- It writes in English and Chinese only. See [which language it writes in](#languages).

## Does it work on Linux, Mac and Windows?

Yes. Installation and the first offline run have been tested on Linux and macOS. Windows is supported. A Mac needs Apple silicon and macOS 14 or later; AlphaLattice does not install on an Intel Mac. AlphaLattice is free. Your agent app charges for its model under your own account.

| App | Tested |
| --- | --- |
| Claude Code, Codex | With a real model, before each release |
| Orca | Once with a real model |
| DeepSeek Harness, OpenCode | With a script in the model's place |
| VS Code, Cursor | Can be set up; not tested whole |

In DeepSeek Harness your agent works by commands, since setup cannot list AlphaLattice's tools there. See [Agent apps](handbook/agent-apps.md#what-we-saw-in-each-app).

## Which language it writes in

AlphaLattice writes in English and Chinese. In the conversation, your agent answers in the language you write in. A report you save is in the language of your question; longer notes on a filing may stay in English.

The Workbench opens in English. Choose the language in **Settings**, and its pages follow. What you and your agent wrote stays as it was written. After the service restarts, you may have to choose again.

## Time and cost

| Measured once | Version | Time | Cost |
| --- | --- | ---: | ---: |
| First use, Claude Code with Haiku | 0.3.4 | 13.4 min | $0.35 |
| First use, Codex with GPT-6 Luna | 0.3.4 | 18.4 min | $0.11 |
| Next day, Claude Code with Haiku | 0.3.3 | 2.7 min | $0.26 |
| Next day, Codex with GPT-6 Luna | 0.3.3 | 5.9 min | $0.07 |

The list was the Nasdaq-100. During the first two, other work kept the computer's processors about 95% busy.

## Where your data stays

The workspace, prices, research and backups are on your computer. Your questions, and what your agent reads, go to that app's model. A question that names a company, a fund or an index reads its public data for that question alone; a list, a first use and the daily update ask you first. You can turn the network off at any time. See [Data and care](handbook/data-and-care.md) and [Privacy](handbook/privacy.md).
