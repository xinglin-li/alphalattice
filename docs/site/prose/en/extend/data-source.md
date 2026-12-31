---
title: Add a data source
description: Prices or economic series from your own file, a database or another provider.
---

# Add a data source

```text
Read the file of prices on my computer, then list the latest close of each stock.
```

Say where the data is and what each column holds. Your agent writes the declaration, reads a small sample to check it, and asks you before the source is enabled.

| Source | What to give |
| --- | --- |
| A CSV file | Its place, and what each column means |
| A SQLite, PostgreSQL or MySQL database | One read-only query |
| Anything OpenBB, CCXT or AKShare reads | The provider's name, sometimes a key |
| Another website's interface | Its address and its documentation |

The sources already checked are under [Data sources](https://alphalattice.dev/docs/guide/handbook/data-sources.md).

## Test scores of your own {#scores}

If you already have a score for each stock, you need no data source:

```text
Test the scores in this CSV file. Each row is one stock's score on one day.
```

The file names the stock, the day and when the score was known. It can be [tested as a signal](../research/signal.md) or made into a strategy and tested. A strategy that reads a file cannot run each day, since the file does not renew itself.

## What keeps the data honest {#checks}

- **Kept as given.** A missing figure stays empty. Nothing is filled in.
- **Its terms stated.** Whether prices are adjusted for splits and dividends, and in which currency.
- **Dated.** A figure that is corrected later says when.
- **Left out by name.** A row that does not fit is not kept, and the answer says which and why.

## Network and keys {#key}

Before a source is enabled, you see the websites it asks and confirm them. You set a key on your own computer. It is sent to that one website, and the source's code never sees it.

## Remove one {#forget}

```text
Remove this data source and everything it brought.
```

After you confirm, its rows are deleted from the workspace and from the backups.

## Limits {#limits}

- You can ask about the data and export it. Factors, models and strategies do not read it yet.
- Prices by the day only.
- Check that the provider's terms allow what you plan to do.

How to write one is under [Write a plugin](https://alphalattice.dev/docs/guide/handbook/plugins.md).
