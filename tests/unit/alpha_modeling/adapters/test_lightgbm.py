"""Model text admission and the lifetime of local fit receipts."""

from types import ModuleType

import numpy as np
import pytest

TEST_SOURCE = "src/alphalattice/capabilities/alpha_modeling/adapters/lightgbm.py"


@pytest.mark.proves("alpha_modeling.model_text_admission_stays_with_its_fit_scope")
def test_a_model_text_named_in_another_scope_is_checked_before_native_load(monkeypatch):
    """A fit's scope can vouch only for its own in-memory estimator."""
    from alphalattice.capabilities.alpha_modeling.adapters import lightgbm as model_reader
    from alphalattice.capabilities.alpha_modeling.adapters.lightgbm_chronological import (
        CHRONOLOGICAL_LIGHTGBM_ADAPTER_ID,
        CHRONOLOGICAL_LIGHTGBM_CONTENT_FORMAT_ID,
        chronological_lightgbm_booster_cache,
    )
    from alphalattice.capabilities.alpha_modeling.contracts import AlphaEstimatorContent

    text = "This fragment has no model header."
    estimator = AlphaEstimatorContent.create(
        adapter_id=CHRONOLOGICAL_LIGHTGBM_ADAPTER_ID,
        content_format_id=CHRONOLOGICAL_LIGHTGBM_CONTENT_FORMAT_ID,
        ordered_feature_ids=("feature",),
        payload={"model_text": text},
    )

    def native_unreachable(**_kwargs):
        pytest.fail("an unreadable text reached native loading")

    def native_runtime(name: str) -> ModuleType:
        assert name == "lightgbm"
        native = ModuleType(name)
        native.Booster = native_unreachable
        return native

    monkeypatch.setattr(model_reader, "import_module", native_runtime)
    with chronological_lightgbm_booster_cache():
        model_reader.remember_fitted_lightgbm_model(estimator, text)
    with (
        chronological_lightgbm_booster_cache(),
        pytest.raises(
            model_reader.LightGBMModelTextInvalid, match="missing tree-model header"
        ) as refused,
    ):
        model_reader.load_lightgbm_model(estimator)
    assert refused.value.content_hash == estimator.content_hash
    assert refused.value.code == "alpha_modeling.model_text_invalid"


@pytest.mark.proves("alpha_modeling.model_text_sections_are_checked_before_native_loading")
@pytest.mark.parametrize(
    ("section", "field", "value", "fault"),
    [
        pytest.param("field", b"missing", b"", "field", id="unknown-field"),
        pytest.param("field", b"num_leaves", b"", "field", id="missing-field"),
        pytest.param("numbers", b"leaf_count", b"7", "length", id="wrong-array-length"),
        pytest.param("numbers", b"leaf_count", b"+1 +2", "unreadable", id="unreadable-array"),
        pytest.param("topology", "feature", 1, "outside the estimator axis", id="feature-axis"),
        pytest.param("topology", "left", (2,), "out of range", id="internal-child-range"),
        pytest.param("topology", "left", (-3,), "out of range", id="leaf-child-range"),
        pytest.param("topology", "right", (-1,), "more than one parent", id="second-parent"),
        pytest.param("topology", "cycle", (0,), "cyclic or unreachable", id="unreachable-tree"),
        pytest.param("category", b"index", 1.0, "invalid index", id="category-index"),
        pytest.param("category", b"cat_boundaries", b"1 2", "boundaries", id="category-origin"),
        pytest.param("category", b"cat_boundaries", b"0 1", "boundaries", id="category-end"),
        pytest.param("category", b"cat_boundaries", b"0 0 2", "boundaries", id="category-order"),
        pytest.param("tree", b"is_linear", b"1", "linear trees", id="linear-tree"),
        pytest.param("footer", b"unknown", b"null", "unknown section", id="unknown-section"),
    ],
)
def test_model_text_section_readers_refuse_an_invalid_field(section, field, value, fault):
    """Check isolated schema fragments in Python, independently of the native loader."""
    from alphalattice.capabilities.alpha_modeling.adapters import lightgbm as model_reader

    with pytest.raises(model_reader._InvalidModelStructure, match=fault):
        _read_model_text_section(section, field, value)


def _read_model_text_section(section, field, value):
    """Run the section reader without constructing a whole model."""
    from alphalattice.capabilities.alpha_modeling.adapters import lightgbm as model_reader

    if section == "field":
        rows = [b"num_leaves=1", field + b"=1"] if field == b"missing" else []
        model_reader._fields(rows, frozenset({b"num_leaves"}))
    elif section == "numbers":
        model_reader._numbers(value, field, 2)
    elif section == "topology":
        if field == "cycle":
            left, right = (-1, 1), (-2, -3)
        elif field == "feature":
            left, right = (-1,), (-2,)
        else:
            left, right = (value, (-2,)) if field == "left" else ((-1,), value)
        features = np.full(len(left), value if field == "feature" else 0)
        tree = model_reader._TreeSplits(features, np.array(left), np.array(right))
        model_reader._check_topology([tree, tree], 1)
    elif section == "category":
        fields = {b"cat_boundaries": b"0 2", b"cat_threshold": b"1 2"}
        if field == b"cat_boundaries":
            fields[field] = value
        if value == b"0 0 2":
            model_reader._check_categories(fields, np.array([1, 1]), np.array([0.0, 1.0]), 2)
        else:
            threshold = value if field == b"index" else 0.0
            model_reader._check_categories(fields, np.array([1]), np.array([threshold]), 1)
    elif section == "tree":
        # A lone schema fragment has no model header, manifest, or footer.
        fields = dict.fromkeys(model_reader._TREE_FIELDS, b"")
        fields[b"num_leaves"] = b"1"
        fields[field] = value
        fragment = b"\n".join([b"Tree=0", *(key + b"=" + val for key, val in fields.items())])
        model_reader._check_tree(fragment, 0)
    else:
        model_reader._check_footer(b"end of trees\n\n" + field + b":" + value, frozenset())
