# 总收益率

期初投入一元，到期末增值或减少了多少？

## 在 AlphaLattice 中使用

- [analyze compare](../commands/analyze-compare.md) — `return`
- [analyze look](../commands/analyze-look.md) — `return`, `return_by_price`, `return_this_year`, `index_return`, `worth`, `worth_by_price`, `last_day`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`, `years`

## 计算方法

期末价值除以期初价值再减一。分红在除息日再投资，计算时剔除拆股影响。另列仅按价格计算的收益率。

```python
_since(one: 'Course', base: 'int', amount: 'float | None') -> 'dict[str, Figure]'
_own(one: 'Course', at: 'int', days: 'Together', lacks: 'list[Lack]') -> 'dict[str, Figure]'
```

## 返回值

计入分红后，持有期内价值变动的比例。

## 说明与限制

假定分红可按当日价格再投资，不计税费。

至少需要两个交易日的价格。

直接比较策略和个股的收益率时，只有策略收益率扣除了交易成本。

查看结果列出的策略交易成本。

在相同的成本假设下比较两个策略。

采用基本算术公式，未引用特定论文。

## 示例

某只股票的价格从 100 涨到 104，期间每股分红 1。

```python docs-example
price, dividend = [100, 102, 104], [0, 1, 0]
worth = 1.0
for before, now, paid in zip(price, price[1:], dividend[1:]):
    worth *= (now + paid) / before
print(f"{worth - 1:.2%}")
print(f"{price[-1] / price[0] - 1:.2%}")
```

```text
5.02%
4.00%
```

分红再投资后的总收益率为 5.02%，价格收益率为 4.00%。
