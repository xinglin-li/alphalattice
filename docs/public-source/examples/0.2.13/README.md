# Example reports from 0.2.13

Two measured runs of 0.2.13's release candidate. Each started from an empty folder and covered the full universe, online, with no outside help, for the same trade date, 2026-12-08:

- **Claude Code with Claude Haiku**: first use reached the committee's report in 33.5 minutes for $1.61 of agent usage. Files: [committee report](https://xinglin-li.github.io/alphalattice/examples/0.2.13/claude-code-haiku.html) and [positions](https://xinglin-li.github.io/alphalattice/examples/0.2.13/claude-code-haiku-positions-2026-12-08.csv).
- **Codex with GPT-6 Luna**: first use took 64.8 minutes for $0.61. Files: [committee report](https://xinglin-li.github.io/alphalattice/examples/0.2.13/codex-luna.html) and [positions](https://xinglin-li.github.io/alphalattice/examples/0.2.13/codex-luna-positions-2026-12-08.md).

Each committee report is the product's own report, as the agent received it. It holds:
- the final positions;
- the committee's verdict and commentary;
- the chief risk officer's review;
- the Analysts' findings, each with the Evidence it cites.

Download the HTML file and open it in a browser. These are research positions for a past date, not advice.

## How the two compare

| | Claude Code with Haiku | Codex with GPT-6 Luna |
| --- | --- | --- |
| Positions | 109 names | 106 names, 105 of them shared |
| Committee verdict | Proceed with notes, no weight changed | Proceed with notes, no weight changed |
| The PM's stance | No hard defect found | Objected on six named holdings |
| Chief risk officer | 16 risks: 2 high, 13 medium, 1 low | 6 risks, all medium |
| Analyst findings | 121, of which 66 adverse, on 40 issuers | 83, of which 46 adverse, on 39 issuers |
| Holdings with filings read | 34 of 109 | 30 of 106 |
| The next-day Daily | 10.1 min, $0.31 | 31.5 min, $0.17 |

- **What they share.** Both books hold the same largest positions, led by ADI at 2.85%, and the next-day Daily exited the same eight names in both.
- **Where the books differ.** The largest weight differences are in MRK (0.47% against 1.43%), PANW, CF, WSM, VLO and GLW.
- **Depth of review.** Haiku's review went deeper, with more findings and a graded risk list.
- **Two errors in the Luna Daily.** Luna's agent turned the daily committee on after the person had declined it. It also reported 99% of the book reviewed, where its own risk record shows 61%. These are observations from the 0.2.13 run. For current committee behavior, see [The daily committee](../../cli.md#the-daily-committee).
