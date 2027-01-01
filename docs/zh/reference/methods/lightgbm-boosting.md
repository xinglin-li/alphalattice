# 强惩罚的 LightGBM

面对大股票池，研究使用哪种提升树？

## 计算方法

与梯度提升一样逐棵累加。每组尚未解释的部分超过门槛才会改变得分，组内样本越多，可计入的比例越高。每棵树只使用随机抽取的一部分因子，最多训练 500 棵。

**逐棵树累加的得分**

一行对应某只股票的某一天，$y_l$ 为第 $l$ 行之后的收益率。$L_k(i)$ 为第 $k$ 棵树中与第 $i$ 行同组的样本，$|L_k(i)|$ 为其行数。$R$ 为该组中前面各棵树尚未解释的部分。$\lambda_1$ 为门槛，$\lambda_2$ 为分母中的惩罚，$\eta$ 为步长。$\hat y_i^{(0)}$ 为平均收益率，$\hat y_i^{(k)}$ 为累加 $k$ 棵树后的得分。若每棵树只抽取部分样本，则只对抽到的样本求和。 $\operatorname{sign}$ 在数值为正时取 $1$，为负时取 $-1$。出处：[Ke, Meng, Finley, Wang, Chen, Ma, Ye, Liu (2017)](https://proceedings.neurips.cc/paper/2017/hash/6449f44a102fde848669bdd9eb6b76fa-Abstract.html)。

$$
\hat y_i^{(k)} = \hat y_i^{(k-1)} + \eta\, \frac{\operatorname{sign}(R) \max(|R| - \lambda_1,\, 0)}{|L_k(i)| + \lambda_2}, \qquad R = \sum_{l \in L_k(i)} \left( y_l - \hat y_l^{(k-1)} \right)
$$

### 示例

一组 100 只股票，尚未解释的部分合计 30 个百分点。门槛为 10，分母中的惩罚为 100，步长为 0.05。

没有惩罚时，每只股票应调整 0.30 个百分点。惩罚后为 0.10，这棵树实际计入 0.005。

## 说明与限制

历史上找到的形状在之后的年份仍然成立。

由研究拟合。自行编写的模型文件无法使用该库，可改用相近的直方图梯度提升。

作用较弱且呈线性。在相同日期上，岭回归的排序同样好或更好。采用线性模型。

收益率大多是噪声，因此惩罚远高于该库的默认值。在人工构造的数据中（400 只股票），两个因子共同起作用、植入相关系数为 0.03 时，识别率为 45%，直方图梯度提升为 32%。同样强度的线性作用，识别率为 52%，岭回归为 90%。

## 在 AlphaLattice 中使用

- `study summary` — `result`（研究所用的模型采用这种方法时）
- `study verify` — `result`（研究所用的模型采用这种方法时）

### 返回值

由提升树给出的每只股票得分，小组的影响受到门槛和除数两重限制。

## 用 Python 计算

```python
total, stocks = 30.0, 100
soft, extra, step = 10, 100, 0.05
leaf = max(total - soft, 0) / (stocks + extra)
print(f"{total / stocks:.2f}")
print(f"{leaf:.2f}")
print(f"{step * leaf:.3f}")
```

```text
0.30
0.10
0.005
```

```python
DynamicPanelLightGBMAdapter()
```

## 出处

- [Ke, Meng, Finley, Wang, Chen, Ma, Ye, Liu (2017). LightGBM: A Highly Efficient Gradient Boosting Decision Tree. Advances in Neural Information Processing Systems.](https://proceedings.neurips.cc/paper/2017/hash/6449f44a102fde848669bdd9eb6b76fa-Abstract.html)
