---
title: Your first study
description: Do last year's biggest winners beat holding every company equally? One real study, from the question to the verdict.
---

# Your first study

Buying only the past year's biggest winners led the benchmark by up to 15.7 points a year over eight years. It still failed the test. The benchmark splits its money equally among every company on the list.

![The start of the study's report: eight tests, none passed. The best version led by 15.7% a year with a t value of 2.53. An example from public data, not investment advice.](../assets/first-study-report-dark.webp){ .shot data-light="../assets/first-study-report-light.webp" }

## 1. Open the example {#open}

If you only want to follow along, read on. To see it on your own computer, [install AlphaLattice](https://alphalattice.dev/docs/guide/handbook/install.md) and tell your agent:

```text
Open the example workspace that comes with AlphaLattice.
```

Your browser opens a finished workspace. It downloads nothing, and no agent does research in it. Under **Research log**, open **Eight one-year momentum rules against an equal-weight benchmark** and follow each step beside this page.

## 2. Ask the question {#ask}

To run the study yourself, take your workspace through its [first preparation](https://alphalattice.dev/docs/guide/handbook/getting-started.md), then send this to Claude Code or Codex:

```text
Among large US companies, does buying only the past year's biggest winners beat buying a bit of everything? Try eight versions, changing one thing at a time. Then tell me what you conclude, and remember what we learned.
```

The request settles the four things a test needs:

| A test needs | Here |
| --- | --- |
| A list | Large US companies |
| A rule | Buy the past year's biggest winners |
| Something to beat | Holding every company equally |
| A limit on the search | Eight versions, one change each |

## 3. Write the eight versions {#versions}

The first version holds the 20 companies that rose most over the past year, not counting the latest month. No company may exceed 5% of the portfolio. To save on trading, a company is sold only once it drops out of the first 40. Each of the other seven changes one thing:

| # | Version | What changed |
| ---: | --- | --- |
| 1 | One-year momentum, top 20 | The first version |
| 2 | One-year momentum, top 10 | Holds 10 companies instead of 20 |
| 3 | No selling buffer | Sells a company once it drops out of the first 20 |
| 4 | Monthly tranches | Rebalances in 21 parts, about a month for a full round |
| 5 | 2.5% cap per stock | Halves the most one company may take |
| 6 | Six-month momentum | Ranks by the six-month rise |
| 7 | Residual momentum | Was meant to take the market's moves out before ranking; see below |
| 8 | Consistent momentum | Ranks by how steadily a company rose |

Version 7 did not test what its name says. The factor it ranked by measures one month alone, the one that ended a year ago, net of the market and with the sign reversed. We found this after the study was finished, so its result stands as one of the eight tries and says nothing about momentum net of the market.

The agent writes each version as one Python file. Open any of them, or ask the agent to explain it line by line.

## 4. Backtest day by day {#backtest}

AlphaLattice ran every version from December 22, 2017 to December 22, 2025, a total of 2,010 trading days. The strategy and the benchmark both paid 0.05% (5 basis points) of the amount traded, on every purchase and every sale. The most recent year of prices was left out, so repeated changes could not be fitted to it.

**Steps** shows what each step did and how long it took. The eight backtests took 17 minutes 29 seconds.

![The study's steps: each version's backtest, the time it took and its annual excess return.](../assets/first-study-steps-dark.webp){ .shot data-light="../assets/first-study-steps-light.webp" }

Version 3 led by the most. This is how it went:

![Version 3 and the benchmark: total return above, drawdown below.](../assets/first-study-curve-dark.webp){ .shot data-light="../assets/first-study-curve-light.webp" }

- **The upper chart shows return.** It sets the version beside the benchmark. The version led in seven of the eight years.
- **The lower chart shows risk.** This version once fell 39.2% from its high, against 36.2% for the benchmark. Of $100,000 put in at that high, about $61,000 was left at the bottom.

## 5. Test whether the lead is significant {#result-table}

The t value measures how reliable a lead is, and it must be above the threshold to pass. Seven of the eight versions finished ahead of the benchmark. None passed:

<figure class="interactive" data-chart="trials" markdown="1">
<figcaption>Eight t values against the threshold</figcaption>

| Version | t value | Threshold at the time | Threshold after eight tests |
| --- | ---: | ---: | ---: |
| One-year momentum, top 20 | 2.08 | 1.66 | 2.54 |
| One-year momentum, top 10 | 0.19 | 1.98 | 2.54 |
| No selling buffer | 2.53 | 2.15 | 2.54 |
| Monthly tranches | 2.14 | 2.27 | 2.54 |
| 2.5% cap per stock | -0.43 | 2.36 | 2.54 |
| Six-month momentum | 2.33 | 2.43 | 2.54 |
| Residual momentum | 1.18 | 2.49 | 2.54 |
| Consistent momentum | 0.13 | 2.54 | 2.54 |

</figure>

**Look at the third bar first.** This version led by 15.7 points a year with a standard error of about 6.2 points, and 15.7 ÷ 6.2 ≈ 2.53. After eight tests the threshold is 2.54, so it falls short by 0.01.

**Then see why the threshold rises.** The more versions you try, the more likely one of them leads by chance:

| Tests | Threshold | A t value of 2.53 |
| --- | ---: | --- |
| 1 | 1.66 | Above |
| 8 | 2.54 | Below |

Two later studies near this one brought the count to 13 and the threshold to 2.72, so the gap widened to 0.19. The Workbench holds every version to the latest count, so its report shows 2.72.

See [how the threshold is worked out](https://alphalattice.dev/docs/reference/methods/bar-for-tries.md).
{: #case-code }

## 6. Know what the verdict covers {#case-limit}

Failing the test means this history cannot confirm the rule. It does not prove that the rule is useless. Three more things limit the result.

### The list holds today's companies {#today-list}

Those that left it are missing, which can make any rule look better than it was. Even a t value above the threshold would only read **Undetermined** here. A workspace of the [Nasdaq-100](../positions/first.md) knows its members on each past day and can repeat the test on the list as it was.

### More trading makes costs matter more {#costs}

Without the selling buffer, yearly turnover rose from 5.2 to 20.4 times the portfolio. Raise the cost of each trade from 5 to 15 basis points, and its lead falls from 15.7 to 11.7 points a year. The first version's is 11.8.

### Two versions did not invest all their money {#cash}

Ten companies at 5% each, or twenty at 2.5%, can take only half the money. For these two versions, the gap to the benchmark cannot tell the choice of companies from the cash they held.

## 7. Review it and keep the lessons {#review}

A finished study waits under **Evaluation** for your word. You can adopt one that failed its test:

- **Adopt**: you accept what the study concluded. This puts no strategy to work.
- **Redo**: the agent studies it again.
- **Drop**: you want no more of this direction. The next study near it sees this one first.

Your agent receives your exact words. The test result and the saved lessons stay as they are.

![Evaluation: add a note, then adopt the study, ask for it again or drop it.](../assets/first-study-review-dark.webp){ .shot data-light="../assets/first-study-review-light.webp" }

The agent saved three lessons from this study. This is the first, as it wrote it:

> Two of the eight versions kept half their money in cash on average: 10 stocks with a 5% cap, or 20 with a 2.5% cap, can invest at most 50%. Before changing either number, check their product, or the test compares how much was invested.

## 8. Build on it {#next-study}

The next study near this one starts by reading those lessons. In the example, a later study kept ten companies and raised the cap from 5% to 10%. Average cash fell from 50% to zero, and the annual excess return rose from 0.9 to 18.3 points. Volatility doubled too, from 18% to 36%. Most of the gap came from investing more, and the result still failed its test.

## Next steps {#next}

- [Read the verdict](../guide/strategy-lead.md): read every figure on the scorecard.
- [Lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md): the hypothesis, the formulas and the source of this test.
- [What AlphaLattice can do](../guide/what-it-does.md): what else you can ask, and how far each answer goes.
