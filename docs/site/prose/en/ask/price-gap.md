---
title: Does a gap between two prices close?
description: Fit the usual ratio between two prices, test whether the gap closes, and see what happened afterwards.
---

# Does a gap between two prices close?

```text
Does the gap between Coca-Cola and Pepsi close again?
```

Nothing suggests that it will. The ratio the two once kept no longer holds.

> By 2026-12-24, the gap between Coca-Cola and PepsiCo had stayed on one side of its usual level long enough to show a break in the ratio fitted from 2016-12-22 to 2021-12-20.

The first half of their history sets the ratio and the second half checks it. In the five years after it was fitted, the gap spent 636 of 1,258 trading days more than two standard deviations wide. It now stands at 13.

## Read the answer {#read}

| Answer | Meaning |
| --- | --- |
| Tended to close | All three tests on the first half agree |
| No evidence that it closes | None of the three supports it |
| Unclear | The tests disagree |
| A break in the ratio | Later the gap opened and did not come back in the time expected |

When gaps did close, the answer also says how many trading days they took to halve, with a 95% range.

## Limits {#limits}

- Choose the two names before you look at their prices. Out of twenty pairs, about one looks right by chance. The answer counts the pairs tried in the same piece of work.
- The two need 756 trading days in common, about three years. A new workspace may hold less for the companies on its list; their longer history is then fetched when you ask, unless you turned the network off. If either has traded for less than that, the answer says how much is missing.
- The two may be [listed in different markets](compare.md#markets), such as 0700.HK and TCEHY. Their prices are then compared in US dollars.
- It is a test of the past. It gives no trade and allows for no trading costs.

## Ask next {#next}

To see which of the two returned more, go on with: [Did Coca-Cola really do better than Pepsi?](compare.md)

## How it is worked out {#methods}

[Engle–Granger price gap](https://alphalattice.dev/docs/reference/methods/engle-granger.md)
