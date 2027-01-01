# 改动应该放在哪里

先在下表中找到你要添加或修改的内容，打开范例，照着它的样子写，然后运行检查。本页供改动 AlphaLattice 的人或智能体使用。使用前请先读[请求索引](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/intents.md)。

你自己的策略、模型、因子或数据源，无需改动产品即可使用：它们放在你的工作区中。其他一切，都要在源码检出目录中修改，并使用其[锁定环境](https://github.com/xinglin-li/alphalattice/blob/main/CONTRIBUTING.md#first-run-from-a-source-checkout)。

| 要添加或修改 | 放在哪里 | 照抄 | 运行 | 什么会拒绝错误 |
|---|---|---|---|---|
| **一个策略** | 工作区中的 `strategies/`，一个 Python 文件 | `alphalattice strategy new my-idea` 写出一个能运行的文件 | `alphalattice strategy check my-idea`，然后 `strategy judge` | 检查在第一处错误处停止，并给出行号、日期和需要修改的内容。[更多](../../reference/extending-workspace.md#a-strategy-of-your-own) |
| **一个模型** | 工作区中的 `models/`，一个 Python 文件 | `alphalattice model new my-model` 写出一个能运行的文件 | `alphalattice model check my-model`，然后 `strategy judge` | 与策略的检查相同。[更多](../../reference/extending-workspace.md#a-model-of-your-own) |
| **一个因子** | 声明中的一条公式，或需要代码时，工作区中的 `plugins/` | [公式因子](formula-factors.md)；`alphalattice plugin new my-factor` | 公式的试验和审核；`alphalattice plugin verify my-factor` | 公式的方案会说明它无法读取什么；验证器会指出步骤及其原因。[更多](plugins.md) |
| **你自己的数据源**，适用于答案需要代码才能读取的提供方 | 工作区中的 `plugins/`：一份声明和一个函数 | `alphalattice plugin new my-prices --kind data` 写出一个能运行的文件 | `alphalattice plugin record my-prices`，然后 `plugin verify` | 服务（Host）掌握其地址、速率、密钥和限额；验证器会指出什么会误导读者。研究尚不读取它的任何行。[更多](plugins.md#add-a-source-of-data) |
| **一个工具**：由一条命令回答的问题 | [`src/alphalattice/tools/<name>/`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/__init__.py)，一个文件夹 | 关于市场或持仓的问题，照抄 [`look`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/look/tool.json)；答案有其自身形式并带页面的，照抄 [`book_risk`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/book_risk/tool.json) | `python -m devtools.architecture.operation_registry --write`，然后 `python scripts/build_local_web_ui.py` | 第一条命令会指出缺少的部分、已被占用的名称或它不认识的字段。[更多](../../reference/extending-workspace.md#add-a-tool) |
| **一个带有自身前端的服务（Host）功能** | `src/alphalattice/control/product_host/<function>/`。`composition/` 把已有功能连接在一起。 | [数据准备](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/data_preparation/__init__.py) | 该功能自身包中的测试 | 检查会指出 composition 中的新文件及其应在的位置，也会指出已经离开、却仍被列出的文件。 |
| **两个工具共用的统计量** | 由其负责模块承担：波动率、最大回撤和夏普比率在 [`metrics.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py)，beta 在 [`active_metrics.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/active_metrics.py)，排名和检验在 [`screening_statistics.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/validation/screening_statistics.py) | `metrics.py` 中的 `sharpe_ratio` | 调用它的工具的测试 | 合并前，维护者的检查会拒绝另写一遍的夏普比率、beta 或秩相关，并指出其负责模块的名称。 |
| **一条命令** | 命令属于某个工具：其文件夹带来命令、字段和帮助 | 同工具 | 同工具 | 同一条命令会拒绝在前端手工写入的操作。 |
| **一个页面** | 工具的页面是其文件夹中的 `page.js`，声明中的 `page` 会为它在导航中添加一行。其他页面是 `src/alphalattice/interface/local_application/assets/workbench-source/js/app/` 中的脚本，并列在构建列表中。 | [`book_risk/page.js`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/book_risk/page.js) | 工具的两条命令 | 第一条会指出无人绘制的页面，以及工作台没有的行或图标。 |
| **页面上的一个词** | 工具自己的：其文件夹中的 `words.json`。其他的：[`messages.json`](https://github.com/xinglin-li/alphalattice/blob/main/config/registries/messages.json)，中英文写在同一行 | [`book_risk/words.json`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/book_risk/words.json) | 工具的两条命令 | 第一条拒绝只有一种语言的工具用词，或遗漏了另一种语言中某个数字的用词。 |
| **一个数字如何算出** | [`src/alphalattice/methods/`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/methods/__init__.py)，每个方法一个 JSON 文件；工具 `tool.json` 的 `shelf` 中的 `methods` 把它与工具的数字相连 | [`value-at-risk.json`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/methods/value-at-risk.json) | `python -m pytest tests/structural/test_method_records.py tests/unit/knowledge/test_methods.py` | 它会指出某个工具的数字没有方法，指出代码中持有的带类型数字，以及不存在的论文、测试或库对象。[更多](../../reference/extending-workspace.md#a-record-of-a-method) |
| **一条知识条目** | `src/alphalattice/foundation/resources/knowledge/<kind>/`，一个 JSON 文件；其来源写在该类型旁的 `sources.json` 中。[`known.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/known.py) 说明每个字段的含义 | [`an-empty-answer.json`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/resources/knowledge/data/an-empty-answer.json) | `python -m pytest tests/unit/knowledge/test_known.py` | 它拒绝没有阅读记录的来源，以及同一数字在两条条目中出现、或只用一种语言讲述的情况。它无法判断来源是否真的打开过：写日期之前，请自己打开来源。 |
| **一条拒绝** | 它说什么、下一步做什么：[`refusal_words.json`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/refusal_words.json)。其负责模块与类型：[`refusals.json`](https://github.com/xinglin-li/alphalattice/blob/main/config/registries/refusals.json) | `analysis.name_unknown`，两个文件中都要有 | `python -m devtools.architecture.operation_registry --write` | 提交检查会拒绝那些代码中没有负责模块的文字。 |
| **一个智能体的应用** | `src/alphalattice/control/product_host/plugins/agent_apps/`，一个 JSON 文件 | [`claude-code.json`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/plugins/agent_apps/claude-code.json)；最短的写法见[文件的最简内容](plugins.md#the-least-a-file-says) | `python -m alphalattice.interface.local_application.native_setup check-app my-agent.json` | 它逐项列出有问题的字段，并给出最接近的可用写法。[更多](agent-apps.md) |
| **一个公告来源** | 你自己的一个包，带 `plugin.json`，并在入口组 `alphalattice.evidence_sources` 中有一个入口点 | [`recorded_plugin.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/evidence/alternative_evidence/sources/recorded_plugin.py) | 它自己的测试，然后由人审阅其代码 | 服务（Host）在发布前检查它返回的每个单元。[更多](plugins.md#installed-evidence-sources) |
| **一个价格来源** | [`providers.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/providers.py)：一个符合 `MarketDataProvider` 形式的类，并按 `market_provider` 的名单声明来命名 | `YFinanceMarketDataProvider` | `python -m pytest tests/unit/market_data_ops/sources/test_providers.py` | 抓取到的行在存储之前全部检查，无法正确的行会被指出。 |

## 写一条会按数量变化的消息 {#write-a-message-that-counts}

其他数量的英文形式写在 `words.en` 中。当另一种形式写作 `"{n} sessions"` 时，在 `words` 旁添加 `"one": {"by": "n", "en": "{n} session"}`。`by` 字段写明读者用来选择形式的数量。若一句话计数了两样东西，指明其名词随之变化的那个参数；单数句中，还要包括随之变化的动词。

把数量以该参数传给消息读取器。中文在 `words.zh-CN` 中使用其惯常形式。若"一"的现有写法不同，就在 `one.zh-CN` 中原样保留。若数量永远不可能为一，在 `never_one` 中写明原因。注册表会检查新的计数短语，并拒绝多余的中文形式。

## 每一行都要遵守的三条规则 {#three-rules-for-every-row}

- **让应用或数据源不同的，是其声明中的数据，绝不是代码中的分支。** 你新增的代码不应询问它是哪个应用或哪个数据源。若声明中没有区分它们的字段，就为所有应用和数据源都增加这个字段。仍然按名称询问 Codex 或 Claude Code 的旧代码，不要再增加；你改动它时，把其中的区分移入声明。
- **每件事只放在一处。** 命令表、命令参考、工具在词表中的行，以及工具页面的列表，都由声明写出。改动声明后运行其命令；不要编辑已生成的文件。
- **新测试从最小的层开始，** 并写明它所证明的要求。[测试指南](https://github.com/xinglin-li/alphalattice/blob/main/tests/README.md)列出了规则。

然后提交一个拉取请求（pull request），并在其中说明你有哪些无法检查的内容。
