# 直方图梯度提升

因子的作用是否弯曲，或只在另一因子配合时才有？

## 计算方法

模型从平均收益率出发。之后每棵树按因子值划分样本，并补上前面各棵树尚未解释部分的一小部分。因子值先归入若干区间，以加快划分点的搜索。

**逐棵树累加的得分**

一行对应某只股票的某一天。$y_i$ 为第 $i$ 行之后的收益率，$\bar y$ 为训练样本的均值。$L_k(i)$ 为第 $k$ 棵树中与第 $i$ 行同组的样本，$|L_k(i)|$ 为其行数。$\hat y_i^{(k)}$ 为累加 $k$ 棵树后的得分。$\eta$ 为步长，即每棵树采纳的比例；$\lambda$ 用于压低小组的影响。

$$
\hat y_i^{(0)} = \bar y, \qquad \hat y_i^{(k)} = \hat y_i^{(k-1)} + \eta\, \frac{\sum_{l \in L_k(i)} \left( y_l - \hat y_l^{(k-1)} \right)}{|L_k(i)| + \lambda}
$$

### 示例

三分之一的股票处于因子的两端，收益为 3 个百分点，中间的没有收益，平均为 1。直线看不出高低两端的差别。每棵树补上剩余部分的 0.1。

对两端的股票，第一棵树之后得分为 1.20，累加 30 棵树后为 2.92。

## 说明与限制

历史上的形状会延续，且每组有足够的样本。

可以在模型文件中用 scikit-learn 拟合，研究也支持这类模型。训练样本的行数应远多于因子数。

作用较弱且呈线性，或股票少、年份短。对训练年份的拟合远好于之后的年份。在相同日期上与岭回归对比，没有明显优势就用更简单的模型。

决策树由 scikit-learn 实现。在人工构造的数据中（400 只股票），弯曲的作用在植入相关系数为 0.06 时每次都能识别，线性模型则完全看不到。线性作用为 0.03 时，识别率为 82%，岭回归为 90%。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`（模型文件采用这种方法学习时）

### 返回值

每只股票的得分，由许多小型决策树相加而成，每棵树按因子把股票分组。

## 另见

[sklearn.ensemble.HistGradientBoostingRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html)

## 用 Python 计算

```python
mean, ends, step = 1, 3, 0.1
score = mean
for tree in range(1, 31):
    score += step * (ends - score)
    if tree in (1, 30):
        print(f"{score:.2f}")
```

```text
1.20
2.92
```

```python
HistGradientBoostingAdapter()
```
