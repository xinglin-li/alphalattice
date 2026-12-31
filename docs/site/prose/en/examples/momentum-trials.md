---
title: Your first study
description: Do last year's biggest winners beat holding every company equally? One real study, from the question to the verdict.
---

# Your first study

Buying only the past year's biggest winners led the benchmark by up to 8.1 points a year over eight years. It still failed the test. The benchmark splits its money equally among every company on the list.

![The start of the study's report: eight tests, none passed. The best version led by 8.1% a year with a t value of 1.66. An example from public data, not investment advice.](../assets/first-study-report-dark.webp){ .shot data-light="../assets/first-study-report-light.webp" }

## 1. Open the example {#open}

If you only want to follow along, read on. To see it on your own computer, [install AlphaLattice](https://alphalattice.dev/docs/guide/handbook/install.md) and tell your agent:

```text
Open the example workspace that comes with AlphaLattice.
```

Your browser opens a finished workspace. It downloads nothing, and no agent does research in it. Under **Research log**, open **Do the past year's biggest winners beat holding all of them equally?** and follow each step beside this page.

## 2. Ask the question {#ask}

To run the study yourself, take your workspace through its [first preparation](https://alphalattice.dev/docs/guide/handbook/getting-started.md), then send this to Claude Code or Codex:

```text
Among large US companies, does buying only the past year's biggest winners beat buying a bit of everything? Try eight versions, changing one thing at a time. Then tell me what you conclude, and remember what we learned.
```

The request settles the four things a test needs:

| A test needs | Here |
| --- | --- |
| A list | Large US companies |
| A rule | Buy the past year's biggest winners |
| Something to beat | Holding every company equally |
| A limit on the search | Eight versions, one change each |

## 3. Write the eight versions {#versions}

The first version holds the 35 companies that rose most over the past year, not counting the latest month. No company may exceed 6% of the portfolio, and half the money moves to cash when the market turns rough. Each of the other seven changes one thing:

| # | Version | What changed |
| ---: | --- | --- |
| 1 | Momentum | The first version |
| 2 | Winners fully invested | Never moves to cash |
| 3 | Winners 10 | Holds 10 companies |
| 4 | Winners 60 | Holds 60 companies |
| 5 | Winners 6-month | Ranks by the six-month rise |
| 6 | Winners no skip | Counts the latest month |
| 7 | Winners monthly | Rebalances over a month instead of three days |
| 8 | Winners within sector | Ranks each company within its own sector |

The agent writes each version as one Python file. Open any of them, or ask the agent to explain it line by line.

## 4. Backtest day by day {#backtest}

AlphaLattice ran every version from December 22, 2017 to December 22, 2025, a total of 2,010 trading days. The strategy and the benchmark both paid 0.05% (5 basis points) of the amount traded, on every purchase and every sale. The most recent year of prices was left out, so repeated changes could not be fitted to it.

**Steps** shows what each step did and how long it took. The eight backtests took 7 minutes 4 seconds.

![The study's steps: each version's backtest, the time it took and its annual excess return.](../assets/first-study-steps-dark.webp){ .shot data-light="../assets/first-study-steps-light.webp" }

Version 2 led by the most. This is how it went:

![Version 2 and the benchmark: total return above, drawdown below.](../assets/first-study-curve-dark.webp){ .shot data-light="../assets/first-study-curve-light.webp" }

- **The upper chart shows return.** It sets the version beside the benchmark. The version led in six of the eight years.
- **The lower chart shows risk.** This version once fell 38.0% from its high, against 36.2% for the benchmark. Of $100,000 put in at that high, about $62,000 was left at the bottom.

## 5. Test whether the lead is significant {#result-table}

The t value measures how reliable a lead is, and it must be above the threshold to pass. All eight versions finished ahead of the benchmark. None passed:

<figure class="interactive" data-chart="trials" markdown="1">
<figcaption>Eight t values against the threshold</figcaption>

| Version | t value | Threshold at the time | Threshold after eight tests |
| --- | ---: | ---: | ---: |
| Momentum | 1.08 | 1.66 | 2.54 |
| Winners fully invested | 1.66 | 1.98 | 2.54 |
| Winners 10 | 0.78 | 2.15 | 2.54 |
| Winners 60 | 0.82 | 2.27 | 2.54 |
| Winners 6-month | 1.06 | 2.36 | 2.54 |
| Winners no skip | 1.06 | 2.43 | 2.54 |
| Winners monthly | 0.95 | 2.49 | 2.54 |
| Winners within sector | 0.95 | 2.54 | 2.54 |

</figure>

**Look at the second bar first.** This version led by 8.11 points a year with a standard error of 4.89 points, and 8.11 ÷ 4.89 ≈ 1.66. After eight tests the threshold is 2.54, so it falls well short.

**Then see why the threshold rises.** The more versions you try, the more likely one of them leads by chance:

| Tests | Threshold | A t value of 1.66 |
| --- | ---: | --- |
| 1 | 1.66 | Just below |
| 8 | 2.54 | Below |

Two later studies near this one brought the count to 13 and the threshold to 2.72. The Workbench holds every version to the latest count, so its report shows 2.72.

See [how the threshold is worked out](https://alphalattice.dev/docs/reference/methods/bar-for-tries.md).
{: #case-code }

## 6. Know what the verdict covers {#case-limit}

Failing the test means this history cannot confirm the rule. It does not prove that the rule is useless. Two more things limit the result.

### The list holds today's companies {#today-list}

Those that left it are missing, which can make any rule look better than it was. Even a t value above the threshold would only read **Undetermined** here. A workspace of the [Nasdaq-100](../positions/first.md) knows its members on each past day and can repeat the test on the list as it was.

### The biggest lead came with the deepest fall {#cash}

Staying fully invested gave the 8.1-point lead and a drawdown of 38.0%. The first version moved to cash when the market turned rough. It led by 5.4 points and fell 23.7%.

## 7. Review it and keep the lessons {#review}

A finished study waits under **Evaluation** for your word. You can adopt one that failed its test:

- **Adopt**: you accept what the study concluded. This puts no strategy to work.
- **Redo**: the agent studies it again.
- **Drop**: you want no more of this direction. The next study near it sees this one first.

Your agent receives your exact words. The test result and the saved lessons stay as they are.

![Evaluation: add a note, then adopt the study, ask for it again or drop it.](../assets/first-study-review-dark.webp){ .shot data-light="../assets/first-study-review-light.webp" }

The agent also saved what it learned. One of its lessons, as it wrote it:

> The universe is today's index list and the Host does not claim historical membership, so the window may favour names that later stayed in the index; treat the result as a question about this list, not as market history.

## 8. Build on it {#next-study}

The next study near this one starts by reading those lessons. In the example, the agent then tested the opposite rule: buy the past year's biggest losers. They led the same list too, by 5.1 points a year against 5.4 for the winners. Both ends of the ranking led by about as much, so a lead over today's list says little for the ranking itself.

## Next steps {#next}

- [Read the verdict](../guide/strategy-lead.md): read every figure on the scorecard.
- [Lead over holding the same list](https://alphalattice.dev/docs/reference/methods/strategy-lead.md): the hypothesis, the formulas and the source of this test.
- [What AlphaLattice can do](../guide/what-it-does.md): what else you can ask, and how far each answer goes.
