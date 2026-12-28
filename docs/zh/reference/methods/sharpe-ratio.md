# 夏普比率

每承担一单位波动，策略获得多少收益？

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

## 计算方法

日收益率均值除以日收益率的样本标准差，再乘以全年交易日数的平方根。现金收益按零计，不扣除无风险利率。

```python
sharpe_ratio(simple_returns: 'FloatArray', deviation: 'float | None' = None) -> 'float | None'
```

## 返回值

按年化口径计算的单位波动收益。

## 说明与限制

同等幅度的上涨和下跌对波动率的影响相同。

至少需要两个日收益率，且不能完全相同。

**年化夏普比率**

$$
S = \sqrt{N}\, \frac{\bar{r}}{s}
$$

r̄ 为日收益率均值，s 为日收益率的样本标准差，N 为全年交易日数。

策略若偶尔出现大额亏损，亏损发生前的夏普比率可能偏高。

查看最大回撤相对波动率是否偏大。

同时查看相对原股票池的超额收益和标准误。

[Sharpe (1994). The Sharpe Ratio. The Journal of Portfolio Management. https://doi.org/10.3905/jpm.1994.409501: The Sharpe Ratio](https://doi.org/10.3905/jpm.1994.409501)

## 示例

某策略的日均收益率为 0.05%，日波动率为 1%，全年按 252 个交易日计。

```python docs-example
import math

mean, spread = 0.0005, 0.01
print(f"{mean / spread * math.sqrt(252):.2f}")
```

```text
0.79
```

年化夏普比率为 0.79。
