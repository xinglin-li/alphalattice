"""What the Models page reads: every trained model by its study, and one a running strategy uses by
the strategy's own record and the days its updates added."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import numpy as np
import pytest

from alphalattice.control.product_host.composition import workbench_models
from alphalattice.control.product_host.composition.workbench_models import read_workbench_models
from alphalattice.interface.local_application.web import LocalWebError
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_models.py"
TREND, REBOUND, FAILED = (UUID(int=n) for n in (1, 2, 3))
DAYS = [date(2026, 11, 2) + timedelta(days=n) for n in range(30)]
MONTHS = ("2026-07", "2026-10", "2027-01")
NAMES = tuple(f"n{at:03}" for at in range(120))


def _study(task, component, state="SUCCEEDED", kind=None):
    return {
        "task_id": str(task),
        "kind": kind or workbench_models.ALPHA_EXPERIMENT_KIND,
        "lifecycle": state,
        "component_recipe_id": component,
        "model_adapter_id": "lightgbm",
        "factor_ids": ["a", "b"],
        "sessions": {"start": "2024-01-02", "end": "2026-06-30"},
    }


def _operations(running=()):
    rows = [_study(TREND, "G2_R0_TREND"), _study(REBOUND, "G6_R0_FAST_REBOUND")]
    rows += [_study(FAILED, "G2_R0_TREND", state="FAILED"), _study(FAILED, "x", kind="other")]
    artifact = SimpleNamespace(relative_path=Path(f"{fixture_digest('own').split(':')[1]}.json"))
    manifest = SimpleNamespace(
        research_strategies=[SimpleNamespace(strategy_id="OWN", artifact=artifact)],
        decision_updates=[
            SimpleNamespace(strategy_package_id="OWN", strategy_package_hash="package")
        ],
        strategy_artifacts=[],
        score_inputs=[
            SimpleNamespace(
                component_id="trend", authority_relative_path="a", authority_hash="admission"
            )
        ],
    )
    made = {TREND: datetime(2026, 12, 1, tzinfo=UTC), REBOUND: datetime(2026, 12, 9, tzinfo=UTC)}
    registry = SimpleNamespace(task=lambda task: SimpleNamespace(admitted_at=made[task]))
    return SimpleNamespace(
        experiments=SimpleNamespace(listing=lambda: {"experiments": rows}),
        workspace_session=SimpleNamespace(task_control_registry=registry, workspace=Path("w")),
        workspace_manifest=manifest,
        activations=SimpleNamespace(running=lambda: running),
        readbacks=SimpleNamespace(read=lambda _, make: make()),
    )


@pytest.fixture
def measured(monkeypatch):
    """What the studies' own runs recorded: the trend's two readings, the rebound's none."""
    own = {str(TREND): {"ic_mean": 0.03, "ic_t": 3.0, "held_excess": 0.01, "held_excess_t": 2.1}}
    monkeypatch.setattr(workbench_models.history, "read_study_measures", lambda _: own)


@pytest.mark.proves("product_host.the_models_page_reads_a_model_where_it_is_used")
def test_a_model_no_strategy_runs_has_what_its_study_measured(measured):
    """The newest first; a study that recorded nothing says nothing, and one that failed is none."""
    read = read_workbench_models(_operations(), {"language": ["en"]})
    assert [(m["task_id"], m["ic"], m["standing"], m["serves"]) for m in read["models"]] == [
        (str(REBOUND), None, None, []),
        (str(TREND), 0.03, "holds", []),
    ]
    rebound, trend = read["models"]
    assert (trend["excess_t"], trend["record"], trend["features"]) == (2.1, None, 2)
    assert trend["name"] != rebound["name"] and "_" not in trend["name"] + rebound["name"]
    for query in ({"task": ["1"]}, {"language": ["fr"]}):
        with pytest.raises(LocalWebError):
            read_workbench_models(_operations(), query)


@pytest.fixture
def installed(monkeypatch, tmp_path):
    """A running strategy's sealed record of the trend model over twenty sessions, and the last
    update's own days after them: one is of the record already, and one company is new."""
    draw = np.random.default_rng(3)
    came = draw.normal(0, 0.02, (30, 120))
    scores = came + draw.normal(0, 0.02, came.shape)
    ends = [*DAYS[2:], DAYS[-1] + timedelta(days=1), DAYS[-1] + timedelta(days=2)]
    lanes = {"returns": came[:20], "scores": scores[:20]}
    component = SimpleNamespace(
        component_id="trend",
        component_recipe_hash="recipe",
        receipt_hash="receipt",
        task_id=TREND,
        scores_hash="scores",
        formation_sessions=DAYS[:20],
    )
    authority = SimpleNamespace(
        ordered_listing_ids=NAMES,
        formation_sessions=DAYS[:20],
        holding_end_sessions=ends[:20],
        returns_hash="returns",
        components=[component],
    )
    folder = tmp_path / workbench_models.RESULT_CATEGORY
    folder.mkdir()
    (folder / f"{fixture_digest('update').split(':')[1]}.json").write_bytes(b"{}")
    update = SimpleNamespace(
        strategy_package_hash="package",
        component_recipe_hash="recipe",
        observation_hash="observed",
        content_hash="update",
    )
    store = SimpleNamespace(
        root=tmp_path,
        load_packed_bytes=lambda *, category, content_hash: lanes[content_hash].tobytes(),
        load=lambda **_: update,
    )
    later = SimpleNamespace(
        formation_sessions=DAYS[19:],
        holding_end_sessions=ends[19:],
        ordered_listing_ids=(*NAMES[1:], "new"),
    )
    observed = (later, scores[19:], came[19:], np.ones((11, 120), dtype=bool))
    monkeypatch.setattr(workbench_models, "PortfolioResearchArtifactStore", lambda _: store)
    monkeypatch.setattr(workbench_models, "installed_authority", lambda *_: (tmp_path, authority))
    monkeypatch.setattr(workbench_models, "load_observations", lambda *_: observed)
    admission = SimpleNamespace(
        observations_hash="training",
        fit_vintages=MONTHS,
        component=SimpleNamespace(candidate_semantics="ALL_ELIGIBLE_FULL_UNIVERSE"),
    )
    monkeypatch.setattr(workbench_models, "read_lifecycle_admission", lambda *_, **__: admission)
    # A label of five sessions ahead: the first is known on the sixth session after its own.
    trained = SimpleNamespace(
        observation_hash="frozen", label_available_sessions=[None, DAYS[7], DAYS[8]]
    )
    snapshot = SimpleNamespace(formation_sessions=DAYS)
    alpha = SimpleNamespace(
        _load=lambda *_: trained, load_frozen_observation_snapshot=lambda _: snapshot
    )
    monkeypatch.setattr(workbench_models, "AlphaCurrentArtifactStore", lambda _: alpha)


@pytest.mark.proves("product_host.the_models_page_reads_a_model_where_it_is_used")
def test_a_model_a_running_strategy_uses_is_read_from_its_record_and_the_days_after_it(
    measured, installed
):
    """It stands first whenever it was made; its five-session returns end with the last update's."""
    first, second = read_workbench_models(_operations(running=("OWN",)), {})["models"]
    assert (first["task_id"], len(first["serves"]), second["serves"]) == (str(TREND), 1, [])
    record = first["record"]
    assert (record["horizon"], record["start"], record["end"]) == (5, "2026-11-02", "2026-11-27")
    assert record["days"] == 26  # 30 sessions, the last four without the five their return needs
    assert (record["trained"], record["next"], record["offered"]) == ("2026-10", "2027-01", None)
    assert (first["ic"], first["standing"]) == (record["ic"], record["standing"])
    assert first["ic"] != 0.03
