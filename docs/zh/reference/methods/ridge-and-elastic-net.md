# 岭回归与弹性网络

把各因子加权相加，能给股票排序吗？

## 计算方法

选取权重，使得分尽量接近之后的收益率，同时用惩罚项压低权重。岭回归压缩所有权重；弹性网络还会把较弱因子的权重压到零。

**岭回归的权重与得分**

一行对应某只股票的某一天。$x_{i,j}$ 为第 $i$ 行的第 $j$ 个因子，$y_i$ 为之后的收益率。$\bar x_j$ 和 $d_j$ 为因子 $j$ 在训练样本中的均值和离散程度，$Z$ 为由 $z_{i,j}$ 组成的矩阵。$\lambda$ 为惩罚强度，$I$ 为单位矩阵，$\hat\beta_j$ 为因子 $j$ 的权重，$\hat y_i$ 为得分。出处：[Hoerl, Kennard (1970)](https://doi.org/10.1080/00401706.1970.10488634)。

$$
\hat\beta = (Z^\top Z + \lambda I)^{-1} Z^\top (y - \bar y), \qquad \hat y_i = \bar y + \sum_{j} \hat\beta_j z_{i,j}, \qquad z_{i,j} = \frac{x_{i,j} - \bar x_j}{d_j} \tag{1}
$$

**弹性网络的权重**

$N$ 为样本行数，$g_j$ 为扣除其他因子后因子 $j$ 仍能解释的部分，不超过 $\theta \lambda$ 时权重为零。$\theta$ 决定惩罚中有多少用于剔除因子，其余用于压缩权重。$\kappa$ 以“恰好剔除全部因子的惩罚”为基准设定强度。各权重轮流计算，直到稳定。 $\operatorname{sign}$ 在数值为正时取 $1$，为负时取 $-1$。出处：[Zou, Hastie (2005)](https://doi.org/10.1111/j.1467-9868.2005.00503.x)。

$$
\hat\beta_j = \frac{\operatorname{sign}(g_j) \max(|g_j| - \theta \lambda,\, 0)}{\frac{1}{N} \sum_{i} z_{i,j}^2 + (1 - \theta) \lambda}, \qquad g_j = \frac{1}{N} \sum_{i=1}^{N} z_{i,j} \Big( y_i - \bar y - \sum_{k \ne j} \hat\beta_k z_{i,k} \Big), \qquad \lambda = \frac{\kappa}{\theta} \max_{j} \Big| \frac{1}{N} \sum_{i=1}^{N} z_{i,j} (y_i - \bar y) \Big| \tag{2}
$$

### 示例

两个因子几乎相同，收益率以权重 1 跟随第一个因子，另有噪声，共 60 行。

没有惩罚时，两个权重为 -10.7 和 11.6，几乎相互抵消。岭回归给出 0.4 和 0.5，合计接近真实值 1。

## 说明与限制

因子值每升高一个单位，对得分的影响处处相同。

可以在模型文件中用 scikit-learn 拟合，研究也支持这类模型。训练样本的行数应远多于因子数。

作用并非单向：例如中间一段最好，或某因子只在另一因子配合时才有效。分组检验能看出差异，但模型的秩相关系数接近零。改用树模型，或把变换后的因子另立一列。

在人工构造的数据中（400 只股票、12 个因子，其中三个呈线性作用），植入的相关系数为 0.03 时，两种方法在至少 90% 的试验中能识别出来。作用是弯曲的，或只在两个因子同时出现时才有的，无论多强都识别不出来。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`（模型文件采用这种方法学习时）

### 返回值

每个因子的权重，以及每只股票的得分，即因子值与权重的加权和。

## 另见

[sklearn.linear_model.Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html) · [sklearn.linear_model.ElasticNet](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.ElasticNet.html)

## 用 Python 计算

```python
import numpy as np

rng = np.random.default_rng(7)
first = rng.normal(size=60)
both = np.column_stack((first, first + rng.normal(0, 0.01, 60)))
earned = first + rng.normal(size=60)
both -= both.mean(axis=0)
for penalty in (0, 1):
    held = both.T @ both + penalty * np.eye(2)
    print(np.linalg.solve(held, both.T @ earned).round(1))
```

```text
[-10.7  11.6]
[0.4 0.5]
```

```python
fit_regularized_linear(*, parameters: RegularizedLinearParameters, training_features: FloatArray, training_targets: FloatArray, prediction_features: FloatArray) -> RegularizedLinearFit
```

## 出处

- [Hoerl, Kennard (1970). Ridge Regression: Biased Estimation for Nonorthogonal Problems. Technometrics.](https://doi.org/10.1080/00401706.1970.10488634)
- [Zou, Hastie (2005). Regularization and Variable Selection Via the Elastic Net. Journal of the Royal Statistical Society: Series B.](https://doi.org/10.1111/j.1467-9868.2005.00503.x)
