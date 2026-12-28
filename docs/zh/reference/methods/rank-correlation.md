# 秩相关系数（Rank IC）

得分越高，后续收益率通常越高吗？

秩相关系数衡量两种排序有多一致，这里比较的是按得分的排序与按之后收益率的排序。取值在 -1 到 1 之间，零表示没有关系。

假设五只股票按得分排名为 1、2、3、4、5，按之后的收益率排名为 2、1、3、5、4。两种排名依次相差 1、1、0、1、1。

记股票 $i$ 的排名之差为 $D_i$，股票数为 $N$。没有相同数值时，秩相关系数为：

$$
\rho = 1 - \frac{6 \sum_i D_i^2}{N (N^2 - 1)} \qquad \rho = 1 - \frac{6 \times 4}{120} = 0.8
$$

实际的得分要弱得多。均值达到百分之几，并在很多交易日里保持，就已经有用。

## 结果怎样判读

要看很多交易日的均值及其 t 值，不要看单独一天。如果关系只存在于排名的一端，或只存在于难以成交的小公司，较高的数值会误导。

## 中文示例中的结果

示例工作区中，预测未来一个月收益最强的因子，秩相关系数均值为 0.020。

## 计算方法

每天分别按得分和之后的收益率对股票排名，计算两个排名的相关系数，再对各日取平均。

**单日秩相关系数**

在第 $t$ 日，$u_{i,t}$ 为股票 $i$ 按得分的排名，$v_{i,t}$ 为其按之后收益率的排名。数值相同时取平均排名。$\bar u_t$ 和 $\bar v_t$ 为当日排名的均值，$\rho_t$ 为两个排名的相关系数。出处：[Spearman (1904)](https://doi.org/10.2307/1412159)。

$$
\rho_t = \frac{\sum_{i} (u_{i,t} - \bar u_t)(v_{i,t} - \bar v_t)}{\sqrt{\sum_{i} (u_{i,t} - \bar u_t)^2 \sum_{i} (v_{i,t} - \bar v_t)^2}} \tag{1}
$$

**各日均值**

$\mathrm{IC}$ 即信息系数，为 $n$ 个交易日 $\rho_t$ 的均值。

$$
\mathrm{IC} = \frac{1}{n} \sum_{t=1}^{n} \rho_t \tag{2}
$$

## 说明与限制

关注收益率的高低顺序，无需比较涨跌幅度。

因子检验要求每个交易日至少有 100 只股票。

信号可能只在排名的一端有效。分组平均收益率未随得分逐组上升。按得分分组，比较各组收益率。

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`
- [strategy judge](../commands/strategy-judge.md) — `ranking`, `lately`, `months`（仅用于模型，代替策略的超额收益）
- [analyze table](../commands/analyze-table.md) — `found`（对整个股票池分组检验时）

### 返回值

得分排名与后续收益率排名的相关程度和方向。

## 另见

[scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [Spearman correlation coefficient](https://docs.scipy.org/doc/scipy/tutorial/stats/hypothesis_spearmanr.html#spearman-correlation-coefficient)

## 用 Python 计算

比较五只股票的得分和后续收益率。

```python
from scipy.stats import spearmanr

score = [5, 4, 3, 2, 1]
earned = [0.02, 0.30, 0.01, -0.02, -0.01]
print(f"{spearmanr(score, earned).statistic:.1f}")
```

```text
0.8
```

```python
spearman_rank_correlation(left: FloatArray, right: FloatArray) -> float | None
```

秩相关系数为 0.8。极端收益率 0.30 仅按最高排名计入。

## 出处

- [Spearman (1904). The Proof and Measurement of Association between Two Things. The American Journal of Psychology.](https://doi.org/10.2307/1412159)
