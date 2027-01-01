# 命令索引

## 查询与导出数据

| 问题 | 名称 | 计算库 |
| --- | --- | --- |
| 开始研究前，确认当前工作区及其已有内容。 | [workspace show](workspace-show.md) |  |
| 查看工作区提供的市场数据视图与字段。 | [data show](data-show.md) |  |
| 用一条只读 SQL 查询价格、因子值、公司、名单和公告，结果行数有限。 | [data ask](data-ask.md) |  |
| 将市场数据查询结果写入 CSV 或 Parquet。 | [data take](data-take.md) |  |
| 对带日期的记录依次执行分析步骤。 | [analyze table](analyze-table.md) | [scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html) · [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) |

## 个股分析与比较

| 问题 | 名称 | 计算库 |
| --- | --- | --- |
| 查看个股的近期收益和价格。若有相应的跟踪基金，输入指数名称会返回该基金的收益，并指明是哪只基金。分红和费用会使基金收益与指数不同。若询问指数本身的点位，可在名称前加 index:。 | [analyze look](analyze-look.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) · [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html) |
| 在同一时间区间比较多个标的的收益与风险。 | [analyze compare](analyze-compare.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) |
| 查看标的日收益的联动关系。 | [analyze relate](analyze-relate.md) | [numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html) · [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html) |
| 基于工作区证据，评估指定标的的未来收益。 | [analyze foretell](analyze-foretell.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) |

## 策略检验

| 问题 | 名称 | 计算库 |
| --- | --- | --- |
| 新建可编辑的策略文件，可从现有模板开始，也可按已保存表格的一列打分生成。 | [strategy new](strategy-new.md) |  |
| 检查策略文件能否加载，并在受限环境的小样本上运行；也可给出自己回测所得 CSV 的完整路径，其中须有日期，以及每日收益率或账户净值，返回结果分别给出其相对 SPY 的超额收益和高出现金的收益，附误差，并说明最多相当于多少个版本中最好的一个仅凭随机波动所能达到的水平；这一比较只适用于检验之前就已全部确定的版本，不是检验结论。账户有过资金存入或取出时，不按净值判断，请改为提供每日收益率。CSV 每列为一个版本时，检验选定的或其中最好的一个，并给出同样多的版本仅凭随机波动能达到的水平。策略文件检查通过后，tried_before 列出工作区内同一名单的历史试验，包括目标下的试验和独立试验。失败和表现更差的试验排在前面，各组按登记时间从新到旧排列。每条包含标签、改动、结果和原先给出的概率。omitted 统计因五条或 1,200 字符上限而省略的试验。 | [strategy check](strategy-check.md) |  |
| 提交已检查的策略进行评估，或读取现有评估。首次返回策略评估时，tried_before 的名单范围、排序和省略数量与 strategy check 相同。若无法找到改动来源，返回结果可列出最多三个相近的试验，并给出已填好第一个试验编号的重试命令。请用早先的试验编号，或者用策略文件名指向该文件当前的内容。 | [strategy judge](strategy-judge.md) | [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) · [scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) · [scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html) · [sklearn.linear_model.Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html) · [sklearn.linear_model.ElasticNet](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.ElasticNet.html) · [sklearn.linear_model.HuberRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.HuberRegressor.html) · [sklearn.ensemble.HistGradientBoostingRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html) |
| 查看工作区所跟踪策略的当前状态。 | [strategy watch](strategy-watch.md) |  |

## 组合风险

| 问题 | 名称 | 计算库 |
| --- | --- | --- |
| 使用组合更新的任务 ID 查看对应日期的组合风险。 | [portfolio risk](portfolio-risk.md) | [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html) · [sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) · [scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html) · [scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html) · [numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html) |

## 研究记录

| 问题 | 名称 | 计算库 |
| --- | --- | --- |
| 在打开具体记录前，先检索已保存的研究条目。 | [record list](record-list.md) |  |
| 按 ID 查看一条已保存的记录。 | [record show](record-show.md) |  |
