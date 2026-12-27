"""The paper behind each installed formula, read from the packaged knowledge.

A catalogue's own ``literature_sources`` is part of the core bundle's identity and names a wrong
paper for some formulas, so no answer shows it for an installed formula: it shows the paper that
`knowledge/factor-formulas.json` gives it, from the one table of sources (`known_sources`).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from functools import cache
from importlib.resources import files
from typing import Any, Final, cast

from alphalattice.capabilities.knowledge.known import (
    DOI_ADDRESS,
    Said,
    entry_of_factor,
    known_entries,
    known_sources,
)
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    installed_formula_specs,
)

_ORIGINS: Final = {
    "common": "a common measure, from no one paper",
    "own": "AlphaLattice's own formula, from no paper",
}
_AFTER_PUBLICATION: Final = "trap/after-publication"
"""What a published factor earns afterwards, shown beside every formula that has a paper."""


@cache
def factor_formulas() -> Mapping[str, Mapping[str, str]]:
    """Each installed formula's row, read once a process: its `family` and one of `paper` (a
    source's key), `person` (whom an indicator is named after) or `origin` (`common` or `own`:
    no paper)."""
    table = files("alphalattice.foundation.resources").joinpath("knowledge/factor-formulas.json")
    return cast(Mapping[str, Mapping[str, str]], json.loads(table.read_text(encoding="utf-8")))


def cited_definitions(specifications: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Formulas as an answer shows them: `literature_sources` names the table's paper for an
    installed formula. A note the workspace wrote itself stays as written."""
    formulas = factor_formulas()
    stated = {(s.formula_ref, s.literature_sources): s.factor_id for s in installed_formula_specs()}

    def source(one: Mapping[str, Any]) -> list[str]:
        name = stated.get((one["formula_ref"], tuple(one["literature_sources"])))
        if name is None:
            return list(one["literature_sources"])
        row = formulas[name]
        if "paper" not in row:
            return [row.get("person") or _ORIGINS[row["origin"]]]
        return [known_sources()[row["paper"]].cited]

    return [{**one, "literature_sources": source(one)} for one in specifications]


def cited_answer(answer: Mapping[str, Any]) -> dict[str, Any]:
    """A formula answer with the table's papers. A revision in it binds the catalogue's own
    sources by its hash, so they are left out of it."""
    cited: dict[str, Any] = {**answer}
    for key in ("registered_formulas", "definitions"):
        if key in answer:
            cited[key] = cited_definitions(answer[key])
    for key in ("base_revision", "candidate_revision"):
        if key in answer:
            cited[key] = answer[key] | {
                "features": [
                    one
                    | {
                        "specification": {
                            name: value
                            for name, value in one["specification"].items()
                            if name != "literature_sources"
                        }
                    }
                    for one in answer[key]["features"]
                ]
            }
    return cited


def page_sources(factor_ids: Iterable[str]) -> dict[str, Any]:
    """What the factor page names: each of these factors' row with the entry that covers it
    (`known`), what those entries say of its limits, and the papers of both by their authors with
    their year, and their DOI. The workspace's own factors have none."""
    formulas, entries = factor_formulas(), known_entries()
    covered = entry_of_factor()
    rows = {
        name: {**formulas[name], "known": covered[name]} for name in factor_ids if name in formulas
    }
    said = {
        key: [_said(entries[key].fails), _said(entries[key].against)]
        for key in {row["known"] for row in rows.values()}
    }
    published = _said(entries[_AFTER_PUBLICATION].claim)
    named = {row["paper"] for row in rows.values() if "paper" in row}
    named |= {by for limits in (*said.values(), [published]) for one in limits for by in one["by"]}
    return {
        "factors": rows,
        "known": said,
        "published": published,
        "papers": {
            key: {"by": f"{', '.join(paper.authors)} {paper.year}", "doi": paper.doi}
            for key in sorted(named)
            if (paper := known_sources()[key]).doi
        },
        "papers_at": DOI_ADDRESS,
    }


def _said(part: Said) -> dict[str, Any]:
    """One statement of an entry in both languages, with the papers it rests on."""
    papers = [by for by in part.by if by in known_sources() and known_sources()[by].doi]
    return {"en": part.en, "zh": part.zh, "by": papers}


__all__ = ["cited_answer", "cited_definitions", "factor_formulas", "page_sources"]
