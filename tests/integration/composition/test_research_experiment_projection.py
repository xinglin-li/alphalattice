"""Which factor studies the factor page lists, and the one whose results it reads."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import research_experiment_projection as owner
from alphalattice.control.product_host.composition.task_kinds import RESEARCH_EXPERIMENT_TASK_KIND
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.web import LocalWebError

TEST_SOURCE = "src/alphalattice/control/product_host/composition/research_experiment_projection.py"
GOAL = str(UUID(int=7))


def _experiment(day, *, lifecycle=TaskLifecycle.SUCCEEDED, **document):
    """An experiment that last moved on `day`: a factor study unless its document says another."""
    return SimpleNamespace(
        task_id=UUID(int=day),
        task_kind=RESEARCH_EXPERIMENT_TASK_KIND,
        lifecycle=lifecycle,
        updated_at=datetime(2026, 12, day, tzinfo=UTC),
        document=document or {"factor": {"factor_ids": ["rev_5", "vol_21"]}},
    )


@pytest.fixture
def host(monkeypatch):
    """A Host of these experiments; `reads` names each one whose results were read back."""
    reads = []
    monkeypatch.setattr(owner, "ledger", lambda: ("log", None))
    monkeypatch.setattr(owner, "goals_of", lambda _log, _tasks: {str(UUID(int=9)): GOAL})
    declared = SimpleNamespace(title="Which factors work", objective="Which still tell?")
    monkeypatch.setattr(owner, "factor_test", lambda body, horizon: body | {"horizon": horizon})

    def readback(task_id):
        reads.append(task_id.int)
        return {"read": task_id.int}

    def made(*tasks):
        registry = SimpleNamespace(tasks=lambda: tasks)
        return SimpleNamespace(
            workspace_session=SimpleNamespace(task_control_registry=registry),
            goals=SimpleNamespace(store=SimpleNamespace(declaration_of=lambda _goal: declared)),
            experiments=SimpleNamespace(
                _of=lambda task: (SimpleNamespace(document=task.document), None), readback=readback
            ),
            reads=reads,
        )

    return made


@pytest.mark.proves("composition.the_factor_page_reads_one_study_at_a_time")
def test_the_finished_studies_stand_newest_first_and_only_one_is_read(host):
    """One under way is counted, one stopped and one of another kind are not. A study that names
    no horizon looks one session ahead."""
    own = host(
        _experiment(9),
        _experiment(12, factor={"factor_ids": ["rev_5"], "prediction_horizon_sessions": 21}),
        _experiment(13, lifecycle=TaskLifecycle.RUNNING),
        _experiment(14, lifecycle=TaskLifecycle.CANCELLED),
        _experiment(15, alpha={}),
    )

    newest = owner.read_workbench_factors(own, {})

    rows = [(UUID(row["study"]).int, row["title"], row["factors"]) for row in newest["studies"]]
    assert rows == [(12, None, 1), (9, "Which factors work", 2)]
    assert (newest["running"], newest["papers_at"]) == (1, "https://doi.org/")
    assert (newest["test"]["read"], newest["test"]["horizon"]) == (12, 21)
    named = owner.read_workbench_factors(own, {"study": [str(UUID(int=9))]})
    assert (named["test"]["read"], named["test"]["horizon"], own.reads) == (9, 1, [12, 9])


@pytest.mark.proves("composition.the_factor_page_reads_one_study_at_a_time")
def test_a_workspace_without_a_finished_study_reads_none(host):
    none = owner.read_workbench_factors(host(_experiment(9, lifecycle=TaskLifecycle.RUNNING)), {})
    assert (none["studies"], none["running"], none["test"]) == ([], 1, None)


@pytest.mark.proves("composition.the_factor_page_reads_one_study_at_a_time")
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"study": [str(UUID(int=9))]}, "local_web.query_parameter_invalid:study"),
        ({"task": ["1"]}, "workbench.query_field_unknown"),
    ],
    ids=["a study under way", "another field"],
)
def test_a_question_the_page_never_asks_is_refused(host, query, code):
    with pytest.raises(LocalWebError, match=code):
        owner.read_workbench_factors(host(_experiment(9, lifecycle=TaskLifecycle.RUNNING)), query)
