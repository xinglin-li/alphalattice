# 相对持有原股票池的超额收益

扣除成本后，策略能否跑赢同一股票池的等权组合？

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `lead`, `word`, `word_today`, `at_costs`, `since_written`

## 返回字段

| 名称 | 含义 |
| --- | --- |
| `word` | 按检验当时的记录给出的判定。用文本表示。 |
| `word_today` | 按当前记录给出的判定。用文本表示。 |
| `lead.yearly` | 相对对照组合的超额收益。用每年的小数收益率表示。 |
| `lead.error` | 区块标准误。用每年的小数收益率表示。 |
| `lead.needed_today` | 按当前试验次数需达到的超额收益。用每年的小数收益率表示。 |

## 计算方法

按同一交易日比较扣除成本后的收益率。用策略日收益率减去原股票池等权组合的日收益率，取均值后按全年 252 个交易日年化。用区块标准误和全部检验次数对应的临界值检验超额收益。通过后，再用同一临界值检验相对此前策略的增量，标准误取两者中较大的一个。样本不足 504 个交易日时不作判定。用当前成分股回溯历史时，无法确认策略领先。

```python
lead(strategy: 'FloatArray', held_list: 'FloatArray') -> 'Lead'
added_needs(found: 'Lead', adds: 'Lead', files: 'int', sessions: 'int') -> 'float'
word(found: 'Lead | None', files: 'int', sessions: 'int', *, adds: 'Lead | None', todays_members: 'bool', together: 'int' = 21) -> 'Word'
```

## 返回值

相对原股票池等权组合的年化超额收益，以及相对此前策略的年化增量。

## 说明与限制

每个交易日使用当时已知的股票池。

至少需要 504 个交易日。

**年化超额收益**

$$
L = \frac{N}{n} \sum_{t=1}^{n} d_t
$$

dₜ 为第 t 日策略与原股票池等权组合的收益率之差，两者均已扣除成本。n 为样本交易日数，N = 252 为全年交易日数。

**判定策略领先的条件**

$$
n \ge n_0, \qquad L > c_m E, \qquad A > c_m \max(E_A, E)
$$

n 为交易日数，n₀ = 504 为给出判定所需的最少交易日数。E 为年化超额收益 L 的区块标准误，cₘ 为检验 m 次后的临界值。A 为相对此前策略的年化增量，下标为 A 的 E 表示增量的标准误。各条件须同时满足。此前没有检验过的策略时，跳过最后一项。用当前成分股回溯历史时，即使超过临界值，结论仍为“无法判断”。

**均值的标准误**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ 为 n 个交易日的均值。x̄ᵢ,ᵦ 为从第 i 日起连续 b 个交易日的均值，超过样本末尾时接回首日。

**t 分布临界值**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m 为检验次数，n 为交易日数。区块长度 b 默认为 21 个交易日，模型预测期较长时会增加。α = 5% 表示目标误报率。F 为 t 分布函数，自由度为 ν。

**日均增量**

$$
a = \begin{cases} \bar{d} - \sum_j \beta_j \bar{d}_j & \lVert e - \bar{e} \rVert > \varepsilon \lVert d - \bar{d} \rVert \\ 0 & \lVert e - \bar{e} \rVert \le \varepsilon \lVert d - \bar{d} \rVert \end{cases} \qquad \mathrm{se}(a) = \mathrm{se}_b(e) \sqrt{\frac{n}{n - k}}
$$

d 为新策略的日超额收益，dⱼ 为此前第 j 个策略的日超额收益。用 n 个交易日的数据和 k 个此前的策略，按最小二乘法估计权重 β。e 为新策略与该组合的日超额收益之差，采用区块法估计标准误。若 e 的波动不超过 d 的波动的 ε 倍（ε = 1e-09），则按舍入误差处理。此时两条序列至多相差一个常数，增量和标准误都记为零。

回测可能将当前成分股用于过去的交易日。

这种情况下，领先与否的结论为“无法判断”。

改用逐日成分已知的股票池重新检验。

文献讨论了自行选择指数带来的偏差。AlphaLattice 选用策略自身的股票池作对照，检验增量时取较大的标准误。只用增量自身的标准误，微小而稳定的交易成本节省也可能通过检验。

[Sensoy (2009). Performance evaluation and self-designated benchmark indexes in the mutual fund industry. Journal of Financial Economics. https://doi.org/10.1016/j.jfineco.2008.02.011: Performance evaluation and self-designated benchmark indexes in the mutual fund industry](https://doi.org/10.1016/j.jfineco.2008.02.011)

## 另见

[区块标准误](block-error.md) · [多重检验的临界值（Šidák 校正）](bar-for-tries.md) · [策略增量（张成检验）](added-to-earlier-files.md)

## 示例

在 504 个交易日内，策略的年化超额收益为 2.71 个百分点，标准误为 1.58 个百分点。此前没有检验过其他版本。

```python docs-example
from scipy.special import stdtrit

lead, error, sessions = 2.71, 1.58, 504
together, luck = 21, 0.05
statistic = lead / error
cutoffs = [stdtrit(sessions / together - 1, (1 - luck) ** (1 / files)) for files in (1, 2)]
assert statistic > cutoffs[0]
assert statistic <= cutoffs[1]
for files, cutoff in enumerate(cutoffs, start=1):
    print(files, f"{cutoff:.5f}", f"{statistic:.5f}", f"{cutoff * error:.2f}")
```

```text
1 1.71387 1.71519 2.71
2 2.06240 1.71519 3.26
```

只检验 1 次时，临界值为 1.71387 倍标准误，结果刚好通过。检验 2 次时，超额收益须达到 3.26 个百分点，同样的结果未通过。
