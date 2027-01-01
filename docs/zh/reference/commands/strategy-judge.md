# strategy judge

提交已检查的策略进行评估，或读取现有评估。首次返回策略评估时，tried_before 的名单范围、排序和省略数量与 strategy check 相同。若无法找到改动来源，返回结果可列出最多三个相近的试验，并给出已填好第一个试验编号的重试命令。请用早先的试验编号，或者用策略文件名指向该文件当前的内容。

## 在 AlphaLattice 中使用

```console
alphalattice strategy judge <strategy_file>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `another-comparison` | boolean | 选填 |
| `changed-from` | string | 选填 |
| `file-kind` | string | 选填 |
| `sentence` | string | 选填 |
| `search-overrun-reason` | string | 选填 |
| `chance` | number | 选填 |
| `change` | string | 选填 |
| `claim` | object | 选填 |
| `considered` | array | 选填 |
| `strategy_file` | array / string | 必填 |
| `idea` | string | 选填 |
| `label` | string | 选填 |
| `vary` | array | 选填 |
| `tried-in-scripts` | integer | 选填 |

**`--idea`, `--label`, `--chance`**

新评估须提供全部三项。三项均省略时可读取或继续同一文件内容的最近一次评估。

## 返回字段

| 名称 | 含义 |
| --- | --- |
| `word` | 按检验当时的记录给出的判定。用文本表示。 |
| `word_today` | 按当前记录给出的判定。用文本表示。 |
| `lead.yearly` | 相对对照组合的超额收益。用每年的小数收益率表示。 |
| `lead.error` | 区块标准误。用每年的小数收益率表示。 |
| `lead.needed_today` | 按当前试验次数需达到的超额收益。用每年的小数收益率表示。 |

## 说明与限制

提交前请先用 strategy check 验证文件。

若返回结果启动了任务，请跟进该任务。

## 结果的计算方法

[年化波动率](../methods/annualized-volatility.md) · [总收益率](../methods/total-return.md) · [最大回撤](../methods/maximum-drawdown.md) · [秩相关系数（Rank IC）](../methods/rank-correlation.md) · [相对持有原股票池的超额收益](../methods/strategy-lead.md) · [策略增量（张成检验）](../methods/added-to-earlier-files.md) · [夏普比率](../methods/sharpe-ratio.md) · [用未见过的日期检验模型](../methods/model-test-on-later-days.md) · [区块标准误](../methods/block-error.md) · [多重检验的临界值（Šidák 校正）](../methods/bar-for-tries.md) · [岭回归与弹性网络](../methods/ridge-and-elastic-net.md) · [Huber 回归](../methods/huber-regression.md) · [直方图梯度提升](../methods/histogram-gradient-boosting.md) · [最强因子的等权组合](../methods/signed-rank-composite.md) · [概率预测的 Brier 评分](../methods/chance-score.md)

## 示例

```console
alphalattice strategy judge example --idea "Hold the sample list" --label "Example strategy" --chance 0.5
```

```json
{
  "status": "ADMITTED",
  "next_requests.status.operation": "STATUS"
}
```
