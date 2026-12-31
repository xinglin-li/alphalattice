# look

## How it is used

<!-- use: written from tool.json -->
How has it done, and how does it move?
它表现如何，波动多大？

`alphalattice analyze look <names> [--since] [--amount] [--until]`

It answers:

- If I had put $10,000 in Microsoft three months ago, what is it worth?
- What was the last close of a share listed in Hong Kong?
- Here is my account's statement: how has it done, with my deposits left out?
- Is Nvidia more volatile than usual?
- What would $25,000 put in the Utilities sector at the close on 2024-04-01 have been worth at the close on 2024-09-30?
- Is a day like today's rare for this share?
- Show gold and crude oil side by side.
- How much has my own portfolio made this year?
- 三个月前买一万美元微软，现在值多少？
- 某只港股上一个交易日收盘价是多少？
- 这是我的账户对账单，扣除存款后收益怎么样？
- 英伟达最近的波动比平时大吗？
- 若于 2024 年 4 月 1 日收盘时在公用事业行业组合投入 25,000 美元，至 9 月 30 日收盘的价值是多少，其间最大回撤是多少？
- 今天的涨幅对它来说罕见吗？
- 把黄金和原油放在一起看看走势。
- 我自己的组合今年赚了多少？
<!-- /use -->

## What its answer means

An explicit end date is `until` (the `--until` option in the terminal). The answer names its last date first. If the market was closed that day, it uses the previous close.

How much did Nvidia gain from May 1 to September 20, 2025? 英伟达从 2025 年 5 月 1 日到 9 月 20 日涨了多少？

A return counts from the close of the day named, or of the last session before it; with no day named, it is over the last 252 sessions, or all there are of a younger share. `return_this_year` counts from the last close of the year before, whatever was asked. With the book or a strategy among the names, everything counts from open to open instead, beginning at the first open after that close, and the volatility and the deepest fall are those of the opens. `basis` says which. `return` puts every dividend back in on the day it was paid, `return_by_price` leaves them out, and `index_return` is SPY over the same days with its dividends.

The volatility is the spread of daily returns over the last 252 sessions, as a yearly rate; its error allows for returns that have more large days than a normal curve. The deepest fall runs from the highest close to the lowest one after it. An opened company's page shows the same two figures.

`last_day_stands` is the part of its days that returned less than its last one: 0.99 is a rise only one day in a hundred beats, 0.01 a fall only one in a hundred exceeds.

`mean_of_worst_months` is the mean of the worst twentieth of its whole months, so it says what a bad month has cost, where `worst_month` says what the worst one did.

A Sector is a dollar put in equal parts in its companies at the start of each span and left. A strategy's days are after its costs, and the answer says what they are: `strategy:<name>` reads its newest backtest, or the days a file in `strategies/` was judged on, `book` the one at work, and the two may have been run at different costs.

**A file of your own** stands where a name does: `prices.csv`, or `prices.csv:close` for one column and `prices.csv:NVDA` for one symbol, a CSV or a Parquet with a column of days. 自己的 CSV 或 Parquet 文件可直接写在名称的位置。 Its close, what an account was worth or what each row returned is read, and `own_file` says which column, in what unit, how far apart its rows stand and what was left out. Rows a week or a month apart give the return, the falls and the months; what is reckoned from day to day is under `lacks`.

## When it deceives

- **A few weeks of return.** With a yearly volatility of 30%, a quarter moves by 15% either way by luck alone.
- **The past as a limit.** The worst month so far is the worst of those there are; ten years hold few bad ones.
- **Volatility as danger.** It counts a rise as much as a fall, and it is taken over one year, which may have been calm.
- **Today's list.** A Sector made of today's companies leaves out those that failed or were bought (survivorship bias: Brown, Goetzmann, Ibbotson and Ross, Review of Financial Studies, 1992).
- **A backtest beside a price.** A strategy was chosen after its past was known; a share was not.
