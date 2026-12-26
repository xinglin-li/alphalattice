"""The paper behind each installed formula, read from the one packaged table.

A catalogue's own ``literature_sources`` is part of the core bundle's identity and names a wrong
paper for some formulas, so no answer shows it for an installed formula: it shows this table's.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from importlib.resources import files
from typing import Any, Final, cast

from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    installed_formula_specs,
)

DOI_ADDRESS: Final = "https://doi.org/"
"""Where a paper is opened by its DOI."""
_ORIGINS: Final = {
    "common": "a common measure, from no one paper",
    "own": "AlphaLattice's own formula, from no paper",
}


def factor_papers() -> dict[str, Any]:
    """The table: `papers` by key, each formula's row, the paper `against` each family, and the
    one on what a factor earns once it is `published`.

    A formula's row holds its `family` and one of `paper` (a key), `person` (whom an indicator is
    named after) or `origin` (`common` or `own`: no paper).
    """
    table = files("alphalattice.foundation.resources").joinpath("knowledge/factor-papers.json")
    return cast(dict[str, Any], json.loads(table.read_text(encoding="utf-8")))


def cited_definitions(specifications: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Formulas as an answer shows them: `literature_sources` names the table's paper for an
    installed formula. A note the workspace wrote itself stays as written."""
    table = factor_papers()
    stated = {(s.formula_ref, s.literature_sources): s.factor_id for s in installed_formula_specs()}

    def source(one: Mapping[str, Any]) -> list[str]:
        name = stated.get((one["formula_ref"], tuple(one["literature_sources"])))
        if name is None:
            return list(one["literature_sources"])
        row = table["formulas"][name]
        if "paper" not in row:
            return [row.get("person") or _ORIGINS[row["origin"]]]
        paper = table["papers"][row["paper"]]
        return [
            f"{', '.join(paper['authors'])} ({paper['year']}). {paper['title']}. "
            f"{paper['journal']}. {DOI_ADDRESS}{paper['doi']}"
        ]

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
    """What the factor page names: each of these factors' row with the paper `against` its family,
    and every paper by its authors with their year, and its DOI. The workspace's own have none."""
    table = factor_papers()
    rows = {name: table["formulas"][name] for name in factor_ids if name in table["formulas"]}
    return {
        "factors": {
            name: row | {"against": table["against"][row["family"]]} for name, row in rows.items()
        },
        "papers": {
            key: {"by": f"{', '.join(paper['authors'])} {paper['year']}", "doi": paper["doi"]}
            for key, paper in table["papers"].items()
        },
        "published": table["published"],
        "papers_at": DOI_ADDRESS,
    }


__all__ = ["cited_answer", "cited_definitions", "factor_papers", "page_sources"]
