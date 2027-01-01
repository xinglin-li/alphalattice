# 多重检验的临界值（Šidák 校正）

检验多个版本后，最好的结果仍然显著吗？

试过的版本越多，越容易有一个碰巧表现好。临界值是 t 值必须超过的数，每多检验一个版本，它就提高一些。

假设某策略回测八年，t 值为 2.20。如果只检验过这一个版本，它可以通过。如果它是 8 个版本中最好的一个，就不能通过：

<svg viewBox="0 0 360 72" aria-hidden="true"><rect class="one" x="1" y="30" width="269.7" height="26" rx="3"/><path class="mark" d="M203.6 20V66"/><path class="two" d="M311.1 20V66"/><text x="203.6" y="13">1.66</text><text x="311.1" y="13">2.54</text></svg>**<ul><li class="one">策略的 t 值：2.20</li><li class="two">检验 8 次后的临界值：2.54</li><li class="mark">只检验一次时的临界值：1.66</li></ul>**
记检验过的版本数为 $m$，允许至少有一个因偶然通过的概率为 $\alpha$ = 5%。临界值为 $t$ 分布的分位数：

$$
\two{c_m} = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right) \qquad \two{c_{8}} = F^{-1}_{t_\nu}(0.9936) = \two{2.54}
$$

如果不作校正，8 个毫无优势的版本中，至少有一个通过的概率约为 34%。检验 100 个版本后，临界值升至 3.39。

## 结果怎样判读

临界值提高，不表示策略变差，而是因为试得更多，所需的证据也更多。如果有些检验没有计入，例如在别处试过的版本，临界值就会偏低。

## 示例中的结果

[第一项研究](../../examples/momentum-trials.md)检验了八个版本，临界值为 2.54，其中最好的一个 t 值为 2.53。

## 计算方法

t 统计量必须超过的数值。它使累计全部检验中，哪怕只出现一次误报的概率也控制在 5%。

**临界值应满足的条件**

$T_j$ 为第 $j$ 次检验的统计量，$m$ 为检验次数。若所有策略都没有真实领先，最大的统计量应以 $1 - \alpha$ 的概率不超过临界值 $c_m$，其中 $\alpha$ = 5%。各次检验相互独立时，概率可以写成乘积，见 Šidák (1967)。$F_{t_\nu}$ 为 $t$ 分布函数。出处：[Šidák (1967)](https://doi.org/10.1080/01621459.1967.10482935)。

$$
\Pr\Big(\max_{1 \le j \le m} T_j \le c_m\Big) = F_{t_\nu}(c_m)^m = 1 - \alpha \tag{1}
$$

**临界值**

由 (1) 解出临界值 $c_m$。自由度 $\nu$ 把 $n$ 个交易日中的 $n/b$ 个区块当作独立观测，区块长度 $b$ = 21 个交易日，这是 AlphaLattice 采用的近似。预测期较长的模型使用更长的区块。

$$
c_m = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1 \tag{2}
$$

## 说明与限制

计算假定所有检验都已计入，且相互独立。各次检验正相关时，临界值偏高。

样本至少要覆盖 504 个交易日，且不少于 4 个区块。

在其他地方做过的检验可能未计入总次数。仅凭已记录的结果无法判断检验次数是否完整。选定版本后，用后续的新数据再次检验。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`（仅用于模型，代替策略的超额收益）
- [analyze table](../commands/analyze-table.md) — `in_words`, `found`（将每日收益曲线与随机波动比较时）

### 返回值

按检验次数调整后的临界值。结果的 t 值须高于该值才算显著。

## 另见

[scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html)

## 用 Python 计算

样本覆盖九年，共 2268 个交易日。比较检验 1 次、10 次和 100 次时的临界值。

```python
from scipy.special import stdtrit

sessions, together, luck = 2268, 21, 0.05
for files in (1, 10, 100):
    print(files, f"{stdtrit(sessions / together - 1, (1 - luck) ** (1 / files)):.2f}")
```

```text
1 1.66
10 2.61
100 3.38
```

```python
bar(files: int, sessions: int, *, together: int = 21, by_luck: float = 0.05) -> float
```

检验 1 次时，临界值为 1.66。检验 10 次时升至 2.61，检验 100 次时升至 3.38。

## 出处

- [Šidák (1967). Rectangular Confidence Regions for the Means of Multivariate Normal Distributions. Journal of the American Statistical Association.](https://doi.org/10.1080/01621459.1967.10482935)
