# 方法索引

## 统计检验与验证

| 问题 | 名称 | 计算库 | 命令 |
| --- | --- | --- | --- |
| 扣除成本后，策略能否跑赢同一股票池的等权组合？ | [相对持有原股票池的超额收益](strategy-lead.md) |  | [strategy judge](../commands/strategy-judge.md) |
| 日均值的抽样误差有多大？ | [区块标准误](block-error.md) |  | [strategy judge](../commands/strategy-judge.md) |
| 检验多个版本后，最好的结果仍然显著吗？ | [多重检验的临界值（Šidák 校正）](bar-for-tries.md) | [scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html) | [strategy judge](../commands/strategy-judge.md) · [analyze table](../commands/analyze-table.md) |
| 此前策略的固定权重组合能解释新策略的超额收益吗？ | [策略增量（张成检验）](added-to-earlier-files.md) | [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) | [strategy judge](../commands/strategy-judge.md) |
| 哪一方的收益率更高？差异是否显著？ | [收益率差异检验](lead-between-two.md) |  | [analyze compare](../commands/analyze-compare.md) |
| 收益区间重叠时，均值是否显著偏离零？ | [重叠收益的均值检验（Newey–West）](mean-over-overlapping-days.md) | [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) | `study summary` · `study verify` · `trial run` · `trial show` |
| 同时检验多个因子，哪些在校正后仍然显著？ | [错误发现率控制（Benjamini–Yekutieli）](false-discovery-rate.md) | [statsmodels.stats.multitest.multipletests](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) | `study summary` · `study verify` · `trial run` · `trial show` |
| 因子在训练期之后仍然有效吗？ | [滚动样本外检验（含隔离期和预留样本）](walk-forward.md) |  | `study summary` · `study verify` · `trial run` · `trial show` |

## 因子分析

| 问题 | 名称 | 计算库 | 命令 |
| --- | --- | --- | --- |
| 得分越高，后续收益率通常越高吗？ | [秩相关系数（Rank IC）](rank-correlation.md) | [scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) | `study summary` · `study verify` · `trial run` · `trial show` · [strategy judge](../commands/strategy-judge.md) · [analyze table](../commands/analyze-table.md) |
| 高分组和低分组的后续收益率相差多少？ | [按得分分组检验收益差](sorted-groups.md) |  | [analyze table](../commands/analyze-table.md) |
| 排名最高和最低的两个十分位组，收益率相差多少？ | [最高与最低十分位组的收益差](decile-spread.md) |  | `study summary` · `study verify` |
| 扣除已有因子能解释的部分后，得分还包含新信息吗？ | [剔除已知因子后的增量](beyond-known-factors.md) |  | [analyze table](../commands/analyze-table.md) |
| 控制规模、贝塔或行业后，信号能否解释未来收益？ | [逐日截面回归（Fama–MacBeth）](fama-macbeth-regression.md) | [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) | [analyze table](../commands/analyze-table.md) |
| 剔除行业影响后，得分还剩多少？ | [截面中性化](cross-section-residual.md) | [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) | [analyze table](../commands/analyze-table.md) |
| 信号的效果是否随市场状态变化？ | [市场状态差异检验](regime-difference.md) | [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) | [analyze table](../commands/analyze-table.md) |

## 股票排序模型

| 问题 | 名称 | 计算库 | 命令 |
| --- | --- | --- | --- |
| 怎样判断一个模型的排序是否有效？ | [用未见过的日期检验模型](model-test-on-later-days.md) |  | [strategy judge](../commands/strategy-judge.md) |
| 把各因子加权相加，能给股票排序吗？ | [岭回归与弹性网络](ridge-and-elastic-net.md) | [sklearn.linear_model.Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html) · [sklearn.linear_model.ElasticNet](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.ElasticNet.html) | [strategy judge](../commands/strategy-judge.md) |
| 怎样避免少数极端收益决定因子权重？ | [Huber 回归](huber-regression.md) | [sklearn.linear_model.HuberRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.HuberRegressor.html) | [strategy judge](../commands/strategy-judge.md) |
| 因子的作用是否弯曲，或只在另一因子配合时才有？ | [直方图梯度提升](histogram-gradient-boosting.md) | [sklearn.ensemble.HistGradientBoostingRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html) | [strategy judge](../commands/strategy-judge.md) |
| 面对大股票池，研究使用哪种提升树？ | [强惩罚的 LightGBM](lightgbm-boosting.md) |  | `study summary` · `study verify` |
| 拟合出来的模型，比直接平均最强的几个因子更好吗？ | [最强因子的等权组合](signed-rank-composite.md) |  | [strategy judge](../commands/strategy-judge.md) |

## 收益、波动与流动性

| 问题 | 名称 | 计算库 | 命令 |
| --- | --- | --- | --- |
| 期初投入一元，到期末增值或减少了多少？ | [总收益率](total-return.md) |  | [analyze compare](../commands/analyze-compare.md) · [analyze look](../commands/analyze-look.md) · [strategy judge](../commands/strategy-judge.md) |
| 每承担一单位波动，策略获得多少收益？ | [夏普比率](sharpe-ratio.md) |  | [strategy judge](../commands/strategy-judge.md) |
| 按年化口径计算，日收益率的波动有多大？ | [年化波动率](annualized-volatility.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) | [portfolio risk](../commands/portfolio-risk.md) · [analyze compare](../commands/analyze-compare.md) · [analyze look](../commands/analyze-look.md) · [strategy judge](../commands/strategy-judge.md) |
| 最近一个月的波动率高于往常吗？ | [近月波动率的历史分位](usual-volatility.md) | [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html) | [analyze look](../commands/analyze-look.md) |
| 今天的涨跌幅在历史上有多罕见？ | [单日收益的历史分位](place-among-its-days.md) | [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html) | [analyze look](../commands/analyze-look.md) |
| 这只股票的日均成交额是多少？ | [日均成交额](average-traded-value.md) |  | [analyze look](../commands/analyze-look.md) |

## 回撤与组合风险

| 问题 | 名称 | 计算库 | 命令 |
| --- | --- | --- | --- |
| 从高点到随后的低点，最大跌幅是多少？ | [最大回撤](maximum-drawdown.md) |  | [analyze compare](../commands/analyze-compare.md) · [analyze look](../commands/analyze-look.md) · [strategy judge](../commands/strategy-judge.md) |
| 模型估计单日亏损超过多少的概率为二十分之一？ | [单日风险价值（95% VaR）](value-at-risk.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| 在亏损最大的二十分之一交易日中，组合平均亏损多少？ | [单日预期尾部损失（95% ES）](expected-shortfall.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) | [portfolio risk](../commands/portfolio-risk.md) |
| 单日大跌有多频繁？表现最差的月份跌了多少？ | [单日大跌与最差月份](worst-days-and-months.md) |  | [analyze look](../commands/analyze-look.md) |
| 预计组合波动率有多高？哪些持仓贡献的风险最大？ | [行业因子风险模型](sector-factor-risk.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| 按当前持仓回看，组合在历史大跌期间表现如何？ | [历史下跌情景](past-falls.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| 风险模型的估计与实际结果相差多少？ | [风险模型事后检验](risk-model-check.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| 组合的分散程度相当于多少只独立持仓？ | [等效独立持仓数](diversification-ratio.md) |  | [portfolio risk](../commands/portfolio-risk.md) |

## 相关性与风险来源

| 问题 | 名称 | 计算库 | 命令 |
| --- | --- | --- | --- |
| 两组日收益率的走势有多一致？ | [日收益率相关系数](daily-correlation.md) | [numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html) | [portfolio risk](../commands/portfolio-risk.md) · [analyze relate](../commands/analyze-relate.md) |
| 指数涨跌时，组合通常变动多少？ | [组合贝塔系数](market-beta.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| 哪些收益率与研究对象联动？联动幅度有多大？ | [采用 Newey–West 稳健标准误的收益率回归](slopes-over-time.md) | [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) | [analyze relate](../commands/analyze-relate.md) |
| 与股票池相比，组合更偏向哪类公司？ | [组合因子偏离](factor-tilts.md) |  | [portfolio risk](../commands/portfolio-risk.md) |
| 组合风险分散在多少个方向上？ | [有效风险方向数（主成分分析）](principal-directions.md) | [sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) | [portfolio risk](../commands/portfolio-risk.md) |
| 哪些持仓经常同步涨跌？ | [持仓相关性分组（平均连接法）](correlation-groups.md) | [scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html) | [portfolio risk](../commands/portfolio-risk.md) |
| 大盘跌幅最大时，研究对象表现如何？ | [大盘表现最差时的日均收益率](when-the-market-falls.md) |  | [analyze relate](../commands/analyze-relate.md) |
| 一只股票的走势是否领先另一只？ | [领先与滞后检验](lead-and-lag.md) |  | [analyze table](../commands/analyze-table.md) |
| 两个标的之间的价差会收敛吗？ | [Engle–Granger 价差检验](engle-granger.md) | [statsmodels.tsa.stattools.coint](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.coint.html) · [statsmodels.tsa.stattools.adfuller](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.adfuller.html) · [statsmodels.tsa.stattools.kpss](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.kpss.html) · [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) | `analyze gap` |

## 预测与历史区间

| 问题 | 名称 | 计算库 | 命令 |
| --- | --- | --- | --- |
| 到下一个收盘时，价格可能变动多少？ | [基于历史收益的单日区间](own-past-range.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| 一周或一个月内，价格可能变动多少？ | [多日收益率区间](range-over-a-longer-span.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) | [analyze foretell](../commands/analyze-foretell.md) |
| 当前的日波动率是多少？ | [指数加权波动率（EWMA）](ewma-volatility.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| 实际收益率有多大比例落在预测区间内？ | [预测区间的历史覆盖率](coverage-of-past-ranges.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| 下一个交易日的成交额可能是多少？ | [日均成交额预测区间](traded-value-range.md) |  | [analyze foretell](../commands/analyze-foretell.md) |
| 检验前记录的概率与实际结果相符吗？ | [概率预测的 Brier 评分](chance-score.md) |  | [strategy judge](../commands/strategy-judge.md) |
| 条件成立与不成立时，后续收益率有差异吗？ | [条件收益差检验](condition-against-its-like.md) |  | [analyze table](../commands/analyze-table.md) |
