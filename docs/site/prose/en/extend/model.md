---
title: Add a model
description: A file that scores every stock each day, and the test of whether its scores come true.
---

# Add a model

```text
Write a ridge regression that predicts next month's returns from every factor and learns again each quarter.
```

Each day a model gives every stock on the list a score. A higher score means that a higher return is expected. It buys and sells nothing: how much to hold is for a strategy to decide.

## What the file holds {#file}

| Part | For example |
| --- | --- |
| Name | Slow ridge |
| Universe | The workspace's own list |
| How far ahead | 21 trading days |
| How it scores | One number for each stock |
| How it learns, if it does | Each quarter, from the past five years |

It learns only from days that were already past.

## Let it choose its settings {#tune}

```text
Write a ridge regression that chooses its own strength on past days, then test it.
```

It tries several settings on the training days, which all lie before the test, and keeps the best. The whole search counts as one version. The record holds the settings it tried and the one it chose. This is available since 0.3.4.

## The result of its test {#read}

```text
Test this model. Do its scores come true?
```

| Figure | Meaning |
| --- | --- |
| IC | How well the order of the scores agrees with the order of later returns. Useful models often reach a few hundredths |
| Top 35 excess | What the 35 highest scores earned above the rest, before costs |
| By year, and lately | Whether it still works |

The verdict uses the same words as [a strategy's](../guide/strategy-lead.md), and the two are counted together. **Models** lists every month.

## Limits {#limits}

- It takes at least 504 trading days. The further ahead it looks, the more years it needs.
- Good scores are not yet a profit, since no trading cost is taken off.

How to write the file is under [Change and extend the workspace](https://alphalattice.dev/docs/guide/handbook/extending.md). The figure itself is under [Rank correlation](https://alphalattice.dev/docs/reference/methods/rank-correlation.md).
