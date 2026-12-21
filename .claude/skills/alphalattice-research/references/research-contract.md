# The research contract
Last checked: 2026-12-21 against 0.2.15.1 at develop `a87c1227d5565e76d0a89f95cb0340e4be121b2b`

Owner results set the claims:

For a requested window, universe, model or clock change, the [request index](intents.md) distinguishes admitted declaration fields from fixed installed choices; never turn a missing choice into a source edit.

- Data, Feature and Outcome preparation produce an explicit input revision. New source data never changes an experiment's sealed input.
- Factor findings plus explicit curation can produce a non-current Foundation. Alpha and Risk are upstream peers; Portfolio consumes what its recipe declares.
- Factor measures evidence over the declared horizon of 1, 5 or 21 sessions, default 1.
  State that horizon. In the study readback, report the class with its `reason_codes`. The reason says whether the adjusted
  q-value met the study's false-discovery threshold. Newly classified evidence with
  positive mean IC and spread after the support checks is `POSITIVE_OOS_EVIDENCE` when
  it did and `DIRECTIONAL_NOT_CONFIRMED` when it did not; a study saved before that
  class keeps `POSITIVE_OOS_EVIDENCE` with `DIRECTIONALLY_POSITIVE_NOT_BY_CONFIRMED`.
  Describe either unconfirmed form as directionally positive and unconfirmed.
- Alpha family qualification requires positive mean rank IC and spread with a
  Holm-adjusted p-value at or below 0.05 for `POSITIVE_OOS_EVIDENCE`. A positive
  direction without Holm confirmation is `DIRECTIONAL_NOT_CONFIRMED` and is
  outside the positive candidate set. Earlier sealed reports may show it under
  the former positive class with `DIRECTIONALLY_POSITIVE_NOT_HOLM_CONFIRMED`.
- A Risk report linked to an equal-weight book is report-only. A Portfolio declaration naming a completed Risk study on the same input sizes by it: `iv1` and `iv2` use per-name volatility; a catalog `portfolio.policy` uses its declared covariance construction (equal weight, minimum variance, score/risk/cost or sector deviation).
- A model author implements the scaffold's `fit` and `predict` contract, runs `alphalattice model check <model>`, then uses `alphalattice model sandbox <model>` on a copy at rest with the Host stopped (`host stop`). Activating it is the person's decision: the lead asks them in one line and relays their yes.
- Portfolio construction, Alternative Evidence, CRO review and report form a book's review path. A development report is not an installed strategy, prospective validation, protected permit, current recommendation or trading instruction.
- Preserve declared ranges, cutoffs, held-out boundaries, failed candidates, claims and coverage gaps. Unavailable return is not zero. The explicitly authorized `quarantine_listings` policy keeps original inputs and reports the effective population; it is retrospective screening, not point-in-time validation. Strict mode remains available.
- A comparison names no winner. Native evidence extraction needs admitted local sources and retrieval artifacts, not a managed DeepSeek credential.

## Plugins

Workspace factors use the verified fingerprint and approval path below.
Installed Evidence sources use `alphalattice.evidence_sources`. The Host owns
their admission and publication, and a review uses the source it offers.

### Custom factors

Use the resolved CLI prefix and the assigned research workspace. For a plugin named
`my-factor`, run `alphalattice plugin new my-factor` to scaffold the module,
manifest and sample. Implement the factor using that sample's shape and return the
dates in the same order as the input. Each value uses only information available
at its date.

Run `alphalattice plugin verify my-factor`. On FAILED, fix the named check and run
Verify again. On PASSED, enable the exact returned fingerprint if the assignment
permits editing the workspace's `plugins.toml`:

```toml
[enabled]
my-factor = "<verified fingerprint>"
```

Keep any existing enabled entries. Use `factor.plugin.my-factor` in the Feature
plan and take the offered request for the person's effect approval. Editing the
plugin's declared files changes its fingerprint and requires a fresh Verify and
approval.
