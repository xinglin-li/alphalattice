---
title: Test factors and train models
description: See which measures predict returns, and combine them into one score.
---

# Test factors and train models

A factor is one number for each stock each day, such as its rise over the past year. Testing it means asking whether stocks with a high number go on to earn more. AlphaLattice comes with 53 factors made from prices and volume, each with its source.

```text
Do past moves predict next month's return?
```

![Factor tests: the t value across, the spread between the highest and lowest group upward. The dashed line is the threshold.](../assets/research-factors-dark.webp){ .shot data-light="../assets/research-factors-light.webp" }

In the example, none of the 53 factors passed for the next month's return. The highest t value was 2.71, against a threshold of 3.71.

## Read the result {#read}

| Measure | What it means |
| --- | --- |
| IC | How closely the factor's ranking matches the ranking of the returns that followed, from -1 to 1. Zero means no relation. Even useful factors reach only a few hundredths |
| Spread | What the group with the highest values earned above the group with the lowest |
| t value | The measured effect divided by its standard error. The further from zero, the stronger the evidence |
| Threshold | What the t value has to exceed. The more factors tested together, the higher it is |

## Train a model {#model}

A single factor usually predicts little. A model combines many into one score:

```text
Train a model on these factors and show whether its forecasts came true.
```

It learns only from what was known at the time and is tested on the days after. **Models** shows month by month how its forecasts compared with what happened.

## What you can ask {#ways}

| To know | Say |
| --- | --- |
| Whether a family of factors works | Do momentum factors still work? |
| How far ahead they predict | Do these factors predict next week's return? |
| Whether your own formula works | Write a factor: money traded this month over money traded this year. Then test it. |
| Whether your own model works | Write a ridge model that retrains every quarter, and test its scores. |

## Limits {#limits}

- Any list can test a factor by ranking every stock beside the whole list. A factor that only picks one industry shows up there too. Tests inside sectors, and the models that come with AlphaLattice, need a workspace with the S&P 500.
- A model file of your own is tested on the list it names.
- Trading costs are not counted. A factor that passes need not make money when traded.
- The correction for testing many factors assumes that all of them were chosen before any was tested. If each new factor is built from the best one so far, chance results can pass far more often than the stated rate. Settle on the final factor first, then test it on dates that played no part in designing or choosing it.
- A factor that rests on the level of a price, such as its monthly average, gets figures and no verdict: a later stock split changes that level, and nobody knew of it then. The same goes for rows picked by such a level: to leave out cheap shares, put the floor on the price traded that day or on the day's dollar volume; the answer gives your question written that way. The same holds for a query whose form does not show that splits leave it alone. A return, a ratio of one company's own prices, a price times its volume and a factor are judged as usual; a value that lies exactly on a threshold may fall on either side of it by rounding.
- On today's list, a t value above the threshold still reads **Undetermined**.

## How it is worked out {#methods}

[Rank information coefficient](https://alphalattice.dev/docs/reference/methods/rank-correlation.md) · [Top-minus-bottom decile spread](https://alphalattice.dev/docs/reference/methods/decile-spread.md) · [Test of a mean with overlapping returns](https://alphalattice.dev/docs/reference/methods/mean-over-overlapping-days.md) · [False discovery rate control](https://alphalattice.dev/docs/reference/methods/false-discovery-rate.md) · [Walk-forward validation](https://alphalattice.dev/docs/reference/methods/walk-forward.md)
