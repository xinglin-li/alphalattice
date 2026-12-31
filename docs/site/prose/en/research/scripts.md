---
title: Research with a script
description: Have your agent write a Python script that joins AlphaLattice with other libraries.
---

# Research with a script

When no other study fits, ask your agent for a Python script. It can call AlphaLattice's data and analysis, and use the other libraries installed with it.

```text
Write a script that shows how closely JPMorgan, Bank of America and Wells Fargo have moved together each day since 2022.
```

The three banks move closely together, Bank of America and Wells Fargo most of all:

| Pair | Correlation |
| --- | ---: |
| Bank of America and Wells Fargo | 0.82 |
| Bank of America and JPMorgan | 0.80 |
| JPMorgan and Wells Fargo | 0.76 |

The script gave this in the example workspace. It is one Python file that you can open, or ask your agent to explain.

## What a script can use {#use}

| | |
| --- | --- |
| Data | Prices, companies, index members, filings and company figures kept on your computer |
| Analysis | The same tools that answer your questions, such as returns, comparisons and price ranges |
| Libraries | Those installed with AlphaLattice, among them pandas, scikit-learn and statsmodels |

A script cannot call a command that starts a task, changes the workspace or needs your consent.

## What is recorded {#log}

- **Research log** keeps each run and what it printed.
- If a script compared several versions of a strategy, your agent has to say how many when it tests one of them. That number counts as tests.

## Limits {#limits}

- A script does not run in a sandbox. It can do whatever a program you start yourself can do. Read a script from someone else before you run it.
- One run can call AlphaLattice up to 1,000 times.
- A script prints results without a verdict. For one, [test a signal](signal.md) or [test a strategy](strategy.md).

The functions and their options are in [Research flows](https://alphalattice.dev/docs/guide/handbook/research-flows.md).
