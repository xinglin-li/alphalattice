# How we research, and how we test
Last checked: 2026-12-28 against 0.3.2 at develop `e5f3c4c038c120edbfb99fdb39c70891249d7461`

[中文](https://alphalattice.dev/docs/zh/guide/handbook/methods/)

A number is worth what its making is worth. This page says what AlphaLattice does at each step and which way of fooling yourself it guards against. Every line links to the code that does it.

In five lines:

- **The more you try, the higher the bar.** Every strategy tried is counted, and the one you pick has to beat the best that luck alone would give among that many.
- **Only what was known that day.** Prices stand as of the close of the day a decision is made. A filing counts from the time the SEC accepted it, and each review says how late it read.
- **Measured against doing nothing.** Each strategy is compared with simply holding the same list, after the same costs.
- **Overlapping days are not counted twice.** Errors are estimated over blocks of 21 days, longer for a model that looks far ahead, so many days do not look like much evidence.
- **"We cannot tell" is an answer.** A result no different from luck says so.

## Find a testing method

Ask `alphalattice lookup "When should I use a paired t test or a block bootstrap?"` before
designing a comparison. The `method` entry names the test's assumptions, what its result supports
and which commands can help, if any. The Workbench shows Testing methods under Knowledge in
Plugins. Both read the [packaged catalog](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/known.py).

## Data

| What | How | What it guards against |
|---|---|---|
| Members by date | On the Nasdaq-100 a strategy file is judged on the [companies the index held on each day](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/membership.py). Anything read on today's list says that it carries survivorship bias, and what would have passed there reads Undetermined | Seeing only the companies that lived |
| When each figure became public | A day's decision takes prices as of that day's close. A review takes a filing by the time the SEC accepted it, and in the data `known_day` is the first session whose close could have used it. A review says up to what hour it read | Looking ahead |
| Dividends and splits | Prices are kept on the split basis they came in; dividends and later splits are [worked out here](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/publication/projection.py), and a spin-off is not taken for a split | A dividend read as a fall |
| Doubtful prices | Jumps close to a split ratio, and jumps of five times or more, are [held back before use](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/price_integrity.py) | One wrong price spoiling a factor |

## Factors (53 come with it)

| What | How | What it guards against |
|---|---|---|
| Prepared before they are compared | Extremes [cut, compared inside a sector, then standardized](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/quant/cross_section.py) | A few shares or one sector deciding the result |
| Scored every day | [Rank correlation](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/rank_correlation.py) between the day's factor and the return that followed | A few lucky days |
| Errors that allow for overlap | [Newey–West](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/screening_statistics.py) | A t value that is too high |
| All 53 judged together | Benjamini–Yekutieli; the page prints [the t each one had to reach](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/factor_page.py) | Test enough and something looks good |
| The sign is set on training years | Later years [only test it](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py) and never flip it | Choosing the direction after seeing the answer |
| Repeats are found | Factors are [grouped by how alike they rank](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/redundancy.py) | Counting one thing twice |

## Models

| What | How | What it guards against |
|---|---|---|
| Examined on years it never saw | Trained on three years, tested on the next, [with a gap between](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/experiments/policies.py) | The answer leaking into the training |
| Compared with the simple way | A [Diebold–Mariano test](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/return_model_statistics.py) against the historical average | Complicated and no better |
| Days that share their returns count together | The error of a ranking keeps [a month of sessions together](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py), or four times as many as the model looks ahead where that is more; on fewer than four such runs, or two years, nothing is said | A t value that is too high, and luck called skill |
| Several candidates judged together | [Holm's correction](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/viability.py) | The best of several by luck |
| Watched for fading | The last six months against the time before; [a fall beyond twice its error](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/record.py) is marked | An old record hiding a weak present |
| Checked after each training | A new fit has to stand [within the range of earlier fits](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/stability.py) | A training run that went astray |

## The book and its risk

| What | How | What it guards against |
|---|---|---|
| Changed in parts | The book is [split into parts](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/policies/tranche_book.py) and one is due each day; a company enters in the top 35 and leaves only below rank 70 | Trading so often that costs eat the gain |
| Volatility and correlation | [One factor for each Sector](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py): the Sectors' returns over 504 sessions, each day counted alike, give the correlations, and each company keeps a part of its own. Its present volatility, where recent days weigh more (0.94 a day), sets the scale | Too little data, and correlations that are noise |
| Where the risk comes from | [Split](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py) into what the Sectors carry together and what each company carries alone | A book that looks spread out and is one bet |
| Held to account | Expected against [realized variance](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py) | A risk model that is always too low |

## Backtests and the verdict

| What | How | What it guards against |
|---|---|---|
| Traded at the open, valued at the close | Holdings [drift with prices](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/engine.py), and each trade pays its cost | Pretending to trade at a price nobody could have |
| Costs on every trade | A strategy file pays [5 basis points a side](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py); a portfolio study is worked out [at 5, 10 and 20](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/contracts.py) | A gain that a little cost removes |
| Said at two and three times the cost | [The excess left](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py), with its error, beside every verdict that has two years or more | An excess that only cheap trading carries |
| Against holding the list | The same days and [the same costs](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_judge.py) | Taking a rising market for skill |
| A bar that rises with the tries | [Šidák's adjustment](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py) for the number of files tried. It aims at letting one through by luck five times in a hundred; on made-up returns, one file alone passed 4.9 to 6.1 times and the best of twenty 1.0 to 6.5 | One good result in thirty by luck |
| The last year is kept shut | A strategy file is [judged up to a year before the newest price](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/runtime/strategy_day_export.py), and the data exported for writing one ends there too | Adjusting until it looks right |
| The days since it was written | [Counted for each file](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py), and once two years of them are judged, its excess over them | A past the file was fitted to |
| Asked twice | [The same days in another order](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_run.py) have to give the same answer | A strategy that remembers what it should not |
| The chance is said first | The agent writes its chance of success before the work and is [scored afterwards](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/history_file_results.py) | Having known it all along |

## What we do not do, or not yet

- Market impact and capacity are not computed, so results flatter a very large book.
- The early years of the lists that come with it carry survivorship bias, and the pages say so.
- Attribution of returns, event studies and "since when has it stopped working" are not in this version.
- Nothing here is investment advice. Every figure is a research result.
