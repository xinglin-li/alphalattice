"""The paper behind each installed formula: one table, every formula in it, no wrong one shown."""

import json

import pytest

from alphalattice.capabilities.knowledge.known import entry_of_factor, known_sources
from alphalattice.foundation.feature_engine.catalog import papers as owner
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.research import (
    ResearchFeatureChange,
    plan_research_feature_change,
    research_feature_controls,
)
from alphalattice.foundation.feature_engine.catalog.service import FeatureCatalogCrudPlanner
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    default_extension_kernel_registry,
    installed_formula_specs,
)
from tests._support.identity_fixtures import fixture_digest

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
            "residual_reversal_vol_scaled_5",
            "Blitz, Huij, Lansdorp, Verbeek (2013). Short-term residual reversal. "
            "Journal of Financial Markets. https://doi.org/10.1016/j.finmar.2012.10.005",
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


@pytest.mark.proves("feature_engine.each_formula_names_its_own_paper")
@pytest.mark.parametrize("factor_id", ["mom_252_21", "coskew_252"], ids=str)
def test_a_definition_that_was_read_is_taken_when_it_is_sent_back(factor_id):
    """The editor and an agent send the object they read, so nothing for a reader stands in it."""
    controls = json.loads(json.dumps(owner.cited_answer(research_feature_controls())))
    [read] = [v for v in controls["registered_formulas"] if v["factor_id"] == factor_id]
    catalog = FeatureCatalog.load()
    base = FeatureCatalogCrudPlanner(default_extension_kernel_registry()).revision(catalog)
    request = {
        "input_binding_hash": fixture_digest("input"),
        "base_revision_hash": base.revision_hash,
        "edits": [{"operation": "UPDATE", "factor_id": factor_id, "specification": read}],
        "reason": "the definition as it was read",
    }
    planned = plan_research_feature_change(
        catalog=catalog,
        base=base,
        source_panel_snapshot_hash=fixture_digest("panel"),
        request=ResearchFeatureChange.model_validate_json(json.dumps(request)),
    )
    held = {v.factor_id: v.specification.formula for v in planned.candidate.features}
    assert held[factor_id] == read["formula"]
