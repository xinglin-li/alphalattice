# Earlier research

## What the person said of research from now on

When the person says how research should go from now on, keep their own words at once and say so in
one line: `alphalattice direction keep --said "<sentence>"`. What is a direction and what is not is
in the research Skill's reference on goals.

A research goal's opening hands you those that stand under `directions`: follow each, or say at the
end why not. After them come the earlier works nearest its question under `earlier`, those the
person dropped first and then those that failed, so run no recall before it. They are earlier
conclusions: they say what to test or avoid, never that a try passes.

## Ask what earlier research found

When asked about earlier research, go directly to the history reads for recall, Goal briefs,
recorded trials or a read-only SQL comparison. For dated work run
`alphalattice experience recall --query "<sentence>"` with its cutoff as `--known-at` instead. For
dated research, use an ISO-8601 `--known-at` with its offset. For others:
`alphalattice experience brief --goal <goal-id>` for a Goal and `alphalattice experience list` for
trials and notes.

When recall's `vector_half` names its models not installed, its hits come from full text alone: run
its `pack.install` command only under the open Goal's model download delegation or the person's
consent, as its `before` says. Check recalled lessons against the cited results; a `STALE` hit
names each cited fact that no longer stands, so do not reuse its lesson as current.

## Record what a work taught

After a sealed answer or an ended Task or trial, record the verified hypothesis, method, conclusion
and lesson through the Host's history. Restricted bundle specialists hand their findings back
through their own routes. Use the maintenance Skill for the person's user layer.

After the first-use Goal seals and the maintainer gives you a verified lesson, the lead records it
in the Host's history before closing. Save the verified hypothesis, method, conclusion and lessons
with their evidence in the note file. Run `alphalattice --workspace "<workspace>" experience record
--reviews "goal:<goal-id>" --verdict "<verdict>" --file
"<workspace>/output/<session>/experience.json"` with the same installed command prefix. Use the
sealed Goal's ID and the evidence's verdict (`success`, `failure` or `inconclusive`). Confirm the
Host answers `RECORDED`.
