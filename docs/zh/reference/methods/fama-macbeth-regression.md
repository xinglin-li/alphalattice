# 逐日截面回归（Fama–MacBeth）

控制规模、贝塔或行业后，信号能否解释未来收益？

两个特征常常同时出现，例如过去的涨幅与公司规模。这种方法回答：控制其中一个之后，另一个与之后的收益还有多大关系。它每天作一次回归，再对斜率取平均。

假设在控制公司规模之后，三个交易日的信号斜率依次为 0.10、-0.02 和 0.07。

记第 $t$ 日的斜率为 $\hat\beta_t$，交易日数为 $n$。结果为各日斜率的均值：

$$
\bar\beta = \frac{1}{n} \sum_{t=1}^{n} \hat\beta_t \qquad \bar\beta = \frac{0.10 - 0.02 + 0.07}{3} = 0.05
$$

在规模相同的股票之间，信号每高一个标准差，之后的收益率平均高 0.05 个标准差。

## 结果怎样判读

比较加入控制变量前后的斜率。如果斜率几乎消失，说明控制变量已能解释信号。如果变化不大，说明信号有独立的作用。控制变量与信号几乎相同时，两者的斜率都不可靠。

## 计算方法

每个交易日仅纳入各项输入齐全的观测。各数值列以当日均值和总体标准差进行标准化，类别型控制变量用组别指示变量表示，采用最小二乘法拟合。对有效交易日的信号斜率等权取均值。在控制变量给定时，斜率表示信号每增加一个当日标准差，未来收益相差多少个当日标准差。各类别效应以所示组别为参照，仅在两组均有观测的日期取均值。未控制斜率采用相同日期及样本单独拟合信号。斜率之比可能大于一或为负；未控制斜率接近零时，该比值不稳定。

**每日回归与平均斜率**

对第 $t$ 日的股票 $i$，$y_{i,t}$ 为之后的收益，$x_{i,t}$ 为信号，$Z_{i,t}$ 为控制变量。$z(\cdot)$ 表示减去当日均值，再除以当日标准差。$a_t$ 为截距，$\beta_t$ 为信号的斜率，$\gamma_t$ 为控制变量的斜率，$e_{i,t}$ 为残差。$\bar\beta$ 为 $n$ 个完成拟合的交易日斜率的均值。对斜率取均值的做法来自 Fama 和 MacBeth (1973)，按日标准化是 AlphaLattice 的做法。出处：[Fama, MacBeth (1973)](https://doi.org/10.1086/260061)。

$$
z(y_{i,t}) = a_t + \beta_t\, z(x_{i,t}) + \gamma_t^{\top} Z_{i,t} + e_{i,t}, \qquad \bar\beta = \frac{1}{n} \sum_{t=1}^{n} \hat\beta_t
$$

## 说明与限制

各日截面上的条件关系近似线性。解释变量及样本纳入条件须在当日收盘时已知。用当前行业归属回填历史可能导致错分。

每日须有至少 30 只数据齐全的股票，且样本数不得少于设计矩阵列数的两倍。常数项和组别指示变量均计入列数。

剔除其他变量的影响后，某个解释变量的剩余变动过小，或有效交易日过少。逐日拟合优度中位数达到 0.99 时，命令会列出可由其他变量解释的列。结果列明跳过的交易日；有效序列不足时不给出显著性结论。删去可替代的变量，并核对各项输入的数据覆盖。

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（检验信号对未来收益的影响并纳入控制变量时）

### 返回值

报告信号的控制后斜率、同样本未控制斜率及两者之比。只对控制后的信号斜率给出显著性结论，控制变量的斜率与标准误仅供描述。

## 另见

[numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)

## 用 Python 计算

三个交易日各有 32 只股票。信号由两种成分构成。未来收益也由这两种成分决定，其中规模的权重更大。

```python
import numpy as np

from alphalattice.tools.table.blocks import regress
from alphalattice.tools.table.frame import Column, table

days = np.array(['2024-01-02', '2024-01-03', '2024-01-04'], dtype='datetime64[D]')
one = np.tile([-1, -1, 1, 1], 8)
size = np.tile([-1, 1, -1, 1], 8)
panel = table({
    'day': Column(np.repeat(days, 32)),
    'symbol': Column(np.tile([f'S{i:02d}' for i in range(32)], 3)),
    'size': Column(np.tile(size, 3)),
    'score': Column(np.tile(one + size, 3)),
    'ahead': Column(np.tile(one + 2 * size, 3), spans=1),
}, days)
answer = regress(panel, 'score', ['size'], 'ahead')(1)
print(f"{answer['slope'].value:.3f} {answer['unadjusted']['value']:.3f} {answer['share_left']:.3f}")
```

```text
0.632 0.949 0.667
```

```python
regress(found: Table, signal: str, controls: Sequence[str], outcome: str) -> Told
judged(figure: NDArray[np.float64], spans: int, *, days: int | None = None, names: NDArray[np.int64] | None = None) -> Mean
```

控制规模后的斜率为 0.632，未控制时为 0.949，约保留原斜率的三分之二。三个交易日不足以作统计推断。

## 出处

- [Fama, MacBeth (1973). Risk, Return, and Equilibrium: Empirical Tests. Journal of Political Economy.](https://doi.org/10.1086/260061)
- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
