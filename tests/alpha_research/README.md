# Alpha Research Active Test Portfolio

Date: 2026-08-09

This directory holds the shared Alpha fixtures (`fixtures.py`,
`candidate_inventories.py`, `registered_catalog.py`); the tests that use them
live under `tests/unit/` and `tests/integration/`. Together they cover
deterministic numerical owners, array integrity and authority readback. They are
intentionally not a museum for every superseded Agent experiment.

## Test Classes

### Requirement and scientific regression

- `tests/unit/alpha_research/test_array_firewall.py` and
  `tests/integration/alpha_research/test_array_surface.py`: causal arrays, axes,
  duplicate detection, bounded lifetime, real read telemetry, and bitwise
  surface behavior.
- `tests/unit/alpha_modeling/test_numerical_goldens.py` and
  `tests/integration/alpha_research/test_current_viability_and_refit.py`: model
  mathematics, preprocessing prohibition, viability, and current-refit behavior.
- `tests/unit/alpha_research/test_metrics.py`: common-surface economic and
  statistical metrics.

### Authority, runtime, and recovery

- `tests/integration/alpha_research/test_alpha_qualification.py`: the
  qualification, its registry and the committer that seals a candidate set or a
  stop (what stayed of the goal loop, GR3).
- `tests/unit/alpha_research/test_catalog_and_identity.py`: registered inventory
  and identity boundaries.

## Retired Tests

The following suites were deleted after their consumers were superseded by the
Goal-driven sparse runtime or ended as pre-adoption experiments:

- fixed Alpha Graph/Task and old Agent selector boundary tests;
- Stability Case one-shot Agent review tests;
- Todo-enabled Evidence Workspace pre-adoption and reading-efficiency tests.

Their immutable records and artifacts remain historical evidence. They are not
part of the active development gate and must not be revived by copying old
tests into the current runtime.

## Verification Routing

`scripts/check_alpha_verification_impact.py` maps changed responsibilities to
the smallest active test set. Array-value or model-kernel changes require a
separate full numerical parity decision; documentation, tests, artifacts, and
qualification orchestration do not automatically trigger 60 model fits.
