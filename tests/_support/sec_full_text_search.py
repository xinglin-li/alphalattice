"""A small SEC, offline: its full-text search, filing headers and documents, in the form the real
ones answered on 2026-12-24."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlsplit

from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    SecOfficialResponse,
    require_official_url,
)

PAGE = 100


@dataclass(frozen=True)
class Filed:
    """One document of one filing; its accession is made from its number."""

    number: int
    cik: str
    company: str
    form: str
    filed_on: date
    text: str
    kind: str = ""
    beside: tuple[tuple[str, str], ...] = ()
    """The filers named before the company, each its CIK and its name."""
    period_end: date | None = None
    """The last day of the period it reports on, which the search calls `period_ending`."""

    @property
    def accession(self) -> str:
        return f"0000999999-{self.filed_on.year % 100:02d}-{self.number:06d}"

    @property
    def name(self) -> str:
        return f"d{self.number}{self.kind.lower().replace('-', '').replace('.', '')}.htm"


def _words(text: str) -> str:
    """A text by its words alone, as the search reads one: `full time` finds `full-time`."""
    return " ".join(re.findall(r"\w+", text.casefold()))


class SmallSec:
    """Answers the official addresses over the filings it holds, and counts what was asked."""

    def __init__(self, *filed: Filed, tickers: dict[str, str] | None = None) -> None:
        self.filed, self.tickers = filed, tickers or {}
        self.asked: list[str] = []
        self.fail_at: set[int] = set()
        """The requests, counted from 1, that get no answer."""
        self.meanwhile: Callable[[], object] | None = None
        """What happens once, while the next request is under way."""
        self.waits: Callable[[], object] = lambda: None
        """What happens whenever the client waits: for a request's turn, or to try one again."""

    def counts(self) -> dict[str, int]:
        """How many searches, filing headers and filing bodies were asked for."""
        return dict(
            Counter(
                "search"
                if "efts" in url
                else "header"
                if url.endswith("-index-headers.html")
                else "body"
                if "/Archives/" in url
                else "registry"
                for url in self.asked
            )
        )

    def get(self, url: str, *, maximum_bytes: int) -> SecOfficialResponse:
        require_official_url(url)
        self.asked.append(url)
        if (happens := self.meanwhile) is not None:
            self.meanwhile = None
            happens()
        if len(self.asked) in self.fail_at:
            raise RuntimeError("alternative_evidence.sec_acquisition_failed")
        content, kind = self._answer(url)
        assert len(content) <= maximum_bytes
        return SecOfficialResponse(
            status_code=200, content_type=kind, content=content, retrieved_at=datetime.now(UTC)
        )

    def _answer(self, url: str) -> tuple[bytes, str]:
        if url.endswith("company_tickers.json"):
            rows = {
                str(at): {"cik_str": int(cik), "ticker": ticker, "title": ticker}
                for at, (ticker, cik) in enumerate(self.tickers.items())
            }
            return json.dumps(rows).encode(), "application/json"
        if "efts" in url:
            return json.dumps(self.search(url)).encode(), "application/json"
        name = url.rsplit("/", 1)[1]
        if name.endswith("-index-headers.html"):
            accession = name.removesuffix("-index-headers.html")
            filed = next(one for one in self.filed if one.accession == accession)
            said = f"<ACCEPTANCE-DATETIME>{filed.filed_on:%Y%m%d}160049\n<ACCESSION-NUMBER>"
            return f"<HTML><!--\n{said}{accession}\n--></HTML>".encode(), "text/html"
        filed = next(one for one in self.filed if one.name == name)
        page = f"<html><head><title>x</title></head><body><p>{filed.text}</p></body></html>"
        return page.encode(), "text/html"

    def search(self, url: str) -> dict[str, object]:
        """The page a search address answers, as the SEC writes it."""
        asked = {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}
        phrase = _words(asked.get("q", ""))
        ciks, forms = asked["ciks"].split(","), asked["forms"].split(",")
        found = [
            one
            for one in self.filed
            if phrase in _words(one.text)
            and not {one.cik, *dict(one.beside)}.isdisjoint(ciks)
            and one.form.removesuffix("/A") in forms
            and asked["startdt"] <= one.filed_on.isoformat() <= asked["enddt"]
        ]
        start = int(asked.get("from", 0))
        return {
            "took": 5,
            "timed_out": False,
            "_shards": {"total": 50, "successful": 50, "skipped": 0, "failed": 0},
            "hits": {
                "total": {"value": len(found), "relation": "eq"},
                "hits": [self._hit(one) for one in found[start : start + PAGE]],
            },
        }

    @staticmethod
    def _hit(one: Filed) -> dict[str, object]:
        filers = [*one.beside, (one.cik, f"{one.company}  ({one.company[:4]})")]
        return {
            "_id": f"{one.accession}:{one.name}",
            "_score": 5.7,
            "_source": {
                "ciks": [cik for cik, _ in filers],
                "display_names": [f"{name}  (CIK {cik})" for cik, name in filers],
                "root_forms": [one.form.removesuffix("/A")],
                "file_date": one.filed_on.isoformat(),
                "form": one.form,
                "adsh": one.accession,
                "file_type": one.kind or one.form,
                "period_ending": str(one.period_end or "") or None,
            },
        }
