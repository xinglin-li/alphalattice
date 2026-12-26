"""The paper behind each installed formula: one table, every formula in it, no wrong one shown."""

import pytest

from alphalattice.foundation.feature_engine.catalog import papers as owner
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    installed_formula_specs,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/catalog/papers.py"
SPECS = {spec.factor_id: spec.model_dump(mode="json") for spec in installed_formula_specs()}
TABLE = owner.factor_papers()


@pytest.mark.proves("feature_engine.each_formula_names_its_own_paper")
def test_every_installed_formula_and_every_paper_is_whole():
    """Each formula has a family and one source; each paper says who, when and what, is opened by
    its DOI, and is named by a formula, a family or the word on published factors."""
    papers, against, formulas = TABLE["papers"], TABLE["against"], TABLE["formulas"]
    assert formulas.keys() == SPECS.keys()
    for name, row in formulas.items():
        (kind,) = row.keys() - {"family"}
        assert row["family"] in against and kind in {"paper", "person", "origin"}, name
        assert row[kind] in papers if kind == "paper" else row[kind], name
        assert kind != "origin" or row[kind] in {"common", "own"}, name
    for key, paper in papers.items():
        assert all(paper["authors"]) and paper["authors"] and paper["title"], key
        assert paper["journal"] and 1900 < paper["year"] < 2100, key
        assert paper["doi"].startswith("10."), key
    named = {row.get("paper") for row in formulas.values()} | {*against.values()}
    assert (named | {TABLE["published"]}) - {None} == papers.keys()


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
def test_an_answer_names_the_tables_source_and_keeps_a_workspaces_own_note(
    monkeypatch, factor_id, source
):
    """Under another name an installed formula still has its paper; a note of its author stands."""
    monkeypatch.setattr(owner, "factor_papers", lambda: TABLE)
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
