# 概率预测的 Brier 评分

检验前记录的概率与实际结果相符吗？

检验之前，你或智能体可以先说出成功的概率。这项评分把事先的说法与实际结果比较，零分最好，一分最差。

假设事先认为某策略有 70% 的概率领先股票池，结果确实领先。

记事先给出的概率为 $p$，结果为 $o$，发生取 1，未发生取 0。得分为：

$$
B = (p - o)^2 \qquad B = (0.7 - 1)^2 = 0.09
$$

如果没有领先，得分为 0.49。每次都说 50%，得分总是 0.25。

## 结果怎样判读

要看多次预测的平均分。低于 0.25，说明比每次都说 50% 更准。单独一次得分说明不了什么，因为准确的 70% 预测，十次中也会有三次落空。

## 计算方法

把事先给出的概率与实际结果比较。策略的超额收益或模型的秩相关系数大于零，即视为成功。

**单次预测的 Brier 得分**

$p$ 为事前给出的概率。事件发生时结果 $o$ 为 $1$，否则为 $0$。$B$ 为得分，$0$ 为最好。Brier (1950) 还加上“事件不发生”一项的平方，得分是这里的两倍。出处：[Brier (1950)](https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2)。

$$
B = (p - o)^2
$$

## 说明与限制

检验开始前已记录预测概率。

检验已完成，样本足以给出判定。

单次评分不足以判断预测质量。查看评分是否只来自一次检验。结合多次检验的评分判断。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `chance`（检验前已给出概率时）

### 返回值

预测概率与实际结果之差的平方。得分越低，误差越小。

## 另见

[Brier score loss](https://scikit-learn.org/stable/modules/model_evaluation.html#brier-score-loss)

## 用 Python 计算

检验前估计策略领先的概率为 0.7，结果策略领先。

```python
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

```python
settled(given: float, result: FileResult | ScoresResult | None) -> Chance
```

本次得分为 0.09。若策略未领先，得分为 0.49。若事前概率为一半，两种结果的得分均为 0.25。

## 出处

- [Brier (1950). Verification of Forecasts Expressed in Terms of Probability. Monthly Weather Review.](https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2)
