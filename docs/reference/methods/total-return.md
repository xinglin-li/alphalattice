# Total return

How much did a dollar grow or decline over the period?

Total return is what a holder really earned: the change in price together with the dividends, each put back into the stock on the day it was paid. The price return leaves the dividends out.

Take a stock that goes from 100 to 102 and then to 104, and pays a dividend of 1 on the first of the two days.

Let $r_t$ be the return of day $t$, dividend included. The total return over $n$ days is:

$$
R = \prod_{t=1}^{n} (1 + r_t) - 1 \qquad R = \frac{102 + 1}{100} \times \frac{104}{102} - 1 = 5.02\%
$$

By price alone it is 4.00%. Over many years the difference grows large.

## How to read the result

Compare total returns with total returns, over the same dates. An index quoted without dividends looks weaker than it was. A strategy's return is after trading costs and a stock's is not.

## In the example

In the [example workspace](../../ask/performance.md), Nvidia returned -24.7% over the last 252 trading days, and the S&P 500 8.8%.

## The calculation

The daily returns, dividends put back in, are multiplied up over the period.

**Return over the period**

$P_t$ is the closing price on day $t$ and $D_t$ the dividend of that day, both adjusted for splits. $r_t$ is the simple return with the dividend put back in. $R$ is the total return over $n$ days, and $R_{\mathrm{price}}$ leaves dividends out.

$$
r_t = \frac{P_t + D_t}{P_{t-1}} - 1, \qquad R = \prod_{t=1}^{n} (1 + r_t) - 1, \qquad R_{\mathrm{price}} = \frac{P_n}{P_0} - 1
$$

## Notes and limits

Dividends can be reinvested at that day’s price without taxes or fees.

Prices for at least two trading sessions.

A direct comparison with a stock can mislead because only the strategy return includes trading costs. Check the trading costs listed for the strategy. Compare strategies under the same cost assumptions.

The calculation uses basic arithmetic. No specific paper is cited.

## In AlphaLattice

- [analyze compare](../commands/analyze-compare.md) — `return`, `return_a_year`
- [analyze look](../commands/analyze-look.md) — `return`, `return_by_price`, `return_this_year`, `index_return`, `worth`, `worth_by_price`, `last_day`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`, `years`

### Returns

The percentage change in value over the holding period, including dividends.

## In Python

A stock rises from 100 to 104 and pays a dividend of 1 during the period.

```python
price, dividend = [100, 102, 104], [0, 1, 0]
worth = 1.0
for before, now, paid in zip(price, price[1:], dividend[1:]):
    worth *= (now + paid) / before
print(f"{worth - 1:.2%}")
print(f"{price[-1] / price[0] - 1:.2%}")
```

```text
5.02%
4.00%
```

Total return was 5.02% with dividends reinvested. The price return was 4.00%.
