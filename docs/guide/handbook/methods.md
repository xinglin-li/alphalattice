# How we research, and how we test
A number is worth what its making is worth. This page says what AlphaLattice does at each step and which way of fooling yourself it guards against. Each row of the method tables links to the code that does it.

In five lines:

- **The more you try, the higher the bar.** Each version of a strategy or a model is counted once for each first day it is judged from, when its test first starts there, along with those your agent says it compared in scripts. A version is the file, the saved table rows it reads and the list. The best one has to beat what luck alone would give the best of that many. A check on made-up days adds none, and a try nobody tells of is not known.
- **Only what was known that day.** Prices stand as of the close of the day a decision is made. A filing counts from the moment it became public, which is the SEC's acceptance time or, where the SEC shows it later, the morning of that day. Each review says how late it read.
- **Measured against doing nothing.** Each strategy is compared with simply holding the same list, after the same costs.
- **Overlap is allowed for in the error, not removed from the average.** Errors are estimated over blocks of 21 trading sessions, or four times a model's look-ahead where that is longer, so many days do not look like much evidence.
- **"We cannot tell" is an answer.** A result no different from luck says so.

## Find a testing method

Ask `alphalattice search docs "When should I use a paired t test or a block bootstrap?"` before
designing a comparison. The `method` entry names the test's assumptions, what its result supports
and which commands can help, if any. The Workbench shows Testing methods under Knowledge in
Plugins. Both read the [packaged catalog](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/known.py).

## Data

| Method | How it works |
| --- | --- |
| Members by date | A Nasdaq-100 strategy uses [recorded membership by date](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/membership.py). Its earliest known list stands in before that record begins. Anything read on today's list says that it carries survivorship bias, and what would have passed there reads Undetermined.<br>This makes the effect of survivorship bias visible. |
| When each figure became public | A day's decision takes prices as of that day's close. A [filing](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/schema/tables/filing_notice.yaml) counts from the moment it became public: the SEC's acceptance time, or six in the morning, New York time, on the day the SEC shows it, where that is later. It is known from the first session whose close came after that moment. A review says up to what hour it read.<br>The cutoff keeps later filings out of earlier decisions. |
| Dividends and splits | Prices are kept on the split basis they came in; dividends and later splits are [worked out here](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/publication/projection.py), and a spin-off is not taken for a split.<br>This keeps dividend adjustments from counting as price losses. |
| Doubtful prices | Jumps close to a split ratio, and jumps of five times or more, are [held back before use](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/price_integrity.py).<br>Quarantine keeps erroneous prices out of factor calculations. |

## Factors (53 come with it)

| Method | How it works |
| --- | --- |
| Prepared before they are compared | Extremes [cut, compared inside a sector, then standardized](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/quant/cross_section.py).<br>This limits the influence of individual shares and sectors. |
| Scored every day | [Rank correlation](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py) between the day's factor and the return that followed.<br>Daily measurements show how consistently the factor ranks future returns. |
| Errors that allow for overlap | [Newey–West](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/screening_statistics.py).<br>The adjustment reduces inflated t statistics. |
| All 53 judged together | Benjamini–Yekutieli; the page prints [the t each one had to reach](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/factor_page.py).<br>The correction allows for the chance of a strong result across 53 tests. |
| The sign is set on training years | Later years [only test it](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py) and never flip it.<br>This keeps test results from influencing the choice of direction. |
| Repeats are found | Factors are [grouped by how alike they rank](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/redundancy.py).<br>Grouping identifies factors that measure the same thing. |

## Models

| Method | How it works |
| --- | --- |
| Examined on years it never saw | Trained on three years, tested on the next, [with a gap between](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/experiments/policies.py).<br>The gap reduces leakage between training and test returns. |
| Compared with the simple way | A [Diebold–Mariano test](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/return_model_statistics.py) against the historical average.<br>The test asks whether the model improves on that baseline. |
| Days that share their returns count together | The error of a ranking keeps [a month of sessions together](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py), or four times as many as the model looks ahead where that is more; on fewer than four such runs, or two years, nothing is said.<br>Blocking accounts for dependence among the returns. |
| Several candidates judged together | [Holm's correction](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/viability.py).<br>The correction accounts for selecting the strongest result among candidates. |
| Watched for fading | The last six months against the time before; [a fall beyond twice the error of the difference](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/record.py) is marked.<br>This flags deterioration that the full historical record can obscure. |
| Checked after each training | A new fit has to stand [inside a Student prediction interval of the earlier fits, with Holm across the checks](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/stability.py).<br>The checks flag unusual results after retraining. |

## The book and its risk

| Method | How it works |
| --- | --- |
| Changed in parts | The book is [split into parts](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/policies/tranche_book.py) and one is due each day; a company enters in the top 35 and stays while it ranks in the top 70.<br>Staggering trades and using separate entry and exit ranks limit trading costs. |
| Volatility and correlation | [One factor for each Sector](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py): the Sectors' returns over 504 sessions, each day counted alike, give the correlations, and each company keeps a part of its own. Its present volatility, where recent days weigh more (0.94 a day), sets the scale.<br>The longer estimation window limits noise in the correlations. |
| Where the risk comes from | [Split](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py) into what the Sectors carry together and what each company carries alone.<br>The decomposition reveals concentrations in shared risks. |
| Held to account | Expected against [realized variance](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py).<br>The ratio shows when the risk model systematically underestimates variance. |

## Backtests and the verdict

| Method | How it works |
| --- | --- |
| Traded at the open | A [portfolio study](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/engine.py) values holdings at the open of the decision day by default, and at the close where a study names the close mark. A strategy file enters at the next eligible open and measures its return through the following eligible open, under the [one-session recipe](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/causal_outcomes/execution/methods.py). Each trade pays its cost.<br>The specified marks keep hypothetical trades tied to eligible prices. |
| Costs on every trade | A strategy file pays [5 basis points a side](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py); a portfolio study is worked out [at 5, 10 and 20](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/contracts.py).<br>These estimates show how sensitive returns are to transaction costs. |
| Said at two and three times the cost | [The excess left](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py), with its error, beside every verdict of two years or more whose scorecard kept its trading.<br>This shows how much excess return survives higher costs. |
| Against holding the list | The same days and [the same costs](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_judge.py).<br>The comparison separates the strategy's excess from gains on the list itself. |
| A bar that rises with the tries | [Šidák's adjustment](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py) for the number of files tried. It aims at letting one through by luck five times in a hundred; on made-up returns, one file alone passed in 4.9 to 6.1 of every hundred runs, and the best of twenty in 1.0 to 6.5 of every hundred.<br>The adjustment accounts for the chance of selecting a strong result from many tries. |
| The last year is kept shut | A strategy file is [judged up to a year before the newest price](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/runtime/strategy_day_export.py), and the data exported for writing one ends there too.<br>Holding back this period limits repeated tuning against the same returns. |
| The days since it was written | [Counted for each file](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py), and once two years of them are judged, its excess over them.<br>The separate result shows performance beyond the history available when the file first appeared. |
| Asked twice | [A sample of 64 of its days](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_run.py) is asked again in another order, and must give the same answers.<br>The replay checks whether answers depend on the order of requests. |
| The chance is said first | The agent writes its chance of success before the work and is [scored afterwards](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/history_file_results.py).<br>Scoring makes the stated probabilities available for calibration. |

## What we do not do, or not yet

- Market impact and capacity are not computed, so results flatter a very large book.
- The early years of the lists that come with it carry survivorship bias, and the pages say so.
- Attribution of returns to single decisions is not in this version.
- What follows a kind of day, such as a sharp fall, can be tested for the stocks of a list. An event study around single dates, with an estimation window of its own, is not in this version.
- A strategy that runs here is held to the range of its past, and a warning gives the day its threshold was first crossed and an estimated start of the decline. For any other strategy the day it stopped working is not estimated.
- Nothing here is investment advice. Every figure is a research result.

## Zipline

We replayed two Nasdaq-100 strategy files over 1,334 formation sessions from August 28, 2020, to December 18, 2025. The first is the retained strongest-twenty example from a 0.3.1 first use. The second is the installed three-part momentum example, judged once on the same offline copy. It held 14.69% cash on average. Each AlphaLattice replay reproduced its scorecard's daily returns exactly before we exported the whole-book targets.

Zipline Reloaded 3.2.1 filled the targets at the next open and charged 5 basis points of traded value on each side. It tracked its own shares, cash, dividends and splits, then marked the book at each open before filling that session's orders. The engines share the price and corporate-action tape and the target weights, and each uses its own calendar, fills, cash ledger and corporate-action accounting. The stored prices are split-adjusted. The script expresses those prices in the share units of each session so Zipline can apply the splits itself.

| Formation year, return difference in basis points | Both strategies |
| --- | --- |
| 2020 | Strongest twenty +0.0055<br>Three parts +0.0016 |
| 2021 | Strongest twenty +0.0002<br>Three parts −0.0062 |
| 2022 | Strongest twenty −0.0037<br>Three parts −0.0062 |
| 2023 | Strongest twenty −0.0150<br>Three parts −0.0313 |
| 2024 | Strongest twenty −0.0102<br>Three parts −0.0023 |
| 2025 | Strongest twenty +0.0011<br>Three parts −0.0042 |

Each figure is Zipline's return for the year less AlphaLattice's, with the daily returns compounded within the calendar year. The first and last rows cover only the sessions within this run.

| Daily differences in basis points | Both strategies |
| --- | --- |
| Largest absolute daily gap | Strongest twenty 0.008234<br>Three parts 0.004368 |
| Sum of absolute daily gaps | Strongest twenty 0.282513<br>Three parts 0.273276 |
| Sum of signed gaps, Zipline minus AlphaLattice | Strongest twenty −0.019650<br>Three parts −0.041013 |
| Whole-share rounding estimate | Strongest twenty +0.002060<br>Three parts +0.001851 |
| Dividend timing | Strongest twenty 0.000000<br>Three parts 0.000000 |
| Split handling | Strongest twenty −0.002956<br>Three parts +0.002423 |
| No-volume opening | Strongest twenty 0.000000<br>Three parts 0.000000 |
| Forced exit | Strongest twenty 0.000000<br>Three parts 0.000000 |
| Unexplained, including interactions | Strongest twenty −0.018754<br>Three parts −0.045286 |

Each effect is the change in Zipline's summed return when we switch one convention at a time. The rounding comparison raises starting capital from $1 billion to $100 billion. The split comparison uses the recorded split-adjusted units throughout. The other comparisons move dividends on an absent bar to the next available mark, allow an order against a quoted open with zero volume, or suspend the forced close. The remainder is the signed gap less the five effects, calculated before rounding.

The real data covered 149 listings, with 1,112 dividend observations, 34 splits and 36 departure indications. The largest daily differences were 0.008234 and 0.004368 basis points. The signed unexplained sums were −0.018754 and −0.045286 basis points. There was no opening halt in the recorded span. We checked the refusal to fill at a quoted, zero-volume open on a synthetic case. Two runs of each comparison produced identical aggregate reports.

The [replay script and pinned Zipline dependencies](https://github.com/xinglin-li/alphalattice/blob/main/docs/public-source/verification/zipline/replay.py) run outside the product environment. Set up a separate CPython 3.12.13 environment on Windows and install the pinned wheels from PyPI. Run the script with the AlphaLattice source checkout's locked interpreter and give it the copied data root, the kept scorecard in the copied workspace, the Zipline interpreter and a new output directory. The copied workspace must already point to its own data root. The report is `comparison.json`. The output also contains the private market bundle. The commands are for Windows, where the replay was run. On macOS and Linux, a virtual environment keeps its interpreter at `.zipline/bin/python`.

```powershell
uv --no-config --no-python-downloads venv --python 3.12.13 .zipline
uv --no-config --no-python-downloads pip sync --python .zipline/Scripts/python.exe --only-binary :all: --default-index https://pypi.org/simple docs/public-source/verification/zipline/requirements.txt
uv run python docs/public-source/verification/zipline/replay.py "copied/data-root" "copied/workspace/artifacts/strategy-judge/blake3-SCORECARD.json" .zipline/Scripts/python.exe "replay-output"
```
