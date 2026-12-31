---
title: Add a factor
description: A formula of your own over prices and volume, and the test of whether it predicts returns.
---

# Add a factor

```text
Make a factor: the last month's traded value over the last year's. Does it predict next month's returns?
```

Your agent writes the idea as a formula, checks what it computes and tests it on the past.

## What a formula can use {#formula}

| Part | For example |
| --- | --- |
| Prices and volume | Open, high, low, close, volume |
| Arithmetic | Sums, ratios, comparisons, logarithms, square roots |
| A stretch of the past | The mean, the highest or the change over 21 days |
| Other stocks | Scaled against the whole list or within a sector |

A formula looks back at most 276 trading days, about a year.

## Test it and use it {#test}

1. **Check.** A separate calculation checks the formula. For split-adjusted inputs it also checks that changes to the share basis leave the result unchanged.
2. **Test.** Do the stocks with high values go on to do better? See [Test factors, train a model](../research/factors.md).
3. **Use.** Only you can decide this. From then on, the daily update works the factor out as well.

## Limits {#limits}

- It uses prices and volume, not company figures.
- For split-adjusted prices, use a ratio or return. A formula can use a price level with inputs reconstructed on the share basis of each session.
- Any list can test a factor across all its stocks. A test inside sectors takes a workspace with the S&P 500. To test a rule that holds what the factor puts first, [write a strategy](strategy.md).

For price conventions, trial comparisons and requirements for daily use, see [Write and test a formula factor](https://alphalattice.dev/docs/guide/handbook/formula-factors.md). For a factor that needs code, see [Write a plugin](https://alphalattice.dev/docs/guide/handbook/plugins.md).
