"""One company brought whole from the SEC's two files of it, over a transport serving real cuts."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from alphalattice.evidence.alternative_evidence.runtime import company_figures
from alphalattice.evidence.alternative_evidence.sources import issuer_numbers
from alphalattice.evidence.alternative_evidence.sources.figure_points import Point, points
from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    SecOfficialResponse,
    require_official_url,
)
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.store import StorePort
from tests._support.history_fixtures import open_store_fixture
from tests.alternative_evidence_desk.sec_company_files import SEC_COMPANY_FILES

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/runtime/company_figures.py"
SHARE = {str(uuid.UUID(int=1)): date(2020, 1, 2)}
NUMBERS = {"1751008": "APP", "34088": "XOM", "2115436": "XOM2"}
READ = datetime(2026, 12, 25, 12, tzinfo=UTC)


class Served:
    """The SEC's addresses over the cuts, each list's rows after its newest two on an older page.
    `filed` holds the forms filed since, on the day before the read."""

    def __init__(self, *filed: str) -> None:
        self.asked: list[str] = []
        self.filed = filed

    def get(self, url: str, *, maximum_bytes: int) -> SecOfficialResponse:
        require_official_url(url)
        name = url.rsplit("/", 1)[1].removesuffix(".json")
        self.asked.append(name if "companyfacts" not in url else "facts")
        files = SEC_COMPANY_FILES[NUMBERS[name[3:13].lstrip("0")]]
        body: Any = files["companyfacts"]
        if "companyfacts" not in url:
            recent = files["submissions"]["filings"]["recent"]
            if "submissions-" in name:
                body = {column: rows[2:] for column, rows in recent.items()}
            else:
                page = {"name": f"{name}-submissions-001.json"}
                since = {"acceptanceDateTime": "2026-12-24T12:00:00.000Z", "items": ""}
                since |= {"filingDate": "2026-12-24", "reportDate": "2026-12-24"}
                newest = {
                    column: [
                        since.get(column, form if column == "form" else f"0001751008-26-9{n:05}")
                        for n, form in enumerate(self.filed)
                    ]
                    + rows[:2]
                    for column, rows in recent.items()
                }
                body = {"filings": {"recent": newest, "files": [page]}}
        content = json.dumps(body).encode()
        assert len(content) <= maximum_bytes
        return SecOfficialResponse(
            status_code=200, content_type="application/json", content=content, retrieved_at=READ
        )


def said(content: bytes) -> list[Point]:
    """The file's points, read here as the guarded child reads them."""
    return points(json.loads(content), RULE)


@pytest.fixture
def port(tmp_path: Path) -> Iterator[StorePort]:
    create_data_root(tmp_path / "data")
    with HostLog.open(tmp_path / "data") as log:
        key = {"family": "provider", "name": "SEC_EDGAR", "version": 1}
        text = canonical(key | {"text": "The SEC's own lists."}).decode()
        log.record("definition.registered", ("definition", "provider/SEC_EDGAR"), key, text=text)
        with closing(open_store_fixture(tmp_path / "data", log)) as opened:
            yield opened


def ask(port: StorePort, statement: str) -> Any:
    return port.lake.execute(statement).fetchone()


@pytest.mark.proves("alternative_evidence.a_company_is_brought_whole")
def test_a_second_read_of_a_company_adds_nothing(port: StorePort) -> None:
    """AppLovin, its older reports named on the list's second page alone."""
    sec = Served()
    first = company_figures.bring(port, sec, said, SHARE, "1751008")
    assert sec.asked == ["facts", "CIK0001751008", "CIK0001751008-submissions-001"]
    assert (first.figures, first.without_an_hour) == (34, 0)
    assert ask(port, "SELECT count(*) FROM filing_notice_versions") == (first.reports,)
    assert first.reports > 2
    assert "inventory" in first.lacking and "revenue" not in first.lacking
    again = company_figures.bring(port, sec, said, SHARE, "1751008")
    assert (again.issuer_id, again.reports, again.figures) == (first.issuer_id, 0, 0)


@pytest.mark.proves("alternative_evidence.a_company_is_kept_up_from_its_list")
def test_a_company_is_kept_up_from_its_list_alone(port: StorePort) -> None:
    """Read whole once, then by its list's first page: what was filed since comes in, a share that
    joins is bound though nothing was, and the file of figures is asked for again only while a
    report of the last days has no figure here."""

    def kept_up(shares: dict[str, date], *filed: str) -> tuple[int, list[str]]:
        sec = Served(*filed)
        return company_figures.keep_up(port, sec, said, shares, "1751008").reports, sec.asked

    page = "CIK0001751008"
    assert kept_up(SHARE)[1][0] == "facts"

    def written() -> Any:
        return port.log.read("SELECT count(*) FROM event")[0][0]

    before = written()
    assert kept_up(SHARE) == (0, [page])
    assert written() == before
    both = SHARE | {str(uuid.UUID(int=2)): date(2020, 1, 2)}
    assert kept_up(both, "4") == (0, [page])
    bound = "SELECT count(*), count(DISTINCT issuer_id) FROM issuer_binding_latest"
    assert ask(port, bound + " WHERE scheme = 'listing'") == (2, 1)
    before = written()
    assert kept_up(both, "4") == (0, [page])
    assert written() == before
    assert kept_up(both, "8-K") == (1, [page])
    reported, asked = kept_up(both, "8-K", "10-Q/A")
    assert reported == 1 and "facts" in asked


@pytest.mark.proves("alternative_evidence.a_company_is_kept_up_from_its_list")
def test_a_share_that_joins_is_bound_from_what_is_held(port: StorePort) -> None:
    """With nothing asked: it is of the company whose reports are held under that number, and of
    none where nothing is held."""
    joins = {str(uuid.UUID(int=2)): date(2021, 3, 4)}
    assert not company_figures.bind_shares(port, joins, "1751008", at=READ)
    first = company_figures.bring(port, Served(), said, SHARE, "1751008")
    assert company_figures.bind_shares(port, joins, "1751008", at=READ)
    held = "SELECT list(DISTINCT CAST(issuer_id AS VARCHAR)), count(*) FROM issuer_binding_latest"
    assert ask(port, held) == ([first.issuer_id], 3)


@pytest.mark.proves("alternative_evidence.a_company_is_kept_up_from_its_list")
def test_a_company_whose_reports_give_no_notice_is_read_whole_once(
    port: StorePort, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A small company's annual report of before 2009 is on a form the notices do not keep: its
    figures alone say it was read."""
    listed = company_figures.notices
    monkeypatch.setattr(
        company_figures,
        "notices",
        lambda page: [one._replace(form="10-KSB") for one in listed(page)],
    )
    sec = Served()
    first = company_figures.keep_up(port, sec, said, SHARE, "1751008")
    assert (first.reports, first.figures) == (0, 34)
    sec.asked.clear()
    company_figures.keep_up(port, sec, said, SHARE, "1751008")
    assert sec.asked == ["CIK0001751008"]


@pytest.mark.proves("alternative_evidence.a_company_is_brought_whole")
@pytest.mark.parametrize(
    ("taken_over", "reports"),
    [(date(2026, 7, 1), 4), (date(2026, 5, 2), 3)],
    ids=["after its last report", "before it"],
)
def test_a_company_that_moved_to_a_new_number_is_brought_as_one(
    port: StorePort, monkeypatch: pytest.MonkeyPatch, taken_over: date, reports: int
) -> None:
    """Exxon under its new number and its old one, up to the day it was taken over: one company,
    each report once, also where an earlier release read it under the new one alone."""
    monkeypatch.setattr(company_figures, "taken_over", lambda _cik: taken_over)
    with monkeypatch.context() as earlier:
        earlier.setattr(company_figures, "numbers", lambda cik: [cik])
        alone = company_figures.keep_up(port, Served(), said, SHARE, "2115436")
    brought = company_figures.keep_up(port, Served(), said, SHARE, "2115436")
    assert (brought.issuer_id, brought.reports) == (alone.issuer_id, reports)
    assert brought.figures
    assert issuer_numbers.numbers("1730168")[1:] == ["0001649338", "0001441634"]  # two steps back
    kept = Served()
    company_figures.keep_up(port, kept, said, SHARE, "2115436")
    assert "CIK0000034088" not in kept.asked
    counted = "SELECT count(DISTINCT issuer_id), count(DISTINCT accession), count(*)"
    held = ask(port, counted + " FROM filing_notice_latest")
    assert held == (1, *[alone.reports + brought.reports] * 2)
    numbers = "SELECT list(value ORDER BY value) FROM issuer_binding_latest WHERE scheme = 'cik'"
    assert ask(port, numbers) == (["2115436", "34088"],)


@pytest.mark.proves("alternative_evidence.a_company_is_brought_whole")
def test_a_company_left_halfway_is_finished_by_the_next_read(
    port: StorePort, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopped after its reports and before its figures, it keeps its id and gains the figures."""

    def stop(*_args: Any, **_kwargs: Any) -> Any:
        raise KeyboardInterrupt

    with monkeypatch.context() as first:
        first.setattr(company_figures, "admit_figures", stop)
        with pytest.raises(KeyboardInterrupt):
            company_figures.bring(port, Served(), said, SHARE, "1751008")
    (reports,) = ask(port, "SELECT count(*) FROM filing_notice_versions")
    brought = company_figures.keep_up(port, Served(), said, SHARE, "1751008")
    assert reports > 0 and (brought.reports, brought.figures) == (0, 34)
    assert ask(port, "SELECT count(DISTINCT issuer_id) FROM issuer_binding_versions") == (1,)
