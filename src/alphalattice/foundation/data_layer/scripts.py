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
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.control.workspace_runtime.content_store import staging_directory
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer import inputs
from alphalattice.foundation.data_layer.admit import without_secrets
from alphalattice.foundation.data_layer.governance import SCRIPT
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.kernel.files import unlink_with_retry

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
COUNTS: Final = "coalesce(json_extract({said}, '$.counted'), json_extract({said}, '$.tried'))"
"""How many versions of a saying a bar counts: those no earlier saying had, where it says so."""
_SAYINGS: Final = (
    "SELECT seq, trial, goal = ?2 AS of_goal, session = ?3 AS of_session, run, shown, old,"
    " iif(counted IS NULL AND NOT EXISTS (SELECT 1 FROM event b WHERE b.type = 'trial'"
    " AND b.subject_id = trial AND b.phase = 'started') AND entered, 0, coalesce(counted, tried))"
    " AS counts FROM (SELECT seq, trial, entered, json_extract(said, '$.goal') AS goal,"
    " json_extract(said, '$.session') AS session, json_extract(said, '$.tried') AS tried,"
    " json_extract(said, '$.counted') AS counted, json_extract(said, '$.run') AS run,"
    " coalesce(json_extract(said, '$.shown'), 0) AS shown, json_type(said, '$.run') IS NULL AS old"
    " FROM (SELECT seq, subject_id AS trial, 1 AS entered,"
    " json_extract(attrs, '$.context.scripts') AS said FROM event"
    " WHERE type = 'trial.registered' AND +workspace_id = ?1 UNION ALL"
    f" SELECT seq, subject_id, 0, attrs FROM event WHERE type = '{COMPARED}'"
    " AND +workspace_id = ?1) WHERE said IS NOT NULL) WHERE goal = ?2 OR session = ?3 ORDER BY seq"
)
"""Each time an agent said how many versions its scripts compared, with a new file or another, for
a goal or in a session. An `old` one is of before a saying said which run it is of; one of before
it said what is `counted` counts nothing until its file is started."""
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
_READ_PRICES: Final = (
    f" FROM event b JOIN event c ON {_CALLS} WHERE b.type = '{BEGUN}'"
    f" AND +b.workspace_id = ?1 AND ({_COMMAND} IN ('data ask', 'data take', 'experience sql')"
    f" OR {_COMMAND} LIKE 'analyze %')"
)
_READ_BY: Final = (
    f"SELECT b.subject_id, {_CALLED_FOR} IS ?2 AS of_goal, max(c.seq){_READ_PRICES}"
    f" AND {_CALLED_FOR} IN (?2, ?3) GROUP BY 1, 2 ORDER BY 3"
)
"""The runs that read prices for a goal or in a session, each with where it last did."""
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
        unlink_with_retry(source)  # the kept body may be this very file under another name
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


class Said(NamedTuple):
    """What an agent said with a file: how many versions its scripts compared to choose it."""

    goal: str | None
    session: str
    tried: int
    run: str | None = None
    """The run that said it itself; None of one said outside any."""


class Spoken(NamedTuple):
    """What a saying is of, and how many of its versions no bar counts yet."""

    counts: int
    run: str | None
    shown: bool
    """Whether it is shown to be of that run, and not only taken to settle what it owed."""
    settles: bool
    """Whether nobody had said a number since the run read prices."""

    def kept(self, said: Said) -> dict[str, Any]:
        """What an event keeps of `said`."""
        whose = {"goal": said.goal, "session": said.session, "tried": said.tried}
        return whose | {"counted": self.counts, "run": self.run, "shown": self.shown}


class _Saying(NamedTuple):
    """A row of `_SAYINGS`."""

    seq: int
    trial: str
    of_goal: int | None
    of_session: int
    run: str | None
    shown: int
    old: int
    counts: int


class _Heard(NamedTuple):
    sayings: list[_Saying]
    read_at: dict[str, int]
    """Where each run that read prices last did."""
    unsaid: list[str]
    """Those since whose last read no number was said for them, the oldest first."""


def _heard(read: Read, workspace: str, goal: str | None, session: str) -> _Heard:
    sayings = [_Saying(*row) for row in read(_SAYINGS, (workspace, goal, session))]
    settled: dict[str | None, int] = {}
    of_all = {True: 0, False: 0}  # an old one settled all its goal had read, and its session
    for one in sayings:
        settled[one.run] = one.seq
        for whose, its in ((True, one.of_goal), (False, one.of_session)):
            if one.old and its:
                of_all[whose] = one.seq
    read_at: dict[str, int] = {}
    unsaid: list[str] = []
    for run, of_goal, at in read(_READ_BY, (workspace, goal, session)):
        read_at[run] = max(at, read_at.get(run, 0))
        if at > max(of_all[bool(of_goal)], settled.get(run, 0)) and run not in unsaid:
            unsaid.append(run)
    return _Heard(sayings, read_at, unsaid)


def unsaid(read: Read, workspace: str, goal: str | None, session: str) -> bool:
    """Whether a run read prices for a goal, or in a session, and nobody said since how many
    versions it compared: a number said settles one run, as it is of one comparison."""
    return bool(_heard(read, workspace, goal, session).unsaid)


def speaks(read: Read, workspace: str, said: Said, trial: str | None = None) -> Spoken:
    """What a number said with a file, the one of `trial` where it stands already, is of and adds.

    It is of the comparison that made it, never of all that its goal or its session did. Two are of
    one comparison only where both are shown to be of one run: the run said them itself, or no
    other read prices for that goal or in that session. Then the second counts what passes the
    first. Else each counts whole, the higher reading, but for the same file's own number, given
    again with its command when nothing is owed; and it settles the oldest run that is owed one.
    """
    sayings, read_at, owed = _heard(read, workspace, said.goal, said.session)
    alone = next(iter(read_at)) if len(read_at) == 1 else None
    run, shown = said.run or alone, (said.run or alone) is not None
    if run is None and owed:
        run = owed[0]
    if run in owed:
        return Spoken(said.tried, run, shown, settles=True)
    if shown:
        since = read_at.get(str(run), 0)
        same = [
            one for one in sayings if (one.run == run and one.shown) or (one.old and run == alone)
        ]
    else:
        since = max(read_at.values(), default=0)
        same = [one for one in sayings if one.trial == trial]
    before = sum(one.counts for one in same if one.seq > since)
    return Spoken(max(0, said.tried - before), run, shown, settles=False)


__all__ = [
    "COMPARED",
    "COUNTS",
    "Said",
    "Spoken",
    "begin",
    "begun",
    "end",
    "runs",
    "speaks",
    "unsaid",
]
