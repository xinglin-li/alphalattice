# 领先与滞后检验

一只股票的走势是否领先另一只？

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（检验谁先变动时）

## 计算方法

逐一检验每个有序股票对。用第一只股票的当日收益率解释第二只股票下一交易日的收益率，同时控制第二只股票和大盘的当日收益率。采用异方差稳健标准误，计算临界值时计入全部配对。

```python
moves_first(found: 'Table', column: 'str', market: 'Panel') -> 'Told'
_slope(came: 'Panel', driver: 'Panel', beside: 'Panel', index: 'Panel') -> 'tuple[float, float] | None'
```

## 返回值

一只股票的当日收益率能否解释另一只股票下一交易日的收益率。

## 说明与限制

两只股票的收盘时间一致。

至少需要 630 个共同交易日。

**t 分布临界值**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m 为检验次数，n 为交易日数。区块长度 b 默认为 21 个交易日，模型预测期较长时会增加。α = 5% 表示目标误报率。F 为 t 分布函数，自由度为 ν。

成交稀少的股票可能表现出滞后。

该股的走势似乎总是落后于其他股票。

剔除该股后重新检验。

[White (1980). A Heteroskedasticity-Consistent Covariance Matrix Estimator and a Direct Test for Heteroskedasticity. Econometrica. https://doi.org/10.2307/1912934: A Heteroskedasticity-Consistent Covariance Matrix Estimator and a Direct Test for Heteroskedasticity](https://doi.org/10.2307/1912934)

## 另见

[多重检验的临界值（Šidák 校正）](bar-for-tries.md)
