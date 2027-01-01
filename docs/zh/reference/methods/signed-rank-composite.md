# 最强因子的等权组合

拟合出来的模型，比直接平均最强的几个因子更好吗？

## 计算方法

选出训练期内与之后收益率相关性最强的几个因子，方向相反的取反，权重全部相同，此外不作任何拟合。

**得分**

一行对应某只股票的某一天。$x_{i,j}$ 为第 $i$ 行的第 $j$ 个因子，$y_i$ 为之后的收益率。$\rho_j$ 为两者在训练样本中的相关系数，$\bar x_j$ 和 $\bar y$ 为均值。$Q$ 为 $\rho_j$ 绝对值最大的 $q$ 个因子，$\hat y_i$ 为得分。 $\operatorname{sign}$ 在数值为正时取 $1$，为负时取 $-1$。

$$
\hat y_i = \frac{1}{q} \sum_{j \in Q} \operatorname{sign}(\rho_j)\, x_{i,j}, \qquad \rho_j = \frac{\sum_i (x_{i,j} - \bar x_j)(y_i - \bar y)}{\sqrt{\sum_i (x_{i,j} - \bar x_j)^2 \sum_i (y_i - \bar y)^2}}
$$

### 示例

四个因子与之后收益率的相关系数为 0.03、-0.05、0.01 和 0.04。某只股票的因子值为 1、-2、3 和 0.5。保留 3 个因子。

保留第 1、2、4 个因子，第 2 个取反。这只股票的得分为 1.17。

## 说明与限制

入选因子的作用大致相当，且方向会延续。

因子数不少于要保留的数量，且训练日期之后的收益率已知。模型文件用几行代码即可实现，研究也支持。

入选的因子彼此雷同，或只是从众多因子中偶然胜出。每次重新拟合，入选的因子都不同。先把排序相近的因子归组，每组只取一个。

它是拟合模型必须超过的对照，道理与等权组合相同。在人工构造的数据中，三个因子作用相同时，它的排序不逊于岭回归。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`（模型文件采用这种方法学习时）

### 返回值

每只股票的得分：少数几个因子的平均值，各因子已统一为数值越高越好。

## 用 Python 计算

```python
import numpy as np

correlation = np.array([0.03, -0.05, 0.01, 0.04])
factors = np.array([1.0, -2.0, 3.0, 0.5])
kept = np.argsort(-abs(correlation))[:3]
weights = np.sign(correlation[kept]) / 3
print(sorted((kept + 1).tolist()))
print(f"{weights @ factors[kept]:.2f}")
```

```text
[1, 2, 4]
1.17
```

```python
fit_rank_composite(*, parameters: RankCompositeParameters, ordered_feature_ids: tuple[str, ...], training_features: FloatArray, training_targets: FloatArray) -> RankCompositeFit
```

## 出处

- [DeMiguel, Garlappi, Uppal (2009). Optimal Versus Naive Diversification: How Inefficient is the 1/N Portfolio Strategy? Review of Financial Studies.](https://doi.org/10.1093/rfs/hhm075)
