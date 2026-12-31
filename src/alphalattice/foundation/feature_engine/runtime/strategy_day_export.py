"""A span of strategy days written to a folder, for research with the person's own tools.

The folder holds what a strategy's file is given on each of its days, and `about.json` says which
version of each input the days were read from. It ends a year before the last session the
workspace holds: that year judges a file once, so no table that shows it is handed out. The span
is marked in the machine's log as the folder takes its name, and a folder stands while its mark
does, since a try made outside a judge is counted by nobody. A stopped export leaves only a hidden
folder, removed by the next.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.arrays import write_parquet_file
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    RETURNS,
    DayRevisions,
    StrategyDay,
    closed_sessions,
    sessions_held,
    strategy_days,
)
from alphalattice.kernel.files import rename_folder

if TYPE_CHECKING:
    import pyarrow as pa

    from alphalattice.control.task_control.strategy_day import DayTable, FloatArray
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

EXPORTED: Final = "strategy_days.exported"
"""The event an export records: a span an agent may have tried files on outside a judge."""
_SPEC: Final = {
    "work": False,
    "subject": "workspace",
    "required": ["first", "last", "known_us"],
    "text": "none",
    "durable": True,
}
_PART: Final = 64
"""Days in one file of a table: what an export holds at once."""


def open_until(last_session: date) -> date:
    """The last day a table made for research may show: a year before the last session held."""
    try:
        return last_session.replace(year=last_session.year - 1)
    except ValueError:  # a leap day
        return last_session.replace(year=last_session.year - 1, day=28)


def export_days(
    workspace: Path,
    catalog: FeatureCatalog,
    *,
    first: date,
    last: date,
    now_us: int,
    lived: Mapping[date, int],
) -> dict[str, Any]:
    """Write every session from `first` through `last` to a folder of the workspace's output, and
    say where it is.

    Raises:
        DataError: The span is empty or reaches the year kept shut, or a day cannot be read as
            it was known; nothing is left under the export's name.
    """
    shut_after = open_until(sessions_held(workspace)[1])
    if last > shut_after:
        raise DataError(
            "the last year is held back for a strategy's test, so an export ends by "
            f"{shut_after.isoformat()}",
            code="strategy_days.year_kept_shut",
        )
    days = closed_sessions(first, last, known_us=now_us) if first <= last else ()
    if not days:
        raise DataError(
            f"no session lies between {first.isoformat()} and {last.isoformat()}",
            code="strategy_days.span_empty",
        )
    read = strategy_days(workspace, catalog, days, now_us=now_us, lived=lived)
    return publish_days(workspace / "output" / "strategy-days", days, read, now_us=now_us)


def publish_days(
    folder: Path, days: tuple[date, ...], read: Iterator[StrategyDay], *, now_us: int
) -> dict[str, Any]:
    """Write `days`, as `read` gives them, to a folder of their own under `folder`. It has its
    name only once it is whole, and a folder that cannot have it leaves no mark on the machine's
    log. A failure after that takes the folder away again, unless its mark stands."""
    made = datetime.fromtimestamp(0, UTC) + timedelta(microseconds=now_us)
    target = folder / f"{days[0]:%Y%m%d}-{days[-1]:%Y%m%d}-{made:%Y%m%dT%H%M%S}"
    staged = folder / f".{target.name}.partial"
    folder.mkdir(parents=True, exist_ok=True)
    for left in list(folder.iterdir()):
        if left.name.startswith(".") and left.name.endswith(".partial"):
            shutil.rmtree(left)
    staged.mkdir()
    try:
        about = _write(staged, days, read)
        (staged / "about.json").write_text(json.dumps(about, indent=1), encoding="utf-8")
        with _marked(days, now_us):
            rename_folder(staged, target)
    except BaseException:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)
        elif not _mark_stands(days, now_us):  # the name is this export's own by now
            shutil.rmtree(target, ignore_errors=True)
        raise
    counted = ("first", "last", "sessions", "names", "factors", "bytes")
    return {"folder": str(target)} | {name: about[name] for name in counted}


def was_exported(first: date, last: date) -> bool:
    """Whether this machine's log knows a day between the two to have been handed out."""
    opened = history.opened_log()
    return opened is not None and bool(
        opened[0].read(
            "SELECT 1 FROM event WHERE type = ? AND json_extract(attrs, '$.first') <= ?"
            " AND json_extract(attrs, '$.last') >= ? LIMIT 1",
            (EXPORTED, last.isoformat(), first.isoformat()),
        )
    )


def export_record(log: HostLog, workspace: str, first: date, last: date) -> tuple[date, str] | None:
    """The latest record of a strategy-days export overlapping a workspace's held dates."""
    rows = log.read(
        "SELECT occurred_us, event_id FROM event WHERE type = ? AND subject_id = ?"
        " AND json_extract(attrs, '$.first') <= ? AND json_extract(attrs, '$.last') >= ?"
        " ORDER BY seq DESC LIMIT 1",
        (EXPORTED, workspace, last.isoformat(), first.isoformat()),
    )
    if not rows:
        return None
    at, identity = rows[0]
    return datetime.fromtimestamp(at // 1_000_000, UTC).date(), str(identity)


@contextmanager
def _marked(days: tuple[date, ...], now_us: int) -> Iterator[None]:
    """Record on the machine's log that the span was handed out, unless the block fails."""
    history.define("event_type", EXPORTED, "A span of strategy days was exported.", _SPEC)
    opened = history.opened_log()
    if opened is None:
        raise DataError(
            "the machine's history is not open, so an export cannot be marked",
            code="strategy_days.history_not_open",
        )
    with opened[0].unit():
        history.record(EXPORTED, ("workspace", opened[1]), _span(days, now_us))
        yield


def _span(days: tuple[date, ...], now_us: int) -> dict[str, Any]:
    return {"first": days[0].isoformat(), "last": days[-1].isoformat(), "known_us": now_us}


def _mark_stands(days: tuple[date, ...], now_us: int) -> bool:
    """Whether the log holds this export's mark: a mark can be written and the sync after it
    fail. A log closed since cannot say that it does not."""
    opened = history.opened_log()
    if opened is None:
        return True
    held = "SELECT attrs FROM event WHERE type = ? AND subject_id = ?"
    marks = opened[0].read(held, (EXPORTED, opened[1]))
    return any(json.loads(mark["attrs"]) == _span(days, now_us) for mark in marks)


def _write(folder: Path, days: tuple[date, ...], read: Iterator[StrategyDay]) -> dict[str, Any]:
    """The days' three tables, and what `about.json` says of them."""
    versions: list[dict[str, Any]] = []
    names: set[str] = set()
    factors = size = 0
    shown = _Shown(len(days))
    for part in batched(read, _PART, strict=False):
        tables = [day.table for day in part]
        for day in part:
            session = day.table.day.isoformat()
            version = _version(day.revisions)
            if versions and versions[-1]["read"] == version:
                versions[-1]["last"] = session
            else:
                versions.append({"first": session, "last": session, "read": version})
            names.update(day.table.names)
        factors = len(tables[0].factor_ids)
        name = f"{tables[0].day:%Y%m%d}.parquet"
        for kind, table in _tables(tables, shown).items():
            (folder / kind).mkdir(exist_ok=True)
            write_parquet_file(folder / kind / name, table)
            size += (folder / kind / name).stat().st_size
    return {
        "first": days[0].isoformat(),
        "last": days[-1].isoformat(),
        "sessions": len(days),
        "names": len(names),
        "factors": factors,
        "bytes": size,
        "tables": {
            "factors": "A row for each day and each name on the list that day: its sector and its"
            " factor values at the close. A missing value is empty. A factor made from returns is"
            " made from log returns.",
            "ranks": "The same rows, with each factor's place from 0 to 1 inside the name's sector"
            " that day, by size alone; empty where the sector has fewer than five names.",
            "returns": "Each name's simple return close to close, dividends included. A day knows"
            f" the {RETURNS} sessions up to its own; `from_day` is the first day that knew the row,"
            " and a later row of one session and name corrects the one before it.",
        },
        "days": versions,
    }


def _version(revisions: DayRevisions) -> dict[str, Any]:
    known = datetime.fromtimestamp(0, UTC) + timedelta(microseconds=revisions.known_us)
    how = "as the workspace knew it then" if revisions.lived else "from the history as fetched"
    return asdict(revisions) | {"known_at": known.isoformat(), "how": how}


def _tables(days: Sequence[DayTable], shown: _Shown) -> dict[str, pa.Table]:
    """The days as rows, by table."""
    import pyarrow as pa  # lazy: an export alone writes these files

    axis = {
        "day": pa.array(np.repeat([day.day for day in days], [len(day.names) for day in days])),
        "name": pa.array([name for day in days for name in day.names]),
    }
    sectors = pa.array([sector for day in days for sector in day.sectors], pa.string())

    def columns(name: str) -> dict[str, pa.Array]:
        block: FloatArray = np.concatenate([getattr(day, name) for day in days])
        return {
            factor: pa.array(block[:, lane], from_pandas=True)
            for lane, factor in enumerate(days[0].factor_ids)
        }

    return {
        "factors": pa.table(axis | {"sector": sectors} | columns("factors")),
        "ranks": pa.table(axis | columns("ranks")),
        "returns": pa.concat_tables([shown.new(day) for day in days]),
    }


class _Shown:
    """The returns the days so far have shown, so each is written once, and again only when a
    later day knew another value."""

    def __init__(self, days: int) -> None:
        self.rows: dict[date, int] = {}
        self.columns: dict[str, int] = {}
        self.values: FloatArray = np.full((RETURNS + days, 0), np.nan)

    def new(self, table: DayTable) -> pa.Table:
        """The day's returns no earlier day showed as they are."""
        import pyarrow as pa  # lazy: an export alone writes these files

        rows = [self.rows.setdefault(session, len(self.rows)) for session in table.sessions]
        columns = [self.columns.setdefault(name, len(self.columns)) for name in table.names]
        if len(self.columns) > self.values.shape[1]:
            wider = np.full((len(self.values), 2 * len(self.columns)), np.nan)
            wider[:, : self.values.shape[1]] = self.values
            self.values = wider
        block = np.ix_(rows, columns)
        shown = self.values[block]
        new = (table.returns != shown) & ~(np.isnan(table.returns) & np.isnan(shown))
        self.values[block] = table.returns
        at, name = np.nonzero(new)
        return pa.table(
            {
                "session": pa.array(np.asarray(table.sessions, dtype="datetime64[D]")[at]),
                "name": pa.array(np.asarray(table.names, dtype=object)[name], pa.string()),
                "return": pa.array(table.returns[at, name], from_pandas=True),
                "from_day": pa.repeat(pa.scalar(table.day), len(at)),
            }
        )


__all__ = ["EXPORTED", "export_days", "open_until", "publish_days", "was_exported"]
