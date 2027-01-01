# 指数加权波动率（EWMA）

当前的日波动率是多少？

波动率会变化：剧烈的日子往往接着剧烈的日子，平静的日子接着平静的日子。这种估计对近期给予更大的权重，因此行情突变时，几天之内就会有反应。

假设某只股票的单日波动率估计为 1%，随后某一天下跌 4%。

记当日之前的估计值为 $\hat\sigma_t$，当日收益率为 $\ell_t$，保留旧估计的比例为 $\lambda$ = 0.94：

$$
\hat\sigma_{t+1}^2 = \lambda\, \hat\sigma_t^2 + (1 - \lambda)\, \ell_t^2 \qquad \hat\sigma_{t+1}^2 = 0.94 \times 1^2 + 0.06 \times 4^2 = 1.90
$$

取平方根，新的估计值为每日 1.38%。如果行情恢复平静，它会逐渐回落。

## 结果怎样判读

与全年波动率比较。如果明显更高，说明股票正处于剧烈波动时期。平静之后的第一次大幅变动，总是超出这一估计。

## 计算方法

每天的方差保留前一日估计值的 0.94，其余来自当日收益率的平方。初始值取前 63 个交易日的样本方差。

**次日方差**

$\hat\sigma_t$ 为根据此前交易日估计的第 $t$ 日波动率，$\ell_t$ 为当日的对数收益率。$\lambda$ = 0.94 为衰减系数，决定历史影响消退的快慢。当日没有收益率时，方差保持不变。出处：[J.P. Morgan and Reuters (1996)](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)。

$$
\hat\sigma_{t+1}^2 = \lambda\, \hat\sigma_t^2 + (1 - \lambda)\, \ell_t^2
$$

## 说明与限制

波动具有聚集性，日均收益率接近零。

初始化需要 63 个交易日的数据。

长期平稳后首次出现剧烈涨跌时，估计值可能偏低。连续多个交易日的收盘价落在预测区间之外。查看预测区间的历史覆盖率。

## 在 AlphaLattice 中使用

- [analyze foretell](../commands/analyze-foretell.md) — `volatility_over_the_span`

### 返回值

当前日波动率的估计值。

## 用 Python 计算

初始日波动率为 1.00%，随后一个交易日的对数收益率为 -4%。

```python
import math

decay, before, fall = 0.94, 0.0100, -0.04
variance = decay * before**2 + (1 - decay) * fall**2
print(f"{math.sqrt(variance):.2%}")
```

```text
1.38%
```

```python
exponential_average(values: FloatArray, *, start: float, decay: float) -> FloatArray
```

更新后的日波动率为 1.38%。

## 出处

- [J.P. Morgan and Reuters (1996). RiskMetrics Technical Document, fourth edition.](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)
