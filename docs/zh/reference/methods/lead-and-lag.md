# 领先与滞后检验

一只股票的走势是否领先另一只？

是否有一只股票先动，另一只在次日跟随？这项检验对每一对股票按两种先后顺序分别检验，并先扣除第二只股票自身和大盘当天的变动。

假设有 3 只股票，构成 6 个有序股票对。其中一对，第一只变动 1% 后，第二只次日平均变动 0.06%，标准误为 0.025。

记斜率为 $\hat\beta$，标准误为 $\widehat{\mathrm{se}}(\hat\beta)$。t 值为：

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)} \qquad T = \frac{0.06}{0.025} = 2.4
$$

如果只检验这一对，临界值约为 1.96，可以通过。计入全部 6 对后，临界值约为 2.63，不能通过。

## 结果怎样判读

即使结果显著，这种领先通常也不足以覆盖交易成本。成交稀少的股票可能只是因为当天最后成交价较旧，才显得像在跟随。

## 计算方法

对每个有序股票对，用第一只股票当日的收益率解释第二只股票下一交易日的收益率。

**用当日解释次日**

$r_{i,t}$ 和 $r_{j,t}$ 为两只股票第 $t$ 日的简单收益率，$r_{m,t}$ 为大盘收益率。斜率 $\beta$ 表示股票 $i$ 变动之后，股票 $j$ 次日平均变动多少。$\gamma$ 和 $\theta$ 用于控制股票 $j$ 自身和大盘当日的变动，$a$ 为截距，$e_{t+1}$ 为误差项。

$$
r_{j,t+1} = a + \beta\, r_{i,t} + \gamma\, r_{j,t} + \theta\, r_{m,t} + e_{t+1} \tag{1}
$$

**稳健方差**

$X$ 的各行为 $x_t = (1, r_{i,t}, r_{j,t}, r_{m,t})$，$\hat e_{t+1}$ 为 (1) 的残差。$\hat C$ 为系数的协方差矩阵。White (1980) 证明，各日波动不同时它仍然成立。出处：[White (1980)](https://doi.org/10.2307/1912934)。

$$
\hat C = (X^{\top} X)^{-1} \Big( \sum_{t} \hat e_{t+1}^2\, x_t x_t^{\top} \Big) (X^{\top} X)^{-1} \tag{2}
$$

**原假设与备择假设**

原假设 $H_0$ 认为股票 $i$ 不能提供股票 $j$ 次日的信息，即斜率 $\beta$ 为零。

$$
H_0:\ \beta = 0, \qquad H_1:\ \beta \ne 0 \tag{3}
$$

**拒绝条件**

标准误 $\widehat{\mathrm{se}}(\hat\beta)$ 为 $\hat C$ 中 $\beta$ 对应元素的平方根。检验统计量 $T$ 的绝对值大于临界值 $c_{2m}$ 时拒绝 $H_0$。$m$ 计入全部有序股票对和其他检验，每次考虑正反两个方向。

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)}, \qquad |T| > c_{2m} \tag{4}
$$

### 用到的方法

- [多重检验的临界值（Šidák 校正）](bar-for-tries.md)：检验多个版本后，最好的结果仍然显著吗？

## 说明与限制

两只股票的收盘时间一致。

至少需要 630 个共同交易日。

成交稀少的股票可能表现出滞后。该股的走势似乎总是落后于其他股票。剔除该股后重新检验。

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（检验谁先变动时）

### 返回值

一只股票的当日收益率能否解释另一只股票下一交易日的收益率。

## 用 Python 计算

```python
moves_first(found: Table, column: str, market: Panel) -> Told
```

## 出处

- [White (1980). A Heteroskedasticity-Consistent Covariance Matrix Estimator and a Direct Test for Heteroskedasticity. Econometrica.](https://doi.org/10.2307/1912934)
