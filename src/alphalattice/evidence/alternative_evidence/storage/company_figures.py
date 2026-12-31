"""What a company's reports say of it, admitted into world under the moment each was public."""

from __future__ import annotations

import json
from collections.abc import Sequence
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
