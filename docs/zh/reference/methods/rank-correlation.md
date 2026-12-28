# 秩相关系数（Rank IC）

得分越高，后续收益率通常越高吗？

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`
- [strategy judge](../commands/strategy-judge.md) — `ranking`, `lately`, `months`（仅用于模型，代替策略的超额收益）
- [analyze table](../commands/analyze-table.md) — `found`（对整个股票池分组检验时）

## 计算方法

每个交易日分别按得分和后续收益率给股票排序，相同值取平均秩。计算两组排名的相关系数，再对各日相关系数取均值。

```python
spearman_rank_correlation(left: 'FloatArray', right: 'FloatArray') -> 'float | None'
```

## 返回值

得分排名与后续收益率排名的相关程度和方向。

## 说明与限制

关注收益率的高低顺序，无需比较涨跌幅度。

因子检验要求每个交易日至少有 100 只股票。

信号可能只在排名的一端有效。

分组平均收益率未随得分逐组上升。

按得分分组，比较各组收益率。

[Spearman (1904). The Proof and Measurement of Association between Two Things. The American Journal of Psychology. https://doi.org/10.2307/1412159: The Proof and Measurement of Association between Two Things](https://doi.org/10.2307/1412159)

## 另见

[scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [Spearman correlation coefficient](https://docs.scipy.org/doc/scipy/tutorial/stats/hypothesis_spearmanr.html#spearman-correlation-coefficient)

## 示例

比较五只股票的得分和后续收益率。

```python docs-example
from scipy.stats import spearmanr

score = [5, 4, 3, 2, 1]
earned = [0.02, 0.30, 0.01, -0.02, -0.01]
print(f"{spearmanr(score, earned).statistic:.1f}")
```

```text
0.8
```

秩相关系数为 0.8。极端收益率 0.30 仅按最高排名计入。
