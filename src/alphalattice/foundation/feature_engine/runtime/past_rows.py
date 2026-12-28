"""The factor rows and sectors a workspace held at an earlier moment.

The store keeps each row's newest values. A row written since the moment is computed again from
the prices and actions the machine's market history held then, under the receipt its own build
recorded: the same source window, whose inputs must hash to the ones the receipt names. A row
that cannot be given back so is refused by name; today's value never stands in for it. A row and
its receipt carry the time their build began, so a build counts from the first record that shows
it done (`builds`).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import date
from itertools import groupby
from operator import itemgetter
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.quant.sector_history import SectorHistory, SectorReclassification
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
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureSourceInputs,
    FeatureStateRepository,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.storage import market_snapshots
from alphalattice.kernel import storage

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa
    from numpy.typing import NDArray

    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.storage.contracts import FeatureSourceWindow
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
    connection: Any, now_us: int, *, of: tuple[str, Collection[str]] | None = None
) -> Builds:
    """The workspace's completed factor builds; `of` a catalog, by its hash, and these listings
    alone where they are given. One was published by the first data update to complete, or the first
    panel to begin, after it began; one no record shows done counts as published now."""
    catalog, listings = of or (None, ())
    alone = " AND catalog_hash = ? AND listing_id IN (SELECT unnest(?::VARCHAR[]))" if of else ""
    (updated,) = storage.first(
        connection.execute(
            "SELECT count(*) FROM information_schema.tables"
            " WHERE table_name = 'workspace_data_update_receipt'"
        )
    )
    updates = "SELECT published_at, true FROM workspace_data_update_receipt UNION ALL"
    rows = connection.execute(
        f"WITH done(ended, itself) AS ({updates if updated else ''}"
        " SELECT observed_at, false FROM panel_materialization_receipt),"
        " wrote AS (SELECT DISTINCT observed_at AS began, range_start, range_end"
        f" FROM feature_materialization_receipt WHERE work_status = 'COMPLETED'{alone}),"
        " shown AS (SELECT began, epoch_us(min(ended)) AS published"
        " FROM (SELECT DISTINCT began FROM wrote) LEFT JOIN done"
        " ON ended > began OR (itself AND ended = began) GROUP BY began)"
        " SELECT epoch_us(began) AS began, range_start, range_end,"
        " greatest(epoch_us(began), coalesce(published, ?)) AS published"
        " FROM wrote JOIN shown USING (began)",
        [*((catalog, sorted(listings)) if of else ()), now_us],
    ).fetchnumpy()
    first, last = (rows[name].astype("datetime64[D]") for name in ("range_start", "range_end"))
    return Builds(rows["began"], rows["published"], first, last)


def written_since(
    connection: Any,
    *,
    listing_ids: Collection[str],
    known: Mapping[date, int],
    made: Builds,
    now_us: int,
) -> dict[int, Written]:
    """The stored rows of `known`'s sessions published after the moment each was known at, in
    microseconds, by that moment."""
    began, own = np.unique(made.began, return_index=True)
    rows = connection.execute(
        "SELECT asked.known_us, listing_id, catalog_hash, session_date FROM feature_daily_current"
        " JOIN (SELECT unnest(?::DATE[]) AS session_date, unnest(?::BIGINT[]) AS known_us) asked"
        " USING (session_date)"
        " LEFT JOIN (SELECT unnest(?::BIGINT[]) AS began, unnest(?::BIGINT[]) AS published) build"
        " ON build.began = epoch_us(updated_at)"
        " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))"
        " AND coalesce(published, greatest(epoch_us(updated_at), ?)) > asked.known_us"
        " ORDER BY asked.known_us, listing_id, catalog_hash, session_date",
        [
            *(list(known), list(known.values())),
            *(began.tolist(), made.published[own].tolist(), sorted(listing_ids), now_us),
        ],
    ).fetchnumpy()
    return _by_moment(rows)


def _by_moment(rows: Mapping[str, Any]) -> dict[int, Written]:
    """Rows in order of moment, listing, part and session, as the sessions of each."""
    sessions = rows["session_date"].astype("datetime64[D]").tolist()
    names = ("known_us", "listing_id", "catalog_hash")
    keys = zip(*(rows[name].tolist() for name in names), strict=True)
    written: dict[int, dict[tuple[str, str], tuple[date, ...]]] = {}
    for (known_us, *row), of_one in groupby(zip(keys, sessions, strict=True), key=itemgetter(0)):
        written.setdefault(known_us, {})[row[0], row[1]] = tuple(day for _, day in of_one)
    return {**written}


def holds_rows(connection: Any) -> bool:
    """Whether the workspace has a factor table: a restored one has none until it is prepared."""
    (tables,) = storage.first(
        connection.execute(
            "SELECT count(*) FROM information_schema.tables"
            " WHERE table_name = 'feature_daily_runtime'"
        )
    )
    return bool(tables)


def rows_held(
    connection: Any,
    *,
    listings: Sequence[str],
    parts: Sequence[str],
    known: Mapping[date, int],
    now_us: int,
    made: Builds | None = None,
) -> NDArray[np.bool_]:
    """On which of `known`'s sessions, which rise, each listing had its factor rows of every
    catalog part, as the workspace held them at the session's own moment. The builds `made` are
    read where they are not given."""
    axis = np.asarray(list(known), dtype="datetime64[D]")
    row, lane = ({name: at for at, name in enumerate(names)} for names in (listings, parts))
    held = np.zeros((len(parts), len(listings), len(axis)), dtype=np.bool_)

    def mark(written: Mapping[tuple[str, str], Any], *, there: bool) -> None:
        for (listing, part), sessions in written.items():
            if part in lane:  # another catalog's are none of these
                on = np.isin(axis, np.asarray(sessions, dtype="datetime64[D]"))
                held[lane[part], row[listing], on] = there

    if not holds_rows(connection):
        for of_moment in built_by(
            connection, listing_ids=listings, parts=parts, known=known
        ).values():
            mark(of_moment, there=True)
        return held.all(axis=0)
    stored = connection.sql(
        "SELECT listing_id, catalog_hash, list(session_date) AS sessions"
        " FROM feature_daily_current WHERE session_date BETWEEN ? AND ?"
        " AND listing_id IN (SELECT unnest(?::VARCHAR[]))"
        " AND catalog_hash IN (SELECT unnest(?::VARCHAR[])) GROUP BY ALL",
        params=[axis[0].item(), axis[-1].item(), list(listings), list(parts)],
    ).to_arrow_table()
    names, of_part, sessions = (
        stored.column(name).combine_chunks() for name in ("listing_id", "catalog_hash", "sessions")
    )
    days, ends = sessions.values.to_numpy(zero_copy_only=False), sessions.offsets.to_numpy()
    keys = (column.to_numpy(zero_copy_only=False) for column in (names, of_part))
    for at, key in enumerate(zip(*keys, strict=True)):
        mark({key: days[ends[at] : ends[at + 1]]}, there=True)
    # What was written after a session's own moment is not what it held, unless a build published
    # by then had written it before (`past_rows` gives such a row back).
    lived = {day: us for day, us in known.items() if us < now_us}
    made = builds(connection, now_us) if made is None else made
    later = (
        written_since(connection, listing_ids=listings, known=lived, made=made, now_us=now_us)
        if lived
        else {}
    )
    lost_since = {key: own for written in later.values() for key, own in written.items()}
    receipts = _receipts(connection, lost_since, max(later)) if lost_since else {}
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
    receipts: Sequence[tuple[str, int, date, date]],
    published: Collection[int],
) -> tuple[date, ...]:
    """Those of `sessions` no published build had written."""
    return tuple(
        day
        for day in sessions
        if not any(
            first <= day <= last and began in published for _, began, first, last in receipts
        )
    )


def built_by(
    connection: Any,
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
    rows = connection.execute(
        "SELECT DISTINCT asked.known_us, listing_id, catalog_hash, session_date"
        " FROM feature_materialization_receipt"
        " JOIN (SELECT unnest(?::DATE[]) AS session_date, unnest(?::BIGINT[]) AS known_us) asked"
        " ON session_date BETWEEN range_start AND range_end"
        " AND epoch_us(observed_at) <= asked.known_us"
        " WHERE work_status = 'COMPLETED' AND listing_id IN (SELECT unnest(?::VARCHAR[]))"
        " AND catalog_hash IN (SELECT unnest(?::VARCHAR[]))"
        " ORDER BY known_us, listing_id, catalog_hash, session_date",
        [list(known), list(known.values()), sorted(listing_ids), sorted(parts)],
    ).fetchnumpy()
    written = _by_moment(rows)
    told: dict[tuple[int, str], set[date]] = {(us, part): set() for us in written for part in parts}
    for us, of_one in written.items():
        for (_, part), days in of_one.items():
            told[us, part].update(days)
    for day, us in known.items():
        if any(day not in told.get((us, part), ()) for part in parts):
            raise _unavailable("the list", day, "the record of their build", "was not kept")
    return written


class SectorsAt(NamedTuple):
    """The sectors of the listings asked for, as classified at one moment."""

    current: Mapping[str, str]
    """Each listing's; empty where the change that replaced it kept none."""
    changes: Sequence[SectorReclassification]

    def history(self, listings: Collection[str]) -> SectorHistory:
        """The sectors of these listings alone, by session.

        Raises:
            DataError: `strategy_days.sector_not_kept` names a listing whose sector then was not
                kept.
        """
        own = {name: sector for name, sector in self.current.items() if name in listings}
        if (
            lost := min((name for name, sector in own.items() if not sector), default=None)
        ) is not None:
            raise DataError(
                f"the sector listing {lost} had before its last change was not kept",
                code="strategy_days.sector_not_kept",
            )
        changes = tuple(one for one in self.changes if one.listing_id in listings)
        return SectorHistory("", own, changes)


def sectors_at(
    connection: Any, listings: Sequence[str], moments: Sequence[int]
) -> dict[int, SectorsAt]:
    """The sectors as the workspace had classified them by each moment, in microseconds. A change
    learned later kept what stood before it; a name first classified later had no sector."""
    asked = [sorted(set(moments)), list(listings)]
    current: dict[int, dict[str, str]] = {us: {} for us in moments}
    changes: dict[int, list[SectorReclassification]] = {us: [] for us in moments}
    with market_snapshots.records(
        connection,
        "WITH known AS (SELECT unnest(?::BIGINT[]) AS us),"
        " later AS (SELECT us, listing_id, arg_min(revision_kind, retrieved_at) AS kind,"
        " arg_min(coalesce(prior_sector_name, ''), retrieved_at) AS prior"
        " FROM sector_classification_revision JOIN known ON epoch_us(retrieved_at) > us"
        " GROUP BY us, listing_id)"
        " SELECT known.us, c.listing_id,"
        " CASE WHEN l.kind IS NULL THEN c.sector_name ELSE l.prior END"
        " FROM sector_classification_current c CROSS JOIN known"
        " LEFT JOIN later l ON l.us = known.us AND l.listing_id = c.listing_id"
        " WHERE c.listing_id IN (SELECT unnest(?::VARCHAR[]))"
        " AND l.kind IS DISTINCT FROM 'INSERTED'",
        asked,
        tuple,
    ) as rows:
        for us, listing, sector in rows:
            current[us][listing] = sector
    with market_snapshots.records(
        connection,
        "SELECT us, listing_id, effective_session, prior_sector_name, sector_name"
        " FROM (SELECT unnest(?::BIGINT[]) AS us) known"
        " JOIN sector_classification_revision ON epoch_us(retrieved_at) <= us"
        " WHERE effective_session IS NOT NULL AND listing_id IN (SELECT unnest(?::VARCHAR[]))"
        " ORDER BY us, effective_session, listing_id",
        asked,
        tuple,
    ) as rows:
        for us, *change in rows:
            changes[us].append(SectorReclassification(*change))
    return {us: SectorsAt(current[us], changes[us]) for us in current}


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
    built = _receipts(connection, written, moment_us)
    published = set(made.began[made.published <= moment_us].tolist())
    asked: list[tuple[str, FeatureCatalog, list[tuple[FeatureSourceWindow, list[date]]]]] = []
    missing: list[tuple[str, FeatureCatalog, list[date]]] = []
    for (listing, part_hash), sessions in written.items():
        if part_hash not in layer.part_hashes:
            raise _unavailable(listing, sessions[0], "its factor definitions")
        part = layer.part(part_hash)
        rows: dict[str, list[date]] = {}
        absent: list[date] = []
        receipts = built.get((listing, part_hash), ())
        for session in sessions:
            wrote = [one for one in receipts if one[2] <= session <= one[3]]
            held = next((name for name, began, *_ in wrote if began in published), None)
            if wrote and held is None:
                raise _unavailable(listing, session, "their build", "was not known to be done then")
            (absent if held is None else rows.setdefault(held, [])).append(session)
        windows = feature.materialization_source_windows(
            listing_id=listing,
            catalog_hash=part_hash,
            receipt_hashes=tuple(rows),
            partial=True,
            _connection=connection,
        )
        asked.append((listing, part, [(windows[held][0], days) for held, days in rows.items()]))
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


def _receipts(
    connection: Any, written: Written, moment_us: int
) -> dict[tuple[str, str], list[tuple[str, int, date, date]]]:
    """Each written listing's and part's completed builds begun by the moment, newest first, with
    when each began and the sessions it wrote."""
    listings, parts = (sorted(set(names)) for names in zip(*written, strict=True))
    rows = connection.execute(
        "SELECT listing_id, catalog_hash, receipt_hash, epoch_us(observed_at) AS began,"
        " range_start, range_end"
        " FROM feature_materialization_receipt"
        " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))"
        " AND catalog_hash IN (SELECT unnest(?::VARCHAR[])) AND work_status = 'COMPLETED'"
        " AND epoch_us(observed_at) <= ?"
        " ORDER BY listing_id, catalog_hash, observed_at DESC, receipt_hash",
        [listings, parts, moment_us],
    ).fetchnumpy()
    first, last = (
        rows[name].astype("datetime64[D]").tolist() for name in ("range_start", "range_end")
    )
    keys = zip(rows["listing_id"].tolist(), rows["catalog_hash"].tolist(), strict=True)
    begun = zip(rows["receipt_hash"].tolist(), rows["began"].tolist(), first, last, strict=True)
    return {
        key: [build for _, build in of_one]
        for key, of_one in groupby(zip(keys, begun, strict=True), key=itemgetter(0))
    }


def _unavailable(listing: str, session: date, what: str, how: str = "moved since") -> DataError:
    return DataError(
        f"{listing}'s factor values on {session.isoformat()} can no longer be given back as they"
        f" stood: {what} {how}",
        code="feature.past_row_unavailable",
    )


__all__ = [
    "Builds",
    "SectorsAt",
    "Written",
    "builds",
    "built_by",
    "holds_rows",
    "past_rows",
    "sectors_at",
    "written_since",
]
