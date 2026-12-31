---
title: 检验因子，训练模型
description: 检验哪些指标能预测收益，再把多个指标合成一个评分模型。
---

# 检验因子，训练模型

因子是每天为每只股票算出的一个数，例如过去一年的涨幅。检验因子，就是看数值高的股票之后是否涨得更多。AlphaLattice 自带 53 个因子，由价格和成交量算出，并注明出处。

```text
过去的涨跌能预测下个月的收益吗？
```

![因子检验页：横轴为 t 值，纵轴为多空收益差，虚线为临界值。](../assets/research-factors-dark.webp){ .shot data-light="../assets/research-factors-light.webp" }

示例中，53 个因子对下个月收益的预测都没有通过检验。t 值最高为 2.71，低于临界值 3.71。

## 结果说明 {#read}

| 指标 | 含义 |
| --- | --- |
| IC | 因子排名与之后收益排名的相关程度，在 -1 到 1 之间，0 表示没有关系。有用的因子通常也只有百分之几 |
| 多空收益差 | 因子值最高一组与最低一组之后的平均收益之差 |
| t 值 | 预测能力除以标准误。离 0 越远，证据越强 |
| 临界值 | t 值需要超过的数。同时检验的因子越多，临界值越高 |

## 训练模型 {#model}

单个因子的预测能力通常很弱。模型把多个因子合成一个评分：

```text
用这些因子训练一个评分模型，看它的预测是否兑现。
```

训练只使用当时已有的数据，再用之后的日期检验。**模型**页按月列出预测与实际收益是否一致。

## 可以这样问 {#ways}

| 想知道 | 示例 |
| --- | --- |
| 一类因子是否有效 | 动量因子还有用吗？ |
| 能预测多久 | 这些因子能预测下一周的收益吗？ |
| 自己的公式 | 帮我写一个因子：近一月成交额除以近一年成交额，再检验它。 |
| 自己的模型 | 写一个岭回归模型，每季度重新训练，检验它的评分。 |

## 适用范围 {#limits}

- 任意股票池都可以检验因子，方法是在全部股票之间排序。只是选中某个行业的因子，也会显示出效果。行业内检验和随附的模型需要包含标普 500 的工作区。
- 自己写的模型文件可以在它指定的股票池上检验。
- 没有扣除交易成本。因子通过检验，不等于按它买卖能获利。
- 因子若取决于股价的高低，例如月均价，则只给出数值，不作结论：日后的拆股会改变历史价位，而当时无人能够知道。比值和涨跌幅照常检验。
- 用今天的成分股检验历史时，即使 t 值超过临界值，结论也是**无法判断**。

## 计算方法 {#methods}

[秩相关系数](https://alphalattice.dev/docs/zh/reference/methods/rank-correlation.md) · [最高与最低十分位组的收益差](https://alphalattice.dev/docs/zh/reference/methods/decile-spread.md) · [重叠收益的均值检验](https://alphalattice.dev/docs/zh/reference/methods/mean-over-overlapping-days.md) · [错误发现率控制](https://alphalattice.dev/docs/zh/reference/methods/false-discovery-rate.md) · [滚动样本外检验](https://alphalattice.dev/docs/zh/reference/methods/walk-forward.md)
