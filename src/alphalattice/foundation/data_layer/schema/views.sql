-- The reading surface, defined in DuckDB when the Host starts. Nothing here is stored: every view and macro is
-- computed on read from the log (attached read-only) and the lake. The Host's session runs SET TimeZone = 'UTC';
-- times are TIMESTAMPTZ and a cutoff is integer microseconds, so no local offset moves a cutoff.
--   ATTACH '<data root>/machine/log.sqlite' AS log (TYPE SQLITE, READ_ONLY);

-- ===== Point-in-time reads of the world =====
-- What we knew at `cutoff_us`: among the versions known by then, the one no later version had replaced by then, unless
-- it withdraws the fact. A version is replaced when world.superseded says so, which the Host writes with the replacing
-- row, so no read ranks every version. Every world table gets this macro; a selection's cutoff_us is the argument.
-- world.superseded names a table by its lineage's id. The connection binds world_table_id from the log's name
-- table once, so DuckDB can filter the table before the anti-join. It is an ANTI JOIN, not a correlated NOT EXISTS: a reader's
-- filter on the macro (a listing) then reaches the table scan, which skips the row groups it excludes.
-- A decision at session t reads knowledge no later than the lesser of its selection's cutoff and t's decision time.
CREATE MACRO market_asof(cutoff_us) AS TABLE
SELECT r.* FROM lake.world.market r
WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('market') AND s.version_id = r.version_id AND s.superseded_asof <= make_timestamptz(cutoff_us));

CREATE MACRO sector_asof(cutoff_us) AS TABLE
SELECT r.* FROM lake.world.sector r
WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('sector') AND s.version_id = r.version_id AND s.superseded_asof <= make_timestamptz(cutoff_us));

CREATE MACRO raw_bar_asof(cutoff_us) AS TABLE
SELECT r.* FROM lake.world.raw_bar r
ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('raw_bar')
           AND superseded_asof <= make_timestamptz(cutoff_us)) s ON s.version_id = r.version_id
WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted;

CREATE MACRO corporate_action_asof(cutoff_us) AS TABLE
SELECT r.* FROM lake.world.corporate_action r
ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('corporate_action')
           AND superseded_asof <= make_timestamptz(cutoff_us)) s ON s.version_id = r.version_id
WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted;

CREATE MACRO provider_symbol_asof(cutoff_us) AS TABLE
SELECT r.* FROM lake.world.provider_symbol r
ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('provider_symbol')
           AND superseded_asof <= make_timestamptz(cutoff_us)) s ON s.version_id = r.version_id
WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted;

CREATE MACRO universe_member_asof(cutoff_us) AS TABLE
SELECT r.* FROM lake.world.universe_member r
ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('universe_member')
           AND superseded_asof <= make_timestamptz(cutoff_us)) s ON s.version_id = r.version_id
WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted;

CREATE MACRO evidence_doc_asof(cutoff_us) AS TABLE
SELECT r.* FROM lake.world.evidence_doc r
ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('evidence_doc')
           AND superseded_asof <= make_timestamptz(cutoff_us)) s ON s.version_id = r.version_id
WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted;

-- Every version with the moment the next one replaced it (world.superseded), for a walk-forward read over many decision times in one
-- pass: version v is what decision time t saw when known_asof <= t < visible_to (or visible_to is null), with t never
-- past the selection's cutoff and a retracted v showing nothing. A price adjustment as of t applies only actions with
-- effective_date <= t.
CREATE VIEW raw_bar_versions AS
SELECT r.*, s.superseded_asof AS visible_to FROM lake.world.raw_bar r
LEFT JOIN lake.world.superseded s ON s.table_id = world_table_id('raw_bar') AND s.version_id = r.version_id
WHERE s.superseded_asof IS DISTINCT FROM TIMESTAMPTZ '-infinity';

CREATE VIEW universe_member_versions AS
SELECT r.*, s.superseded_asof AS visible_to FROM lake.world.universe_member r
LEFT JOIN lake.world.superseded s ON s.table_id = world_table_id('universe_member') AND s.version_id = r.version_id;

CREATE VIEW corporate_action_versions AS
SELECT r.*, s.superseded_asof AS visible_to FROM lake.world.corporate_action r
LEFT JOIN lake.world.superseded s ON s.table_id = world_table_id('corporate_action') AND s.version_id = r.version_id
WHERE s.superseded_asof IS DISTINCT FROM TIMESTAMPTZ '-infinity';

-- What we know now.
CREATE VIEW raw_bar_latest AS
SELECT r.* FROM lake.world.raw_bar r
ANTI JOIN (SELECT version_id FROM lake.world.superseded
           WHERE table_id = world_table_id('raw_bar')) s
  ON s.version_id = r.version_id
WHERE NOT r.retracted;

-- ===== Steps =====
-- One row per finished step: a filter over the log, since a step is one event.
CREATE VIEW span AS
SELECT seq, span_id, trace_id, parent_span_id, type, node, workspace_id, actor_kind, actor_id, subject_kind, subject_id,
       make_timestamptz(started_us) AS started_at, make_timestamptz(occurred_us) AS ended_at,
       (occurred_us - started_us) / 1e6 AS seconds, phase AS outcome,
       CAST(json_extract_string(attrs, '$."gen_ai.usage.input_tokens"') AS BIGINT) AS tokens_in,
       CAST(json_extract_string(attrs, '$."gen_ai.usage.output_tokens"') AS BIGINT) AS tokens_out,
       CAST(json_extract_string(attrs, '$.cost_usd') AS DOUBLE) AS cost_usd,
       CAST(json_extract_string(attrs, '$.bytes_read') AS BIGINT) AS bytes_read,
       CAST(json_extract_string(attrs, '$.bytes_written') AS BIGINT) AS bytes_written
FROM log.event WHERE phase IN ('completed', 'failed', 'cancelled');

-- ===== Experience =====
-- Every measure of every artifact a trial made: its results at once, and its `outcome` artifacts, which record
-- what happened at a horizon after it. A trial has many artifacts; its measures are all of theirs. The log keeps
-- lineage ids; every view shows each one's current name.
CREATE VIEW trial_measure AS
SELECT a.trial_id, a.artifact_id, tl.name AS artifact_type, m.metric_id, ml.name AS metric, m.metric_version, m.dims,
       m.value, m.recorded_seq
FROM log.artifact a JOIN log.measure m ON m.artifact_id = a.artifact_id
JOIN log.definition_lineage tl ON tl.definition_id = a.type_id
JOIN log.definition_lineage ml ON ml.definition_id = m.metric_id
WHERE a.trial_id IS NOT NULL;

-- Conclusions, lessons and the person's word, each with its text; a lesson of a deleted workspace is read nowhere.
CREATE VIEW note_said AS
SELECT e.*, k.named, x.text
FROM log.event e
JOIN log.event_type_name k ON k.type = e.type AND k.named IN ('conclusion.drawn', 'lesson.recorded', 'feedback.given')
LEFT JOIN log.event_text x ON x.seq = e.seq
LEFT JOIN log.workspace w ON w.workspace_id = e.workspace_id
WHERE k.named <> 'lesson.recorded' OR w.status IS DISTINCT FROM 'deleted';

-- A goal's own notes remain visible before it has a trial. Optional attribution comes from the note itself.
CREATE VIEW goal_note AS
SELECT e.event_id AS note_id, e.workspace_id, e.subject_id AS goal_id, e.type, x.text,
       json_extract_string(e.attrs, '$.hypothesis_id') AS hypothesis_id,
       json_extract_string(e.attrs, '$.method') AS method,
       make_timestamptz(e.recorded_us) AS recorded_at
FROM log.event e LEFT JOIN log.event_text x ON x.seq = e.seq
JOIN log.event_type_name k ON k.type = e.type AND k.named IN ('conclusion.drawn', 'lesson.recorded')
LEFT JOIN log.workspace w ON w.workspace_id = e.workspace_id
WHERE e.subject_kind = 'goal' AND (k.named <> 'lesson.recorded' OR w.status IS DISTINCT FROM 'deleted');

-- The index of conclusions and lessons: every one the log holds, on a goal, a hypothesis, a Task or a trial, with the goal,
-- hypothesis and method it informs, so an agent finds them across workspaces by any of the three. A note on a trial
-- reaches them through the trial, one on a Task or a hypothesis its goal; a note's own attributes name a hypothesis or method
-- its subject does not. A forgotten note keeps its row, with no text.
CREATE VIEW note_index AS
SELECT e.event_id AS note_id, e.seq, k.named AS kind, e.subject_kind, e.subject_id, e.workspace_id,
       coalesce(ts.goal_id, ks.goal_id, h.goal_id, CASE WHEN e.subject_kind = 'goal' THEN e.subject_id END) AS goal_id,
       coalesce(json_extract_string(e.attrs, '$.hypothesis_id'), t.hypothesis_id,
                CASE WHEN e.subject_kind = 'hypothesis' THEN e.subject_id END) AS hypothesis_id,
       coalesce(json_extract_string(e.attrs, '$.method'), rl.name) AS method,
       x.text, make_timestamptz(e.recorded_us) AS recorded_at
FROM log.event e
JOIN log.event_type_name k ON k.type = e.type AND k.named IN ('conclusion.drawn', 'lesson.recorded')
LEFT JOIN log.event_text x ON x.seq = e.seq
LEFT JOIN log.workspace w ON w.workspace_id = e.workspace_id
LEFT JOIN log.trial t ON e.subject_kind = 'trial' AND t.trial_id = e.subject_id
LEFT JOIN log.trial_scope ts ON ts.trial_id = t.trial_id
LEFT JOIN log.task_scope ks ON e.subject_kind = 'task' AND ks.task_id = e.subject_id
LEFT JOIN log.recipe r ON r.recipe_key = t.recipe_key
LEFT JOIN log.definition_lineage rl ON rl.definition_id = r.method_id
LEFT JOIN log.hypothesis h ON e.subject_kind = 'hypothesis' AND h.hypothesis_id = e.subject_id
WHERE k.named <> 'lesson.recorded' OR w.status IS DISTINCT FROM 'deleted';

-- One row per trial, as state, action, effect and new state: what an agent studies before it tries something.
-- It reads profiles and measures only, so it is whole whether or not any artifact body still exists.
CREATE VIEW experience AS
SELECT t.trial_id, t.task_id, reg.trace_id, ts.workspace_id,
       -- state
       ts.goal_id, t.hypothesis_id, json_extract_string(he.attrs, '$.statement_id') AS hypothesis_name,
       ht.text AS hypothesis_text, s.cutoff_us, make_timestamptz(s.cutoff_us) AS knowledge_cutoff,
       ul.name AS universe, s.universe_id, s.valid_from, s.valid_to,
       t.product_version, t.model, t.context, t.reads_legacy,
       -- action
       rl.name AS method, r.method_version, t.recipe_key, r.params, t.seeds,
       -- effect: at once and at each horizon
       t.state AS outcome, sp.seconds, a.artifact_id, a.meaning, a.body_state, m.measures,
       -- new state
       t.standing_after AS hypothesis_standing, h.standing AS hypothesis_standing_now, n.conclusions, n.lessons, n.adopted,
       d.trial_id IS NOT NULL AS deployed, hn.conclusions AS hypothesis_conclusions, hn.lessons AS hypothesis_lessons,
       gn.conclusions AS goal_conclusions, gn.lessons AS goal_lessons,
       -- its review: an ended trial with no note awaits one; its experience, the current one its review made
       CASE WHEN t.reviewed_seq IS NOT NULL THEN 'reviewed' WHEN t.ended_seq IS NOT NULL THEN 'awaiting' END AS review,
       t.experience_id,
       make_timestamptz(reg.recorded_us) AS registered_at
FROM log.trial t
JOIN log.trial_scope ts ON ts.trial_id = t.trial_id
JOIN log.selection s ON s.selection_id = t.selection_id
LEFT JOIN log.definition_lineage ul ON ul.definition_id = s.universe_id
JOIN log.recipe r ON r.recipe_key = t.recipe_key
JOIN log.definition_lineage rl ON rl.definition_id = r.method_id
JOIN log.event reg ON reg.seq = t.registered_seq
LEFT JOIN span sp ON sp.seq = t.ended_seq
LEFT JOIN log.artifact a ON a.artifact_id = t.result_artifact
LEFT JOIN (SELECT trial_id,
                  list({'artifact_type': artifact_type, 'metric': metric, 'version': metric_version, 'dims': dims, 'value': value}
                       ORDER BY artifact_type, metric, metric_version, dims) AS measures
           FROM trial_measure GROUP BY trial_id) m ON m.trial_id = t.trial_id
LEFT JOIN log.hypothesis h ON h.hypothesis_id = t.hypothesis_id
LEFT JOIN log.event he ON he.seq = h.stated_seq
LEFT JOIN log.event_text ht ON ht.seq = h.stated_seq
-- adopted is the person's newest word; deployed: a book followed one of the trial's artifacts, at activation or a rebalance
LEFT JOIN (SELECT e.subject_id AS trial_id,
                  list(e.text) FILTER (WHERE e.named = 'conclusion.drawn') AS conclusions,
                  list(e.text) FILTER (WHERE e.named = 'lesson.recorded') AS lessons,
                  arg_max(CAST(json_extract_string(e.attrs, '$.adopted') AS BOOLEAN), e.seq) FILTER (WHERE e.named = 'feedback.given') AS adopted
           FROM note_said e WHERE e.subject_kind = 'trial'
           GROUP BY e.subject_id) n ON n.trial_id = t.trial_id
LEFT JOIN (SELECT e.subject_id AS hypothesis_id,
                  list(e.text) FILTER (WHERE e.named = 'conclusion.drawn') AS conclusions,
                  list(e.text) FILTER (WHERE e.named = 'lesson.recorded') AS lessons
           FROM note_said e WHERE e.subject_kind = 'hypothesis'
           GROUP BY e.subject_id) hn ON hn.hypothesis_id = t.hypothesis_id
LEFT JOIN (SELECT e.subject_id AS goal_id,
                  list(e.text) FILTER (WHERE e.named = 'conclusion.drawn') AS conclusions,
                  list(e.text) FILTER (WHERE e.named = 'lesson.recorded') AS lessons
           FROM note_said e WHERE e.subject_kind = 'goal'
           GROUP BY e.subject_id) gn ON gn.goal_id = ts.goal_id
LEFT JOIN (SELECT DISTINCT a.trial_id FROM log.event e
           JOIN log.artifact a ON a.artifact_id = json_extract_string(e.attrs, '$.holding_artifact')
           JOIN log.event_type_name k ON k.type = e.type AND k.named IN ('book.activated', 'book.rebalanced')
           WHERE a.trial_id IS NOT NULL) d ON d.trial_id = t.trial_id;

-- Code is deterministic; the world is random. One approach's results are draws: this is their spread, so a new
-- result is read against it and a redo outside it stands out. One draw is one trial: its headline artifact alone.
CREATE VIEW approach_spread AS
SELECT t.recipe_key, any_value(rl.name) AS method, any_value(r.method_version) AS method_version,
       m.artifact_type, m.metric, m.metric_version, m.dims,
       count(m.value) AS n, avg(m.value) AS mean, stddev_samp(m.value) AS sd,
       min(m.value) AS lo, median(m.value) AS mid, max(m.value) AS hi
FROM log.trial t
JOIN log.recipe r ON r.recipe_key = t.recipe_key
JOIN log.definition_lineage rl ON rl.definition_id = r.method_id
JOIN trial_measure m ON m.trial_id = t.trial_id AND m.artifact_id = t.result_artifact
GROUP BY t.recipe_key, m.artifact_type, m.metric_id, m.metric, m.metric_version, m.dims;

-- How wide the search was, over every method: every trial counts, failed and cancelled ones included, and a trial
-- that evaluated many configurations counts each. The deflated Sharpe ratio and the probability of backtest
-- overfitting read `candidates`. By goal, and by selection for trials with no goal.
CREATE VIEW search_size AS
SELECT ts.workspace_id, ts.goal_id, count(*) AS trials, sum(t.candidates) AS candidates, count(DISTINCT r.method_id) AS methods,
       count(DISTINCT t.recipe_key) AS recipes, count(*) FILTER (WHERE t.state = 'completed') AS completed
FROM log.trial t JOIN log.trial_scope ts ON ts.trial_id = t.trial_id JOIN log.recipe r ON r.recipe_key = t.recipe_key
GROUP BY ts.workspace_id, ts.goal_id;

CREATE VIEW search_size_by_selection AS
SELECT ts.workspace_id, t.selection_id, count(*) AS trials, sum(t.candidates) AS candidates, count(DISTINCT r.method_id) AS methods,
       count(DISTINCT t.recipe_key) AS recipes, count(*) FILTER (WHERE t.state = 'completed') AS completed
FROM log.trial t JOIN log.trial_scope ts ON ts.trial_id = t.trial_id JOIN log.recipe r ON r.recipe_key = t.recipe_key
GROUP BY ts.workspace_id, t.selection_id;

-- A trial's place in its experiment's class: the ids a class is named by, at each width (the same recipe; the same
-- method version with other parameters; any version of the method), with the seqs its parts became known at, so a
-- read cut at a known time sees only what was known then. It spans goals, workspaces and agents.
CREATE VIEW class_member AS
SELECT t.trial_id, ts.workspace_id, ts.goal_id, reg.actor_kind, reg.actor_id,
       t.recipe_key, r.method_id, rl.name AS method, r.method_version, r.params,
       t.selection_id, s.universe_id, s.cutoff_us, s.valid_from, s.valid_to,
       (SELECT list(u.upstream_key ORDER BY u.position) FROM log.recipe_upstream u WHERE u.recipe_key = t.recipe_key)
         AS upstream_recipes,
       t.state, t.candidates, t.result_artifact, t.registered_seq, t.ended_seq
FROM log.trial t
JOIN log.trial_scope ts ON ts.trial_id = t.trial_id
JOIN log.selection s ON s.selection_id = t.selection_id
JOIN log.recipe r ON r.recipe_key = t.recipe_key
JOIN log.definition_lineage rl ON rl.definition_id = r.method_id
JOIN log.event reg ON reg.seq = t.registered_seq;

-- Comparing two artifacts is the Host's `compare` (project.py), which reads `measure` through SQLite by its primary
-- key, artifact first: through DuckDB's SQLite scan the filter is not pushed down and every measure is read.

-- ===== Scoreboards =====
CREATE VIEW decision_scorecard AS
SELECT p.prediction_id, p.trial_id, coalesce(p.workspace_id, ts.workspace_id) AS workspace_id, e.actor_kind,
       e.actor_id, make_timestamptz(e.recorded_us) AS registered_at, make_timestamptz(p.horizon_us) AS horizon,
       p.confidence, p.score, sl.name AS score_metric, p.score_metric_version
FROM log.prediction p JOIN log.event e ON e.seq = p.registered_seq
LEFT JOIN log.trial_scope ts ON ts.trial_id = p.trial_id
LEFT JOIN log.definition_lineage sl ON sl.definition_id = p.score_metric_id;

-- The scoreboards read the log's daily totals, never the whole history.
CREATE VIEW agent_daily AS
SELECT CAST(day AS DATE) AS day, actor_id,
       sum(n) FILTER (WHERE turn) AS turns,
       sum(tokens_in) AS tokens_in, sum(tokens_out) AS tokens_out, sum(cost_microusd) / 1e6 AS cost_usd,
       sum(n) FILTER (WHERE turn AND outcome = 'completed') AS completed,
       sum(n) FILTER (WHERE turn AND outcome = 'failed') AS failed
FROM (SELECT d.*, d.type_id IS NOT DISTINCT FROM (SELECT definition_id FROM log.definition_name
                 WHERE family = 'event_type' AND name = 'agent.turn') AS turn  -- the lineage, not its name now
      FROM log.daily_span d WHERE actor_kind = 'agent')
GROUP BY ALL;

CREATE VIEW node_io AS
SELECT CAST(day AS DATE) AS day, nl.name AS node, sum(n) AS calls,
       sum(bytes_read) AS bytes_read, sum(bytes_written) AS bytes_written, sum(micros) / 1e6 AS seconds
FROM log.daily_span d JOIN log.definition_lineage nl ON nl.definition_id = d.node_id
GROUP BY ALL;
