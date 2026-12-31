"""What a company's reports say of it, admitted into world under the moment each was public."""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from contextlib import closing
from datetime import datetime
from typing import Any

from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE, Figures
from alphalattice.evidence.alternative_evidence.storage.filing_notices import admit_rows
from alphalattice.foundation.data_layer.store import Committed
from alphalattice.kernel import storage


def known_reports(port: Any, cik: str) -> dict[str, bool]:
    """The reports held of the company that files under an SEC number, by accession number: whether
    a figure of each is held. One of a form the notices leave out is held by its figures alone."""
    with closing(storage.cursor(port.lake)) as cursor:
        (held,) = storage.first(
            cursor.execute(
                "SELECT json_group_object(accession, figured) FROM ("
                " SELECT accession, bool_or(figured) AS figured FROM ("
                " SELECT issuer_id, accession, false AS figured FROM filing_notice_latest"
                " UNION ALL"
                " SELECT issuer_id, accession, true FROM reported_figure_versions)"
                " WHERE issuer_id IN (SELECT issuer_id FROM issuer_binding_latest"
                " WHERE scheme = 'cik' AND value = ?) GROUP BY ALL)",
                [cik.lstrip("0")],
            )
        )
    figured: dict[str, bool] = json.loads(held or "{}")
    return figured


def numbers_read(port: Any, ciks: Sequence[str]) -> bool:
    """Whether a company was read under each of its numbers: they are all bound to one."""
    with closing(storage.cursor(port.lake)) as cursor:
        (bound,) = storage.first(
            cursor.execute(
                "SELECT count(DISTINCT value) FROM issuer_binding_latest"
                " WHERE scheme = 'cik' AND value IN (SELECT unnest(?::VARCHAR[]))",
                [[cik.lstrip("0") for cik in ciks]],
            )
        )
    return int(bound) == len(ciks)


def standing(port: Any, listings: Collection[str]) -> dict[str, dict[str, Any]]:
    """How far the figures of the companies of these listings reach beside their quarterly and
    annual reports, by listing, its days in New York: `newest_figure`, the day the report of its
    newest figure was public; `first_of_shares`, that of its first figure a share or count of
    shares; and `without_figures`, the reports since, whose figures are not here, by the last one's
    form, their count and its day. Each is None where there is none, and a listing bound to no
    company is left out."""
    with closing(storage.cursor(port.lake)) as cursor:
        (found,) = storage.first(
            cursor.execute(
                "WITH asked AS (SELECT DISTINCT value AS listing, issuer_id"
                " FROM issuer_binding_latest"
                " WHERE scheme = 'listing' AND value IN (SELECT unnest(?::VARCHAR[]))), held AS ("
                " SELECT issuer_id, max(public_at) AS newest, min(public_at) FILTER"
                " (WHERE unit IN ('shares', 'USD/shares')) AS of_shares"
                " FROM reported_figure_versions SEMI JOIN asked USING (issuer_id) GROUP BY ALL),"
                " since AS (SELECT n.issuer_id, json_object('form', arg_max(n.form, n.public_at),"
                " 'count', count(DISTINCT n.accession), 'latest',"
                " CAST(CAST(timezone('America/New_York', max(n.public_at)) AS DATE) AS VARCHAR))"
                " AS reports FROM filing_notice_latest n SEMI JOIN asked USING (issuer_id)"
                " LEFT JOIN held h USING (issuer_id)"
                " WHERE n.form IN ('10-Q', '10-K', '20-F', '40-F')"
                " AND (h.newest IS NULL OR n.public_at > h.newest) GROUP BY ALL)"
                " SELECT json_group_object(a.listing, json_object('newest_figure',"
                " CAST(CAST(timezone('America/New_York', h.newest) AS DATE) AS VARCHAR),"
                " 'first_of_shares',"
                " CAST(CAST(timezone('America/New_York', h.of_shares) AS DATE) AS VARCHAR),"
                " 'without_figures', s.reports))"
                " FROM asked a LEFT JOIN held h USING (issuer_id)"
                " LEFT JOIN since s USING (issuer_id)",
                [list(listings)],
            )
        )
    reach: dict[str, dict[str, Any]] = json.loads(found or "{}")
    return reach


def admit_figures(port: Any, issuer: str, read: Figures, *, fetched_at: datetime) -> Committed:
    """Admit what a company's reports say of it (`reported_figures.figures`), oldest first, as one
    snapshot: a value restated by a later report is a later version of the period's first."""
    rows = [
        {
            **row.point._asdict(),
            "issuer_id": issuer,
            "rule": RULE["version"],
            "period_start": row.point.start or row.point.end,
            "period_end": row.point.end,
            "derived": row.derived,
            "public_at": row.public_at,
            "fetched_at": fetched_at,
        }
        for row in read.rows
    ]
    for row in rows:
        del row["start"], row["end"]
    return admit_rows(port, "reported_figure", rows) if rows else Committed(None, 0, {}, 0)
