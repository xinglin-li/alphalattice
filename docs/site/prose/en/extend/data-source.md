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

## Read your own database {#database}

```text
My prices are in a PostgreSQL database. Read them from there.
```

- **It only reads.** Your agent writes one query, and nothing is written to your database. A SQLite file is copied first, and the copy is read.
- **Your password stays with you.** You set it on your own computer, never in the conversation.
- **The connection is encrypted** unless the database is on this computer. If yours cannot be, you are asked first.
- **One read brings up to 100,000 rows**, within 16 MB and two minutes. If it goes beyond, nothing is kept.

PostgreSQL and MySQL need a small download, whose size you see before you agree. Reading from SQLite and PostgreSQL has been tested. MySQL has not yet been tried against a running server. Databases can be read since 0.3.4.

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

- You can ask about the data, export it, and keep a table of it that [a strategy file reads](https://alphalattice.dev/docs/guide/handbook/plugins/#ask-what-your-sources-brought). Studies of factors and models do not read it yet, and a strategy trades at the market's own prices.
- Prices by the day only.
- Check that the provider's terms allow what you plan to do.

How to write one is under [Write a plugin](https://alphalattice.dev/docs/guide/handbook/plugins.md).
