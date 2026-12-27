---
title: What a strategy adds beyond earlier files
description: Check whether a strategy that beats its list also adds something beyond the files already tested.
---

# What a strategy adds beyond earlier files

A mix of earlier winners can look strong on the history that picked them. A spanning test asks whether any fixed mix of the earlier results can already explain the new lead.

## Which earlier results count {#inputs}

The strategy test uses earlier judged files that stand on the same comparison. Their daily leads are aligned with the new file’s sessions. A missing earlier value contributes zero on that session. Very similar or constant series carry little independent information. The calculation orders candidate series by their association with the current lead and allows at most one series per ten sessions.

## How to read the answer {#verdict}

First the [lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md) must clear the trial-adjusted cutoff. Then the extra lead must clear that cutoff using the larger of its own error and the whole lead’s error. AlphaLattice uses the larger error because trading a combined strategy can produce a small, steady cost saving that otherwise looks much more precise than genuine new information.

If the whole lead passes and the extra lead falls short, the verdict says it cannot be told from the files before it. A year held out from development and the days after deployment can provide new evidence.

## Reproduce a fixed mix {#example}

A synthetic daily series that is just a fixed mix of two earlier series contributes zero incremental lead over 504 sessions.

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

The test follows the question posed in Huberman and Kandel, *Mean-Variance Spanning* (1987). The wider error and the sample allowance are choices in AlphaLattice.
