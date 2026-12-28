# 单日大跌与最差月份

单日大跌有多频繁？表现最差的月份跌了多少？

## 在 AlphaLattice 中使用

- [analyze look](../commands/analyze-look.md) — `falls_of_5pct`, `share_of_falls_of_5pct`, `worst_month`, `mean_of_worst_months`

## 计算方法

统计日收益率不高于 -5% 的天数。将完整月份按收益率从低到高排序，报告最低月收益率和最差一组月份的平均收益率。入选月数按每 20 个月取一个计算，向上取整。

```python
_moves(one: 'Course') -> 'tuple[dict[str, Figure], list[Lack]]'
```

## 返回值

单日大跌的频率和表现最差月份的收益率。

## 说明与限制

假定未来的下跌与历史相近。

月度指标至少需要 20 个完整月份。

即使有十年数据，极端月份也很少。

查看计算均值所用的月份数。

查看组合风险分析中的历史下跌情景。

这些统计量描述历史损失，不能用来预测超过某一界限后的亏损。
