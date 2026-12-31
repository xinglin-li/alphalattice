---
title: Which kind of study to use
description: Start from your question and find the study that answers it.
---

# Which kind of study to use

Ask in your own words and your agent picks the study. This table shows what each kind answers and what it gives you.

| You want to know | Study | You get |
| --- | --- | --- |
| How a stock has done, or how far it may move | [Ask a question](../ask/performance.md) | One sentence with its figures |
| What usually follows a signal | [Test a signal](signal.md) | The return after each group, and whether the difference is significant |
| Whether a trading rule beats its list | [Test a strategy](strategy.md) | A backtest over several years, and a verdict |
| Which setting of a rule works best | [Compare many versions](versions.md) | Every version in one table, held to one threshold |
| Which measures predict returns | [Test factors and train models](factors.md) | How well each factor predicts, and a verdict |
| Something none of these covers | [Research with a script](scripts.md) | Whatever the script prints |

In the example workspace, a signal takes about ten seconds, a factor test about a minute, and a backtest one to two minutes for each version.

## From a question to a strategy {#path}

Rule ideas out the cheap way first, and backtest what is left.

1. **Look at the data.** Ask a question to see that the stocks and days you need are there.
2. **Test the signal.** If returns are no different after it, there is no strategy to write.
3. **Test the strategy.** Add how many stocks to hold, when to trade and what trading costs. See whether a lead is left.
4. **Compare a few versions.** Change one thing at a time. Every test raises the threshold.

## Signal, factor or strategy {#difference}

| Study | What it answers | Trading costs |
| --- | --- | --- |
| Signal | Are returns different after this happens? | Not counted |
| Factor | Do stocks that score high go on to earn more? | Not counted |
| Strategy | Does trading by this rule beat the list? | Counted |

A signal that holds is not yet a strategy that pays. Costs and limits on holdings can use up the whole lead. Of the three, only a strategy can run each day, and it needs your consent to start.

## Limits {#limits}

- Every kind of study tests the past. None promises that a result will last.
- Prices are daily, so intraday ideas cannot be tested. Studies cover the US market, and a strategy can also be tested on [Hong Kong shares](https://alphalattice.dev/docs/reference/extending-workspace/#hong-kong-names).

Read the [common mistakes](mistakes.md) before you start.
