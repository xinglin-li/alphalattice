# How has it done?

Return, volatility and drawdown of a stock, a sector, the S&P 500 or your own strategy.

```text
How has Nvidia done over the past year?
```

It lost about a quarter over the year and was down by half at its lowest, while the S&P 500 rose.

> Over the last 252 sessions, to 2026-12-24: Nvidia returned -24.7%, with a volatility of 54.9% and a maximum drawdown of -50.1%; the S&P 500 returned +8.8%.

## Is it more volatile than usual?

```text
Is Nvidia more volatile than usual?
```

Yes. Its volatility over the last 21 trading days was 69.5%, or 1.76 times its usual 39.4%. That is higher than in 88% of its earlier 21-day periods.

| Nvidia over ten years | Value |
| --- | ---: |
| Days it lost 5% or more | 109 of 2,514 |
| Worst month | -32.0% |

Both answers come from the example workspace.

## Read the answer

- **Return** includes dividends. The return by price alone stands beside it.
- **Volatility and drawdown** cover the last 252 trading days, about one year. Name a day and the drawdown since then is given too.
- **A strategy** is told after trading costs. The answer says which of its days are a backtest and which were run for real.

## What you can ask

| To know | Say |
| --- | --- |
| The return since a day | How has Microsoft done since March 3, 2025? |
| What an amount is worth now | If I had put $10,000 in Microsoft three months ago, what is it worth? |
| How your strategy has done | How has my strategy done this year? |

Name up to five stocks, sectors or strategies at once.

## Limits

- It describes the past and forecasts nothing. For the next days, ask [how far it may move](range.md).
- Under 63 trading days, a return says little, and the answer tells you so.
- A company outside your lists is fetched from Yahoo Finance when you ask, if the workspace may use the network.

## Ask next

To see what drives it, go on with: [Does Nvidia follow the market or the technology sector?](moves-with.md)

## How it is worked out

[Total return](../reference/methods/total-return.md) · [Maximum drawdown](../reference/methods/maximum-drawdown.md) · [Annualized volatility](../reference/methods/annualized-volatility.md) · [Recent volatility relative to its history](../reference/methods/usual-volatility.md) · [Worst days and months](../reference/methods/worst-days-and-months.md)

Available since 0.3.1.
