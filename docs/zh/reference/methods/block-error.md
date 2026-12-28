# 区块标准误

日均值的抽样误差有多大？

标准误表示一个均值可能因偶然偏离多少。相邻几天持仓相近，收益率往往也相近。如果把每一天都当作新的证据，误差会显得过小，因此 AlphaLattice 以连续多日组成的区块来估计。

假设某策略六天的超额收益为 2、3、-1、-2、1 和 3，均值为 1。好的日子和差的日子都连在一起。以两日为一个区块：

<svg viewBox="0 0 360 152" aria-hidden="true"><rect class="one" x="20.9" y="32.1" width="19.9" height="33.9" rx="3"/><text x="30.9" y="146">1</text><rect class="one" x="70.6" y="15.1" width="19.9" height="50.9" rx="3"/><text x="80.6" y="146">2</text><rect class="one" x="120.3" y="66.0" width="19.9" height="17.0" rx="3"/><text x="130.3" y="146">3</text><rect class="one" x="170.1" y="66.0" width="19.9" height="33.9" rx="3"/><text x="180.0" y="146">4</text><rect class="one" x="219.8" y="49.0" width="19.9" height="17.0" rx="3"/><text x="229.7" y="146">5</text><rect class="one" x="269.5" y="15.1" width="19.9" height="50.9" rx="3"/><text x="279.4" y="146">6</text><rect class="one again" x="319.2" y="32.1" width="19.9" height="33.9" rx="3"/><text x="329.1" y="146">1</text><path class="mark" d="M1 49.0H359"/><path class="two" d="M23.9 23.6H87.5"/><path class="two" d="M73.6 49.0H137.2"/><path class="two" d="M123.3 91.5H187.0"/><path class="two" d="M173.0 74.5H236.7"/><path class="two" d="M222.8 32.1H286.4"/><path class="two" d="M272.5 23.6H336.1"/></svg>**<ul><li class="one">第 1 至第 6 日的超额收益，末尾接回第 1 日</li><li class="two">每个两日区块的均值</li><li class="mark">全部交易日的均值：1.0</li></ul>**
记从第 $i$ 日开始的区块均值为 $\two{\bar x_i}$，全部 $n$ = 6 天的均值为 $\bar x$，区块长度为 $b$ = 2。标准误为：

$$
\widehat{\mathrm{se}} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} (\two{\bar x_i} - \bar x)^2} \qquad \widehat{\mathrm{se}} = \sqrt{\frac{2}{6} \times \two{2.33}} = 0.88
$$

如果逐日计算，标准误只有 0.78，低估了误差。

## 结果怎样判读

标准误要与对应的均值一起看。均值与零相差好几个标准误时，很难用偶然解释。如果好坏行情持续的时间比区块更长，标准误会偏小，因此还要查看领先是否集中在某一时段。

## 中文示例中的结果

在[第一项研究](../../examples/momentum-trials.md)中，领先最多的版本年化超额收益为 15.71 个百分点，标准误为 6.21 个百分点。

## 计算方法

把样本切成每一段连续 21 个交易日，根据各段均值的分散程度计算误差。检验后续收益时，区块长度不短于持有期的 4 倍。

**样本均值与区块均值**

$x_t$ 为第 $t$ 日的观测值，$\bar x$ 为全部 $n$ 个交易日的均值，$\bar x_i$ 为从第 $i$ 日起连续 $b$ 个交易日的区块均值。区块超出样本末尾时，从首日接续。

$$
\bar x = \frac{1}{n} \sum_{t=1}^{n} x_t, \qquad \bar x_i = \frac{1}{b} \sum_{j=0}^{b-1} x_{i+j} \tag{1}
$$

**均值的标准误**

$\widehat{\mathrm{se}}(\bar x)$ 为均值的标准误。根号内第二个因子是 (1) 中 $n$ 个区块均值的方差，$n/b$ 为样本包含的区块数。Künsch (1989) 的区块不超出样本末尾；这里首尾相接，使每个交易日权重相同。出处：[Künsch (1989)](https://doi.org/10.1214/aos/1176347265)。

$$
\widehat{\mathrm{se}}(\bar x) = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} (\bar x_i - \bar x)^2} \tag{2}
$$

## 说明与限制

相隔一个区块后，交易日之间的相关性消失。

按默认区块长度，超过 21 个交易日才可估计标准误，至少需要 504 个交易日才给出判定。

模拟使用 2,500 组样本，每组覆盖九年。策略优势每三至六个月变化一次，存在时的年化幅度为两个标准差。在这一设定下，误报率为 9% 至 13%，高于 5% 的目标水平。查看超额收益是否集中在某一时段。按年比较检验结果。

区块首尾相接，使每个交易日权重相同。区块长度由 AlphaLattice 设定。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`, `first_names`（仅用于模型，代替策略的超额收益）

### 返回值

日均值的估计标准误。

## 用 Python 计算

```python
error_of(days: FloatArray, *, together: int = 21) -> float | None
kept_together(ahead: int) -> int
```

## 出处

- [Künsch (1989). The Jackknife and the Bootstrap for General Stationary Observations. The Annals of Statistics.](https://doi.org/10.1214/aos/1176347265)
