"""What each kept array is for, and what is said of one whose body the store let go.

A use is one name of `USES`, the only list there is. The door writes it beside the array's profile,
as the tag `KEY` of its artifact, so no digest and no artifact id knows of it; a body kept before
uses were named gets its own from the document that cites it (`name_earlier`). A body has
gone when the collector recorded it (`artifact.collected`): it is neither missing nor changed, and
whoever asks for it is told so by one code, `LET_GO`, whose subject is the use.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.log import HostLog, define_in


class Use(NamedTuple):
    """One use an array is kept for."""

    words: str
    """What such a body is."""
    again: str
    """How a reader that needs one gets it once it was let go."""
    passing: bool
    """Whether one that nobody holds may go after governance's seven days: the work that made it
    makes it again. Any other names the workspace that holds it."""


TRAINING_SET: Final = "training-set"
LABEL: Final = "label"
OBSERVATION_WINDOW: Final = "observation-window"
FROZEN_OBSERVATION: Final = "frozen-observation"
FEATURE_INPUT: Final = "feature-input"
SCORE: Final = "score"
PORTFOLIO_STUDY: Final = "portfolio-study"
DOCUMENT: Final = "document"
BUILD_RECEIPTS: Final = "build-receipts"
UNKNOWN: Final = "unknown"
"""The use of a body no document tells: read as every other, never written with one."""

_FROM_BACKUP: Final = "Restore a backup taken before that day to read it."
USES: Final[Mapping[str, Use]] = {
    TRAINING_SET: Use(
        "the rows a model was fitted on", "The next fit on the same recipe makes it again.", True
    ),
    LABEL: Use(
        "the returns a model or a score was measured against",
        "The next fit or check on the same recipe makes it again.",
        True,
    ),
    OBSERVATION_WINDOW: Use(
        "a window of the workspace's daily observations",
        "The workspace's next update makes the window it needs.",
        True,
    ),
    FROZEN_OBSERVATION: Use("the observations a result was computed from", _FROM_BACKUP, False),
    FEATURE_INPUT: Use("the feature values a score was computed from", _FROM_BACKUP, False),
    SCORE: Use(
        "a score of the stocks on given days", "Run the same research again to compute it.", True
    ),
    PORTFOLIO_STUDY: Use(
        "a table a portfolio study read or made", "Run the same study again.", False
    ),
    DOCUMENT: Use("a document of the workspace", _FROM_BACKUP, False),
    BUILD_RECEIPTS: Use(
        "what a build of factor values read",
        "A build that was never recorded reads its sources again.",
        True,
    ),
    UNKNOWN: Use("an array whose use was never written down", _FROM_BACKUP, False),
}
"""Every use there is."""
WRITTEN: Final = frozenset(USES) - {UNKNOWN}
"""The uses a write may name."""

_LAYOUT_USES: Final = {
    "current/development-score-chunks": SCORE,
    "current/development-validation-chunks": LABEL,
    "current/frozen-feature-arrays": FEATURE_INPUT,
    "current/frozen-observation-arrays": FROZEN_OBSERVATION,
    "current/numerical-development-score-chunks": SCORE,
    "current/workspace-observation-history/parts": OBSERVATION_WINDOW,
    "development/campaign/prediction-surfaces": SCORE,
    "development/fixed-alpha-row-axis-lanes": SCORE,
    "development/score-aggregation/surfaces": SCORE,
    "development/simple-signed-score-value-payloads": SCORE,
}
"""What an Alpha part is kept for, where its layout alone says it: the layout, or the folder of
layouts it starts with. `current/lifecycle-arrays` says none: its writers name each part's use."""


def layout_use(layout: str) -> str | None:
    """The use a part's layout says, None where its writer or the document citing it must."""
    return next(
        (use for named, use in _LAYOUT_USES.items() if f"{layout}/".startswith(f"{named}/")), None
    )


KEY: Final = "array_use"
LET_GO: Final = "data_layer.array_collected"
_VERSION: Final = 2
"""The version of the tag's definition, whose values are USES: a change to the list is the next."""
_JOINED: Final = {BUILD_RECEIPTS: 2}
"""The version a use joined the list at, where it is not the first."""

type Read = Callable[[str, tuple[Any, ...]], list[Any]]


def admitted(use: str | None) -> str:
    """The use a write names, refused by name when it names none of `USES`."""
    if use is None or use not in WRITTEN:
        raise DataError(
            f"an array is kept for one of {', '.join(name for name in USES if name in WRITTEN)};"
            f" this write says {use or 'nothing'}",
            code="data_layer.array_use_unnamed",
        )
    return use


def registered(log: HostLog, workspace: str | None) -> None:
    """Register the list on `log`, once per version."""
    with log.unit() as con:
        for version in range(1, _VERSION + 1):  # a version follows the one before it
            define_in(
                log,
                con,
                "tag",
                KEY,
                "What an array is kept for.",
                {"values": [use for use in USES if _JOINED.get(use, 1) <= version]},
                workspace=workspace,
                version=version,
            )


def name_use(log: HostLog, artifact: str, use: str, workspace: str | None) -> None:
    """Write the use of a body kept before, unless it has it. One found no use for (`UNKNOWN`)
    that is kept again for one takes that one beside it, and is read by it (`use_of`)."""
    if use not in _named(log.read, artifact):
        registered(log, workspace)
        log.record(
            "tag.added", ("artifact", artifact), {"key": KEY, "value": use}, workspace=workspace
        )


def use_of(read: Read, artifact: str) -> str:
    """What a body is kept for: the first of `_NAMES` it is named with, `UNKNOWN` without one."""
    named = _named(read, artifact)
    return next((use for use in _NAMES if use in named), UNKNOWN)


def _named(read: Read, artifact: str) -> set[str]:
    return {
        str(value)
        for (value,) in read(
            "SELECT t.value FROM tag t JOIN definition_name d ON d.definition_id = t.key_id"
            " WHERE t.subject_kind = 'artifact' AND t.subject_id = ?"
            " AND d.family = 'tag' AND d.name = ?",
            (artifact, KEY),
        )
    }


_USE: Final = (
    "coalesce((SELECT min(u.key) FROM tag t JOIN json_each(?) u ON u.value = t.value"
    " WHERE t.subject_kind = 'artifact' AND t.subject_id = a.artifact_id AND t.key_id ="
    " (SELECT definition_id FROM definition_name WHERE family = 'tag' AND name = ?)), ?)"
)
"""`use_of` for the artifact `a` of a statement over many, as its place in `_NAMES`."""
FOR_ONE_WORK: Final = frozenset({TRAINING_SET, OBSERVATION_WINDOW})
"""The uses whose reference ends with the work they were made for: a fit, or a day's update. A
body kept for any other use beside them is held as before."""
_NAMES: Final = (*sorted(WRITTEN - FOR_ONE_WORK, key=[*USES].index), *sorted(FOR_ONE_WORK), UNKNOWN)
"""The uses in the order a body kept for more than one is read by: one that lasts before one work's,
since a backup carries that name alone, and a body it brought back as one work's would go."""
_USE_ARGS: Final = (json.dumps(_NAMES), KEY, _NAMES.index(UNKNOWN))
_ARRAYS: Final = (
    "a.type_id = (SELECT definition_id FROM definition_name"
    " WHERE family = 'artifact_type' AND name = 'array')"
)
_HELD: Final = (
    "EXISTS (SELECT 1 FROM live_ref l WHERE l.artifact_id = a.artifact_id"
    " AND l.root_kind = 'workspace' AND l.root_id = ?)"
)
"""Asked of each array the scan meets: `artifact` keeps its wide rows in its key's own order, so
following another index into it costs fifty times the scan."""


def by_use(read: Read) -> list[dict[str, Any]]:
    """The data root's arrays by what they are kept for, in the order of `USES`: how many bodies
    stand and their bytes, and how many were let go and the bytes they took. A body kept for more
    than one use counts under the one it is read by, so the bytes add up to the bodies' files."""
    rows = read(
        "SELECT use, sum(present), sum(present * size), sum(1 - present), sum((1 - present) * size)"
        f" FROM (SELECT {_USE} AS use, a.body_state = 'present' AS present,"
        " coalesce(a.size_bytes, 0) AS size"
        f" FROM artifact a WHERE {_ARRAYS}) GROUP BY use",
        _USE_ARGS,
    )
    rows = sorted(rows, key=lambda row: [*USES].index(_NAMES[row[0]]))
    return [
        {
            "use": _NAMES[use],
            "what": USES[_NAMES[use]].words,
            "bodies": bodies,
            "bytes": size,
            "let_go": gone,
            "let_go_bytes": released,
        }
        for use, bodies, size, gone, released in rows
    ]


@dataclass(frozen=True)
class LetGo:
    """A body the store let go, as a backup and a copy name it."""

    digest: str
    use: str
    artifact_id: str
    shape: str
    size_bytes: int


def held_uses(read: Read, workspace: str) -> dict[str, str]:
    """What each body the workspace holds is kept for, by its digest."""
    rows = read(
        f"SELECT a.content_digest, {_USE} FROM artifact a"
        f" WHERE {_ARRAYS} AND a.body_state = 'present' AND {_HELD}",
        (*_USE_ARGS, workspace),
    )
    return {str(digest): _NAMES[use] for digest, use in sorted(map(tuple, rows))}


_WAS_HELD: Final = (
    "EXISTS (SELECT 1 FROM event h"
    " WHERE h.subject_kind = 'artifact' AND h.subject_id = a.artifact_id AND +h.workspace_id = ?"
    " AND (h.type IN ('artifact.held', 'artifact.restored')"
    f" OR h.type = 'tag.added' AND json_extract(h.attrs, '$.key') = '{KEY}'"
    " OR h.type = 'artifact.produced' AND json_extract(h.attrs, '$.held')))"
)
"""A body's hold goes with it, so the events that held it say whose it was; and only a workspace
that holds a body, or was restored with the name of one let go, names its use."""


def was_held(read: Read, workspace: str, artifact: str) -> bool:
    """Whether the workspace ever held the body, or was told that it was let go."""
    asked = f"SELECT 1 FROM artifact a WHERE a.artifact_id = ? AND {_WAS_HELD}"
    return bool(read(asked, (artifact, workspace)))


RELEASED: Final = "artifact.released"


def held_for(read: Read, workspace: str, use: str) -> dict[str, str]:
    """The bodies the workspace holds for `use` and for no use but `FOR_ONE_WORK`: each one's
    artifact by its digest."""
    rows = read(
        "SELECT a.content_digest, a.artifact_id, json_group_array(t.value) FROM tag n"
        " JOIN live_ref l ON l.artifact_id = n.subject_id AND l.root_kind = 'workspace'"
        " AND l.root_id = ? JOIN artifact a ON a.artifact_id = l.artifact_id"
        " JOIN tag t ON t.subject_kind = 'artifact' AND t.subject_id = a.artifact_id"
        " AND t.key_id = n.key_id WHERE n.subject_kind = 'artifact' AND n.value = ?"
        " AND n.key_id = (SELECT definition_id FROM definition_name"
        " WHERE family = 'tag' AND name = ?) AND a.body_state = 'present' GROUP BY a.artifact_id",
        (workspace, use, KEY),
    )
    return {
        digest: artifact
        for digest, artifact, uses in rows
        if FOR_ONE_WORK.issuperset(json.loads(uses))
    }


def ended_since(read: Read, workspace: str, use: str, tasks: Collection[str]) -> bool:
    """Whether one of the ended `tasks` was last saved after a body held for `use` was named: its
    end may have been cut short before the reference's. An earlier version's bodies are named only
    once its Tasks have ended, so none of those is."""
    held = [*held_for(read, workspace, use).values()]
    rows = read(
        "SELECT 1 FROM event e WHERE e.type = 'task.saved' AND e.subject_id IN"
        " (SELECT value FROM json_each(?)) AND e.seq > (SELECT min(n.seq) FROM tag n"
        " WHERE n.subject_kind = 'artifact' AND n.value = ? AND n.subject_id IN"
        " (SELECT value FROM json_each(?))) LIMIT 1",
        (json.dumps([*tasks]), use, json.dumps(held)),
    )
    return bool(rows)


def release(log: HostLog, workspace: str, use: str, digests: Collection[str], reason: str) -> int:
    """End the workspace's reference to those of `digests` it holds for one work, which has ended
    for `reason`; how many. The collector takes a body seven days after its last reference."""
    with log.unit() as con:
        ended = [a for d, a in held_for(log.read, workspace, use).items() if d in digests]
        if ended and log.lineage("event_type", RELEASED) is None:
            spec = {"work": False, "subject": "artifact", "required": ["reason"], "text": "none"}
            define_in(
                log,
                con,
                "event_type",
                RELEASED,
                "The work a workspace kept an artifact's body for has ended: its live_ref goes.",
                spec | {"durable": False},
                workspace=None,
                version=1,
            )
        for artifact in ended:
            log.record(RELEASED, ("artifact", artifact), {"reason": reason}, workspace=workspace)
    return len(ended)


_RELEASED: Final = (
    "(EXISTS (SELECT 1 FROM event r WHERE r.subject_kind = 'artifact'"
    f" AND r.subject_id = a.artifact_id AND r.type = '{RELEASED}' AND +r.workspace_id = ?)"
    f" AND NOT {_HELD})"
)


def released(read: Read, workspace: str) -> set[str]:
    """The bodies whose reference the workspace ended and did not take again, by digest: standing
    their seven days, held by another, or collected. A copy it was made from brings none back."""
    rows = read(
        f"SELECT a.content_digest FROM artifact a WHERE {_ARRAYS} AND {_RELEASED}",
        (workspace, workspace),
    )
    return {digest for (digest,) in rows}


def bodies_let_go(read: Read, workspace: str | None = None) -> list[LetGo]:
    """The bodies that were let go: the data root's, or those the workspace held, whose documents
    still name them, one whose reference it ended included while the body stands."""
    which, args = "a.body_state = 'collected'", ()
    if workspace is not None:
        which = f"({which} AND {_WAS_HELD} OR {_RELEASED})"
        args = (workspace, workspace, workspace)
    rows = read(
        f"SELECT a.content_digest, {_USE}, a.artifact_id, a.shape, a.size_bytes FROM artifact a"
        f" WHERE {_ARRAYS} AND {which}",
        (*_USE_ARGS, *args),
    )
    return [LetGo(digest, _NAMES[use], *rest) for digest, use, *rest in sorted(map(tuple, rows))]


def unnamed(read: Read, workspace: str) -> dict[str, tuple[str, str | None]]:
    """The bodies the workspace holds that no write named a use for, by digest: each one's artifact,
    and the use the log itself tells, by its part's layout or its kept file's name, else None."""
    rows = read(
        "SELECT a.content_digest, a.artifact_id, (SELECT json_extract(p.shape, '$.layout')"
        " FROM event_artifact u JOIN event e ON e.seq = u.seq"
        " JOIN artifact p ON p.artifact_id = e.subject_id"
        " WHERE u.artifact_id = a.artifact_id AND u.role = 'used' LIMIT 1)"
        f" FROM artifact a WHERE {_ARRAYS} AND {_HELD}"
        " AND NOT EXISTS (SELECT 1 FROM tag t WHERE t.subject_kind = 'artifact'"
        " AND t.subject_id = a.artifact_id AND t.key_id = (SELECT definition_id"
        " FROM definition_name WHERE family = 'tag' AND name = ?))",
        (workspace, KEY),
    )
    if not rows:
        return {}
    files = {
        digest
        for (digest,) in read(
            "SELECT json_extract(attrs, '$.digest') FROM event"
            " WHERE type = 'file.kept' AND workspace_id = ?",
            (workspace,),
        )
    }
    return {
        str(digest): (
            str(artifact),
            layout_use(layout) if layout else DOCUMENT if digest in files else None,
        )
        for digest, artifact, layout in rows
    }


def name_earlier(log: HostLog, workspace: str, cited: Mapping[str, str]) -> int:
    """Name the workspace's bodies that no write named: by the log, else by `cited`, what the
    documents say of each. Returns how many; one that neither tells is left for another time."""
    with log.unit():
        found = {
            artifact: use or cited[digest]
            for digest, (artifact, use) in unnamed(log.read, workspace).items()
            if use or digest in cited
        }
        if found:
            registered(log, workspace)
            log.record_set(
                [
                    (
                        "tag.added",
                        ("artifact", artifact),
                        {"key": KEY, "value": use},
                        workspace,
                    )
                    for artifact, use in found.items()
                ],
                node="host",
            )
    return len(found)


def let_go(read: Read, artifact: str, content_digest: str) -> DataError:
    """What a reader is told of a body the store let go: what it was, that what it was made from
    stands, and the way on."""
    use = use_of(read, artifact)
    rows = read(
        "SELECT e.recorded_us FROM artifact a JOIN event e ON e.seq = a.collected_seq"
        " WHERE a.artifact_id = ?",
        (artifact,),
    )
    day = "" if not rows else f" on {_day(rows[0][0])}"
    words, again, _ = USES[use]
    return DataError(
        f"{content_digest}, {words}, was let go{day} to keep the disk small. It is neither missing"
        f" nor changed: its recipe, its axes and its hashes stand. {again}",
        code=f"{LET_GO}:{use}",
    )


def is_let_go(error: BaseException) -> bool:
    """Whether a reader refused because the body it asked for was let go."""
    return isinstance(error, DataError) and str(error.failure.code).partition(":")[0] == LET_GO


def _day(recorded_us: int) -> str:
    return (datetime.fromtimestamp(0, UTC) + timedelta(microseconds=recorded_us)).date().isoformat()


__all__ = [
    "DOCUMENT",
    "FEATURE_INPUT",
    "FOR_ONE_WORK",
    "FROZEN_OBSERVATION",
    "KEY",
    "LABEL",
    "LET_GO",
    "OBSERVATION_WINDOW",
    "PORTFOLIO_STUDY",
    "RELEASED",
    "SCORE",
    "TRAINING_SET",
    "UNKNOWN",
    "USES",
    "WRITTEN",
    "LetGo",
    "Use",
    "admitted",
    "bodies_let_go",
    "by_use",
    "held_for",
    "held_uses",
    "is_let_go",
    "layout_use",
    "let_go",
    "name_earlier",
    "name_use",
    "registered",
    "release",
    "released",
    "unnamed",
    "use_of",
    "was_held",
]
