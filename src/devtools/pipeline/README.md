# Delivery pipeline policy

## Process policy

- Maintainer commands enter through `maintainer_entry`. Each call fills unset data, backup and cache roots in one temporary folder and passes those roots to its children. Keep explicit roots when a caller owns them.
- The commit hook, the fast guard and a test run take a class below the person's programs before they start a child (`run_below_the_person`), and their children inherit it. On Windows alone; a class already lower is kept.
- The fast guard checks script and module commands for that entry boundary. Commands that work only on named files or dispatch through an existing owned-run launcher use those paths.
- Run every static check that judges a change at commit, within the hook's 30-second budget, so its red costs seconds rather than a stage; `COLD_AT_STAGE` names the one left to the stage while its cache is cold (strict mypy). The hook records each passing step under the key of what it read (`REUSED_STEPS`: the tree, what the step compares it with, the target, the public ledger and the interpreter), in the Git common folder; a commit stage takes that verdict instead of running the step again, and runs every step with no such record. A merge commit runs no hook, a clone may have none, and the queue runs the composed commit's hook, so nothing else is skipped. Run the guard's steps side by side, one process each, the slowest first, `GUARD_WORKERS` at once.
- Keep the impact runner's file-per-process default; batch only through its audited safe list and revoke batching on a process-global framework import.
- The commit stage always selects new or edited Small and Medium test functions from the Git diff. These functions
  keep their registered sizes, test markers and time limits. An edited function registered Large stays the
  nightly's like every Large row: `size-stage-selection.json` names it in `owed_to_nightly`. Unedited tests still
  follow the usual stage and lane policy.
- A change under a structural walker's scanned paths selects its test function. The product derives those
  paths from the test's repository-relative scan and its helpers. Existing structural fence laws and
  registered reader edges also apply. The nightly runs structural guards over the whole tree.
- The commit receipt verifies explicitly required tests at their declared limits. Edited functions and
  matching walkers enter Workshop through its named-test input. Other reached tests follow the existing queue.

## Verified result reuse

- Workshop commit stages currently execute selected tests without result reuse.
- Use `--result-cache <directory>`, `--result-cache-bytes <positive bytes>` and `--cache off|record|shadow|on`; default off, with record and shadow executing every selected group.
- Reuse only a verified passing first attempt in explicit on mode; keep cache decisions, original bounded metadata and provenance in the receipt, and never publish a dirty stage.
- Disable the shared store on a shadow mismatch and repair it before reenabling reuse; require reviewed shadow and recall evidence before promotion.
- Never store Large, quarantined, end-to-end or native results.
