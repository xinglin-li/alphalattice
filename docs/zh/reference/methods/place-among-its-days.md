# 单日收益的历史分位

今天的涨跌幅在历史上有多罕见？

## 在 AlphaLattice 中使用

- [analyze look](../commands/analyze-look.md) — `last_day_stands`

## 计算方法

统计收益率低于当日的天数，加上收益率与当日相同的天数的一半，再除以有收益率记录的总天数。

```python
_moves(one: 'Course') -> 'tuple[dict[str, Figure], list[Lack]]'
```

## 返回值

收益率低于当日的交易日占比，加上收益率与当日相同的交易日占比的一半。

## 说明与限制

样本期内各交易日的收益率具有可比性。

最近两个交易日都要有价格记录。

新上市的股票可供比较的历史较短。

查看计算分位时纳入的交易日数。

将当日收益率与所属行业的当日收益率比较。

采用秩统计量，未引用特定论文。

## 另见

[scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html)

## 示例

某只股票今天下跌 3%。比较含今天在内的最近八个交易日的收益率。

```python docs-example
from scipy.stats import percentileofscore

days = [1, -1, 0.5, -4, 2, -0.5, 1.5, -3]
print(percentileofscore(days, -3, "mean"))
```

```text
18.75
```

今天的收益率处于第 18.75 百分位（以 100 为上限）。只有一天的收益率更低，今天按半天计。
