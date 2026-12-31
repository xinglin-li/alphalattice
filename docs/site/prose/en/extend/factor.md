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

1. **Check.** It is worked out a second time by other code, and splits and dividends must not change it.
2. **Test.** Do the stocks with high values go on to do better? See [Test factors, train a model](../research/factors.md).
3. **Use.** Only you can decide this. From then on, the daily update works the factor out as well.

## Limits {#limits}

- It uses prices and volume, not company figures.
- A formula of the share price itself is refused, since a split changes the price. Use a ratio or a return.
- Testing a factor takes a workspace with the S&P 500. With the Nasdaq-100 alone, [write the idea as a strategy](strategy.md) and test that.

The whole language is under [Author a formula factor](https://alphalattice.dev/docs/guide/handbook/formula-factors.md). For a factor that needs code, see [Write a plugin](https://alphalattice.dev/docs/guide/handbook/plugins.md).
