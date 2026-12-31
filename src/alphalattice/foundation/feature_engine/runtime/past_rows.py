"""The factor rows and sectors a workspace held at an earlier moment.

The store keeps each row's newest values. A row written since the moment is computed again from
the prices and actions the machine's market history held then, under the receipt its own build
recorded: the same source window, whose inputs must hash to the ones the receipt names. A row
that cannot be given back so is refused by name; today's value never stands in for it. A row and
its receipt carry the time their build began, so a build counts from the first record that shows
it done (`builds`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import date
from itertools import groupby, product
from operator import itemgetter
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

import numpy as np
import pyarrow.compute as pc

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.feature_engine.panels.materialization_identity import (
    feature_source_values_hash,
)
from alphalattice.foundation.feature_engine.producers.base_materializer import (
    _REQUIRED_COLUMNS,
    BaseFeatureMaterializer,
)
from alphalattice.foundation.feature_engine.producers.cross_section import (
    SectorNeutralPanelMaterializer,
)
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    default_extension_kernel_registry,
)
from alphalattice.foundation.feature_engine.producers.preprocessing.robust_cross_section import (
    allows_missing_source_rows,
)
from alphalattice.foundation.feature_engine.producers.reference_data import MarketReference
from alphalattice.foundation.feature_engine.runtime.service import (
    catalog_reads_as_traded,
    feature_source_frame,
)
from alphalattice.foundation.feature_engine.storage.contracts import FeatureSourceWindow
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureSourceInputs,
    FeatureStateRepository,
)
from alphalattice.foundation.feature_engine.storage.value_store import (
    FeatureValueStore,
    builds_of,
    receipts_of,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa
    from numpy.typing import NDArray

    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent

type Written = Mapping[tuple[str, str], tuple[date, ...]]
"""Sessions by listing and by the catalog part whose rows they are."""


class Builds(NamedTuple):
    """Each span of sessions a factor build wrote, with the build's times in microseconds."""

    began: NDArray[np.int64]
    published: NDArray[np.int64]
    first: NDArray[np.datetime64]
    last: NDArray[np.datetime64]


class ReadAt(NamedTuple):
    """The moment each session is read at, in microseconds, and the builds that say so: read once
    for a list and handed on to whoever reads more of the same sessions."""

    known: Mapping[date, int]
    made: Builds


def builds(
    database: Path,
    now_us: int,
    *,
    published: Sequence[int],
    panels: Sequence[int],
    of: tuple[Collection[str], Collection[str]] | None = None,
) -> Builds:
    """The completed factor builds of the workspace in `database`; `of` these catalog parts, by
    their hashes, and these listings alone where they are given. One was published by the first
    data update to complete, or the first panel to begin, after it began; one no record shows done
    counts as published now. `published` holds the hours its updates completed
    (`list_updates.published_hours`), and `panels` those its panels began (`Panels.begun_hours`)."""
    if of is None:
        spans = [(one.began_us, *span) for one in builds_of(database) for span in one.spans]
    else:
        parts, listings = of
        columns = ("part", "listing_id", "first_session", "last_session")
        told = receipts_of(database, listings, columns=columns)
        told = told.filter(pc.field("part").isin(sorted(parts)))
        rows = told.group_by(["began_us", "first_session", "last_session"]).aggregate([])
        names = ("began_us", "first_session", "last_session")
        spans = list(
            zip(*(rows[name].to_numpy(zero_copy_only=False) for name in names), strict=True)
        )
    spans = sorted(spans)
    began, first, last = (
        np.asarray([span[at] for span in spans], dtype=kind)
        for at, kind in enumerate((np.int64, "datetime64[D]", "datetime64[D]"))
    )
    shown = np.minimum(
        _next(np.sort(np.asarray(published, dtype=np.int64)), began, "left", now_us),
        _next(np.sort(np.asarray(panels, dtype=np.int64)), began, "right", now_us),
    )
    return Builds(began, np.maximum(began, shown), first, last)


def _next(
    ends: NDArray[np.int64], began: NDArray[np.int64], side: Literal["left", "right"], none: int
) -> NDArray[np.int64]:
    """The first of the rising `ends` after each beginning, one at it included from the `left`;
    `none` where there is none."""
    return np.append(ends, none).astype(np.int64)[np.searchsorted(ends, began, side=side)]


def written_since(
    values: FeatureValueStore,
    *,
    parts: Collection[str],
    listing_ids: Collection[str],
    known: Mapping[date, int],
    made: Builds,
    now_us: int,
) -> dict[int, Written]:
    """The rows of `known`'s sessions, by these catalog parts, published after the moment each was
    known at, in microseconds, by that moment."""
    began = {one.event_id: one.began_us for one in builds_of(values.database)}
    shown = dict(zip(made.began.tolist(), made.published.tolist(), strict=True))
    axis = np.asarray(sorted(known), dtype="datetime64[D]")
    moments = np.asarray([known[day] for day in axis.tolist()], dtype=np.int64)
    with values.reading() as rows:
        query = (
            rows.of_parts(sorted(parts), sorted(listing_ids), (axis[0].item(), axis[-1].item()))
            if rows is not None and len(axis)
            else None
        )
        if rows is None or query is None:
            return {}
        held = rows.cursor.sql(query).fetchnumpy()
    days = held["session_date"].astype("datetime64[D]")
    at = np.minimum(np.searchsorted(axis, days), len(axis) - 1)
    names, own = np.unique(held["build"].astype(str), return_inverse=True)
    wrote = [began[name] for name in names.tolist()]
    done = np.asarray([shown.get(us, max(us, now_us)) for us in wrote], dtype=np.int64)
    later = (axis[at] == days) & (done[own] > moments[at])
    named = (held[name][later].tolist() for name in ("listing_id", "part"))
    return _by_moment(zip(moments[at][later].tolist(), *named, days[later].tolist(), strict=True))


def _by_moment(rows: Iterable[tuple[int, str, str, date]]) -> dict[int, Written]:
    """Rows, each a moment, listing, part and session, as the sessions of each, all in order."""
    written: dict[int, dict[tuple[str, str], tuple[date, ...]]] = {}
    for (known_us, listing, part), of_one in groupby(sorted(set(rows)), key=itemgetter(0, 1, 2)):
        written.setdefault(known_us, {})[listing, part] = tuple(day for *_, day in of_one)
    return {**written}


def holds_rows(values: FeatureValueStore) -> bool:
    """Whether the workspace reads any factor row: a restored one has none until it is prepared."""
    with values.reading() as rows:
        return rows is not None and rows.any()


def rows_held(
    values: FeatureValueStore,
    *,
    listings: Sequence[str],
    parts: Sequence[str],
    known: Mapping[date, int],
    now_us: int,
    made: Builds,
) -> NDArray[np.bool_]:
    """On which of `known`'s sessions, which rise, each listing had its factor rows of every
    catalog part, as the workspace held them at the session's own moment, by the builds `made`."""
    axis = np.asarray(list(known), dtype="datetime64[D]")
    row, lane = ({name: at for at, name in enumerate(names)} for names in (listings, parts))
    held = np.zeros((len(parts), len(listings), len(axis)), dtype=np.bool_)

    def mark(written: Mapping[tuple[str, str], Any], *, there: bool) -> None:
        for (listing, part), sessions in written.items():
            if part in lane:  # another catalog's are none of these
                on = np.isin(axis, np.asarray(sessions, dtype="datetime64[D]"))
                held[lane[part], row[listing], on] = there

    if not holds_rows(values):
        for of_moment in built_by(
            values.database, listing_ids=listings, parts=parts, known=known
        ).values():
            mark(of_moment, there=True)
        return held.all(axis=0)
    with values.reading() as rows:
        within = (axis[0].item(), axis[-1].item())
        query = None if rows is None else rows.of_parts(parts, listings, within)
        if rows is not None and query is not None:
            stored = rows.cursor.sql(query).fetchnumpy()
            days = stored["session_date"].astype("datetime64[D]")
            at = np.minimum(np.searchsorted(axis, days), len(axis) - 1)
            on = axis[at] == days
            of = [lane[name] for name in stored["part"][on].tolist()]
            named = [row[name] for name in stored["listing_id"][on].tolist()]
            held[of, named, at[on]] = True
    # What was written after a session's own moment is not what it held, unless a build published
    # by then had written it before (`past_rows` gives such a row back).
    lived = {day: us for day, us in known.items() if us < now_us}
    later = (
        written_since(
            values,
            parts=parts,
            listing_ids=listings,
            known=lived,
            made=made,
            now_us=now_us,
        )
        if lived
        else {}
    )
    lost_since = {key: own for written in later.values() for key, own in written.items()}
    receipts = _receipts(values.database, lost_since, max(later)) if lost_since else {}
    for us, written in later.items():
        published = set(made.began[made.published <= us].tolist())
        mark(
            {
                key: lost
                for key, own in written.items()
                if (lost := _never_built(own, receipts.get(key, ()), published))
            },
            there=False,
        )
    return held.all(axis=0)


def _never_built(
    sessions: Iterable[date],
    receipts: Sequence[_Receipt],
    published: Collection[int],
) -> tuple[date, ...]:
    """Those of `sessions` no published build had written."""
    return tuple(
        day
        for day in sessions
        if not any(one.first <= day <= one.last and one.began in published for one in receipts)
    )


def built_by(
    database: Path,
    *,
    listing_ids: Collection[str],
    parts: Collection[str],
    known: Mapping[date, int],
) -> dict[int, Written]:
    """The rows of `known`'s sessions the builds begun by each moment say they wrote, by that
    moment: all there is to know them by where no row is held.

    Raises:
        DataError: `feature.past_row_unavailable` names a day no build of a catalog part is kept
            for.
    """
    days = sorted(known)
    built = _receipts(
        database,
        dict.fromkeys(product(listing_ids, parts), tuple(days)),
        max(known.values()),
    )
    written = _by_moment(
        (known[day], listing, part, day)
        for (listing, part), wrote in built.items()
        for day in days
        if any(one.first <= day <= one.last and one.began <= known[day] for one in wrote)
    )
    told: dict[tuple[int, str], set[date]] = {(us, part): set() for us in written for part in parts}
    for us, of_one in written.items():
        for (_, part), wrote_on in of_one.items():
            told[us, part].update(wrote_on)
    for day, us in known.items():
        if any(day not in told.get((us, part), ()) for part in parts):
            raise _unavailable("the list", day, "the record of their build", "was not kept")
    return written


def past_rows(
    feature: FeatureStateRepository,
    manifest: UniverseManifest,
    written: Written,
    *,
    connection: Any,
    market: tuple[Any, Mapping[str, str]],
    closed_sessions: Callable[[date, date], Sequence[date]],
    made: Builds,
    moment_us: int,
) -> Iterator[tuple[str, pd.DataFrame]]:
    """Each listing's rows of `written` as they stood at the moment, by session, one column a
    factor; a session with no row then is missing in every column.

    Args:
        feature: The workspace's factor store.
        manifest: The list's manifest: its price basis and its market reference.
        written: The rows to give back (`written_since`).
        connection: The workspace's store, as `written_since` read it.
        market: A cursor on the market history and its relations as held at the moment, the
            market reference's among them.
        closed_sessions: The exchange sessions between two dates closed by the moment.
        made: The workspace's builds (`builds`).
        moment_us: The moment, in microseconds.

    Raises:
        DataError: `feature.past_row_unavailable` names the row and what is no longer the same.
    """
    import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

    past, kernels = (
        _Past(feature, manifest, market, closed_sessions),
        default_extension_kernel_registry(),
    )
    layer = feature._resolve_catalog_layer()
    built = _receipts(feature.values.database, written, moment_us)
    published = set(made.began[made.published <= moment_us].tolist())
    asked: list[tuple[str, FeatureCatalog, list[tuple[FeatureSourceWindow, list[date]]]]] = []
    missing: list[tuple[str, FeatureCatalog, list[date]]] = []
    for (listing, part_hash), sessions in written.items():
        if part_hash not in layer.part_hashes:
            raise _unavailable(listing, sessions[0], "its factor definitions")
        part = layer.part(part_hash)
        rows: dict[FeatureSourceWindow, list[date]] = {}
        absent: list[date] = []
        receipts = built.get((listing, part_hash), ())
        for session in sessions:
            wrote = [one for one in receipts if one.first <= session <= one.last]
            held = next((one.window for one in wrote if one.began in published), None)
            if wrote and held is None:
                raise _unavailable(listing, session, "their build", "was not known to be done then")
            (absent if held is None else rows.setdefault(held, [])).append(session)
        asked.append((listing, part, list(rows.items())))
        if absent:
            missing.append((listing, part, absent))
    past.read((listing, window) for listing, _, of_one in asked for window, _ in of_one)
    for listing, part, of_one in asked:
        for window, days in of_one:
            own, reference = past.inputs(listing, window, days[0])
            block = BaseFeatureMaterializer(part, kernel_registry=kernels).materialize_listing(
                listing_id=listing, projected_bars=own, market_bars=reference, sessions=days
            )
            yield listing, block.values.set_index("session_date")[list(part.factor_ids)]
    for listing, part, absent in missing:
        yield listing, pd.DataFrame(index=absent, columns=list(part.factor_ids), dtype=float)


class _Past:
    """What a build's windows read at the moment."""

    def __init__(
        self,
        feature: FeatureStateRepository,
        manifest: UniverseManifest,
        market: tuple[Any, Mapping[str, str]],
        closed_sessions: Callable[[date, date], Sequence[date]],
    ) -> None:
        catalog = feature._resolve_catalog_layer().catalog
        self.repository, (self.cursor, self.tables) = feature._market_data, market
        self.basis = manifest.profile.daily_price_basis
        self.as_traded = catalog_reads_as_traded(catalog)
        self.provider_series = catalog.reads_provider_series
        policy = SectorNeutralPanelMaterializer(catalog).policy_hash
        self.closed_sessions = closed_sessions if allows_missing_source_rows(policy) else None
        self.reference_listing = MarketReference.spy(manifest).listing_id
        self.references: dict[date, tuple[pd.DataFrame, str]] = {}
        self.bars: dict[tuple[str, date | None, date], pa.Table] = {}
        self.actions: dict[str, tuple[str, tuple[CorporateActionEvent, ...]]] = {}

    def read(self, windows: Iterable[tuple[str, FeatureSourceWindow]]) -> None:
        """Read the bars of every window and the actions of every name at once: a statement a
        name costs a list of 500 more than working its rows out."""
        reads: dict[tuple[date, int], dict[str, date | None]] = {}
        for listing, window in dict.fromkeys(windows):
            end, place = window.input_end, 0
            while listing in reads.setdefault((end, place), {}):
                place += 1  # another window of the name to the same end is another read
            reads[end, place][listing] = window.input_start
        names = sorted(
            {self.reference_listing, *(name for starts in reads.values() for name in starts)}
        )
        self.actions = self.repository._provider_actions(self.cursor, names, self.tables)
        for (end, _), starts in reads.items():
            for listing, bars in self._bars(starts, end).items():
                self.bars[listing, starts[listing], end] = bars

    def _bars(self, starts: Mapping[str, date | None], end: date) -> dict[str, pa.Table]:
        return self.repository._raw_bar_tables(self.cursor, starts, through=end, tables=self.tables)

    def inputs(
        self, listing: str, window: FeatureSourceWindow, session: date
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """A window's own frame and the market's through its end, each proved by the window."""
        reference = self.references.get(window.input_end)
        if reference is None:
            frame = self._frame(self.reference_listing, None, window.input_end)
            values = feature_source_values_hash(frame, ("session_date", "provider_adjusted_close"))
            reference = self.references[window.input_end] = (frame, values)
        if reference[1] != window.market_input_hash:
            raise _unavailable(listing, session, "the market reference's prices")
        own = self._frame(listing, window.input_start, window.input_end)
        if feature_source_values_hash(own, _REQUIRED_COLUMNS) != window.stock_input_hash:
            raise _unavailable(listing, session, "its prices or corporate actions")
        return own, reference[0]

    def _frame(self, listing: str, start: date | None, end: date) -> pd.DataFrame:
        """A listing's projected bars; with a `start`, its own window's on the exchange's
        sessions, else the whole history as stored, as a build reads its market reference."""
        bars = self.bars.pop((listing, start, end), None)
        if bars is None:
            bars = self._bars({listing: start}, end)[listing]
        if not bars.num_rows:
            raise _unavailable(listing, end, "its prices")
        provider, actions = self.actions[listing]
        adjusted = None
        if self.provider_series:
            adjusted = self.cursor.sql(
                f"SELECT session_date, adjusted_close FROM {self.tables['adjusted']}"
                " WHERE listing_id = ? AND provider = ? AND session_date BETWEEN ? AND ?"
                " ORDER BY session_date",
                params=[listing, provider, bars.column("session_date")[0].as_py(), end],
            ).to_arrow_table()
        sessions = None
        if start is not None and self.closed_sessions is not None:
            sessions = self.closed_sessions(start, bars.column("session_date")[-1].as_py())
        return feature_source_frame(
            FeatureSourceInputs(
                listing_id=listing,
                bars=bars,
                actions=actions,
                adjusted_close=adjusted,
                daily_price_basis=self.basis,
                allow_missing_adjusted=sessions is not None,
                as_traded=self.as_traded and start is not None,
                raw_hash="",
                action_hash=self.repository._action_set_digest(listing, actions),
            ),
            sessions=sessions,
        )


class _Receipt(NamedTuple):
    """What one build says of the rows it wrote for a listing and catalog part."""

    began: int
    first: date
    last: date
    coverage: str

    @property
    def window(self) -> FeatureSourceWindow:
        """The source window its rows were worked out from."""
        return FeatureSourceWindow.from_payload(json.loads(self.coverage)["source_window"])


def _receipts(
    database: Path, written: Written, moment_us: int
) -> dict[tuple[str, str], list[_Receipt]]:
    """Each written listing's and part's completed builds begun by the moment, newest first."""
    listings = {listing for listing, _ in written}
    days = [day for sessions in written.values() for day in sessions]
    names = ("part", "listing_id", "first_session", "last_session", "coverage")
    told = receipts_of(database, listings, (min(days), max(days)), by_us=moment_us, columns=names)
    built: dict[tuple[str, str], list[_Receipt]] = {}
    for part, listing, first, last, coverage, began in zip(
        *(told[name].to_numpy(zero_copy_only=False) for name in (*names, "began_us")), strict=True
    ):
        if (listing, part) in written:
            of_one = _Receipt(int(began), first.astype(object), last.astype(object), coverage)
            built.setdefault((listing, part), []).append(of_one)
    return built


def _unavailable(listing: str, session: date, what: str, how: str = "moved since") -> DataError:
    return DataError(
        f"{listing}'s factor values on {session.isoformat()} can no longer be given back as they"
        f" stood: {what} {how}",
        code="feature.past_row_unavailable",
    )


__all__ = [
    "Builds",
    "Written",
    "builds",
    "built_by",
    "holds_rows",
    "past_rows",
    "written_since",
]
