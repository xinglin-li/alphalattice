# compare

## How it is used

<!-- use: written from tool.json -->
Which did better, and is the difference real?
谁表现更好，差异是否显著？

`alphalattice analyze compare <names> [--since] [--until]`

It answers:

- Did my strategy really do better than the S&P 500?
- Here is my broker's statement, did I beat the market?
- Which swings more, Nvidia or Tesla?
- From 2024-04-01 through 2024-09-30, which gained more in its local currency, Vodafone in London or Verizon in New York? Does converting both returns to US dollars reverse the order?
- Between two funds, which returned more over the same period?
- Which ETF did better in those years?
- Of these funds, which is the better one?
- 我的策略真的比标普 500 好吗？
- 这是我的对账单，扣掉入金和出金，我的收益率跑赢大盘了吗？
- 英伟达和特斯拉，谁的波动更大？
- 2024 年 4 月 1 日至 9 月 30 日，伦敦上市的沃达丰和纽约上市的威瑞森，按各自本币计算哪只涨得更多？都换算成美元后，收益排名是否改变？
- 两只基金在同一段时间里，哪只收益更高？
- 这两只 ETF 哪只表现更好？
- 这几只基金里哪只更好？
<!-- /use -->

## What its answer means

An explicit end date is `until` (the `--until` option in the terminal). The answer names its last date first. If the market was closed that day, it uses the previous close.

Which gained more, Apple or Microsoft, from March 1 to July 31, 2025? 2025 年 3 月 1 日至 7 月 31 日，苹果与微软哪只涨得更多？

What each came to is told for the last 252 sessions, as every tool here tells it, and the leads for all the days the names share, since a difference takes years to show. With a day named, everything counts from that day. A day counts where all the names have a price on it and on the one before. Dividends are put back in, and a strategy's days are after its costs, which the answer says: the book at work and a strategy's newest backtest may bear different ones, and that alone can set them apart. With the book or a strategy among the names, everything counts from open to open.

`lead_a_year` is the mean of the daily differences from the first name, as a yearly rate. Its error is how far that mean would move had the same months come in another order: days that follow each other are kept together, 21 at a time, as a strategy file's verdict does it. Under 252 sessions the lead is told for its days and never as a yearly rate.

The word says whether luck alone could have made the lead. It is `better` or `worse` when the lead is larger than `lead_needed`, whichever way it goes, and `lead_needed` aims at luck calling any of the names either five times in a hundred. With more names each needs a larger lead, since one of five looks good by luck more often than one of two. What was asked before is not counted. Under 504 sessions there is no word: `too short`. Where the one ahead is a strategy tested on today's companies, the word is `cannot be told`, as its own scorecard says it.

`more_years` is how long it would take to tell the two apart if the lead and the swings stay as they are. An error halves when the years are four times as many, so a small lead takes decades. Of 470 large companies over ten years, 94 pairs in 100 are not told apart, and that is a finding, not a failure.

Two yearly returns with nothing behind them, such as "A made 18% and B 15%", cannot be compared. Ask how long both ran, and on which days.

**A file of your own** stands where a name does: `prices.csv`, or `prices.csv:close` for one column and `prices.csv:NVDA` for one symbol, a CSV or a Parquet with a column of days. 自己的 CSV 或 Parquet 文件可直接写在名称的位置。 Its close, what an account was worth or what each row returned is read, and `own_file` says which column, in what unit, how far apart its rows stand and what was left out. Beside a record with a row a week or a month, everything is told over its rows: the name's own weeks or months stand beside it, and a fall between two rows is not seen.

## When it deceives

- **A thing chosen for its past.** A share is often asked about because it rose. Its lead was picked from many, so it is larger than it will be, and the word does not know it.
- **The average day beside the money.** A lead is of the average day. Of two with the same average, the one that swings more leaves its holder with less, so a small lead and the returns can disagree. The answer says when they do.
- **An error narrower than it should be.** When one thing leads for a year or more and then trails, months kept together do not hold all of it, and luck is called better two to three times too often.
- **A strategy tested on today's companies.** They stand in years before they joined the list, and those that left are missing, so its past looks better than it was. The answer says so.
- **A judged strategy file.** It gets no word, whatever it stands beside. It was chosen among versions, and this comparison counts none of them: of forty made-up versions that knew nothing, each made from the best before it, the best led the first by more than luck gives two in 93 searches of a hundred. Beside another file or a share its lead is told with the error; beside the index, only what each returned, how much it swung and how far it fell. Its own judge has said whether it beats luck, with the versions counted and set against the files before it.
- **The closed year.** Beside a judged file everything is read to the last day it was judged on, since the latest year stays closed until it is put to work. The answer names the day.
- **A Sector.** Its return is that of equal parts bought once and left; its lead is of equal parts each day. A company with no price on a session stands at its last one until the next, as in every index.
- **What it leaves out.** A lead does not say why, nor that it goes on, nor what a person should hold.
