---
title: Read the verdict
description: What each figure on a scorecard means, and what each of the five verdicts tells you.
---

# Read the verdict

```text
Explain the verdict on this strategy.
```

![The start of a study's report: eight tests, none passed, and the best version's four figures.](../assets/first-study-report-dark.webp){ .shot data-light="../assets/first-study-report-light.webp" }

| Figure | What it means | Example |
| --- | --- | --- |
| Annual excess | What it earned each year above the benchmark, after costs | +15.7% |
| t value | How many standard errors fit into that lead; it must be above the threshold | 2.53, threshold 2.72 |
| Sharpe | Return for each unit of volatility | 1.04, benchmark 0.87 |
| Max drawdown | The deepest fall from a high | -39.2%, benchmark -36.2% |

The benchmark holds every company on the same list equally. Read the verdict first, then the size of the lead, then whether you could live with the fall.

## The five verdicts {#verdicts}

| Verdict | What it tells you | What to do next |
| --- | --- | --- |
| **Passed** | The lead is large enough to rule out chance | Consider [putting it to work](../positions/own-strategy.md), and keep watching it |
| **Failed** | The lead is too small, or it trailed | Read **Next step** on its page: what held it back, and a change to try |
| **Undetermined** | The lead is large enough, but the backtest used today's companies | Test again on the [Nasdaq-100 as it was each day](../research/lists.md) |
| **Explained by earlier ones** | The lead is large enough, but earlier strategies already have it | Watch how it does once it runs, or try another idea |
| **Too short to tell** | The backtest has fewer than 504 trading days | Use a longer history |

## Why there are two thresholds {#verdict}

The more versions you try, the more likely one of them leads by chance, so the threshold rises. The scorecard therefore shows two:

- **The threshold when the test ran**, for the tests counted by then. It stays as it was.
- **The threshold now**, for every test since as well. After more tries, a verdict that passed may no longer hold.

## Compare with earlier strategies {#earlier-files}

Joining the best of your earlier strategies easily makes a new one that seems to lead. So once a lead passes, the part that earlier strategies explain is taken out. See [What is left after earlier strategies](spanning.md).

## Run the test {#run}

Tell your agent the rule you want to test. See [Test a strategy](../research/strategy.md).

## See one from start to end {#case}

[Your first study](../examples/momentum-trials.md) follows one test to its verdict, step by step. For the formulas, see [Lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md).
