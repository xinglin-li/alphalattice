# 策略增量（张成检验）

此前策略的固定权重组合能解释新策略的超额收益吗？

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `before_it`（同一股票池此前已检验过其他文件时）

## 计算方法

在同一股票池上，先计算新策略与此前各策略日超额收益的相关系数。按相关系数的绝对值从高到低选取策略，每 10 个交易日最多纳入一个。各序列减去各自的均值后，用最小二乘法估计组合权重。将权重用于原始序列，算出组合的日超额收益，再从新策略的日超额收益中扣除。差值的均值就是日均增量。若差值在舍入误差范围内保持不变，增量记为零。纳入的策略越多，区块标准误的上调幅度越大。

```python
added(days: 'FloatArray', before: 'FloatArray', *, together: 'int' = 21) -> 'Added'
```

## 返回值

此前策略的固定权重组合无法解释的超额收益。

## 说明与限制

整个样本期内，组合中各策略的权重固定。

同一股票池上至少要有一个此前检验过的策略。每纳入一个策略，至少需要 10 个交易日。

**日均增量**

$$
a = \begin{cases} \bar{d} - \sum_j \beta_j \bar{d}_j & \lVert e - \bar{e} \rVert > \varepsilon \lVert d - \bar{d} \rVert \\ 0 & \lVert e - \bar{e} \rVert \le \varepsilon \lVert d - \bar{d} \rVert \end{cases} \qquad \mathrm{se}(a) = \mathrm{se}_b(e) \sqrt{\frac{n}{n - k}}
$$

d 为新策略的日超额收益，dⱼ 为此前第 j 个策略的日超额收益。用 n 个交易日的数据和 k 个此前的策略，按最小二乘法估计权重 β。e 为新策略与该组合的日超额收益之差，采用区块法估计标准误。若 e 的波动不超过 d 的波动的 ε 倍（ε = 1e-09），则按舍入误差处理。此时两条序列至多相差一个常数，增量和标准误都记为零。

**均值的标准误**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ 为 n 个交易日的均值。x̄ᵢ,ᵦ 为从第 i 日起连续 b 个交易日的均值，超过样本末尾时接回首日。

在其他地方检验过、此处没有记录的策略不会纳入比较。

仅凭结果无法判断哪些策略未计入。

用选定策略之后的新数据再次检验。

按交易日区块估计标准误。此前的策略在某个交易日缺少数据时，当日超额收益按零计。

[Huberman, Kandel (1987). Mean-Variance Spanning. The Journal of Finance. https://doi.org/10.1111/j.1540-6261.1987.tb03917.x: Mean-Variance Spanning](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)

[Harvey, Liu (2021). Lucky factors. Journal of Financial Economics. https://doi.org/10.1016/j.jfineco.2021.04.014: Lucky factors](https://doi.org/10.1016/j.jfineco.2021.04.014)

## 另见

[区块标准误](block-error.md) · [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)

## 示例

新策略每天的超额收益等于原策略当天超额收益的一半，再加上一个较小的数。

```python docs-example
import numpy as np

earlier = np.array([0.4, -0.2, 0.6, -0.4, 0.1])
file = 0.5 * earlier + np.array([0.03, 0.01, 0.02, 0.02, 0.02])
slope = np.polyfit(earlier, file, 1)[0]
print(f"{slope:.2f}", f"{file.mean():.2f}", f"{file.mean() - slope * earlier.mean():.2f}")
```

```text
0.51 0.07 0.02
```

新策略日均超额收益为 0.07 个百分点。扣除此前策略能解释的部分，日均增量为 0.02 个百分点。
