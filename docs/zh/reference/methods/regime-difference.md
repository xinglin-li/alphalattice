# 市场状态差异检验

信号的效果是否随市场状态变化？

有的信号可能只在市场上涨时有效，或只在平稳时期有效。这项检验比较信号在两种市场状态下的收益差是否不同。

假设某信号在上涨行情中，最高组每月领先最低组 0.6%，在下跌行情中领先 0.1%。两者之差的标准误为 0.3 个百分点。

记两种状态下的平均收益差为 $\bar d_1$ 和 $\bar d_0$，两者之差为 $\hat\beta$。t 值为：

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)} = \frac{\bar d_1 - \bar d_0}{\widehat{\mathrm{se}}(\hat\beta)} \qquad T = \frac{0.6 - 0.1}{0.3} = 1.67
$$

十年数据对应的临界值为 1.97。信号在上涨行情中表现更好，但这种差异可能出于偶然。

## 结果怎样判读

差异显著，说明信号的效果取决于市场状态。差异不显著时，不应根据行情开关信号。上涨和下跌行情往往持续很久，因此十年里也可能只有寥寥几段。

## 计算方法

以是否处于某种市场状态，对每日组间收益差作回归。标准误已考虑相邻交易日之间的相关性。

**两种状态之差**

$d_t$ 为第 $t$ 日最高组与最低组的收益差。当日收盘时处于该市场状态，$S_t$ 取 $1$，否则取 $0$。斜率 $\hat\beta$ 等于该状态下的平均收益差 $\bar d_1$ 减去其余时期的平均收益差 $\bar d_0$。$\mu$ 为截距，$e_t$ 为误差项。

$$
d_t = \mu + \beta S_t + e_t, \qquad \hat\beta = \bar d_1 - \bar d_0 \tag{1}
$$

**Newey–West 方差**

$X$ 的各行为 $n$ 个有收益差的交易日的 $x_t = (1, S_t)$，$\hat e_t$ 为 (1) 的残差，缺少收益差的日期取零。$\hat\Omega$ 累加相隔 $j$ 日的残差乘积，最多取到 $q$ 日。$q$ 不小于 21，持有期较长时更大。$\hat C$ 为两个系数的协方差矩阵。出处：[Newey, West (1987)](https://doi.org/10.2307/1913610)。

$$
\hat\Omega = \sum_{j=-q}^{q} \Big( 1 - \tfrac{|j|}{q+1} \Big) \sum_t \hat e_t\, \hat e_{t-j}\, x_t x_{t-j}^{\top}, \qquad \hat C = \frac{n}{n-2}\, (X^{\top} X)^{-1}\, \hat\Omega\, (X^{\top} X)^{-1} \tag{2}
$$

**原假设与备择假设**

原假设 $H_0$ 认为两种状态下收益差相同，即斜率 $\beta$ 为零。备择假设 $H_1$ 认为不同。

$$
H_0:\ \beta = 0, \qquad H_1:\ \beta \ne 0 \tag{3}
$$

**拒绝条件**

标准误 $\widehat{\mathrm{se}}(\hat\beta)$ 为 $\hat C$ 对角线末项的平方根。检验统计量 $T$ 的绝对值大于临界值 $c_{2m}$ 时拒绝 $H_0$。$m$ 为检验次数，每次考虑正反两个方向。

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)}, \qquad |T| > c_{2m} \tag{4}
$$

### 用到的方法

- [按得分分组检验收益差](sorted-groups.md)：高分组和低分组的后续收益率相差多少？
- [多重检验的临界值（Šidák 校正）](bar-for-tries.md)：检验多个版本后，最好的结果仍然显著吗？

## 说明与限制

当日收盘时已知市场状态。

样本至少覆盖 30 个月。两种状态都要覆盖足够多的月份，且各自出现足够多次。

某种市场状态可能只出现一两段。查看各状态分别出现了多少段。注明现有数据无法判断。

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（检验两种市场状态时）

### 返回值

两种市场状态下分组收益差的均值之差。

## 另见

[statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)

## 用 Python 计算

```python
regimes(found: Table, sort: Sorted, when: str) -> Told
```

## 出处

- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
