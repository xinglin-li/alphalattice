# Run a study

## A Factor study and its horizon

**A Factor study**: `alphalattice study controls` → `alphalattice study plan` →
`alphalattice study run` → `alphalattice study show`.

```powershell
alphalattice study controls --input <input> --save-declaration "<workspace>/output/<session>/study.yaml"
alphalattice study plan --input <input> --file "<workspace>/output/<session>/study.yaml" --output "<workspace>/output/<session>/plan.json"
alphalattice study run --from "<workspace>/output/<session>/plan.json" --wait --output "<workspace>/output/<session>/run.json"
alphalattice study show <task> --output "<workspace>/output/<session>/study.json"
```

Factor studies screen returns over 1, 5 or 21 trading sessions, with 1 as the default. Select
`factor.prediction_horizon_sessions` in the declaration from `alphalattice study controls`. For a
roughly monthly holding period, choose 21. State the chosen horizon before the study.

Use `analyze table` for table steps and the page `judge-a-strategy-file` to judge a rule. For
research, use the wheel's offered methods and name unsupported targets or horizons. If controls
cannot express the question, explain the choices and their limits.

Report each evidence class with its `reason_codes`. The reason code
`DIRECTIONALLY_POSITIVE_NOT_BY_CONFIRMED` always means positive direction without confirmation at
the study's false-discovery threshold. Newly classified evidence puts it in
`DIRECTIONAL_NOT_CONFIRMED` and keeps `POSITIVE_OOS_EVIDENCE` for confirmed direction; a study
saved before that class keeps it under `POSITIVE_OOS_EVIDENCE`. What each class means is in the
research Skill's reference on the research contract.

## An Alpha study, a Risk study, a book and a formula factor

**An Alpha study from a Factor study**: the Factor study's offered curation, then the handoff it
offers → `alphalattice study plan` → `alphalattice study run`. Where
`alphalattice study show` gives `in_words`, say it first: a sentence a candidate, whether its score
says anything of what the names did next. Where it gives none, say that it gave no verdict.

**A Risk study** evaluates the covariance estimator over the formation dates it declares. Its
report sizes no book; a book whose sizing uses a risk estimate takes a Risk study of the same
input. Its kind is `risk.covariance-development`, and its commands are `alphalattice study controls
--kind risk.covariance-development` → `alphalattice study plan` → `alphalattice study run`.

**A book**: `alphalattice book draft` → `alphalattice study plan` → `alphalattice study run` →
`alphalattice study show`.

**A formula factor**: `alphalattice feature controls` → its offered plan, trial and review. For
your own implementation, follow the custom factor steps at
https://alphalattice.dev/docs/guide/handbook/plugins/#the-custom-factor-slot before planning.

## A data issue and a refused declaration

**A data issue**: `alphalattice issue list` → `alphalattice issue preview` for the returned case
token and offered option.

For an invalid Feature document or strategy declaration, send its offered controls or inputs
request, repair the invalid fields and plan again with the same research choices.

## The libraries of a research script

A research script may import these, by the name in code type; they come with the
product's `quant` extra:

- `numpy`: Numerical arrays, linear algebra and result checks.
- `pandas`: Table transformations and dated comparisons.
- `pyarrow`: Read and exchange typed Arrow tables.
- `scipy`: Statistical tests, distributions and numerical methods.
- `statsmodels`: Statistical modeling, diagnostics and inference.
- `sklearn` (scikit-learn): Preprocessing and held-out model comparisons.
- `cvxpy` (cvxpy-base): Describe and diagnose constrained optimization problems.
- `optuna`: Search a declared parameter space on training data.
- `lightgbm`: Fit and inspect gradient-boosted tree models on training data.
