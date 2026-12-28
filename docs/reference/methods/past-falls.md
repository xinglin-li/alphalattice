# Historical market decline scenarios

How would today’s portfolio have performed during past market declines?

This asks what your holdings of today would have lost in the market falls of the past. It uses what really happened, with no assumption about how returns are distributed.

Take a portfolio with 60% in one stock, 30% in another and the rest in cash. In a past fall of the index by 32%, the two stocks lost 40% and 20%.

Let $w_i$ be today's weights and $R_i$ the return of asset $i$ from the high of the index to its low. The portfolio would have returned:

$$
R_p = \sum_i w_i R_i \qquad R_p = 0.6 \times (-40\%) + 0.3 \times (-20\%) = -30\%
$$

## How to read the result

Compare the loss with that of the index over the same days. If your holdings lost more, they are more exposed to that kind of fall. Every fall has its own cause, so a portfolio that stood up well in one may not in the next.

## In the English example

In the deepest fall of the index on record in the example workspace, the index lost 32.1%. The portfolio's holdings of today would have lost 36.4%.

## The calculation

Today's holdings are taken back to each time the index returned -10% or less from a high, and to their own worst 21 trading days of the last year. A holding that had no price then is given the average return of the others.

**Loss of today's holdings in a past fall**

$I_h$ is a high of the index and $I_l$ the lowest value before that high is met again. A fall counts when its return is $-u$ = -10% or lower. $R_p$ is what today's portfolio would have returned from day $h$ to day $l$, with the weight $w_i$ in asset $i$ and $V_{i,t}$ the value of one dollar put in it, dividends included. What is not invested earns nothing.

$$
\frac{I_l}{I_h} - 1 \le -u, \qquad R_p = \sum_{i} w_i \left( \frac{V_{i,l}}{V_{i,h}} - 1 \right)
$$

## Notes and limits

Future declines resemble the historical scenarios.

Price history must cover more than 21 trading sessions.

A holding missing a price at either endpoint receives the weighted average return of the other priced holdings. The result lists the affected holdings and their weights. Give more weight to scenarios with prices for every holding.

Historical scenario analysis is standard practice. AlphaLattice defines which declines to include.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `past_falls` (Where the holdings' prices are held.)

### Returns

The return that today’s holdings would have produced during each historical decline.

## In Python

```python
past_falls(prices: PriceHistory, weights: Array, names: Sequence[str]) -> list[dict[str, object]]
```
