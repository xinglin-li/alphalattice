# 扩展研究能力

把一个想法写成策略、模型或工具，由 AlphaLattice 用同一套规则检验。先说出想法：

```text
写一个策略：持有过去一年波动最小的 50 只股票，检验它能不能跑赢等权持有整个名单。
```

智能体写出一个 Python 文件，先检查能否运行，再逐日回测。下面是这个策略在标普 500 工作区中的真实结果：

> 无法与随机波动区分。2017-12-22 至 2025-12-18，策略扣除成本后的年化收益率为 10.0%，同期等权持有名单为 15.7%，每年落后 5.9 个百分点。最大回撤为 31%，名单为 36%。
>
> 这是该工作区第 19 个受检验的文件，要认定优于名单，每年须领先 12.1 个百分点。

组合的回撤小于名单，但没有带来超额收益。这类结论同样留在研究记录里，下一项研究会先读到。

## 选择扩展方式 {#source-owners-and-expected-changes}

| 想做什么 | 写什么 | 从哪里开始 |
| --- | --- | --- |
| 规定每天持有哪些股票 | `strategies/` 中的一个文件 | [策略](#a-strategy-of-your-own) |
| 预测哪些股票表现更好 | `models/` 中的一个文件 | [模型](#a-model-of-your-own) |
| 增加一个可用公式表达的因子 | 一条公式 | [公式因子](formula-factors.md) |
| 用代码计算因子，或接入自己的数据 | 一个插件 | [插件](plugins.md) |
| 让智能体直接回答一类常见问题 | 一个工具 | [工具](#add-a-tool) |

前四项在工作区中完成，不需要修改 AlphaLattice 的源码。

## 编写策略 {#a-strategy-of-your-own}

三条命令依次创建、检查和检验。自己在终端运行时，要加上 `--workspace`，见[使用命令行](cli.md#workspace)。

```powershell
alphalattice strategy new low-vol
alphalattice strategy check low-vol
alphalattice strategy judge low-vol --idea "波动小的公司跌得少，长期累计下来会更好。" --label "低波动" --chance 0.3
```

`strategy new` 写出一个可以运行的文件。上面的例子改成这样：

```python
name = "低波动 50 只"
universe = "us-current-index-research"
parts = 21
largest_name = 0.05


def positions(day):
    calm = day.factors["vol_252"].dropna().nsmallest(50)
    return dict.fromkeys(calm.index, 1 / 50)
```

- `positions(day)` 返回下一个开盘起持有的股票和权重，合计不超过 1，其余为现金。
- `day` 提供当天的 `factors`、`ranks`、`sector`、`returns` 和 `held`。文件只能看到这一天及之前的数据，不能联网或读取其他文件。
- `universe` 是可以持有的名单，这里是工作区自己的名单，也可以[换一份](#judge-it-on-another-list)。
- `parts` 把资金分成若干份，每个交易日调整一份。`largest_name` 是单只股票的权重上限。

`strategy check` 用虚构的行情试运行，出错时指出行号和修改方法。通过只说明文件能运行，不说明收益。

检验前要写下想法、标签和你估计的跑赢概率，之后不能更改。每次只改一处时，用 `--like` 从原文件复制，再用 `--change` 说明改了什么：

```powershell
alphalattice strategy new low-vol-30 --like low-vol
alphalattice strategy judge low-vol-30 --idea "只留下波动最小的 30 只，差别会更明显。" --label "低波动" --chance 0.3 --change "持有数从 50 只减为 30 只。"
```

也可以不写代码，直接按一张[已保存的表](research-flows.md#steps)选股，例如每周持有 `rise` 一列得分最高的 20 只：

```powershell
alphalattice strategy new best-ranks --from-table Ranks --score rise --names 20 --keep 30 --days weekly --largest 0.05
```

表格有可重跑的步骤，才能在每日运行前重算评分。从文件或脚本导入的表格只能用来检验，读取它的策略不能启用。

## 一次检验多个版本 {#judge-several-versions-at-once}

开跑前把全部版本一起提交。已有文件就依次写出文件名；要改同一个文件的取值，用 `--vary`。一个任务依次检验，表格按提交顺序列出各版本。判定门槛从第一项起就计入整组中可检验的版本。单个文件检查失败时会列明原因，其余版本继续。用同一个请求可查看进度。

## 阅读检验结果 {#verdict}

结果以一个判定开头，比较的是策略与等权持有整个名单，双方都按单边 5 个基点扣除成本：

| 判定 | 含义 |
| --- | --- |
| 优于名单 | 领先幅度超过运气所能解释的范围，且每天的成分股已知 |
| 现有名单无法支持判断 | 领先幅度足够，但名单只含今天的公司，不能证明有效 |
| 无法与此前文件区分 | 领先幅度足够，但此前检验过的文件已经体现 |
| 无法与随机波动区分 | 多数策略的结果，包括一些合理的想法 |
| 逊于名单 | 落后幅度超过运气所能解释的范围 |
| 样本期限不足 | 可检验的日期少于两年 |
| 未能运行 | 文件在某一天出错，结果写明日期和修改方法 |

- **试得越多，要求越高。** 每检验一个新文件，所需的领先幅度都会提高。
- **标普 500 工作区得不到「优于名单」。** 名单只含今天的公司，漏掉了已经离开的。纳斯达克 100 的成分股按日期都有记录，策略文件可以在那里检验。
- **至少需要四年行情。** 一年用于计算首日的因子，两年用于检验，最后一年留到启用时才打开。
- **结果可以复算。** 用检验结果中的 `trial` 运行 `alphalattice strategy reproduce <trial>`，一致时返回 `SAME`，不一致时列出每一处差异；缺少所需数据时返回 `CANNOT`，并写明缺什么。

要在自己的工具里研究，`strategy days` 把每天的因子和收益率导出为 Parquet，最后一年除外：

```powershell
alphalattice strategy days --first-day 2024-01-02 --last-day 2024-12-31
```

## 换一份名单检验 {#judge-it-on-another-list}

```text
同一个策略，只在医疗行业里再检验一次。
```

文件中的 `universe` 默认是工作区自己的名单，也可以从中另取一份，不需要重新下载数据：

| 写法 | 名单 |
| --- | --- |
| `"index: SP500"` | 指数在每一天的成分股。大名单可用 `SP500`、`NASDAQ100` 和 `DJIA` |
| `"industry: Healthcare"` | 一个行业的公司 |
| `"names: AAPL, MSFT, NVDA, ..."` | 你写明的公司，30 至 400 家 |
| `"largest: 200"` | 每天取此前 21 个交易日成交额最大的 200 家 |

- 比较对象随之改为等权持有这份名单。每份名单每天至少要有 30 家公司。
- 换一份名单就是一次新的检验，同样会提高所需的领先幅度。
- 今天选出的公司和行业会让过去显得更好，策略和名单都受影响，结果开头会先说明。
- 本机首次读到指数名单之前的日期，用首次读到的成分股代替，结果写明有多少天如此。
- 纳斯达克 100 工作区只能从该指数的公司中取行业、公司或成交额最大的若干家。

启用后，策略每天使用检验时的那份名单，不必与工作区自己的名单相同。

## 启用策略 {#put-it-to-work}

```powershell
alphalattice strategy deploy low-vol
```

命令只提出一个问题：从哪一天开始、替换哪个策略、检验结果如何。你同意后才会启用。同意的同时会打开此前保留的最后一年，把策略在那一年的表现给你看。修改过的文件是另一个策略，要重新检查和检验。

只停用这一个策略时，运行 `alphalattice strategy deactivate <package>`，名称在启用后的回答里。不写名称会停用所有运行中的策略。

## 策略上限 {#strategy-limits}

`strategy limits` 列出个股、行业、单日增持与减持、回撤四项上限。上限约束每次调仓；原有持仓已经超过上限时，不会因此减持。回撤超过上限后暂停增持，减持照常。

用 `strategy set-limit` 提出变更。设定、放宽、取消，以及暂停后恢复增持，都需要本人同意。智能体可以自行收紧。

## 编写模型 {#a-model-of-your-own}

模型只给每只股票打分，不决定持仓：

```powershell
alphalattice model new my-model
alphalattice model check my-model
alphalattice model judge my-model --idea "近期有效的因子会继续有效。" --label "岭回归" --chance 0.3
```

生成的文件是一个每季度重新训练的岭回归，可以直接运行。检验比较得分排序与此后实际收益率的排序，取值在 -1 到 1 之间，0 表示没有关系，好的模型通常只有百分之几。模型与策略合并计算检验次数，结果不含交易成本。

## 增加工具 {#add-a-tool}

智能体反复手工计算同一个答案时，才值得写成工具。先运行 `alphalattice lookup "想问的问题"`，确认现有工具确实不能回答；很多时候给现有工具加一个选项就够了。

一个工具是源码 `src/alphalattice/tools/` 中的一个文件夹，以 `look` 为范本，需要四个文件：

1. `tool.json`：回答什么问题，中英文各三种问法，有哪些选项，每个数字的单位。
2. `work.py`：计算过程。
3. `words.json`：中英文的回答句式。
4. `knowledge.md`：答案的含义，以及什么情况下会误导。

工具只读数据，不联网，不给投资建议。数据不足以回答的部分列在 `lacks` 中，不用其他数字代替。注册、测试和用真实数据复核的步骤见[英文指南](https://alphalattice.dev/docs/guide/handbook/extending/#add-a-tool)，各类改动对应的目录见[改动应该放在哪里](where-a-change-goes.md)。
