# 有效风险方向数（主成分分析）

组合风险分散在多少个方向上？

持仓虽多，涨跌却往往只沿着几个共同方向，例如整个大盘或某个行业。这个数值说明组合的风险实际上分散在几个独立的方向上。

假设某组合的方差有 80% 来自一个方向，20% 来自另一个方向。

记方向 $g$ 占方差的比例为 $P_g$。等效方向数为：

$$
N_{\mathrm{eff}} = \frac{1}{\sum_g P_g^2} \qquad N_{\mathrm{eff}} = \frac{1}{0.8^2 + 0.2^2} = 1.47
$$

如果两个方向各占一半，结果为 2。

## 结果怎样判读

接近 1，说明几乎全部风险来自同一个因素，通常是大盘。只持有股票的组合大多如此。可以比较历史前后两半，看它是否发生了变化。

## 示例中的结果

示例工作区中，持有 114 家公司的组合，等效方向数为 1.04，最大的一个方向占方差的 98%。

## 计算方法

用主成分分析把持仓最近至多 2,520 个交易日的收益率分解为互不相关的方向，再按各方向占组合方差的比例计算。历史足够长时，另行给出前后两半的结果。

**等效风险方向数**

$\hat\Sigma$ 为持仓日收益率的样本协方差矩阵，$\lambda_j$ 和 $v_j$ 为其特征值与特征向量，$w$ 为持仓权重。特征值达到同组最大值 99% 的主成分合为一个方向 $g$。$P_g$ 为该方向占组合方差的比例，$N_{\mathrm{eff}}$ 表示分散程度相当于多少个占比相同的方向。出处：[Pearson (1901)](https://doi.org/10.1080/14786440109462720)。

$$
P_g = \frac{\sum_{j \in g} \lambda_j\, (v_j^{\top} w)^2}{w^{\top} \hat\Sigma\, w}, \qquad N_{\mathrm{eff}} = \frac{1}{\sum_g P_g^2}
$$

## 说明与限制

样本期内持仓间的相关性保持稳定。

全部持仓均有收益率记录的交易日至少为 252 个，且不少于持仓数的两倍。

市场急跌时，持仓间的相关性可能上升。前后两半样本的估计结果相差较大。参考后半段的估计结果。

AlphaLattice 以占比平方和的倒数计数。后续文献采用熵来度量。

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `directions`（全部持仓的共同交易日足够时）

### 返回值

组合承担的有效独立风险方向数。股票组合通常接近 1，它并不等于互不相关的持仓数量。

## 另见

[sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) · [Exact PCA and probabilistic interpretation](https://scikit-learn.org/stable/modules/decomposition.html#exact-pca-and-probabilistic-interpretation)

## 用 Python 计算

四只股票各占 25%。三只完全同步，另一只独立波动。

```python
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

```python
directions(prices: PriceHistory, weights: Array, names: Sequence[str]) -> dict[str, Any]
```

三只同步波动的股票贡献了组合方差的 90%。四只股票合计只有 1.22 个有效风险方向。

## 出处

- [Pearson (1901). On lines and planes of closest fit to systems of points in space. The London, Edinburgh, and Dublin Philosophical Magazine.](https://doi.org/10.1080/14786440109462720)
