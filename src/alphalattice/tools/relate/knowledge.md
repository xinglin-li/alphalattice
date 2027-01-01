# relate

## How it is used

<!-- use: written from tool.json -->
What does it move with, and has that changed?
它随什么波动，近期是否变化？

`alphalattice analyze relate <names> [--since] [--until]`

It answers:

- Does Union Pacific move with other railways or with the whole market?
- How much does Nvidia fall on the market's worst days?
- After accounting for the market and the energy sector, how much more of Exxon's daily moves did the Utilities Select Sector fund explain from 2024-04-01 through 2024-09-30?
- 联合太平洋的股价更像铁路同行，还是更像整个市场？
- 大盘大跌的那几天，英伟达平均跌多少？
- 在计入大盘和能源行业后，2024 年 4 月 1 日至 9 月 30 日，公用事业行业 ETF 还能解释埃克森美孚多少日收益波动？
<!-- /use -->

## What its answer means

An explicit end date is `until` (the `--until` option in the terminal). The answer names its last date first. If the market was closed that day, it uses the previous close.

How closely did Nvidia move with the market from July 1 to December 31, 2024? 2024 年 7 月 1 日至 12 月 31 日，英伟达和大盘的走势有多接近？

The first name is set beside the market (SPY), then its own Sector with the company itself left out, then up to three more names in the order given. `adds` is how much more of its daily moves is explained as each one joins, so what two of them share is counted once, for the one that comes first. `explained` is all of them together; the rest is its own.

**Most alike or moves most?** `correlation` says how alike two things' days are, and `slope_alone` how far one moves when the other does. A quiet share can follow the market closely and a wild one loosely, so "which moves most with the market" is a slope and "which moves most like it" a correlation.

`slope_alone` on SPY is the usual beta. `slope` is the same with the others held still. Beside its Sector, most companies' slope on the market is near zero or below, since the Sector carries the market already; the answer's sentence therefore tells `slope_alone`.

An error of a slope allows for days that are alike when they follow each other and for spells of large swings (Newey and West, Econometrica, 1987). `slope_change` sets the last 63 sessions against the 252 before them, and its error is of the difference itself. A change within two of its errors is one luck often makes.

`on_its_worst_days` is what it returned on the market's worst twentieth of days, on average. It answers "how much does it fall when the market falls hard", and it rests on few days: `count` says how many.

**A file of your own** stands where a name does: `prices.csv`, or `prices.csv:close` for one column and `prices.csv:NVDA` for one symbol, a CSV or a Parquet with a column of days. 自己的 CSV 或 Parquet 文件可直接写在名称的位置。 Its close, what an account was worth or what each row returned is read, and `own_file` says which column, in what unit, how far apart its rows stand and what was left out. It needs a row a day.

## When it deceives

- **Together is not because.** Two things may move with a third that nobody named.
- **The order.** What the market and a Sector share is counted for the market. Named the other way round, the same total would be split another way.
- **A large company is in SPY.** The largest are several parts in a hundred of it each, so a little of their slope is on themselves.
- **One year.** Unless a day is named, the figures are of the last 252 sessions. A slope over ten years averages companies that were different then.
- **Today's list.** A Sector is made of today's companies, so those that failed or were bought are missing.
