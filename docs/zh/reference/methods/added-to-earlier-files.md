# 策略增量（张成检验）

此前策略的固定权重组合能解释新策略的超额收益吗？

新策略领先，可能只是因为它与已有的策略相似。这项检验先扣除旧策略按固定权重组合就能得到的部分，再判断余下的是否显著。

假设新策略每年领先股票池 6 个百分点，旧策略领先 8 个百分点，拟合得到的权重为 0.6：

<svg viewBox="0 0 360 92" aria-hidden="true"><rect class="one" x="1" y="4" width="352.0" height="26" rx="3"/><rect class="two" x="1" y="38" width="281.6" height="26" rx="3"/><path class="mark" d="M282.6 34V84M353.0 34V84"/><text x="316.8" y="56">1.2</text></svg>**<ul><li class="one">新策略的年化超额收益：6.0 个百分点</li><li class="two">旧策略能解释的部分：4.8</li><li class="mark">余下的增量：1.2</li></ul>**
记新策略的超额收益为 $\one{L}$，旧策略的超额收益为 $L_1$，权重为 $\hat\beta_1$。旧策略无法解释的部分为：

$$
\hat a = \one{L} - \two{\hat\beta_1 L_1} \qquad \hat a = \one{6.0} - \two{0.6 \times 8.0} = 1.2
$$

如果标准误为 1.5 个百分点，余下的 1.2 个百分点对应的 t 值为 0.8，远低于临界值 2.54。结论是旧策略已能解释。

## 结果怎样判读

余下的部分较大且 t 值较高，说明策略带来了新的收益来源。接近零时，它只是重复了已有的策略。检验只考虑这里记录过的策略，无法计入在别处试过的策略。

## 示例中的结果

[第一项研究](../../examples/momentum-trials.md)的八个版本全部计入后，没有一个超过临界值，因此无须再作这项检验。判定过程见[扣除旧策略后还剩多少超额收益](../../guide/spanning.md)。

## 计算方法

以同一股票池上旧策略的日超额收益，对新策略的日超额收益作回归，只使用它们都检验过的交易日。优先纳入相关性最高的旧策略，每 10 个交易日最多一个。截距就是旧策略无法解释的部分。

**旧策略无法解释的部分**

$d_t$ 为新策略第 $t$ 日的超额收益，$d_{j,t}$ 为此前第 $j$ 个策略当日的超额收益。用共同检验过的 $n$ 个交易日和 $k$ 个旧策略作最小二乘拟合，得到权重 $\hat\beta_j$ 和截距 $\hat a$。截距就是这些权重无法解释的日均超额收益。没有旧策略时，$\hat a$ 为 $d_t$ 的均值。出处：[Huberman, Kandel (1987)](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)。

$$
(\hat a, \hat\beta) = \arg\min_{a,\, \beta} \sum_{t=1}^{n} \Big(d_t - a - \sum_{j=1}^{k} \beta_j\, d_{j,t}\Big)^2 \tag{1}
$$

**截距的标准误**

$\hat e_t$ 为扣除 (1) 中各权重后第 $t$ 日的余量，$\widehat{\mathrm{se}}(\bar e)$ 为其均值的区块标准误。根号项用于补偿拟合 $k$ 个权重所占用的自由度。$\hat e_t$ 的波动不超过 $d_t$ 波动的 $10^{-9}$ 倍时视为舍入误差，$\hat a$ 及其标准误均记为零。

$$
\hat e_t = d_t - \sum_{j=1}^{k} \hat\beta_j\, d_{j,t}, \qquad \widehat{\mathrm{se}}(\hat a) = \widehat{\mathrm{se}}(\bar e)\, \sqrt{\frac{n}{n - k}} \tag{2}
$$

### 用到的方法

- [区块标准误](block-error.md)：日均值的抽样误差有多大？

## 说明与限制

整个样本期内，组合中各策略的权重固定。

同一股票池上至少要有一个此前检验过的策略。每纳入一个策略，至少需要 10 个交易日。

在其他地方检验过、此处没有记录的策略不会纳入比较。仅凭结果无法判断哪些策略未计入。用选定策略之后的新数据再次检验。

按交易日区块估计标准误。若纳入某个旧策略会使共同交易日少于新策略的一半，则不纳入该策略。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `before_it`（同一股票池此前已检验过其他文件时）

### 返回值

此前策略的固定权重组合无法解释的超额收益。

## 另见

[numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)

## 用 Python 计算

新策略每天的超额收益等于原策略当天超额收益的一半，再加上一个较小的数。

```python
import numpy as np

earlier = np.array([0.4, -0.2, 0.6, -0.4, 0.1])
file = 0.5 * earlier + np.array([0.03, 0.01, 0.02, 0.02, 0.02])
slope = np.polyfit(earlier, file, 1)[0]
print(f"{slope:.2f}", f"{file.mean():.2f}", f"{file.mean() - slope * earlier.mean():.2f}")
```

```text
0.51 0.07 0.02
```

```python
added(days: FloatArray, before: FloatArray, *, together: int = 21) -> Added
```

新策略日均超额收益为 0.07 个百分点。扣除此前策略能解释的部分，日均增量为 0.02 个百分点。

## 出处

- [Huberman, Kandel (1987). Mean-Variance Spanning. The Journal of Finance.](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)
- [Harvey, Liu (2021). Lucky factors. Journal of Financial Economics.](https://doi.org/10.1016/j.jfineco.2021.04.014)
