"""A workspace's Panels, named on the log: the tables of factors its models and strategies read.

A Panel's rows stand in the lake. Here stand its name, what it was made from, what proves it, and
which one is in use. The commit that puts the last of its rows in the lake carries the event that
names it, so a start after a stop between the two tells it (`store.repair`). Only then is it put in
use, by one event for a market profile. Its snapshot, the document that lists its parts, is told as
it is published, and again as it is replaced, refused, or found without its files.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.artifacts import (
    PANEL_LIFECYCLES,
    ArtifactResolver,
    feature_panel_lifecycles,
)
from alphalattice.control.workspace_runtime.named_files import NamedFiles
from alphalattice.foundation.data_layer import history_runtime
from alphalattice.foundation.data_layer.history_runtime import held, opened_log
from alphalattice.foundation.data_layer.list_updates import LATEST, Dated, Forms, tell
from alphalattice.foundation.data_layer.log import HostLog, define_in, envelope
from alphalattice.foundation.data_layer.named_files import FolderFiles, KeptFiles, named_files

ACTIVE: Final = "ACTIVE"
SUPERSEDED: Final = "SUPERSEDED"
QUARANTINED: Final = "QUARANTINED"
AVAILABLE: Final = "AVAILABLE"
REPLACED: Final = "replaced_by_newer_snapshot"
NOT_IN_USE: Final = "not_current_active_panel"
_DURABLE: Final = {"durable": True}
_MADE_FROM: Final = [
    "manifest_revision",
    "sector_revision",
    "catalog_hash",
    "spy_revision",
    "policy_hash",
]
EVENTS: Final[Forms] = {
    "feature_panel.built": (
        "A Panel's rows stand in the lake: what it was made from, its digests and its admission.",
        {
            "subject": "feature_panel",
            "required": ["market_profile", *_MADE_FROM, "panel_binding_hash", "panel_content_hash"],
        }
        | _DURABLE,
    ),
    "feature_panel.activated": (
        "A Panel is the one in use for a market.",
        {"subject": "feature_panel_in_use", "required": _MADE_FROM} | _DURABLE,
    ),
    "feature_panel.published": (
        "The document that lists a Panel's parts was published.",
        {
            "subject": "feature_panel_snapshot",
            "required": ["panel_content_hash", "manifest_uri", "metadata_hash", "state"],
        }
        | _DURABLE,
    ),
    "feature_panel.moved": (
        "A published Panel was replaced, or refused for use.",
        {"subject": "feature_panel_snapshot", "required": ["state"]} | _DURABLE,
    ),
    "feature_panel.files_checked": (
        "Whether the files of a published Panel stand, or were let go by a plan.",
        {"subject": "feature_panel_snapshot", "required": ["files"]} | _DURABLE,
    ),
}
"""Each event of a Panel: what it says, and its form."""

_EPOCH: Final = datetime.fromtimestamp(0, UTC).replace(tzinfo=None)


def micros(moment: datetime) -> int:
    """A moment in microseconds; one without a zone is in UTC, as the workspace's store keeps it."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    return (moment - _EPOCH) // timedelta(microseconds=1)


def moment(us: int | None) -> datetime | None:
    """The moment of so many microseconds, in UTC and without a zone."""
    return None if us is None else _EPOCH + timedelta(microseconds=us)


def _day(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)


def said(facts: Mapping[str, object]) -> dict[str, Any]:
    """What an event says of these facts: a day as its text, a moment in microseconds under a name
    that says so, and nothing of one that is not known."""
    told: dict[str, Any] = {}
    for name, value in facts.items():
        if isinstance(value, datetime):
            told[f"{name.removesuffix('_at')}_us"] = micros(value)
        elif isinstance(value, date):
            told[name] = value.isoformat()
        elif value is not None:
            told[name] = value
    return told


_IN_USE: Final = (
    "SELECT market_profile, activated_us, attrs FROM feature_panel_in_use"
    " JOIN event ON seq = activated_seq WHERE feature_panel_in_use.workspace_id = ?1"
    " AND (?2 IS NULL OR market_profile = ?2) ORDER BY market_profile"
)
_IN_USE_THEN: Final = (
    "SELECT subject_id, occurred_us, attrs FROM event WHERE +workspace_id = ?1"
    " AND type = 'feature_panel.activated' AND subject_id = ?2 AND occurred_us <= ?3"
    " ORDER BY occurred_us DESC, seq DESC LIMIT 1"
)
_SNAPSHOTS: Final = (
    "SELECT snapshot_hash, state, reason, files, eviction_plan_hash, manifest_uri, metadata_hash,"
    " panel_binding_hash, panel_content_hash, as_of_session, knowledge_cutoff_us,"
    " temporal_identity_hash, published_us, moved_us FROM feature_panel_snapshot"
    " WHERE workspace_id = ?1 AND published_us <= ?2 ORDER BY snapshot_hash"
)
_SNAPSHOT_FIELDS: Final = (
    *("snapshot_hash", "state", "reason", "files", "eviction_plan_hash", "manifest_uri"),
    *("metadata_hash", "panel_binding_hash", "panel_content_hash", "as_of_session"),
    *("knowledge_cutoff_us", "temporal_identity_hash", "published_us", "moved_us"),
)
_SAME: Final = (
    *("panel_binding_hash", "panel_content_hash", "as_of_session"),
    *("knowledge_cutoff_us", "temporal_identity_hash"),
)
"""What a snapshot and the Panel in use are the same by, each known of both."""

type Read = Any
type Snapshot = dict[str, Any]


def _published(rows: Sequence[Sequence[Any]]) -> list[Snapshot]:
    return [dict(zip(_SNAPSHOT_FIELDS, row, strict=True)) for row in rows]


def _is(snapshot: Snapshot, panel: Mapping[str, Any]) -> bool:
    return all(snapshot[n] is not None and snapshot[n] == panel.get(n) for n in _SAME)


def lifecycles(snapshots: Sequence[Snapshot]) -> tuple[dict[str, object], ...]:
    """How each snapshot stands, in the words a research input's own copy of them is sealed in."""
    return tuple(
        {
            "snapshot_hash": one["snapshot_hash"],
            "lifecycle": one["state"],
            "reason": one["reason"],
            "physical_availability": one["files"],
            "eviction_plan_hash": one["eviction_plan_hash"],
        }
        for one in snapshots
    )


def _stand(workspace_id: str | None) -> bytes | None:
    """How a workspace's snapshots stand, as a document worked out from the log as it is read; None
    where it published none."""
    found = [] if workspace_id is None else Panels(workspace_id).snapshots()
    return feature_panel_lifecycles(lifecycles(found)) if found else None


class _KeptPanels(KeptFiles):
    """A workspace's Panel documents on the log, and how its snapshots stand beside them."""

    def read(self, name: str) -> bytes | None:
        """The document's bytes, proved; None when it is not kept, or no Panel was published."""
        return super().read(name) if name != PANEL_LIFECYCLES else _stand(self.workspace_id)


class _FolderPanels(FolderFiles):
    """Panel documents in a folder. How the snapshots stand is on the log where it knows the
    workspace this is, and else in the folder, as in a store no upgrade has brought over."""

    def __init__(self, root: Path, workspace: Path) -> None:
        super().__init__(root)
        self.workspace = workspace

    def read(self, name: str) -> bytes | None:
        """The document's bytes, or None when it does not exist."""
        if name == PANEL_LIFECYCLES:
            told = _stand(history_runtime.kept_file_workspace(self.workspace))
            if told is not None:
                return told
        return super().read(name)


def panel_files(root: Path, place: Path, unmoved: Callable[[Path], bool]) -> NamedFiles:
    """The files of the Panel store at `root` (`named_files.named_files`)."""
    found = named_files(root, place, unmoved)
    if isinstance(found, KeptFiles):
        return _KeptPanels(found.workspace_id, found.prefix)
    if type(found) is FolderFiles and root.parts[-len(place.parts) :] == place.parts:
        return _FolderPanels(root, root.parents[len(place.parts) - 1])
    return found


@dataclass(frozen=True, slots=True)
class Panels(Dated):
    """The Panels of one workspace."""

    def in_use(self, market_profile: str) -> dict[str, Any] | None:
        """What the Panel in use for a market was told by, with its hour, `activated_us`."""
        rows = (
            self._read(_IN_USE, market_profile)
            if self.cutoff_us == LATEST
            else self._read(_IN_USE_THEN, market_profile, self.cutoff_us)
        )
        return next(
            (json.loads(told) | {"market_profile": m, "activated_us": at} for m, at, told in rows),
            None,
        )

    def snapshots(self) -> list[Snapshot]:
        """Every published snapshot, by its hash, as it stands; in a copy, as it stood."""
        found = _published(self._read(_SNAPSHOTS, self.cutoff_us))
        if self.cutoff_us == LATEST:
            return found
        return [
            one | {"state": ACTIVE, "reason": None}
            if one["moved_us"] > self.cutoff_us and one["state"] == SUPERSEDED
            else one
            for one in found
        ]

    def of_the_one_in_use(self, panel: Mapping[str, Any]) -> Snapshot | None:
        """The snapshot of the Panel in use, where it is published and stands: the newest."""
        stands = [s for s in self.snapshots() if s["state"] == ACTIVE and _is(s, panel)]
        return max(stands, key=lambda s: (s["published_us"], s["snapshot_hash"]), default=None)

    def served_by(self, snapshot_hash: str, *, to_be_read: bool) -> list[str]:
        """The markets whose Panel in use this snapshot is of, where it is one to be read or,
        with `to_be_read` false, where it is not."""
        for one in self.snapshots():
            if one["snapshot_hash"] == snapshot_hash and (one["state"] == ACTIVE) == to_be_read:
                used = self._read(_IN_USE, None)
                return [str(market) for market, _at, told in used if _is(one, json.loads(told))]
        return []

    def begun_hours(self) -> tuple[int, ...]:
        """When each build of a Panel began, in microseconds: a factor row an earlier build wrote
        was published by then."""
        rows = self._read(
            "SELECT DISTINCT began_us FROM feature_panel WHERE workspace_id = ?1"
            " AND began_us <= ?2",
            self.cutoff_us,
        )
        return tuple(sorted(int(at) for (at,) in rows))

    def _log(self) -> tuple[HostLog, str]:
        if self.workspace_id is None:
            raise DataError(
                "the log knows no workspace by this folder; open it once with its Host",
                code="history.workspace_unknown",
            )
        opened = opened_log()
        return (opened[0] if opened is not None else held()), self.workspace_id

    def named(
        self, receipt_hash: str, facts: Mapping[str, object], *, began: datetime
    ) -> dict[str, Any]:
        """The event that names a built Panel, its type registered, for the lake's commit of its
        last rows to carry (`StorePort.telling`)."""
        log, workspace_id = self._log()
        words, form = EVENTS["feature_panel.built"]
        with log.unit() as connection:
            spec = {"work": False} | form
            define_in(
                *(log, connection, "event_type", "feature_panel.built", words, spec),
                workspace=workspace_id,
            )
        return envelope(
            "feature_panel.built",
            (str(form["subject"]), receipt_hash),
            said(facts),
            workspace=workspace_id,
            node="maintenance",
            occurred_us=micros(began),
        )

    @contextmanager
    def telling(self) -> Iterator[Telling]:
        """One step of a Panel's life: what it tells is on the log whole, or not at all."""
        log, workspace_id = self._log()
        with log.unit() as connection:
            yield Telling(log, connection, workspace_id)


@dataclass(frozen=True, slots=True)
class SealedPanel(Panels):
    """A research input's own Panel, in its sealed document's words: the only one its copy has,
    whichever its workspace uses since."""

    document: Mapping[str, Any] = MappingProxyType({})
    """Empty where the copy has none."""

    def _said(self) -> dict[str, Any]:
        names = (*_SAME, "history_start")
        hour = micros(datetime.fromisoformat(self.document["knowledge_cutoff_at"]))
        return {name: self.document.get(name) for name in names} | {"knowledge_cutoff_us": hour}

    def in_use(self, market_profile: str) -> dict[str, Any] | None:
        """What it was made from, in use from its own hour."""
        if not self.document:
            return None
        said, lineage = self._said(), self.document["safe_summary"]["lineage"]
        made_from = {name: lineage.get(name) for name in _MADE_FROM}
        used = {"market_profile": market_profile, "activated_us": said["knowledge_cutoff_us"]}
        return said | made_from | used

    def snapshots(self) -> list[Snapshot]:
        """It alone, as it was published; its bytes' digest is the workspace's to say."""
        if not self.document:
            return []
        said, name = self._said(), str(self.document["snapshot_hash"])
        hour = said["knowledge_cutoff_us"]
        stands = {"state": ACTIVE, "reason": None, "files": AVAILABLE, "eviction_plan_hash": None}
        uri = ArtifactResolver.feature_panel_manifest_uri(name)
        named = {"snapshot_hash": name, "manifest_uri": uri, "metadata_hash": None}
        return [said | stands | named | {"published_us": hour, "moved_us": hour}]


@dataclass(frozen=True, slots=True)
class Telling:
    """What one step tells, in the log's open unit."""

    log: HostLog
    connection: sqlite3.Connection
    workspace_id: str

    def _tell(self, type_: str, subject: str, facts: Mapping[str, object], at: datetime) -> None:
        tell(
            *(self.log, self.connection, EVENTS, self.workspace_id, type_, subject, said(facts)),
            occurred_us=micros(at),
        )

    def _in_use(self) -> list[tuple[str, dict[str, Any]]]:
        rows = self.log.read(_IN_USE, (self.workspace_id, None))
        return [(str(market), json.loads(told)) for market, _at, told in rows]

    def snapshots(self) -> list[Snapshot]:
        """Every published snapshot as it stands now."""
        return _published(self.log.read(_SNAPSHOTS, (self.workspace_id, LATEST)))

    def _move(self, one: Snapshot, state: str, reason: str, at: datetime) -> None:
        if (one["state"], one["reason"]) != (state, reason):
            told = {"state": state, "reason": reason}
            self._tell("feature_panel.moved", one["snapshot_hash"], told, at)

    def activate(self, market_profile: str, facts: Mapping[str, object], at: datetime) -> None:
        """Put a built Panel in use for a market, in place of the one before it."""
        self._tell("feature_panel.activated", market_profile, facts, at)

    def publish(self, snapshot_hash: str, facts: Mapping[str, object], at: datetime) -> None:
        """Say that a Panel's document stands. It is the one to read where the Panel is in use;
        those it replaces, and any other that no Panel in use names, are so no more."""
        standing = {one["snapshot_hash"]: one for one in self.snapshots()}
        used = [panel for _market, panel in self._in_use()]
        mine = {name: None for name in _SNAPSHOT_FIELDS} | said(facts)
        held_ = standing.pop(snapshot_hash, None)
        if held_ is not None and held_["panel_binding_hash"] is not None:
            mine["panel_binding_hash"] = held_["panel_binding_hash"]
        state, reason = (
            (ACTIVE, None) if any(_is(mine, p) for p in used) else (SUPERSEDED, NOT_IN_USE)
        )
        if held_ is not None and held_["state"] == QUARANTINED:
            state, reason = QUARANTINED, held_["reason"]
        now = (state, reason, AVAILABLE, None)
        if held_ is None or now != tuple(
            held_[n] for n in ("state", "reason", "files", "eviction_plan_hash")
        ):
            told = dict(facts) | {"state": state, "reason": reason}
            self._tell("feature_panel.published", snapshot_hash, told, at)
        for one in standing.values():
            if (
                one["panel_binding_hash"] == mine["panel_binding_hash"]
                and one["state"] != QUARANTINED
            ):
                self._move(one, SUPERSEDED, REPLACED, at)
            elif one["state"] == ACTIVE and not any(_is(one, panel) for panel in used):
                self._move(one, SUPERSEDED, NOT_IN_USE, at)

    def retire_unused(self, at: datetime) -> None:
        """Say of every snapshot to be read that no Panel in use names, that it is not any more."""
        used = [panel for _market, panel in self._in_use()]
        for one in self.snapshots():
            if one["state"] == ACTIVE and not any(_is(one, panel) for panel in used):
                self._move(one, SUPERSEDED, NOT_IN_USE, at)

    def move(self, snapshot_hash: str, state: str, reason: str, at: datetime) -> None:
        """Retire a published snapshot, or refuse it for use.

        Raises:
            KeyError: No such snapshot was published.
            ValueError: It is refused, and stays so.
        """
        found = next((s for s in self.snapshots() if s["snapshot_hash"] == snapshot_hash), None)
        if found is None:
            raise KeyError(f"unknown feature panel snapshot: {snapshot_hash}")
        if found["state"] == QUARANTINED and state == SUPERSEDED:
            raise ValueError("a quarantined snapshot cannot be downgraded to superseded")
        self._move(found, state, reason, at)

    def checked(self, snapshot_hash: str, files: str, plan_hash: str | None, at: datetime) -> None:
        """Say whether a snapshot's files stand, where that is not what stands already."""
        found = next((s for s in self.snapshots() if s["snapshot_hash"] == snapshot_hash), None)
        if found is not None and (found["files"], found["eviction_plan_hash"]) != (
            files,
            plan_hash,
        ):
            told = {"files": files, "eviction_plan_hash": plan_hash}
            self._tell("feature_panel.files_checked", snapshot_hash, told, at)


__all__ = [
    "ACTIVE",
    "AVAILABLE",
    "EVENTS",
    "NOT_IN_USE",
    "QUARANTINED",
    "REPLACED",
    "SUPERSEDED",
    "Panels",
    "SealedPanel",
    "Snapshot",
    "Telling",
    "lifecycles",
    "micros",
    "moment",
    "panel_files",
    "said",
]
