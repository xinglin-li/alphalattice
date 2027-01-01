# 日收益率相关系数

两组日收益率的走势有多一致？

相关系数衡量两者同步变动的程度，取值在 -1 到 1 之间。等于 1 表示完全同步，等于 0 表示彼此没有关系，等于 -1 表示方向相反。

假设两只股票四个交易日的涨跌分别为 1%、-2%、1.5%、-0.5% 和 0.4%、-1.1%、0.8%、-0.1%。

两者的收益率各减去均值后，记乘积之和为 $S_{12}$，各自的平方和为 $S_{11}$ 和 $S_{22}$。相关系数为：

$$
\hat\rho = \frac{S_{12}}{\sqrt{S_{11} S_{22}}} \qquad \hat\rho = \frac{3.85}{\sqrt{7.50 \times 2.02}} = 0.99
$$

第二只股票的波动只有第一只的一半左右，相关系数仍接近 1。它衡量的是变动是否同步，不是幅度。

## 结果怎样判读

相关系数较高的持仓，彼此的分散作用很小。它不说明因果关系。单独一个极端交易日就可能左右结果，而且市场下跌时相关性往往上升。

## 计算方法

对共同交易日的日收益率计算 Pearson 相关系数。

**相关系数**

$r_{1,t}$ 和 $r_{2,t}$ 为两者第 $t$ 日的简单收益率，$n$ 为共同交易日数，$\bar r_1$ 和 $\bar r_2$ 为各自的均值。$\hat\rho$ 在 $-1$ 与 $1$ 之间。

$$
\hat\rho = \frac{\sum_{t=1}^{n} (r_{1,t} - \bar r_1)(r_{2,t} - \bar r_2)}{\sqrt{\sum_{t=1}^{n} (r_{1,t} - \bar r_1)^2 \sum_{t=1}^{n} (r_{2,t} - \bar r_2)^2}}
$$

## 说明与限制

两组收益率近似线性相关。

两组收益率至少要有 60 个共同交易日。

个别交易日的极端收益可能左右估计结果。剔除该日后，相关系数明显变化。延长样本期后重新计算。

采用通用统计量，未引用特定论文。

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `closest`, `groups`, `together_lately`（已有持仓价格时）
- [analyze relate](../commands/analyze-relate.md) — `correlation`

### 返回值

日收益率的相关程度，取值范围为 -1 至 1。

## 另见

[numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html)

## 用 Python 计算

在五个交易日中，第二只股票的涨跌幅约为第一只的一半，个别交易日略有偏离。

```python
import numpy as np

first = np.array([1.0, -2.0, 1.5, -0.5, 0.8])
second = first / 2 + np.array([0.2, 0.1, -0.2, 0.1, -0.2])
print(f"{np.corrcoef(first, second)[0, 1]:.2f}")
```

```text
0.97
```

相关系数为 0.97，说明走势接近。仅凭相关系数看不出第二只股票的涨跌幅约为第一只的一半。
