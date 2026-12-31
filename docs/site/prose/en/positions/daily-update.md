---
title: An update every trading day
description: One yes, and prices and positions are updated each trading day.
---

# An update every trading day

```text
Update my positions every trading day from now on.
```

After one yes, AlphaLattice updates prices each trading day while it runs, and the strategy decides its new positions.

## What the report shows {#report}

- Companies that are new, added to, trimmed or gone.
- Changes in the index's members, taken on their day.

## Limits {#limits}

- The update starts about two hours after the close, around 18:00 Eastern Time, once the day's prices are complete.
- AlphaLattice has to be running, and your agent app may be closed.
- If the computer is asleep at that time, the update begins once it wakes. If it was off, tell your agent: "Bring my positions up to date." One update works out every trading day that was missed.
- Positions finished after the market has opened for them are marked as not in time, and do not count in [how the strategy has done since it began](https://alphalattice.dev/docs/guide/handbook/cli.md#see-whether-it-still-does-as-its-history-did).
- Say "stop the daily update" at any time, or turn it off in **Settings**.
- An update changes research positions only. It places no order.
