---
title: Test a strategy
description: Run a rule day by day over the past and test whether it beats its list.
---

# Test a strategy

Describe what to buy and when to trade. Your agent writes the rule as one Python file. AlphaLattice runs it day by day over the past, beside holding the whole list in equal parts, and tests whether the lead is significant.

```text
Does buying the 20 stocks that rose most over the past year, and selling each once it drops out of the first 20, beat holding the whole list?
```

![Results by year: the lead, the strategy's return and the return of the equal-weight benchmark.](../assets/research-years-dark.webp){ .shot data-light="../assets/research-years-light.webp" }

This rule beat the benchmark in seven years of eight and led by 15.7 points a year. It still failed its test. [Your first study](../examples/momentum-trials.md) shows why, step by step.

## Rules you can set {#rules}

| Rule | For example |
| --- | --- |
| What to buy | The 20 stocks that rose most over the past year |
| When to trade | Every day, week or month |
| When to sell | Once a stock drops out of the first 40 |
| Largest share | No stock above 5% |
| Cash | Keep half in cash while the market is rough |
| The list | [An index, an industry, one fund or companies you name](lists.md) |

Your agent fills in whatever you leave out. Open the file to see it, or ask your agent to explain it line by line.

## How the backtest runs {#how}

1. **A trial run.** The file first runs on made-up days. If it breaks, the answer names the line and what to change.
2. **The idea is written down.** So is the chance you give it. Neither can be changed once the result is known.
3. **Day by day.** Each day uses only what was known at the close. Trades happen at the next open and cost 0.05% of the amount traded.
4. **Against the list.** The benchmark holds the same list in equal parts and pays the same costs.
5. **The verdict.** It counts every version whose test has started here so far, and those your agent says it compared in scripts. See [Read the verdict](../guide/strategy-lead.md).

## What you can ask {#ways}

| To know | Say |
| --- | --- |
| Which year went worst | In which year did this strategy trail the most? |
| What higher costs would do | Does it still lead if trading costs three times as much? |
| Whether the verdict can be repeated | Work this verdict out again and tell me whether it is the same. |
| Whether the rule can learn | Let the strategy retrain every quarter on what was known then. |
| Whether a backtest you wrote yourself was luck | My own backtest's daily returns are in returns.csv. Are they more than chance? |
| What is left of a rule somebody else published | [Hand it over with the return it claims](outside.md) |

## Limits {#limits}

- It holds long positions only, without shorting or leverage, and trades once a day. Run any other rule in your own code, and [its daily returns are tested](outside.md#bring).
- A backtest needs just over three years of prices, and a verdict just over four.
- The most recent year is left out, so that repeated changes cannot be fitted to it. It is first used when you put the strategy to work.
- On today's list, a t value above the threshold still reads **Undetermined**. A Nasdaq-100 workspace knows the members of each day and avoids this.
- A strategy that passed can still lose money.

To have a strategy decide each day, see [Put your own strategy to work](../positions/own-strategy.md).

## How it is worked out {#methods}

[Lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md) · [Threshold for multiple tests](https://alphalattice.dev/docs/reference/methods/bar-for-tries.md) · [Maximum drawdown](https://alphalattice.dev/docs/reference/methods/maximum-drawdown.md) · [Sharpe ratio](https://alphalattice.dev/docs/reference/methods/sharpe-ratio.md)
