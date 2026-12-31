---
title: How far may it move next?
description: A price range for the next day, week or month, and how often such ranges held before.
---

# How far may it move next?

```text
How far may Apple move next week?
```

> Apple, by the close of 2027-01-04: an 80% chance that it ends between $333.20 and $359.13, -3.6% to +3.9% from the close of 2026-12-24. Looking back, such ranges held 345 times of 439.

| | |
| --- | --- |
| Where it should close next week, 8 times in 10 | $333.20 to $359.13 |
| How often such ranges held before | 79%, or 345 weeks of 439 |

The record comes close to the 80% intended, so the method has been about right for Apple so far.

## Read the answer {#read}

- **The range** is for the closing price on the day named. The price may leave it in between.
- **Two times in ten** it ends outside, on either side.
- **The record** is replayed on past prices. Each range uses only the days before it.

A range asked before the next session opens is kept. When its day comes, AlphaLattice checks it against the actual close, and you can ask:

```text
Were the ranges you gave me last month right?
```

## What you can ask {#ways}

Ask for the next day, week or month, for up to five stocks or sectors at once. For a stock, the answer also gives a range for the money traded in it each day.

## Limits {#limits}

- It does not say whether the price will rise or fall, and it gives no price target. In our own test, a stock's own past called the direction right on 51% of days and 50% of weeks.
- It knows past prices only. An earnings report or other news can carry the price further.
- It needs at least 315 daily returns.

## Ask next {#next}

To see whether it moves more than usual now, go on with: [Is Apple more volatile than usual?](performance.md#unusual)

## How it is worked out {#methods}

[One-day range](https://alphalattice.dev/docs/reference/methods/own-past-range.md) · [Ranges over longer horizons](https://alphalattice.dev/docs/reference/methods/range-over-a-longer-span.md) · [Weighted volatility](https://alphalattice.dev/docs/reference/methods/ewma-volatility.md) · [Historical coverage](https://alphalattice.dev/docs/reference/methods/coverage-of-past-ranges.md)
