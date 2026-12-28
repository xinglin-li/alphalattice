---
title: Testing a strategy’s lead
description: Find out whether choosing and weighting holdings added value over equal-weight holdings in the same historical list.
---

# Testing a strategy’s lead

Write down your hypothesis before running the backtest. For example, does the strategy’s choice of stocks and weights beat an equal allocation to the same list after costs?

Deduct costs from both portfolios. For each trading day, subtract the equally weighted portfolio’s return from the strategy’s return. Annualize the average daily difference to get the strategy’s [lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md).

## Run the test or read the latest scorecard {#run}

Check the strategy file in a workspace that has the data. Once the file passes the check, run [strategy judge](https://alphalattice.dev/docs/reference/commands/strategy-judge.md).

To read the latest scorecard after the test, run the command again on the unchanged file. Omit the declaration arguments.

To compare versions of one rule, declare them together in one request. Use `--vary`
to generate versions of one file. To compare several existing files, name them in one request without `--vary`. If their lists differ,
compare each version with its own list. For a score in a saved table, `strategy new --from-table`
creates the file for the same check and judgment.

## Why the scorecard shows two verdicts {#verdict}

The scorecard shows the backtest period and two verdicts. The first uses the number of tries recorded at the time of the test. The second uses the total so far. More tries give you more chances to find a positive lead by luck, so the cutoff rises.

With the default 21-session blocks, the test needs at least 504 sessions with returns for both portfolios. To establish a lead, you also need the list as it was known on each date. Today’s list alone cannot establish that.

## Compare with earlier strategies {#earlier-files}

Even if a strategy beats the equally weighted list, a mix of earlier strategies may explain its lead. The [spanning test](spanning.md) measures how much of the lead remains.

## A momentum example {#case}

The [momentum study](../examples/momentum-trials.md) covered 2,010 sessions. Even the highest t statistic fell below the cutoff for eight tries. Chance could still explain the lead.
