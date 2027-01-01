# 按得分分组检验收益差

高分组和低分组的后续收益率相差多少？

把股票按得分排序并分组，再看每组之后的收益。如果得分与收益有关，最高组与最低组应当有差别。

假设某项得分检验了五年。最高组之后一个月平均收益 1.1%，最低组为 0.6%，差异的标准误为 0.2 个百分点。

记平均收益差为 $\bar d$，它的标准误为 $\widehat{\mathrm{se}}(\bar d)$。t 值为：

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)} \qquad T = \frac{1.1 - 0.6}{0.2} = 2.5
$$

如果只作这一次检验，临界值为 2.00，结果显著。检验次数越多，临界值越高。

## 结果怎样判读

从最低组到最高组逐级上升，比只有两端有差距更可信。还要查看最高组集中在哪些行业，因为差距可能来自行业，而不是得分。结果未计交易成本。

## 计算方法

每天按得分把股票分为数量相等的几组，比较最高组与最低组之后的收益率。只看一只股票时，按当日得分在自身历史中的位置分组。

**组间收益差**

第 $t$ 日按得分把股票等分为 $G$ 组，第 $1$ 组得分最低。$\bar y_{g,t}$ 为第 $g$ 组之后收益率的均值，$d_t$ 为收益差，$\bar d$ 为其 $n$ 个交易日的均值。

$$
d_t = \bar y_{G,t} - \bar y_{1,t}, \qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t \tag{1}
$$

**原假设与备择假设**

原假设 $H_0$ 认为收益差的期望为零，备择假设 $H_1$ 认为不为零，任一组领先都算。

$$
H_0:\ \mathbb{E}[d_t] = 0, \qquad H_1:\ \mathbb{E}[d_t] \ne 0 \tag{2}
$$

**拒绝条件**

$T$ 为检验统计量，$\widehat{\mathrm{se}}(\bar d)$ 为区块标准误。$|T|$ 大于临界值 $c_{2m}$ 时拒绝 $H_0$。$m$ 为检验次数，每次考虑正反两个方向。

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}, \qquad |T| > c_{2m} \tag{3}
$$

### 用到的方法

- [区块标准误](block-error.md)：日均值的抽样误差有多大？
- [多重检验的临界值（Šidák 校正）](bar-for-tries.md)：检验多个版本后，最好的结果仍然显著吗？

## 说明与限制

除得分外，各组具有可比性。

按股票池分组时，每组每天至少需要 5 只股票。至少有 630 个交易日才给出判定。

最高分组可能集中在同一行业。结果会列出占比最高的行业。先剔除行业影响，再分组。

按得分分组是通行做法。按检验次数调整临界值是 AlphaLattice 的规定。

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（分组检验时）

### 返回值

最高分组与最低分组的后续平均收益率之差。

## 用 Python 计算

```python
sort(found: Table, by: Sequence[str], outcome: str, *, groups: int) -> Sorted
judged(figure: NDArray[np.float64], spans: int, *, days: int | None = None, names: NDArray[np.int64] | None = None) -> Mean
```
