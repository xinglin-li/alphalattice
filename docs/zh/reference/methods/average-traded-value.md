# 日均成交额

这只股票的日均成交额是多少？

## 在 AlphaLattice 中使用

- [analyze look](../commands/analyze-look.md) — `traded_a_day`（个股或 SPY）

## 计算方法

将每天的股价乘以当日成交股数，再取最近 20 个有成交量数据的交易日的均值。

```python
_moves(one: 'Course') -> 'tuple[dict[str, Figure], list[Lack]]'
```

## 返回值

统计区间内的日均成交额。

## 说明与限制

最近一个月的成交情况能代表下个月。

至少需要一个有成交量数据的交易日。

财报发布或指数调整可能影响均值。

查看单日成交额是否达到均值的数倍。

同时查看区间预测中的成交额区间。

采用算术平均值，未引用特定论文。
