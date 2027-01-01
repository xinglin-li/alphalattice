"""Hold each shipped succession of SEC numbers against the SEC's own lists of filings.

`issuer-successions.json` says which company took over another's reports. A row stands when the
notice of its day is on the list of the number that took over, that number had reported at most
three times before it, the notice names the other company, and the other had reported before and is
the one it goes on from: of the figures both give for the same days before the notice, at least half
are the same. Two companies that joined are told apart by it, since the new one repeats the years of
one alone. A number with no such figure yet stands by its notice. Run it before a release; it asks
the SEC for some pages of each row.
"""

from __future__ import annotations

import html
import json
import re
from contextlib import closing
from typing import Any, Final

from alphalattice.evidence.alternative_evidence.sources.admission import sec_user_agent
from alphalattice.evidence.alternative_evidence.sources.issuer_numbers import (
    SUCCESSIONS,
    Succession,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import HttpxSecOfficialTransport
from alphalattice.kernel.config import maintainer_entry

_REPORTS: Final = ("10-K", "10-Q", "20-F", "40-F")
_FORMS: Final = {"co", "company", "corp", "corporation", "inc", "limited", "llc", "ltd", "plc"}
_COMPARED: Final = (
    "NetIncomeLoss",
    "ProfitLoss",
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "Assets",
    "StockholdersEquity",
    "NetCashProvidedByUsedInOperatingActivities",
)
_BYTES: Final = 32_000_000


def _listed(transport: HttpxSecOfficialTransport, cik: str) -> tuple[set[str], list[Any]]:
    """The names a number files under, and every filing on its list."""
    pages = "https://data.sec.gov/submissions/"
    first = json.loads(transport.get(f"{pages}CIK{cik}.json", maximum_bytes=_BYTES).content)
    filed = [first["filings"]["recent"]] + [
        json.loads(transport.get(pages + page["name"], maximum_bytes=_BYTES).content)
        for page in first["filings"]["files"]
    ]
    columns = ("filingDate", "form", "accessionNumber", "primaryDocument")
    names = {first["name"], *(one["name"] for one in first["formerNames"])}
    return names, [row for page in filed for row in zip(*map(page.get, columns), strict=True)]


def _figures(transport: HttpxSecOfficialTransport, cik: str, until: str) -> dict[Any, int]:
    """What a number's reports gave for the days before `until`, by figure and days."""
    address = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    told = json.loads(transport.get(address, maximum_bytes=_BYTES).content)["facts"]
    return {
        (tag, point.get("start"), point["end"]): point["val"]
        for tag in _COMPARED
        for point in told.get("us-gaap", {}).get(tag, {}).get("units", {}).get("USD", [])
        if point["end"] < until
    }


def _same(one: int, other: int) -> bool:
    """Whether two reports gave one figure, which one may give in thousands and one in millions."""
    unit = max(
        next(unit for unit in (10**6, 10**5, 10**3, 1) if x % unit == 0) for x in (one, other)
    )
    return one == other or abs(one - other) < unit


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def faults(transport: HttpxSecOfficialTransport, one: Succession) -> list[str]:
    """What the SEC's lists say against a row; none where it stands."""
    _, own = _listed(transport, one["cik"])
    names, theirs = _listed(transport, one["before"])
    found = [row for row in own if row[2] == one["notice"]]
    if not found or found[0][0] != one["since"] or not found[0][1].startswith("8-K12"):
        return ["its notice is not on the list, or not of that day"]

    def earlier(rows: list[Any]) -> int:
        return sum(row[1] in _REPORTS and row[0] < one["since"] for row in rows)

    where = f"{int(one['cik'])}/{one['notice'].replace('-', '')}/{found[0][3]}"
    address = f"https://www.sec.gov/Archives/edgar/data/{where}"
    page = transport.get(address, maximum_bytes=_BYTES).content.decode("utf-8", "replace")
    said = " ".join(_words(html.unescape(re.sub(r"<[^>]+>", " ", page))))
    before, after = (_figures(transport, one[key], one["since"]) for key in ("before", "cik"))
    both = before.keys() & after.keys()
    same = sum(_same(before[key], after[key]) for key in both)
    # Its first words but the legal form, which the notice may write another way,
    # and but the place the SEC adds behind a stroke.
    plain = [_words(name.split("/")[0]) for name in names]
    told = [[word for word in words if word not in _FORMS][:2] for words in plain]
    named = any(words and " ".join(words) in said for words in told)
    return [
        why
        for why, wrong in {
            "the new number had reported before": earlier(own) > 3,
            "the old number had not reported before": not earlier(theirs),
            f"the notice names none of {sorted(names)}": not named,
            f"only {same} of {len(both)} figures are the old number's": 2 * same < len(both),
        }.items()
        if wrong
    ]


@maintainer_entry
def main() -> int:
    agent, wrong = sec_user_agent(), 0
    assert agent is not None
    with closing(HttpxSecOfficialTransport(user_agent=agent, requests_per_second=2.0)) as sec:
        for one in SUCCESSIONS:
            try:
                why = faults(sec, one)
            except (RuntimeError, ValueError) as error:
                why = [str(error)]
            wrong += bool(why)
            print(one["cik"], "from", one["before"], one["since"], "; ".join(why) or "stands")
    return int(wrong > 0)


if __name__ == "__main__":
    raise SystemExit(main())
