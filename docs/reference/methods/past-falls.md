# Historical market decline scenarios

How would today’s portfolio have performed during past market declines?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `past_falls` (Where the holdings' prices are held.)

## The calculation

Apply current weights to each index decline with a peak-to-trough return of -10% or lower. Find the portfolio’s worst consecutive 21 sessions over the past year and use that period in place of overlapping index declines.

```python
past_falls(prices: 'PriceHistory', weights: 'Array', names: 'Sequence[str]') -> 'list[dict[str, object]]'
_falls(index: 'Array') -> 'list[tuple[int, int]]'
```

## Returns

The return that today’s holdings would have produced during each historical decline.

## Notes and limits

Future declines resemble the historical scenarios.

Price history must cover more than 21 trading sessions.

A holding missing a price at either endpoint receives the weighted average return of the other priced holdings.

The result lists the affected holdings and their weights.

Give more weight to scenarios with prices for every holding.

Historical scenario analysis is standard practice. AlphaLattice defines which declines to include.
