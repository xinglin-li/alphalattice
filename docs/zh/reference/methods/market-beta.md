# 组合贝塔系数

指数涨跌时，组合通常变动多少？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index`（已有持仓价格时）

## 计算方法

取最近 252 个交易日的数据，用组合与指数日收益率的协方差除以指数日收益率的方差。现金收益按零计。

```python
beside_index(prices: 'PriceHistory', ours: 'Array') -> 'dict[str, object]'
beta(returns: 'FloatArray', benchmark: 'FloatArray') -> 'float | None'
```

## 返回值

指数收益率变动 1% 时，组合收益率的平均变动幅度。

## 说明与限制

以当前持仓回溯过去一年。

有价格的交易日须超过 21 个。

**贝塔**

$$
\beta = \frac{\mathrm{cov}(r_p, r_m)}{\mathrm{var}(r_m)}
$$

取最近 252 个交易日的数据。rₚ 为组合日收益率，rₘ 为指数日收益率。

组合风格近期发生变化时，历史比较的参考价值有限。

查看行业权重是否明显变化。

同时查看风险模型中的行业贡献。

[Sharpe (1964). Capital Asset Prices: A Theory of Market Equilibrium under Conditions of Risk. The Journal of Finance. https://doi.org/10.1111/j.1540-6261.1964.tb02865.x: Capital Asset Prices: A Theory of Market Equilibrium under Conditions of Risk](https://doi.org/10.1111/j.1540-6261.1964.tb02865.x)

## 示例

比较指数与现金占一半的组合在四个交易日的收益率。

```python docs-example
import numpy as np

index = np.array([1.0, -2.0, 1.5, -0.5])
book = np.array([0.6, -1.1, 0.8, -0.2])
both = np.cov(book, index)
print(f"{both[0, 1] / both[1, 1]:.2f}")
```

```text
0.55
```

贝塔系数为 0.55。指数变动 1% 时，组合平均变动约 0.55%。
