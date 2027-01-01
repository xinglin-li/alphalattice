-- log.sqlite: the machine's one event log, and every table projected from it. Only the Host writes.
-- Shape tiers (plan 0.2.8): [1] strict core  [2] versioned definitions  [3] contract content  [4] opaque bodies.
-- Rule: `event` is the only truth. Every other table here is a projection the Host updates in the event's own
-- transaction, and dropping them and replaying the log rebuilds them ALL EQUAL. The Host's private
-- working state or caches and are not projections: the working-state sections below declare them.
-- Times are integer microseconds since the Unix epoch, UTC (`*_us`). Every `*_seq` is a position in event.seq.
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;  -- FULL for the commits that cannot be obtained again (an answer, a paid call, a download)
PRAGMA foreign_keys = ON;

-- ===== [1] The log =====
-- One row per fact, and one row per finished step: a step is recorded once, at its end, with its start time, as an
-- OpenTelemetry span is. A long step (a task, a trial) may also record `started` so that it is visible while running.
CREATE TABLE event (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,  -- global order, assigned in the transaction
  event_id TEXT NOT NULL UNIQUE,          -- UUIDv7; stable across export
  type TEXT NOT NULL,                     -- definition('event_type', type, type_version), enforced below
  type_version INTEGER NOT NULL,
  phase TEXT,                             -- NULL: a fact. started | completed | failed | cancelled: a step
  occurred_us INTEGER NOT NULL,           -- when it happened; for a finished step, when it ended
  started_us INTEGER,                     -- a finished step's start
  recorded_us INTEGER NOT NULL,           -- when the Host wrote it
  actor_kind TEXT NOT NULL,               -- person | agent | host | node
  actor_id TEXT NOT NULL,
  node TEXT NOT NULL,                     -- the module that emitted it
  workspace_id TEXT,                      -- NULL for a machine-wide event
  subject_kind TEXT,                      -- what it is about; a note's subject is the thing it is about
  subject_id TEXT,
  trace_id TEXT,                          -- W3C, 32 hex; NULL only on a legacy import
  span_id TEXT,                           -- a step's own span, or the span a fact happened in; 16 hex
  parent_span_id TEXT,
  cause_seq INTEGER REFERENCES event(seq),  -- the event that caused this one; it exists, so it precedes
  attrs TEXT NOT NULL DEFAULT '{}',       -- [3] contract content, checked by the Host against the type's schema
  text_digest TEXT,                       -- [4] blake3 of this event's text in event_text; binds it into the chain
  legacy INTEGER NOT NULL DEFAULT 0,      -- imported from 0.2.7; missing fields stay missing
  CHECK (phase IS NULL OR phase IN ('started', 'completed', 'failed', 'cancelled')),
  CHECK (phase IS NULL OR span_id IS NOT NULL),
  CHECK (phase IS NULL OR phase = 'started' OR started_us IS NOT NULL),
  CHECK (started_us IS NULL OR (phase IN ('completed', 'failed', 'cancelled') AND started_us <= occurred_us)),
  CHECK (actor_kind IN ('person', 'agent', 'host', 'node')),
  CHECK (trace_id IS NOT NULL OR legacy = 1),
  CHECK (trace_id IS NULL OR length(trace_id) = 32),
  CHECK (span_id IS NULL OR length(span_id) = 16),
  CHECK (json_valid(attrs) AND length(attrs) <= 4096),
  CHECK (legacy IN (0, 1))
) STRICT;
CREATE INDEX event_trace ON event(trace_id);
CREATE INDEX event_subject ON event(subject_kind, subject_id);
CREATE INDEX event_type_subject ON event(type, subject_id);
CREATE INDEX event_workspace ON event(workspace_id);
CREATE UNIQUE INDEX event_span_end ON event(span_id) WHERE phase IN ('completed', 'failed', 'cancelled');
CREATE UNIQUE INDEX event_span_start ON event(span_id) WHERE phase = 'started';
CREATE TRIGGER event_no_update BEFORE UPDATE ON event BEGIN SELECT RAISE(ABORT, 'event is append-only'); END;
CREATE TRIGGER event_no_delete BEFORE DELETE ON event BEGIN SELECT RAISE(ABORT, 'event is append-only'); END;
-- An event keeps the type name it was written under; a name is never reused in its family, so it names one lineage.
CREATE TRIGGER event_type_registered BEFORE INSERT ON event
WHEN NOT EXISTS (SELECT 1 FROM definition WHERE family = 'event_type' AND name = NEW.type AND version = NEW.type_version)
BEGIN SELECT RAISE(ABORT, 'event type and version are not registered'); END;

-- [4] An event's own text: a hypothesis, a conclusion, a decision's reasons, a lesson, a registered definition.
-- Kept forever and never parsed. A definition's text is the one text a projection reads, so it is never forgotten.
-- Forgetting any other record deletes its row here and writes `record.forgotten`; the event
-- and its digest stay, so the chain stays whole.
-- Attributes are permanent, so nothing private goes in them: the Host's secret scan refuses an event that carries one.
CREATE TABLE event_text (
  seq INTEGER PRIMARY KEY REFERENCES event(seq),
  text TEXT NOT NULL
) STRICT;
CREATE TRIGGER event_text_bound BEFORE INSERT ON event_text
WHEN (SELECT text_digest FROM event WHERE seq = NEW.seq) IS NULL
BEGIN SELECT RAISE(ABORT, 'the event names no text digest'); END;
CREATE TRIGGER event_text_no_update BEFORE UPDATE ON event_text BEGIN SELECT RAISE(ABORT, 'event text is never edited'); END;

-- The hash chain: head(n) = blake3(head(n-1) || canonical bytes of event n), folded in seq order by every commit
-- batch. It covers `event` alone, since every other row derives from events or is bound by a digest in one.
CREATE TABLE chain_head (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  seq INTEGER NOT NULL,            -- the last event folded in
  head TEXT NOT NULL,
  chain_version INTEGER NOT NULL   -- the canonical encoding's version
) STRICT;
-- Heads kept at their moment: monthly, and in every backup and export. A later rewrite of an earlier event
-- disagrees with every head recorded after it.
-- A redaction is the one sanctioned rewrite: a secret that still reached an event's attributes is removed, the chain
-- is folded again from there, and the head it replaced is kept here, so the rewrite stays visible.
CREATE TABLE chain_checkpoint (
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('month', 'backup', 'export', 'redaction')),
  head TEXT NOT NULL,
  at_us INTEGER NOT NULL,
  note TEXT,
  chain_version INTEGER NOT NULL,  -- the encoding the events up to seq were folded with; verify folds each segment by its own
  PRIMARY KEY (seq, kind)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER chain_checkpoint_no_update BEFORE UPDATE ON chain_checkpoint BEGIN SELECT RAISE(ABORT, 'a checkpoint is never edited'); END;
CREATE TRIGGER chain_checkpoint_no_delete BEFORE DELETE ON chain_checkpoint BEGIN SELECT RAISE(ABORT, 'a checkpoint is never deleted'); END;

-- ===== [2] Versioned definitions: one registry, one rule =====
-- Every definition that evolves lives here: event types, artifact types, metrics, methods, feature sets, sources,
-- tag vocabularies, knowledge-lag rules, nodes, providers, sector schemes, universes and world tables. A new family
-- needs no migration. A definition is a lineage with an id assigned once; its name is a column and may be renamed.
-- A version's content is never edited; only its status moves. A version moves only when values move. `spec` is the
-- family's contract content; the typed views below read it. No key holds a name (engineering.md, Keys never change).
CREATE TABLE definition_lineage (
  definition_id TEXT PRIMARY KEY,  -- Host-minted UUIDv7 at first registration. A retained old id stays opaque
  family TEXT NOT NULL,
  name TEXT NOT NULL,              -- its current name: agents and the person read this
  registered_seq INTEGER NOT NULL,
  named_seq INTEGER NOT NULL,      -- the event that gave it its current name
  UNIQUE (family, name)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER definition_lineage_frozen BEFORE UPDATE OF definition_id, family, registered_seq ON definition_lineage
BEGIN SELECT RAISE(ABORT, 'a lineage keeps its id and family'); END;
CREATE TRIGGER definition_lineage_no_delete BEFORE DELETE ON definition_lineage
BEGIN SELECT RAISE(ABORT, 'a lineage is kept forever'); END;
-- Every name a lineage has held, its renames. A name is never reused in its family, so an event written under an old
-- name continues to find its lineage id.
CREATE TABLE definition_name (
  family TEXT NOT NULL,
  name TEXT NOT NULL,
  definition_id TEXT NOT NULL REFERENCES definition_lineage(definition_id),
  named_seq INTEGER NOT NULL,
  PRIMARY KEY (family, name)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER definition_name_no_update BEFORE UPDATE ON definition_name BEGIN SELECT RAISE(ABORT, 'a held name is never moved'); END;
CREATE TRIGGER definition_name_no_delete BEFORE DELETE ON definition_name BEGIN SELECT RAISE(ABORT, 'a held name is kept forever'); END;
CREATE TABLE definition_version (
  definition_id TEXT NOT NULL REFERENCES definition_lineage(definition_id),
  version INTEGER NOT NULL CHECK (version >= 1),
  status TEXT NOT NULL CHECK (status IN ('experimental', 'standard', 'deprecated', 'superseded')),
  relation TEXT CHECK (relation IN ('equal', 'convertible', 'not_comparable')),  -- to the version before it
  conversion TEXT CHECK (conversion IS NULL OR json_valid(conversion)),  -- convertible: {"scale", "offset"}, new = scale * old + offset
  spec TEXT NOT NULL CHECK (json_valid(spec)),
  text TEXT NOT NULL,             -- the definition in words, for the person and agents
  code_ref TEXT,                  -- module:function that implements it
  golden TEXT CHECK (golden IS NULL OR json_valid(golden)),  -- a small case: code that moves it without a new version fails
  owner TEXT NOT NULL,            -- the node that owns it
  registered_seq INTEGER NOT NULL,
  status_seq INTEGER NOT NULL,    -- the event that set the current status
  status_reason TEXT,             -- superseded: the defect fixed
  PRIMARY KEY (definition_id, version),
  CHECK ((version = 1) = (relation IS NULL)),
  CHECK ((relation IS 'convertible') = (conversion IS NOT NULL))
) STRICT, WITHOUT ROWID;
CREATE TRIGGER definition_version_status_moves BEFORE UPDATE OF status ON definition_version
WHEN NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (VALUES
  ('experimental', 'standard'), ('experimental', 'deprecated'), ('experimental', 'superseded'),
  ('standard', 'deprecated'), ('standard', 'superseded'), ('deprecated', 'superseded'))
BEGIN SELECT RAISE(ABORT, 'status move refused: definition_version.status'); END;
CREATE TRIGGER definition_frozen BEFORE UPDATE OF definition_id, version, relation, conversion, spec, text, code_ref, golden, owner, registered_seq ON definition_version
BEGIN SELECT RAISE(ABORT, 'a definition version is never edited'); END;
CREATE TRIGGER definition_no_delete BEFORE DELETE ON definition_version BEGIN SELECT RAISE(ABORT, 'a definition is deprecated, never deleted'); END;
CREATE TRIGGER definition_versions_in_order BEFORE INSERT ON definition_version
WHEN NEW.version > 1 AND NOT EXISTS (SELECT 1 FROM definition_version WHERE definition_id = NEW.definition_id AND version = NEW.version - 1)
BEGIN SELECT RAISE(ABORT, 'a version follows the one before it'); END;
-- What a definition's spec names of another: a feature set's method, an artifact type's measures. Rows, so a check
-- guards them; the spec keeps the names as written. ref_version NULL: the lineage, at any version.
CREATE TABLE definition_ref (
  definition_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  role TEXT NOT NULL,             -- the spec field that names it
  ref_id TEXT NOT NULL REFERENCES definition_lineage(definition_id),
  ref_version INTEGER,
  PRIMARY KEY (definition_id, version, role, ref_id),
  FOREIGN KEY (definition_id, version) REFERENCES definition_version(definition_id, version)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER definition_ref_registered BEFORE INSERT ON definition_ref
WHEN NEW.ref_version IS NOT NULL AND NOT EXISTS (SELECT 1 FROM definition_version WHERE definition_id = NEW.ref_id AND version = NEW.ref_version)
BEGIN SELECT RAISE(ABORT, 'a definition names a version that is not registered'); END;
-- Every version under every name its lineage has held: an event's written name, an old name in code, and the
-- current name all find it. `current_name` is the one to show.
CREATE VIEW definition AS
SELECT n.family, n.name, v.version, v.status, v.relation, v.conversion, v.spec, v.text, v.code_ref, v.golden, v.owner,
       v.registered_seq, v.status_seq, v.status_reason, v.definition_id, l.name AS current_name
FROM definition_name n JOIN definition_lineage l ON l.definition_id = n.definition_id
JOIN definition_version v ON v.definition_id = n.definition_id;

-- The version new work uses: the newest that is experimental or standard.
CREATE VIEW definition_current AS
SELECT d.* FROM definition d
WHERE d.name = d.current_name AND d.status IN ('experimental', 'standard')
  AND d.version = (SELECT max(x.version) FROM definition_version x
                   WHERE x.definition_id = d.definition_id AND x.status IN ('experimental', 'standard'));
-- The agent's manual of event types.
CREATE VIEW event_type AS
SELECT definition_id AS type_id, name AS type, version, status, json_extract(spec, '$.work') AS work, json_extract(spec, '$.subject') AS subject_kind,
       json_extract(spec, '$.required') AS required, json_extract(spec, '$.text') AS text_use,
       json_extract(spec, '$.durable') AS durable, text AS description, owner
FROM definition_current WHERE family = 'event_type';
-- Every version of every metric, since a recorded value names its version.
CREATE VIEW metric AS
SELECT definition_id AS metric_id, name AS metric, version, status, relation, conversion, json_extract(spec, '$.unit') AS unit,
       json_extract(spec, '$.direction') AS direction, json_extract(spec, '$.params') AS params,
       text AS description, code_ref, golden
FROM definition WHERE family = 'metric' AND name = current_name;
CREATE VIEW artifact_type AS
SELECT definition_id AS type_id, name AS type, version, status, json_extract(spec, '$.storage') AS storage, json_extract(spec, '$.table') AS table_name,
       json_extract(spec, '$.measures') AS standard_measures, json_extract(spec, '$.keep') AS keep, text AS description
FROM definition_current WHERE family = 'artifact_type';
CREATE VIEW method AS
SELECT definition_id AS method_id, name AS method, version, status, relation, json_extract(spec, '$.materialize') AS materialize,
       json_extract(spec, '$.threshold_ms') AS threshold_ms, json_extract(spec, '$.output') AS output, text AS description, code_ref
FROM definition WHERE family = 'method' AND name = current_name;

-- Each status move the projector refused stays attributable to its immutable event.
CREATE TABLE status_refusal (
  seq INTEGER NOT NULL REFERENCES event(seq),
  name TEXT NOT NULL,
  PRIMARY KEY (seq, name)
) STRICT, WITHOUT ROWID;

-- ===== [1] Work =====
-- A workspace is a tag; its folder holds only workspace.json.
CREATE TABLE workspace (
  status_seq INTEGER NOT NULL,
  workspace_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  folder TEXT,                 -- the last folder seen; the Host's alone, never shown to an agent
  status TEXT NOT NULL CHECK (status IN ('active', 'archived', 'missing', 'deleted')),
  created_seq INTEGER NOT NULL,
  opened_seq INTEGER
) STRICT, WITHOUT ROWID;
CREATE TRIGGER workspace_status_moves BEFORE UPDATE OF status ON workspace
WHEN NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (VALUES
  ('active', 'archived'), ('active', 'missing'), ('active', 'deleted'),
  ('archived', 'active'), ('archived', 'missing'), ('archived', 'deleted'),
  ('missing', 'active'), ('missing', 'archived'), ('missing', 'deleted'))
BEGIN SELECT RAISE(ABORT, 'status move refused: workspace.status'); END;

CREATE TABLE goal (
  goal_id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  title TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('open', 'done', 'dropped')),
  deadline_us INTEGER,
  set_seq INTEGER NOT NULL,
  closed_seq INTEGER,
  experience_id TEXT,  -- the experience its review wrote; NULL until one is
  CHECK ((state = 'open') = (closed_seq IS NULL))
) STRICT, WITHOUT ROWID;
CREATE TRIGGER goal_state_moves BEFORE UPDATE OF state ON goal
WHEN NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (VALUES
  ('open', 'done'), ('open', 'dropped'))
BEGIN SELECT RAISE(ABORT, 'status move refused: goal.state'); END;

-- One execution of a task is one trace. A task stores one parent, the nearest: its parent task, else its goal, else
-- (a task under neither) its workspace. Each lies in the task's workspace, which task_workspace reads. Task Control's
-- record of it (input_hash to submitted_by_json) is kept on the same row, in the registry's own model and clock (UTC
-- ISO text); its kind is type_id's lineage, never a name; workspace_task reads it with its workspace and kind's name.
CREATE TABLE task (
  state_seq INTEGER NOT NULL,
  lifecycle_seq INTEGER NOT NULL,
  task_id TEXT PRIMARY KEY,
  parent_task_id TEXT REFERENCES task(task_id),
  goal_id TEXT REFERENCES goal(goal_id),
  workspace_id TEXT REFERENCES workspace(workspace_id),
  experience_id TEXT,  -- the experience its review wrote; NULL until one is
  type_id TEXT NOT NULL REFERENCES definition_lineage(definition_id),  -- its work event type's lineage
  state TEXT NOT NULL CHECK (state IN ('requested', 'running', 'waiting', 'completed', 'failed', 'cancelled')),
  trace_id TEXT NOT NULL,
  product_version TEXT NOT NULL,  -- the code it started under; an upgrade decides by it
  attempts INTEGER NOT NULL DEFAULT 0,
  requested_seq INTEGER NOT NULL,
  started_seq INTEGER,
  ended_seq INTEGER,
  reviewed_seq INTEGER,  -- its first review's note, which closes it; NULL while it awaits review
  input_hash TEXT NOT NULL,
  plan_hash TEXT NOT NULL,
  lifecycle TEXT NOT NULL CHECK (lifecycle IN ('QUEUED', 'RUNNING', 'DEFERRED', 'REVIEW_PENDING', 'CANCEL_REQUESTED',
                                               'CANCELLED', 'SUCCEEDED', 'BLOCKED', 'RECOVERY_REQUIRED')),
  record_json TEXT CHECK (record_json IS NULL OR json_valid(record_json)),  -- set by its first save
  admitted_us INTEGER NOT NULL,  -- the registry's clock, as its record holds it
  updated_us INTEGER NOT NULL,
  admission_sequence INTEGER,  -- in its workspace; NULL for a record admitted before admissions were ordered
  submitted_by_json TEXT CHECK (submitted_by_json IS NULL OR json_valid(submitted_by_json)),
  CHECK ((parent_task_id IS NOT NULL) + (goal_id IS NOT NULL) + (workspace_id IS NOT NULL) = 1),
  CHECK (started_seq IS NULL OR started_seq > requested_seq),
  CHECK (ended_seq IS NULL OR ended_seq > requested_seq),
  CHECK ((state IN ('completed', 'failed', 'cancelled')) = (ended_seq IS NOT NULL)),
  CHECK (reviewed_seq IS NULL OR reviewed_seq > ended_seq)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER task_state_moves BEFORE UPDATE OF state ON task
WHEN NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (VALUES
  ('requested', 'running'), ('requested', 'failed'), ('requested', 'cancelled'),
  ('requested', 'waiting'), ('requested', 'completed'), ('running', 'waiting'),
  ('running', 'completed'), ('running', 'failed'), ('running', 'cancelled'),
  ('waiting', 'running'), ('waiting', 'failed'), ('waiting', 'cancelled'),
  ('waiting', 'completed'))
BEGIN SELECT RAISE(ABORT, 'status move refused: task.state'); END;
CREATE INDEX task_open ON task(state) WHERE state IN ('requested', 'running', 'waiting');
CREATE INDEX task_parent ON task(parent_task_id) WHERE parent_task_id IS NOT NULL;
CREATE INDEX task_goal ON task(goal_id) WHERE goal_id IS NOT NULL;
CREATE INDEX task_lifecycle ON task(lifecycle, admission_sequence);

CREATE INDEX task_admission ON task(admission_sequence) WHERE admission_sequence IS NOT NULL;

-- Every task's workspace: the one its request was made in. The projection refuses a parent task or goal of another
-- workspace, so this join and the task's upward chain agree; the join reads one event by its key.
CREATE VIEW task_workspace AS
SELECT t.task_id, e.workspace_id FROM task t JOIN event e ON e.seq = t.requested_seq;

-- Every task's goal: its own, else its parent task's, up the chain; NULL for a task under none. A reader's walk, never
-- an append's: the projection checks a parent through task_workspace's one-event join.
CREATE VIEW task_scope AS
WITH RECURSIVE up(task_id, parent_task_id, goal_id) AS (
  SELECT task_id, parent_task_id, goal_id FROM task
  UNION ALL
  SELECT up.task_id, p.parent_task_id, p.goal_id FROM up JOIN task p ON p.task_id = up.parent_task_id
)
SELECT task_id, goal_id FROM up WHERE parent_task_id IS NULL;

-- A Task's lifecycle moves only as Task Control moves it; SUCCEEDED and CANCELLED are final.
CREATE TRIGGER task_lifecycle_moves BEFORE UPDATE OF lifecycle ON task
WHEN NEW.lifecycle <> OLD.lifecycle AND (OLD.lifecycle, NEW.lifecycle) NOT IN (VALUES
  ('QUEUED', 'RUNNING'), ('QUEUED', 'CANCELLED'), ('QUEUED', 'BLOCKED'), ('QUEUED', 'RECOVERY_REQUIRED'),
  ('RUNNING', 'SUCCEEDED'), ('RUNNING', 'DEFERRED'), ('RUNNING', 'BLOCKED'), ('RUNNING', 'REVIEW_PENDING'),
  ('RUNNING', 'CANCEL_REQUESTED'), ('RUNNING', 'CANCELLED'), ('RUNNING', 'RECOVERY_REQUIRED'),
  ('DEFERRED', 'SUCCEEDED'), ('DEFERRED', 'BLOCKED'), ('DEFERRED', 'CANCEL_REQUESTED'), ('DEFERRED', 'CANCELLED'),
  ('DEFERRED', 'RECOVERY_REQUIRED'),
  ('REVIEW_PENDING', 'SUCCEEDED'), ('REVIEW_PENDING', 'DEFERRED'), ('REVIEW_PENDING', 'BLOCKED'),
  ('REVIEW_PENDING', 'CANCEL_REQUESTED'), ('REVIEW_PENDING', 'CANCELLED'), ('REVIEW_PENDING', 'RECOVERY_REQUIRED'),
  ('CANCEL_REQUESTED', 'SUCCEEDED'), ('CANCEL_REQUESTED', 'DEFERRED'), ('CANCEL_REQUESTED', 'BLOCKED'),
  ('CANCEL_REQUESTED', 'CANCELLED'), ('CANCEL_REQUESTED', 'RECOVERY_REQUIRED'),
  ('RECOVERY_REQUIRED', 'RUNNING'), ('RECOVERY_REQUIRED', 'SUCCEEDED'), ('RECOVERY_REQUIRED', 'DEFERRED'),
  ('RECOVERY_REQUIRED', 'BLOCKED'), ('RECOVERY_REQUIRED', 'CANCEL_REQUESTED'), ('RECOVERY_REQUIRED', 'CANCELLED'),
  ('BLOCKED', 'CANCELLED'), ('BLOCKED', 'RECOVERY_REQUIRED'))
BEGIN SELECT RAISE(ABORT, 'status move refused: task.lifecycle'); END;

-- An admission's place is unique in its workspace.
CREATE TRIGGER task_admission_order BEFORE INSERT ON task WHEN NEW.admission_sequence IS NOT NULL
BEGIN
  SELECT RAISE(ABORT, 'UNIQUE constraint failed: task admission_sequence in its workspace')
  WHERE EXISTS (
    SELECT 1 FROM task t JOIN event e ON e.seq = t.requested_seq JOIN event n ON n.seq = NEW.requested_seq
    WHERE t.admission_sequence = NEW.admission_sequence AND e.workspace_id = n.workspace_id
  );
END;

-- A recovery point: a row exists once a slow step, or one with an outside effect, has completed. A restart skips it.
CREATE TABLE task_step (
  task_id TEXT NOT NULL REFERENCES task(task_id),
  step TEXT NOT NULL,
  output TEXT CHECK (output IS NULL OR json_valid(output)),  -- small, or an artifact id
  completed_seq INTEGER NOT NULL,
  PRIMARY KEY (task_id, step)
) STRICT, WITHOUT ROWID;

-- A durable wait for an event (an approval, an answer) or a time (a prediction's horizon). It holds no process.
CREATE TABLE wait (
  wait_id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES task(task_id),
  kind TEXT NOT NULL CHECK (kind IN ('event', 'time')),
  event_type_id TEXT REFERENCES definition_lineage(definition_id),  -- the awaited event type's lineage
  match_attrs TEXT CHECK (match_attrs IS NULL OR json_valid(match_attrs)),
  fires_us INTEGER,
  purpose TEXT NOT NULL,
  started_seq INTEGER NOT NULL,
  resolved_seq INTEGER,
  resolved_by_seq INTEGER,
  CHECK ((kind = 'event' AND event_type_id IS NOT NULL) OR (kind = 'time' AND fires_us IS NOT NULL))
) STRICT, WITHOUT ROWID;
CREATE INDEX wait_open ON wait(kind, fires_us) WHERE resolved_seq IS NULL;
CREATE INDEX wait_heartbeat ON wait(
  json_extract(match_attrs, '$.source'), json_extract(match_attrs, '$.signal.execution_id'), started_seq
) WHERE purpose = 'task.heartbeat';

-- Task Control's records (task_control.registry). A Task's record and its version are on task; every other record is
-- the event that carries it, sealed as that event's text, and each view below reads it there: a work item's saves, an
-- execution's start, a note, a command's acceptance and resolution. A verified stage is the Task's step in task_step,
-- whose event carries its receipt. The registry's clock stays its own: each view reads it from the event's attrs, as
-- the registry wrote it (UTC ISO text, or a 0.2.7 store's naive UTC), in integer microseconds.
CREATE VIEW workspace_task AS
SELECT t.task_id, w.workspace_id, k.name AS task_kind, t.input_hash, t.plan_hash, t.lifecycle, t.record_json,
       t.admitted_us, t.updated_us, t.admission_sequence, t.submitted_by_json
FROM task t JOIN task_workspace w USING (task_id) JOIN definition_lineage k ON k.definition_id = t.type_id;

-- A work item: its first save names its place; its latest save is its state.
CREATE VIEW workspace_task_work_item AS
SELECT f.subject_id AS task_id, json_extract(f.attrs, '$.stage_id') AS stage_id, json_extract(f.attrs, '$.ordinal') AS ordinal,
       json_extract(l.attrs, '$.lifecycle') AS lifecycle, x.text AS state_json, (unixepoch(substr(json_extract(l.attrs, '$.updated_at'), 1, 19)) * 1000000 + CAST(substr(json_extract(l.attrs, '$.updated_at'), 21, 6) AS INTEGER)) AS updated_us
FROM event f
JOIN event l ON l.seq = (
  SELECT max(m.seq) FROM event m
  WHERE m.type = 'work_item.saved' AND m.subject_id = f.subject_id AND json_extract(m.attrs, '$.stage_id') = json_extract(f.attrs, '$.stage_id')
)
JOIN event_text x ON x.seq = l.seq
WHERE f.type = 'work_item.saved' AND json_extract(f.attrs, '$.ordinal') IS NOT NULL;

CREATE VIEW workspace_task_execution AS
SELECT json_extract(e.attrs, '$.execution_id') AS execution_id, e.subject_id AS task_id, json_extract(e.attrs, '$.graph_thread_id') AS graph_thread_id,
       json_extract(e.attrs, '$.worker_instance_id') AS worker_instance_id, json_extract(e.attrs, '$.compatibility_hash') AS compatibility_hash,
       x.text AS execution_json, (unixepoch(substr(json_extract(e.attrs, '$.started_at'), 1, 19)) * 1000000 + CAST(substr(json_extract(e.attrs, '$.started_at'), 21, 6) AS INTEGER)) AS started_us
FROM event e JOIN event_text x ON x.seq = e.seq WHERE e.type = 'execution.started';
-- An execution's id and its graph thread are unique, as a note's place in its Task and a command's hash are.
CREATE UNIQUE INDEX event_execution ON event(json_extract(attrs, '$.execution_id')) WHERE type = 'execution.started';
CREATE UNIQUE INDEX event_execution_thread ON event(json_extract(attrs, '$.graph_thread_id'))
WHERE type = 'execution.started';

CREATE VIEW workspace_task_event AS
SELECT json_extract(e.attrs, '$.event_id') AS event_id, e.subject_id AS task_id, json_extract(e.attrs, '$.execution_id') AS execution_id,
       json_extract(e.attrs, '$.sequence') AS sequence, json_extract(e.attrs, '$.kind') AS kind, x.text AS details_json,
       (unixepoch(substr(json_extract(e.attrs, '$.recorded_at'), 1, 19)) * 1000000 + CAST(substr(json_extract(e.attrs, '$.recorded_at'), 21, 6) AS INTEGER)) AS recorded_us
FROM event e JOIN event_text x ON x.seq = e.seq WHERE e.type = 'task.noted';
CREATE UNIQUE INDEX event_task_note ON event(json_extract(attrs, '$.event_id')) WHERE type = 'task.noted';
CREATE UNIQUE INDEX event_task_note_place ON event(subject_id, json_extract(attrs, '$.sequence'))
WHERE type = 'task.noted';

CREATE VIEW workspace_task_command AS
SELECT json_extract(a.attrs, '$.command_id') AS command_id, a.subject_id AS task_id, json_extract(a.attrs, '$.command_hash') AS command_hash,
       x.text AS command_json, (unixepoch(substr(json_extract(a.attrs, '$.accepted_at'), 1, 19)) * 1000000 + CAST(substr(json_extract(a.attrs, '$.accepted_at'), 21, 6) AS INTEGER)) AS accepted_us, (unixepoch(substr(json_extract(r.attrs, '$.resolved_at'), 1, 19)) * 1000000 + CAST(substr(json_extract(r.attrs, '$.resolved_at'), 21, 6) AS INTEGER)) AS resolved_us,
       json_extract(r.attrs, '$.resolution') AS resolution
FROM event a JOIN event_text x ON x.seq = a.seq
LEFT JOIN event r ON r.type = 'command.resolved' AND r.subject_id = a.subject_id
  AND json_extract(r.attrs, '$.command_id') = json_extract(a.attrs, '$.command_id')
WHERE a.type = 'command.accepted';
CREATE UNIQUE INDEX event_command ON event(json_extract(attrs, '$.command_id'), type)
WHERE type IN ('command.accepted', 'command.resolved');
CREATE UNIQUE INDEX event_command_hash ON event(json_extract(attrs, '$.command_hash'))
WHERE type = 'command.accepted';

-- A verified stage's receipt: the event its step was completed by. Its hash is a sealed column beside its id.
CREATE VIEW workspace_task_stage_receipt AS
SELECT json_extract(e.attrs, '$.receipt_hash') AS receipt_hash, json_extract(x.text, '$.receipt_id') AS receipt_id, s.task_id,
       json_extract(e.attrs, '$.execution_id') AS execution_id, s.step AS stage_id, x.text AS receipt_json,
       (unixepoch(substr(json_extract(e.attrs, '$.observed_at'), 1, 19)) * 1000000 + CAST(substr(json_extract(e.attrs, '$.observed_at'), 21, 6) AS INTEGER)) AS observed_us
FROM task_step s JOIN event e ON e.seq = s.completed_seq AND e.type = 'stage.verified' JOIN event_text x ON x.seq = e.seq;

-- ===== [1] Research: state, action, effect, new state =====
-- The action's definition. Its key holds the method's lineage, its version, the parameters and the upstream recipes,
-- and nothing else: no name, no code build and no seed, so one approach keeps one key across releases, trials and
-- renames. The key finds a recipe already defined; the row is named by its id.
CREATE TABLE recipe (
  recipe_id TEXT PRIMARY KEY,       -- UUIDv7, minted at its first definition
  recipe_key TEXT NOT NULL UNIQUE,  -- blake3 over project.recipe_key's versioned typed encoding, never JSON text
  method_id TEXT NOT NULL,
  method_version INTEGER NOT NULL,
  params TEXT NOT NULL CHECK (json_valid(params)),
  defined_seq INTEGER NOT NULL,
  FOREIGN KEY (method_id, method_version) REFERENCES definition_version(definition_id, version)
) STRICT, WITHOUT ROWID;
CREATE INDEX recipe_method ON recipe(method_id, method_version);
CREATE TRIGGER recipe_no_update BEFORE UPDATE ON recipe BEGIN SELECT RAISE(ABORT, 'a recipe is never edited'); END;
-- The recipes one reads, in the order its key hashes them; each is registered before the recipe that reads it.
CREATE TABLE recipe_upstream (
  recipe_key TEXT NOT NULL REFERENCES recipe(recipe_key),
  position INTEGER NOT NULL CHECK (position >= 0),
  upstream_key TEXT NOT NULL REFERENCES recipe(recipe_key),
  PRIMARY KEY (recipe_key, position),
  UNIQUE (recipe_key, upstream_key)
) STRICT, WITHOUT ROWID;

-- What a piece of research was allowed to see. The knowledge cutoff is what makes it point-in-time; no snapshot is pinned.
-- Named by a UUIDv7 minted when it is made. A workspace makes one selection of one window: an equal window, compared
-- column by column, is the selection it already has.
CREATE TABLE selection (
  selection_id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  cutoff_us INTEGER NOT NULL,   -- nothing known after this moment is read
  universe_id TEXT REFERENCES definition_lineage(definition_id),  -- the universe's lineage, never its name
  valid_from TEXT,              -- the span of market dates read, ISO dates
  valid_to TEXT,
  spec TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(spec)),  -- [3] the rest: sources preferred, filters; canonical
  made_seq INTEGER NOT NULL
) STRICT, WITHOUT ROWID;
CREATE UNIQUE INDEX selection_window ON selection(
  workspace_id, cutoff_us, ifnull(universe_id, ''), ifnull(valid_from, ''), ifnull(valid_to, ''), spec
);
CREATE TRIGGER selection_no_update BEFORE UPDATE ON selection BEGIN SELECT RAISE(ABORT, 'a selection is never edited'); END;

CREATE TABLE hypothesis (  -- one parent: its goal, else (a goal the log holds in no workspace of its) its workspace
  hypothesis_id TEXT PRIMARY KEY,
  goal_id TEXT REFERENCES goal(goal_id),
  workspace_id TEXT REFERENCES workspace(workspace_id),
  standing TEXT NOT NULL CHECK (standing IN ('open', 'supported', 'refuted', 'inconclusive', 'dropped')),
  stated_seq INTEGER NOT NULL,   -- its statement is that event's text
  standing_seq INTEGER NOT NULL,
  CHECK ((goal_id IS NOT NULL) + (workspace_id IS NOT NULL) = 1)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER hypothesis_standing_moves BEFORE UPDATE OF standing ON hypothesis
WHEN NEW.standing <> OLD.standing AND (OLD.standing, NEW.standing) NOT IN (VALUES
  ('open', 'supported'), ('open', 'refuted'), ('open', 'inconclusive'),
  ('open', 'dropped'), ('supported', 'open'), ('supported', 'refuted'),
  ('supported', 'inconclusive'), ('supported', 'dropped'), ('refuted', 'open'),
  ('refuted', 'supported'), ('refuted', 'inconclusive'), ('refuted', 'dropped'),
  ('inconclusive', 'open'), ('inconclusive', 'supported'), ('inconclusive', 'refuted'),
  ('inconclusive', 'dropped'))
BEGIN SELECT RAISE(ABORT, 'status move refused: hypothesis.standing'); END;
CREATE VIEW hypothesis_scope AS  -- its workspace: the one it was stated in, its goal's
SELECT h.hypothesis_id, e.workspace_id, h.goal_id FROM hypothesis h JOIN event e ON e.seq = h.stated_seq;

-- One trial is one state transition. State: the goal, the hypothesis, the selection, the context. Action: the
-- recipe and seeds. Effect: its result artifact's measures. New state: the hypothesis's standing, the notes on it.
-- Registered before it runs, and counted whether it completes, fails or is cancelled. It stores neither workspace nor
-- goal: its selection holds its workspace, and its task and hypothesis, refused unless they lie in that workspace,
-- reach its goal. trial_scope joins them.
CREATE TABLE trial (
  state_seq INTEGER NOT NULL,
  trial_id TEXT PRIMARY KEY,
  task_id TEXT REFERENCES task(task_id),
  experience_id TEXT,           -- the experience its review wrote; NULL until one is
  hypothesis_id TEXT REFERENCES hypothesis(hypothesis_id),
  selection_id TEXT NOT NULL REFERENCES selection(selection_id),
  recipe_key TEXT NOT NULL REFERENCES recipe(recipe_key),
  seeds TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(seeds)),
  product_version TEXT NOT NULL,
  model TEXT,                   -- the agent's model, when an agent ran it
  context TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(context) AND length(context) <= 2048),  -- [3] conclusions in hand, a few market-condition measures
  state TEXT NOT NULL CHECK (state IN ('registered', 'running', 'completed', 'failed', 'cancelled')),
  result_artifact TEXT,         -- its headline artifact, its own, named by its completion; the spread reads this one alone
  standing_after TEXT CHECK (standing_after IS NULL OR standing_after IN ('open', 'supported', 'refuted', 'inconclusive', 'dropped')),
                                -- the hypothesis's standing this trial left, never moved by a later trial
  reads_legacy INTEGER NOT NULL DEFAULT 0 CHECK (reads_legacy IN (0, 1)),  -- it read rows whose known time is derived
  kept INTEGER NOT NULL DEFAULT 0 CHECK (kept IN (0, 1)),                  -- the person keeps its artifacts
  candidates INTEGER NOT NULL DEFAULT 1 CHECK (candidates >= 1),  -- configurations evaluated inside it; the search size sums them
  registered_seq INTEGER NOT NULL,
  ended_seq INTEGER,
  reviewed_seq INTEGER,         -- its first review's note, which closes it; an ended trial without one awaits review
  CHECK (ended_seq IS NULL OR ended_seq > registered_seq),
  CHECK (reviewed_seq IS NULL OR reviewed_seq > ended_seq)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER trial_state_moves BEFORE UPDATE OF state ON trial
WHEN NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (VALUES
  ('registered', 'running'), ('registered', 'failed'), ('registered', 'cancelled'),
  ('running', 'completed'), ('running', 'failed'), ('running', 'cancelled'))
BEGIN SELECT RAISE(ABORT, 'status move refused: trial.state'); END;
CREATE INDEX trial_recipe ON trial(recipe_key);
CREATE INDEX trial_task ON trial(task_id) WHERE task_id IS NOT NULL;
CREATE INDEX trial_hypothesis ON trial(hypothesis_id);
CREATE VIEW trial_scope AS  -- its workspace: its selection's; its goal: its hypothesis's, else its task's
SELECT t.trial_id, s.workspace_id, coalesce(h.goal_id, g.goal_id) AS goal_id
FROM trial t JOIN selection s ON s.selection_id = t.selection_id LEFT JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id
LEFT JOIN task_scope g ON g.task_id = t.task_id;

-- Registered first, scored at its horizon. Its one parent is its trial, else its workspace.
CREATE TABLE prediction (
  prediction_id TEXT PRIMARY KEY,
  workspace_id TEXT REFERENCES workspace(workspace_id),
  trial_id TEXT REFERENCES trial(trial_id),
  target TEXT NOT NULL CHECK (json_valid(target)),  -- [3] what is predicted and how it is judged
  horizon_us INTEGER NOT NULL,
  confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  registered_seq INTEGER NOT NULL,  -- its statement is that event's text
  outcome_seq INTEGER,
  score REAL,
  score_metric_id TEXT,
  score_metric_version INTEGER,
  CHECK ((trial_id IS NULL) <> (workspace_id IS NULL)),
  CHECK (outcome_seq IS NULL OR outcome_seq > registered_seq),
  CHECK ((score IS NULL) = (score_metric_id IS NULL) AND (score IS NULL) = (score_metric_version IS NULL)),
  FOREIGN KEY (score_metric_id, score_metric_version) REFERENCES definition_version(definition_id, version)
) STRICT, WITHOUT ROWID;
CREATE INDEX prediction_due ON prediction(horizon_us) WHERE outcome_seq IS NULL;

-- Every name an event type's lineage held, beside each name it held: a view names the types it reads as the code
-- names them, and reads every event of their lineages, under whichever name each was written.
CREATE VIEW event_type_name AS
SELECT f.name AS named, n.name AS type FROM definition_name f
JOIN definition_name n ON n.definition_id = f.definition_id AND n.family = f.family
WHERE f.family = 'event_type';
-- Facts made once and never changed are views over the log, served by event_type_subject.
CREATE VIEW decision AS
SELECT e.subject_id AS decision_id, e.workspace_id, json_extract(e.attrs, '$.kind') AS kind,
       json_extract(e.attrs, '$.chosen') AS chosen, json_extract(e.attrs, '$.alternatives') AS alternatives,
       t.text AS reasons, e.actor_kind, e.actor_id, e.seq AS made_seq
FROM event e LEFT JOIN event_text t ON t.seq = e.seq WHERE e.type IN (SELECT type FROM event_type_name WHERE named IN ('decision.made'));
-- Conclusions, lessons, reviews and proposals: each is about its subject, and its body is its text.
CREATE VIEW research_note AS
SELECT e.seq, e.event_id AS note_id, e.type, e.subject_kind, e.subject_id, e.workspace_id, t.text,
       e.actor_kind, e.actor_id, e.occurred_us
FROM event e LEFT JOIN event_text t ON t.seq = e.seq
WHERE e.type IN (SELECT type FROM event_type_name WHERE named IN ('conclusion.drawn', 'lesson.recorded', 'review.completed', 'proposal.made'));
-- An experience: a review's note rendered with its metadata into one markdown body, under an experience_id the Host
-- mints once. Its parent is the task that made it (the reviewed task, or the reviewed trial's task); a goal's review
-- has none. The goal, task or trial reviewed points at its current experience (experience_id); a later experience of
-- that layer replaces it there, and this one keeps the moment it was replaced, never deleted.
CREATE TABLE experience_made (
  experience_id TEXT PRIMARY KEY,
  task_id TEXT REFERENCES task(task_id),
  made_seq INTEGER NOT NULL,
  replaced_seq INTEGER,  -- the experience.recorded that replaced it on its layer
  CHECK (replaced_seq IS NULL OR replaced_seq > made_seq)
) STRICT, WITHOUT ROWID;
CREATE INDEX experience_task ON experience_made(task_id) WHERE task_id IS NOT NULL;
-- Each rendering of an experience: version 1 at its making, the next for a new renderer. The body is the file
-- blobs/<hex> of its BLAKE3, kept forever; the note it renders is a review.completed.
CREATE TABLE experience_version (
  experience_id TEXT NOT NULL REFERENCES experience_made(experience_id),
  version INTEGER NOT NULL CHECK (version >= 1),
  note_seq INTEGER NOT NULL,
  body TEXT NOT NULL CHECK (body GLOB 'blake3:*'),
  size INTEGER NOT NULL CHECK (size >= 0),
  renderer_version INTEGER NOT NULL CHECK (renderer_version >= 1),
  recorded_seq INTEGER NOT NULL,
  PRIMARY KEY (experience_id, version)
) STRICT, WITHOUT ROWID;
-- A trial and an experience it names: one it read before it ran ('read'), or one that reviewed it ('reviewed': a
-- review task's experience names each trial its note reviewed). The experience's own layer stays its one parent.
CREATE TABLE trial_experience (
  trial_id TEXT NOT NULL REFERENCES trial(trial_id),
  experience_id TEXT NOT NULL REFERENCES experience_made(experience_id),
  role TEXT NOT NULL CHECK (role IN ('read', 'reviewed')),
  recorded_seq INTEGER NOT NULL,
  PRIMARY KEY (trial_id, experience_id, role)
) STRICT, WITHOUT ROWID;
CREATE INDEX trial_experience_by_experience ON trial_experience(experience_id);
-- The person's feedback: adopted or not, read from what they did, and an optional remark.
CREATE VIEW feedback AS
SELECT e.seq, e.subject_kind, e.subject_id, json_extract(e.attrs, '$.adopted') AS adopted, t.text AS remark, e.occurred_us
FROM event e LEFT JOIN event_text t ON t.seq = e.seq WHERE e.type IN (SELECT type FROM event_type_name WHERE named IN ('feedback.given'));
-- One admission of outside data. World rows carry its admission_id, minted before the write. `parts` lists each
-- partition it touched as {part, min_known_asof_us, max_known_asof_us}, the knowledge times of its rows there.
CREATE VIEW admission AS
SELECT subject_id AS admission_id, seq AS admission_seq, json_extract(attrs, '$.provider_id') AS provider_id,
       json_extract(attrs, '$.dataset') AS dataset, json_extract(attrs, '$.row_count') AS row_count,
       json_extract(attrs, '$.catalog_snapshot') AS catalog_snapshot, json_extract(attrs, '$.known_us') AS known_us,
       json_extract(attrs, '$.parts') AS parts  -- a cache's input digest reads these, never the data
FROM event WHERE type IN (SELECT type FROM event_type_name WHERE named = 'admission.committed');

-- ===== [1] Artifacts: the profile stays, the body may go =====
-- What an artifact is, what it means, and where its body is or was. The profile is kept forever; the body may be
-- collected, or never stored at all. Its measures are in `measure`.
CREATE TABLE artifact (
  artifact_id TEXT PRIMARY KEY,     -- UUIDv7, minted at its artifact.produced: two equal results are two artifacts
  identity_kind TEXT NOT NULL CHECK (identity_kind IN ('content', 'recipe')),  -- found by content_digest, or by recipe
  type_id TEXT NOT NULL,            -- the artifact type's lineage
  type_version INTEGER NOT NULL,
  meaning TEXT NOT NULL CHECK (length(meaning) BETWEEN 1 AND 1000),  -- the question it answers, in a sentence or two
  recipe_key TEXT REFERENCES recipe(recipe_key),
  selection_id TEXT REFERENCES selection(selection_id),
  trial_id TEXT REFERENCES trial(trial_id),
  shape TEXT CHECK (shape IS NULL OR json_valid(shape)),  -- a table's columns and types
  valid_from TEXT,                  -- the market dates it covers
  valid_to TEXT,
  row_count INTEGER,
  size_bytes INTEGER,
  content_digest TEXT,              -- of the bytes, where one is computed anyway; checked at export and by the scrub
  storage TEXT NOT NULL CHECK (storage IN ('none', 'inline', 'blob', 'table')),
  body_state TEXT NOT NULL CHECK (body_state IN ('never_stored', 'present', 'collected')),
  produced_seq INTEGER NOT NULL,
  collected_seq INTEGER,
  CHECK (identity_kind = 'content' OR recipe_key IS NOT NULL),
  CHECK (identity_kind = 'recipe' OR content_digest IS NOT NULL),
  CHECK ((storage = 'none') = (body_state = 'never_stored')),
  CHECK ((body_state = 'collected') = (collected_seq IS NOT NULL)),
  FOREIGN KEY (type_id, type_version) REFERENCES definition_version(definition_id, version)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER artifact_body_state_moves BEFORE UPDATE OF body_state ON artifact
WHEN NEW.body_state <> OLD.body_state AND (OLD.body_state, NEW.body_state) NOT IN (VALUES
  ('present', 'collected'))
BEGIN SELECT RAISE(ABORT, 'status move refused: artifact.body_state'); END;
CREATE INDEX artifact_recipe ON artifact(recipe_key);
CREATE INDEX artifact_trial ON artifact(trial_id);
CREATE INDEX artifact_content ON artifact(content_digest);  -- an array's profile by the digest a document cites (arrays.py)
CREATE TRIGGER artifact_no_delete BEFORE DELETE ON artifact BEGIN SELECT RAISE(ABORT, 'an artifact profile is kept forever'); END;

-- [4] A small body (at most 64 KiB). Larger ones are files under blobs/ or rows in results.*. It is opaque storage, not a
-- projection: the Host writes it in the same transaction as its `artifact.produced`, which refuses an inline artifact
-- without it; replay, backup and restore copy it as they copy blobs. Collection deletes the row.
CREATE TABLE artifact_body (
  artifact_id TEXT PRIMARY KEY REFERENCES artifact(artifact_id),
  body BLOB NOT NULL CHECK (length(body) <= 65536)
) STRICT;

-- Every measure of every artifact, one value per row. Recorded values never move: a changed definition is a new
-- metric version, and a new artifact records every version not superseded, deprecated ones included. Two artifacts
-- compare on the same (metric_id, metric_version, dims), or across versions joined by equal or convertible steps
-- (reading.compare), with neither body present. A renamed metric keeps every recorded value.
CREATE TABLE measure (
  artifact_id TEXT NOT NULL REFERENCES artifact(artifact_id),
  metric_id TEXT NOT NULL,
  metric_version INTEGER NOT NULL,
  dims TEXT NOT NULL CHECK (json_type(dims) = 'object'),  -- canonical JSON of a map of typed values, such as
                                                         -- '{"horizon":5}' (project.dims); '{}' for the whole artifact
  value REAL,                      -- NULL: computed, and undefined for this artifact
  recorded_seq INTEGER NOT NULL,
  PRIMARY KEY (artifact_id, metric_id, metric_version, dims),
  FOREIGN KEY (metric_id, metric_version) REFERENCES definition_version(definition_id, version)
) STRICT, WITHOUT ROWID;
CREATE INDEX measure_by_metric ON measure(metric_id, metric_version, dims, value);
CREATE TRIGGER measure_no_update BEFORE UPDATE ON measure BEGIN SELECT RAISE(ABORT, 'a recorded measure never moves'); END;
CREATE TRIGGER measure_no_delete BEFORE DELETE ON measure BEGIN SELECT RAISE(ABORT, 'a recorded measure is kept forever'); END;

-- What a step used and produced, by the ids it already held; an artifact's own producing event is its produced_seq.
CREATE TABLE event_artifact (
  seq INTEGER NOT NULL REFERENCES event(seq),
  role TEXT NOT NULL CHECK (role IN ('used', 'produced')),
  artifact_id TEXT NOT NULL,
  PRIMARY KEY (seq, role, artifact_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX event_artifact_by_artifact ON event_artifact(artifact_id, role);

-- The research memory's keys: an instrument, a theme, a method family, anything a tag vocabulary defines.
CREATE TABLE tag (
  subject_kind TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  key_id TEXT NOT NULL,           -- the tag vocabulary's lineage
  tag_version INTEGER NOT NULL,   -- the version it was put on under: as given, else the key's current one
  value TEXT NOT NULL,
  seq INTEGER NOT NULL,
  PRIMARY KEY (subject_kind, subject_id, key_id, value),  -- one tag, whichever version it was put on under
  FOREIGN KEY (key_id, tag_version) REFERENCES definition_version(definition_id, version)
) STRICT, WITHOUT ROWID;
CREATE INDEX tag_lookup ON tag(key_id, value, subject_kind);

-- What keeps an artifact's body from collection: a running task, an active book, a publication, a kept trial, a
-- backup, a workspace that keeps it (an array it cites), a person's pin. A body no row holds is collected 7 days
-- after it was produced, or after its last reference ended (data_layer.governance). A crash may over-retain, never under-retain.
CREATE TABLE live_ref (
  artifact_id TEXT NOT NULL REFERENCES artifact(artifact_id),
  root_kind TEXT NOT NULL CHECK (root_kind IN ('task', 'book', 'publication', 'trial', 'backup', 'workspace', 'pin')),
  root_id TEXT NOT NULL,
  since_seq INTEGER NOT NULL,
  PRIMARY KEY (artifact_id, root_kind, root_id)
) STRICT, WITHOUT ROWID;

-- Daily totals of finished steps, kept in each step's own transaction (a projection, rebuilt by replay), so the
-- scoreboards read days, never the whole history. Money and time are integers, so sums are exact in any order.
CREATE TABLE daily_span (
  day TEXT NOT NULL,             -- UTC date of the step's end
  actor_kind TEXT NOT NULL,
  actor_id TEXT NOT NULL,
  node_id TEXT NOT NULL,         -- the emitting node's lineage, named on first sight
  type_id TEXT NOT NULL,         -- the event type's lineage
  outcome TEXT NOT NULL,
  n INTEGER NOT NULL,
  micros INTEGER NOT NULL,
  tokens_in INTEGER NOT NULL,
  tokens_out INTEGER NOT NULL,
  cost_microusd INTEGER NOT NULL,
  bytes_read INTEGER NOT NULL,
  bytes_written INTEGER NOT NULL,
  PRIMARY KEY (day, actor_kind, actor_id, node_id, type_id, outcome)
) STRICT, WITHOUT ROWID;

-- ===== [1] Deployed strategies: an exact ledger =====
CREATE TABLE book (
  state_seq INTEGER NOT NULL,
  book_id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  mode TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
  state TEXT NOT NULL CHECK (state IN ('active', 'retired')),
  holding_artifact TEXT,   -- the target holdings it follows
  activated_seq INTEGER NOT NULL,
  retired_seq INTEGER
) STRICT, WITHOUT ROWID;
CREATE TRIGGER book_state_moves BEFORE UPDATE OF state ON book
WHEN NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (VALUES
  ('active', 'retired'))
BEGIN SELECT RAISE(ABORT, 'status move refused: book.state'); END;

-- Double entry: the lines of one event sum to zero for each asset. Quantities are integers in nano-units (1e-9 of a
-- share or a currency unit), so sums are exact. A fill moves the asset from `market` to `book` and cash the other way.
-- An asset is a kind and an id: a listing by its listing id, cash by its ISO 4217 currency code.
CREATE TABLE ledger_entry (
  seq INTEGER NOT NULL REFERENCES event(seq),
  line INTEGER NOT NULL,
  book_id TEXT NOT NULL REFERENCES book(book_id),
  account TEXT NOT NULL CHECK (account IN ('book', 'market', 'fees', 'owner')),
  asset_kind TEXT NOT NULL CHECK (asset_kind IN ('listing', 'cash')),
  asset_id TEXT NOT NULL CHECK (asset_kind = 'listing' OR asset_id GLOB '[A-Z][A-Z][A-Z]'),
  quantity_n INTEGER NOT NULL CHECK (quantity_n <> 0),
  PRIMARY KEY (seq, line)
) STRICT, WITHOUT ROWID;
CREATE INDEX ledger_by_book ON ledger_entry(book_id, account, asset_kind, asset_id);
CREATE TRIGGER ledger_no_update BEFORE UPDATE ON ledger_entry BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END;
CREATE TRIGGER ledger_no_delete BEFORE DELETE ON ledger_entry BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END;
CREATE VIEW position AS
SELECT book_id, asset_kind, asset_id, sum(quantity_n) AS quantity_n FROM ledger_entry
WHERE account = 'book' GROUP BY book_id, asset_kind, asset_id HAVING sum(quantity_n) <> 0;
-- Must be empty; the Host checks it in the posting transaction, and the scrub checks it whole.
CREATE VIEW ledger_unbalanced AS
SELECT seq, asset_kind, asset_id, sum(quantity_n) AS off_n FROM ledger_entry
GROUP BY seq, asset_kind, asset_id HAVING sum(quantity_n) <> 0;

-- ===== [1] The person's settings =====
-- The current value; history is in the log. A key's value is in the OS keychain, never here.
CREATE TABLE setting (
  scope TEXT NOT NULL,    -- 'machine' or a workspace id
  key TEXT NOT NULL,
  value TEXT CHECK (value IS NULL OR json_valid(value)),
  secret_ref TEXT,        -- the keychain entry's name
  changed_seq INTEGER NOT NULL,
  PRIMARY KEY (scope, key),
  CHECK (value IS NULL OR secret_ref IS NULL)
) STRICT, WITHOUT ROWID;

-- ===== The Host's working state (not projections; safe to lose) =====
-- Which cached partition of derived.* is valid for which inputs. A cache hit needs the same recipe, table, partition
-- and digest of the exact rows it depends on; a correction to those rows changes the digest and nothing else. The digest
-- is per (part, cutoff): the admissions whose rows in the part are visible at the cutoff (min_known_asof_us <= cutoff),
-- the cutoff itself when it falls inside one of their ranges, else their largest max_known_asof_us, and the lag-rule
-- versions, so an admission known only later never reaches an earlier cutoff's cache (project.input_digest).
-- `derived_table` names the partition's table: one recipe may write several (a risk model's factor_cov,
-- factor_loading and specific_risk), and a hit identifies the rows actually written. A partition held as one file
-- rather than catalog rows (a Panel chunk) names it by `body`, its handle under the data root (`derived_files`).
CREATE TABLE cache_entry (
  recipe_key TEXT NOT NULL,
  derived_table TEXT NOT NULL,    -- its table in the catalog's derived schema
  part TEXT NOT NULL,             -- a year, a year and listing, or an as-of date
  input_digest TEXT NOT NULL,
  row_count INTEGER NOT NULL,
  size_bytes INTEGER NOT NULL,
  compute_ms INTEGER NOT NULL,
  computed_us INTEGER NOT NULL,
  last_read_us INTEGER NOT NULL,  -- eviction reads it
  body TEXT,                      -- a file partition's handle, blobs/<derived_table>/<input_digest>.<suffix>; NULL for rows
  PRIMARY KEY (recipe_key, derived_table, part, input_digest)
) STRICT, WITHOUT ROWID;
CREATE INDEX cache_entry_digest ON cache_entry(derived_table, input_digest);  -- a read finds its file partitions by digest

-- A workspace's reference to a cached partition its reads take: the root that keeps it. Workspaces share a partition
-- only under one digest, so only the same rows; each roots the digests its own view reads, and a partition no workspace
-- roots is collected (StorePort.collect). A workspace adds its new digest's root before its view reads it and drops
-- the old one after, so a crash leaves an extra root, never a read of a collected partition.
CREATE TABLE cache_root (
  derived_table TEXT NOT NULL,
  recipe_key TEXT NOT NULL,
  part TEXT NOT NULL,
  input_digest TEXT NOT NULL,
  workspace_id TEXT NOT NULL,
  PRIMARY KEY (derived_table, recipe_key, part, input_digest, workspace_id)  -- a partition's roots, together
) STRICT, WITHOUT ROWID;

-- A running execution's latest business heartbeat, beside its sealed record; reading the execution reseals it with
-- this time. A Task's lease is not yet a wait on the log. Its execution is an execution.started event's.
CREATE TABLE workspace_task_heartbeat_at (
  execution_id TEXT PRIMARY KEY,
  last_heartbeat_us INTEGER NOT NULL  -- the registry's clock
) STRICT, WITHOUT ROWID;

-- The latest sealed operational heartbeat from one runner for each execution. This is
-- working state, like the business clock above. Existing wait events retain their history.
CREATE TABLE workspace_task_heartbeat (
  source TEXT NOT NULL,
  execution_id TEXT NOT NULL,
  signal_json TEXT NOT NULL CHECK (json_valid(signal_json)),
  PRIMARY KEY (source, execution_id)
) STRICT, WITHOUT ROWID;

-- A cache: each Task's latest safe projection, computed from its records for a fast listing and recomputed from them
-- when its row is missing or damaged; its record hash names the record it was computed from.
CREATE TABLE workspace_task_projection (
  task_id TEXT PRIMARY KEY REFERENCES task(task_id),
  task_record_hash TEXT NOT NULL,
  projection_json TEXT NOT NULL CHECK (json_valid(projection_json)),
  updated_us INTEGER NOT NULL  -- its last activity, on the registry's clock
) STRICT, WITHOUT ROWID;

-- Files to delete that another process still holds open, and the bodies of collected artifacts until they are gone
-- (a blob, or `results/<artifact_id>` for its rows in the catalog's results tables); retried, never blocking.
CREATE TABLE deletion_queue (
  handle TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('file', 'blob', 'staging', 'rows')),
  queued_us INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT
) STRICT, WITHOUT ROWID;

-- ===== Knowledge sources and their immutable versions =====
-- Evidence and experience use their authority's existing id and version. A reference gets an
-- id from the Host. Workspace membership is an edge: it never gives a source another identity.
CREATE TABLE knowledge_source (
  source_id TEXT PRIMARY KEY CHECK (length(source_id) > 0),
  kind TEXT NOT NULL CHECK (kind IN ('evidence', 'experience', 'reference'))
) STRICT, WITHOUT ROWID;

CREATE TABLE knowledge_source_version (
  version_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES knowledge_source(source_id),
  version TEXT NOT NULL CHECK (length(version) > 0),
  known_us INTEGER NOT NULL,
  superseded_us INTEGER,
  body_digest TEXT NOT NULL,
  body_seq INTEGER REFERENCES event(seq),  -- reference text only; world/experience own their bodies
  registered_seq INTEGER NOT NULL REFERENCES event(seq),
  UNIQUE (source_id, version),
  CHECK (superseded_us IS NULL OR superseded_us >= known_us)
) STRICT, WITHOUT ROWID;

CREATE TABLE knowledge_workspace_source (
  membership_id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  document_id TEXT NOT NULL,  -- the library contract's retained document name
  revision INTEGER NOT NULL CHECK (revision > 0),
  version_id TEXT NOT NULL REFERENCES knowledge_source_version(version_id),
  metadata TEXT NOT NULL CHECK (json_valid(metadata)),  -- this workspace's sealed publication
  UNIQUE (workspace_id, document_id, revision)
) STRICT, WITHOUT ROWID;
CREATE INDEX knowledge_workspace_version ON knowledge_workspace_source(workspace_id, version_id);

CREATE TABLE knowledge_snapshot (
  snapshot_id TEXT PRIMARY KEY,
  reference_id TEXT NOT NULL,  -- the retained library contract's caller-owned snapshot name
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  metadata_seq INTEGER NOT NULL REFERENCES event(seq),
  UNIQUE (workspace_id, reference_id)
) STRICT, WITHOUT ROWID;
CREATE TABLE knowledge_snapshot_revision (
  membership_id TEXT PRIMARY KEY,
  snapshot_id TEXT NOT NULL REFERENCES knowledge_snapshot(snapshot_id),
  version_id TEXT NOT NULL REFERENCES knowledge_source_version(version_id),
  ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
  UNIQUE (snapshot_id, version_id),
  UNIQUE (snapshot_id, ordinal)
) STRICT, WITHOUT ROWID;

-- ===== Rebuildable knowledge working state =====
-- Recipes and models are registered once by their complete settings/consumed pack manifest.
-- These ids name rows; a digest is a cache key, never a source or a model identity.
CREATE TABLE knowledge_recipe (
  recipe_id TEXT PRIMARY KEY,
  spec TEXT NOT NULL UNIQUE CHECK (json_valid(spec))
) STRICT, WITHOUT ROWID;
CREATE TABLE knowledge_model (
  model_id TEXT PRIMARY KEY,
  manifest TEXT NOT NULL CHECK (json_valid(manifest)),
  dimension INTEGER NOT NULL CHECK (dimension > 0),
  precision TEXT NOT NULL CHECK (precision IN ('float16', 'int8')),
  UNIQUE (manifest, dimension, precision)
) STRICT, WITHOUT ROWID;

CREATE TABLE knowledge_chunk (
  chunk_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL REFERENCES knowledge_source_version(version_id),
  recipe_id TEXT NOT NULL REFERENCES knowledge_recipe(recipe_id),
  ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
  char_start INTEGER NOT NULL CHECK (char_start >= 0),
  char_end INTEGER NOT NULL CHECK (char_end > char_start),
  chunk_digest TEXT NOT NULL,
  UNIQUE (version_id, recipe_id, ordinal)
) STRICT;
CREATE INDEX knowledge_chunk_source ON knowledge_chunk(version_id, recipe_id);
-- A chunk's terms, keyed by its rowid and never stored twice: the text is its source's. A chunk
-- row is never deleted, so the table takes no contentless_delete option, which the SQLite inside
-- DuckDB's sqlite scanner cannot parse; a reading session attaches this log and lists its tables.
CREATE VIRTUAL TABLE knowledge_fts USING fts5(
  fts_text, content='',
  tokenize='unicode61', detail=full
);
INSERT INTO knowledge_fts(knowledge_fts, rank) VALUES ('automerge', 0);

-- One float32 scale per dimension of an encoded batch; appending another batch leaves every
-- cached vector and its scales unchanged. Many cache entries share this small scale array.
CREATE TABLE knowledge_embedding_batch (
  batch_id TEXT PRIMARY KEY,
  model_id TEXT NOT NULL REFERENCES knowledge_model(model_id),
  vectors BLOB NOT NULL,
  scales BLOB,
  count INTEGER NOT NULL CHECK (count > 0),
  UNIQUE (batch_id, model_id)
) STRICT, WITHOUT ROWID;
CREATE TABLE knowledge_embedding (
  embedding_id TEXT PRIMARY KEY,
  chunk_digest TEXT NOT NULL,
  recipe_id TEXT NOT NULL REFERENCES knowledge_recipe(recipe_id),
  model_id TEXT NOT NULL REFERENCES knowledge_model(model_id),
  batch_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
  UNIQUE (chunk_digest, recipe_id, model_id),
  FOREIGN KEY (batch_id, model_id) REFERENCES knowledge_embedding_batch(batch_id, model_id)
) STRICT, WITHOUT ROWID;

-- ===== How a stock list is kept: what its updates did, told by events =====
-- One update's work on a list as its events left it. The request's hash names it, so the same list asked for the same
-- day has one name in every workspace and a row is its workspace's own. Only a completed one is over: the same request
-- run again goes on with a blocked or a cancelled one.
CREATE TABLE maintenance_cycle (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  cycle_id TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  market_profile TEXT NOT NULL,
  target_session TEXT NOT NULL,
  request_json TEXT NOT NULL CHECK (json_valid(request_json)),
  phase TEXT NOT NULL CHECK (phase IN ('preflight', 'market_data', 'quality', 'feature', 'completed')),
  status TEXT NOT NULL CHECK (status IN ('running', 'deferred', 'review_pending', 'blocked', 'cancelled', 'completed', 'noop')),
  change_set_json TEXT CHECK (json_valid(change_set_json)),
  effects_json TEXT NOT NULL CHECK (json_valid(effects_json)),
  retry_us INTEGER,
  failure_code TEXT,
  transport_workers INTEGER NOT NULL,
  created_us INTEGER NOT NULL,
  updated_us INTEGER NOT NULL,
  status_seq INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, cycle_id),
  UNIQUE (workspace_id, request_hash)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER maintenance_cycle_status_moves BEFORE UPDATE OF status ON maintenance_cycle
WHEN NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (VALUES
  ('running', 'deferred'), ('running', 'review_pending'), ('running', 'blocked'), ('running', 'cancelled'), ('running', 'completed'), ('running', 'noop'),
  ('deferred', 'running'), ('deferred', 'review_pending'), ('deferred', 'blocked'), ('deferred', 'cancelled'), ('deferred', 'completed'), ('deferred', 'noop'),
  ('review_pending', 'running'), ('review_pending', 'deferred'), ('review_pending', 'blocked'), ('review_pending', 'cancelled'), ('review_pending', 'completed'), ('review_pending', 'noop'),
  ('blocked', 'running'), ('blocked', 'deferred'), ('blocked', 'review_pending'), ('blocked', 'cancelled'), ('blocked', 'completed'), ('blocked', 'noop'),
  ('cancelled', 'running'), ('cancelled', 'deferred'), ('cancelled', 'review_pending'), ('cancelled', 'blocked'), ('cancelled', 'completed'), ('cancelled', 'noop'))
BEGIN SELECT RAISE(ABORT, 'status move refused: maintenance_cycle.status'); END;
-- One company's checked prices and distributions, each receipt naming the one before it; its text is its event's.
CREATE TABLE action_audit (
  received_seq INTEGER PRIMARY KEY REFERENCES event(seq),
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  receipt_hash TEXT NOT NULL,
  listing_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  audit_scope TEXT NOT NULL CHECK (audit_scope IN ('full', 'rolling')),
  previous_receipt_hash TEXT,
  full_anchor_receipt_hash TEXT NOT NULL,
  covered_session TEXT NOT NULL,
  observed_us INTEGER NOT NULL,
  UNIQUE (workspace_id, receipt_hash)
) STRICT;
CREATE INDEX action_audit_newest ON action_audit(workspace_id, provider, listing_id, observed_us, receipt_hash);
CREATE TRIGGER action_audit_no_update BEFORE UPDATE ON action_audit BEGIN SELECT RAISE(ABORT, 'a received audit is never edited'); END;
CREATE TRIGGER action_audit_no_delete BEFORE DELETE ON action_audit BEGIN SELECT RAISE(ABORT, 'a received audit is kept forever'); END;
-- ===== What was decided of a list's inputs =====
-- One company set aside in one list, by a cause and from a day; it stands until cleared_us. A company two causes set
-- aside has two rows and stays aside while one stands. The record a continued one goes on by is its event's text.
CREATE TABLE listing_set_aside (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  aside_id TEXT NOT NULL,
  set_aside_seq INTEGER NOT NULL REFERENCES event(seq),
  manifest_revision TEXT NOT NULL,
  market_profile TEXT,                    -- NULL where the workspace never held the list it names
  listing_id TEXT NOT NULL,
  reasons_json TEXT NOT NULL CHECK (json_valid(reasons_json)),
  evidence_hash TEXT NOT NULL,
  agent_proposal_hash TEXT,
  execution_receipt_hash TEXT NOT NULL,
  recheck_us INTEGER NOT NULL,
  first_session TEXT,                     -- NULL for one an early release set aside from no day
  continued_from TEXT,
  created_us INTEGER NOT NULL,
  cleared_us INTEGER,
  cleared_session TEXT,
  qualification_receipt_hash TEXT,
  cleared_by TEXT CHECK (cleared_by IN ('evidence', 'person')),
  PRIMARY KEY (workspace_id, aside_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX listing_set_aside_company ON listing_set_aside(workspace_id, listing_id, first_session);
-- A question on an input and its newest answer; both are their events' texts. One of an early release that kept no
-- question has no case_hash and is asked anew.
CREATE TABLE input_question (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  case_token TEXT NOT NULL,
  manifest_revision TEXT NOT NULL,
  case_kind TEXT NOT NULL,
  failure_code TEXT NOT NULL,
  case_hash TEXT,
  asked_seq INTEGER NOT NULL REFERENCES event(seq),
  status TEXT NOT NULL CHECK (status IN ('open', 'waiting', 'resolved', 'superseded', 'cleared_by_evidence')),
  status_seq INTEGER NOT NULL,
  decided_seq INTEGER REFERENCES event(seq),
  resolution_hash TEXT,
  effect_status TEXT,
  execution_receipt_hash TEXT,
  created_us INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, case_token)
) STRICT, WITHOUT ROWID;
CREATE INDEX input_question_list ON input_question(workspace_id, manifest_revision, status);
CREATE TRIGGER input_question_status_moves BEFORE UPDATE OF status ON input_question
WHEN NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (VALUES
  ('open', 'waiting'), ('open', 'resolved'), ('open', 'superseded'), ('open', 'cleared_by_evidence'),
  ('waiting', 'open'), ('waiting', 'resolved'), ('waiting', 'superseded'), ('waiting', 'cleared_by_evidence'),
  ('resolved', 'open'), ('superseded', 'open'), ('superseded', 'resolved'), ('cleared_by_evidence', 'open'), ('cleared_by_evidence', 'resolved'))
BEGIN SELECT RAISE(ABORT, 'status move refused: input_question.status'); END;
-- A source put off for a list: a fact of the source and its companies, never a Task's wait. It ends when it is tried.
CREATE TABLE input_source_deferral (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  retry_id TEXT NOT NULL,
  put_off_seq INTEGER NOT NULL REFERENCES event(seq),
  manifest_revision TEXT NOT NULL,
  provider TEXT NOT NULL,
  failure_code TEXT NOT NULL,
  retry_us INTEGER NOT NULL,
  created_us INTEGER NOT NULL,
  ended_us INTEGER,
  ended_by TEXT,
  PRIMARY KEY (workspace_id, retry_id)
) STRICT, WITHOUT ROWID;
CREATE INDEX input_source_deferral_list ON input_source_deferral(workspace_id, manifest_revision);
-- An input found fit: the list it was checked from and the list it left; its text is its event's.
CREATE TABLE input_admission (
  admitted_seq INTEGER PRIMARY KEY REFERENCES event(seq),
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  admission_hash TEXT NOT NULL,
  candidate_revision TEXT NOT NULL,
  manifest_id TEXT NOT NULL,
  manifest_revision TEXT NOT NULL,
  market_session TEXT NOT NULL,
  admitted INTEGER NOT NULL,
  set_aside INTEGER NOT NULL,
  created_us INTEGER NOT NULL,
  UNIQUE (workspace_id, admission_hash)
) STRICT;
CREATE INDEX input_admission_list ON input_admission(workspace_id, manifest_revision, created_us);
CREATE INDEX input_admission_from ON input_admission(workspace_id, candidate_revision);
CREATE TRIGGER input_admission_no_update BEFORE UPDATE ON input_admission BEGIN SELECT RAISE(ABORT, 'an admission is never edited'); END;
CREATE TRIGGER input_admission_no_delete BEFORE DELETE ON input_admission BEGIN SELECT RAISE(ABORT, 'an admission is kept forever'); END;
-- The list a market's inputs are checked from, before any company is set aside.
CREATE TABLE input_candidate (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  market_profile TEXT NOT NULL,
  manifest_id TEXT NOT NULL,
  manifest_revision TEXT NOT NULL,
  bound_us INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, market_profile)
) STRICT, WITHOUT ROWID;
-- A person's grant for one decision; its text is its event's, with the digest of its folder and never the folder.
CREATE TABLE input_grant (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  grant_id TEXT NOT NULL,
  given_seq INTEGER NOT NULL REFERENCES event(seq),
  case_token TEXT NOT NULL,
  task_id TEXT NOT NULL,
  document_hash TEXT NOT NULL,
  workspace_digest TEXT NOT NULL,
  given_us INTEGER NOT NULL,
  revoked_us INTEGER,
  PRIMARY KEY (workspace_id, grant_id)
) STRICT, WITHOUT ROWID;
-- A Panel whose rows stand in the lake: what it was made from and what proves it are its event's.
CREATE TABLE feature_panel (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  panel_id TEXT NOT NULL,
  built_seq INTEGER NOT NULL REFERENCES event(seq),
  began_us INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, panel_id)
) STRICT, WITHOUT ROWID;
-- The Panel in use for a market; what it is, its event says.
CREATE TABLE feature_panel_in_use (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  market_profile TEXT NOT NULL,
  activated_seq INTEGER NOT NULL REFERENCES event(seq),
  activated_us INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, market_profile)
) STRICT, WITHOUT ROWID;
-- A published Panel, by the document that lists its parts: whether it is to be read, and whether its files stand.
CREATE TABLE feature_panel_snapshot (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  snapshot_hash TEXT NOT NULL,
  published_seq INTEGER NOT NULL REFERENCES event(seq),
  published_us INTEGER NOT NULL,
  panel_binding_hash TEXT,
  panel_content_hash TEXT NOT NULL,
  manifest_uri TEXT NOT NULL,
  metadata_hash TEXT NOT NULL,
  as_of_session TEXT,
  knowledge_cutoff_us INTEGER,
  temporal_identity_hash TEXT,
  state TEXT NOT NULL CHECK (state IN ('ACTIVE', 'SUPERSEDED', 'QUARANTINED')),
  reason TEXT,
  moved_us INTEGER NOT NULL,
  files TEXT NOT NULL CHECK (files IN ('AVAILABLE', 'EVICTED_BY_RETENTION', 'MISSING_OR_TAMPERED')),
  eviction_plan_hash TEXT,
  PRIMARY KEY (workspace_id, snapshot_hash)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER feature_panel_snapshot_state_moves BEFORE UPDATE OF state ON feature_panel_snapshot
  WHEN OLD.state = 'QUARANTINED' AND NEW.state <> 'QUARANTINED'
  BEGIN SELECT RAISE(ABORT, 'a refused Panel is never used again'); END;
-- ===== What an operation on a list has fetched =====
-- One file of an operation's folder, named by its content, in its place among the operation's files. It stands until
-- ended_us: the lake has its rows, or nobody needs them. The companies it is of are its event's text.
CREATE TABLE operation_file (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  operation_id TEXT NOT NULL,
  place INTEGER NOT NULL CHECK (place > 0),
  kept_seq INTEGER NOT NULL REFERENCES event(seq),
  table_name TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('fetched', 'audited')),
  row_count INTEGER NOT NULL,
  first_session TEXT,                     -- NULL where its source gave no row
  last_session TEXT,
  file_digest TEXT NOT NULL,
  ended_us INTEGER,
  ended_by TEXT CHECK (ended_by IN ('taken_in', 'let_go', 'not_whole')),
  PRIMARY KEY (workspace_id, operation_id, place)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER operation_file_state_moves BEFORE UPDATE OF state ON operation_file
WHEN NEW.state <> OLD.state
BEGIN SELECT RAISE(ABORT, 'status move refused: operation_file.state'); END;
-- ===== How far an operation on a list has come =====
-- One taking in of a list, or one upkeep of a list's prices up to a session. The companies and the candidate list it
-- began with are its event's text.
CREATE TABLE list_work (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  work_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('taking_in', 'upkeep')),
  begun_seq INTEGER NOT NULL REFERENCES event(seq),
  candidate_hash TEXT,                    -- NULL for an upkeep
  manifest_id TEXT NOT NULL,
  manifest_revision TEXT NOT NULL,
  history_start TEXT,                     -- NULL for an upkeep
  as_of_session TEXT NOT NULL,
  listed INTEGER NOT NULL,
  lifecycle TEXT NOT NULL CHECK (lifecycle IN ('RUNNING', 'DEFERRED', 'BLOCKED', 'COMPLETED')),
  quality_hash TEXT,
  taken_manifest_id TEXT,                 -- the list a taking in left; NULL until it did
  taken_manifest_revision TEXT,
  created_us INTEGER NOT NULL,
  updated_us INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, work_id)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER list_work_lifecycle_moves BEFORE UPDATE OF lifecycle ON list_work
WHEN NEW.lifecycle <> OLD.lifecycle AND (OLD.lifecycle, NEW.lifecycle) NOT IN (VALUES
  ('RUNNING', 'DEFERRED'), ('RUNNING', 'BLOCKED'), ('RUNNING', 'COMPLETED'),
  ('DEFERRED', 'RUNNING'), ('DEFERRED', 'BLOCKED'), ('DEFERRED', 'COMPLETED'),
  ('BLOCKED', 'RUNNING'), ('BLOCKED', 'DEFERRED'), ('BLOCKED', 'COMPLETED'),
  ('COMPLETED', 'RUNNING'))
BEGIN SELECT RAISE(ABORT, 'status move refused: list_work.lifecycle'); END;
CREATE INDEX list_work_newest ON list_work(workspace_id, kind, lifecycle, updated_us);
-- One company of an operation. What was changed in its prices stands in the text of change_seq; one that was told and
-- never said to be written stands in told_seq's, and the company is worked on again.
CREATE TABLE list_work_company (
  workspace_id TEXT NOT NULL,
  work_id TEXT NOT NULL,
  listing_id TEXT NOT NULL,
  symbol TEXT NOT NULL,
  calendar_id TEXT,                       -- NULL for an upkeep
  state TEXT NOT NULL CHECK (state IN ('PENDING', 'RAW_READY', 'QUALITY_ELIGIBLE', 'FEATURE_READY', 'RAW_FAILED',
    'AUDIT_FAILED', 'QUALITY_INELIGIBLE', 'HISTORY_INELIGIBLE', 'UPDATED', 'FAILED')),
  failure_code TEXT,
  through TEXT,                           -- the session its prices reach; NULL until they do
  attempts INTEGER NOT NULL,
  grant_receipt_hash TEXT,                -- one more attempt, by a wait that passed; spent at grant_used_us
  grant_wait_us INTEGER,
  grant_used_us INTEGER,
  change_seq INTEGER REFERENCES event(seq),
  told_seq INTEGER REFERENCES event(seq),
  updated_us INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, work_id, listing_id),
  FOREIGN KEY (workspace_id, work_id) REFERENCES list_work(workspace_id, work_id)
) STRICT, WITHOUT ROWID;
-- A company of a taking in never becomes one of an upkeep. A move that is refused leaves the whole event's companies as they were.
CREATE TRIGGER list_work_company_state_moves BEFORE UPDATE OF state ON list_work_company
WHEN NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (VALUES
  ('PENDING', 'RAW_READY'), ('PENDING', 'QUALITY_ELIGIBLE'), ('PENDING', 'FEATURE_READY'), ('PENDING', 'RAW_FAILED'), ('PENDING', 'AUDIT_FAILED'), ('PENDING', 'QUALITY_INELIGIBLE'), ('PENDING', 'HISTORY_INELIGIBLE'), ('PENDING', 'UPDATED'), ('PENDING', 'FAILED'),
  ('RAW_READY', 'PENDING'), ('RAW_READY', 'QUALITY_ELIGIBLE'), ('RAW_READY', 'FEATURE_READY'), ('RAW_READY', 'RAW_FAILED'), ('RAW_READY', 'AUDIT_FAILED'), ('RAW_READY', 'QUALITY_INELIGIBLE'), ('RAW_READY', 'HISTORY_INELIGIBLE'),
  ('QUALITY_ELIGIBLE', 'PENDING'), ('QUALITY_ELIGIBLE', 'RAW_READY'), ('QUALITY_ELIGIBLE', 'FEATURE_READY'), ('QUALITY_ELIGIBLE', 'RAW_FAILED'), ('QUALITY_ELIGIBLE', 'AUDIT_FAILED'), ('QUALITY_ELIGIBLE', 'QUALITY_INELIGIBLE'), ('QUALITY_ELIGIBLE', 'HISTORY_INELIGIBLE'),
  ('FEATURE_READY', 'PENDING'), ('FEATURE_READY', 'RAW_READY'), ('FEATURE_READY', 'QUALITY_ELIGIBLE'), ('FEATURE_READY', 'RAW_FAILED'), ('FEATURE_READY', 'AUDIT_FAILED'), ('FEATURE_READY', 'QUALITY_INELIGIBLE'), ('FEATURE_READY', 'HISTORY_INELIGIBLE'),
  ('RAW_FAILED', 'PENDING'), ('RAW_FAILED', 'RAW_READY'), ('RAW_FAILED', 'QUALITY_ELIGIBLE'), ('RAW_FAILED', 'FEATURE_READY'), ('RAW_FAILED', 'AUDIT_FAILED'), ('RAW_FAILED', 'QUALITY_INELIGIBLE'), ('RAW_FAILED', 'HISTORY_INELIGIBLE'),
  ('AUDIT_FAILED', 'PENDING'), ('AUDIT_FAILED', 'RAW_READY'), ('AUDIT_FAILED', 'QUALITY_ELIGIBLE'), ('AUDIT_FAILED', 'FEATURE_READY'), ('AUDIT_FAILED', 'RAW_FAILED'), ('AUDIT_FAILED', 'QUALITY_INELIGIBLE'), ('AUDIT_FAILED', 'HISTORY_INELIGIBLE'),
  ('QUALITY_INELIGIBLE', 'PENDING'), ('QUALITY_INELIGIBLE', 'RAW_READY'), ('QUALITY_INELIGIBLE', 'QUALITY_ELIGIBLE'), ('QUALITY_INELIGIBLE', 'FEATURE_READY'), ('QUALITY_INELIGIBLE', 'RAW_FAILED'), ('QUALITY_INELIGIBLE', 'AUDIT_FAILED'), ('QUALITY_INELIGIBLE', 'HISTORY_INELIGIBLE'),
  ('HISTORY_INELIGIBLE', 'PENDING'), ('HISTORY_INELIGIBLE', 'RAW_READY'), ('HISTORY_INELIGIBLE', 'QUALITY_ELIGIBLE'), ('HISTORY_INELIGIBLE', 'FEATURE_READY'), ('HISTORY_INELIGIBLE', 'RAW_FAILED'), ('HISTORY_INELIGIBLE', 'AUDIT_FAILED'), ('HISTORY_INELIGIBLE', 'QUALITY_INELIGIBLE'),
  ('UPDATED', 'PENDING'), ('UPDATED', 'FAILED'),
  ('FAILED', 'PENDING'), ('FAILED', 'UPDATED'))
BEGIN SELECT RAISE(ABORT, 'status move refused: list_work_company.state'); END;
-- A wait a source asked an operation for, with the workers it goes on with; never a Task's wait.
CREATE TABLE list_work_put_off (
  workspace_id TEXT NOT NULL,
  work_id TEXT NOT NULL,
  retry_id TEXT NOT NULL,
  failure_code TEXT NOT NULL,
  retry_us INTEGER NOT NULL,
  observed_workers INTEGER NOT NULL,
  next_workers INTEGER NOT NULL,
  companies_hash TEXT NOT NULL,
  policy_hash TEXT NOT NULL,
  created_us INTEGER NOT NULL,
  ended_us INTEGER,
  PRIMARY KEY (workspace_id, work_id, retry_id),
  FOREIGN KEY (workspace_id, work_id) REFERENCES list_work(workspace_id, work_id)
) STRICT, WITHOUT ROWID;
-- What the source of a stock list gave at one reading.
CREATE TABLE list_reading (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  read_seq INTEGER NOT NULL REFERENCES event(seq),
  observation_hash TEXT NOT NULL,
  market_profile TEXT NOT NULL,
  observed_us INTEGER NOT NULL,
  previous_us INTEGER,                    -- the reading before it; NULL for the first
  membership_hash TEXT NOT NULL,
  source_hash TEXT NOT NULL,
  first_eligible_session TEXT NOT NULL,
  PRIMARY KEY (workspace_id, read_seq),
  UNIQUE (workspace_id, observation_hash)
) STRICT, WITHOUT ROWID;
CREATE INDEX list_reading_newest ON list_reading(workspace_id, market_profile, observed_us);
-- The list that differs from the approved one and waits until it is settled; the text of kept_seq is the list.
CREATE TABLE list_waiting (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  market_profile TEXT NOT NULL,
  kept_seq INTEGER NOT NULL REFERENCES event(seq),
  read_on TEXT NOT NULL CHECK (json_valid(read_on)),
  settled INTEGER NOT NULL CHECK (settled IN (0, 1)),
  PRIMARY KEY (workspace_id, market_profile)
) STRICT, WITHOUT ROWID;
-- A change of a stock list, from its proposal until it is in force. The text of proposed_seq is who joins and who
-- leaves, that of approved_seq who approved it. The workspace's own record of its list moves between the event that
-- says a change is going into force and the one that says it is: until then going_us is the hour that record bears if
-- it has moved.
CREATE TABLE list_change (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  change_id TEXT NOT NULL,
  market_profile TEXT NOT NULL,
  proposed_seq INTEGER NOT NULL REFERENCES event(seq),
  approved_seq INTEGER REFERENCES event(seq),
  prior_revision TEXT,                    -- NULL for a workspace's first list
  next_revision TEXT,                     -- NULL until it is in force
  fingerprint TEXT NOT NULL,
  joins INTEGER NOT NULL,
  leaves INTEGER NOT NULL,
  lifecycle TEXT NOT NULL CHECK (lifecycle IN ('PROPOSED', 'ONBOARDING_IN_PROGRESS', 'ACTIVATED',
    'SOURCE_CHANGED_ACTIVE_SET_UNCHANGED')),
  created_us INTEGER NOT NULL,
  approved_us INTEGER,
  activated_us INTEGER,
  going_us INTEGER,
  going_lifecycle TEXT,
  going_revision TEXT,
  PRIMARY KEY (workspace_id, change_id)
) STRICT, WITHOUT ROWID;
-- An earlier release kept no hour of some approvals: such a change goes from its proposal into force.
CREATE TRIGGER list_change_lifecycle_moves BEFORE UPDATE OF lifecycle ON list_change
WHEN NEW.lifecycle <> OLD.lifecycle AND (OLD.lifecycle, NEW.lifecycle) NOT IN (VALUES
  ('PROPOSED', 'ONBOARDING_IN_PROGRESS'), ('PROPOSED', 'ACTIVATED'), ('PROPOSED', 'SOURCE_CHANGED_ACTIVE_SET_UNCHANGED'),
  ('ONBOARDING_IN_PROGRESS', 'ACTIVATED'), ('ONBOARDING_IN_PROGRESS', 'SOURCE_CHANGED_ACTIVE_SET_UNCHANGED'))
BEGIN SELECT RAISE(ABORT, 'status move refused: list_change.lifecycle'); END;
CREATE INDEX list_change_of_market ON list_change(workspace_id, market_profile, activated_us);
-- What a change of a list's companies asks of the research that stands on it, until all of it is built again.
CREATE TABLE foundation_rebuild (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  change_id TEXT NOT NULL,
  prior_revision TEXT,
  next_revision TEXT NOT NULL,
  lifecycle TEXT NOT NULL CHECK (lifecycle IN ('REQUIRED', 'RUNNING', 'FULFILLED', 'BLOCKED')),
  created_us INTEGER NOT NULL,
  updated_us INTEGER NOT NULL,
  panel_hash TEXT,                        -- this and the five below: NULL until it is fulfilled
  factor_result_hash TEXT,
  factor_slate_hash TEXT,
  outcome_hash TEXT,
  foundation_hash TEXT,
  marker_hash TEXT,
  failure_code TEXT,
  PRIMARY KEY (workspace_id, change_id)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER foundation_rebuild_lifecycle_moves BEFORE UPDATE OF lifecycle ON foundation_rebuild
WHEN NEW.lifecycle <> OLD.lifecycle AND (OLD.lifecycle, NEW.lifecycle) NOT IN (VALUES
  ('REQUIRED', 'RUNNING'), ('REQUIRED', 'BLOCKED'), ('REQUIRED', 'FULFILLED'),
  ('RUNNING', 'FULFILLED'), ('RUNNING', 'BLOCKED'),
  ('BLOCKED', 'RUNNING'))
BEGIN SELECT RAISE(ABORT, 'status move refused: foundation_rebuild.lifecycle'); END;
CREATE INDEX foundation_rebuild_of_list ON foundation_rebuild(workspace_id, next_revision, created_us);
-- One check of a company's dividends, splits and closes, for one list. What it found is element audit_place of the text
-- of audit_seq: the event that says it for the list it was made for, and an earlier one for a list it holds for too.
CREATE TABLE company_audit (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  said_seq INTEGER NOT NULL REFERENCES event(seq),
  place INTEGER NOT NULL,
  receipt_hash TEXT NOT NULL,
  manifest_revision TEXT NOT NULL,
  listing_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  asked INTEGER NOT NULL CHECK (asked IN (0, 1)),   -- of a company a question asked about, in no list
  requested_as_of TEXT NOT NULL,
  history_start TEXT NOT NULL,
  observed_us INTEGER NOT NULL,
  audit_seq INTEGER NOT NULL REFERENCES event(seq),
  audit_place INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, said_seq, place)
) STRICT, WITHOUT ROWID;
-- Each leads with what a question narrows by: a workspace has every row but a few (and a question says +workspace_id).
CREATE UNIQUE INDEX company_audit_receipt ON company_audit(receipt_hash, workspace_id);
CREATE INDEX company_audit_of_session ON company_audit(listing_id, requested_as_of);
CREATE INDEX company_audit_newest ON company_audit(listing_id, observed_us);
-- A session whose bar its source had not settled when it answered; it speaks of the bar of that very hour alone.
CREATE TABLE provisional_bar (
  workspace_id TEXT NOT NULL REFERENCES workspace(workspace_id),
  listing_id TEXT NOT NULL,
  session_date TEXT NOT NULL,
  observed_us INTEGER NOT NULL,
  PRIMARY KEY (workspace_id, listing_id, session_date, observed_us)
) STRICT, WITHOUT ROWID;
