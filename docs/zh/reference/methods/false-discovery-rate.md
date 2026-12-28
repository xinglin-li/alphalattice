# 错误发现率控制（Benjamini–Yekutieli）

同时检验多个因子，哪些在校正后仍然显著？

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

## 计算方法

按秩相关的 p 值从小到大排列研究中的全部因子。分组收益差不参与计算。第 k 位的临界值等于 5% 乘以 k 与因子总数之比，再除以所有名次的倒数之和。检验之间可以存在任意相关结构。

```python
benjamini_yekutieli(p_values: 'tuple[tuple[str, float], ...]') -> 'dict[str, float]'
```

## 返回值

经多重检验校正后通过的因子。

## 说明与限制

研究中检验过的因子全部计入。

至少需要一个因子。

**第 k 位的临界值条件**

$$
p_{(k)} \le \frac{k}{m \sum_{i=1}^{m} 1/i}\, \alpha
$$

p 值按升序排列，m 为因子总数，α = 5%。找出满足条件的最大 k，排名从首位到第 k 位的因子均通过。

临界值较严格，较弱的真实信号可能未通过检验。

秩相关为正，校正后仍可能未通过检验。

查看结果前，先选定较少的因子再检验。

[Benjamini, Yekutieli (2001). The Control of the False Discovery Rate in Multiple Testing Under Dependency. The Annals of Statistics. https://doi.org/10.1214/aos/1013699998: The Control of the False Discovery Rate in Multiple Testing Under Dependency](https://doi.org/10.1214/aos/1013699998)

## 另见

[statsmodels.stats.multitest.multipletests](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) · [Multiple Tests and Multiple Comparison Procedures](https://www.statsmodels.org/stable/stats.html#multiple-tests-and-multiple-comparison-procedures)

## 示例

四个因子的 p 值分别为 0.001、0.020、0.030 和 0.500。

```python docs-example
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

仅第一个因子通过，校正后的 p 值为 0.008。原始 p 值为 0.020 的因子单独检验时能通过，四个因子同时检验时，校正后的 p 值升至 0.083。
