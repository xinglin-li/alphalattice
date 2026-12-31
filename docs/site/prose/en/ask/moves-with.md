---
title: What does it move with?
description: How closely a stock follows the market and its sector, whether that changed, and how it behaves in a sell-off.
---

# What does it move with?

```text
Does Exxon follow the market or the energy sector?
```

Exxon followed energy, hardly the market. It even held steady on the days the S&P 500 fell most.

> ExxonMobil, 252 sessions to 2026-12-24: the S&P 500 explains 4.5%, its Sector without itself (Energy) adds 66.8%; together 71.3% of its daily moves. Taken alone, for each 1% of the S&P 500 it moved -0.38%, give or take 0.15%. Over the last 63 sessions that slope was 0.06, from -0.57 in the year before: a change of +0.63, give or take 0.23. On the 13 worst days of the S&P 500 it averaged +0.1%, against -2.3%.

## Read the answer {#read}

- **Explains** is the share of its daily moves that goes along with the other one. The sector is counted after the market and leaves the company itself out.
- **For each 1%** is its usual move on a day the market moves 1%. For the S&P 500, this is its beta.
- **Lately against before** sets the last 63 trading days beside the 252 before them. The answer says when the change is too small to tell from chance.
- **The worst days** are the worst twentieth of the market's days in the period.

## What you can ask {#ways}

Name the start and end dates to see how daily returns moved together during a past period. With only an ending date, it uses up to 252 trading days through that date.

| To know | Say |
| --- | --- |
| How it behaves in a sell-off | How much does Nvidia fall on the market's worst days? |
| Whether two stocks move together | How closely do Coca-Cola and Pepsi move together? |
| What drives your strategy | Does my strategy just follow the S&P 500? |

## Limits {#limits}

- Moving together is not a cause. To test whether one thing predicts another, [test a signal](../research/signal.md).
- A sector is made of the companies on today's list. Those that left are missing, so its past looks better than it was.
- The two need at least 60 trading days in common. A recent change needs 315.
- For [two shares in different markets](compare.md#markets), closes are paired by the hour, and the answer gives their correlation alone.

## Ask next {#next}

To see whether the link predicts anything, go on with: [Do energy stocks keep rising after oil jumps?](../research/signal.md)

## How it is worked out {#methods}

[Return regression](https://alphalattice.dev/docs/reference/methods/slopes-over-time.md) · [Correlation of daily returns](https://alphalattice.dev/docs/reference/methods/daily-correlation.md) · [Average return on the market's worst days](https://alphalattice.dev/docs/reference/methods/when-the-market-falls.md)
