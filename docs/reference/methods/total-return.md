# Total return

How much did a dollar grow or decline over the period?

## In AlphaLattice

- [analyze compare](../commands/analyze-compare.md) — `return`
- [analyze look](../commands/analyze-look.md) — `return`, `return_by_price`, `return_this_year`, `index_return`, `worth`, `worth_by_price`, `last_day`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`, `years`

## The calculation

Divide the ending value by the starting value and subtract one. The calculation reinvests dividends on the ex-dividend date and adjusts for stock splits. The price return is shown separately.

```python
_since(one: 'Course', base: 'int', amount: 'float | None') -> 'dict[str, Figure]'
_own(one: 'Course', at: 'int', days: 'Together', lacks: 'list[Lack]') -> 'dict[str, Figure]'
```

## Returns

The percentage change in value over the holding period, including dividends.

## Notes and limits

Dividends can be reinvested at that day’s price without taxes or fees.

Prices for at least two trading sessions.

A direct comparison with a stock can mislead because only the strategy return includes trading costs.

Check the trading costs listed for the strategy.

Compare strategies under the same cost assumptions.

The calculation uses basic arithmetic. No specific paper is cited.

## Examples

A stock rises from 100 to 104 and pays a dividend of 1 during the period.

```python docs-example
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
