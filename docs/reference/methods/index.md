# Method index

## Statistical tests and validation

| Question | Name | Library | Command |
| --- | --- | --- | --- |
| Did the strategy beat an equally weighted list after costs? | [Lead over holding the same list](strategy-lead.md) |  | [strategy judge](../commands/strategy-judge.md) |
| How much sampling uncertainty is there in the daily mean? | [Block standard error of the mean](block-error.md) |  | [strategy judge](../commands/strategy-judge.md) |
| After several tries, is the best result still statistically significant? | [Threshold for multiple tests (Šidák)](bar-for-tries.md) | [scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html) | [strategy judge](../commands/strategy-judge.md) · [analyze table](../commands/analyze-table.md) |
| Can a fixed mix of earlier strategies explain the new strategy’s lead? | [Incremental lead (spanning test)](added-to-earlier-files.md) | [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) | [strategy judge](../commands/strategy-judge.md) |
| Which performed better, and was the difference significant? | [Test for a difference in returns](lead-between-two.md) |  | [analyze compare](../commands/analyze-compare.md) |
| Is the mean significant when return windows overlap? | [Newey–West test of a mean with overlapping returns](mean-over-overlapping-days.md) | [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) | `study summary` · `study verify` · `trial run` · `trial show` |
| Which factors remain significant after testing many together? | [False discovery rate control (Benjamini–Yekutieli)](false-discovery-rate.md) | [statsmodels.stats.multitest.multipletests](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) | `study summary` · `study verify` · `trial run` · `trial show` |
| Does the factor still work on data outside the training period? | [Walk-forward validation with a gap and a holdout](walk-forward.md) |  | `study summary` · `study verify` · `trial run` · `trial show` |

## Factor analysis

| Question | Name | Library | Command |
| --- | --- | --- | --- |
| Do higher scores tend to precede higher returns? | [Rank information coefficient (rank IC)](rank-correlation.md) | [scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) | `study summary` · `study verify` · `trial run` · `trial show` · [strategy judge](../commands/strategy-judge.md) · [analyze table](../commands/analyze-table.md) |
| How did high-scoring stocks perform relative to low-scoring stocks? | [Return spreads by score group](sorted-groups.md) |  | [analyze table](../commands/analyze-table.md) |
| How much did the top decile earn relative to the bottom decile? | [Top-minus-bottom decile spread](decile-spread.md) |  | `study summary` · `study verify` |
| Does the score contain information beyond the factors already in the analysis? | [What a signal adds beyond known factors](beyond-known-factors.md) |  | [analyze table](../commands/analyze-table.md) |
| Does the signal still explain forward returns with size, beta or industry held fixed? | [Daily cross-sectional regression (Fama–MacBeth)](fama-macbeth-regression.md) | [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) | [analyze table](../commands/analyze-table.md) |
| How much of the score remains after accounting for industry? | [Cross-sectional residuals](cross-section-residual.md) | [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) | [analyze table](../commands/analyze-table.md) |
| Does the signal’s performance depend on the market regime? | [Test for differences across market regimes](regime-difference.md) | [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) | [analyze table](../commands/analyze-table.md) |

## Models that rank stocks

| Question | Name | Library | Command |
| --- | --- | --- | --- |
| How do I judge whether a model ranks stocks well? | [Test of a model on days it never saw](model-test-on-later-days.md) |  | [strategy judge](../commands/strategy-judge.md) |
| Can a weighted sum of factors rank the stocks? | [Ridge and elastic net regression](ridge-and-elastic-net.md) | [sklearn.linear_model.Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html) · [sklearn.linear_model.ElasticNet](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.ElasticNet.html) | [strategy judge](../commands/strategy-judge.md) |
| Can I weigh factors without a few wild returns deciding the weights? | [Huber regression](huber-regression.md) | [sklearn.linear_model.HuberRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.HuberRegressor.html) | [strategy judge](../commands/strategy-judge.md) |
| Does a factor work in a curve, or only beside another factor? | [Histogram gradient boosting](histogram-gradient-boosting.md) | [sklearn.ensemble.HistGradientBoostingRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html) | [strategy judge](../commands/strategy-judge.md) |
| Which boosted trees does a study fit for a large list? | [LightGBM with strong penalties](lightgbm-boosting.md) |  | `study summary` · `study verify` |
| Is a fitted model better than simply averaging the best factors? | [Equal-weight composite of the strongest factors](signed-rank-composite.md) |  | [strategy judge](../commands/strategy-judge.md) |

## Returns, volatility and liquidity

| Question | Name | Library | Command |
| --- | --- | --- | --- |
| How much did a dollar grow or decline over the period? | [Total return](total-return.md) |  | [analyze compare](../commands/analyze-compare.md) · [analyze look](../commands/analyze-look.md) · [strategy judge](../commands/strategy-judge.md) |
| How much return did the strategy earn per unit of volatility? | [Sharpe ratio](sharpe-ratio.md) |  | [strategy judge](../commands/strategy-judge.md) |
| How much do daily returns vary, expressed on an annual basis? | [Annualized volatility](annualized-volatility.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) | [portfolio risk](../commands/portfolio-risk.md) · [analyze compare](../commands/analyze-compare.md) · [analyze look](../commands/analyze-look.md) · [strategy judge](../commands/strategy-judge.md) |
| Is recent volatility higher than usual? | [Recent volatility relative to its history](usual-volatility.md) | [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html) | [analyze look](../commands/analyze-look.md) |
| How unusual was today’s return? | [Historical percentile of a daily return](place-among-its-days.md) | [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html) | [analyze look](../commands/analyze-look.md) |
| What is the average value of shares traded each day? | [Average daily traded value](average-traded-value.md) |  | [analyze look](../commands/analyze-look.md) |

## Drawdowns and portfolio risk

| Question | Name | Library | Command |
| --- | --- | --- | --- |
| How far did the value fall from its peak? | [Maximum drawdown](maximum-drawdown.md) |  | [analyze compare](../commands/analyze-compare.md) · [analyze look](../commands/analyze-look.md) · [strategy judge](../commands/strategy-judge.md) |
| What loss does the model expect the portfolio to exceed one day in twenty? | [One-day value at risk (95%)](value-at-risk.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| How much does the portfolio lose on average in the worst one day in twenty? | [One-day expected shortfall (95%)](expected-shortfall.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) | [portfolio risk](../commands/portfolio-risk.md) |
| How frequent were large daily losses, and how severe were the worst months? | [Worst days and months](worst-days-and-months.md) |  | [analyze look](../commands/analyze-look.md) |
| How volatile is the portfolio expected to be, and which holdings contribute most? | [Sector factor risk model](sector-factor-risk.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| How would today’s portfolio have performed during past market declines? | [Historical market decline scenarios](past-falls.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| How closely did realized risk match the model’s estimates? | [Risk model backtest](risk-model-check.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| How many independent holdings would give the same diversification? | [Effective number of independent holdings](diversification-ratio.md) |  | [portfolio risk](../commands/portfolio-risk.md) |

## Correlations and risk drivers

| Question | Name | Library | Command |
| --- | --- | --- | --- |
| How closely do the two daily return series move together? | [Correlation of daily returns](daily-correlation.md) | [numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html) | [portfolio risk](../commands/portfolio-risk.md) · [analyze relate](../commands/analyze-relate.md) |
| How sensitive is the portfolio to index movements? | [Portfolio beta relative to the index](market-beta.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| Which returns move together, and by how much? | [Return regression with Newey–West standard errors](slopes-over-time.md) | [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) | [analyze relate](../commands/analyze-relate.md) |
| Which company characteristics are overrepresented in the portfolio? | [Portfolio factor tilts](factor-tilts.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| How many distinct directions account for the portfolio’s risk? | [Effective risk directions (principal component analysis)](principal-directions.md) | [sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) | [portfolio risk](../commands/portfolio-risk.md) |
| Which holdings tend to move together? | [Clustering holdings by correlation (average linkage)](correlation-groups.md) | [scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html) | [portfolio risk](../commands/portfolio-risk.md) |
| How did the asset perform on the market’s worst days? | [Average return on the market’s worst days](when-the-market-falls.md) |  | [analyze relate](../commands/analyze-relate.md) |
| Does one stock tend to move before another? | [Lead–lag test](lead-and-lag.md) |  | [analyze table](../commands/analyze-table.md) |
| Does the gap between two prices close again? | [Engle–Granger price gap](engle-granger.md) | [statsmodels.tsa.stattools.coint](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.coint.html) · [statsmodels.tsa.stattools.adfuller](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.adfuller.html) · [statsmodels.tsa.stattools.kpss](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.kpss.html) · [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) | `analyze gap` |

## Forecasts and historical ranges

| Question | Name | Library | Command |
| --- | --- | --- | --- |
| How far might the price move by the next close? | [One-day return range from historical returns](own-past-range.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| How far might the price move over a week or a month? | [Return ranges over longer horizons](range-over-a-longer-span.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) | [analyze foretell](../commands/analyze-foretell.md) |
| What is the current estimate of daily volatility? | [Exponentially weighted volatility (EWMA)](ewma-volatility.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| How often did returns fall within the forecast range? | [Historical coverage of forecast ranges](coverage-of-past-ranges.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| How much might trade in the next session? | [Forecast range for daily traded value](traded-value-range.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| How accurate was the probability recorded before the test? | [Brier score for a probability forecast](chance-score.md) |  | [strategy judge](../commands/strategy-judge.md) |
| Do subsequent returns differ when the condition holds? | [Test for a difference in conditional returns](condition-against-its-like.md) |  | [analyze table](../commands/analyze-table.md) |
