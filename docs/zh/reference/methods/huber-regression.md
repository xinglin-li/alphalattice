# Huber 回归

怎样避免少数极端收益决定因子权重？

## 计算方法

误差较小的样本按误差的平方计入，误差较大的样本只按误差本身计入，因此单个极端收益难以大幅拉偏权重。

**求最小值的目标**

一行对应某只股票的某一天。$y_i$ 为第 $i$ 行之后的收益率，$x_{i,j}$ 为其第 $j$ 个因子。$\beta_0$ 为截距，$\beta_j$ 为因子 $j$ 的权重。$\tau$ 为误差的一般大小，与权重一同求出。$\varphi$ 为误差的计入方式，$u$ 是误差相当于 $\tau$ 的倍数：小于 $\varepsilon$ 时取平方，超出后按直线增长。$\lambda$ 为对权重的轻微惩罚。出处：[Huber (1964)](https://doi.org/10.1214/aoms/1177703732)。

$$
\begin{aligned} & \min_{\beta_0, \beta, \tau} \sum_{i=1}^{N} \left( \tau + \tau\, \varphi(u_i) \right) + \lambda \sum_{j} \beta_j^2 \\ & u_i = \frac{y_i - \beta_0 - \sum_j \beta_j x_{i,j}}{\tau} \\ & \varphi(u) = \begin{cases} u^2 & |u| < \varepsilon \\ 2 \varepsilon |u| - \varepsilon^2 & |u| \ge \varepsilon \end{cases} \end{aligned}
$$

### 示例

一个样本的误差等于一般大小的 1 倍，另一个为 10 倍，界限为 1.35 倍。

第一个样本按两种方式都计为 1.0。第二个按平方计为 100.0，在这里只计为 25.2。

## 说明与限制

极端收益属于噪声，而不是所要寻找的规律。

可以在模型文件中用 scikit-learn 拟合，研究也支持这类模型。训练样本的行数应远多于因子数。

收益本身就来自少数极端样本。排在最前的股票明显跑赢其余股票，但秩相关系数很低。在相同日期上与岭回归对比。

在人工构造的数据中，每一百个日收益率里有一个是平常的二十倍时，它的秩相关系数为 0.041，岭回归为 0.034。没有这类日子时，两者相同。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`（模型文件采用这种方法学习时）

### 返回值

与岭回归一样给出各因子的权重，但拟合误差特别大的样本影响较小。

## 另见

[sklearn.linear_model.HuberRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.HuberRegressor.html)

## 用 Python 计算

```python
limit = 1.35
for error in (1, 10):
    square = error**2
    here = square if error < limit else 2 * limit * error - limit**2
    print(f"{square:.1f} {here:.1f}")
```

```text
1.0 1.0
100.0 25.2
```

```python
HuberLinearAdapter()
```

## 出处

- [Huber (1964). Robust Estimation of a Location Parameter. Annals of Mathematical Statistics.](https://doi.org/10.1214/aoms/1177703732)
