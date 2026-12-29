# 我们怎么研究，怎么检验
一个数字能不能信，要看它是怎么来的。下面是 AlphaLattice 在每一步做了什么、防的是哪种自欺。表格中的每一行都链接到做这件事的代码。

先看五条：

- **试过的版本越多，通过检验的要求越严。** 每试一个策略都计入次数，临界值随之提高，避免把碰巧表现最好的当成有效。
- **只用当天能知道的数据。** 价格以决策日收盘为准，公告从公开的那一刻算起：通常是 SEC 接收的时间；若 SEC 在之后才显示，则以显示当天纽约时间上午 6 点为准。每次复核都写明读到了几点。
- **跟“什么都不做”比。** 每个策略都和一直拿着同一份名单比，扣掉同样的成本。
- **误差已计入重叠的日子，均值不去重。** 计算误差时考虑了日子之间的重叠，但均值仍用全部日子。误差按 21 个交易日一段来估，预测期长的模型取其四倍（若更长）。因此，天数多不等于证据多。
- **说不准就说不准。** 看不出区别的，不算通过。

<a id="find-a-testing-method"></a>

## 查找检验方法

设计比较方案前，可运行 `alphalattice search docs "When should I use a paired t test or a block bootstrap?"`。
`method` 条目说明检验的适用条件、结果可以支持的结论，以及可用于相关步骤的命令。
工作台的「插件」页面在「知识」下列出「检验方法」，与查询命令共用同一份[内置目录](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/known.py)。

<a id="data"></a>

## 数据

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 名单按日期走 | 纳斯达克 100 策略按[各日已有记录的成分股](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/membership.py)检验；记录起始日之前沿用最早一份名单。用今天的名单时，页面标明“含幸存者偏差”，本来会通过的结果写“无法判断” | 只看活下来的公司 |
| 记下每条数据的公开时间 | 每天的决定以当天收盘的价格为准。[公告](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/schema/tables/filing_notice.yaml)从公开的那一刻算起：SEC 接收的时间，或 SEC 显示当天纽约时间上午 6 点，取较晚者。收盘在该时刻之后的第一个交易日，即这份公告为人所知的第一天。每次复核写明读到了几点 | 偷看未来 |
| 分红、拆股 | 价格按来源的拆股口径保存，[分红和之后的拆股自己算](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/publication/projection.py)；拆股和分拆分开处理 | 除权被当成大跌 |
| 可疑价格 | 与拆股比例相近的跳变、五倍以上的跳变，[先拦下再用](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/price_integrity.py) | 一个错价毁掉一个因子 |

<a id="factors-53-come-with-it"></a>

## 因子（自带 53 个）

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 先整理再比较 | [极端值截断，在行业内比较，再标准化](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/quant/cross_section.py) | 少数股票或某个行业主导结果 |
| 每天算一次排名相关（IC） | [当天的因子排名，对后面的收益排名](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py) | 只在某几天碰巧好 |
| 误差考虑重叠 | [Newey–West](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/screening_statistics.py) | t 值虚高 |
| 53 个一起校正 | Benjamini–Yekutieli，页面上写出[要过的 t 值](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/factor_page.py) | 测得多总有几个好看 |
| 方向在训练段定好 | 之后的年份[只检验，不改方向](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py) | 看着答案选方向 |
| 找出重复的 | [按排名相似度归类](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/redundancy.py) | 同一件事算两遍 |

<a id="models"></a>

## 模型

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 往前滚着考 | 用前三年训练，考后一年，[中间留空档](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/experiments/policies.py) | 答案漏进训练 |
| 和笨办法比 | [Diebold–Mariano 检验](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/return_model_statistics.py)，对手是历史平均 | 复杂但没用 |
| 收益重叠的日子合并计算 | 计算排序的误差时，把[相邻一个月的交易日合为一段](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py)；预测期较长时，一段为预测期的四倍。不足四段或不足两年的，不下结论 | t 值偏高，把偶然当成规律 |
| 几个候选一起校正 | [Holm](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/viability.py) | 挑出来的碰巧最好 |
| 看是否失效 | 最近六个月和之前比，[跌幅超过差值误差的两倍](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/record.py)就标“衰减” | 靠过去的成绩掩盖近况 |
| 重新训练后先核对 | 新模型的状态要[落在历次训练结果的学生预测区间内](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/stability.py)，多项检查用 Holm 校正 | 新训练的模型偏离原有水平 |

<a id="the-book-and-its-risk"></a>

## 组合与风险

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 分三份轮流换 | [每天只动三分之一](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/policies/tranche_book.py)；进前 35 名才建仓，留在前 70 名内就继续持有，跌出 70 名即退出 | 频繁进出，成本吃掉收益 |
| 估波动和相关 | [每个行业一个因子](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py)：相关性由 504 个交易日的行业收益等权估计，个股另有自己的部分，再按当前波动率调整，算波动率时近期权重更大（0.94 衰减） | 样本太少，相关性是噪声 |
| 拆开看风险从哪来 | [各行业共同的一块，个股自己的一块](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py) | 看似分散，实际集中在一个方向 |
| 事后对账 | [预计波动和实际波动的比](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py) | 风险模型一直偏低 |

<a id="backtests-and-the-verdict"></a>

## 回测与检验结论

| 做什么 | 怎么做 | 防的是什么 |
|---|---|---|
| 开盘成交 | [组合研究](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/engine.py)默认以决策日开盘价计算持仓市值；指定按收盘价估值的研究，才以收盘价计算。策略文件按[单交易日规则](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/causal_outcomes/execution/methods.py)在下一个可成交的开盘下单，收益算到再下一个可用的开盘。每笔成交都扣交易成本 | 避免用实际无法成交的价格回测 |
| 每笔交易都计成本 | 策略文件[每边 5 个基点](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py)；组合研究[按每边 5、10、20 个基点各算一遍](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/contracts.py) | 成本一高就没了 |
| 成本两倍、三倍再算 | 保存了交易记录、满两年的检验，结论旁都有[剩余的年化超额和标准误](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py) | 只有低成本才成立的超额 |
| 和拿着名单不动比 | [同样的日子、同样的成本](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_judge.py) | 大盘涨就当自己厉害 |
| 临界值随次数上升 | 按试过的文件数调整（[Šidák](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py)）。目标是无效策略碰巧通过的概率为 5%；用随机生成的收益实测，只试一个时为 4.9% 至 6.1%，试二十个取最好的为 1.0% 至 6.5% | 试得多，碰巧好看的那个被当成有效 |
| 最近一年先锁着 | 策略文件[只检验到最新价格的一年之前](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/runtime/strategy_day_export.py)，导出给智能体写策略的数据也到那一天为止 | 反复调到刚好好看 |
| 写成之后的日子单独看 | [从这份文件内容首次在本机出现之日起计交易日](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py)，其中检验满两年后，给出这段日子的超额 | 只对过去调得好 |
| 同一天问两遍 | [抽取其中 64 个交易日，打乱顺序再问一次](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_run.py)，答案必须一致 | 策略偷偷记住了东西 |
| 先说把握，再看结果 | 智能体动手前写下成功的概率，[事后打分](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/history_file_results.py) | 结果出来才说早知道 |

<a id="what-we-do-not-do-or-not-yet"></a>

## 我们不做，或者还没有

- 不算冲击成本和资金容量：资金很大时，结果会偏乐观。
- 自带名单的早年部分含幸存者偏差，页面上标明。
- 收益归因、事件研究、“从哪天起失效”，这一版还没有。
- 不提供投资建议。这里的每个数字都是研究结果。

<a id="zipline"></a>

## Zipline

我们在纳斯达克 100 指数的历史成分股上核对了两份策略的计算。两份策略都在同一份离线副本上复算，覆盖 2020 年 8 月 28 日至 2025 年 12 月 18 日的 1,334 个决策交易日。第一份是 0.3.1 首次使用时保留的强势二十股策略。第二份是内置的三份轮动策略，在副本上评估一次，平均现金占比为 14.69%。两次复算都逐日核对了原评估结果，完全一致后才导出组合目标权重。

Zipline Reloaded 3.2.1 按下一交易日开盘价成交，每边按成交金额收取 5 个基点。它独立记录持股、现金、股息和拆股，在开盘成交前为组合估值。两套系统使用相同的行情、公司行动记录和目标权重，各自确定交易日历、成交、现金及公司行动入账。保留行情已做拆股调整。脚本按各交易日的股份单位换算价格，由 Zipline 自行处理拆股。

| 决策年份（收益率之差，小数） | 强势二十股 | 三份轮动 |
| --- | ---: | ---: |
| 2020 | +0.0055 | +0.0016 |
| 2021 | +0.0002 | −0.0062 |
| 2022 | −0.0037 | −0.0062 |
| 2023 | −0.0150 | −0.0313 |
| 2024 | −0.0102 | −0.0023 |
| 2025 | +0.0011 | −0.0042 |

表中数字为 Zipline 的当年收益率减去 AlphaLattice 的当年收益率，两者均由当年日收益复利计算。首尾两年只计入本次回放覆盖的交易日。

| 日收益差异（基点） | 强势二十股 | 三份轮动 |
| --- | ---: | ---: |
| 最大单日绝对差 | 0.008234 | 0.004368 |
| 每日绝对差之和 | 0.282513 | 0.273276 |
| 每日差值之和，Zipline 减 AlphaLattice | −0.019650 | −0.041013 |
| 持股取整影响估算 | +0.002060 | +0.001851 |
| 股息入账时点 | 0.000000 | 0.000000 |
| 拆股处理 | −0.002956 | +0.002423 |
| 开盘有报价但无成交 | 0.000000 | 0.000000 |
| 强制退出 | 0.000000 | 0.000000 |
| 未解释的差异（含各项的相互影响） | −0.018754 | −0.045286 |

每次只改变 Zipline 的一项处理，再计算日收益变化之和。取整一项把初始资金从 1,000,000,000 美元提高到 100,000,000,000 美元。拆股一项始终使用保留行情的拆股调整后单位。其余三项分别把行情缺失期间的股息移至下次估值时入账、允许按无成交量的开盘报价成交、暂停强制平仓。先从每日差值之和扣除这五项，再将余数四舍五入。

实际行情覆盖 149 个上市标的，包含 1,112 条股息记录、34 次拆股和 36 条退出信号。两个组合的最大单日差分别为 0.008234 和 0.004368 个基点，未解释的每日差值之和分别为 −0.018754 和 −0.045286 个基点。这段历史记录中没有开盘暂停交易。我们只在构造的案例中核对了当开盘有报价、成交量为零时，两套系统都不成交。两份策略各复跑两次，结果文件完全一致。

[复现脚本和固定版本的 Zipline 依赖](https://github.com/xinglin-li/alphalattice/blob/main/docs/public-source/verification/zipline/replay.py)使用独立环境。在 Windows 上创建 CPython 3.12.13 环境，从 PyPI 安装指定版本的wheel 包。用 AlphaLattice 源码仓库的固定环境运行脚本，依次传入数据根目录副本、工作区副本中的评估结果、Zipline 环境的 Python 路径和新建输出目录。工作区副本须指向数据目录副本。对照结果写入 `comparison.json`，行情和目标权重只保存在输出目录中。以下为 Windows 命令，复算在该系统上完成。在 macOS 和 Linux 上，虚拟环境的 Python 路径为 `.zipline/bin/python`。

```powershell
uv --no-config --no-python-downloads venv --python 3.12.13 .zipline
uv --no-config --no-python-downloads pip sync --python .zipline/Scripts/python.exe --only-binary :all: --default-index https://pypi.org/simple docs/public-source/verification/zipline/requirements.txt
uv run python docs/public-source/verification/zipline/replay.py "copied/data-root" "copied/workspace/artifacts/strategy-judge/blake3-SCORECARD.json" .zipline/Scripts/python.exe "replay-output"
```
