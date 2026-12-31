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
  send it as it stands, once, then run the first command again. An install that found
  nothing to read at any issuer offers the next eight. Owed corrections are in `checkpoint.corrections`: send them back,
  then the run request.
- `ENDED`: the published review, with what its date still has: its committee, its report or the
  goal's completion. Outcome `REFUSED_AT_START` published nothing: send `replan`.

## Go on with a review

`review continue --dir "<workspace>/output/<session>/analysts"` sends unsent answers; on a held
update it offers the holding road's step. Without `--update` it reviews the whole-support book.

Once the date's review is published, `research-update show` offers its committee.

If an Evidence install loses `evidence_setup`, read its offered form and restore the exact setup
from the original offer; that read changes no issuer or scope.

## While the review runs

`alphalattice strategy-book review --update <task> --package <package> --dir
"<workspace>/output/<session>/review"` starts the Host's review road or joins the one open for that
update. Use the directory named in the answer.

**The review road**: the Host runs every step between checkpoints itself, and
`strategy-book review` and each `road run` answer at the next one:

For `DISPATCH_ANALYSTS`, start one fresh Analyst per pack in `checkpoint.analyst_packs`, in order:
a pack lists the bundle folders one Analyst reads one after another, each whole, submitting each
bundle's answer by its route before the next. Keep at most three active and start the next as one
finishes: on Claude Code each Agent call runs in the background, and its end wakes you.

For `DISPATCH_CRO`, start the CRO with `checkpoint.cro_bundle`, in the foreground (on Claude Code,
with `run_in_background: false`).

With more packs than run at once, say your progress line, such as `reviewing 9 bundles (3/9)`, in
the message that starts the next Analyst, and close that turn with nothing more; when all are in,
tell the person one line. Never end a turn only to say the review still runs.

Each answer reaches the road once its route accepts it. Then send the answer's `run`
(`alphalattice road run --road-id <road> --road-checkpoint <n>`), which answers at the next
checkpoint. A run sent while the road still waits on your own step answers `road.caller_step_owed`
with only that step: each `answer_<n>` still missing sends that folder's finished answer into the
road.

On `STILL_RUNNING`, follow the offered road run.

## What a refusal carries

A refusal carries a `failure_code`. `strategy-book review` also shows the Evidence owner's specific
`status` and any offered next step. `road run` reports `REFUSED` with the owner's answer in
`checkpoint`. When `road.answers_need_correction` names items in `checkpoint.corrections`, send
them back to the same specialist, then use the run request.

With `outcome` `REFUSED_AT_START` nothing was published: the update the road was handed can never
start (`failure_code`); send `next_requests.replan`, its only request. With `REFUSED`, send
`next_requests.review`.
