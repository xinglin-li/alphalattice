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
                " AND (h.newest IS NULL OR n.public_at >= h.newest)"  # two may share one
                " AND NOT EXISTS (SELECT 1 FROM reported_figure_versions f"
                " WHERE f.issuer_id = n.issuer_id AND f.accession = n.accession) GROUP BY ALL)"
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


def told_twice(
    port: Any, listings: Collection[str], figures: Collection[str], years: Collection[int] = ()
) -> dict[str, Any]:
    """The periods whose figure a later report gave another value by more than a hundredth, of the
    companies of these listings, or of every company where none is named: `companies` and
    `periods`, how many, and `shown`, the first few, those of `years` before the rest and then the
    furthest apart, each with both values and the report, day in New York and tag of each. A
    value moves where a tag is given another part of the figure too, so this tells no restatement
    from it. Figures a split moves are left out: each report prints them in its own day's shares."""
    with closing(storage.cursor(port.lake)) as cursor:
        (found,) = storage.first(
            cursor.execute(
                "WITH asked AS (SELECT issuer_id, min(value) AS listing FROM issuer_binding_latest"
                " WHERE scheme = 'listing' AND ($all OR value IN (SELECT unnest($listings)))"
                " GROUP BY ALL), said AS (SELECT a.listing, r.figure, r.period_start,"
                " r.period_end, r.value, json_object('value', r.value, 'form', r.form, 'day',"
                " CAST(CAST(timezone('America/New_York', r.public_at) AS DATE) AS VARCHAR),"
                " 'tag', r.tag) AS report, row_number() OVER told AS place,"
                " lag(r.value) OVER told AS before, lag(report) OVER told AS earlier"
                " FROM reported_figure_versions r JOIN asked a USING (issuer_id)"
                " WHERE r.figure IN (SELECT unnest($figures)) AND r.rule = $rule"
                " AND r.unit = 'USD' WINDOW told AS (PARTITION BY r.issuer_id, r.figure,"
                " r.period_start, r.period_end ORDER BY r.public_at, r.accession)),"
                " moved AS (SELECT *, abs(value - before) / greatest(abs(value), abs(before))"
                " AS apart FROM said WHERE place > 1 AND abs(value - before)"
                " > 0.01 * greatest(abs(value), abs(before))"
                " QUALIFY row_number() OVER (PARTITION BY listing, figure, period_start,"
                " period_end ORDER BY apart DESC) = 1), placed AS (SELECT *, row_number() OVER ("
                " ORDER BY year(period_end) IN (SELECT unnest($years)) DESC,"
                " period_end - period_start > 340 DESC, apart DESC, listing, period_end) AS nth"
                " FROM moved)"
                " SELECT json_object('companies', count(DISTINCT listing), 'periods', count(*),"
                " 'shown', coalesce(to_json(list(json_object('listing', listing, 'figure',"
                " figure, 'start', CAST(period_start AS VARCHAR), 'end',"
                " CAST(period_end AS VARCHAR), 'earlier', earlier, 'later', report) ORDER BY nth)"
                " FILTER (WHERE nth <= 3)), '[]'::JSON)) FROM placed",
                {
                    "all": not listings,
                    "listings": [*listings],
                    "figures": [*figures],
                    "years": [*years],
                    "rule": RULE["version"],
                },
            )
        )
    told: dict[str, Any] = json.loads(found)
    return told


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
