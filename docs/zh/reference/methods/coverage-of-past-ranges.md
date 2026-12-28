# 预测区间的历史命中率

实际收益率有多大比例落在预测区间内？

## 在 AlphaLattice 中使用

- [analyze foretell](../commands/analyze-foretell.md) — `held_before`, `held_since`（此前的区间已到期后）

## 计算方法

回测最多覆盖 2,520 个交易日。划分互不重叠的区间，在每个区间起点只用此前数据估计范围，再核对实际收益率。此前已发布的预测区间另行统计，到期后逐一核对。

```python
_looked_back(one: 'Course', sessions: 'int', known: 'NDArray[np.bool_]') -> 'tuple[int, list[bool]]'
_marked(said: 'Forecast', one: 'Course', rows: 'NDArray[np.intp]', days: 'NDArray[np.datetime64]', session_after: 'Callable[[date, int], date]') -> 'dict[str, Any]'
```

## 返回值

实际收益率落在预测区间内的比例。

## 说明与限制

假定回测年份能代表未来的市场环境。

至少需要 10 个可回测区间。

月度样本较少时，一次命中与否就能使命中率相差数个百分点。

核对样本数和标准误。

同时查看单日区间的命中率。

只统计实际命中频率，不作显著性判定。
