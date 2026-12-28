# Portfolio factor tilts

Which company characteristics are overrepresented in the portfolio?

Picking stocks by one measure often picks another along with it. This shows whether your holdings lean toward past winners, recent losers, volatile stocks or heavily traded ones, compared with the list they came from.

Take a portfolio with 70% in a stock placed at 0.9 on momentum within its industry, and 30% in one placed at 0.6. The mean of the list is 0.5.

Let $w_i$ be the weights, $g_i$ the places from 0 to 1, and $\bar g$ the mean of the list. The tilt is:

$$
\delta = \sum_i w_i\, g_i - \bar g \qquad \delta = 0.7 \times 0.9 + 0.3 \times 0.6 - 0.5 = 0.31
$$

## How to read the result

Near zero, the holdings are like the list. A clear tilt is no fault if you meant it. If you did not, part of the result may come from it and not from your idea.

## The calculation

Each stock is placed within its industry on each measure. The weighted mean place of the holdings is set against the plain mean of the list.

**Tilt on one measure**

$g_{i,f}$ is the place of stock $i$ on measure $f$ within its industry, from $0$ for the lowest to $1$ for the highest. $w_i$ is its weight in the portfolio. $\delta_f$ is the mean place of the holdings less that of all $N$ stocks of the list.

$$
\delta_f = \frac{\sum_{i} w_i\, g_{i,f}}{\sum_{i} w_i} - \frac{1}{N} \sum_{i=1}^{N} g_{i,f}
$$

## Notes and limits

Ranks capture the extent of the tilt.

Factor values for the holdings on the date in question.

A few extreme holdings can drive the tilt. Check how widely individual holdings’ ranks vary. Inspect individual holdings and their ranks.

The calculation uses mean ranks. No specific paper is cited.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `tilts` (Where the day's factors are held.)

### Returns

The portfolio’s factor rankings relative to the full list.

## In Python

```python
tilts(day: DayRanks, listings: Sequence[str], weights: Array) -> list[dict[str, Any]]
```
