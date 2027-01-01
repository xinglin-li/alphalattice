---
title: What is left after earlier strategies
description: Once a strategy beats its list, check that it is more than your earlier ones joined together.
---

# What is left after earlier strategies

Pick the best few strategies from a backtest, join them, and the result will usually lead over the same years. That lead tells you nothing new.

Once a lead passes its test, AlphaLattice fits the new strategy with a fixed mix of the earlier ones and tests what remains. What remains is the **incremental lead**.

## Which strategies are compared {#inputs}

- Only those tested earlier on the same list.
- Those most closely related to the new one come first, with at most one for every ten trading days.
- If an earlier strategy has no data for a day, its lead that day counts as zero.

## How the verdict is reached {#verdict}

| Lead | Incremental lead | Verdict |
| --- | --- | --- |
| Fails | Not tested | Failed |
| Passes | Passes | Passed |
| Passes | Fails | Explained by earlier ones |

Both tests use the same threshold. The second is the stricter one: a gain that is steady but very small, such as a slight saving in costs, does not count as a new source of return.

If the verdict is **Explained by earlier ones**, new trading days can still tell the strategies apart once it runs.

## A simple example {#example}

Put 60% of the money in one earlier strategy and 40% in another, and call it new. The earlier two decide its return on every day, so its incremental lead is zero. It may beat the list, yet it adds no new source of return.

For the formula, see [Incremental lead](https://alphalattice.dev/docs/reference/methods/added-to-earlier-files.md).
