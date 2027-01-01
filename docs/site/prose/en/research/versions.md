---
title: Compare many versions at once
description: Write and test up to 30 versions in one request, with every result in one table.
---

# Compare many versions at once

Say what should change. AlphaLattice writes each version, backtests them one after another and puts every result in one table.

```text
Try eight versions, change one thing at a time, and list every result.
```

![Eight versions: the t value and annual excess return of each. The dashed line is the threshold.](../assets/research-tries-dark.webp){ .shot data-light="../assets/research-tries-light.webp" }

In the example, the annual excess return ran from -1.9 to 15.7 points. None of the eight passed. The threshold of 2.72 in the picture counts all 13 tests of the workspace.

## Why they share one threshold {#bar}

Take eight unrelated versions that are worth nothing. Hold each to the threshold for a single test, and the chance that at least one passes is about 34%. The more versions, the higher the threshold has to be:

| Versions tested | Threshold |
| --- | ---: |
| 1 | 1.66 |
| 8 | 2.54 |
| 30 | 3.00 |

The threshold is Šidák's single-step correction (one-sided, Student's t): every version meets the same one, however it ranks.

These are for the length of the example's test, 2,010 trading days or about eight years. A shorter test has higher thresholds. When you ask for several versions at once, each is held to the threshold for all of them from the start, whichever runs first.

## What you can ask {#ways}

| To vary | Say |
| --- | --- |
| How many stocks to hold | Hold 10, 20 and 40 stocks, and test each. |
| When to trade | Is it better to trade weekly or monthly? |
| The list | Test the same rule on technology and on healthcare. |
| Strategies you have | Compare these three strategies side by side. |

## Run and stop {#run}

- Testing goes on after you close your agent app. After the computer restarts, have your agent start AlphaLattice again, and testing resumes where it stopped.
- You can end it at any time. Finished versions keep their results. Those that never began do not count as tests, and the threshold is worked out again without them.
- A version you tested before is not run again. The table shows the result it has.

## Limits {#limits}

- One request takes up to 30 versions.
- Leads over different lists are not comparable, so a table that mixes lists names no best version.
- A study can state at its start how many versions it will test. Going past that number needs a reason.

## How it is worked out {#methods}

[Threshold for multiple tests](https://alphalattice.dev/docs/reference/methods/bar-for-tries.md) · [Lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md)
