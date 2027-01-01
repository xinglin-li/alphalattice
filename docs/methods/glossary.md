# Glossary

The words of the Workbench and the reports, each explained in one sentence and linked to its method.

The Workbench, the reports and your agent's answers use the same words, each with one meaning. A word leads to how it is worked out, or to where it is used.

```text
What does "undetermined" mean?
```

## Returns


| Word | Meaning | Shown on |
| --- | --- | --- |
| [Excess](../reference/methods/strategy-lead.md) | The return of a strategy less the return of its benchmark over the same days. | Strategies, <br>Backtests |
| [Annual excess](../reference/methods/strategy-lead.md) | The average daily excess, stated for a year of 252 trading days, after trading costs. | Backtests, <br>Research log |
| [Benchmark](../guide/strategy-lead.md) | What a result is compared with. A test uses the same list held in equal amounts, and the daily record also shows the S&P 500. | Strategies, <br>Backtests |
| [Equal-weight benchmark](../reference/methods/strategy-lead.md) | The same amount of money in every company of the list. A strategy that cannot beat it gains nothing by choosing. | Backtests |
| [Sharpe](../reference/methods/sharpe-ratio.md) | Return per unit of volatility over a year. Higher means more was earned for the same ups and downs. | Backtests |
| [Annual turnover](../research/mistakes.md) | How many times over a portfolio is replaced in a year. At 1, all of it has been sold and bought anew once. | Backtests |
| [Trading cost](../research/mistakes.md) | What is taken from the return for each purchase and sale. A test takes 0.05% of the amount traded. | Holdings |


## Tests


| Word | Meaning | Shown on |
| --- | --- | --- |
| [Backtest](../research/strategy.md) | A strategy's rules replayed over past days, with only what was known on each of them. | Backtests |
| [Version](../research/versions.md) | One exact form of a strategy. Any change makes another version, and every version tested is counted. | Backtests |
| [t value](../guide/strategy-lead.md) | A result divided by its standard error. The further from zero, the harder it is to explain by chance. | Backtests, <br>Factor tests |
| [Standard error](../reference/methods/block-error.md) | How far an average may lie from the true value because the sample is limited. |  |
| [Threshold](../reference/methods/bar-for-tries.md) | The t value a result must exceed to pass. It rises with every further version or factor tested. | Backtests, <br>Factor tests |
| [Passed](../guide/strategy-lead.md) | The result exceeds its threshold, and no other test takes it away. | Backtests, <br>Factor tests |
| [Failed](../guide/strategy-lead.md) | The evidence is not strong enough to rule out chance. It does not prove that the idea is worthless. | Backtests, <br>Factor tests |
| [Undetermined](../guide/strategy-lead.md) | The figure is high enough, but the data cannot support a verdict, as when today's members are tested on the past. | Backtests, <br>Factor tests |
| [Insufficient sample](../guide/strategy-lead.md) | Too few trading days could be tested for a verdict. A strategy needs at least 504, not counting its first year and the latest one. | Backtests, <br>Models |
| [Out of sample](../positions/own-strategy.md) | The trading days after a file last changed. It could not have been fitted to them. | Backtests |
| [Prior confidence](../reference/methods/chance-score.md) | The probability of success stated before the test. It is recorded and cannot be changed afterwards. | Research log |
| [Survivorship bias](../research/mistakes.md) | Testing on companies that are still here leaves out those that failed, and makes the past look better. | Backtests |
| [Look-ahead bias](../research/mistakes.md) | A test that uses a figure before it was public. Its result could not have been had at the time. |  |


## Factors and models


| Word | Meaning | Shown on |
| --- | --- | --- |
| [Factor](../research/factors.md) | A number worked out for each stock each day, such as its return over the past year. | Factor tests |
| [IC](../reference/methods/rank-correlation.md) | How well the order of a score agrees with the order of later returns, from -1 to 1. Useful factors often reach only a few hundredths. | Factor tests, <br>Models |
| [Return by decile](../reference/methods/sorted-groups.md) | Stocks sorted by score into ten groups, with the average later return of each. | Models |
| [Momentum](../examples/momentum-trials.md) | The tendency of stocks that rose over the past year to go on doing better for some months. | Factor tests |
| [Universe](../research/lists.md) | The list of companies a study chooses from: an index, an industry or your own list. | Research log, <br>Holdings |


## Risk


| Word | Meaning | Shown on |
| --- | --- | --- |
| [Volatility](../reference/methods/annualized-volatility.md) | How widely daily returns spread around their average, stated for a year. | Backtests, <br>Risks |
| [Drawdown](../reference/methods/maximum-drawdown.md) | How far the value stands below its highest point so far. | Strategies, <br>Backtests |
| [Max drawdown](../reference/methods/maximum-drawdown.md) | The largest fall from a high to a later low. | Strategies, <br>Backtests |
| [Beta](../reference/methods/market-beta.md) | How much a portfolio moves on average when the index moves by 1%. | Risks |
| [Value at risk (VaR)](../reference/methods/value-at-risk.md) | A daily loss that is exceeded on about one day in twenty. | Risks |
| [Expected shortfall (ES)](../reference/methods/expected-shortfall.md) | The average loss on the worst day in twenty. | Risks |
| [Equivalent independent holdings](../reference/methods/diversification-ratio.md) | How many unrelated stocks would spread the risk as well. Fifty companies that move together may count as few. | Risks |
| [Effective directions](../reference/methods/principal-directions.md) | Over how many separate causes the risk is spread. Near 1, nearly all of it is the market. | Risks |


## Positions and reviews


| Word | Meaning | Shown on |
| --- | --- | --- |
| [Rebalance](../positions/daily-update.md) | The purchases and sales that bring the holdings to what the strategy now asks for. | Rebalance |
| [Committee](../positions/review.md) | Several agents that question the holdings from different sides and give one opinion. It changes no position. | Report, <br>Team |
| [Evidence](../record/log.md) | The filing, figure or test that a statement rests on. Every one can be opened. | Research log, <br>Report |
| [Lessons](../record/lessons.md) | What a finished study found, with the tests behind it. The next similar study reads it first. | Experience |


For any other figure, see the [list of methods](../guide/handbook/methods.md). The symbols in the formulas are under [Notation](notation.md).
