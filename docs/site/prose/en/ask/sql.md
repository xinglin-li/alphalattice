---
title: Ask the data in SQL
description: One read-only query over the prices, factor values, companies, index members, filings and figures on your computer.
---

# Ask the data in SQL

```text
How many companies on my list are in each sector?
```

Your agent turns the question into a query. You can also write one yourself:

```sql
SELECT sector, count(*) AS companies
FROM price
WHERE day = (SELECT max(day) FROM price)
GROUP BY sector
ORDER BY companies DESC
```

| Sector | Companies |
| --- | ---: |
| Technology | 83 |
| Financial Services | 68 |
| Industrials | 67 |
| Healthcare | 56 |
| Consumer Cyclical | 52 |

These are the first five rows from the example workspace.

## The tables {#tables}

| Table | One row for |
| --- | --- |
| `price` | A company on a trading day |
| `company` | A company |
| `member` | A company's time in an index |
| `filing` | An SEC filing |
| `figure` | A reported figure and its period |
| `factor` | A company's factor values on a trading day, as this workspace uses them |

Your own past studies can be queried too. Data you add from another source stands in tables of its own.

## Take a table with you {#export}

```text
Save ten years of daily closing prices for Apple and Microsoft to a file.
```

The answer shows at most 1,000 rows. If there are more, it gives the total and saves the complete market-data table as a file in the workspace when it fits the five-million-row limit. The answer names the file and its columns. If the count or file cannot be completed, the preview is still shown. A new export uses an available filename. Research history is available in the preview; it stays out of the file.

In the terminal, `data ask --sql` takes one SELECT. `data take --sql` saves the result of the same query to a file.

## Limits {#limits}

- A query only reads. It cannot change data, open a file or reach the network.
- One query at a time, up to 8,192 characters.
- To bring prices up to date, ask your agent to update the data.

## Ask next {#next}

For an answer in words, go on with: [How has the technology sector done over the past year?](performance.md)
