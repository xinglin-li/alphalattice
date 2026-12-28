# 错误发现率控制（Benjamini–Yekutieli）

同时检验多个因子，哪些在校正后仍然显著？

检验五十个毫无预测能力的因子，也会有两三个碰巧看起来有效。这一规则收紧每个 p 值的界限，使通过的因子中，误报的预期占比保持在较低水平。

假设四个因子的 p 值依次为 0.001、0.020、0.030 和 0.500。如果单独检验，前三个都能在 5% 的水平上通过。

记因子数为 $m$，$h_m$ 为 $1/i$ 从 1 到 $m$ 的和，$\alpha$ = 5%。排名第 $k$ 的因子对应的界限为：

$$
\frac{k\, \alpha}{m\, h_m} \qquad \frac{1 \times 0.05}{4 \times 2.08} = 0.006 \qquad \frac{2 \times 0.05}{4 \times 2.08} = 0.012
$$

第一个 p 值 0.001 在界限以内，因此通过。第二个 0.020 超过界限，其余两个也未通过。

## 结果怎样判读

判断时，把因子校正后的 p 值与 5% 比较。这一规则较为严格，未通过的因子仍可能有微弱的作用。只有把检验过的因子全部计入，结论才成立。

## 中文示例中的结果

示例工作区中，用未来一个月的收益检验了 53 个因子，通过的有 0 个。最强的因子校正后的 p 值为 1.00。

## 计算方法

把全部受检因子的 p 值由小到大排列，每个 p 值与其排名对应的界限比较。无论检验之间如何相关，这一规则都成立。组间收益差不参与这项计算。

**通过的因子数**

对 $m$ 个因子各作一次检验，$p_{(k)}$ 为第 $k$ 小的 $p$ 值。$\alpha$ = 5% 为允许的错误发现率。$h_m$ 为 $1/i$ 之和，使结论在检验之间存在任意相关时仍然成立。从首位到第 $k^{*}$ 位的因子通过。没有 $k$ 满足条件时，无因子通过。出处：[Benjamini, Yekutieli (2001)](https://doi.org/10.1214/aos/1013699998)。

$$
k^{*} = \max\left\{ k : p_{(k)} \le \frac{k\, \alpha}{m\, h_m} \right\}, \qquad h_m = \sum_{i=1}^{m} \frac{1}{i} \tag{1}
$$

**校正后的 p 值**

$\tilde p_{(k)}$ 为使排名第 $k$ 的因子通过所需的最低水平，在所有 $j \ge k$ 中取最小，$p_{(j)}$、$m$ 和 $h_m$ 含义同 (1)。它不超过 $\alpha$ 时，因子通过。

$$
\tilde p_{(k)} = \min\left\{ 1,\ \min_{j \ge k} \frac{m\, h_m\, p_{(j)}}{j} \right\} \tag{2}
$$

## 说明与限制

研究中检验过的因子全部计入。

至少需要一个因子。

临界值较严格，较弱的真实信号可能未通过检验。秩相关为正，校正后仍可能未通过检验。查看结果前，先选定较少的因子再检验。

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

### 返回值

经多重检验校正后通过的因子。

## 另见

[statsmodels.stats.multitest.multipletests](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) · [Multiple Tests and Multiple Comparison Procedures](https://www.statsmodels.org/stable/stats.html#multiple-tests-and-multiple-comparison-procedures)

## 用 Python 计算

四个因子的 p 值分别为 0.001、0.020、0.030 和 0.500。

```python
from statsmodels.stats.multitest import multipletests

alpha = 0.05
passed, adjusted, *_ = multipletests([0.001, 0.020, 0.030, 0.500], alpha, "fdr_by")
print(passed.tolist())
print([round(float(one), 3) for one in adjusted])
```

```text
[True, False, False, False]
[0.008, 0.083, 0.083, 1.0]
```

```python
benjamini_yekutieli(p_values: tuple[tuple[str, float], ...]) -> dict[str, float]
```

仅第一个因子通过，校正后的 p 值为 0.008。原始 p 值为 0.020 的因子单独检验时能通过，四个因子同时检验时，校正后的 p 值升至 0.083。

## 出处

- [Benjamini, Yekutieli (2001). The Control of the False Discovery Rate in Multiple Testing Under Dependency. The Annals of Statistics.](https://doi.org/10.1214/aos/1013699998)
