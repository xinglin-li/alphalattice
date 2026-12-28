# 近月波动率的历史分位

最近一个月的波动率高于往常吗？

## 在 AlphaLattice 中使用

- [analyze look](../commands/analyze-look.md) — `volatility_21_sessions`, `usual_volatility_21_sessions`, `volatility_21_sessions_q25`, `volatility_21_sessions_q75`, `volatility_21_sessions_ratio`, `volatility_21_sessions_percentile`

## 计算方法

将最近 21 个交易日的波动率与此前互不重叠的 21 日区块比较。列出历史中位数和上下四分位数。中位数为正时，计算近月波动率与中位数的比值。高于和低于近月波动率的区块都足够多时，才报告历史分位。

```python
_relative_volatility(came: 'Array', days: 'NDArray[np.datetime64]') -> 'tuple[dict[str, Figure], dict[str, Any]]'
```

## 返回值

近月波动率在该股历史分布中的位置。

## 说明与限制

此前各月的波动率能代表通常水平。

至少需要 20 个此前的完整区块，每个交易日都要有价格。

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

公司业务发生变化或上市时间较短时，历史数据的参考价值有限。

查看纳入比较的完整区块数。

与所属行业的波动率比较。

比较使用同一只股票在不同区块的波动率。

## 另见

[年化波动率](annualized-volatility.md) · [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html)
