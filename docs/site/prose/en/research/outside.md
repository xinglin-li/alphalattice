---
title: Test a strategy you found
description: Hand over a post, a script, a table of positions or a curve, and see what is left of it.
---

# Test a strategy you found

Paste a post or give your agent a file, and ask what is left of it.

```text
A post says holding SPY only above its 100-day average made 21% a year from 2019 to 2025. Check it for me.
```

Your agent writes the rule down, tells you what it had to assume, and tests it once. This post was made up for this page. Here is where its return went, each figure rounded:

| From the claim to here | Change | Yearly return |
| --- | ---: | ---: |
| Claimed | | 21.0% |
| Not explained by anything checked here | -10.5% | 10.5% |
| Filled at the next open, not at the close it was decided on | +1.5% | 11.9% |
| Trades charged 5 basis points a side | -0.6% | 11.4% |
| All the days judged, not only the ones it chose | -0.4% | 11.0% |

Holding SPY all the time earned 14.3% a year on the same days, so the rule failed. By the average of its daily returns it trailed SPY by 3.9 points a year. Being out of the market cost it 3.4 of them, and trading the other 0.5.

## What to hand over {#bring}

| What you have | What you get |
| --- | --- |
| A rule in words | A verdict |
| Code from any tool, such as Vibe-Trading, Qlib, backtrader or Pine | A verdict. Your agent reads the code and writes the rule again; the code never runs |
| A table of positions: day, symbol and weight | A verdict |
| A curve alone, or the returns by day, week or month of a backtest in your own code | Real or luck: how often luck alone does as well, beside cash and an index. No verdict |
| The returns of every version you tried, a column for each | How the best one, or the one you kept, stands to what luck brings the best of so many. No verdict |

Tell your agent what else you know: where it came from, the day it was made public, the yearly return, the costs, the dates and how many versions were tried. Nothing here is required.

## What you get {#answer}

- **What is left.** The same verdict as for a rule of your own, and it counts as one test.
- **Where the claimed return went.** The same trades are priced again as the publisher priced them. This is arithmetic and changes no verdict. If the claim covers days that were not tested here, you get the figures for the days both have, and no part of the gap is put down to the rest.
- **What holds it back.** One or two causes with their size, and what is known of each change that answers them. Where winning back all its costs would still leave it behind its list, it says by how much.
- **How many tries the lead would bear.** Its author may have tried many versions and shown the best.

If you go on, each change is one more test, up to twelve. In the end a version passes, or the nearest one can be watched in an account without real money, or you keep what it taught and hold the index.

## Limits {#limits}

- The last year is kept out of every test, so a recent post has no days of its own here yet. A curve is set beside cash and the index up to the same day, and what it made by itself is told over all its days.
- A rule that sells short, borrows or trades within the day cannot be tested from its rules. Run it in your own code and hand over what it returned each day.
- A company picked today was picked knowing that it did well. Test the rule on [a list known day by day](lists.md).
- Money you paid into an account or took out is no gain. If you did, hand over what the account returned each day without it, not what the account was worth. Where a column tells of a payment, or the worth leaps, you get no verdict. To set a statement beside the market with its payments left out, see [Your own account](../ask/compare.md#account).
- A return far too high for its swings most often comes from a price that was not yet known. The answer says so first: move every decision one day later, run it again and hand over what is left.
- A curve does not show its companies, its costs or how its trades were filled. The comparison with luck holds only for versions fixed before any was tested: when each version is made from the best before it, luck goes much further. Testing the rules here settles it.

To test a rule of your own, see [Test a strategy](strategy.md). For the verdicts, see [Read the verdict](../guide/strategy-lead.md).
