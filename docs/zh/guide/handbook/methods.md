# 研究与检验方法
本页说明 AlphaLattice 如何处理数据、检验因子与模型、评估组合风险，以及审查回测结果。各项方法均附有实现链接。

研究采用以下原则。

- **按尝试次数调整显著性临界值。** 策略或模型的每个版本，从每个起始日首次启动检验时各计入一次，智能体申报的在脚本中比较过的版本一并计入。版本由文件、所读取的已保存表格行和股票名单共同确定。次数越多，通过检验所需的临界值越高。用虚构数据试运行不计入，未申报的尝试无从得知。
- **使用决策时已知的数据。** 价格以决策日收盘为准。公告从 SEC 接收时间或 SEC 显示当日纽约时间上午 6 点起计，取较晚者。每份复核结果注明数据截止时点。
- **以持续持有同一名单为基准。** 策略与基准均采用相同的成本设定。
- **按区块估计标准误。** 均值仍使用全部交易日。标准误按 21 个交易日分块估计；模型预测期的四倍长于 21 个交易日时，使用较长的区块。
- **证据不足时保留判断。** 结果未达到显著性要求时，标为「无法判断」。

<a id="find-a-testing-method"></a>

## 查找检验方法

设计比较方案前，可运行 `alphalattice search docs "When should I use a paired t test or a block bootstrap?"`。
`method` 条目说明检验的适用条件、结果可以支持的结论，以及可用于相关步骤的命令。
工作台的「插件」页面在「知识」下列出「检验方法」，与查询命令共用同一份[内置目录](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/known.py)。

<a id="data"></a>

## 数据

| 方法 | 做法与用途 |
| --- | --- |
| 历史成分股 | 纳斯达克 100 策略按[各日已有记录的成分股](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/membership.py)检验。记录起始日以前沿用最早的名单。采用现行名单时，页面标明「含幸存者偏差」，原可通过的结果标为「无法判断」。 |
| 数据公开时间 | 决策使用截至当日收盘的价格。[公告](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/schema/tables/filing_notice.yaml)公开时间取 SEC 接收时间与其显示当日纽约时间上午 6 点中的较晚时点。公告归入收盘晚于该时点的首个交易日。每次复核注明数据截止时点，避免引入当时尚未公开的信息。 |
| 分红与拆股 | 保留来源的拆股调整口径，[分别计算分红及后续拆股](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/publication/projection.py)，并单独处理分拆。由除权引起的价格调整不计作价格损失。 |
| 异常价格 | 与拆股比例接近或达到五倍以上的价格跳变[暂缓使用](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/price_integrity.py)，以免错误报价影响因子计算。 |

<a id="factors-53-come-with-it"></a>

<a id="因子自带-53-个"></a>

## 因子研究（内置 53 个因子）

| 方法 | 做法与用途 |
| --- | --- |
| 因子预处理 | [截断极端值，在行业内进行比较，再标准化](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/quant/cross_section.py)，以降低少数股票或单一行业对结果的影响。 |
| 每日秩相关系数（IC） | 计算[当日因子排名与随后收益排名的秩相关系数](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py)，以衡量因子排序在各交易日的稳定性。 |
| 重叠样本的标准误 | 采用 [Newey–West 方法](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/screening_statistics.py)处理重叠样本间的相关性，避免高估 t 统计量。 |
| 53 个因子的多重检验 | 采用 Benjamini–Yekutieli 校正，并在页面列出[每个因子须达到的 t 临界值](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/factor_page.py)，以控制多次检验带来的偶然发现。 |
| 因子方向 | 在训练期间确定方向。在后续年份[检验既定方向](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/oos_evidence.py)，以避免根据检验期结果反选方向。 |
| 因子冗余 | [按排名相似度归类](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/factor_research/evaluation/redundancy.py)，识别提供类似信息的因子。 |

<a id="models"></a>

## 模型

| 方法 | 做法与用途 |
| --- | --- |
| 滚动样本外检验 | 以前三年训练、随后一年检验，[在两段之间留出间隔](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/experiments/policies.py)，以降低检验期信息进入训练样本的风险。 |
| 基准比较 | 以历史均值为基准进行 [Diebold–Mariano 检验](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/return_model_statistics.py)，判断模型是否改善预测。 |
| 重叠收益的标准误 | 估计排序误差时，[以相邻一个月的交易日为一个区块](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py)。预测期的四倍更长时，采用较长的区块。不足四个区块或不足两年时，不作判断。分块估计用于控制收益重叠带来的误差。 |
| 候选模型的多重检验 | 采用 [Holm 校正](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/viability.py)，以控制从多个候选模型中选取最佳结果时偶然通过的风险。 |
| 近期表现 | 比较最近六个月与此前的表现。[降幅超过差值标准误的两倍](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/record.py)时，标记为「衰减」。该检查可识别全期记录掩盖的近期下滑。 |
| 重新训练后的检查 | 用历次训练结果构造 [Student t 预测区间，并用 Holm 法校正多项检查](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/alpha_research/evaluation/stability.py)，识别偏离历史水平的新模型。 |

<a id="the-book-and-its-risk"></a>

## 组合与风险

| 方法 | 做法与用途 |
| --- | --- |
| 分批调仓 | [将组合分为三份，每个交易日调仓一份](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/policies/tranche_book.py)。标的进入前 35 名时建仓，保留在前 70 名时继续持有，跌出前 70 名时退出。分批调仓，并对进入与退出采用不同名次，可减少换手成本。 |
| 波动率与相关性 | [每个行业采用一个因子](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py)。行业收益的相关性以 504 个交易日等权估计，另计个股特有成分。用当前波动率调整尺度，近期数据权重较高，每日衰减系数为 0.94。较长的估计窗口可减少相关性估计受噪声的影响。 |
| 风险分解 | [分解行业共同风险和个股特有风险](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/risk_research/surfaces/decomposition.py)，识别持股分散时仍可能存在的共同风险集中。 |
| 风险预测校准 | 比较[实现方差与预测方差的比值](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py)，检查风险模型是否持续低估风险。 |

<a id="backtests-and-the-verdict"></a>

## 回测与检验结论

| 方法 | 做法与用途 |
| --- | --- |
| 估值与成交时点 | [组合研究](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/engine.py)默认按决策日开盘价估值。指定收盘估值时，采用收盘价。策略文件按[单交易日规则](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/causal_outcomes/execution/methods.py)在下一个符合条件的开盘成交，收益计算截至再下一个符合条件的开盘。每笔成交均计入交易成本。估值和成交规则明确了价格的适用时点。 |
| 交易成本 | 策略文件[单边计收 5 个基点](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_trial.py)。组合研究[分别按单边 5、10、20 个基点计算](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/contracts.py)，以显示收益对交易成本的敏感度。 |
| 成本压力检验 | 对保留了交易记录、检验期至少两年的策略，以两倍和三倍成本重新计算，并在结论旁列出[仍可实现的年化超额收益及其标准误](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py)。 |
| 持有基准 | 策略与持续持有同一名单的基准[采用相同交易日和成本设定](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_judge.py)，以区分策略超额与名单本身的涨跌。 |
| 按尝试次数调整临界值 | 按已尝试的策略文件数进行 [Šidák 校正](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/chance.py)，将无效策略偶然通过的目标概率设为 5%。在模拟收益中，一个策略文件的通过率为 4.9% 至 6.1%，从二十个文件中选择最佳者的通过率为 1.0% 至 6.5%。 |
| 预留最近一年 | 策略文件的[检验截止日为最新价格日期往前一年](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/runtime/strategy_day_export.py)。导出给智能体编写策略的数据亦以该日为限，以减少反复调参引起的过拟合。 |
| 文件首次出现后的表现 | [自该文件内容首次在本机出现之日起统计交易日](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/reporting/beside_a_word.py)。这部分检验达到两年后，单列其超额收益，以衡量策略在形成后的表现。 |
| 决策顺序复核 | [抽取 64 个交易日，打乱顺序后重新计算](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_run.py)，结果必须一致。该检查可发现策略是否依赖请求顺序或先前请求留下的状态。 |
| 事前概率与事后评分 | 智能体在研究开始前记录成功概率，[事后按结果评分](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/data_layer/history_file_results.py)，以评估事前概率判断的校准程度。 |

<a id="what-we-do-not-do-or-not-yet"></a>

<a id="我们不做或者还没有"></a>

## 研究范围与局限

- 回测未估计市场冲击成本及资金容量，大额交易的结果可能偏高。
- 内置名单的早期记录存在幸存者偏差，相关页面会注明。
- 本版尚不支持把收益归因到单项决策。
- 某类日子之后的表现，例如大跌之后，可以在名单内的股票上检验；围绕单个日期、另设估计窗口的事件研究，本版尚不支持。
- 在这里运行的策略会与自身的历史区间比较，异常提示注明首次越过界限的日期，以及估计从哪天开始走弱。其他策略从何时起失效，本版不作估计。
- 本页数字均为研究结果，不构成投资建议。

<a id="zipline"></a>

## Zipline

我们在纳斯达克 100 指数的历史成分股上核对了两份策略的计算。两份策略都在同一份离线副本上复算，覆盖 2020 年 8 月 28 日至 2025 年 12 月 18 日的 1,334 个决策交易日。第一份是 0.3.1 首次使用时保留的强势二十股策略。第二份是内置的三份轮动策略，在副本上评估一次，平均现金占比为 14.69%。两次复算都逐日核对了原评估结果，完全一致后才导出组合目标权重。

Zipline Reloaded 3.2.1 按下一交易日开盘价成交，每边按成交金额收取 5 个基点。它独立记录持股、现金、股息和拆股，在开盘成交前为组合估值。两套系统使用相同的行情、公司行动记录和目标权重，各自确定交易日历、成交、现金及公司行动入账。保留行情已做拆股调整。脚本按各交易日的股份单位换算价格，由 Zipline 自行处理拆股。

| 决策年份（收益率之差，基点） | 两种策略 |
| --- | --- |
| 2020 | 强势二十股 +0.0055<br>三份轮动 +0.0016 |
| 2021 | 强势二十股 +0.0002<br>三份轮动 −0.0062 |
| 2022 | 强势二十股 −0.0037<br>三份轮动 −0.0062 |
| 2023 | 强势二十股 −0.0150<br>三份轮动 −0.0313 |
| 2024 | 强势二十股 −0.0102<br>三份轮动 −0.0023 |
| 2025 | 强势二十股 +0.0011<br>三份轮动 −0.0042 |

表中数字为 Zipline 的当年收益率减去 AlphaLattice 的当年收益率，两者均由当年日收益复利计算。首尾两年只计入本次回放覆盖的交易日。

| 日收益差异（基点） | 两种策略 |
| --- | --- |
| 最大单日绝对差 | 强势二十股 0.008234<br>三份轮动 0.004368 |
| 每日绝对差之和 | 强势二十股 0.282513<br>三份轮动 0.273276 |
| 每日差值之和，Zipline 减 AlphaLattice | 强势二十股 −0.019650<br>三份轮动 −0.041013 |
| 持股取整影响估算 | 强势二十股 +0.002060<br>三份轮动 +0.001851 |
| 股息入账时点 | 强势二十股 0.000000<br>三份轮动 0.000000 |
| 拆股处理 | 强势二十股 −0.002956<br>三份轮动 +0.002423 |
| 开盘有报价但无成交 | 强势二十股 0.000000<br>三份轮动 0.000000 |
| 强制退出 | 强势二十股 0.000000<br>三份轮动 0.000000 |
| 未解释的差异（含各项的相互影响） | 强势二十股 −0.018754<br>三份轮动 −0.045286 |

每次只改变 Zipline 的一项处理，再计算日收益变化之和。取整一项把初始资金从 1,000,000,000 美元提高到 100,000,000,000 美元。拆股一项始终使用保留行情的拆股调整后单位。其余三项分别把行情缺失期间的股息移至下次估值时入账、允许按无成交量的开盘报价成交、暂停强制平仓。先从每日差值之和扣除这五项，再将余数四舍五入。

实际行情覆盖 149 个上市标的，包含 1,112 条股息记录、34 次拆股和 36 条退出信号。两个组合的最大单日差分别为 0.008234 和 0.004368 个基点，未解释的每日差值之和分别为 −0.018754 和 −0.045286 个基点。这段历史记录中没有开盘暂停交易。我们只在构造的案例中核对了当开盘有报价、成交量为零时，两套系统都不成交。两份策略各复跑两次，结果文件完全一致。

[复现脚本和固定版本的 Zipline 依赖](https://github.com/xinglin-li/alphalattice/blob/main/docs/public-source/verification/zipline/replay.py)使用独立环境。在 Windows 上创建 CPython 3.12.13 环境，从 PyPI 安装指定版本的 wheel 包。

用 AlphaLattice 源码仓库的固定环境运行脚本，依次传入数据根目录副本、工作区副本中的评估结果、Zipline 环境的 Python 路径和新建输出目录。工作区副本须指向数据目录副本。对照结果写入 `comparison.json`，行情和目标权重只保存在输出目录中。以下为 Windows 命令，复算在该系统上完成。在 macOS 和 Linux 上，虚拟环境的 Python 路径为 `.zipline/bin/python`。

```powershell
uv --no-config --no-python-downloads venv --python 3.12.13 .zipline
uv --no-config --no-python-downloads pip sync --python .zipline/Scripts/python.exe --only-binary :all: --default-index https://pypi.org/simple docs/public-source/verification/zipline/requirements.txt
uv run python docs/public-source/verification/zipline/replay.py "copied/data-root" "copied/workspace/artifacts/strategy-judge/blake3-SCORECARD.json" .zipline/Scripts/python.exe "replay-output"
```
