"""Build the offline CIK name table from a saved Wikidata SPARQL JSON answer.

Its converter is of use here alone, so no environment holds it: run this with
`uv run --with opencc-python-reimplemented==0.1.7 python scripts/release/build_company_names.py`.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date
from importlib import import_module
from pathlib import Path
from typing import Any, TypedDict

from alphalattice.evidence.alternative_evidence.sources.issuer_numbers import (
    SUCCESSIONS,
    numbers,
)
from alphalattice.kernel.config import maintainer_entry

QUERY = """PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT ?item ?cik ?label WHERE {
  ?item wdt:P5531 ?cik ; rdfs:label ?label .
  FILTER(LANG(?label) IN ("zh-hans", "zh-cn", "zh"))
  FILTER NOT EXISTS { ?item wdt:P31 wd:Q5 . }
}
"""
LANGUAGE_ORDER = {"zh-hans": 0, "zh-cn": 1, "zh": 2}
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
LEGAL_FORM = re.compile(r"(?:股份有限公司|有限公司|公司)$")
GLOSS = re.compile(r"[()\uff08\uff09\[\]\u3010\u3011/]")
READ_BY_EYE: dict[str, str | None] = {
    # The label names a subsidiary, a product or another company.
    "0000882835": None,  # Roper: 'Media Cybernetics'
    "0000936340": None,  # DTE Energy: its gas subsidiary
    "0000072741": None,  # Eversource: its Connecticut subsidiary
    "0001711269": None,  # Evergy: Westar Energy
    "0001326801": None,  # Meta Platforms: the product Facebook
    "0000092230": None,  # Truist: BB&T
    "0001437107": None,  # Warner Bros. Discovery: Discovery
    "0002161815": None,  # Brookfield Corporation: Brookfield Asset Management, now apart
    "0001652044": None,  # Alphabet: Google, the company it took over from
    "0001466258": "特灵科技",  # Trane Technologies: Ingersoll Rand is another company now
    "0000896159": "安达保险",  # Chubb: the older Chubb it bought
    # The label is a name the company no longer has.
    "0001075531": None,  # Booking Holdings: Priceline
    "0001140859": None,  # Cencora: AmerisourceBergen
    "0001156039": None,  # Elevance Health: WellPoint
    "0000895126": None,  # Expand Energy: Chesapeake
    "0001418135": None,  # Keurig Dr Pepper: Dr Pepper Snapple
    "0001521332": "安波福",  # Aptiv: Delphi
    "0001730168": "博通",  # Broadcom: Broadcom Limited
    "0001478242": "艾昆纬",  # IQVIA: Quintiles
    "0000101829": None,  # RTX: Raytheon Technologies
    "0002041610": None,  # Paramount Skydance: Paramount Global
    "0000100517": "联合航空控股",  # United Airlines: United Continental
    "0001050446": None,  # Strategy: MicroStrategy
    "0001390777": "纽约梅隆银行",  # BNY: the older Bank of New York
    # The label translates the words of the name, or is not what the company calls itself.
    "0000723125": "美光科技",  # Micron: a mistyped label in every script
    "0000823768": None,  # WM: 'garbage disposal'
    "0001285785": "美盛",  # Mosaic: 'mosaic tiles'
    "0001561550": None,  # Datadog: 'data dog'
    "0001403568": None,  # Ulta Beauty: 'Utah beauty'
    "0000916365": None,  # Tractor Supply: 'tractor supply'
    "0001002047": None,  # NetApp: 'network appliance'
    "0001058090": None,  # Chipotle: a description of the food
    "0000815556": None,  # Fastenal
    "0000798354": None,  # Fiserv: 'First Service'
    "0000062709": None,  # Marsh
    "0001404912": None,  # KKR: its three founders' names
    "0000014693": "百富门",  # Brown-Forman
    "0000310158": "默沙东",  # Merck & Co.: Merck in China is the German company
    "0000827054": "微芯科技",  # Microchip
    "0000831259": "自由港麦克莫兰",  # Freeport-McMoRan
    "0000049826": "伊利诺伊工具",  # Illinois Tool Works
    "0000731766": "联合健康集团",  # UnitedHealth Group: its insurance business
    "0001120193": "纳斯达克",  # Nasdaq: 'options broker / exchange group'
}
"""What a reading of the S&P 500 and the Nasdaq-100 beside their listed names put right, by CIK:
the name the company uses in Chinese, or None where its English name stays."""


class Label(TypedDict):
    item: str
    cik: str
    language: str
    label: str


def fault(name: str) -> str | None:
    """Why a label is no company's Chinese name as it stands; None when it is one."""
    if not HAN.search(name):
        return "no_chinese_character"
    return "bracket_or_gloss" if GLOSS.search(name) else None


def _name(label: Label, simplified: Callable[[str], str]) -> str:
    value = label["label"].strip()
    if label["language"] == "zh":
        value = simplified(value)
    short = LEGAL_FORM.sub("", value).rstrip()
    return short if len(HAN.findall(short)) >= 2 else value


def followed(names: dict[str, str]) -> dict[str, str]:
    """The names, with that of each company that files under a new number since: Wikidata may still
    know it by an earlier one. One read by eye is as the reader left it."""
    found = dict(names)
    for cik in (one["cik"] for one in SUCCESSIONS):
        known = [names[one] for one in numbers(cik) if one in names]
        if known and cik not in READ_BY_EYE:
            found[cik] = known[0]
    return dict(sorted(found.items()))


def build_names(
    result: dict[str, Any], simplified: Callable[[str], str]
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Choose each item's best eligible label and retain only unambiguous CIK names. `simplified`
    writes a name in simplified characters, and one it would change is not taken."""
    candidates: dict[str, dict[str, list[tuple[Label, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    omitted: list[dict[str, str]] = []
    for row in result["results"]["bindings"]:
        label: Label = {
            "item": row["item"]["value"],
            "cik": row["cik"]["value"],
            "language": row["label"]["xml:lang"],
            "label": row["label"]["value"],
        }
        if not re.fullmatch(r"[0-9]{1,10}", label["cik"]) or not int(label["cik"]):
            omitted.append({**label, "reason": "invalid_cik"})
        elif label["language"] not in LANGUAGE_ORDER:
            omitted.append({**label, "reason": "unsupported_language"})
        elif reason := fault(name := _name(label, simplified)):
            omitted.append({**label, "reason": reason})
        elif simplified(name) != name:
            omitted.append({**label, "reason": "not_simplified"})
        else:
            candidates[label["cik"].zfill(10)][label["item"]].append((label, name))

    names: dict[str, str] = {}
    for cik, items in sorted(candidates.items()):
        selected: list[tuple[Label, str]] = []
        for labels in items.values():
            first, *remaining = sorted(
                labels, key=lambda pair: (LANGUAGE_ORDER[pair[0]["language"]], pair[0]["label"])
            )
            selected.append(first)
            omitted.extend({**label, "reason": "lower_priority_label"} for label, _ in remaining)
        if cik in READ_BY_EYE:
            omitted.extend({**label, "reason": "read_by_eye"} for label, _ in selected)
        elif len({name for _, name in selected}) > 1:
            omitted.extend({**label, "reason": "conflicting_cik"} for label, _ in selected)
        else:
            first, *duplicates = sorted(selected, key=lambda pair: pair[0]["item"])
            names[cik] = first[1]
            omitted.extend({**label, "reason": "duplicate_name"} for label, _ in duplicates)
    names |= {cik: name for cik, name in READ_BY_EYE.items() if name is not None}
    return followed(names), sorted(
        omitted, key=lambda row: (row["cik"], row["item"], row["language"], row["label"])
    )


def _write(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


@maintainer_entry
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Saved answer to QUERY in SPARQL JSON format")
    parser.add_argument("--date", type=date.fromisoformat, required=True, help="UTC query date")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--omitted", type=Path, required=True)
    args = parser.parse_args()

    result = json.loads(args.snapshot.read_text(encoding="utf-8"))
    converter = import_module("opencc").OpenCC("t2s")  # lazy: this command alone brings it
    names, omitted = build_names(result, converter.convert)
    if not names:
        parser.error("The snapshot contains no usable company names.")
    source = {
        "name": "Wikidata",
        "url": "https://query.wikidata.org/sparql",
        "query_date": args.date.isoformat(),
        "license": "CC0-1.0",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "query": QUERY,
        "converter": "opencc-python-reimplemented 0.1.7 (t2s)",
        "corrected": f"{len(READ_BY_EYE)} issuers by READ_BY_EYE, build_company_names.py",
    }
    _write(args.output, {"source": source, "names": names})
    _write(args.omitted, {"retained": len(names), "omitted": omitted})
    print(f"{len(names)} company names retained, {len(omitted)} source rows omitted.")


if __name__ == "__main__":
    main()
