---
title: What did the company earn?
description: Twenty figures from a company's SEC reports, each as it was public on the day you ask about.
---

# What did the company earn?

```text
How much did Nvidia earn last quarter, and in the first nine months?
```

| Nvidia, to October 25, 2026 | Quarter | First nine months |
| --- | ---: | ---: |
| Operating income | $77.5 billion | $194.8 billion |
| Net income | $65.3 billion | $183.3 billion |

You get what was public on the day you ask about, before any later correction.

## The twenty figures {#figures}

| Part | Figures |
| --- | --- |
| Income | Revenue, cost of sales, operating income, research, interest, tax, net income, earnings per share |
| Balance sheet | Cash, receivables, inventory, assets, long-term debt, equity |
| Cash | Operating cash flow, capital spending, dividends, buybacks |
| Shares | Diluted shares, shares outstanding |

Each figure carries the period it covers, its unit, the form it came from and the moment it became public.

## What you can ask {#ways}

| To know | Say |
| --- | --- |
| What was known on a day | What was Apple's latest annual revenue as known on March 1, 2025? |
| Whether a figure was corrected | Has Boeing restated its 2024 net income? |
| One figure across a list | Which companies on my list spent the most on buybacks last year? |

For a query you write yourself, the `figure` table holds each reported figure and its period. See [how to query these figures in SQL](sql.md#tables).

## Limits {#limits}

- A company you name is read from the SEC at once, for that question. To read every company on your lists it needs your agreement. They are then read one after another, and an answer says how many are done.
- A figure stands only where the company reported it. A bank, for example, has no inventory.
- A number a company counts in its own way, such as bookings, members or employees, is none of the twenty. It is quoted from [the company's own filings](filings.md#one-company).
- Companies seldom report a fourth quarter by itself. It is worked out as the year less the first nine months, and marked so.
- Figures reported under an earlier SEC number are included. The list of such changes covers the 1,500 largest companies.
- To use figures in a strategy or a test, ask for them by day. Each day then sees only what was public.

## Ask next {#next}

To read the company's own words, go on with: [What do Nvidia's filings say about depending on a few customers?](filings.md)
