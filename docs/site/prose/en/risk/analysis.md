---
title: Risk analysis
description: Which companies and sectors carry the risk, and what past falls would cost today's holdings.
---

# Risk analysis

```text
Where is the risk in my holdings?
```

![The Risk analysis page: which companies and sectors carry more risk than their weight.](../assets/risk-dark.webp){ .shot data-light="../assets/risk-light.webp" }

## Read the result {#read}

| Part | What it means |
| --- | --- |
| Expected volatility and beta | How much the holdings move, and how far they follow the market |
| Loss on a bad day | What a poor day could cost |
| Risk by company and sector | Which ones carry most of it |
| Holdings that move together | Companies that look spread out but move as one |
| Past falls | What each would have cost today's holdings |

The page also shows the days on which the risk model was wrong.

On the command line, `alphalattice portfolio risk <id>` reads the final
publication of that update. To read an earlier one from the same update,
pass its publication ID to `--update-publication`.

## Limits {#limits}

- It is estimated from the past. Future losses may be larger.
- The risk model may not cover a holding, such as a newly listed one. The page
  then names it, and the expected volatility and the shares of risk are of the
  other holdings only.
- Holdings are grouped by the correlation of the past year. The page names the
  ones with a shorter price history, and the pairs whose correlation in the last
  three months is clearly different.
- It changes no position. To cap a risk, see [Limits you set](limits.md).
