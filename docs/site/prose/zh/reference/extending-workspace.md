# 工作区扩展参考

让智能体修复运行中的缺陷，或提出一个策略、Alpha 模型或特征。可编辑的源码检出目录就是你的工作区，改动在这里进行。先说明预期的行为，再检查改动后的约定、研究证据和启用资格，最后决定是否启用。代码恢复由[研究智能体指南](https://github.com/xinglin-li/alphalattice/blob/main/docs/agents/change-the-checkout.md)负责，[只能由你本人决定的事项](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md#what-only-a-person-decides)列在其中。

要做一个工作区因子，请读[插件指南](../guide/handbook/plugins.md)：用已安装的命令行工具搭建并验证它，再启用通过验证的指纹。记录下来的结果，须经你同意后才能使用。

[改动应该放在哪里](../guide/handbook/where-a-change-goes.md)列出每类改动的位置、可照抄的范例，以及拦截错误的机制。本指南讲较大的改动如何完成。

## 选择扩展方式 {#source-owners-and-expected-changes}

| 想做什么 | 写什么 | 从哪里开始 |
| --- | --- | --- |
| 规定每天持有哪些股票 | `strategies/` 中的一个文件 | [编写策略](#a-strategy-of-your-own) |
| 预测哪些股票表现更好 | `models/` 中的一个文件 | [编写模型](#a-model-of-your-own) |
| 增加一个可用公式表达的因子 | 一条公式 | [公式因子](../guide/handbook/formula-factors.md) |
| 用代码计算因子，或接入自己的数据 | 一个插件 | [插件](../guide/handbook/plugins.md) |
| 让智能体直接回答一类常见问题 | 一个工具 | [增加工具](#add-a-tool) |

策略和模型写在工作区的文件夹里，见下文。其余改动需要修改源码。

扩展时沿用现有的声明和执行路径。只新增一个文件，并不会注册任何能力。

- **策略：** 在 [installed_strategies.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/policies/installed_strategies.py) 中，`install_frozen_strategies` 声明策略包和评分来源。[strategy_package.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_package.py) 规定策略包、评分来源和已安装绑定的约定。
  - 每项能力都绑定其准入证据的身份。
  - 历史的四成分回放需要一份 BLAKE3 封印的清单，它绑定已安装的策略、支持轴，以及每个成分的评分数组。
  - 安装会生成一个策略包。它经审核的全部支持范围持仓和前向持仓，遵循[策略研究路径](../guide/handbook/research-flows.md#read-an-installed-strategys-book-and-positions)。
- **随产品提供的 Alpha 模型：** [model_scaffold.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/alpha_modeling/model_scaffold.py) 在 `capabilities/alpha_modeling/extensions/` 下生成适配器和 `.model.yaml`，并在 `tests/alpha_research/` 下生成契约测试。作者实现 `fit` 和 `predict`。模型的契约和沙箱决定它是否合格。
- **特征：** [factors/registry.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/factors/registry.py) 负责 `RegisteredFeatureKernel`。[factors/catalog.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/factors/catalog.py) 注册内核和配方。[arithmetic_identity.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/arithmetic_identity.py) 识别每个因子的计算代码及其规则，[factors/specifications.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/factors/specifications.py) 声明公式、边界、时钟和准入。注册不会给已封印的面板（Panel）增加任何列。
- **工具：** 每个工具回答一条命令提出的问题。[增加工具](#add-a-tool)说明做法。目前有以下工具：

<!-- tools: written from their declarations -->
| 命令 | 回答什么 | 声明 |
|---|---|---|
| `portfolio risk` | 一份某日的持仓可能如何亏损、亏多少：什么在承担风险，过去的下跌会造成多大损失，以及模型是否判断正确。 | [book_risk](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/book_risk/tool.json) |
| `direction list` | 列出你对研究方向的表态，用你自己的话：仍然有效的方向（最新的在前），以及你已收回的方向。 | [directions](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/directions/tool.json) |
| `analyze table` | 在一只股票、几只股票或整个名单上，分步回答问题：描述一列数据、生成新的列，并说明一个信号之后发生了什么，以及偶然因素是否就能带来同样的结果。 | [table](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/table/tool.json) |
| `analyze compare` | 哪一个表现更好？差异是否真实？ | [compare](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/compare/tool.json) |
| `analyze foretell` | 下一步可能波动多大？把握有多大？ | [foretell](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/foretell/tool.json) |
| `analyze gap` | 两个价格之间的差距会否再次收敛？ | [gap](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/gap/tool.json) |
| `analyze look` | 它的表现如何，走势怎样？ | [look](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/look/tool.json) |
| `analyze relate` | 它与什么同向变动，这种关系是否已经改变？ | [relate](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/relate/tool.json) |
<!-- /tools -->

智能体在源码检出目录的锁定环境中，检查改动的负责模块及其调用方。

- 保留原始的目标、任务和错误信息，以便恢复。合法的拒绝仍是必须遵守的限制。
- 改动计算方法后，会得到新的方法标识、程序标识和结果证据。
- 此前封印的结果，只要其完整性绑定仍然有效，就保留其方法、输入和产物。若记录的方法已不再准入，当前的复用或回放可能被拒绝。
- 标识变了而含义不变，需要一条明确的后继记录。

遇到标识或证据绑定被拒绝，要从它的来源或输入处找原因并解决。不要编辑已存储的结果、回执、哈希值或绑定去强行通过；数据库也会拒绝修改已封存的配方和定义版本。改动后的方法或输入，要靠新的计算提供证据。

## 编写策略 {#a-strategy-of-your-own}

策略是工作区 `strategies/` 文件夹中的一个 Python 文件。两条命令即可把想法变成 AlphaLattice 能接受的文件：

```powershell
alphalattice --workspace "<dir>" strategy new my-idea
alphalattice --workspace "<dir>" strategy check my-idea
```

`strategy new` 写出的文件已经能运行：它持有名单中的每个名称，且每个名称的份额相同。

- 加上 `--like momentum`，可以从过去一年（不含最近一个月）涨幅最大的 35 个名称开始；最近一个月的市场波动比整年更剧烈时，把一半资金留作现金。
- 加上 `--like slow-ridge`，生成一个[从过去的日子中学习](#let-it-learn-from-past-days)的策略。
- 要修改自己的文件，给出它的名称即可：`strategy new my-idea-2 --like my-idea` 会复制一份，并在副本中注明它来自哪个版本。

然后修改 `positions(day)`。它每天返回一组数字，即从下一个开盘起，每个名称应持有的份额：

```python
name = "Quarterly rising days"
universe = "us-current-index-research"
reads = 17
parts = 1
largest_name = 0.12


def positions(day):
    history = day.returns.tail(reads)
    if len(history) < reads:
        return day.held
    previous, today = history.index[-2:]
    if previous.to_period("Q") == today.to_period("Q"):
        return day.held

    complete = history.dropna(axis=1)
    rising_days = complete.gt(0).sum().sort_index()
    return dict.fromkeys(rising_days.nlargest(8).index, 0.10)
```

- **何时选股。** `to_period("Q")` 在每个新季度的首个交易日收盘时选股，目标用于下一次开盘，其他日子或历史不足时用 `return day.held` 保持原有持仓。
- **按什么排序。** `dropna(axis=1)` 略过收益记录不齐的股票，再用 `complete.gt(0).sum().sort_index()` 统计过去 17 个交易日的上涨天数，并在并列时按名称顺序取舍。
- **怎样分配资金。** `dict.fromkeys(rising_days.nlargest(8).index, 0.10)` 最多选择八只股票，各占组合的一成，余下资金留作现金。
- **单只最多占多少。** `largest_name = 0.12` 把单只股票的目标份额限制在组合的 12%。


- **`day`** 给出当天的 `date`、`names`、`factors`、`ranks`、`sector`、`returns`、`scores` 和 `held`。其中 `factors`、`ranks`、`returns` 和 `scores` 是 pandas 数据框（DataFrame），`sector` 和 `held` 是按名称索引的 pandas 序列（Series）。起步的文件会说明每一项是什么，`strategy new` 会打印每个因子的公式。过去的日子没有 `scores`，所以 `strategy judge` 会在文件被录入和计数之前，拒绝要求使用它的文件。
- **`universe`** 是文件可以持有的名称所在的名单。`us-current-index-research` 是你工作区自己的名单。若该名单是纳斯达克 100，文件就按每天指数所含的公司接受检验。文件也可以[在另一份名单上检验](#judge-it-on-another-list)。
- **`parts`** 把资金平均分成若干份，每个交易日到期一份。`positions` 给出到期那一份的答案。
- **`largest_name`** 是一个名称在整个持仓中能占的最大比例。超出的部分分给该份的其他名称；无处可放的部分留作现金。
- **份额** 是 0 到 1 之间的数字，一天的份额合计不超过 1。其余为现金。
- **离开名单的名称** 只能保留，或减持、退出，不能增持或新增。`return day.held` 让整份保持原样，包括该名称在内。
- **当天没有价格的名称** 无法交易。该份保留它已持有的份额；原本分给它的部分，转给该份名单上的其他名称，但不超过各自的上限。无人能接收的部分留作现金。

`strategy check` 在独立进程中，用虚构的日子运行文件。天数为 12，或比 `parts` 多 1。它还会用另一种顺序，再问一遍相同的日子。它在第一处错误停止，并给出行号、日期和需要修改的内容。

- 策略只能使用 `day`：它不能打开文件、访问网络，也不能在日子之间保存任何东西。
- 它的进程有 2 GB 内存、一个线程，每天 10 秒。
- 在 macOS 上，内存会被监控，检查结果会说明这一点。
- 在 Linux 上，检查需要 systemd 用户会话来限制进程的内存。没有该会话时，检查会说明原因，且不运行任何内容。

这一检查只防范你或你的智能体写错，不防范有意作恶的文件。因此，运行陌生人的文件之前，请先通读一遍。

通过检查的文件，其原始字节按哈希保存。改动一个字节，就是另一个策略。检查通过只说明文件能运行，不说明收益。收益要看 `strategy judge`。

### 用表格的一列生成策略 {#start-from-a-tables-column}

若你用 `--save-as` 保存了一张表，表中每个名称每天都有一个分数，一条命令就能写出持有分数最高者的策略：

```powershell
alphalattice --workspace "<dir>" strategy new best-ranks --from-table Ranks --score rise --names 20 --keep 30 --days weekly --largest 0.05
```

它持有 `rise` 最高的 20 个名称，每个占相同的份额。持有的名称只要仍排在前 30 名之内，就继续持有。

- `--days` 取 `daily`、`weekly` 或 `monthly`，按日、按周或按月的第一个收盘调整。
- `--largest` 是规则交易时单个名称最多能占的比例；`--cash` 是另外留作现金的份额。两者都不分配的部分留作现金。
- 只要文件的代码仍是规则本身，记分卡和策略页面就用一句话说明该规则。

你自己的文件也可以用同样的方式读取表格。文件列出表格和列，每天给出各行：

```python
tables = {"Ranks": ["rise"]}
rows_within = 0


def positions(day):
    best = day.tables["Ranks"]["rise"].nlargest(20)
    return dict.fromkeys(best.index, 0.05)
```

- **每天取每个名称在收盘前已知的最新一行**，不取更晚的。没有行的名称没有取值；最新一行为空的，同样没有取值，不做任何填补。`rows_within` 是一行最多过去几个交易日，0 表示只取当天的行。不设置时，一行一直有效，直到下一行出现。
- **一行属于其代码所指的公司。** 由价格生成的表格，在所有日子里都按生成时的代码识别公司。由你自己的文件生成的表格，每行都带有当天的代码。因此，代码转给另一家公司后，它不会带来前一家公司的行；两家公司之间某天的行，或该代码被放弃之后的行，不属于任何公司。
- **检查会绑定这些行。** 检验使用的是同一批行。若表格以不同的内容被重新生成，检验会以 `strategy.table_moved` 停止，请重新检查文件。结论只针对当时的内容；此后再按文件名询问，会说明表格内容已更换，按新内容检验属于另一次尝试。某列若向前看，或无人说明其可知的日期，检查时即被拒绝。
- **外部评分来自某个模型时，要声明该模型。** 在 `analyze table` 的第一步变换中，为该评分列给出 `made_by`，同时写明 `model` 和 `knowledge_ends`，日期格式为 YYYY-MM-DD。派生评分继承其输入中已声明的最晚 `knowledge_ends` 日期。排序和检验会单独显示较早的样本，只在之后的交易日上检验。使用该评分的策略，还需要该日期之后整整一年的合格研究日。若不足，检验会给出可以再次提出检验的日期。
- **它在表格有数据的日子和名称上接受检验。** 检验的日子从表格的第一行开始，策略和名单都如此；记分卡会列出每张表开始计入的日期。
  - 不足一年时，检验以 `strategy.table_starts_late` 停止，并给出最近的、足以检验的日期。
  - 名单成员在其所属日子中，缺行超过十分之一的名称，检验以 `strategy.table_misses_members` 停止，并列出这些名称。原因是：只含今天公司的表格，只会从留存下来的公司中挑选。
  - 若已有纳斯达克 100 等名单的早期价格，`price` 也包含之后离开该名单的公司。
  - 缺行在十分之一及以下时，记分卡会列出它们。
- **在运行中，表格会按其自身的步骤，逐日用当时已知的价格重新生成。** 若无法生成，当天没有行，或在检验的日子里给出不同的值，该策略会等待并说明原因。该名称下的表格保持原样，其他策略照常运行。由文件或脚本导入的表格无法重新生成，因此读取它的策略可以检验，但不能投入使用。
- **行在判定之后保留 30 天；** 策略通过或投入使用后，则永久保留。

一个文件最多命名 5 张表格，共计 20 列数字。

### 让策略从过去的日子中学习 {#let-it-learn-from-past-days}

文件可以拟合自己的模型。`strategy new my-idea --like slow-ridge` 会写出一个能运行的文件：对所有因子做岭回归，每季度重新学习一次。

```python
fit_every = "quarter"


def fit(day):
    x, y = day.learn(sessions=1260, ahead=21)
    ...
    return pd.Series(slope, index=columns)


def positions(day):
    score = day.ranks.fillna(0.5) @ day.model
    ...
```

- **`fit(day)`** 在第一天被调用，此后按 `fit_every` 指定的节奏调用：`"quarter"`（每季度），或 21 到 252 之间的交易日数。它返回的内容，在下一次拟合之前即为 `day.model`。
- **`day.learn(sessions=, ahead=)`** 在一次拟合中给出过去的日子。两个参数都需写明。`x` 是这些日子的排名，每天每个名称一行。`y` 是每行之后的收益，从下一个开盘起算，跨越 `ahead` 个交易日。若某收益在拟合自身的开盘前尚未结束，或某名称缺价导致收益未知，该样本即被剔除，并计入剔除数。
- **拟合有其日子的时钟。** 在你与 AlphaLattice 一起经历的日子里，它按当时所知的全部数据学习：之后被更正的价格，进入下一次拟合，但不改变更早的拟合。在其他日子里，它按之后获取的历史学习，包括更正在内。无论哪种，都不学习在拟合自身开盘之后才结束的收益。
- **返回值不超过 16 MB：** 可以是数字、表格，或 scikit-learn、statsmodels 的拟合模型。拟合最长 5 分钟，过去的日子须能放进其 2 GB 进程。相同的过去日子必须得到相同的字节，所以任何随机抽样都要给定固定种子。`strategy check` 会把一次拟合做两遍，以验证这一点。
- **拟合失败时，沿用上一次的拟合。** 当天的记录会写明本应拟合的日子和失败原因。第一次拟合就失败，说明文件没有运行成功。
- **无论学习多少次，它都只算一次尝试。** 其检验时段在首次拟合所需的日子之后才开始：`slow-ridge` 还需要再多五年的价格。

### 用自己的工具研究它的日子 {#research-its-days-with-your-own-tools}

`strategy days` 把 `day` 持有的内容，按一段过去的交易日写入一个文件夹，存为 Parquet 文件。pandas、Polars 和 DuckDB 都能读取它们：

```powershell
alphalattice --workspace "<dir>" strategy days --first-day 2024-01-02 --last-day 2024-12-31
```

- **`factors`、`ranks` 和 `returns`** 是三张表，每张表是一个文件夹。`pandas.read_parquet("<folder>/factors")` 可以整体读取一张表。`about.json` 说明每张表的内容，以及其各日数据读自哪个版本的输入。收益是含分红的简单收益。由收益计算的因子（如 `mom_252_21` 或 `vol_63`）则由对数收益计算。
- **过去的一天按其收盘时所知的样子给出。**
  - 与你一起经历过的日子，按其账簿生成时的样子读取。若账簿未能及时生成，但因子值在下一次开盘前已存在，则按该开盘时的样子读取。
  - 其他日子（更早的，或 AlphaLattice 当时未运行的日子），按之后获取的历史生成，`about.json` 会说明这一点。
  - 存储无法再原样给出的值，会以名称被拒绝，绝不以今天的值替代。
- **最后一年保持关闭。** 导出的数据止于工作区所持最后一个交易日之前的一年。这一年留给已经选定的策略；若在看过它之后才选定的想法，还用它来检验，就等于用它已知的内容来检验。

### 在另一份名单上检验 {#judge-it-on-another-list}

`universe` 这一行可以指定工作区自身名单之外的名单。系统不会为它获取或准备任何数据；只有手工写下、且不在任何名单上的名称例外，其价格会在检验时获取一次。每行只有一种写法，须用存储中的拼写：

| 写法 | 名单 |
|---|---|
| `"index: SP500"` | 每天指数的成分股，即你的存储当时所知的成分。大名单含 `SP500`、`NASDAQ100` 和 `DJIA`。 |
| `"industry: Technology"` | 某一行业的公司，按每天所知的情况。 |
| `"names: SPY"` | 你写下的名称，每天都相同，最多 400 个。策略至少写一个，例如只写 SPY，或写两只基金由策略选择。模型按排名能力评估，至少需要 30 个。 |
| `"largest: 200"` | 每天，取其前 21 个交易日成交额最大的 200 家公司。 |

- **领先是相对于同一批名称而言的。** 文件按等份持有该名单，与之比较。
- **今天选出的名称，会美化过去。** 今天的行业同样如此。这会同时美化文件和它的名单。记分卡在任何数字之前都会说明这一点。
- **指数自某天起才为人所知。** 存储在首次读取某指数名单时才得知其成分。在此之前的日子，用这份最早的成分替代，因此那时已经离开的公司会缺失。记分卡会在任何数字之前说明：有多少天由它替代，以及成分从哪一天起为人所知。指数名单列出、但存储中没有价格的公司，从该名单那天起被计为缺失。
- **按规则生成的名单每天至少 30 个名称，** 模型排名所用的名单也是如此。为策略手写的名单每天有一个名称即可。名称较少时，超额收益的误差较大。 若超过十分之一的名称在某天没有价格或没有因子，则不录入任何结果，回答会列出这些公司。低于此比例的缺失，记分卡会列出。
- **`day.ranks` 跟随名单。** 名单有 100 个或以上名称时，每个名称在其行业内排名，与工作区自身的名单一样。少于 100 个，或只属于单一行业时，则在整份名单内排名。记分卡会说明用的是哪一种。名单有 100 个或以上名称、且某天有公司的行业未知，则名单被拒绝，回答会给出第一个这样的日子。
- **因子保持其准备时的样子。** 每个已安装的因子都由公司自己的价格计算（部分与 SPY 相比），因此在任何名单上都相同。你新增的、比较公司的因子，比较的是工作区自身名单上的公司。
- **每份名单都是一次新的尝试。** 名单属于文件的一部分，因此同一规则用于三份名单，就算三个文件，每一个都会抬高检验标准。
- **名单变化后，重新检验。** 若某次更正使名单的名称有所不同，`strategy judge` 会拒绝检验该文件，不检验任何一天；重新检验则以名单的新名称录入。
- **在纳斯达克 100 工作区中**，一行可以取该指数成分股中的某个行业或成交额最大的公司，也可以写入任意公司名称，不能换用其他指数。对于工作区尚未见过该指数的日子，每家公司最早已知的行业替代其行业。

这样的名单上的文件，与其他文件一样可以[投入使用](#put-it-to-work)。`strategy days` 只导出工作区自身名单的日子。

#### 香港股票 {#hong-kong-names}

工作区准备好港股名单后，可在 `names:` 后填入股票代码，如 `0700.HK` 和 `0005.HK`。
同一份名单只能包含同一个市场的股票。工作区要有名单的行情和因子，以及 `2800.HK` 的行情。
检验时，基准按等份持有同一份名单，另列 `2800.HK` 供参照。

[港交所名册](https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx)可省略。用浏览器打开链接，将下载的文件保存为工作区内的 `data/ListOfSecurities.xlsx`。
名册没有提供每手股数的股票，按单股计算数量，并计收印花税。

模拟组合从 100 万港元开始，有名册条款时按整手买入，并报告因此留下多少现金。成交价用交易所记录的
开盘价，按成交当日的规则计算费用和印花税。卖出后，要到第二个香港交收日才能动用这笔钱。
新版本成交的卖单按此规则交收，账簿中已有的应收款按原先记录的日期交收。
截至 2027 年 1 月 28 日，半日市可以成交，当天不办理交收。我们查到最早的交易所通告
是 2007 年发布的，更早的回放也按这条规则计算。自 2027 年 1 月 29 日起，半日市也计为
交收日。
[2007 年香港结算通告](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Circulars-and-Notices/Participant-and-Members-Circulars/HKSCC/2007/cc305_2007.pdf)
[2027 年交收安排](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Circulars-and-Notices/Participant-and-Members-Circulars/HKSCC/2026/ce_HKSCC_SET_044_2026.pdf)

2024 年 9 月 23 日之前，交易所因台风、强降水等情况休市时，当天不成交，也不办理交收。
自这天起，台风和强降水期间照常交易和交收。
[港交所应对台风和强降水的安排](https://www.hkex.com.hk/News/Market-Communications/2024/240618news?sc_lang=zh-HK)

历史回放使用研究输入能读到的名册条款。这些股票在此不提供监管申报文件，也不进入投委会审阅。

### 对照自己的名单检验 {#judge-it-beside-its-own-list}

`strategy judge` 在过去的日子上，逐日运行一个已检查的文件，并给出一份记分卡：该文件的收益，与简单地按等份持有名单中每个名称相比，表现如何。

```powershell
alphalattice --workspace "<dir>" strategy judge my-idea --idea "Count rising sessions to rank names" --label "Quarterly rising days" --chance 0.45
```

在第一天开始前，你要用一句话写下想法，给出一个简短的标签，以及你认为它能跑赢名单的把握。这些内容随文件一同记录，结果出来后任何人都无法更改。

运行结束时，记分卡会说明：

- 把握是否实现，即文件何时超过名单，无论用什么词来表述；
- 你错了多少：0 最好，1 最差。

时段太短无法判断，或文件未能运行，则记分卡不给出分数。

有两件事只能在工作中说明，之后无法补充：

- `--change` 用一句话说明，你相对于 `--changed-from` 所指的那次尝试做了什么改动。从已检验文件复制来的副本，已经带有其上一次尝试。
- `--considered` 列出你权衡过但未运行的想法，最多五个，每个附上理由，格式如 `'[{"idea": "Weight by size.", "why": "It is the list again."}]'`；没有则填 `[]`。不提供这两项，文件照样检验，回答会在 `not_given` 中列出被略去的内容。

`--sentence` 交入你的问题，原文照录。它只在没有用它开启研究目标时使用。工作记录只在本机显示，且排在想法之上。第一次给出的问题为准。记分卡会说明该问题已有几个版本、还可以检验几个，以及未通过的主要原因。问题回答后，用问题的语言交入结论及其启示。未提供问题时，第一次回答会在 `question_missing` 下说明一次，之后的版本可以再补充。`study plan`、`study run` 和 `study continue` 同样接受这一参数。

记分卡开头用一个词说明两者的差异。计入每边 5 个基点的成本后，结论词如下：

| 结论词 | 含义 |
|---|---|
| 优于名单 | 领先幅度在统计上显著，检验时已计入你试过的所有文件，并且每一天的名单成员都已知。 |
| 现有名单无法支持判断 | 领先幅度相当，但名单是今天的公司。记分卡会给出误差，并说明为什么它无法证明什么。 |
| 无法与此前文件区分 | 领先幅度相当，而你此前检验过的文件已显示过同样的领先。记分卡会说明其中有多少属于该文件自身，哪些文件显示了其余部分，以及什么能分辨两者。 |
| 落后 | 文件落后于名单，落后幅度在统计上显著。 |
| 无法与随机波动区分 | 随机波动能解释其领先的文件止步于此，包括好的想法。 |
| 时段太短，无法判断 | 被检验的时间不足两年。你可以看到各项指标，以及还需要多少个交易日才能给出结论。 |
| 未能运行 | 文件在某一天停止。记分卡会说明是哪一天，以及需要改什么。 |

- **"优于名单"需要每天的成分。** 大名单是今天的标普 500、纳斯达克 100 和道琼斯指数，回溯到过去使用。它在其加入之前的年份也包含这些公司，常常是那些因涨势而被纳入的公司；而已经离开的公司则缺失。能找到这类公司的文件会大幅领先，但它其实什么都没有找到。纳斯达克 100 的成分每天都可知，因此在那里可以判定文件"优于名单"，除非它要学习：更早的日子的行业不可知。
- **由已有文件组合而成的文件，不算新发现。** 把你尝试过的最佳文件组合起来，得到的文件往往只是因为挑选了表现好的而领先，单看试过几个文件看不出这一点。因此，每个文件的每日领先，还要与同一名单上此前检验过的文件相比。记分卡上的 `before_it` 即是剩下的部分：该文件自身一年的领先，附带误差，并须通过同样的标准。计算只使用这些文件都检验过的交易日；如果少于该文件的全部交易日，记分卡会说明有多少天。如果纳入某个旧文件会使共同交易日不足一半，则该文件不参与比较。记分卡会说明这样的文件有几个，并列出前三个的名称：新文件的思路可能与其中某个相同，因此“优于名单”的判断只针对这份名单和参与比较的文件，不涉及其他文件。能分辨这类文件的，是最后一年（投入使用时才打开），以及之后的日子。
- **每多试一个文件，临界值就提高一次。** 试一百个想法，总有几个碰巧看起来不错。临界值的目标，是把误判任何一个「优于名单」的概率控制在 5% 以内。记分卡会显示本机已尝试的文件数，以及该文件检验时的结论词。
- **运行需要工作区中有略多于三年的价格：** 252 个交易日用于显示文件的第一天，至少 252 个交易日用于检验，最后一年保持关闭。结论词需要检验 504 个交易日，即共需略多于四年的价格；不足时，记分卡会说明时段太短，无法判断。在检验的每一年里，工作区自身名单至少要有 85% 的成员交易日有价格；否则会指出第一个不足的年份，不作检验。
- **同期的市场表现。** `sp500` 是标普 500 指数基金（SPY，含股息）在同一段日子里的年化收益率、波动率和最大回撤。记分卡上的领先仍是相对策略自己的列表。该基金缺少行情的交易日会剔除并计数，策略及其名单的数字也改按其余交易日给出。`alphalattice analyze compare` 可并列显示 `SPY` 和 `strategy:<name>`，但不判断哪个更好：已检验的文件只有一个结论，即相对自身名单的结论。在其他交易所检验的文件，改与当地市场的基金对比。
- **扣除成本后会剩下什么。** `at_costs` 是假设每笔交易的成本为记分卡所计成本的两倍和三倍时的领先：默认的 5 个基点时，即每边 10 和 15 个基点，各附误差。它不改变结论词。没有交易记录的记分卡没有这一项；时段太短无法判断的，也没有。
- **无人能据之拟合的日子。** `since_written` 计算从这些确切字节首次录入检验以来的交易日数。文件自身标注的日期不予采用，因为副本可以带有任何日期。当文件被检验满 504 个交易日（约两年）后，它给出这些日子上的领先及误差，始终按整段计，从不按年计。每次编辑都会生成另一个文件，因此其计数重新开始。最后一年保持关闭，所以随着年份推移，请重新检验文件。
- **结论词假定优势在整个时段内都成立。** 只在几个月内时有时无的优势，被误判为"优于名单"的概率，会高于标准所瞄准的水平。
- **同样的字节在同一段日子上，一个月内只检验一次。** 只运行 `strategy judge my-idea` 时，显示它们最新的记分卡。若给出想法、标签和把握，也显示该记分卡，除非当前时段结束的日期比之前检验时晚一个月或更多。这种情况下，它会以你现在给出的想法和把握，作为新的一次尝试重新检验。该文件在已尝试的文件中仍只计一次。工作区补入更早的年份后，检验的第一天会随之改变，原来的结论不再作为答案：回答会指出那个结论，并要求给出想法、标签和把握；从新的第一天起检验的文件，在已尝试的文件中另计一次。每次编辑都会生成另一个策略，有其自己的条目。文件所引用的保留表格的其他行也是如此：若对这些行做了检查和检验，同样的字节就是另一次尝试，投入使用那一次，也从不会接着更早那次所用的账簿继续。
- **结论可以重新算一遍。** `alphalattice strategy reproduce <trial>` 会再运行一次被检验的字节，其运行方式与记分卡所说的读取方式相同：使用相同的日子，以及检验时已知的价格。回答有三种：
  - `SAME`：结果相同；
  - `DIFFERENT`：结果不同，列出每一个不同的事实，给出两个值，以及第一个不同的日子；
  - `CANNOT`：结果无法重算，并列出缺少什么。

  它没有比较的内容，会注明：对于由备份带到本机的结论，它列出结论词本身，因为检验时尝试过多少文件在本机不可知。若结论是用另一版本的因子检验的（该版本不在本机），回答为 `CANNOT`。重算不是新的尝试，不改变结果，也不改变检验标准。之后被更正的价格不产生影响；从还原的备份、在另一台计算机上、没有网络时，结果同样如此。在因子已构建的工作区中，重算所需时间与检验大致相同；若还原的工作区尚未准备，则先从价格算出每个因子，对 500 家公司约需几分钟。
- **中断的运行从它到达的那一天继续。** 使用同一条命令即可，它读取的每个价格和名单，都是运行开始时的样子。若某次因子更新改变了因子，运行会以同一次尝试重新开始。若某个较旧的值已无法再给出，运行会说明并停止，该次尝试保持开启。要按现在已知的内容检验这个想法，请编辑文件，并作为新的一次尝试录入。
- **文件属于其检验所针对的目标。** 检验时若你的会话中有一个开放的目标，或用 `--goal` 指定了一个目标，那么 `experience research --goal <goal-id>` 会完整显示这项研究：它的问题、按顺序排列的每个文件及其领先和所需领先，以及每个文件是由什么改动而来。两个目标都需要的文件只检验一次，并且是两者的一次尝试。目标自身不会降低标准：它仍计入本机已尝试的每个文件。
- **记分卡会说明证据属于哪一类：** 其中有多少天（学习型文件则是有多少次拟合）是按当时的样子读取的，有多少天来自之后获取的历史。在新工作区中，全部为后者。
- **最后一年在这里同样保持关闭。** 工作区所持最后一年的价格都不使用，记分卡会说明其价格所截止的最后一个交易日。

记分卡描述的是某一份名单上的过去。它不是承诺，也没有任何东西阻止你运行一个无论结论词是什么的文件。

### 检验在别处看到的策略 {#test-a-strategy-seen-elsewhere}

`strategy check` 不带名称时，说明每种策略需要什么。给出文件的完整路径时，说明它属于哪一种，并列出后续命令：

```powershell
alphalattice --workspace "<dir>" strategy check "/path/to/weights.csv"
```

| 种类 | 检验方法 |
|---|---|
| 文字 | 写成你自己的策略文件，并列出所作的假设 |
| 任何框架的代码 | 只作为文本阅读，重新写成你自己的策略文件，不会运行原代码 |
| 逐日持仓 | 用 `analyze table` 的 `positions` 步骤整理，再运行 `strategy new seen --from-table Seen --weight weight` |
| 单独一条曲线，或自己回测所得的每日、每周或每月收益 | 用 `strategy check "/path/to/returns.csv"` 直接回答：自身收益多少，与现金、指数以及仅凭随机波动所能达到的水平相比如何；不是检验结论 |

发布者的说法通过 `strategy judge` 的 `--claim "@claim.json"` 提供：来源 `source`、公开日期 `public`、以小数表示的年化收益 `yearly`、单边基点成本 `costs`、收益所对应的起止日期 `first` 和 `last`，以及尝试过的版本数 `tried`。不知道的内容可以省略。

- **先给出检验结论，标准与其他文件相同。** 计为一次尝试。
- **然后按发布者的口径重算同一组持仓，** 每次只改一处：区间、成本、按收盘价而非次日开盘价成交，以及在使用逐日成分名单检验时改用当前名单。重算只进行一次，不改变结论。
- **回答还会说明发布者最多尝试过多少个版本时，** 超额收益仍能通过检验。发布者给出的次数只提高对本文件的要求。
- **曲线与同样的标准比较，但不给出检验结论。** CSV 中须有日期，以及每行的收益率（小数或百分比）或账户净值，可按日、周或月。回答首先说明这是真实还是偶然：仅凭偶然因素做到同样好的可能性有多大、判断了记录的多少行，以及单凭一份记录永远看不出什么。指定了 `--pool` 时与该列比较，否则与现金和指数比较；两者结论不同时，会说明取决于这笔钱原本会投向哪里。然后给出自身收益及误差，再分别给出超额收益：相对现金，即短期国债基金 BIL 在相同日期的收益；相对 SPY，或用 `--beside` 指定的其他代码；以及相对用 `--pool` 指定的列。每一项都说明最多相当于多少个版本中最好的一个仅凭随机波动所能达到的水平；`--tries` 用于填写实际尝试的版本数。以哪一项为准，取决于这笔钱原本会投向哪里，文件无法说明。这一比较只适用于检验之前就已全部确定的版本；如果后一个版本总是由此前最好的一个修改而来，仅凭随机波动也能达到高得多的水平，只有在这里检验规则才能得出结论。BIL 的行情始于 2007 年；更早的日期，或此处没有它的行情时，不扣除现金，回答会写明。也可用 `--cash` 填写年利率（百分数）。回答还会给出前后两半各自的收益；两者不一致时，会在开头说明。相对现金和指数的超额收益只算到最近一年之前，因为这一年的行情在策略投入使用前不公开；自身收益统计全部日期。收益率是小数还是百分比，在数值只可能是其中一种时直接判断；两种都有可能时会拒绝回答并列出两种读法，用 `--as share` 或 `--as percent` 指明即可。最后列出曲线未显示的内容：名单、成本、成交方式以及当时已知的信息。这不计为策略文件的一次尝试。
- **曲线无法说明的事，回答会逐一指出，并说明如何查清。** 在别处试过的版本数用 `--tries` 填写。判断依据是整份文件，包括当初用来选定规则的那些日期。按日记录满两年，而一年中高出现金的收益超过年化波动的三倍时，回答会首先提醒：这么高的收益多半是用到了当时还不知道的价格，请把每个决定推迟一个交易日再运行一次。三倍是我们自定的界限，高于长期的每日记录所能保持的水平；超过它并不证明有错。
- **存入或取出的资金不是收益。** 名为 `deposit`、`withdrawal` 或 `cash_flow` 的列中有资金进出时，不判断这份文件；净值在某天跳变，而其他行和指数都没有类似变动时，也不按净值判断。回答会指出该列或这些日期，并请你提供不计资金进出的每日收益率。较小的资金进出不会这样显现；按月记录的文件中，较大的也可能看不出来。没有资金进出列时，回答会说明：如果实际有过，会被算成收益或亏损。
- **两种单位都可能时，不作猜测。** `%` 符号、列名或 `--as` 可以说明 0.5 是账户的一半，还是百分之零点五。都没有时，采用使账户一年至少变动 1%、波动不超过 200% 的那种读法；两种都符合或都不符合时，会拒绝读取，并列出两种读法。如果一列只可能是百分比，另一列只可能是小数，也会拒绝，并指出这两列。
- **一个文件可以包含多个版本。** CSV 中须有日期，每个版本各占一列，内容为每日收益率或账户净值。回答取收益与波动之比最高的一个，也可用 `--kept` 指定所选的列；每个净值列或收益率列计为一次尝试，未读取的列会逐一说明原因，并给出同样数量、毫无预测能力的版本中，最好的一个仅凭随机波动达到的中位水平，以及超过概率仅为二十分之一的界限。计算时假定各版本互不相关，因此版本之间相似时，标准会偏严。文件无法说明是否还尝试过其他版本，可用 `--tries` 填写总数。计算时取历次填写的最大值，再次询问时填得更少不会降低标准；此时回答会补充说明，如果该版本在其他版本运行之前就已写定，按较少的次数需要多大幅度。
- **策略文件无法表达的规则也这样检验。** 卖空或借入资金的文件会被拒绝，并写明原因；日内交易也无法在此检验。请用自己的代码编写这类规则，再交来每日收益，或者把多头部分单独写成一个文件检验。

### 检验结论之后 {#what-comes-after-a-verdict}

未通过的文件都会说明距通过还差多少、影响最大的一到两个原因及其每年的百分点，以及针对这些原因的每种修改已有哪些依据。

- **每次修改计为一次尝试。** 回答会说明这个问题已尝试多少次、还剩多少次，以及哪一次的超额收益与误差之比最高。一个问题共十二次尝试，除非你另外给出次数。
- **如果追回全部成本和闲置资金的损失之后，文件仍会落后名单，回答会说明落后多少。**
- **接下来做什么，回答不作决定。** 无论结论如何，都可以对该文件做同样两件事：复制后修改一处；或放入不动用真实资金的账户，这需要先征得你同意。是否值得做其中一件，由智能体与你一起判断。

### 同时检验多个版本 {#judge-several-versions-at-once}

想法在 10 个名称下成立，和在 40 个名称下一样吗？每周调仓与每月调仓呢？在第一个版本运行之前，把每一个版本都列出来（最多三十个），一张表即可给出答案。

```powershell
alphalattice --workspace "<dir>" strategy judge my-idea --vary HOLD=10,20,40 --vary parts=1,3 --idea "Fewer names lead by more." --label "how many names" --chance 0.3
```

`--vary` 接受文件顶部的一行，以及要在其中尝试的值。每种组合都写成 `strategies/` 中的一个独立文件，你可以像其他文件一样阅读、编辑和检验它。自己手写的版本可以一起命名：`strategy judge calm calmer calmest`。

- **表格** 每个版本一行，按你给出的顺序排列：它改变了什么，一年期的领先及误差，最大回撤，交易成本，以及留作现金的比例。表格上方的一句话说明有几个版本通过。在任何编程应用中、任何时候都可以查看它。在最后一个版本结束之前，表格会显示进度，以及预计结束的时间。
- **标准从第一次运行起计入所有版本。** 八个版本使标准提高八级，对每一个版本都适用，无论哪个先运行。因此，尝试多个取值所付出的代价是应有的代价，且之后不会挑选其中一个。
- **它在你关闭编程应用时运行，** 按顺序一个版本接一个版本地运行。若计算机停止，它会在已到达的版本内继续。
- **你之前检验过的版本** 不会重新运行：其行显示它已有的记分卡，以及当时所对照的标准。
- **检查拒绝的版本** 会在表格中列出，并给出原因。它没有看到任何价格，因此不会抬高标准。若某个版本在之后的某天停止，只有它自己结束，然后运行下一个版本。
- **你可以提前结束。** 已运行的版本保留其结果；从未开始的版本不再计入其标准，也不计入之后的检验。再次提出同样的版本，它会接着运行尚未完成的部分。
- **每个版本在其自身文件所命名的名单上运行，** 并与该名单比较。`--vary "universe=index: SP500,industry: Technology"` 可以在多个名单上尝试同一规则。此时表格会增加一列显示名单，且不评出领先者，因为不同名单上的领先不属于同一场比较。某个名单的价格不在本机，是该版本自身的拒绝；其他版本照常运行。手写的名称须放在独立的文件中。
- **预先说明会尝试多少版本的研究，会对这一组版本设限。** 若某组版本数超过此数，整组都会被拒绝，并给出还剩多少个可以尝试。你可以少列几个，或用 `--search-overrun-reason` 说明理由。
- **同样的版本是同一组，** 无论你以什么顺序列出。多一个版本，则形成另一组。

在工作台中，研究记录把这一组显示为一个条目，点开即是它的表格。

### 把已检验的文件投入使用 {#put-it-to-work}

`strategy deploy` 就一个已检验的文件向你提出一个问题：它何时开始，它替代什么，以及记分卡的一句话结论。在你同意之前，什么都不会开始。

```powershell
alphalattice --workspace "<dir>" strategy deploy my-idea
```

- **你的同意也会打开那一年（保持关闭的那一年）。** 文件在第一天之前，先在这一年上运行，并向你展示它和其名单在这一年赚了多少。首次打开的日期会记录下来并一直保留；此后若日期更新或名单版本不同，再次同意时会重新运行这一年。结果不会收回你的同意：由你自己权衡。若要只停止这一个文件，请选择回答中提供的停用选项，或运行 `alphalattice strategy deactivate <package>`，并给出它所指明的策略包名称。有多个策略在运行时，不带名称的命令不会停用任何一个，只列出这些策略。其余策略保留各自的账户，每日计划也照常执行。

可加上 `--reason "停用原因"`，将你的原话保存在停用记录中。可在「记录」中查找，也可用
`strategy show --package <package>` 查看该策略的停用原因。
如果原因看起来包含凭据，策略仍会停用，回答会说明未保存原话。
- **同意仅针对那些确切的字节。** 编辑过的文件是另一个策略：需要重新检查、检验，并再次提出。已运行的那个，其决定由它自己的名称承担。
- **旧策略以同样的方式恢复：** 用其名称运行 `strategy deploy`。
- **它可以与当前运行的策略并行。** 在回答问题时选择"与之并行"，或在智能体转达你的同意时使用 `--beside true`。此时，每个策略在工作区既定的限制下保留自己的账簿和记录，并且每个策略都从纸面上的现金开始。上限按单个策略分别执行。每日计划开启时，新策略会自动加入；如不希望加入，请在同意时说明（`--off-schedule true`）。
- **它在检验时所用的名单上运行。** 每天的名单都按检验时的方式读取，并与按等份持有该名单进行比较。问题中会说明名单今天有多少家公司，其中有多少在本机有价格；其余的不进入账簿。名单变化无需新的结论。
- **名单在某天不足时，账簿保持原样。** 这发生在按规则生成的名单少于 30 个名称时，或超过十分之一的名称没有价格或没有因子时。当天会说明这一点，并列出这些名称。不会用其他名单的数据来填补。
- **它的风险以工作区自身的名单计量，** 页面上也会说明这一点。
- **文件需要最新交易日之前的价格。** 若价格止于更早的日子，回答会说明，并指明需要运行的数据更新。

### 设定纸面交易的上限 {#workspace-limits-on-paper-trades}

[`strategy limits`](../guide/handbook/commands.md#strategy-limits) 读取工作区对单只股票、行业、每日的新增与增持、减持与退出，以及回撤所设的上限。每日记录会显示哪些限制改变了拟议的交易。已有的持仓可以超过上限，因为限制本身不会强制减持。回撤暂停会阻止新增与增持，而其他允许的减持与退出仍可继续。智能体可以收紧已有的上限。

使用 [`strategy set-limit`](../guide/handbook/commands.md#strategy-set-limit) 来申请上限，或在暂停后恢复新增与增持。在设立新上限、放宽或取消上限，或在暂停后恢复新增与增持之前，服务（Host）都会请你做决定。

## 编写模型 {#a-model-of-your-own}
模型是工作区 `models/` 文件夹中的一个 Python 文件。它说明每一天哪些名称预期会比其他名称赚得更多，自身不持有任何东西。用三条命令，就能把想法变成对它价值的检验：

```powershell
alphalattice --workspace "<dir>" model new my-model
alphalattice --workspace "<dir>" model check my-model
alphalattice --workspace "<dir>" strategy judge my-model --idea "Factors that paid lately go on paying." --label "ridge" --chance 0.3
```

`model new` 写出的文件已经能运行：对每个季度重新学习的全部因子做岭回归。你可以按需修改：

```python
name = "Slow ridge"
universe = "us-current-index-research"
ahead = 21
fit_every = "quarter"


def fit(day):
    x, y = day.learn(sessions=1260)
    ...
    return pd.Series(slope, index=columns)


def scores(day):
    return day.ranks.fillna(0.5) @ day.model
```

| 文件中的项 | 含义 | 是否必填 |
|---|---|---|
| `name` | 给人阅读的名称。 | 必填 |
| `universe` | 其名称获得评分的名单。 | 必填 |
| `ahead` | 从下一个开盘起，向前看多少个交易日。 | 必填 |
| `scores(day)` | 为每个名称给出一个数字。数字越大，表示它预期比其他名称赚得越多。 | 必填 |
| `fit(day)` | 从过去的日子中学到的内容，以 `day.model` 返回。 | 可选 |
| `fit_every` | `fit` 被调用的频率。 | 与 `fit` 一起使用 |

`day` 与[策略](#a-strategy-of-your-own)所获得的相同，但不包括策略所持有的内容。`fit` 的学习方式与[策略的学习方式](#let-it-learn-from-past-days)相同。`ahead` 只在文件顶部写一次，对两者都适用。文件没有任何办法向前看：每次只给它一天，之后的日子一概不给。

你略去的名称，或数字缺失的名称，当天没有评分。`model check` 还会针对每个因子询问一天，即没有任何名称具有该因子的那一天（例如数据源延迟时）。文件可以给部分名称评分，也可以全部不评分，但不能出错中断。`strategy judge` 在 `models/` 或 `strategies/` 中查找文件。如果两个文件夹中都有同名文件，请给出相对于工作区的路径，如 `models/my-model.py`。

`strategy judge` 对每个过去的日子询问文件，并把评分与每个名称之后 `ahead` 个交易日内的实际收益相对照。记分卡开头使用与策略相同的结论词，其背后是一个数字：排序。

- **排序** 的取值在 -1 到 1 之间。为 0 时，评分对名称之后赚钱的先后顺序毫无说明；为 1 时则是完美的顺序。好的模型通常只有零点零几。
- **`first_names`** 是它排在最前的 35 个名称，在扣除成本之前，比其余名称多赚的部分，即一份持仓可能承载的水平。
- **`months`、`years` 和 `lately`** 说明它是否仍然有效。`lately` 是最近六个月的交易日。
- **当名单中有足够多的名称既有评分又有收益时，这一天才被读取：** 一百个名称，或较短名单的五分之四。`names_read` 和 `days_left_out` 分别说明有多少名称具备这些条件，以及有多少天被剔除。
- **`since_written`** 与策略的做法相同，计算其字节首次录入以来的交易日数。日子足够多时，它在这些已检验的日子上给出排序。
- **它也计入已尝试的文件。** 模型和策略一起计数。基于五十个模型中最好者构建的策略，是对同样几年的第五十一次审视。
- **看得更远需要更多年份。** 相邻两天的收益大多共享交易日，因此日子按每 21 个交易日一段归并（若 `ahead` 的四倍更长，则按四倍 `ahead`）。一个结论词至少需要 504 个交易日和四段这样的日子。
  - 我们模拟了 100 个评分毫无意义的模型，时间跨度九年，前向 21 个交易日。该规则在 100 次模拟中有 4 次把其中一个判为优于名单。
  - Alpha 研究所打印的 t 值，会在 36 次中做出同样的判定。

一份记分卡说明某模型在某份名单上，如何为过去的名称排序。组合（book）需要支付成本，而这里不计成本。工作台的模型页面把它与研究训练过的模型并列显示，并列出它每个月的情况。

## 增加一个回答常见问题的工具 {#add-a-tool}

工具回答一个关于市场或你的持仓的小问题，例如"NVIDIA 今年涨了多少？"。智能体用 `alphalattice analyze look NVDA` 提出这类问题。它不需要目标，不需要确认，也不改变任何东西。

当智能体总是手工算出同一个答案时，就增加一个工具。先看已有的工具（见[负责模块](#source-owners-and-expected-changes)中列出的）：对其中一个增加新选项，往往就够了。

一个工具是 [tools](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/__init__.py) 下的一个文件夹。对于这类问题，文件夹的名字就是它的命令。[look](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/look/tool.json) 是可以照抄的范例。

| 步骤 | 文件 | 怎样知道它正确 |
|---|---|---|
| 1. 写下这个问题：用英文和中文各写出人们会怎样问它的三种说法，它可以针对什么提问，它的选项，以及它给出的每个数字及其单位：`fraction`、`usd`、`count`、`ratio` 或 `years`。另一个工具已有的选项（如 `names` 或 `since`）写成 `{}`，并保留其含义。它的 `shelf` 即插件页面上对它的说明：用一句话说明它做什么、不用于什么、它的图标，以及它可以读取、写入和访问的内容。 | `tool.json` | 第 6 步会指出缺少的部分、重名或它不认识的字段。 |
| 2. 计算答案。`answer` 按名称接收选项和服务的读取器，并返回一个 `Told`。 | `work.py`，以及 `__init__.py` 中的一行 | 它的测试，第 7 步。 |
| 3. 用两种语言写出它的回答语句。 | `words.json` | 第 6 步比较两种语言。 |
| 4. 说明答案的含义，以及何时它会产生误导。 | `knowledge.md` | 第 6 步拒绝空白条目，并根据声明写出"如何使用"。 |
| 5. 说明每个数字依据的方法。`shelf` 中的 `methods` 把答案的字段与[方法记录](#a-record-of-a-method)连接起来；方法只在某些情况下使用时，写 `when`。由多个命令组成的工具，用 `given_by` 说明哪些命令给出某个字段（当不止第一个命令时）。不计算任何结果的工具写 `"NOTHING_WORKED_OUT"`。答案中不依托任何方法的结果，放在 `as_held` 中。 | `tool.json`，以及 `src/alphalattice/methods/` 中为没有方法的数字所写的文件 | `pytest tests/structural/test_method_records.py` 会列出每个缺少方法的数字。 |
| 6. 把它接入产品。每次修改声明或文字后都要重新运行：`python -m devtools.architecture.operation_registry --write`，然后运行 `python scripts/build_local_web_ui.py`。 | 无需手工改动 | 第一条命令不输出任何内容。该工具会在 `alphalattice analyze --help` 中与 `look` 并列出现。 |
| 7. 用你能心算出结果的价格来测试它。每个测试都要说明它证明什么，并[先行登记](https://github.com/xinglin-li/alphalattice/blob/main/tests/README.md)。 | `tests/unit/tools/<question>/test_work.py` | 你改动计算时，测试会失败。 |
| 8. 用真实数据提问，并仅依据存储的价格，用另一种方式重新算出每个数字。 | 无 | 两者一致。 |
| 9. 告诉智能体何时使用它：加一行，写明人们的说法、命令，以及对答案应怎样表述。第 6 步的第一条命令据此写出研究技能的索引页，`python scripts/materialize_claude_host.py` 写出供 Claude Code 使用的副本。 | [requests.json](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/requests.json) 中 `guide` 下的各行 | 智能体收到你三句话中的任何一句时，会调用你的工具。 |

**只是把已有命令放进插件页面的工作**，不需要代码。它的文件夹只需一个 `tool.json`，写明名称、`commands` 和 `shelf`，如 [strategy_test](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/strategy_test/tool.json) 所示。一个命令只属于一个工具，因此每次使用只计一次。

**服务交给工具什么。** 在 `tool.json` 中写明所需的读取器：

- `courses(names)` 给出每个名称在各交易日的走势（以一美元计），每个交易日一行。名称是一个代码，如 `SPY`、`book`、`strategy:<name>` 或 `sector:<name>`。代码和行业与 `data ask` 所读取的相同。公司以代码查询；工作区拥有 SEC 公司文件后，才能识别公司名称。服务会拒绝未知名称，并给出最接近的名称。
  - 写成 `courses(names, beside=True)`，在同一次读取中加入 SPY 和第一家公司所属的行业。
  - 没有名单收录的公司，会先被引入本机：其走势中的 `listed` 为 `false`。没有价格的名称，或本机没有的策略或行业，会被剔除，并在 `lacks` 中说明。
  - 写成 `courses(names, every=True)`，则改为拒绝，适用于需要每一个名称的工具。
- `book_now()` 给出正在运行的策略所持有的内容。
- `last_filings(symbol)` 给出一家公司最近的公告。
- `session_after` 给定一天和一个数目，返回其之后那么多个交易日。`said_ranges(of)` 给出某上市股票或某行业此前已预测过的区间。

**所有工具均须遵守以下规则。**

- **它从收盘算到收盘。** 若名称中含有组合或策略，则从开盘算到开盘，因为策略在开盘时交易。答案中的 `basis` 说明采用哪一种。
- **最后一天是存储中有收盘价的最后一个交易日，** 而不是时钟上的日子。
- **每个数字都说明它依据什么：** 它的天数、数量，以及有误差时的误差。声明中给出其单位。
- **并列的对象在相同的日子上比较。** [readers.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/protocols/plugin_contract/readers.py) 中的 `together` 给出它们在所有对象都有交易的日子上的收益，跨越空缺的部分不计入。
- **完全无法回答的问题，以名称拒绝。** 抛出附带代码的 `NotHeld`，并在 [refusal_words.json](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/refusal_words.json) 中写下它的说明和下一步做什么。
- **数据无法说明的内容被剔除，并在 `lacks` 下注明。** 写明它需要什么，以及现有什么。不以任何东西替代。
- **统计量取自其负责模块。** 例如波动率和最大回撤取自 [metrics.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py)，使页面与工具的数字不会不一致。
- **没有价格的交易日不是平静的一天。** `daily()` 和 `path()` 将其留空，需要它的数字则被剔除。
- **它不给建议，也不获取任何数据。**
- **它不改变任何东西。** 做预测的工具须声明 `"effect_mode": "KEEPS_A_PREDICTION"`，并使用 `keep` 这一读取器（其他工具拿不到它）。`keep(forecast)` 把预测记录一次，以便市场对其标注，并返回仍然有效的那一个：该类事物、该日、该期限中的第一个，若市场此后已开盘则返回无。答案会说明是哪一种。预测须说明它打算多久成立一次，以及这类预测过去成立过多少次。[foretell](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/foretell/tool.json) 是范例。

**同一问题的第二种方法**，是 `work.py` 旁边 `methods/` 文件夹中的另一个文件。只有一种方法时，它直接写在 `work.py` 中。

### 写一份方法记录，说明数字如何算出 {#a-record-of-a-method}

记录说明一个数字如何算出。每个结果对应 [methods](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/methods/__init__.py) 中的一个 JSON 文件，无论有多少工具给出它，同一配方只写一份。**插件页面**会在使用它的每个工具下打开它。`alphalattice search docs "VaR"` 也用它来回答，无论提问的是数字的名称，还是人的口语。[value-at-risk](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/methods/value-at-risk.json) 是可以照抄的范例，[`methods.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/methods.py) 说明每个字段的含义。

- **给它一个 `id`，** 即其文件名。工具的声明、另一份记录和问题都按它引用，因此文字改变时它保持不变。
- **用两种语言写，** 写法与专业报告一致。
- **不要写入代码中已有的数字。** `numbers` 指明常量，例如 `alphalattice.tools.book_risk.work:ONE_IN_TWENTY`，句子中则保留其位置：`{quantile:.4f}`。代码改变时，句子随之改变。
- **公式比句子说得更多时，在 `formulas` 中写出。** 写明它给出什么、其 TeX 写法，并在 `where` 中说明每个字母的含义（其中包括代码中的数字）。
- **说明它的来源：**
  - 论文的键写在 `sources.json` 中；
  - 若是我们自己选择的，在 `ours` 中说明原因；
  - 库自身的对象写在 `library` 中；
  - 在 `guide` 中写明该库用户指南中解释它的章节，并对应其源码的某一个提交。
- **说明它在哪里失效：** 何时失效，如何察觉，以及届时应做什么。
- **说明它经过了什么检验。** 写出做检验的测试；若尚无任何测试，则写 `null`。
- **用 `example` 演算一个小案例，** 只使用库。测试会读取其代码行，逐一核对其中写出的每个数字：须是 `given` 所给出的，或记录的 `numbers` 所命名的。代码行并不运行。配方中的数字在代码行中以 `numbers` 里同名的变量出现；示例也在自己的 `numbers` 中列出它（如 `quantile = ndtri(0.95)`），因此代码中的数字一改，示例即失败。其余数字属于该案例，由 `given` 说明。

## 增加公式因子 {#formula-extension}

[公式因子](../guide/handbook/formula-factors.md)描述了有界的数值语言和预处理配方。你可以对所选输入请求一份方案，并针对兼容的因子交接（Factor-handoff）Alpha 证据做试验，或针对基于它构建的组合（Portfolio）做试验。检查审核的契约、覆盖范围、比较结果和搜索次数。完成审核并不启用该因子。`NOT_COMPARED` 不声称指标有任何变化。

有资格的因子在**特征**中启用后，会增加一条日频目录条目。下一次数据更新会重建面板；较早的面板保留其记录的目录。按时点（point-in-time）计算的公式，在采纳的配方下可以合格。行业收益类公式仍仅供研究，直到日频构建带上其行业输入为止。

## 增加随产品提供的 Alpha 模型 {#alpha-model-extension}

这是为随产品源码一同提供、并由 Alpha 研究拟合的模型所走的路径。若要在你的工作区中做研究，请写[你自己的模型](#a-model-of-your-own)。先用脚手架命令创建一个可编辑的模型声明：

```powershell
alphalattice model scaffold --save-declaration "<workspace>/output/<session>/model.yaml"
```

修改你的模型的声明，然后创建其适配器和契约测试：

```powershell
alphalattice model scaffold --file "<workspace>/output/<session>/model.yaml"
```

通过 `model list` 读取模型的契约和沙箱。`model check <model-id>` 检查协议、轴、路由和确定性行为，包括单独预测一行的情况。若依赖项不在锁定之内，须按指南中所述的项目依赖决定办理。

`model sandbox <model-id>` 在运行检验之前复制工作区，因此源工作区必须静止，且其服务（Host）已停止。它使用该模型和配方，运行由 `--file` 提供的 Alpha 研究，检查此前已存储的结论，并记录这次试验。若未提供研究，它使用最近一次已完成、且指定了某模型的 Alpha 开发研究。加上 `--keep` 可保留副本以供检查。

模型是否启用由你决定。你可以在**插件页面**上决定，也可以回答智能体的一行问题；智能体通过 `model activate` 并附上 `person_confirmation`，转达你的话。启用要求同一声明和数值绑定已通过契约与沙箱检验。更改后的模型不继承旧的通过结果。停用会取消目录准入；已保存的研究保留其确切的回读结果。模型启用与家族合格是两回事：检查、沙箱或有利的研究结果，都不能证明未来的表现。

家族合格与当前重拟合的规则，见[选择研究问题](../guide/handbook/research-flows.md#choose-the-research-question)。
