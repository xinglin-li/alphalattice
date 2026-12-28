# Return ranges over longer horizons

How far might the price move over a week or a month?

Over a week or a month, moves add up and partly cancel. The range grows with the square root of the time, and its shape comes closer to the normal curve.

Take a stock with a volatility of 1.5% a day and a range for the next 5 days. At the lower end, its own past gives -1.10 and the normal curve -1.28, both in units of volatility.

Let $h$ be the number of days. The weight on the stock's own past is $1/\sqrt{h}$, and the rest goes to the normal curve:

$$
q = \frac{1}{\sqrt{h}}\, \hat Q + \Big( 1 - \frac{1}{\sqrt{h}} \Big) \Phi^{-1} \qquad q = 0.45 \times (-1.10) + 0.55 \times (-1.28) = -1.20
$$

Over 5 days, the lower end of the range is a return of -3.9%.

## How to read the result

The range is for the close on the last day; on the way there, the price can leave it and come back. The further ahead, the wider it gets. It assumes that volatility stays as it is now.

## In the English example

In the [example workspace](../../ask/range.md), Apple's range for the following week ran from -3.6% to 3.9%.

## The calculation

The volatility of one day is scaled by the square root of the number of days. The more days ahead, the closer the shape of the range comes to the normal curve.

**Quantile over a longer span**

$h$ is the number of days ahead and $u$ the probability of an end of the range, 10% or 90%. $\hat Q(u)$ is that quantile of the stock's own past moves and $\Phi^{-1}(u)$ that of the standard normal. $q_h(u)$ is the one used. All are in units of volatility, and the weight on the stock's own past falls as $h$ grows.

$$
q_h(u) = \frac{1}{\sqrt{h}}\, \hat Q(u) + \left(1 - \frac{1}{\sqrt{h}}\right) \Phi^{-1}(u) \tag{1}
$$

**Ends of the range**

$\hat\sigma_{n+1}$ is the volatility expected for the next day, and $\sqrt h$ carries it to $h$ days. $B_h(u)$ is the end of the range as a simple return.

$$
B_h(u) = \exp\left( \sqrt{h}\, \hat\sigma_{n+1}\, q_h(u) \right) - 1 \tag{2}
$$

### Methods it uses

- [One-day return range from historical returns](own-past-range.md): How far might the price move by the next close?

## Notes and limits

Daily returns are approximately independent after adjusting for volatility.

The data requirements match those for the one-day range.

A trend or decline can persist for weeks. Observed coverage falls well below the target. Use a one-day range and update it daily.

Sums of daily returns tend toward a normal distribution. AlphaLattice specifies the weighting rule.

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `low`, `high`, `low_price`, `high_price` (For a span of several sessions.)

### Returns

An estimated return range for a week or a month.

## See also

[scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html)
