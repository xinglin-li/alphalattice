# 多日收益率区间

一周或一个月内，价格可能变动多少？

## 在 AlphaLattice 中使用

- [analyze foretell](../commands/analyze-foretell.md) — `low`, `high`, `low_price`, `high_price`（预测多个交易日时）

## 计算方法

将波动率乘以交易日数的平方根。历史分位数的权重为该平方根的倒数，剩余权重分配给对应的正态分位数。

```python
_ends(moves: 'Array', sessions: 'int') -> 'Array'
```

## 返回值

一周或一个月的收益率估计区间。

## 说明与限制

按波动率调整后，各日收益率近似独立。

所需数据与单日区间相同。

**h 个交易日的区间端点**

$$
q_h = \frac{1}{\sqrt{h}}\, q_{\mathrm{own}} + \left(1 - \frac{1}{\sqrt{h}}\right) q_{\mathrm{normal}}
$$

各 q 分别表示历史分位数和正态分位数，均以波动率为单位。

趋势行情或下跌可能持续数周。

实际命中率明显低于目标水平。

改用单日区间，逐日更新。

多日收益率之和趋近正态分布。两种分位数的权重由 AlphaLattice 设定。

## 另见

[基于历史收益的单日区间](own-past-range.md) · [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html)
