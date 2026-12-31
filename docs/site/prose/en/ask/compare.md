---
title: Which did better, and is it real?
description: Compare returns over the same days, and test whether the difference could be chance.
---

# Which did better, and is it real?

```text
Did JPMorgan really do better than Bank of America?
```

It is too early to say. JPMorgan led over one year and over ten, but the ten-year gap may still be chance.

> 2025-12-29 to 2026-12-30, 252 sessions, dividends included: JPMorgan Chase returned -3.0%; Bank of America returned -13.7%. Over all 2512 sessions they share, from 2016-12-30: JPMorgan Chase returned +363.5%; Bank of America returned +165.0%; Bank of America's average day was behind JPMorgan Chase's by 4.8 points a year, one standard error is 4.2: not told apart from luck; at this lead it would take 21 years more to tell.

The answer covers two periods:

| Period | Result | What it tells you |
| --- | --- | --- |
| Last 252 trading days | JPMorgan -3.0%, Bank of America -13.7% | Which one returned more this year |
| All 2,512 trading days | JPMorgan +363.5%, Bank of America +165.0% | Which one returned more over the whole time |
| The average day of those | 4.8 points a year apart | It takes 8.3 points to rule out chance |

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

## Your own account {#account}

```text
Here is my broker's statement, statement.csv. Did I beat the market?
```

Since 0.3.4, a CSV or Parquet file can stand where a name does. It needs a column of dates and one of what the account was worth. Your agent asks for `statement.csv` beside `SPY`.

- **Money paid in and out is left aside**, so a deposit is no gain. It is read from its own column, or from lines such as `deposit` with an amount. The answer says how much came and went, on how many days, and what the account gained in money.
- **The file does not say when in a day, or a month, a payment came.** So the return is worked twice: as if each payment came before its row's move, and as if after it. You get both. What the account did in between is not in the file. A verdict is given only where the account is valued every trading day and both returns lead to the same one.
- **No exchange rate is guessed.** Where a payment is in another currency than the account, or the account in another currency than the fund beside it, you get the figures and no verdict.
- **Two tellings of the payments are held against each other.** Where a column and the lines do not come to the same, the answer names the days and gives no verdict.
- **A payment that cannot be placed is refused**, with its day: one the account's worth does not bear out, or one on a day with no worth given.
- **What the file is silent of is said**: holdings, fees and dividends. A fee billed from elsewhere is not in the figures.

If the file tells of no payments, they cannot be left aside. The answer says so, and names the days on which the worth leaps.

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
