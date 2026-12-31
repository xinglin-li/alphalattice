"""What the Models page reads: every trained model by its study, with what each training learned
from and leans on, and one a running strategy uses by the strategy's own record, the days its
updates added and the companies the last of them rated highest."""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import numpy as np
import pytest

from alphalattice.control.product_host.composition import strategy_documents, workbench_models
from alphalattice.control.product_host.composition.research_experiments import (
    ResearchExperimentApplication,
)
from alphalattice.control.product_host.composition.strategy_documents import publish
from alphalattice.control.product_host.composition.workbench_models import read_workbench_models
from alphalattice.control.task_control.model_file import read_model
from alphalattice.foundation.data_layer.history_file_results import JudgedTry
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.alpha_research.experiments.contracts import (
    AlphaExperimentCandidateResult,
)
from alphalattice.investment.portfolio_strategy_lab.application.model_trial import DayRead, facts
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_models.py"
TREND, REBOUND, FAILED = (UUID(int=n) for n in (1, 2, 3))
DAYS = [date(2026, 11, 2) + timedelta(days=n) for n in range(30)]
MONTHS = ("2026-07", "2026-10", "2027-01")
MODEL = read_model(
    b'name = "one"\nuniverse = "sp-500"\nahead = 5\n\n\ndef scores(day):\n    return {}\n'
)
NAMES = tuple(f"n{at:03}" for at in range(120))
RULE = {"months": 3, "purge": 5, "weights": [4, 3, 2, 1]}
VIEWS = ("OWN::rev_5::current", "RANKED::rev_5::current", "ALPHA_DEVELOPMENT_CANDIDATE::FAST::clv")


class _Kept:
    """What a store keeps of the models trained in it: a fit by its month, its seed, the recipe of
    its model and what each of its columns gained."""

    def __init__(self, *fits):
        self.fits = {f"{month} {seed} {recipe}": gains for month, seed, recipe, gains in fits}

    def development_category_identities(self, _):
        return tuple(self.fits)

    def _load(self, category, identity, *_):
        month, seed, recipe = identity.split()
        ended = date.fromisoformat(month + "-01")
        gained = [float(gain).hex() for gain in self.fits[identity]]
        return {
            "lifecycle-model-children": SimpleNamespace(
                vintage=month, seed=int(seed), prepared_hash=identity, estimator_hash=identity
            ),
            "lifecycle-prepared-refits": SimpleNamespace(
                plan=SimpleNamespace(
                    component_recipe_hash=recipe,
                    training_sessions=(ended.replace(year=ended.year - 5), ended),
                ),
                row_count=100 + ended.month,
            ),
            "model-estimator-content": SimpleNamespace(
                ordered_feature_ids=VIEWS, payload={"feature_gain_hex": gained} if gained else {}
            ),
        }[category]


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


def _summary(task):
    """What a study recorded of itself: the trend's is trained by the calendar, the rebound's
    compares two candidates over two folds, of which the second failed, and another weighs the
    candidates of others."""
    calendar = {"month_interval": 3, "purge_sessions": 5, "vintage_weights": (4, 3, 2, 1)}
    alpha = {"lifecycle": calendar} if task == TREND else {}
    study = {"document": {"alpha": alpha}, "program": {"program_hash": "program"}}
    if task == FAILED:
        return study | {"qualification_family": {}}
    days = ("train_start", "train_end", "validation_start", "validation_end")
    measured = {"mean_rank_ic": 0.03, "mean_gross_decile_spread": 0.001, "fold_coverage_mean": 0.98}
    rows = [
        {"candidate_id": "one", **measured},
        {"candidate_id": "two", **dict.fromkeys(measured)},
    ]
    assert rows[0].keys() <= AlphaExperimentCandidateResult.model_fields.keys()
    return study | {
        "execution_preview": {"folds": [{"fold_index": 0, **dict.fromkeys(days, "2026-01-02")}]},
        "result": {"candidates": rows},
    }


def _report(task, candidate, program):
    """The sealed report of one candidate, for the study's own Program."""
    assert (task, program) == (REBOUND, "program")
    folds = [SimpleNamespace(fold_index=n, rank_ic=SimpleNamespace(value=0.1)) for n in (0, 1)]
    return SimpleNamespace(
        metrics=SimpleNamespace(fold_metrics=folds) if candidate == "one" else None
    )


def _operations(running=()):
    rows = [_study(TREND, "G2_R0_TREND"), _study(REBOUND, "G6_R0_FAST_REBOUND")]
    rows += [_study(FAILED, "G2_R0_TREND", state="FAILED"), _study(FAILED, "x", kind="other")]
    artifact = SimpleNamespace(relative_path=Path(f"{blake3_filename(fixture_digest('own'))}.json"))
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
        experiments=SimpleNamespace(
            listing=lambda: {"experiments": rows},
            folder_of=lambda task: Path(str(task)),
            model_reading=lambda _task, _records, work_out: work_out(),
            summary=_summary,
            candidate_report=_report,
        ),
        workspace_session=SimpleNamespace(task_control_registry=registry, workspace=Path("w")),
        workspace_manifest=manifest,
        activations=SimpleNamespace(running=lambda: running),
        readbacks=SimpleNamespace(read=lambda _, make: make()),
        todays={},
        data_issues=SimpleNamespace(market=None),
        review=None,
    )


@pytest.fixture
def measured(monkeypatch):
    """What the studies' own runs recorded: the trend's two readings, the rebound's none; and what
    each study kept of its fits, the trend's by two seeds and the rebound's of a line."""
    own = {str(TREND): {"ic_mean": 0.03, "ic_t": 3.0, "held_excess": 0.01, "held_excess_t": 2.1}}
    monkeypatch.setattr(workbench_models.history, "read_study_measures", lambda _: own)
    trend = _Kept(
        ("2026-10", 1, "then", (3, 1, 4)),
        ("2026-07", 1, "then", (1, 0, 0)),
        ("2026-10", 2, "then", (0, 1, 1)),
    )
    kept = {
        str(TREND): trend,
        str(REBOUND): _Kept(("2026-10", 1, "line", ())),
        str(FAILED): _Kept(),
    }
    monkeypatch.setattr(
        workbench_models, "AlphaDevelopmentArtifactStore", lambda root: kept[root.parent.name]
    )
    names = {listing: (listing.upper(), f"{listing} Inc.") for listing in NAMES}
    monkeypatch.setattr(workbench_models, "company_names", lambda *_: {})
    monkeypatch.setattr(workbench_models, "listed_companies", lambda *_: names)


@pytest.mark.proves("product_host.the_models_page_reads_a_model_where_it_is_used")
def test_a_model_no_strategy_runs_has_what_its_study_measured(measured):
    """The newest first; a study that recorded nothing says nothing, and one that failed is none."""
    read = read_workbench_models(_operations(), {"language": ["en"]})
    assert [(m["task_id"], m["ic"], m["standing"], m["serves"]) for m in read["models"]] == [
        (str(REBOUND), None, None, []),
        (str(TREND), 0.03, "untold", []),
    ]
    rebound, trend = read["models"]
    assert (trend["excess_t"], trend["record"], trend["features"]) == (2.1, None, 2)
    assert (trend["first"], rebound["first"]) == (None, None)
    assert trend["name"] != rebound["name"] and "_" not in trend["name"] + rebound["name"]
    for query in ({"task": ["1"]}, {"language": ["fr"]}):
        with pytest.raises(LocalWebError):
            read_workbench_models(_operations(), query)


@pytest.mark.proves("product_host.the_models_page_says_what_a_model_learned_from")
def test_a_model_says_what_each_training_learned_from_and_what_the_newest_leans_on(measured):
    """The newest first; a factor's views count together and the fits of two seeds alike, and a
    line, which keeps no gain, leans on none."""
    rebound, trend = read_workbench_models(_operations(), {})["models"]
    assert trend["trainings"] == [
        {"month": "2026-10", "start": "2021-10-01", "end": "2026-10-01", "rows": 110, "ic": None},
        {"month": "2026-07", "start": "2021-07-01", "end": "2026-07-01", "rows": 107, "ic": None},
    ]
    assert trend["leans"] == [
        {"factor": "rev_5", "share": pytest.approx(0.5)},
        {"factor": "clv", "share": pytest.approx(0.5)},
    ]
    assert (len(rebound["trainings"]), rebound["leans"]) == (1, [])


@pytest.mark.proves("product_host.the_models_page_says_what_a_model_learned_from")
def test_a_study_says_how_it_made_its_model(measured):
    """One trained by the calendar says its rule, one over folds what it compared, each fold with
    the days its plan gave it, and one that weighs the candidates of others says neither."""
    rebound, trend = read_workbench_models(_operations(), {})["models"]
    assert (trend["rule"], rebound["rule"], trend["candidates"]) == (RULE, None, [])
    first, failed = rebound["candidates"]
    days = dict.fromkeys(("start", "end", "from", "to"), "2026-01-02")
    assert first["folds"] == [{"fold": 0, "ic": 0.1, **days}, {"fold": 1, "ic": 0.1}]
    assert (first["ic"], first["spread"], first["coverage"]) == (0.03, 0.001, 0.98)
    assert (failed["ic"], failed["folds"]) == (None, [])
    weighing = _operations()
    weighing.experiments.listing = lambda: {"experiments": [_study(FAILED, "G2_R0_TREND")]}
    weighing.workspace_session.task_control_registry.task = lambda _: SimpleNamespace(
        admitted_at=datetime(2026, 12, 9, tzinfo=UTC)
    )
    (weighs,) = read_workbench_models(weighing, {})["models"]
    assert (weighs["rule"], weighs["candidates"], weighs["unread"]) == (None, [], None)


@pytest.mark.proves("product_host.the_models_page_reads_a_model_where_it_is_used")
def test_a_model_written_as_a_file_stands_once_by_its_newest_judged_version(
    measured, monkeypatch, tmp_path
):
    """Three versions judged: the newest whose scorecard is here has the row, months and all. The
    files tried are counted once a visit, never where no model is shown, and a scorecard is opened
    once for every visit."""

    def scorecard(ranking):
        read = [DayRead(120, ranking + 0.01 * (at % 2), 0.02) for at in range(30)]
        return publish(tmp_path, facts(MODEL, DAYS, read, prices_through=DAYS[-1]))

    kept = {"lost": fixture_digest("lost"), "newer": scorecard(0.05), "older": scorecard(0.01)}
    monkeypatch.setattr(workbench_models, "opened_log", lambda: ("the log", "w"))
    tries = [JudgedTry(name, "goal", 10**15, digest) for name, digest in kept.items()]
    monkeypatch.setattr(workbench_models, "judged", lambda *_: tries)
    count = Mock(return_value=SimpleNamespace(files=3))
    monkeypatch.setattr(workbench_models, "counted", count)
    opened = Mock(wraps=strategy_documents.read)
    monkeypatch.setattr(strategy_documents, "read", opened)
    operations = _operations()
    operations.workspace_session.workspace = tmp_path

    models = read_workbench_models(operations, {"language": ["en"]})["models"]
    assert read_workbench_models(operations, {"language": ["en"]})["models"] == models

    here = [digest for (_, digest), _ in opened.call_args_list if digest != kept["lost"]]
    assert (sorted(here), count.call_count) == (sorted((kept["newer"], kept["older"])), 2)
    (own,) = [model for model in models if model["task_id"] is None]
    assert (own["trial"], own["goal"], own["name"]) == ("newer", "goal", "one")
    assert own["ic"] == pytest.approx(0.055)
    assert (own["standing"], own["sessions_missing"]) == ("short", 504 - 30)
    assert (own["first"], own["leans"], own["trainings"]) == (None, [], [])  # no study's
    assert [month["days"] for month in own["record"]["months"]] == [29, 1]

    del tries[1:]  # every version left was judged in another folder
    left = read_workbench_models(operations, {"language": ["en"]})
    assert (len(left["models"]), left["lost"], count.call_count) == (len(models) - 1, [], 2)

    damaged = scorecard(0.03)
    for path in tmp_path.rglob("*.json"):
        path.write_text("{", encoding="utf-8")
    tries.append(JudgedTry("damaged", "goal", 10**15, damaged))
    page = read_workbench_models(operations, {"language": ["en"]})
    assert (len(page["models"]), [one["trial"] for one in page["lost"]]) == (
        len(models) - 1,
        ["damaged"],
    )


@pytest.fixture
def installed(monkeypatch, tmp_path):
    """A running strategy's sealed record of the trend model over twenty sessions, and the last
    update's own days after them: one is of the record already, and one company is new. An update
    of another strategy, and one a day earlier, stand beside it; `update` adds a day's."""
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
        authority_hash="authority",
        ordered_listing_ids=NAMES,
        formation_sessions=DAYS[:20],
        holding_end_sessions=ends[:20],
        returns_hash="returns",
        components=[component],
    )
    folder = tmp_path / workbench_models.RESULT_CATEGORY
    folder.mkdir()
    updates = {}

    def update(package, day, rated):
        named = fixture_digest(f"{package} {day}")
        (folder / f"{named.replace(':', '-')}.json").write_bytes(b"{}")
        updates[named] = SimpleNamespace(
            strategy_package_hash=package,
            component_recipe_hash="recipe",
            observation_hash="observed",
            content_hash=named,
            formation_session=DAYS[0] + timedelta(days=day),
            ordered_listing_ids=(*NAMES[: len(rated)], "gone", NAMES[9]),
            scores=(*rated, None, 9.0),
            decision_eligible=(*[True for _ in rated], True, False),
        )

    for package, day, rated in (
        ("package", 28, (3, 2, 1)),
        ("package", 29, (1, 3, 2)),
        ("x", 30, ()),
    ):
        update(package, day, rated)
    store = SimpleNamespace(
        root=tmp_path,
        load_packed_bytes=lambda *, category, content_hash: lanes[content_hash].tobytes(),
        load=lambda *, content_hash, **_: updates[content_hash],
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
    alpha = _Kept(("2026-11", 1, "recipe", (0, 0, 1)), ("2026-12", 1, "another", (1, 0, 0)))
    alpha.load_frozen_observation_snapshot = lambda _: snapshot
    kept = alpha._load
    alpha._load = lambda category, *rest: (
        trained if category == "lifecycle-training-observations" else kept(category, *rest)
    )
    monkeypatch.setattr(workbench_models, "AlphaCurrentArtifactStore", lambda _: alpha)
    return SimpleNamespace(update=update, trained=alpha.fits)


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


@pytest.mark.proves("product_host.the_models_page_says_what_a_model_learned_from")
def test_a_model_in_use_is_trained_again_where_its_strategy_runs_and_says_whom_it_rates_highest(
    measured, installed
):
    """The workspace's store holds other models' fits, which are not its own; its ranks are those of
    the companies its strategy could choose from, beside the ranks of the update before."""
    model = read_workbench_models(_operations(running=("OWN",)), {})["models"][0]
    assert [one["month"] for one in model["trainings"]] == ["2026-11", "2026-10", "2026-07"]
    months = {month["month"]: month["ic"] for month in model["record"]["months"]}
    assert [one["ic"] for one in model["trainings"]] == [months["2026-11"], None, None]
    assert model["leans"] == [{"factor": "clv", "share": 1.0}, {"factor": "rev_5", "share": 0.0}]
    assert model["first"] == {
        "day": "2026-12-01",
        "rows": [
            {"name": "n001 Inc.", "ticker": "N001", "rank": 1, "before": 2},
            {"name": "n002 Inc.", "ticker": "N002", "rank": 2, "before": 3},
            {"name": "n000 Inc.", "ticker": "N000", "rank": 3, "before": 1},
        ],
    }


@pytest.mark.proves("product_host.a_model_that_cannot_be_read_is_named")
def test_one_damaged_training_says_so_on_its_own_model_and_the_others_stand(measured, installed):
    """The other keeps its trainings and is not worked out again; the damaged one is asked for at
    each read, and stands once its record is mended. A study that cannot be read is named."""
    host, worked = _operations(running=("OWN",)), Counter()

    def counted(_task, _records, work_out):
        worked["times"] += 1
        return work_out()

    host.experiments.model_reading = counted
    unknown = {"task_id": str(FAILED), "failure_code": "research_experiment.task_binding_mismatch"}
    rows = host.experiments.listing()["experiments"]
    host.experiments.listing = lambda: {"experiments": rows, "refusals": [unknown]}
    installed.trained["2026-12 spoiled recipe"] = ()
    damaged, sound = read_workbench_models(host, {})["models"]
    told = damaged["unread"]
    assert (told["task_id"], told["status"], damaged["trainings"]) == (str(TREND), "REFUSED", [])
    assert (damaged["rule"], damaged["candidates"]) == (None, [])
    assert (bool(damaged["name"]), len(damaged["serves"]), damaged["standing"]) == (True, 1, None)
    assert (sound["unread"], len(sound["trainings"])) == (None, 1)
    del installed.trained["2026-12 spoiled recipe"]
    page = read_workbench_models(host, {})
    assert (page["models"][0]["unread"], len(page["models"][0]["trainings"])) == (None, 3)
    assert (page["lost"], worked["times"]) == ([unknown], 3)
    host.experiments.listing = lambda: {"experiments": rows}  # as it answers with none refused
    assert read_workbench_models(host, {})["lost"] == []


@pytest.mark.proves("product_host.the_models_page_is_worked_out_once")
def test_a_model_is_worked_out_once_until_a_day_or_a_training_is_added(
    measured, installed, monkeypatch
):
    """In either language; the companies its last update rates highest are named at each ask."""
    worked = Counter()

    def counted(*given, own=workbench_models.model_record):
        worked["record"] += 1
        return own(*given)

    monkeypatch.setattr(workbench_models, "model_record", counted)
    host = _operations(running=("OWN",))
    first, again, other = (
        read_workbench_models(host, {"language": [language]}) for language in ("en", "en", "zh")
    )
    assert first == again and first["models"][0]["record"] == other["models"][0]["record"]
    assert worked["record"] == 1
    installed.update("package", 31, (2, 1, 3))
    day = read_workbench_models(host, {})["models"][0]["first"]
    assert (worked["record"], day["day"], day["rows"][0]["before"]) == (2, "2026-12-03", 2)
    installed.trained["2026-12 1 recipe"] = (1, 0, 0)
    newest = read_workbench_models(host, {})["models"][0]["trainings"][0]
    assert newest["month"] == "2026-12"


@pytest.mark.proves("product_host.the_models_page_is_worked_out_once")
def test_a_models_reading_is_kept_over_a_restart_until_a_record_is_added_or_its_study_refused(
    tmp_path,
):
    """A damaged entry is worked out again; a refused study is worked out at every read, and
    nothing of it is kept."""

    def started():
        host = ResearchExperimentApplication.__new__(ResearchExperimentApplication)
        host.session = SimpleNamespace(workspace=tmp_path)
        host._ledger, host._ledger_lock = {}, Lock()
        return host

    made = Counter()

    def read(*records):
        def work_out():
            made["times"] += 1
            return {"ic": 0.1 + 0.2, "trainings": [{"rows": made["times"]}]}

        return started().model_reading(TREND, records, work_out)

    first = read("code", ("day", None))
    assert (read("code", ("day", None)), made["times"]) == (first, 1)
    assert read("code", ("later", None))["trainings"] == [{"rows": 2}]
    (kept,) = tmp_path.rglob("*.json")
    kept.write_text("{", encoding="utf-8")
    assert read("code", ("later", None))["trainings"] == [{"rows": 3}]
    started().refuse_verification(TREND, "changed")
    assert not kept.exists()
    assert [read("code", ("later", None))["trainings"][0]["rows"] for _ in range(2)] == [4, 5]
    assert not kept.exists()


@pytest.mark.proves("product_host.the_models_page_is_worked_out_once")
def test_a_study_is_asked_what_it_measured_until_it_has_said_so(measured, monkeypatch):
    """What it recorded first stands, so then it is held; a model in use needs none of it. One
    whose ranking holds was read on the past days of today's list, where nobody can tell."""
    host, told = _operations(), {str(TREND): {"ic_mean": 0.03, "ic_t": 3.0}}
    monkeypatch.setattr(workbench_models.history, "read_study_measures", lambda _: {**told})
    assert [m["ic"] for m in read_workbench_models(host, {})["models"]] == [None, 0.03]
    told[str(REBOUND)] = {"ic_mean": 0.0, "ic_t": 0.0}
    assert [m["ic"] for m in read_workbench_models(host, {})["models"]] == [0.0, 0.03]
    told.clear()
    held = read_workbench_models(host, {})["models"]
    assert [(m["ic"], m["standing"]) for m in held] == [(0.0, "unproven"), (0.03, "untold")]


@pytest.mark.proves("product_host.the_models_page_reads_a_model_where_it_is_used")
@pytest.mark.parametrize(
    ("t", "days", "standing", "missing"),
    [
        pytest.param(2.4, 1008, "untold", 0, id="past-the-bar"),
        pytest.param(2.3, 1008, "unproven", 0, id="under-it-though-past-two"),
        pytest.param(9.0, 1007, "short", 1, id="a-day-too-few"),
        pytest.param(None, 200, "short", 808, id="fewer-than-are-kept-together"),
    ],
)
def test_a_study_that_says_what_it_kept_together_stands_by_it(
    measured, monkeypatch, t, days, standing, missing
):
    """At 63 sessions ahead 252 stay together, so four years are needed and the bar is 2.35."""
    own = {"ic_mean": 0.03, "ic_t": t, "n_obs.counted": days, "sessions_together": 252.0}
    monkeypatch.setattr(
        workbench_models.history, "read_study_measures", lambda _: {str(TREND): own}
    )
    (_, trend) = read_workbench_models(_operations(), {})["models"]
    assert (trend["standing"], trend["sessions_missing"]) == (standing, missing)
    assert trend["ic_t"] == t
