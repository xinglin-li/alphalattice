---
title: Which did better, and is it real?
description: Compare returns over the same days, and test whether the difference could be chance.
---

# Which did better, and is it real?

```text
Did JPMorgan really do better than Bank of America?
```

It is too early to say. JPMorgan led over one year and over ten, but the ten-year gap may still be chance.

> 2025-12-23 to 2026-12-24, 252 sessions: JPMorgan Chase returned -2.6%; Bank of America returned -13.3%. Over all 2514 sessions they share, from 2016-12-22: Bank of America was behind JPMorgan Chase by 4.8 points a year, margin in points: ±4.2: not told apart from luck; at this lead it would take 20 years more to tell.

The answer covers two periods:

| Period | Result | What it tells you |
| --- | --- | --- |
| Last 252 trading days | JPMorgan -2.6%, Bank of America -13.3% | Which one returned more this year |
| All 2,514 trading days | 4.8 points a year apart | It takes 8.3 points to rule out chance |

The 8.3 points are about twice the margin of 4.2, which is the standard error. A smaller gap may still be chance.

## Read the answer {#read}

| Verdict | Meaning |
| --- | --- |
| Better, or worse | The difference is larger than chance usually gives |
| Not told apart | The difference may be chance. The answer estimates how many more years it would take to tell |
| Too few sessions | The two share fewer than 504 trading days, about two years |
| Cannot be told | The one ahead is a strategy tested on today's companies, so its past looks better than it was |
| No verdict here | One of them is a strategy file that was tested. This comparison does not count the versions tried, so read [the file's own verdict](../guide/strategy-lead.md) |

By default the verdict uses every day the two share. When you give a starting date, the test starts there too.

## What you can ask {#ways}

Name both dates to compare returns and test the difference over that period. With only an ending date, the returns cover up to 252 trading days, and the long comparison uses all the days the two share up to that close.

| To know | Say |
| --- | --- |
| Which of several did better | Which of JPMorgan, Bank of America and Wells Fargo has done best over three years? |
| Whether your strategy leads the market | Did my strategy really do better than the S&P 500? |
| Which one moves more | Which swings more, Nvidia or Tesla? |

You can compare two to five at once. The more you compare, the larger a lead each one needs.

## Two shares in different markets {#markets}

```text
Which returned more this year, 7203.T or Ford?
```

Name one share from each market, by its symbol. Hong Kong, Shanghai, Shenzhen, London, Tokyo and New York can be compared, since 0.3.4.

- **Each return is given twice**, in the share's own currency and in US dollars. If a day's exchange rate is missing, the dollar figure is left out.
- **The closes are paired by the hour.** Each close of the first share meets the latest close of the second that was known by then. The markets close at different hours, so moves on the same date did not happen together.
- **The answer gives no verdict** on whether the difference is more than chance.

## Limits {#limits}

- It does not say which will do better next.
- Picking a stock because it has already risen tilts the comparison in its favor. Count from the day you chose it.
- A strategy file is compared once it has been tested, over the days of its test. Beside the S&P 500 it gets both returns and no second verdict: [its own verdict](../guide/strategy-lead.md) stands. One tested on another country's exchange cannot be compared here.
- Under 60 trading days in common, the two are not compared. Under 504, you see the returns and get no verdict.

## Ask next {#next}

To see whether the two banks move together, go on with: [How closely do JPMorgan and Bank of America move together?](moves-with.md#ways)

## How it is worked out {#methods}

[Test for a difference in returns](https://alphalattice.dev/docs/reference/methods/lead-between-two.md) · [Total return](https://alphalattice.dev/docs/reference/methods/total-return.md) · [Annualized volatility](https://alphalattice.dev/docs/reference/methods/annualized-volatility.md)
