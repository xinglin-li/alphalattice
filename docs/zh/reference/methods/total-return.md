# 总收益率

期初投入一元，到期末增值或减少了多少？

总收益率是持有人真正得到的收益：既包括价格变动，也包括分红，并假定每次分红当天再投资。仅按价格计算的收益率不含分红。

假设某只股票从 100 涨到 102，再涨到 104，其中第一天分红 1。

记第 $t$ 日含分红的收益率为 $r_t$。$n$ 个交易日的总收益率为：

$$
R = \prod_{t=1}^{n} (1 + r_t) - 1 \qquad R = \frac{102 + 1}{100} \times \frac{104}{102} - 1 = 5.02\%
$$

只看价格则为 4.00%。时间越长，两者的差距越大。

## 结果怎样判读

只比较相同日期、同为含分红的收益率。不含分红的指数看起来会比实际弱。策略的收益已扣除交易成本，个股的收益没有扣除。

## 示例中的结果

在[示例工作区](../../ask/performance.md)中，英伟达近 252 个交易日的收益率为 -24.7%，标普 500 为 +8.8%。

## 计算方法

把含分红的每日收益率在整个区间内连乘。

**区间收益率**

$P_t$ 为第 $t$ 日收盘价，$D_t$ 为当日分红，均已按拆股调整。$r_t$ 为分红再投资的简单收益率。$R$ 为 $n$ 个交易日的总收益率，$R_{\mathrm{price}}$ 不含分红。

$$
r_t = \frac{P_t + D_t}{P_{t-1}} - 1, \qquad R = \prod_{t=1}^{n} (1 + r_t) - 1, \qquad R_{\mathrm{price}} = \frac{P_n}{P_0} - 1
$$

## 说明与限制

假定分红可按当日价格再投资，不计税费。

至少需要两个交易日的价格。

直接比较策略和个股的收益率时，只有策略收益率扣除了交易成本。查看结果列出的策略交易成本。在相同的成本假设下比较两个策略。

采用基本算术公式，未引用特定论文。

## 在 AlphaLattice 中使用

- [analyze compare](../commands/analyze-compare.md) — `return`, `return_a_year`
- [analyze look](../commands/analyze-look.md) — `return`, `return_by_price`, `return_this_year`, `index_return`, `worth`, `worth_by_price`, `last_day`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`, `years`

### 返回值

计入分红后，持有期内价值变动的比例。

## 用 Python 计算

某只股票的价格从 100 涨到 104，期间每股分红 1。

```python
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
