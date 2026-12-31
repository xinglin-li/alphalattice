---
title: Add a strategy
description: Your rules for choosing and trading in one file, tested first and run each day after.
---

# Add a strategy

```text
Write a strategy: each week buy the 30 calmest stocks, the calmer the larger, none above 6%.
```

Your agent writes the file and tries it. Open it yourself, or have it explained line by line.

## What the file holds {#file}

| Part | For example |
| --- | --- |
| Name | Calm names |
| Universe | The workspace's own list, or another |
| Rebalancing | Weekly |
| Most in one stock | 6% |
| Each day's decision | How much of each stock to hold, the rest in cash |

On each day a strategy sees that day's factors, the sectors, past returns and what it holds. It sees nothing that came later.

## Where to start {#start}

| Start from | Say |
| --- | --- |
| A momentum strategy that works | Start from the momentum strategy and change it. |
| A strategy of your own | Copy "Calm names" and change only the number of stocks. |
| One that learns from the past | Write a strategy that learns again each quarter. |
| A score you have worked out | Make a strategy of the score in that table. |
| Positions you have for each day | Make a strategy of the positions in this file. |

## What comes next {#next}

[Test it](../research/strategy.md), then decide whether to [run it each day](../positions/own-strategy.md).

## Limits {#limits}

- Long positions only, and never more than 100% in all.
- A company that has left the list can be kept or sold, not bought.
- A stock with no price that day cannot be traded.
- A strategy cannot use the network or read other files. It has 10 seconds and 2 GB of memory for a day.

How to write the file is under [Change and extend the workspace](https://alphalattice.dev/docs/reference/extending-workspace/#a-strategy-of-your-own).
