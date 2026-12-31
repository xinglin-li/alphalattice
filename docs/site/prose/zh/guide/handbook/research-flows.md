# 从研究问题到可复核的结果

直接说出你想知道的事。智能体选用合适的工具，回答写明数据覆盖哪些日期、误差多大，以及哪些情况无法判断。例如：

```text
上个月跌幅最大的股票，接下来一个月会不会反弹？
```

智能体把名单中的公司按过去 21 个交易日的涨跌分成十组，比较各组此后 21 个交易日的收益率。在标普 500 工作区中，用截至 2026-12-22 的十年行情计算，结果是：

> 无法认定会反弹。跌幅最大的一组此后平均收益率为 1.88%，涨幅最大的一组为 1.47%，相差 0.41 个百分点，标准误为 0.36 个百分点。差距是标准误的 1.15 倍，低于判定所需的 2.04 倍。
>
> 名单只含今天的公司，已倒闭或被并购的不在其中，下跌股票的后续表现可能因此偏高。

## 选择问法 {#choose-the-research-question}

下面这些问题几秒内就有答案。一只股票的表现在新文件夹里也可以直接问，缺少名单时，行业一项会注明缺失。

| 想知道什么 | 可以这样说 | 回答包括 |
| --- | --- | --- |
| 一只股票的表现 | 英伟达从 9 月 22 日到现在怎么样？ | 收益率、波动率、最大回撤和同期标普 500 |
| 两只股票的差别 | 摩根大通这三年真的比美国银行好吗？ | 年化差距及其标准误；差异不显著时，说明约需再积累几年数据 |
| 随什么波动 | 埃克森美孚主要跟着什么波动？ | 大盘和所属行业各解释多少，近 63 个交易日有无变化 |
| 可能的波动范围 | 苹果下周可能在什么范围？ | 按十次命中八次设定的价格区间，以及过去的实际命中率 |

对应的命令依次如下。自己在终端运行时，要加上 `--workspace`，见[使用命令行](cli.md#workspace)。

```powershell
alphalattice analyze look NVDA --since 2026-09-22 --amount 10000
alphalattice analyze compare JPM BAC --since 2023-12-22
alphalattice analyze relate XOM
alphalattice analyze foretell AAPL --ahead week
```

第二条命令的回答是：

> 2023-12-22 至 2026-12-22，共 751 个交易日：摩根大通收益率 +95.8%；美国银行收益率 +49.4%。美国银行年化落后摩根大通 8.9 个百分点（标准误 7.9 个百分点），差异不显著，按当前差距约需再积累 7 年数据。

价格区间只依据历史行情，不考虑新闻，也不判断涨跌：仅凭一只股票自身的历史判断次日方向，正确率为 51%。

因子和模型研究在按标普 500 准备的研究工作区里进行，纳斯达克 100 的工作区用于检验[策略文件](extending.md#a-strategy-of-your-own)。因子检验默认比较 1 个交易日后的收益率，也可以选 5 或 21 个交易日。持有期约一个月时，对智能体说「按 21 个交易日检验」。

想知道两只证券的价差是否会回到原来的水平，可以用 `analyze gap`。它按共同交易日期分段，在前一段拟合两者的关系，再用后一段检验这项关系。回答写明拟合期、后来收敛的情况和是否出现变化。

## 查询和导出数据 {#ask-the-data}

本机保存的行情、公司、指数名单和公告都可以用一条只读的 SELECT 查询。`data show` 列出每张表、每一列的含义和覆盖的日期。

```powershell
alphalattice data ask "SELECT symbol, name FROM company WHERE name ILIKE '%berkshire%'"
alphalattice data take --list SP500 --fields close --first-day 2016-12-27
alphalattice data fetch RKLB
```

- `data ask` 一次最多返回 1,000 行，每个问题限时 20 秒。超出限制会停止，并说明怎样缩小范围。
- `data take` 把整张表写成 CSV，最多 5,000,000 行，存放在工作区的 `output/taken` 文件夹，不会自动删除。
- `data fetch` 从 Yahoo 获取名单以外的美国上市股票或 ETF，每只十年日行情，一次最多 20 个代码。工作区须允许联网。

## 分步检验一个规律 {#steps}

本页开头的问题写成步骤，存为 `steps.json`：

```json
[
  {"do": "transform", "new": {"past": "ts_sum(log(1 + total_return), 21)"}},
  {"do": "sort", "by": "past", "outcome": "after_21", "groups": 10}
]
```

```powershell
alphalattice analyze table "SELECT day, symbol, sector, total_return FROM price" --steps "@steps.json" --save-as losers
```

`past` 是信号，`after_21` 是此后 21 个交易日含分红的收益率。结果表保存七天，下一个问题可以从 `losers` 开始；加上 `--keep-always true` 则长期保留。

- 信号用到之后日期的数据时，请求会被拒绝。
- 同一项研究每查看一次后续收益，判定所需的倍数就提高一次。上面的结果是第一次查看，第二次即升至 2.36 倍。
- 数据不足三十个月时，只给数字，不作判定。

先在步骤中加入 `{"do": "check"}` 核对数据。它分别报告应有而缺失的记录、行情缺口、未结数据问题、可疑价格和各列可知的日期，并写明哪些检查没有运行。该步骤不读取未来收益，也不计入查看次数。

要在其他变量相同的条件下检验信号，在 `regress` 中用 `on` 指定评分列，`beside` 指定控制变量，`outcome` 指定后续收益。比较在同一批数据上得到的调整前后系数，并查看误差和未能检验的日期。

评分由语言模型生成时，在 `transform` 的 `made_by` 中给这一列同时注明 `model` 和 `knowledge_ends`。截止当日及之前的记录单独列示，`sort` 和 `test` 只用截止日之后的数据作判定。策略检验也只以截止日之后的数据为依据。后续样本不足时，不能给出判定。若要对这类评分做 `regress`，请先按截止日期筛选表格。

要与其他 Python 库一起使用，可以让智能体写脚本，再用 `alphalattice script run spread.py` 运行。脚本里比较过多少个版本，在正式检验时用 `--tried-in-scripts` 报告，这些版本计入检验次数。

## 写下长期要求 {#say-how-research-should-go}

希望今后的研究都照某个要求做，说一次即可：

```text
以后的研究多看小公司。
```

智能体按原话保存，并用一句话告诉你。此后每项研究开始前都会先读到最近的五条，结束时说明采用了哪几条，或为什么没有采用。

```powershell
alphalattice direction keep --said "以后的研究多看小公司。"
alphalattice direction list
```

长期要求只影响选题，不授予权限，也不改变检验结论。只针对某一项研究的要求不会保存。这些要求留在本机：备份中有，报告、导出文件和追踪记录中没有。「经验」页的「长期要求」列出每一条、起始日期和提供给了多少项研究；不再需要时，在那里撤回，或告诉智能体撤回。

## 审阅完成的研究 {#review-finished-work}

得出结果的研究、因子检验和回测会在工作台的**评估**页列出 30 天，之后仍可凭编号补充意见。读过结论后，可以采纳、重做或弃用，并附一句说明，也可以直接告诉智能体。你的原话会转达给智能体，检验结论不变；采纳不等于启用策略，之后也可以改。每日更新不在此处等待审阅。

## 继续以前的研究 {#find-any-earlier-work}

用名称就能接着做：

```text
接着做低波动那项研究。
```

也可以自己查找。报告上显示的 ID 后八位就足以打开一项研究：

```powershell
alphalattice record list --kind research --words "低波动"
alphalattice record show 3f9a21bc --export
alphalattice experience recall --query "扣除成本后的动量" --limit 5
```

`--export` 把报告存为工作区 `output` 文件夹中的一个网页，内容包括问题、结论、依据、未完成的部分、经验和下一步。中断或放弃的研究也有报告，写明停在哪里、原因，以及怎样继续。

新研究开始时，智能体会读到最多三项相近的旧研究：先是你弃用的，再是未通过检验的。每项研究结束时留下一至三条经验，注明依据哪几次检验。尚未被后续研究证实的经验，标为未验证。

## 判断结论能支持什么 {#read-review-standing-and-claim-limits}

任务完成只说明计算已经结束。研究、组合和复核的结果另有五项状态：

| 状态 | 可以依据它时 | 其他常见取值 |
| --- | --- | --- |
| 与基线比较 `comparison` | `COMPARED` | `NOT_COMPARED`：不能说有提升或下降 |
| 执行 `execution` | `SUCCEEDED` | `RUNNING`：仍在运行；`STOPPED`：中途停止，附原因 |
| 契约 `contract` | `PASSED` | `FAILED`：不能作为依据；`NOT_CURRENT`：方法已更新，需要重新计算 |
| 证据 `evidence` | `QUALIFIED` | `DEVELOPMENT`：可用于研究决定，不是独立验证；`SCREENED_OUT`：没有检出效果 |
| 激活 `activation` | `ACTIVE` | `HELD`：暂时不能激活，附原因 |

已发布的复核也可能不完整，报告会列出未能读取的公告。研究结果不保证未来收益，也不是交易指令。策略的判定方法见[检验策略是否领先](../strategy-lead.md)，八个版本的完整案例见[动量策略的八次检验](../../examples/momentum-trials.md)。
