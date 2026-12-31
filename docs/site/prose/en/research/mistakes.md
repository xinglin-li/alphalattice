---
title: Common mistakes
description: Eight ways to make a result look better than it is, and what to say instead.
---

# Common mistakes

Each of these makes a result look better than it is. Every section sets what goes wrong beside what to say instead.

## Report only the best version {#best}

| Goes wrong | Say instead |
| --- | --- |
| Try eight versions and tell me the best result. | Try eight versions, list every result and judge them as eight tests. |

Take eight unrelated versions that are worth nothing. If each is held to the threshold for one test, the chance that at least one passes is about 34%. AlphaLattice counts each version once for each first day it is judged from, when its test first starts there, along with those your agent says it compared in scripts. A version is the file, the saved table rows it reads and the list. A check on made-up days adds none. See [Compare many versions](versions.md#bar).

## Test the past on today's list {#today}

| Goes wrong | Say instead |
| --- | --- |
| Test the past eight years on today's S&P 500 companies. | Test it on the Nasdaq-100 as it stood on each day. |

Today's list leaves out the companies that left and includes others years before they joined. We ran one simple rule both ways. On today's list it led by about 14 points a year. Counting only companies already in the index, it led by about 3.

## Change two things at once {#two}

| Goes wrong | Say instead |
| --- | --- |
| Hold only 10 stocks and trade monthly. | First change only the number of stocks. Then try monthly trading by itself. |

One change can also bring another with it. If no stock may exceed 5%, holding 10 stocks invests at most half the money. The difference you see may come from the cash.

## Leave out trading costs {#cost}

| Goes wrong | Say instead |
| --- | --- |
| Switch to the highest-ranked stocks every day. | Triple the trading costs and see whether it still leads. |

A strategy that turns over 20 times a year pays about 2% a year when each purchase and sale costs 0.05%. At 0.15%, it pays about 6%.

## Keep tuning on the same years {#tuned}

| Goes wrong | Say instead |
| --- | --- |
| Keep changing the settings until it passes. | Decide how many versions to try, then draw the conclusion. |

A rule changed often enough fits its own past and little else. AlphaLattice keeps the most recent year out of every backtest and first uses it when you put a strategy to work.

## Use figures before they were public {#early}

| Goes wrong | Say instead |
| --- | --- |
| Use full-year 2025 profits to pick stocks for the start of 2025. | On each day, use only the reports already public that day. |

A full year's profit is usually published the year after. AlphaLattice keeps the time each company figure became public. A filing accepted after the close counts from the next trading day.

## Count overlapping days as separate evidence {#overlap}

| Goes wrong | Say instead |
| --- | --- |
| Ten years give over two thousand observations, so the result is certain. | How many periods are left if none may overlap? |

If you look at the next 21 trading days from every day, neighboring periods share 20 of them. Out of 2,473 starting days, only about 118 periods do not overlap. AlphaLattice groups neighboring days before it estimates the standard error.

## Pick a stock after it has risen {#after}

| Goes wrong | Say instead |
| --- | --- |
| This stock tripled in three years. Is it better than its peers? | Since the day I picked it, has it done better than its peers? |

A stock picked because it rose will win any comparison over the same years. Count from the day you picked it. See [Which did better](../ask/compare.md#limits).
