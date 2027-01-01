---
title: Activity and usage
description: See what your agents finished, what stopped and why, and how often their calls were refused.
---

# Activity and usage

```text
Which studies stopped, and why?
```

Your agent answers from the research log. The Workbench counts the same work on two pages, for the last 7 days, the last 28 days or everything.

## How the work went {#activity}

Open **Research log**, then **Activity**.

![Finished work: how many works finished on each of the last seven days, by kind.](../assets/record-activity-dark.webp){ .shot data-light="../assets/record-activity-light.webp" }

| Figure | What it shows |
| --- | --- |
| Finished work | How many works finished each day. Choose a day to open them |
| Time to finish | The median time from your question to the end, for each kind of work |
| Stopped work | What stopped, by reason, and what was given up |
| Refused calls in each work | Whether your agent meets fewer refusals as the works go on |
| Tests behind each strategy | How many versions were tested before the one now at work |
| Model usage | The tokens used, by model |

## How the tools were used {#usage}

Open **Plugins**, then **Usage**. Each tool shows its calls, its refusals, the time it took and when it was last used. Open a tool to read why its calls were refused, and choose a reason to go to the step where it was last met.

![Usage: the calls in all, and each tool's calls, refusals and time.](../assets/record-usage-dark.webp){ .shot data-light="../assets/record-usage-light.webp" }

| Count | What it means |
| --- | --- |
| Refused by a rule | A step or a permission was missing, and AlphaLattice kept its rule |
| Wrong fields | The call left out a field, or gave one that is not accepted |
| Failed | AlphaLattice, or something it depends on, failed |
| Passed on retry | The same command passed after a refusal in the same work |

## Limits {#limits}

- Only your agents' calls are counted, not what you press in the Workbench.
- No median is given for a kind with fewer than five finished works.
- Model usage appears only while reading it is on in **Settings**. A session counts with all it used, and its helper agents are not added.
- These figures tell how the work went. How good a strategy is stands in [its verdict](../guide/strategy-lead.md).
