"""Public facts about the shipped source adapters and the last checks of them."""

from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from alphalattice.kernel.clock import utc_now

type Language = Literal["en", "zh"]

_PACKAGE = Path(__file__).resolve().parents[2]
_MARKET = "foundation/market_data_ops/sources"
_EVIDENCE = "evidence/alternative_evidence/sources"
_PLUGIN = "protocols/plugin_contract"
_OWNERS = {
    "yahoo-finance": f"{_MARKET}/providers.py",
    "sec-edgar": f"{_EVIDENCE}/sec_edgar.py",
    "openbb": f"{_PLUGIN}/openbb.py",
    "akshare": f"{_PLUGIN}/akshare.py",
    "ccxt": f"{_PLUGIN}/ccxt.py",
    "local-file": f"{_MARKET}/local_file.py",
    "own-endpoint": f"{_PLUGIN}/data_source.py",
}
CHECKABLE = ("yahoo-finance", "sec-edgar")
RECEIPTS = Path(__file__).with_name("source-checks.json")
_FIELDS = ("name", "brings", "markets", "first_day", "key", "cost", "setup")
_OLD_AFTER_DAYS = 30
_WORDS = {
    "en": {"passed": "Passed", "failed": "Failed", "not_checked": "Not checked"},
    "zh": {"passed": "通过", "failed": "未通过", "not_checked": "未核验"},
}


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


@lru_cache(maxsize=4)
def declarations(root: Path = _PACKAGE) -> dict[str, dict[Language, dict[str, str]]]:
    """Read the one declaration beside each shipped adapter, including both languages."""
    known: dict[str, dict[Language, dict[str, str]]] = {}
    for source, owner in _OWNERS.items():
        path = (root / owner).with_name(f"{source}.source.json")
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"{path}: cannot read the source declaration") from error
        if not isinstance(doc, dict):
            raise ValueError(f"{path}: expected a source declaration object")
        for field in _FIELDS:
            pair = doc.get(field)
            if not isinstance(pair, list) or len(pair) != 2 or not all(map(_text, pair)):
                raise ValueError(f"{path}: {field} needs nonempty English and Chinese values")
        shared = ("terms", "start")
        for field in shared:
            if not _text(doc.get(field)):
                raise ValueError(f"{path}: {field} is missing or empty")
        if not doc["start"].startswith("alphalattice "):
            raise ValueError(f"{path}: start must be an AlphaLattice command")
        if not doc["terms"].startswith("https://"):
            raise ValueError(f"{path}: terms must be an absolute HTTPS link")
        known[source] = {
            "en": {**{key: doc[key][0] for key in _FIELDS}, **{key: doc[key] for key in shared}},
            "zh": {**{key: doc[key][1] for key in _FIELDS}, **{key: doc[key] for key in shared}},
        }
    return known


@lru_cache(maxsize=4)
def latest_checks(path: Path = RECEIPTS) -> dict[str, tuple[date, str]]:
    """Keep the newest check for each enabled probe without retaining any returned records."""
    newest: dict[str, tuple[date, str]] = {}
    checks = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(checks, list):
        raise ValueError(f"{path}: expected a list of source checks")
    for check in checks:
        fields = {"source", "day", "status", "seconds", "rows"}
        if not isinstance(check, dict) or check.keys() != fields:
            raise ValueError(f"{path}: invalid source check fields")
        source, status = check["source"], check["status"]
        day = date.fromisoformat(check["day"])
        if source not in CHECKABLE or status not in ("passed", "failed"):
            raise ValueError(f"{path}: invalid source check for {source}")
        if source not in newest or day >= newest[source][0]:
            newest[source] = (day, status)
    return newest


def source_rows(
    language: Language, *, receipts: Path = RECEIPTS, today: date | None = None
) -> dict[str, dict[str, str]]:
    """Project the same rows for the public reference and for lookup."""
    checks = latest_checks(receipts)
    words = _WORDS[language]
    as_of = today if today is not None else utc_now().date()
    rows = {}
    for source, declared in declarations().items():
        row = {"source": source, **declared[language]}
        if language == "zh" and row["terms"].startswith("https://alphalattice.dev/docs/guide/"):
            row["terms"] = row["terms"].replace("/docs/guide/", "/docs/zh/guide/", 1)
        if source in checks:
            day, status = checks[source]
            age = (as_of - day).days
            row.update(last_checked=day.isoformat(), check=words[status])
            if age > _OLD_AFTER_DAYS:
                row["check_age"] = f"{age} days ago" if language == "en" else f"{age} 天前"
        else:
            row["check"] = words["not_checked"]
        rows[source] = row
    return rows


def named_sources(sentence: str) -> tuple[str, ...]:
    """Recognize the full source name in either language, even beside Chinese text."""
    asked = sentence.casefold()
    return tuple(
        source
        for source, words in declarations().items()
        if any(
            re.search(r"(?<![a-z0-9])" + re.escape(name.casefold()) + r"(?![a-z0-9])", asked)
            for name in (source, words["en"]["name"], words["zh"]["name"])
        )
    )
