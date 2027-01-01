# gap

## How it is used

<!-- use: written from tool.json -->
Does the gap between two prices close again?
两个标的之间的价差会收敛吗？

`alphalattice analyze gap <pair>`

It answers:

- Do two stocks come back together after the spread between them widens, as in pairs trading?
- How long does the gap between KO and PEP take to halve?
- Did the gap between GLD and IAU keep closing at the old ratio?
- 两只股票的价差拉大之后还会收敛吗？这是配对交易的前提。
- KO 和 PEP 的价差通常多久会缩小一半？
- 按照原来的比例，GLD 和 IAU 的价差后来还会收敛吗？
<!-- /use -->

## What its answer means

**Engle–Granger.** The first half of the common adjusted closing prices sets a constant and a ratio. The ratio is the coefficient of the second log price when fitting the first, so the order matters. The gap is the first log price less the fitted value. It takes at least 756 common sessions. The tests use statsmodels `coint`, `adfuller` and `kpss` at 5%. The gap returns when Engle–Granger and ADF reject their null hypotheses and KPSS does not reject level stationarity. No agreement for return gives the negative result when all three disagree with return. Mixed results are inconclusive. Prices that move too closely can leave Engle-Granger unavailable. The answer names that missing test and is inconclusive. KPSS p-values at the ends of its reference table are bounds.

**Half-time.** A first-order fit on successive sessions estimates the number of sessions for the remaining gap to halve. Its confidence interval uses the 95% interval of the first-order coefficient. Where that interval includes a gap that persists, the upper half-time is unbounded. A fitted coefficient outside zero to one gives no half-time.

**The later years.** The first ratio and usual swings stay fixed. Later days are expressed in the earlier gap's standard deviations. The answer counts days over two standard deviations and later episodes that close by crossing the center within three half-times. The share excludes episodes without enough observed follow-up to judge them. The first-half verdict uses its own dates. A break is flagged when an excursion from the fitted center lasts at least three half-times, or 63 sessions if there is no half-time. The clock starts at the first observation beyond two standard deviations and stops at the center crossing. A narrowing without a crossing keeps the clock running, and a later crossing keeps any break already observed.

**A file of your own** stands where a name does: `prices.csv`, or `prices.csv:close` for one column and `prices.csv:NVDA` for one symbol, a CSV or a Parquet with a column of days. 自己的 CSV 或 Parquet 文件可直接写在名称的位置。 Its close, what an account was worth or what each row returned is read, and `own_file` says which column, in what unit, how far apart its rows stand and what was left out. It needs a row a day, and either side or both may be a file.

## When it deceives

The prices include dividend and split adjustments. The history must have at least three years in common. Unusable sessions in the overlap are counted and omitted, and one tenth missing makes the question unanswerable. The fit assumes a stable ratio and a pair chosen before seeing the data. Picking names after seeing a chart or checking many combinations makes a clear-looking result easier to find by chance.
