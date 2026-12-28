---
title: What a strategy adds beyond earlier files
description: Check whether a strategy that beats its list also adds something beyond the files already tested.
---

# What a strategy adds beyond earlier files

A mix of past winners can look strong over the period you used to select them. A spanning test asks how much of the new strategy’s lead a mix of earlier strategies can explain, with weights fitted by least squares on the same trading days.

## Which strategies enter the comparison? {#inputs}

The test considers earlier strategies judged before it on the same list. It aligns their daily leads with the new strategy’s trading days. A missing value for an earlier strategy counts as zero for that day.

Constant series are left out. Nearly identical series are not: they rank highest and use up one of the slots. The test ranks eligible series by the absolute value of their correlation with the new strategy’s daily lead. It includes at most one series per ten sessions.

## How to read the verdict {#verdict}

The test first checks the [lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md) against the cutoff for the number of tries. If the lead passes, the test applies the same cutoff to the incremental lead.

For this second comparison, AlphaLattice uses the larger of the two standard errors. Combining strategies can reduce trading costs by a small, steady amount. Using only the incremental lead’s standard error could make that saving look like a new signal.

If the overall lead passes but the incremental lead falls short, the evidence cannot distinguish the new strategy from earlier ones. A year set aside during development or trading days after activation can provide fresh evidence.

## Reproduce the result for a fixed mix {#example}

This example combines two simulated series at fixed weights over 504 sessions. The earlier series fully explain the new one, so its average daily contribution is zero.

```python docs-example
import numpy as np
from alphalattice.capabilities.validation.spanning import added

day = np.arange(504)
earlier = np.column_stack((np.sin(day / 5) / 100, np.cos(day / 9) / 100))
result = added(earlier @ np.array([0.6, 0.4]), earlier)
assert result.against == 2
assert result.mean == 0.0
print(result.against, result.mean)
```

```text
2 0.0
```

Huberman and Kandel posed the underlying question in *Mean-Variance Spanning* (1987). AlphaLattice uses the larger standard error and limits the number of earlier series according to sample size. Both are implementation choices.
