---
title: Run your own strategy
description: Have a tested strategy decide each day, and watch it against its own past.
---

# Run your own strategy

```text
Put the strategy I just tested to work beside the others.
```

![The Strategies page: return and drawdown beside the S&P 500.](../assets/strategies-dark.webp){ .shot data-light="../assets/strategies-light.webp" }

To replace the one that runs, say "Run it in place of the one I have." You are asked once before it starts: from which day, in place of which strategy, and with what verdict. After your yes, it decides its own positions each trading day. Several strategies can run side by side, each with its own account, review and limits. The Overview lists the day of each. A new one joins the daily schedule where that is on; to leave it out, say so with your yes.

## What happens at the start {#start}

The most recent year was left out of the test. When you start the strategy, it runs over that year once and you see what it earned. The result does not take your decision back.

## How to follow it {#watch}

**Strategies** sets its record since then against the range of its past, after costs:

| Status | What it means |
| --- | --- |
| In line with its history | Nothing says that it has changed |
| Warning first raised on a date | Sustained weakness compared with the strategy’s own history triggered a warning. The page gives the estimated start separately. |
| Under 20 days | Too few days count to compare |
| Results in use unavailable | Something it needs is missing, and the page names it |

A day outside the usual range does not trigger a warning on its own. A warning can stay active when excess return over the most recent 21 counted trading sessions is within its usual range again. The status is informational and does not stop the strategy.

## Limits {#limits}

- A strategy that failed its test can be started too. The question states the verdict, and you decide.
- Your yes is for this one file. A changed file is tested and started again.
- The strategy it replaces runs until the new one is ready, and its record stays. You can bring it back by its name.
- It gives research positions and places no order.
