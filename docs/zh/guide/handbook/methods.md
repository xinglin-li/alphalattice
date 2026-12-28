# 我们怎么研究，怎么检验
Last checked: 2026-12-28 against 0.3.2 at develop `e5f3c4c038c120edbfb99fdb39c70891249d7461`

[English](https://alphalattice.dev/docs/guide/handbook/methods/)

一个数字能不能信，要看它是怎么来的。下面是 AlphaLattice 在每一步做了什么、防的是哪种自欺。每一行都对应产品里正在运行的代码。

先看五条：

- **试得越多，门槛越高。** 每试一个策略都记一次，挑出来的那个要赢过“碰巧最好”的水平才算通过。
- **只用当天能知道的数据。** 价格以决策日收盘为准，公告从 SEC 接收的时间算起，每次复核都写明读到了几点。
- **跟“什么都不做”比。** 每个策略都和一直拿着同一份名单比，扣掉同样的成本。
- **重叠的日子不重复算。** 误差按 21 天一段来估，预测期长的模型分段更长，不会因为天数多就显得很准。
- **说不准就说不准。** 看不出区别的，不算通过。

## 查找检验方法

设计比较方案前，可运行 `alphalattice lookup "什么情况下应选用配对 t 检验或分块自助法？"`。
`method` 条目说明检验的适用条件、结果可以支持的结论，以及可用于相关步骤的命令。
工作台的「插件」页面在「知识」下列出「检验方法」，与查询命令共用同一份[内置目录](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/known.py)。

## 数据

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 名单按日期走 | 纳斯达克 100 上的策略文件，按[每一天当时的成分股](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/membership.py)来检验。用今天的名单时，页面标明“含幸存者偏差”，本来会通过的结果写“无法判断” | 只看活下来的公司 |
| 记下每条数据的公开时间 | 每天的决定以当天收盘的价格为准。复核按 SEC 接收的时间取用公告；数据里的 `known_day` 是收盘时已经能用上这份公告的第一个交易日。每次复核写明读到了几点 | 偷看未来 |
| 分红、拆股 | 价格按来源的拆股口径保存，[分红和之后的拆股自己算](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/publication/projection.py)；拆股和分拆分开处理 | 除权被当成大跌 |
| 可疑价格 | 与拆股比例相近的跳变、五倍以上的跳变，[先拦下再用](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/price_integrity.py) | 一个错价毁掉一个因子 |

## 因子（自带 53 个）

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 先整理再比较 | [极端值截断，在行业内比较，再标准化](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/quant/cross_section.py) | 少数股票或某个行业主导结果 |
| 每天算一次排名相关（IC） | [当天的因子排名，对后面的收益排名](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/rank_correlation.py) | 只在某几天碰巧好 |
| 误差考虑重叠 | [Newey–West](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/screening_statistics.py) | t 值虚高 |
| 53 个一起校正 | Benjamini–Yekutieli，页面上写出[要过的 t 值](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/factor_page.py) | 测得多总有几个好看 |
| 方向在训练段定好 | 之后的年份[只检验，不改方向](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py) | 看着答案选方向 |
| 找出重复的 | [按排名相似度归类](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/redundancy.py) | 同一件事算两遍 |

## 模型

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 往前滚着考 | 用前三年训练，考后一年，[中间留空档](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/experiments/policies.py) | 答案漏进训练 |
| 和笨办法比 | [Diebold–Mariano 检验](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/return_model_statistics.py)，对手是历史平均 | 复杂但没用 |
| 收益重叠的日子合并计算 | 计算排序的误差时，把[相邻一个月的交易日合为一段](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py)；预测期较长时，一段为预测期的四倍。不足四段或不足两年的，不下结论 | t 值偏高，把运气当成能力 |
| 几个候选一起校正 | [Holm](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/viability.py) | 挑出来的碰巧最好 |
| 看是否失效 | 最近六个月和之前比，[低过误差的两倍](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/record.py)就标“衰减” | 靠过去的成绩掩盖近况 |
| 重新训练后先核对 | 新模型的状态要[落在历次训练的范围里](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/stability.py) | 新训练的模型偏离原有水平 |

## 组合与风险

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 分三份轮流换 | [每天只动三分之一](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/policies/tranche_book.py)；进前 35 名才持有，跌出 70 名才退出 | 频繁进出，成本吃掉收益 |
| 估波动和相关 | [每个行业一个因子](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py)：相关性由 504 个交易日的行业收益等权估计，个股另有自己的部分，再按当前波动率调整，算波动率时近期权重更大（0.94 衰减） | 样本太少，相关性是噪声 |
| 拆开看风险从哪来 | [各行业共同的一块，个股自己的一块](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py) | 看似分散，实际集中在一个方向 |
| 事后对账 | [预计波动和实际波动的比](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py) | 风险模型一直偏低 |

## 回测与评判

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 开盘成交，收盘计价 | [持仓随价格漂移](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/engine.py)，换手按双边成本扣 | 假装能按收盘价成交 |
| 每笔交易都计成本 | 策略文件[每边 5 个基点](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py)；组合研究[按每边 5、10、20 个基点各算一遍](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/contracts.py) | 成本一高就没了 |
| 成本两倍、三倍再算 | 满两年的检验，结论旁都有[剩余的年化超额和标准误](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py) | 只有低成本才成立的超额 |
| 和拿着名单不动比 | [同样的日子、同样的成本](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_judge.py) | 大盘涨就当自己厉害 |
| 门槛随次数上升 | 按试过的文件数调整（[Šidák](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py)）。目标是仅凭运气通过的概率为 5%；用随机生成的收益实测，只试一个时为 4.9% 至 6.1%，试二十个取最好的为 1.0% 至 6.5% | 三十个里碰巧有一个好 |
| 最近一年先锁着 | 策略文件[只检验到最新价格的一年之前](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/runtime/strategy_day_export.py)，导出给智能体写策略的数据也到那一天为止 | 反复调到刚好好看 |
| 写成之后的日子单独看 | [从文件首次提交检验之日起计交易日](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py)，其中检验满两年后，给出这段日子的超额 | 只对过去调得好 |
| 同一天问两遍 | [打乱顺序再问一次](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_run.py)，答案要一样 | 策略偷偷记住了东西 |
| 先说把握，再看结果 | 智能体动手前写下成功的概率，[事后打分](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/history_file_results.py) | 结果出来才说早知道 |

## 我们不做，或者还没有

- 不算冲击成本和资金容量：资金很大时，结果会偏好。
- 自带名单的早年部分含幸存者偏差，页面上标明。
- 收益归因、事件研究、“从哪天起失效”，这一版还没有。
- 不提供投资建议。这里的每个数字都是研究结果。
