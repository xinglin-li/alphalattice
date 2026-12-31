"""How much of each factor was there on each session of a Panel: the lake's `panel_availability`.

A row is known by the companies and sectors of its session, the catalog and the policy: what the
numbers were computed over. A membership change at one session therefore leaves every earlier
session's rows in place, and a build whose manifest changed for governance reasons alone finds the
rows it needs under the key it computes. A catalog that only adds columns to another reads the
other's rows of the columns it has from there, and none is written again under the new name.

A build's rows are admitted together, in the commit that carries the Panel's name. Until then they
are held beside those that stand, and a build that comes to nothing leaves none.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any, Final

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.reader_threads import sql_row_hashes
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.data_layer.store import StorePort, stage
from alphalattice.foundation.feature_engine.contracts import PanelCrossSectionRange
from alphalattice.kernel import storage

TABLE: Final = "panel_availability"
SOURCE: Final = "workspace-panels"
"""The source of its rows, as the log registers it: the workspace's own builds."""
_SOURCE_TEXT: Final = "What a workspace's own builds measured of a Panel's factors."
NOT_KEPT: Final = "feature_panel.availability_not_kept"
_HASHED: Final = (
    *("universe_size", "computed_count", "coverage", "sector_counts_json", "winsor_lower"),
    *("winsor_upper", "residual_median", "residual_mad", "status", "reason"),
    *("panel_binding_hash", "small_sector_warning", "small_sector_names_json"),
)
"""What a row's digest says besides its key, in its order: a Panel's own digest is made of it."""
_HASH: Final = (
    "to_json(struct_pack(cross_section := cross_section_identity, catalog_hash := $catalog,"
    " policy_hash := $policy, session := session_date::VARCHAR, factor := factor_id, "
    + ", ".join(f"{name} := {name}" for name in _HASHED)
    + "))::VARCHAR"
)
SCHEMA: Final = pa.schema(
    [
        ("cross_section_identity", pa.string()),
        ("catalog_hash", pa.string()),
        ("policy_hash", pa.string()),
        ("session_date", pa.date32()),
        ("factor_id", pa.string()),
        ("universe_size", pa.int32()),
        ("computed_count", pa.int32()),
        ("coverage", pa.float64()),
        ("sector_counts_json", pa.string()),
        ("winsor_lower", pa.float64()),
        ("winsor_upper", pa.float64()),
        ("residual_median", pa.float64()),
        ("residual_mad", pa.float64()),
        ("status", pa.string()),
        ("reason", pa.string()),
        ("small_sector_warning", pa.bool_()),
        ("small_sector_names_json", pa.string()),
        ("panel_binding_hash", pa.string()),
        ("availability_hash", pa.string()),
        ("materialization_receipt_hash", pa.string()),
    ]
)
"""The rows of one workspace as they are read; the table names the workspace and the hour beside."""
STOOD: Final = ", ".join(f"held.{name}" for name in SCHEMA.names).replace(
    "held.status", "held.judgement AS status"
)
"""Those columns of the lake's table, read as `held`. What was found of a factor is a judgement
there, since a row's own `status` would be a state it moves through."""


def bound(rows: pa.Table, *, catalog_hash: str, policy_hash: str) -> pa.Table:
    """The rows under a catalog and a policy, each with the digest it has there, by session and
    factor."""
    with storage.memory() as session:
        session.register("measured", rows)
        found: pa.Table = sql_row_hashes(
            session,
            "SELECT * REPLACE ($catalog AS catalog_hash, $policy AS policy_hash,"
            f" {_HASH} AS availability_hash) FROM measured ORDER BY session_date, factor_id",
            {"catalog": catalog_hash, "policy": policy_hash},
            hashed=("availability_hash",),
        )
    return found.select(SCHEMA.names).cast(SCHEMA)


def measured(
    availability: Sequence[Mapping[str, object]],
    *,
    cross_section_by_session: Mapping[str, str],
    catalog_hash: str,
    policy_hash: str,
    materialization_receipt_hash: str,
) -> pa.Table:
    """What one batch measured, as rows of the table.

    Raises:
        ValueError: A cell names no Panel, or a session of no known companies.
    """
    columns: dict[str, list[object]] = {name: [] for name in SCHEMA.names}
    encoded_counts: dict[tuple[tuple[object, object], ...], str] = {}
    encoded_names: dict[tuple[object, ...], str] = {}
    for item in availability:
        binding_hash = str(item.get("panel_binding_hash") or item.get("panel_hash") or "")
        if not binding_hash:
            raise ValueError("Panel availability is missing its binding hash")
        raw_small_names = item.get("small_sector_names", ())
        if not isinstance(raw_small_names, Sequence) or isinstance(raw_small_names, (str, bytes)):
            raise ValueError("Panel availability small-sector names are invalid")
        session = str(item["session_date"])
        try:
            cross_section = cross_section_by_session[session]
        except KeyError as exc:
            raise ValueError(f"Panel availability session {session} has no cross-section") from exc
        for name, value in (
            ("cross_section_identity", cross_section),
            ("catalog_hash", catalog_hash),
            ("policy_hash", policy_hash),
            ("session_date", date.fromisoformat(session)),
            ("factor_id", str(item["factor_id"])),
            ("universe_size", int(str(item["universe_size"]))),
            ("computed_count", int(str(item["computed_count"]))),
            ("coverage", float(str(item["coverage"]))),
            ("sector_counts_json", _encoded_counts(item["sector_counts"], encoded_counts)),
            ("winsor_lower", item.get("winsor_lower")),
            ("winsor_upper", item.get("winsor_upper")),
            ("residual_median", item.get("residual_median")),
            ("residual_mad", item.get("residual_mad")),
            ("status", str(item["status"])),
            ("reason", item.get("reason")),
            ("small_sector_warning", bool(item.get("small_sector_warning"))),
            ("small_sector_names_json", _encoded_names(raw_small_names, encoded_names)),
            ("panel_binding_hash", binding_hash),
            ("availability_hash", None),
            ("materialization_receipt_hash", materialization_receipt_hash),
        ):
            columns[name].append(value)
    return pa.table(columns, schema=SCHEMA)


def together(batches: Sequence[pa.Table]) -> pa.Table:
    """What a build's batches measured, in their order; no row where it had none."""
    return pa.concat_tables([SCHEMA.empty_table(), *batches])


def over(standing: pa.Table, fresh: pa.Table) -> pa.Table:
    """The rows that stand with a build's own in their place, by session and factor."""
    if not fresh.num_rows:
        return standing
    key = ["session_date", "factor_id"]
    left = standing.join(fresh.select(key), key, join_type="left anti")
    return pa.concat_tables([left.select(SCHEMA.names), fresh]).sort_by(
        [(name, "ascending") for name in key]
    )


def standing(
    workspace_id: str | None,
    *,
    catalogs: Sequence[str],
    policy_hash: str,
    cross_sections: Sequence[PanelCrossSectionRange],
    start: date,
    end: date,
) -> pa.Table:
    """The rows of a Panel's sessions between two days, by session and factor.

    ``cross_sections`` names the cross-section of each range of sessions. The first of ``catalogs``
    is the Panel's own; a factor it has no row of is read from the one of the others that measured
    it last, and says what it said there under the Panel's own catalog.
    """
    port = history.store()
    if port is None:
        raise DataError(
            "how much of a Panel's factors was there is read by the Host of its workspace; start"
            " the Host first",
            code="feature_panel.availability_unavailable",
        )
    if workspace_id is None or not cross_sections:
        return SCHEMA.empty_table()
    asked = pa.table(
        {
            "identity": [one.cross_section_identity for one in cross_sections],
            "first": [max(one.first_session, start) for one in cross_sections],
            "last": [min(one.last_session, end) for one in cross_sections],
        }
    )
    with storage.cursor(port.lake) as cursor:
        cursor.register("asked_sections", asked)
        found = cursor.sql(
            f"SELECT {STOOD} FROM {TABLE}_latest held JOIN asked_sections asked"
            " ON held.cross_section_identity = asked.identity"
            " AND held.session_date BETWEEN asked.first AND asked.last"
            " WHERE held.workspace_id = $workspace AND held.policy_hash = $policy"
            " AND held.catalog_hash IN (SELECT unnest($catalogs::VARCHAR[]))"
            " QUALIFY row_number() OVER (PARTITION BY held.session_date, held.factor_id"
            " ORDER BY held.catalog_hash <> $own, held.measured_at DESC, held.catalog_hash) = 1"
            " ORDER BY held.session_date, held.factor_id",
            params={
                "workspace": workspace_id,
                "policy": policy_hash,
                "own": catalogs[0],
                "catalogs": list(dict.fromkeys(catalogs)),
            },
        ).to_arrow_table()
        cursor.unregister("asked_sections")
    rows = found.cast(SCHEMA)
    lent = pc.not_equal(rows["catalog_hash"], catalogs[0])
    if not pc.any(lent).as_py():
        return rows
    own = bound(rows.filter(lent), catalog_hash=catalogs[0], policy_hash=policy_hash)
    return over(rows, own)


def dated(rows: pa.Table, at: datetime | None) -> pa.Table:
    """The rows with the hour the build that measured them began."""
    hour = pa.scalar(None if at is None else at.astimezone(UTC), pa.timestamp("us", tz="UTC"))
    return rows.append_column("measured_at", pa.repeat(hour, len(rows)))


def admit(port: StorePort, workspace_id: str, rows: pa.Table, *, provider: str) -> dict[str, int]:
    """Write `dated` rows; how many were not kept, by why. One that says what stands adds
    nothing."""
    whole = rows.add_column(0, "workspace_id", pa.repeat(pa.scalar(workspace_id), len(rows)))
    whole = whole.rename_columns({"status": "judgement"})
    with stage(port.root, TABLE, provider, whole) as staged:
        dropped: dict[str, int] = port.commit(staged).dropped
    return dropped


def source(port: StorePort, workspace_id: str) -> str:
    """The id of the rows' source, registered before the lake's writer is taken."""
    with port.log.unit() as con:
        found: str = define_in(
            port.log, con, "provider", SOURCE, _SOURCE_TEXT, workspace=workspace_id
        )
    return found


def keep(workspace_id: str, rows: pa.Table, at: datetime, *, named: Mapping[str, Any]) -> None:
    """Admit the last of a Panel's rows in one commit that carries the event which names it.

    Raises:
        ValueError: The lake did not keep one of them, and nothing was written.
    """
    port = history.store()
    if port is None:
        raise DataError(
            "a Panel is built by the Host of its workspace; start the Host first",
            code="feature_panel.availability_unavailable",
        )
    provider = source(port, workspace_id)
    with port.admitting(whole=True):
        if rows.num_rows and (
            dropped := admit(port, workspace_id, dated(rows, at), provider=provider)
        ):
            raise ValueError(f"{NOT_KEPT}: {dropped}")
        port.owe(dict(named))


def _encoded_counts(counts: object, seen: dict[tuple[tuple[object, object], ...], str]) -> str:
    """The sector counts as their JSON, keys sorted; equal counts encode alike, so each distinct
    mapping is encoded once."""
    key = tuple(counts.items()) if isinstance(counts, Mapping) else None
    if key is None:
        return json.dumps(counts, sort_keys=True, separators=(",", ":"))
    encoded = seen.get(key)
    if encoded is None:
        encoded = seen[key] = json.dumps(counts, sort_keys=True, separators=(",", ":"))
    return encoded


def _encoded_names(names: Sequence[object], seen: dict[tuple[object, ...], str]) -> str:
    """The small-sector names as their JSON, sorted, each distinct list encoded once."""
    key = tuple(names)
    encoded = seen.get(key)
    if encoded is None:
        encoded = seen[key] = json.dumps(
            tuple(sorted(str(value) for value in names)), separators=(",", ":")
        )
    return encoded


__all__ = [
    "NOT_KEPT",
    "SCHEMA",
    "SOURCE",
    "STOOD",
    "TABLE",
    "admit",
    "bound",
    "dated",
    "keep",
    "measured",
    "over",
    "source",
    "standing",
    "together",
]
