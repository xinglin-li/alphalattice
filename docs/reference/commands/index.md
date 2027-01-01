# Command index

## Query and export data

| Question | Name | Library |
| --- | --- | --- |
| Confirm the workspace and see what it holds before starting research. | [workspace show](workspace-show.md) |  |
| See which market views and columns the workspace offers. | [data show](data-show.md) |  |
| Ask prices, factor values, companies, lists and filings in one read-only SQL query, with a bounded result. | [data ask](data-ask.md) |  |
| Write a market-data query result to CSV or Parquet. | [data take](data-take.md) |  |
| Run a sequence of analysis steps on dated rows. | [analyze table](analyze-table.md) | [scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html) · [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) |

## Analyze and compare stocks

| Question | Name | Library |
| --- | --- | --- |
| Inspect recent returns and prices for a share. An index name gives the named fund that tracks it where available. The fund’s return can differ because of dividends and fees. Prefix the name with index: to ask for the index’s own level. | [analyze look](analyze-look.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) · [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html) |
| Compare returns and risk for several subjects on a shared period. | [analyze compare](analyze-compare.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) |
| Check how daily returns have moved together. | [analyze relate](analyze-relate.md) | [numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html) · [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) |
| Measure what the workspace can support about a named subject’s forward returns. | [analyze foretell](analyze-foretell.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) |

## Test a strategy

| Question | Name | Library |
| --- | --- | --- |
| Create a strategy file to edit, from a working starter or from a kept table's column. | [strategy new](strategy-new.md) |  |
| Check that a strategy file can load and run on a small guarded sample, or give the full path of a CSV with a day and a daily return, or what the account was worth, from a backtest of your own: its lead over SPY and its gain above cash are each told with their error, and for how many versions, all fixed before any was tested, they are past what luck gives the best. That is no verdict. What an account was worth is not judged where money was paid in or taken out: give its return by day. A CSV with a column for each version you tried is told by the one kept, or by the best of them, beside what luck alone brings the best of so many. On success of a file, tried_before gives earlier tries on the same list in this workspace, including goal and loose tries. Failures and worse outcomes come first, then newer entries within each group. Each row gives the label, change, outcome and original chance. omitted counts tries left out by the five-row or 1,200-character limit. | [strategy check](strategy-check.md) |  |
| Enter a checked strategy for judgement or read its existing judgement. The first strategy reply gives tried_before with the same list scope, order and omitted count as strategy check. An unresolved predecessor can include up to three nearby tries and a command to retry using the first ID. | [strategy judge](strategy-judge.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) · [scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) · [scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html) · [sklearn.linear_model.Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html) · [sklearn.linear_model.ElasticNet](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.ElasticNet.html) · [sklearn.linear_model.HuberRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.HuberRegressor.html) · [sklearn.ensemble.HistGradientBoostingRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html) |
| Read the state of strategies the workspace tracks. | [strategy watch](strategy-watch.md) |  |

## Portfolio risk

| Question | Name | Library |
| --- | --- | --- |
| Read a book's risk using the Task ID from a dated Portfolio update. | [portfolio risk](portfolio-risk.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) · [sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) · [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) · [scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html) · [numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html) |

## Research records

| Question | Name | Library |
| --- | --- | --- |
| Find saved research entries before opening a specific record. | [record list](record-list.md) |  |
| Open one saved record by its ID. | [record show](record-show.md) |  |
