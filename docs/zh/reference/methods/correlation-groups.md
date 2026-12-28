# 持仓相关性分组（平均连接法）

哪些持仓经常同步涨跌？

这种方法把走势相近的持仓归为一组，不管它们标注为什么行业。一个大组里的股票再多，也相当于同一项押注。

假设有两组股票，每组两只。两组之间的四个相关系数为 0.5、0.3、0.6 和 0.4。

记一组中的股票 $i$ 与另一组中的股票 $j$ 的相关系数为 $\hat\rho_{ij}$。两组之间的均值为：

$$
\bar\rho = \frac{1}{|g|\,|h|} \sum_{i \in g} \sum_{j \in h} \hat\rho_{ij} \qquad \bar\rho = \frac{0.5 + 0.3 + 0.6 + 0.4}{2 \times 2} = 0.45
$$

结果高于 0.4，因此两组合并为一组。

## 结果怎样判读

关注每组的风险占比，以及其中包含哪些行业。跨行业的分组揭示了行业标签看不出的联系。分组只依据最近一年的数据，今后可能改变。

## 中文示例中的结果

示例工作区中，风险最大的一组有 17 家公司，占组合权重的 19.4%，承担了 32.4% 的风险。

## 计算方法

把最近 252 个交易日中走势最相近的两组持仓合并，如此反复，直到没有足够相近的两组。

**两组之间的平均相关系数**

$\hat\rho_{ij}$ 为持仓 $i$ 与 $j$ 日收益率的相关系数，$|g|$ 为分组 $g$ 中的持仓数。开始时每只持仓自成一组，每次把 $\bar\rho_{gh}$ 最大的两组 $g$ 和 $h$ 合并，直到该值低于 0.4。

$$
\bar\rho_{gh} = \frac{1}{|g|\, |h|} \sum_{i \in g} \sum_{j \in h} \hat\rho_{ij}
$$

### 用到的方法

- [日收益率相关系数](daily-correlation.md)：两组日收益率的走势有多一致？

## 说明与限制

假定过去一年的相关性在下个月仍有代表性。

需要超过 21 个交易日的记录。价格不全的持仓不参与分组。

持仓之间的联动可能只持续一段时间。组内平均相关系数接近合并界限。延长区间，复核组内股票之间的相关性。

文献按相关性对股票分层。平均连接法和合并界限由 AlphaLattice 选定。

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `groups`（已有持仓价格时）

### 返回值

按日收益率联动程度划分的持仓组。

## 另见

[scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html)

## 用 Python 计算

```python
groups(known: NDArray[np.intp], tie: Array, held: Held, shares: Array) -> list[dict[str, Any]]
```

## 出处

- [Mantegna (1999). Hierarchical structure in financial markets. The European Physical Journal B.](https://doi.org/10.1007/s100510050929)
