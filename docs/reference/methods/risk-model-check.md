# Risk model backtest

How closely did realized risk match the model’s estimates?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `model_record` (Where the book goes on from a study.)

## The calculation

Compare expected and realized annualized volatility for the study portfolio over two periods. For each period, also compare the actual and expected counts of days when losses exceeded one-day value at risk.

```python
model_record(record: 'StudyRecord') -> 'dict[str, object]'
```

## Returns

A comparison of predicted and realized portfolio risk.

## Notes and limits

The study portfolio resembles the current holdings.

The underlying study’s portfolio history is required.

**One-day value at risk**

$$
\mathrm{VaR} = z\, \sigma_{\mathrm{day}}
$$

z = 1.6449 and σ is daily portfolio volatility.

A calm period can make different models look equally accurate.

No daily loss exceeded the estimate.

Examine the longer period as well.

The comparison reports counts without a statistical verdict.

## See also

[One-day value at risk (95%)](value-at-risk.md)
