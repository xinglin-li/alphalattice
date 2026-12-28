# 有效风险方向数（主成分分析）

组合风险分散在多少个方向上？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `directions`（全部持仓的共同交易日足够时）

## 计算方法

用持仓的日收益率做主成分分析，最多取最近 2,520 个交易日。按当前持仓权重计算各主成分对组合方差的贡献占比。将特征值不低于组内最大值 99% 的主成分合为一个方向。各方向占比平方和的倒数就是有效方向数。样本足够时，另列前后两半样本的结果。

```python
directions(prices: 'PriceHistory', weights: 'Array', names: 'Sequence[str]') -> 'dict[str, Any]'
_direction_shares(daily: 'Array', weights: 'Array') -> 'dict[str, float | int] | None'
```

## 返回值

组合承担的有效独立风险方向数。

## 说明与限制

样本期内持仓间的相关性保持稳定。

全部持仓均有收益率记录的交易日至少为 252 个，且不少于持仓数的两倍。

**有效风险方向数**

$$
N = \frac{1}{\sum_k p_k^2}, \qquad p_k = \frac{\lambda_k (v_k^{\top} w)^2}{w^{\top} S w}
$$

S 为持仓日收益率的协方差矩阵，λₖ 和 vₖ 分别为特征值和特征向量。w 为持仓权重，pₖ 为第 k 个方向的组合方差占比。特征值达到同组最大值 99% 及以上的主成分合为一个方向，占比相加。

市场急跌时，持仓间的相关性可能上升。

前后两半样本的估计结果相差较大。

参考后半段的估计结果。

AlphaLattice 以占比平方和的倒数计数。后续文献采用熵来度量。

[Pearson (1901). On lines and planes of closest fit to systems of points in space. The London, Edinburgh, and Dublin Philosophical Magazine. https://doi.org/10.1080/14786440109462720: On lines and planes of closest fit to systems of points in space](https://doi.org/10.1080/14786440109462720)

## 另见

[sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) · [Exact PCA and probabilistic interpretation](https://scikit-learn.org/stable/modules/decomposition.html#exact-pca-and-probabilistic-interpretation)

## 示例

四只股票各占 25%。三只完全同步，另一只独立波动。

```python docs-example
import numpy as np

alike = np.array([[1, 1, 1, 0], [1, 1, 1, 0], [1, 1, 1, 0], [0, 0, 0, 1.0]])
weights = np.full(4, 0.25)
roots, ways = np.linalg.eigh(alike)
part = roots * (ways.T @ weights) ** 2
part /= part.sum()
print(f"{part.max():.0%}")
print(f"{1 / (part @ part):.2f}")
```

```text
90%
1.22
```

三只同步波动的股票贡献了组合方差的 90%。四只股票合计只有 1.22 个有效风险方向。
