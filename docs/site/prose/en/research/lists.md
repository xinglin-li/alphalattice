---
title: Choose the list of companies
description: Test a strategy on an index, an industry, companies you name or the most traded.
---

# Choose the list of companies

The list sets which stocks a strategy may buy. It also sets what the strategy is measured against: holding those same companies in equal parts.

```text
Try the same rule on technology companies only.
```

| List | Say | What it holds |
| --- | --- | --- |
| An index | Use the S&P 500 only | The S&P 500, the Nasdaq-100 or the Dow |
| An industry | Technology companies only | The companies of that industry |
| Your own | Only the 50 companies I name | Up to 400 companies, or one fund such as SPY |
| The most traded | The 200 with the most money traded | Chosen each day by the 21 trading days before |

If you name none, the strategy uses the workspace's own list. A first use starts on the Nasdaq-100.

## At least 30 companies {#least}

Ranking a handful of companies says little, so an industry, an index or the largest companies need at least 30 on every day. A list you write yourself may name a single fund, such as SPY held above its average, or two funds the strategy chooses between; the fewer the names, the wider the error of its lead. In the example workspace, six industries have that many today:

| Industry | Companies |
| --- | ---: |
| Technology | 83 |
| Financials | 68 |
| Industrials | 67 |
| Healthcare | 56 |
| Consumer cyclical | 52 |
| Consumer staples | 32 |

Energy has 21. A backtest on it is refused, and the answer says why.

## How the list changes the result {#bias}

- **Your own companies and industries are chosen with today's knowledge.** The companies still here tend to be the ones that did well. That can flatter the strategy and its benchmark alike.
- **An index is exact from the day your workspace first saved it.** Earlier days use that first list, without the companies that had already left. A Nasdaq-100 workspace can look further back day by day.
- **Another list is another test.** It raises the threshold.

The result states these limits before any number.

## The companies on a past day {#past-day}

```text
Which companies were in the Nasdaq-100 on June 30, 2020?
```

The answer comes from the holdings reports of a fund that follows the index, from June 2019 on. For several days, such as every quarter's end, ask for one file. Each row gives the company, the fund's shares and their value, and the day the report was published, about two months after the day it describes.

- To test a rule, use the list at each quarter's end, the days of the reports. Who was in the index was public that day, since a change is announced before it takes effect. The fund's holdings stand in for the index's own list and can differ from it for some days around a change. The fund's shares and values came out about two months later, so a rule that uses them has to ask for what was public on the day.
- On a day between two reports, companies that joined or left in between are not listed. The answer says how many.
- The price per share is of the report's own day, which can be months before the day you ask for. A later split is not taken out.
- The S&P 500 and the Dow are known from the day your workspace first saved them.

## Limits {#limits}

- An index, an industry and the most traded are chosen among the companies the workspace already holds. For a company you name that is not among them, prices are fetched when the strategy is tested, if the workspace network is on.
- If prices are missing for more than a tenth of the list, the backtest does not start and the answer names those companies.
- A Nasdaq-100 workspace cannot switch to another index.
