"""Which company a name is of, and the reports the SEC lists for it, admitted into world.

A company has one id of ours, minted once (`bind_issuers`): the listings here and the SEC's numbers
that are its names are bound to it, each from its day. What the SEC lists of its own reports is a
notice each (`admit_notices`), under that id and the report's accession number. The tables are
declared in data_layer's schema/tables; a report's text, where one is held, is `evidence_doc`'s.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Mapping, Sequence
from contextlib import closing
from datetime import date, datetime
from typing import Any, Final, Literal

from alphalattice.capabilities.data.errors import DataError
from alphalattice.evidence.alternative_evidence.sources.reported_figures import Notice
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.data_layer.store import Committed, as_columns, stage
from alphalattice.foundation.data_layer.world_tables import WORLD
from alphalattice.kernel import storage

SOURCE: Final = "SEC_EDGAR"
_BINDING: Final = threading.Lock()
"""One company's names are read and bound by one caller at a time, so none is given two ids."""

type Name = tuple[Literal["listing", "cik"], str]
"""A name of a company: a listing's id here, or the SEC's number without leading zeros."""


def bindings(
    companies: Sequence[Mapping[Name, date]], held: Mapping[str, tuple[str, date]]
) -> tuple[list[str], list[dict[str, Any]]]:
    """The id of each company in `companies`, given by its names with the first day of each: the
    one any of its names has in `held` (by `scheme value`, with the first day it is bound from) or
    earlier in the call, else a new one; and a row for each name not bound yet, or bound from a
    later day than it is given here. Refused as `alternative_evidence.issuer_names_disagree`
    when a company's names have two ids already."""
    known, issuers, rows = dict(held), [], []
    for names in companies:
        found = {known[name][0] for name in map(" ".join, names) if name in known}
        if len(found) > 1:
            raise DataError(
                f"the names {sorted(names)} are of {len(found)} companies here already; bind"
                " each to the company it is of",
                code="alternative_evidence.issuer_names_disagree",
            )
        issuer = found.pop() if found else uuid7()
        issuers.append(issuer)
        for (scheme, value), since in names.items():
            name = f"{scheme} {value}"
            if name not in known or since < known[name][1]:
                known[name] = issuer, since
                row = {"scheme": scheme, "value": value, "bound_from": since}
                rows.append(row | {"issuer_id": issuer})
    return issuers, rows


def bind_issuers(
    port: Any, companies: Sequence[Mapping[Name, date]], *, fetched_at: datetime
) -> list[str]:
    """The id of each company, its names bound to it (`bindings`), the new ones in one admission."""
    with _BINDING:
        with closing(storage.cursor(port.lake)) as cursor:
            (held,) = storage.first(
                cursor.execute(
                    "SELECT json_group_object(name, json_array(issuer_id, since)) FROM ("
                    " SELECT scheme || ' ' || value AS name,"
                    " CAST(issuer_id AS VARCHAR) AS issuer_id,"
                    " CAST(min(bound_from) AS VARCHAR) AS since FROM issuer_binding_latest"
                    " WHERE value IN (SELECT unnest(?::VARCHAR[])) GROUP BY ALL)",
                    [sorted({value for names in companies for _, value in names})],
                )
            )
        bound = {
            name: (issuer, date.fromisoformat(since))
            for name, (issuer, since) in json.loads(held or "{}").items()
        }
        issuers, rows = bindings(companies, bound)
        if rows:
            admit_rows(port, "issuer_binding", [row | {"fetched_at": fetched_at} for row in rows])
        return issuers


def own_reports(port: Any, listed: Iterable[Notice]) -> list[Notice]:
    """Those of a list that are a company's own reports, by the table's own check: the others on
    it, such as an insider's trades, would be offered to the table again at every read."""
    notices = list(listed)
    declared = WORLD["filing_notice"].declared
    assert declared is not None
    with closing(storage.cursor(port.lake)) as cursor:
        (own,) = storage.first(
            cursor.execute(
                "SELECT coalesce(list(form), [])"
                " FROM (SELECT DISTINCT unnest(?::VARCHAR[]) AS form)"
                f" WHERE {declared.checks['not_a_companys_report']}",
                [[notice.form for notice in notices]],
            )
        )
    return [notice for notice in notices if notice.form in own]


def admit_notices(
    port: Any, listed: Mapping[str, Iterable[Notice]], *, fetched_at: datetime
) -> Committed:
    """Admit what the SEC lists for each company, by its id, as one snapshot. A report listed under
    two of a company's numbers is one; a filing that is not the company's own report is left out
    and counted by the table's own check."""
    rows = {
        (issuer, notice.accession): {
            **notice._asdict(),
            "public_at": notice.public_at,
            "items": notice.items or None,
            "issuer_id": issuer,
            "fetched_at": fetched_at,
        }
        for issuer, notices in listed.items()
        for notice in notices
    }
    if not rows:
        return Committed(None, 0, {}, 0)
    return admit_rows(port, "filing_notice", list(rows.values()))


def admit_rows(port: Any, table: str, rows: list[dict[str, Any]]) -> Committed:
    """Admit rows of a table declared to come from the SEC, as one snapshot."""
    import pyarrow as pa  # lazy: the optional data extra

    provider = port.log.require_lineage("provider", SOURCE)
    with stage(port.root, table, provider, pa.table(as_columns(rows))) as staged:
        committed: Committed = port.commit(staged)
        return committed
