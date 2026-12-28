# Risk model backtest

How closely did realized risk match the model’s estimates?

A risk model makes a forecast every day, so it can be checked. This page sets what the model expected beside what came: the size of the daily moves, and how many days lost more than its value at risk.

Take a model that expected a volatility of 15% over the last 250 trading days. The portfolio's was 19%, and 20 days lost more than the value at risk.

Let $n$ be the number of days and $N$ the number that lost more than the value at risk. If the model is right, about 5% of days do:

$$
\frac{N}{n} \qquad \frac{20}{250} = 8\%
$$

About 12.5 such days were due, and 20 came. This model understated the risk.

## How to read the result

More days than expected, or a realized volatility above the expected one, means that the risk was understated. Over 250 days, a few more or fewer than expected can be chance, and the page gives no verdict. In calm times almost any model looks right.

## In the English example

In the example workspace, the model expected a volatility of 23.0% over the last 250 trading days, and 24.0% came. It expected 12.5 days beyond the value at risk, and 11 came.

## The calculation

What the model said before each day is set against what came, for the portfolio of the study behind the holdings.

**Expected against realized**

$\sigma_{p,t}$ is the volatility the model gave for day $t$ before that day, and $r_{p,t}$ the return that came. Over the last $n$ days, for a short and a long span, and with $A$ = 252 trading days in a year, $\sigma_{\mathrm{exp}}$ is the volatility expected and $\hat\sigma$ the one realized, from the sample standard deviation $s$. $N$ counts the days that lost more than the value at risk, where $z$ is the normal quantile for one day in 20. One in 20 of the $n$ days is expected.

$$
\sigma_{\mathrm{exp}} = \sqrt{\frac{A}{n} \sum_{t=1}^{n} \sigma_{p,t}^2}, \qquad \hat\sigma = \sqrt{A}\, s, \qquad N = \sum_{t=1}^{n} \mathbf{1}\{ r_{p,t} < -z\, \sigma_{p,t} \}
$$

### Methods it uses

- [One-day value at risk (95%)](value-at-risk.md): What loss does the model expect the portfolio to exceed one day in twenty?

## Notes and limits

The study portfolio resembles the current holdings.

The underlying study’s portfolio history is required.

A calm period can make different models look equally accurate. No daily loss exceeded the estimate. Examine the longer period as well.

The comparison reports counts without a statistical verdict.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `model_record` (Where the book goes on from a study.)

### Returns

A comparison of predicted and realized portfolio risk.

## In Python

```python
model_record(record: StudyRecord) -> dict[str, object]
```
