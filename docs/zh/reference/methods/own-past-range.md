# 基于历史收益的单日区间

到下一个收盘时，价格可能变动多少？

## 在 AlphaLattice 中使用

- [analyze foretell](../commands/analyze-foretell.md) — `low`, `high`, `low_price`, `high_price`（预测下一交易日时）

## 计算方法

将最近 252 个交易日的对数收益率分别除以前一日收盘时已知的波动率。取 10% 和 90% 分位数，分别乘以当前波动率，再换算成简单收益率，得到区间上下限。

```python
_range(came: 'Array', sessions: 'int') -> 'tuple[float, float, float] | None'
```

## 返回值

下一个交易日收益率的估计区间。

## 说明与限制

假定按波动率调整后的日收益率在一年内分布相近。

先用 63 个日收益率初始化波动率，再用 252 个日收益率估计区间上下限。

**下一交易日的方差**

$$
\sigma_{t+1}^2 = \lambda \sigma_t^2 + (1 - \lambda) r_t^2
$$

λ = 0.94 为衰减系数，rₜ 为第 t 日的对数收益率。

季度财报发布等已知日期的事件可能影响区间。

结果会注明估计区间未考虑事件日期。

结合财报日历解读区间。

原方法模拟完整路径。这里仅取单日分布的两个分位数。

[Barone-Adesi, Giannopoulos, Vosper (1999). VaR without correlations for portfolios of derivative securities. Journal of Futures Markets. https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s: VaR without correlations for portfolios of derivative securities](https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s)

## 另见

[指数加权波动率（EWMA）](ewma-volatility.md)
