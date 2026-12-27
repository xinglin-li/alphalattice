"""The paper behind each installed formula: one table, every formula in it, no wrong one shown."""

import pytest

from alphalattice.capabilities.knowledge.known import entry_of_factor, known_sources
from alphalattice.foundation.feature_engine.catalog import papers as owner
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    installed_formula_specs,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/catalog/papers.py"
SPECS = {spec.factor_id: spec.model_dump(mode="json") for spec in installed_formula_specs()}
FORMULAS, PAPERS, COVERED = owner.factor_formulas(), known_sources(), entry_of_factor()


@pytest.mark.proves("feature_engine.each_formula_names_its_own_paper")
def test_every_installed_formula_has_one_source_and_what_is_known_of_it():
    """Each formula has a family and one source: a paper with its journal and DOI, a person or
    neither. The page names the entry that covers it, and every paper both name."""
    assert FORMULAS.keys() == SPECS.keys() == COVERED.keys() & SPECS.keys()
    for name, row in FORMULAS.items():
        (kind,) = row.keys() - {"family"}
        assert row["family"] and kind in {"paper", "person", "origin"}, name
        assert kind != "origin" or row[kind] in {"common", "own"}, name
        if kind == "paper":
            assert PAPERS[row[kind]].journal and PAPERS[row[kind]].doi, name
    page = owner.page_sources([*FORMULAS, "my_own_factor"])
    assert page["factors"].keys() == FORMULAS.keys()
    said = [page["published"], *(one for limits in page["known"].values() for one in limits)]
    assert all(one["en"] and one["zh"] for one in said)
    named = {by for one in said for by in one["by"]}
    named |= {row["paper"] for row in FORMULAS.values() if "paper" in row}
    assert page["papers"].keys() == named


@pytest.mark.proves("feature_engine.each_formula_names_its_own_paper")
@pytest.mark.parametrize(
    ("factor_id", "source"),
    [
        pytest.param(
            "residual_mom_252_21",
            "Blitz, Huij, Martens (2011). Residual momentum. Journal of Empirical Finance. "
            "https://doi.org/10.1016/j.jempfin.2011.01.003",
            id="a paper",
        ),
        pytest.param("cmf_21", "Marc Chaikin", id="a person's name"),
        pytest.param("dollar_volume_21", "a common measure, from no one paper", id="a common one"),
        pytest.param(
            "tail_resilience_252", "AlphaLattice's own formula, from no paper", id="our own"
        ),
    ],
)
def test_an_answer_names_the_tables_source_and_keeps_a_workspaces_own_note(factor_id, source):
    """Under another name an installed formula still has its paper; a note of its author stands."""
    spec = SPECS[factor_id]
    renamed, noted = spec | {"factor_id": "mine"}, spec | {"literature_sources": ["my own note"]}
    cited = owner.cited_answer({"definitions": [spec, renamed, noted]})["definitions"]
    assert cited == [one | {"literature_sources": [source]} for one in (spec, renamed)] + [noted]


@pytest.mark.proves("feature_engine.each_formula_names_its_own_paper")
def test_a_revision_shows_no_source_since_its_hash_binds_the_catalogues():
    """Every other word of the answer stands as it was."""
    spec = SPECS["coskew_252"]
    revision = {"revision_hash": "r", "features": [{"specification": spec}]}
    shown = owner.cited_answer({"status": "S", "base_revision": revision})
    bare = {name: value for name, value in spec.items() if name != "literature_sources"}
    features = [{"specification": bare}]
    assert shown == {"status": "S", "base_revision": revision | {"features": features}}
