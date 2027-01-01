# 相对持有原股票池的超额收益

扣除成本后，策略能否跑赢同一股票池的等权组合？

这项检验回答两个问题：策略平均每年比等权持有同一批股票多赚多少，以及这份领先是否足以排除偶然。第二个问题看 t 值，也就是年化超额收益相当于几个标准误。

假设一个策略回测八年，平均每年领先 6 个百分点，标准误为 2 个百分点。这条规则共检验过八个版本，临界值为 2.54。领先相当于 3 个标准误，因此通过：

<svg viewBox="0 0 360 106" aria-hidden="true"><rect class="one" x="1" y="30" width="314.4" height="26" rx="3"/><rect class="two" x="1.0" y="66" width="103.5" height="26" rx="3"/><text class="on" x="11.0" y="84">1</text><rect class="two" x="106.5" y="66" width="103.5" height="26" rx="3"/><text class="on" x="116.5" y="84">2</text><rect class="two" x="211.9" y="66" width="103.5" height="26" rx="3"/><text class="on" x="221.9" y="84">3</text><path class="mark" d="M267.6 20V100"/><text x="267.6" y="13">2.54</text></svg>**<ul><li class="one">年化超额收益：6 个百分点</li><li class="two">标准误：每格 2 个百分点</li><li class="mark">临界值：标准误的 2.54 倍</li></ul>**
记年化超额收益为 $\one{L}$，它的标准误为 $\two{\widehat{\mathrm{se}}(L)}$。t 值是两者之比：

$$
T = \frac{\one{L}}{\two{\widehat{\mathrm{se}}(L)}} \qquad T = \frac{\one{6}}{\two{2}} = 3
$$

如果标准误为 3 个百分点，同样的领先只有 2 个标准误，就不能通过。

## 结果怎样判读

t 值越高，领先越不容易用偶然解释。接近零时，领先与随机波动无法区分；低于零表示策略落后。如果股票池只含今天仍在的公司，或者试过很多版本却没有计入，较高的 t 值也会误导。

| 结论 | 条件 |
| --- | --- |
| **通过** | t 值高于按累计检验次数计算的临界值，股票池为逐日成分，并且超额收益不能由此前的策略解释。 |
| **未通过** | t 值未超过临界值，与使用哪种股票池无关。明显落后的策略也归入此类。 |
| **无法判断** | t 值超过临界值，但回测用今天的成分股回溯历史。 |
| **旧策略已能解释** | t 值超过临界值，但此前检验过的策略已能解释这部分超额收益。 |
| **样本期限不足** | 回测不足 504 个交易日。 |

## 示例中的结果

在[第一项研究](../../examples/momentum-trials.md)中，八个版本里最好的一个年化超额收益为 15.71 个百分点，标准误为 6.21 个百分点。t 值 2.53 低于临界值 2.54，因此未通过。

## 计算方法

年化超额收益是策略与原股票池等权组合每日收益率之差的平均值，按全年 252 个交易日折算。两者都已扣除交易成本。

**年化超额收益**

$r^{\mathrm{s}}_t$ 为策略第 $t$ 日的收益率，$r^{\mathrm{ew}}_t$ 为同一股票池等权组合当日的收益率，均为扣除交易成本后的简单收益率。$n$ 为交易日数，$d_t$ 为日超额收益，$\bar d$ 为其均值。按全年 $A$ = 252 个交易日折算，得到年化超额收益 $L$。出处：[Sensoy (2009)](https://doi.org/10.1016/j.jfineco.2008.02.011)。

$$
d_t = r^{\mathrm{s}}_t - r^{\mathrm{ew}}_t, \qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t, \qquad L = A\, \bar d \tag{1}
$$

**原假设与备择假设**

原假设 $H_0$ 认为日超额收益的期望不大于零，备择假设 $H_1$ 认为它大于零。这是单侧检验，落后于股票池的策略不会通过。

$$
H_0:\ \mathbb{E}[d_t] \le 0, \qquad H_1:\ \mathbb{E}[d_t] > 0 \tag{2}
$$

**检验统计量**

$\widehat{\mathrm{se}}(\bar d)$ 为 $\bar d$ 的区块标准误。相邻几天的持仓相近，收益率可能相关，所以按 $b$ = 21 个交易日的区块估计。分子和分母同时年化，比值不变，即 $T = L / \widehat{\mathrm{se}}(L)$。Künsch (1989) 的区块不超出样本首尾，这里的区块首尾相接，使每个交易日权重相同。出处：[Künsch (1989)](https://doi.org/10.1214/aos/1176347265)。

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)} \tag{3}
$$

**拒绝条件**

按 (3) 计算的 $T$ 大于临界值 $c_m$ 时，拒绝 $H_0$。$F_{t_\nu}$ 为自由度 $\nu$ 的 $t$ 分布函数，$m$ 为累计检验次数。$\alpha$ = 5% 为各次检验中至少有一次因偶然通过的概率，沿用 Šidák (1967) 的假设，各次检验相互独立。把 $n/b$ 个区块当作独立观测来确定自由度，是 AlphaLattice 采用的近似。不足 504 个交易日时不作判定。出处：[Šidák (1967)](https://doi.org/10.1080/01621459.1967.10482935)。

$$
T > c_m, \qquad c_m = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1 \tag{4}
$$

**扣除此前策略后的条件**

只在 (4) 成立且以前检验过其他策略时使用。$\hat a$ 为这些策略的固定权重组合无法解释的日均超额收益，$\widehat{\mathrm{se}}(\hat a)$ 为它的标准误。Huberman 和 Kandel (1987) 联合检验截距与权重，这里只检验截距，并取两个标准误中较大的一个，以免微小而稳定的成本节省通过检验。出处：[Huberman, Kandel (1987)](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)。

$$
\hat a > c_m \max\left\{\widehat{\mathrm{se}}(\hat a),\ \widehat{\mathrm{se}}(\bar d)\right\} \tag{5}
$$

### 用到的方法

- [区块标准误](block-error.md)：日均值的抽样误差有多大？
- [多重检验的临界值（Šidák 校正）](bar-for-tries.md)：检验多个版本后，最好的结果仍然显著吗？
- [策略增量（张成检验）](added-to-earlier-files.md)：此前策略的固定权重组合能解释新策略的超额收益吗？

## 说明与限制

每个交易日使用当时已知的股票池。

至少需要 504 个交易日。

回测可能将当前成分股用于过去的交易日。这时，t 值未超过临界值记为“未通过”，超过时记为“无法判断”。改用逐日成分已知的股票池重新检验。

Sensoy (2009) 讨论了自行选择指数带来的偏差，因此 AlphaLattice 用策略自身的股票池作对照。[Zipline 回放核对](../../guide/handbook/methods.md#zipline)列出了独立复算的组合收益。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `lead`, `word`, `word_today`, `at_costs`, `since_written`

### 返回值

相对原股票池等权组合的年化超额收益，以及相对此前策略的年化增量。

### 返回字段

| 名称 | 含义 |
| --- | --- |
| `word` | 按检验当时的记录给出的判定。用文本表示。 |
| `word_today` | 按当前记录给出的判定。用文本表示。 |
| `lead.yearly` | 相对对照组合的超额收益。用每年的小数收益率表示。 |
| `lead.error` | 区块标准误。用每年的小数收益率表示。 |
| `lead.needed_today` | 按当前试验次数需达到的超额收益。用每年的小数收益率表示。 |

## 用 Python 计算

在 504 个交易日内，策略的年化超额收益为 2.71 个百分点，标准误为 1.58 个百分点。此前没有检验过其他版本。

```python
from scipy.special import stdtrit

lead, error, sessions = 2.71, 1.58, 504
together, luck = 21, 0.05
statistic = lead / error
cutoffs = [stdtrit(sessions / together - 1, (1 - luck) ** (1 / files)) for files in (1, 2)]
assert statistic > cutoffs[0]
assert statistic <= cutoffs[1]
for files, cutoff in enumerate(cutoffs, start=1):
    print(files, f"{cutoff:.5f}", f"{statistic:.5f}", f"{cutoff * error:.2f}")
```

```text
1 1.71387 1.71519 2.71
2 2.06240 1.71519 3.26
```

```python
lead(strategy: FloatArray, held_list: FloatArray, *, annual_sessions: float = 252.0, together: int = 21) -> Lead
added_needs(found: Lead, adds: Adds, files: int, sessions: int) -> float
word(found: Lead | None, files: int, sessions: int, *, adds: Adds | None, todays_members: bool, together: int = 21) -> Word
```

只检验一次时，t 值 1.71519 略高于临界值 1.71387。累计检验两次后，临界值升至 2.06240，同一个 t 值就低于临界值了。

## 出处

- [Sensoy (2009). Performance evaluation and self-designated benchmark indexes in the mutual fund industry. Journal of Financial Economics.](https://doi.org/10.1016/j.jfineco.2008.02.011)
- [Künsch (1989). The Jackknife and the Bootstrap for General Stationary Observations. The Annals of Statistics.](https://doi.org/10.1214/aos/1176347265)
- [Šidák (1967). Rectangular Confidence Regions for the Means of Multivariate Normal Distributions. Journal of the American Statistical Association.](https://doi.org/10.1080/01621459.1967.10482935)
- [Huberman, Kandel (1987). Mean-Variance Spanning. The Journal of Finance.](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)
