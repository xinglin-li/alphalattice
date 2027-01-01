---
title: What you can add
description: Your own strategy, factor, model or data in the workspace, and how far each goes.
---

# What you can add

Say what you have in mind, and your agent writes it and tries it. AlphaLattice itself stays unchanged. The files are in your workspace.

| To add | Say | Then |
| --- | --- | --- |
| [A strategy](strategy.md) | Rank by the number of rising sessions each quarter. | Test it, and run it every day |
| [A factor](factor.md) | Make a factor of the last month's traded value over the last year's. | Test whether it predicts returns |
| [A model](model.md) | Write a ridge regression that learns again each quarter. | Test its scores |
| [A data source](data-source.md) | Read my own file of prices. | Ask about it, export it, keep a table of it |

## Which one to choose {#choose}

- You know when to buy and how much: write a **strategy**.
- You have one measure and want to know whether it helps: write a **factor**.
- You want one score from many factors: write a **model**.
- You need data that AlphaLattice does not have: add a **data source**.

## The check before it runs {#check}

Each file is first tried on made-up data. A fault is named with its line and what to change. The check says only that the file runs. Whether it is any good is for the test to say.

## Limits {#limits}

- A data source can be asked about and exported, and a strategy file can read a table kept from it. Studies of factors and models do not read it yet. A file of your own scores [can be tested](data-source.md#scores).
- Have your agent read a stranger's file before you run it. The check guards against mistakes, not against code written to do harm.

To write or publish one yourself, see [Write a plugin](https://alphalattice.dev/docs/guide/handbook/plugins.md).
