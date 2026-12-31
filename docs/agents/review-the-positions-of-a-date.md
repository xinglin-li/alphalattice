# Review the positions of a date

## Start the review and run its road

```powershell
alphalattice strategy-book review --package <package> --dir "<workspace>/output/<session>/analysts" --update <task>
alphalattice road run --road-id <road> --road-checkpoint <n>
```

Start a new review in an empty directory. An open review for the update keeps its directory.

Never read the road's Tasks or wait on activity between checkpoints.

## What each checkpoint asks

The road reads the published positions, prepares Evidence and writes the Analyst bundles. The Host
runs each step and answers at the next checkpoint:

- `JUDGEMENT`: follow `checkpoint.next_action`. For `DISPATCH_ANALYSTS`, give each pack in
  `checkpoint.analyst_packs` to a fresh Analyst in order; it reads its bundles whole in turn. Keep
  at most three active and start the next as one finishes. For `READ_EACH_BUNDLE_HERE`, read each
  whole bundle here. Submit each answer by its route and follow corrections. Send `run` when the
  answers are in. `road.caller_step_owed` names missing `answer_<n>` steps. For `DISPATCH_CRO`,
  start the CRO likewise with `checkpoint.cro_bundle`, then send `run`.
- `PERSON_DECISION`: the Analyst reading choice. Ask `ask_now`'s question as worded, relay the
  person's exact answer by `next_requests.relay`, then send `run`.

## A refusal, a correction and the end

- `REFUSED`: follow `failure_code` and `detail`. Without installed Evidence it offers `install`:
  send it as it stands, once, then run the first command again. An install whose issuers all filed
  nothing offers the next eight. Owed corrections are in `checkpoint.corrections`: send them back,
  then the run request.
- `ENDED`: the published review. Follow `checkpoint.next_action`. Outcome `REFUSED_AT_START`
  published nothing: send `replan`.

## Go on with a review

`review continue --dir "<workspace>/output/<session>/analysts"` sends unsent answers; on a held
update it offers the holding road's step. Without `--update` it reviews the whole-support book.

Once the date's review is published, `research-update show` offers its committee.

If an Evidence install loses `evidence_setup`, read its offered form and restore the exact setup
from the original offer; that read changes no issuer or scope.
