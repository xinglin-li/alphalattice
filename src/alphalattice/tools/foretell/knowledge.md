# foretell

## How it is used

<!-- use: written from tool.json -->
How far may it move next, and how sure is that?
接下来波动多大，在什么范围？

`alphalattice analyze foretell <names> [--ahead]`

It answers:

- Where might Apple trade tomorrow?
- How much could Nvidia move over the next month?
- Were the ranges you gave me last month right?
- What range might the price stay in over the coming week?
- 苹果明天大概什么价位？
- 英伟达下个月会波动多大？
- 你上个月说的波动，估得准吗？
- 未来一周价格大致会落在什么区间？
<!-- /use -->

## What its answer means

The range is where the return ends 8 times in 10, from the last stored close to the close of the day under `settles`, dividends put back in. The price beside it is that return put on the last close.

Its swing is a running average of the squared daily returns, in which each earlier day fades by 0.94, begun over 63 sessions. Those numbers are the risk model's; its returns are not, since the book trades at the open and this counts from close to close.

A day's range takes its two ends from the share's own last 252 sessions, each measured against the swing known the evening before. Over a longer span the ends move towards those of the normal curve, since a sum of many days comes to look like one: the own ends keep a weight of one over the root of the sessions.

`held_before` looks back over the last ten years, or as far as prices are held here, in spans that do not overlap. Each range there is worked out from the days before it alone, and marked as one said here is: by the return of what was bought at its start and left. `held_since` says how the ranges said here did, once the market had settled them. A share with no close on the settling day is marked at its first within five sessions. A range is kept only until the market opens again after the close it starts from: people ask most on wild days, and a record filled on those would tell less than the truth of the method. Asked for later, it is answered, and the answer says why it is not kept. Asked again the same day, it is the range that was kept, even where a price has been corrected since. It is kept under the listing, so a new symbol keeps its record.

The way of working it out is named under `method`, and kept with each range, so that a second way can be judged beside it by the marks alone.

The money traded is the same running average over the log of each day's amount.

Measured on the 470 companies of today's list over ten years, in spans that do not overlap, a range said to hold 80% of the time held 79% of the days, 79% of the weeks and 79% of the months.

**A file of your own** stands where a name does: `prices.csv`, or `prices.csv:close` for one column and `prices.csv:NVDA` for one symbol, a CSV or a Parquet with a column of days. 自己的 CSV 或 Parquet 文件可直接写在名称的位置。 Its close, what an account was worth or what each row returned is read, and `own_file` says which column, in what unit, how far apart its rows stand and what was left out. It needs a row a day. Its range counts from the file's own last day, and nothing of it is kept, so it is never marked later.

## When it deceives

- **A direction.** The range leans to neither side by design; its middle is no forecast of a rise or a fall.
- **News that has a date.** A quarter's report moves a share further than its quiet days say, and the range does not know the date.
- **A new listing.** With few days behind it a share has few ranges to look back on, and under 315 daily returns it gets none.
- **A split or a dividend.** The range is of the return, so neither moves it; the prices beside it are in shares of the day they were said.
- **The end of a calm.** The swing follows the days that were. After a long calm the first storm ends outside, and several such days come together.
- **Two in ten.** A range that failed once was not wrong; one that holds far more or far less than 8 in 10 over many is.
- **Many names at once.** Shares fall together, so ten ranges can fail on one day.
