# 指数加权波动率（EWMA）

当前的日波动率是多少？

## 在 AlphaLattice 中使用

- [analyze foretell](../commands/analyze-foretell.md) — `volatility_over_the_span`

## 计算方法

用每日对数收益率的平方更新指数加权方差，衰减系数为 0.94。以最初 63 个交易日的样本方差为初值，对更新后的方差开平方得到波动率。

```python
exponential_average(values: 'FloatArray', *, start: 'float', decay: 'float') -> 'FloatArray'
_ewma_clock(returns: 'FloatArray', *, decay: 'float', initialization_sessions: 'int', variance_floor: 'float') -> 'tuple[FloatArray, FloatArray]'
```

## 返回值

当前日波动率的估计值。

## 说明与限制

波动具有聚集性，日均收益率接近零。

初始化需要 63 个交易日的数据。

**下一交易日的方差**

$$
\sigma_{t+1}^2 = \lambda \sigma_t^2 + (1 - \lambda) r_t^2
$$

λ = 0.94 为衰减系数，rₜ 为第 t 日的对数收益率。

长期平稳后首次出现剧烈涨跌时，估计值可能偏低。

连续多个交易日的收盘价落在预测区间之外。

查看预测区间的历史命中率。

[J.P. Morgan and Reuters (1996). RiskMetrics Technical Document, fourth edition. https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document: RiskMetrics Technical Document, fourth edition](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)

## 示例

初始日波动率为 1.00%，随后一个交易日的对数收益率为 -4%。

```python docs-example
import math

decay, before, fall = 0.94, 0.0100, -0.04
variance = decay * before**2 + (1 - decay) * fall**2
print(f"{math.sqrt(variance):.2%}")
```

```text
1.38%
```

更新后的日波动率为 1.38%。
