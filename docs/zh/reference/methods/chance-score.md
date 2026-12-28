# 概率预测的 Brier 评分

检验前记录的概率与实际结果相符吗？

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `chance`（检验前已给出概率时）

## 计算方法

策略超额收益或模型排序指标大于零时，结果记为一，否则记为零。计算事前概率与该结果之差的平方。

```python
settled(given: 'float', result: 'FileResult | ScoresResult | None') -> 'Chance'
```

## 返回值

预测概率与实际结果之差的平方。得分越低，误差越小。

## 说明与限制

检验开始前已记录预测概率。

检验已完成，样本足以给出判定。

**Brier 评分**

$$
(p - o)^2
$$

p 为事前记录的概率。事件发生时 o 为一，否则为零。

单次评分不足以判断预测质量。

查看评分是否只来自一次检验。

结合多次检验的评分判断。

[Brier (1950). Verification of Forecasts Expressed in Terms of Probability. Monthly Weather Review. https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2: Verification of Forecasts Expressed in Terms of Probability](https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2)

## 另见

[Brier score loss](https://scikit-learn.org/stable/modules/model_evaluation.html#brier-score-loss)

## 示例

检验前估计策略领先的概率为 0.7，结果策略领先。

```python docs-example
for given in (0.7, 0.5):
    for came in (1, 0):
        print(given, came, f"{(given - came) ** 2:.2f}")
```

```text
0.7 1 0.09
0.7 0 0.49
0.5 1 0.25
0.5 0 0.25
```

本次得分为 0.09。若策略未领先，得分为 0.49。若事前概率为一半，两种结果的得分均为 0.25。
