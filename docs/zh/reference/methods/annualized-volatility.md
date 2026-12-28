# 年化波动率

按年化口径计算，日收益率的波动有多大？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index`（指数自身的波动率）
- [analyze compare](../commands/analyze-compare.md) — `volatility_annualized`
- [analyze look](../commands/analyze-look.md) — `volatility_annualized`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

## 计算方法

取最近 252 个交易日的日收益率。检验策略时，取整个回测区间。将日收益率的样本标准差乘以全年交易日数的平方根，得到年化波动率。若报告标准误，计算时还要用到收益率的四阶矩。极端涨跌越多，标准误越大。

```python
annualized_volatility(simple_returns: 'FloatArray', deviation: 'float | None' = None) -> 'float'
swings_error(swing: 'float', came: 'Array') -> 'float | None'
```

## 返回值

日收益率的年化标准差。

## 说明与限制

用这一估计值判断未来一年的波动，前提是过去一年有代表性。

计算近一年的波动率需要连续 252 个交易日的数据。

**年化波动率**

$$
\sigma = \sqrt{N}\, s
$$

s 为日收益率的样本标准差，N 为全年交易日数。

**年化波动率的标准误**

$$
\mathrm{se}(\sigma) = \frac{\sigma}{2} \sqrt{\frac{\kappa - 1}{n}}
$$

κ 为日收益率的峰度。正态分布的峰度为三。n 为日收益率的观测数。

平稳年份的波动率可能低估随后的波动。模拟中，收益率服从自由度为六的 t 分布时，估计的标准误约偏小 8%。尾部越厚，低估越明显。

最近一个月的波动率处于历史较高分位。

结合近月波动率的历史分位解读年化波动率。

采用教科书中的年化波动率及其大样本标准误，未引用特定论文。

## 另见

[scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html)

## 示例

五个交易日的收益率依次为 1%、-2%、1.5%、-0.5% 和 0.8%。

```python docs-example
import numpy as np

daily = np.array([1, -2, 1.5, -0.5, 0.8]) / 100
year = 252
print(f"{daily.std(ddof=1):.2%}")
print(f"{daily.std(ddof=1) * np.sqrt(year):.1%}")
```

```text
1.42%
22.5%
```

日波动率为 1.42%，年化后为 22.5%。仅凭五个交易日的数据不足以作出判断。
