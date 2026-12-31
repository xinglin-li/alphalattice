"""What the companies a question names have reported: their filings and dated figures, brought from
the SEC's two public files of each.

A question that names a company is the yes to these two files of it (`files_of_a_question`); the
text of no filing is read here. They are read on a budget of their own, so a list's figures never
spend what the reviews of filings were given.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.plugins.registry import PluginRegistry
from alphalattice.control.product_host.plugins.sec_source import read_figure_points
from alphalattice.evidence.alternative_evidence.runtime.company_figures import Brought, keep_up
from alphalattice.evidence.alternative_evidence.sources.admission import workspace_files_transport
from alphalattice.evidence.alternative_evidence.sources.figure_points import Point
from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
from alphalattice.evidence.alternative_evidence.storage.filing_notices import SOURCE
from alphalattice.evidence.alternative_evidence.storage.world import PROVIDERS
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.failure_codes import public_failure

if TYPE_CHECKING:
    from alphalattice.evidence.alternative_evidence.contracts import SecIssuerRegistrySnapshot

_SECONDS: Final = 20.0
"""How long one ask goes on to another company; the rest come in when it is asked again."""
_REQUESTS: Final = 400
"""The most one ask of 20 companies sends the SEC: two files each, and older pages of a long
list."""
_BYTES: Final = 1_000_000_000
"""The most one ask reads, unpacked; a large bank's file of figures is 8 MB."""
NOT_OPEN: Final = "evidence_search.source_not_open"
NOT_A_FILER: Final = "company_reports.not_a_filer"
NO_ANSWER: Final = "company_reports.sec_did_not_answer"
UNREADABLE: Final = "company_reports.unreadable"
NOT_REACHED: Final = "company_reports.not_reached"

_turns: dict[Path, Lock] = {}
"""One ask at a time in a workspace: another waits, then finds what the first brought."""
_registries: dict[Path, SecIssuerRegistrySnapshot] = {}
"""The SEC's file of companies, for a workspace whose reviews hold none."""
_brought: dict[tuple[history.Place, str], tuple[date, Brought]] = {}
"""What each company's files brought, and the session they were last read after: until another
closes they are not read again."""


@dataclass(frozen=True)
class Company:
    """A company as its reports are looked for: its share, by the store's own id of it, and the
    first day a price of it is held; None where none is, which leaves its reports to be read."""

    symbol: str
    listing_id: str
    since: date | None


def numbers(registry: SecIssuerRegistrySnapshot) -> dict[str, str]:
    """The SEC's number of each company in its file, by symbol as an index writes it."""
    return {one.ticker.replace("-", "."): one.cik for one in registry.entries}


def registry_held(
    workspace: Path, held: SecIssuerRegistrySnapshot | None
) -> SecIssuerRegistrySnapshot | None:
    """The SEC's file of companies as it stands here: the one the workspace's reviews hold, else the
    one this Host has read; None where neither is, and then no symbol is known to be nobody's."""
    return held or _registries.get(workspace)


def registry_of(
    workspace: Path, held: SecIssuerRegistrySnapshot | None, transport: Any, now: datetime
) -> SecIssuerRegistrySnapshot:
    """The SEC's file of companies: the one the workspace's reviews hold, else its own, read once
    while this Host runs."""
    if (registry := registry_held(workspace, held)) is None:
        registry = SecEdgarSource(transport).acquire_registry(captured_at=now)
        _registries[workspace] = registry
    return registry


def named_source() -> Any:
    """The Host's store, with the SEC named in it as a review names it; None with no history."""
    if (port := history.store()) is not None:
        history.define("provider", SOURCE, PROVIDERS[SOURCE])
    return port


def points_reader(workspace: Path) -> Callable[[bytes], list[Point]]:
    """What reads the SEC's file of a company's figures, in the guarded child."""
    plugins = PluginRegistry(workspace)
    return lambda content: read_figure_points(plugins, content, RULE, uuid4())


def bring_reports(
    workspace: Path,
    companies: Sequence[Company],
    registry: SecIssuerRegistrySnapshot | None,
    *,
    through: date,
    clock: Callable[[], datetime],
    permitted: Callable[[], bool],
) -> dict[str, dict[str, object]]:
    """Bring each company's filings and figures while `permitted`, and tell by symbol what came of
    it. A company read since the last session closed is told and not read again."""
    told: dict[str, dict[str, object]] = {}
    ciks = None if registry is None else numbers(registry)
    here = history.place(workspace)
    with _turns.setdefault(workspace, Lock()):
        owed = []
        for one in companies:
            if (held := _brought.get((here, one.symbol))) is not None and held[0] == through:
                told[one.symbol] = _said(held[1], read_now=False)
            elif ciks is not None and one.symbol not in ciks:
                told[one.symbol] = _why(NOT_A_FILER)
            else:
                owed.append(one)
        if not owed:
            return told
        if (port := named_source()) is None:
            return told | {one.symbol: _why("experience.history_unavailable") for one in owed}
        try:
            transport = workspace_files_transport(
                workspace,
                clock=clock,
                maximum_requests=_REQUESTS,
                maximum_bytes=_BYTES,
                permitted=permitted,
            )
        except ValueError:
            return told | {one.symbol: _why(NOT_OPEN) for one in owed}
        points, ends = points_reader(workspace), time.monotonic() + _SECONDS
        with closing(transport):
            for one in owed:
                if time.monotonic() >= ends:
                    told[one.symbol] = _why(NOT_REACHED)
                    continue
                try:
                    if ciks is None:
                        ciks = numbers(registry_of(workspace, None, transport, clock()))
                    if (cik := ciks.get(one.symbol)) is None:
                        told[one.symbol] = _why(NOT_A_FILER)
                        continue
                    brought = keep_up(port, transport, points, {one.listing_id: one.since}, cik)
                except (DataError, ValueError) as error:  # the first is a RuntimeError too
                    told[one.symbol] = _why(
                        _STOPS.get(public_failure(error, UNREADABLE), UNREADABLE)
                    )
                except RuntimeError:  # the client's own tries are spent
                    told[one.symbol] = _why(NO_ANSWER)
                else:
                    _brought[here, one.symbol] = through, brought
                    told[one.symbol] = _said(brought, read_now=True)
    return told


CLOSED: Final = "alternative_evidence.network_disabled"
"""The SEC client's word once the person has closed the network, or taken their yes back."""
BUDGET_SPENT: Final = frozenset(
    {
        "alternative_evidence.sec_campaign_attempt_budget_exhausted",
        "alternative_evidence.sec_campaign_byte_budget_exhausted",
    }
)
"""The SEC client's words once a call's own budget is spent."""
_STOPS: Final = {CLOSED: NOT_OPEN, **dict.fromkeys(BUDGET_SPENT, NOT_REACHED)}


def _said(brought: Brought, *, read_now: bool) -> dict[str, object]:
    told: dict[str, object] = {"read_now": read_now}
    if read_now:
        told |= {"new_filings": brought.reports, "new_figures": brought.figures}
    return told | ({"never_reported": list(brought.lacking)} if brought.lacking else {})


def _why(code: str) -> dict[str, object]:
    words: Mapping[str, object] = refusal_words(code)
    return {"why": code, "detail": words["detail"]}


__all__ = [
    "BUDGET_SPENT",
    "CLOSED",
    "Company",
    "bring_reports",
    "named_source",
    "numbers",
    "points_reader",
    "registry_held",
    "registry_of",
]
