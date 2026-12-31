"""Explicit workspace filing lists, each filing kept whole as one dated revision."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.past_members import SHARED_NASDAQ_FILINGS
from alphalattice.foundation.data_layer.project import lineage
from alphalattice.foundation.market_data_ops.sources.filings import (
    FILING_LIST_FUNDS,
    NASDAQ_100_LIST,
    FilingMember,
    FundFiling,
    filing_membership_clock,
    read_fund_filing_csv,
    shipped_fund_filings,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.world import (
    LATEST,
    _log_connection,
    _log_rows,
    _us,
    universe_name,
)

_FIRST_FILING_REVISION = 2  # version 1 names the workspace's stable list


class FilingLists:
    """The explicit filing-list admission and session read for a workspace database."""

    def __init__(self, database: Path) -> None:
        """Bind the named lists to their workspace's registered database."""
        self._database = database

    def admit(self, list_name: str, filing: FundFiling) -> str:
        """Publish one checked filing."""
        return admit_fund_filing(self._workspace_id(), list_name, filing)

    def import_csv(self, list_name: str, source: Path, counts: Mapping[str, int]) -> str:
        """Publish the requested list from a local holdings export, each filing whole by the count
        of positions its own report gives."""
        workspace_id = self._workspace_id()
        for filing in read_fund_filing_csv(list_name, source, counts):
            identity = admit_fund_filing(workspace_id, list_name, filing)
        return identity

    def revisions(
        self, list_name: str, *, known_us: int = LATEST
    ) -> tuple[tuple[date, FundFiling], ...]:
        """Read the filings admitted to the list by the moment `known_us` with their positions,
        the earliest first, each with the session it was admitted from."""
        name = _filing_list_name(self._workspace_id(), list_name)
        by_then = " AND (SELECT recorded_us FROM event WHERE seq = registered_seq) <= ?"
        rows = _log_rows(_FILING_REVISIONS + by_then + " ORDER BY version", (name, known_us))
        if not rows:
            raise DataError(
                f"{list_name} has no admitted fund filing.",
                code="market_data_ops.filing_membership_unavailable",
            )
        specs = [json.loads(spec) for _, spec in rows]
        return tuple(
            (date.fromisoformat(spec["first_session"]), _read_filing_revision(spec))
            for spec in specs
        )

    def members(self, list_name: str, session: date) -> dict[str, Any]:
        """Read the list as it was public for the requested formation."""
        return fund_filing_membership(self._workspace_id(), list_name, session)

    def _workspace_id(self) -> str:
        workspace_id = world_reads.workspace_id(self._database)
        if workspace_id is None:
            raise ValueError("market_data_ops.universe_workspace_unmeasured")
        return workspace_id


def admit_shipped_membership(asked: Callable[[], bool]) -> None:
    """Publish the checked source's shipped filings to the shared log, the first time something
    is `asked` of them; what asks is looked at only while they do not stand there."""
    port = history.store()
    if port is None or history.version("universe", SHARED_NASDAQ_FILINGS) is not None:
        return
    if not asked():
        return
    with port.admitting(), port.log.unit():
        if history.version("universe", SHARED_NASDAQ_FILINGS) is not None:
            return
        for filing in shipped_fund_filings(NASDAQ_100_LIST):
            admit_fund_filing(None, NASDAQ_100_LIST, filing)


def _filing_list_name(workspace_id: str | None, list_name: str) -> str:
    if list_name not in FILING_LIST_FUNDS:
        raise ValueError(f"Unknown fund filing list {list_name!r}.")
    if workspace_id is None:
        if list_name != NASDAQ_100_LIST:
            raise ValueError(f"{list_name} has no shared filing source.")
        return SHARED_NASDAQ_FILINGS
    return universe_name(workspace_id, f"filings/{list_name}")


def _filing_positions(filing: FundFiling) -> list[dict[str, Any]]:
    matches = {member.source_key: member for member in filing.members}
    expected = set(filing.expected_positions)
    if not expected or set(matches) != expected:
        missing = ", ".join(sorted(expected - matches.keys()))
        unexpected = ", ".join(sorted(matches.keys() - expected))
        raise ValueError(
            f"Filing {filing.accession} has missing positions {missing!r} "
            f"and unexpected positions {unexpected!r}."
        )
    if len(matches) != len(filing.members) or len(expected) != len(filing.expected_positions):
        raise ValueError(f"Filing {filing.accession} has duplicate source positions.")
    return [{"source_key": key, "source": dict(matches[key].source)} for key in sorted(matches)]


_FILING_REVISIONS = """
    SELECT version, spec FROM definition WHERE family = 'universe' AND name = ? AND version > 1
"""


def _read_filing_revision(spec: dict[str, Any]) -> FundFiling:
    members = tuple(FilingMember(row["source_key"], row["source"]) for row in spec["positions"])
    accepted = spec["accepted_at"]
    return FundFiling(
        accession=spec["accession"],
        form=spec["form"],
        filing_url=spec["filing_url"],
        report_day=date.fromisoformat(spec["report_day"]),
        public_day=date.fromisoformat(spec["public_day"]),
        accepted_at=None if accepted is None else datetime.fromisoformat(accepted),
        expected_positions=tuple(member.source_key for member in members),
        members=members,
    )


def admit_fund_filing(workspace_id: str | None, list_name: str, filing: FundFiling) -> str:
    """Admit the checked filing on the open Host's writer, as the list's next revision.

    The filing and every position it holds are one record of the Host's log, so an admission
    that stops leaves the whole filing or nothing. A filing sent again adds nothing.
    """
    name = _filing_list_name(workspace_id, list_name)
    if not filing.accession or not filing.form or not filing.filing_url:
        raise ValueError("A fund filing needs its accession, form and source URL.")
    if filing.report_day > filing.public_day:
        raise ValueError(f"Filing {filing.accession} was public before its report date.")
    known, effective = filing_membership_clock(filing.public_day, filing.accepted_at)
    spec = {
        "accession": filing.accession,
        "form": filing.form,
        "filing_url": filing.filing_url,
        "report_day": filing.report_day.isoformat(),
        "public_day": filing.public_day.isoformat(),
        "accepted_at": known.isoformat() if filing.accepted_at is not None else None,
        "known_us": _us(known),
        "first_session": effective.isoformat(),
        "positions": _filing_positions(filing),
    }
    port = history.store()
    if port is None:
        raise DataError(
            "The Host's universe store is not open.", code="data_layer.history_unavailable"
        )
    with port.admitting():  # one writer reads the last revision and adds the next
        same = _log_rows(
            _FILING_REVISIONS + " AND json_extract(spec, '$.accession') = ?",
            (name, filing.accession),
        )
        if same and json.loads(same[0][1]) != spec:
            raise ValueError(f"Filing {filing.accession} disagrees with its saved revision.")
        version = _FIRST_FILING_REVISION
        newest = _log_rows(_FILING_REVISIONS + " ORDER BY version DESC LIMIT 1", (name,))
        if newest and not same:
            version, last = newest[0][0] + 1, json.loads(newest[0][1])
            if (_us(known), filing.accession) <= (last["known_us"], last["accession"]):
                raise ValueError(
                    f"Filing {filing.accession} precedes published filing {last['accession']}."
                )
        identity = history.define(
            "universe", name, "A filing-based proxy list.", {"fund": FILING_LIST_FUNDS[list_name]}
        )
        if identity is None:
            raise DataError(
                "The Host's universe log is not open.", code="data_layer.history_unavailable"
            )
        if not same:
            history.define(
                "universe",
                name,
                "Membership as reported in a public fund filing.",
                spec,
                version=version,
            )
    return identity


def fund_filing_membership(workspace_id: str, list_name: str, session: date) -> dict[str, Any]:
    """The filing visible at this session's close, with age and exact source positions."""
    name = _filing_list_name(workspace_id, list_name)
    first, spec = None, None
    with _log_connection() as con:
        identity = None if con is None else lineage(con, "universe", name)
        if con is not None and identity is not None:
            earliest = _log_rows(
                "SELECT json_extract(spec, '$.first_session') FROM ("
                + _FILING_REVISIONS
                + " ORDER BY version LIMIT 1)",
                (name,),
                log=con,
            )
            first = earliest[0][0] if earliest else None
            selected = _log_rows(
                _FILING_REVISIONS
                + " AND json_extract(spec, '$.first_session') <= ? ORDER BY version DESC LIMIT 1",
                (name, session.isoformat()),
                log=con,
            )
            spec = json.loads(selected[0][1]) if selected else None
    if identity is None or spec is None:
        message = (
            f"{list_name} has no admitted fund filing."
            if first is None
            else (
                f"{list_name} has no public fund filing for {session}. "
                f"The first session is {first}."
            )
        )
        raise DataError(message, code="market_data_ops.filing_membership_unavailable")
    return {
        "list_id": identity,
        "name": list_name,
        "basis": "Filing-based proxy",
        "fund": FILING_LIST_FUNDS[list_name],
        "accession": spec["accession"],
        "filing_url": spec["filing_url"],
        "report_day": spec["report_day"],
        "public_day": spec["public_day"],
        "first_session": first,
        "filing_session": spec["first_session"],
        "age_days": (session - date.fromisoformat(spec["public_day"])).days,
        "members": spec["positions"],
    }
