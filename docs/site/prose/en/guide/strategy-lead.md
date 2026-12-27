---
title: Testing a strategy’s lead
description: Find out whether choosing and weighting holdings added value over equal-weight holdings in the same historical list.
---

# Testing a strategy’s lead

Start with one question you can write down before running the study. Compare the strategy and its control over the same sessions and deduct costs from both. This is the [lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md).

## Run or read the test {#run}

Check the file in a workspace with data, then use [strategy judge](https://alphalattice.dev/docs/reference/commands/strategy-judge.md). On a repeat of the same file without declarations, the command reads the latest scorecard. The scorecard names the span and shows what the result meant at the time and with the trials recorded today.

## Read the verdict first {#verdict}

Read the verdict, trial count and span together. A positive lead can still fall within what chance could explain. The cutoff rises with the number of files tried. With the standard 21-session blocks the test needs at least 504 paired sessions, and a positive verdict needs the list as it was known on each date. Today's list alone doesn't provide that evidence.

## Compare with earlier strategies {#earlier-files}

A result that beats equal-weight holdings can repeat what earlier files already found. The [spanning test](spanning.md) asks what the file added beyond those earlier results.

## Follow the worked case {#case}

In [eight momentum trials](../examples/momentum-trials.md), the strongest variant fell below the cutoff for the eight recorded trials over 2,010 sessions. Its scorecard could not tell the result from luck.
