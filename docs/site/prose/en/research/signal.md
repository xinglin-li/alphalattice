---
title: Test a signal
description: Are returns different after something happens?
---

# Test a signal

You can find out what usually follows an event without writing a strategy. AlphaLattice sorts stocks into groups by the signal, compares what each group earned next and tests the difference.

```text
Do last month's largest losers bounce back?
```

<figure class="interactive" data-chart="groups" markdown="1">
<figcaption>Average return over the next 21 trading days</figcaption>

| Move over the past month | Average return |
| --- | ---: |
| Group 1, fell most | 1.89% |
| Group 2 | 1.55% |
| Group 3 | 1.47% |
| Group 4 | 1.41% |
| Group 5 | 1.34% |
| Group 6 | 1.29% |
| Group 7 | 1.28% |
| Group 8 | 1.19% |
| Group 9 | 1.19% |
| Group 10, rose most | 1.47% |

</figure>

Each day the list is split into ten groups by its move over the past 21 trading days. The group that fell most then gained 1.89% on average. The group that rose most gained 1.47%, a difference of 0.42 points.

With a standard error of 0.36 points, the difference would have to reach 0.74 points to be significant. These years do not confirm that losers bounce back. The prices are the example workspace's, from December 2016 to December 2026.

## Read the answer {#read}

- **Each group's return.** Look for a steady change from the first group to the last.
- **The first group against the last.** Its standard error and threshold decide whether the difference is significant.
- **What could mislead.** Here the list holds today's companies. Those that fell and were later bought or delisted are missing, so the return of the losers may be too high.

Within one study, every further look at what came next raises the threshold.

## What you can ask {#ways}

| To know | Say |
| --- | --- |
| Whether it holds in weak markets | Did last month's losers bounce back in weak markets too? |
| Whether anything is left once size is held fixed | Does this signal still work after controlling for company size? |
| Which stock moves first | Which of these five banks tends to move first? |
| Whether your own scores work | Test the scores in this CSV file. |

You can hold up to six things fixed at once, such as size, beta or industry. Size is measured by the money traded over 21 days. In the example above, holding it fixed changed almost nothing.

## Limits {#limits}

- A signal may use only what was known at that day's close. One that looks ahead is refused.
- Under 30 months of prices, you get no verdict.
- Trading costs are not counted. To see whether it pays, [test a strategy](strategy.md).
- The correction for testing many signals assumes that all of them were chosen before any was tested. If each new signal is built from the best one so far, chance results can pass far more often than the stated rate. Settle on the final signal first, then test it on dates that played no part in designing or choosing it.
- For a CSV or Parquet file of your own, say when each column became public.

## How it is worked out {#methods}

[Return spreads by score group](https://alphalattice.dev/docs/reference/methods/sorted-groups.md) · [Rank information coefficient](https://alphalattice.dev/docs/reference/methods/rank-correlation.md) · [Daily cross-sectional regression](https://alphalattice.dev/docs/reference/methods/fama-macbeth-regression.md) · [Differences across market regimes](https://alphalattice.dev/docs/reference/methods/regime-difference.md) · [Lead–lag test](https://alphalattice.dev/docs/reference/methods/lead-and-lag.md)
