# 多重检验的临界值（Šidák 校正）

检验多个版本后，最好的结果仍然显著吗？

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`（仅用于模型，代替策略的超额收益）

## 计算方法

临界值用标准误的倍数表示。Šidák 校正的目标是将全部检验中至少出现一次误报的概率控制在 5%。临界值取自 t 分布，自由度为样本区块数减一。

```python
bar(files: 'int', sessions: 'int', *, together: 'int' = 21) -> 'float'
```

## 返回值

按检验次数调整后的临界值。结果的 t 值须高于该值才算显著。

## 说明与限制

计算假定所有检验都已计入，且相互独立。各次检验正相关时，临界值偏高。

样本至少要覆盖 504 个交易日，且不少于 4 个区块。

**t 分布临界值**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m 为检验次数，n 为交易日数。区块长度 b 默认为 21 个交易日，模型预测期较长时会增加。α = 5% 表示目标误报率。F 为 t 分布函数，自由度为 ν。

在其他地方做过的检验可能未计入总次数。

仅凭已记录的结果无法判断检验次数是否完整。

选定版本后，用后续的新数据再次检验。

[Šidák (1967). Rectangular Confidence Regions for the Means of Multivariate Normal Distributions. Journal of the American Statistical Association. https://doi.org/10.1080/01621459.1967.10482935: Rectangular Confidence Regions for the Means of Multivariate Normal Distributions](https://doi.org/10.1080/01621459.1967.10482935)

## 另见

[scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html)

## 示例

样本覆盖九年，共 2268 个交易日。比较检验 1 次、10 次和 100 次时的临界值。

```python docs-example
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

检验 1 次时，临界值为 1.66。检验 10 次时升至 2.61，检验 100 次时升至 3.38。
