"""The scripts an agent ran over our commands, each kept on this machine with what it printed.

A run is one event when it begins, with its file's text, and one when it ends, with how it ended and
what it printed; one that was stopped has no end. The two texts are bodies of the store: held by
the workspace for as long as the research they were run for, else collected as any body no one holds
is. They stand on no span. The calls a run made are the CLI calls whose parent is its span.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.control.workspace_runtime.content_store import staging_directory
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer import inputs
from alphalattice.foundation.data_layer.admit import without_secrets
from alphalattice.foundation.data_layer.governance import SCRIPT
from alphalattice.foundation.data_layer.log import HostLog, define_in

BEGUN: Final = "script.begun"
ENDED: Final = "script.ended"
COMPARED: Final = "script.compared"
"""How many versions an agent said its scripts compared, with a file whose try stood already."""
_DEFINITIONS: Final = {
    BEGUN: ("A script over the product's commands was started.", ["by", "name", "code"]),
    ENDED: ("A script over the product's commands came to its end.", ["exit_code", "printed"]),
}
_COMMAND: Final = f"json_extract(c.attrs, '$.\"{telemetry.COMMAND}\"')"
_CALLED_FOR: Final = (
    f"coalesce(json_extract(c.attrs, '$.\"{telemetry.GOAL_ID}\"'), json_extract(b.attrs, '$.by'))"
)
"""What a run's call was made for: a session's first calls may open the work the rest belong to."""
_SAID: Final = (
    "coalesce((SELECT max(seq) FROM (SELECT t.seq FROM event t WHERE t.type = 'trial.registered'"
    " AND +t.workspace_id = ?1 AND json_extract(t.attrs, '$.context.scripts.{part}') = {name}"
    f" UNION ALL SELECT s.seq FROM event s WHERE s.type = '{COMPARED}'"
    " AND +s.workspace_id = ?1 AND json_extract(s.attrs, '$.{part}') = {name})), 0)"
)
_CALLS: Final = (
    f"c.trace_id = b.trace_id AND +c.type = '{telemetry.SPAN_CLI_CALL}' AND c.phase = 'started'"
    " AND c.parent_span_id = b.subject_id AND +c.workspace_id = b.workspace_id"
)
_RUNS: Final = (
    "SELECT b.subject_id, json_extract(b.attrs, '$.name'), json_extract(b.attrs, '$.code'),"
    " json_extract(e.attrs, '$.exit_code'), json_extract(e.attrs, '$.printed'), b.occurred_us,"
    f" e.occurred_us, (SELECT count(DISTINCT c.span_id) FROM event c WHERE {_CALLS})"
    f" FROM event b LEFT JOIN event e ON e.type = '{ENDED}' AND e.subject_id = b.subject_id"
    " AND +e.workspace_id = b.workspace_id"
    f" WHERE b.type = '{BEGUN}' AND +b.workspace_id = ?"
    " AND b.subject_id IN (SELECT value FROM json_each(?)) ORDER BY b.seq"
)
_UNSAID: Final = (
    f"SELECT 1 FROM event b JOIN event c ON {_CALLS} WHERE b.type = '{BEGUN}'"
    f" AND +b.workspace_id = ?1 AND ({_COMMAND} IN ('data ask', 'data take', 'experience sql')"
    f" OR {_COMMAND} LIKE 'analyze %') AND ({_CALLED_FOR} = ?2 AND c.seq >"
    f" {_SAID.format(part='goal', name='?2')} OR {_CALLED_FOR} = ?3 AND c.seq >"
    f" {_SAID.format(part='session', name='?3')}) LIMIT 1"
)
type Read = Callable[..., list[Any]]


def begin(
    log: HostLog,
    root: Path,
    workspace: str,
    run: str,
    *,
    trace: str,
    by: str,
    held: bool,
    name: str,
    text: str,
) -> None:
    """Keep a run's file before its first line runs. `trace` is its calls' as its own; `by` is the
    goal it is run for, or else its session, and `held` whether the workspace holds what it leaves
    for as long as the goal."""
    code = _kept(log, root, workspace, held, text)
    _say(log, workspace, BEGUN, run, trace, by=by, name=name, code=code)


def begun(log: HostLog, workspace: str, run: str) -> bool:
    """Whether a span is a script's run that began here."""
    asked = f"SELECT 1 FROM event WHERE type = '{BEGUN}' AND +workspace_id = ? AND subject_id = ?"
    return bool(log.read(asked, (workspace, run)))


def end(
    log: HostLog, root: Path, workspace: str, run: str, *, held: bool, code: int, printed: str
) -> bool:
    """Keep how a run ended and what it printed; False for a run that never began here. `held` is
    said again, since a run's first look may open the goal it is held for: then its text is too."""
    began = log.read(
        "SELECT json_extract(attrs, '$.code') FROM event"
        f" WHERE type = '{BEGUN}' AND +workspace_id = ? AND subject_id = ?",
        (workspace, run),
    )
    if not began:
        return False
    if held:
        _hold(log, workspace, began[0][0])
    kept = _kept(log, root, workspace, held, printed)
    _say(log, workspace, ENDED, run, None, exit_code=code, printed=kept)
    return True


def _say(
    log: HostLog, workspace: str, type_: str, run: str, trace: str | None, **attrs: Any
) -> None:
    text, required = _DEFINITIONS[type_]
    spec = {"work": False, "subject": "script", "required": required, "text": "none"}
    with log.unit() as con:
        define_in(
            log, con, "event_type", type_, text, spec | {"durable": False}, workspace=workspace
        )
        log.record(type_, ("script", run), attrs, workspace=workspace, trace=trace)
    log.flush()


def _kept(log: HostLog, root: Path, workspace: str, held: bool, text: str) -> str:
    """The artifact of a text, its credentials out, once by its bytes."""
    (root / "staging").mkdir(parents=True, exist_ok=True)
    with staging_directory(root / "staging", "script-") as folder:
        source = folder / "text"
        source.write_bytes(without_secrets(text).encode())
        digest = verified_file_digest(source)
        inputs.keep_file(root, log, SCRIPT, source, digest)
        source.unlink()  # the kept body may be this very file under another name
    artifact = inputs.kept_file(log.read, SCRIPT, digest)
    if held:
        _hold(log, workspace, artifact)
    return artifact


def _hold(log: HostLog, workspace: str, artifact: str) -> None:
    holds = (
        "SELECT 1 FROM live_ref WHERE artifact_id = ? AND root_kind = 'workspace' AND root_id = ?"
    )
    if not log.read(holds, (artifact, workspace)):
        log.record("artifact.held", ("artifact", artifact), {}, workspace=workspace)


def runs(
    log: HostLog, root: Path, workspace: str, spans: Iterable[str], *, code: bool
) -> list[dict[str, Any]]:
    """The runs whose spans are among `spans`, in the order they began: each one's `run`, `name`,
    `printed` (None once let go), `exit_code` and `ended_us` (None of one that was stopped) and how
    many `calls` it made; its `code` too where that is asked for, else its body is never opened."""
    names = ("run", "name", "code", "exit_code", "printed", "began_us", "ended_us", "calls")
    rows = log.read(_RUNS, (workspace, json.dumps([*spans])))
    found = [dict(zip(names, row, strict=True)) for row in rows]
    for one in found:
        source = one.pop("code")
        one |= {"printed": _text(root, one["printed"])}
        one |= {"code": _text(root, source)} if code else {}
    return found


def _text(root: Path, artifact: str | None) -> str | None:
    if artifact is None:
        return None
    try:
        return (root / "blobs" / artifact).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def unsaid(read: Read, workspace: str, goal: str | None, session: str) -> bool:
    """Whether a script read prices for a goal, or in a session before it had one, since its agent
    last said how many versions its scripts compared: only the agent can count those."""
    return bool(read(_UNSAID, (workspace, goal, session)))


__all__ = ["COMPARED", "begin", "begun", "end", "runs", "unsaid"]
