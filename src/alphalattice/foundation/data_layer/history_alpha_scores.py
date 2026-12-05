"""Keyed registration of sealed Alpha score files on the existing Host log."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.history_runtime import held
from alphalattice.foundation.data_layer.log import HostLog

_EVENT: Final = "alpha_score.registered"
_SUBJECT: Final = "alpha_score_publication"
_SPEC: Final = {
    "work": False,
    "subject": _SUBJECT,
    "required": [],
    "text": "none",
    "durable": True,
}
_COMMENT: Final = "A workspace's sealed score registration or its completed legacy import."
_INDEXES: Final = (
    "CREATE INDEX IF NOT EXISTS event_alpha_score_request ON event("
    "workspace_id, json_extract(attrs, '$.request_hash')) "
    "WHERE type = 'alpha_score.registered'",
    "CREATE INDEX IF NOT EXISTS event_alpha_score_recipe ON event("
    "workspace_id, json_extract(attrs, '$.package_hash'), json_extract(attrs, '$.recipe_hash')) "
    "WHERE type = 'alpha_score.registered'",
    "CREATE INDEX IF NOT EXISTS event_alpha_score_receipt ON event("
    "workspace_id, json_extract(attrs, '$.score_hash')) "
    "WHERE type = 'alpha_score.registered'",
)
_PUBLICATIONS: Final = """
    SELECT task.task_id, json_extract(registered.attrs, '$.snapshot_hash')
    FROM event registered
    JOIN event published
      ON published.type = 'alpha_score.registered'
      AND published.workspace_id = registered.workspace_id
      AND json_extract(published.attrs, '$.score_hash') =
          json_extract(registered.attrs, '$.snapshot_hash')
    JOIN task ON task.task_id = json_extract(published.attrs, '$.task_id')
      AND task.lifecycle = 'SUCCEEDED'
    JOIN task_workspace workspace ON workspace.task_id = task.task_id
      AND workspace.workspace_id = registered.workspace_id
    JOIN workspace_task_stage_receipt receipt ON receipt.task_id = task.task_id
      AND receipt.stage_id = json_extract(published.attrs, '$.stage')
      AND json_extract(receipt.receipt_json, '$.evidence[0].content_hash') =
          json_extract(published.attrs, '$.evidence_hash')
    WHERE registered.type = 'alpha_score.registered' AND registered.workspace_id = ?
"""
_TASK_ORDER: Final = """
    ORDER BY (json_extract(published.attrs, '$.stage') <> 'publish_score_receipt'),
        task.admission_sequence NULLS FIRST, task.admitted_us, task.task_id,
        json_extract(published.attrs, '$.position')
"""


@dataclass(frozen=True, slots=True)
class FrozenScoreKeys:
    """The keys already present in one immutable score document."""

    snapshot_hash: str
    request_hash: str
    package_hash: str
    recipe_hash: str


@dataclass(frozen=True, slots=True)
class ScoreStagePublication:
    """Ordered score identities named in an exact Task's immutable stage evidence."""

    task_id: UUID
    stage: str
    evidence_hash: str
    score_hashes: tuple[str, ...]


def _prepare(log: HostLog) -> None:
    if log.lineage("event_type", _EVENT) is not None:
        return
    definition = {"family": "event_type", "name": _EVENT, "version": 1}
    text = {**definition, "spec": _SPEC, "text": _COMMENT, "status": "standard"}
    log.record(
        "definition.registered",
        ("definition", f"event_type/{_EVENT}"),
        definition,
        text=canonical(text).decode(),
        node="host",
    )


def _register(log: HostLog, workspace: str, keys: FrozenScoreKeys) -> None:
    subject = f"{workspace}:{keys.snapshot_hash}"
    prior = log.read(
        "SELECT json_extract(attrs, '$.request_hash'), json_extract(attrs, '$.package_hash'),"
        " json_extract(attrs, '$.recipe_hash') FROM event WHERE type = ? AND subject_id = ?",
        (_EVENT, subject),
    )
    axes = (keys.request_hash, keys.package_hash, keys.recipe_hash)
    if prior:
        if tuple(prior[0]) != axes:
            raise ValueError("strategy_score.publication_evidence_mismatch")
        return
    log.record(
        _EVENT,
        (_SUBJECT, subject),
        {
            "snapshot_hash": keys.snapshot_hash,
            "request_hash": keys.request_hash,
            "package_hash": keys.package_hash,
            "recipe_hash": keys.recipe_hash,
        },
        workspace=workspace,
        node="host",
    )


def _attach(log: HostLog, workspace: str, publication: ScoreStagePublication) -> None:
    for position, score_hash in enumerate(publication.score_hashes):
        subject = f"{workspace}:{publication.task_id}:{publication.evidence_hash}:{position}"
        if _marked(log, subject):
            continue
        if not _marked(log, f"{workspace}:{score_hash}"):
            raise ValueError(f"strategy_score.publication_evidence_mismatch: {score_hash}")
        log.record(
            _EVENT,
            (_SUBJECT, subject),
            {
                "score_hash": score_hash,
                "task_id": str(publication.task_id),
                "stage": publication.stage,
                "evidence_hash": publication.evidence_hash,
                "position": position,
            },
            workspace=workspace,
            node="host",
        )


def _marked(log: HostLog, subject: str) -> bool:
    return bool(
        log.read("SELECT 1 FROM event WHERE type = ? AND subject_id = ?", (_EVENT, subject))
    )


class FrozenScoreRegistrations:
    """One Host-log registration per sealed score body; the body stays in Alpha's CAS."""

    def __init__(
        self, workspace: Callable[[], str], legacy: Callable[[], Iterable[FrozenScoreKeys]]
    ) -> None:
        """Bind the registrations to one workspace and its lazy legacy score reader."""
        self._workspace = workspace
        self._legacy = legacy
        self._opened: tuple[HostLog, str] | None = None
        self._imported_tasks: tuple[HostLog, str] | None = None

    def _open(self) -> tuple[HostLog, str]:
        workspace, log = self._workspace(), held()
        if self._opened == (log, workspace):
            return log, workspace
        # Decode old files off the log guard so a large legacy import leaves heartbeats free.
        legacy = () if _marked(log, workspace) else tuple(self._legacy())
        with log.unit() as connection:
            for ddl in _INDEXES:
                connection.execute(ddl)
            if not _marked(log, workspace):
                _prepare(log)
                for keys in legacy:
                    _register(log, workspace, keys)
                log.record(_EVENT, (_SUBJECT, workspace), {}, workspace=workspace, node="host")
        self._opened = log, workspace
        return log, workspace

    def prepare(self) -> None:
        """Finish the old-file import before admitting a new publication."""
        self._open()

    def register(self, keys: FrozenScoreKeys) -> None:
        """Register a published immutable document before returning its receipt."""
        log, workspace = self._open()
        with log.unit():
            _register(log, workspace, keys)

    def for_request(self, request_hash: str) -> tuple[str, ...]:
        """Return at most two exact identities, enough for the ambiguity decision."""
        log, workspace = self._open()
        return tuple(
            row[0]
            for row in log.read(
                "SELECT json_extract(attrs, '$.snapshot_hash') FROM event"
                " WHERE type = 'alpha_score.registered' AND workspace_id = ?"
                " AND json_extract(attrs, '$.request_hash') = ? LIMIT 2",
                (workspace, request_hash),
            )
        )

    def import_task_evidence(self, legacy: Callable[[], Iterable[ScoreStagePublication]]) -> None:
        """Adopt old Tasks' exact publication references once, before a keyed history read."""
        log, workspace = self._open()
        if self._imported_tasks == (log, workspace):
            return
        marker = f"{workspace}:task-evidence"
        if not _marked(log, marker):
            publications = tuple(legacy())
            with log.unit():
                if not _marked(log, marker):
                    for publication in publications:
                        _attach(log, workspace, publication)
                    log.record(_EVENT, (_SUBJECT, marker), {}, workspace=workspace, node="host")
        self._imported_tasks = log, workspace

    def attach(self, publication: ScoreStagePublication) -> None:
        """Bind a verified stage's score references to the Task's terminal receipt."""
        if not publication.score_hashes:
            return
        log, workspace = self._open()
        with log.unit():
            _attach(log, workspace, publication)

    def published_by_recipe(
        self, package_hash: str, recipe_hashes: tuple[str, ...]
    ) -> tuple[tuple[UUID, str], ...]:
        """Read the terminal score references for a package and its named recipes."""
        if not recipe_hashes:
            return ()
        return self._published(
            " AND json_extract(registered.attrs, '$.package_hash') = ?"
            " AND json_extract(registered.attrs, '$.recipe_hash')"
            " IN (SELECT value FROM json_each(?))",
            (package_hash, canonical(recipe_hashes).decode()),
        )

    def published_by_snapshot(self, hashes: tuple[str, ...]) -> tuple[tuple[UUID, str], ...]:
        """Read terminal publication evidence for these exact bodies."""
        if not hashes:
            return ()
        _, workspace = self._open()
        return self._published(
            " AND registered.subject_id IN (SELECT value FROM json_each(?))",
            (canonical([f"{workspace}:{digest}" for digest in hashes]).decode(),),
        )

    def _published(self, clause: str, args: tuple[str, ...]) -> tuple[tuple[UUID, str], ...]:
        log, workspace = self._open()
        return tuple(
            (UUID(row[0]), row[1])
            for row in log.read(_PUBLICATIONS + clause + _TASK_ORDER, (workspace, *args))
        )
