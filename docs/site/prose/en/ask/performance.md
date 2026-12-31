---
title: How has it done?
description: Return, volatility and drawdown of a stock, a sector, the S&P 500 or your own strategy.
---

# How has it done?

```text
How has Nvidia done over the past year?
```

It lost about a quarter over the year and was down by half at its lowest, while the S&P 500 rose.

> Over the last 252 sessions, to 2026-12-24: Nvidia returned -24.7%, with a volatility of 54.9% and a maximum drawdown of -50.1%; the S&P 500 returned +8.8%.

## Is it more volatile than usual? {#unusual}

```text
Is Nvidia more volatile than usual?
```

Yes. Its volatility over the last 21 trading days was 69.5%, or 1.76 times its usual 39.4%. That is higher than in 88% of its earlier 21-day periods.

| Nvidia over ten years | Value |
| --- | ---: |
| Days it lost 5% or more | 109 of 2,514 |
| Worst month | -32.0% |

Both answers come from the example workspace.

## Read the answer {#read}

- **Return** includes dividends. The return by price alone stands beside it.
- **Volatility and drawdown** normally cover the last 252 trading days, about one year. When you give both dates, they cover the period you asked about.
- **A strategy** is told after trading costs. The answer says which of its days are a backtest and which were run for real.

## What you can ask {#ways}

Name both dates to see performance over a past period. The first date starts at its close, and the last date is included. If there was no close on the ending date, the answer uses the preceding close and names it.

| To know | Say |
| --- | --- |
| The return since a day | How has Microsoft done since March 3, 2025? |
| What an amount is worth now | If I had put $10,000 in Microsoft three months ago, what is it worth? |
| How your strategy has done | How has my strategy done this year? |

Name up to five stocks, sectors or strategies at once.

## Quotes from other markets {#markets}

```text
Where did 0700.HK close last?
```

Ask by the symbol, and you get the price of the last complete day, in the market's own money and with its date:

| Market | Symbols such as |
| --- | --- |
| Hong Kong | 0700.HK |
| Shanghai and Shenzhen | 600519.SS, 000001.SZ |
| London and Tokyo | VOD.L, 7203.T |
| Cryptocurrencies | BTC-USD, whose day ends at midnight UTC |
| Currencies | EURUSD=X, an indicative rate |
| Futures | ES=F, a chain of several contracts |

These can be asked about since 0.3.4. Two shares from different markets [can be compared](compare.md#markets). Cryptocurrencies, currencies and futures give a quote alone. Of these markets, a strategy can be tested on and hold only [Hong Kong shares](https://alphalattice.dev/docs/reference/extending-workspace/#hong-kong-names) so far.

## Limits {#limits}

- It describes the past and forecasts nothing. For the next days, ask [how far it may move](range.md).
- Under 63 trading days, a return says little, and the answer tells you so.
- Every payout that Yahoo lists counts towards the return. If it lists two of nearly the same amount within 17 days for a company that pays quarterly or less often, the second is taken for a repeat and left out. A real special dividend can look the same, so the answer names it with its day and amount. If it was really paid, the total return is too low.
- When you ask about a company outside your lists, AlphaLattice fetches its prices from Yahoo Finance if the workspace network is on.
- If Yahoo Finance cannot be reached, the answer names the missing prices within the question's time limit of about 20 seconds.
- If Yahoo prices are unavailable or incomplete, Market History can answer a question about US share prices when it covers the whole period. These answers exclude dividends.

## Ask next {#next}

To see what drives it, go on with: [Does Nvidia follow the market or the technology sector?](moves-with.md)

## How it is worked out {#methods}

[Total return](https://alphalattice.dev/docs/reference/methods/total-return.md) · [Maximum drawdown](https://alphalattice.dev/docs/reference/methods/maximum-drawdown.md) · [Annualized volatility](https://alphalattice.dev/docs/reference/methods/annualized-volatility.md) · [Recent volatility relative to its history](https://alphalattice.dev/docs/reference/methods/usual-volatility.md) · [Worst days and months](https://alphalattice.dev/docs/reference/methods/worst-days-and-months.md)
