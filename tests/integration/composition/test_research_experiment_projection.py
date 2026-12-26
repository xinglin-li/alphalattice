"""Which factor studies the factor page lists, and the one whose results it reads."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.capabilities.knowledge.known import known_entries
from alphalattice.control.product_host.composition import research_experiment_projection as owner
from alphalattice.control.product_host.composition.research_experiments import (
    ResearchExperimentApplication,
)
from alphalattice.control.product_host.composition.task_kinds import RESEARCH_EXPERIMENT_TASK_KIND
from alphalattice.control.product_host.publication.goals import session_work_declaration
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.protocols.research_authoring.contracts import AuthoringError

TEST_SOURCE = "src/alphalattice/control/product_host/composition/research_experiment_projection.py"
GOAL = str(UUID(int=7))
MISMATCH = "research_experiment.task_binding_mismatch"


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
    """A Host of these experiments; `reads` names each one whose results were read back. One
    whose document is `unbound` has a plan that cannot be read, and `lost` are the Tasks whose
    own record cannot be; the results of the day `spoiled` are refused."""
    reads = []
    monkeypatch.setattr(owner, "ledger", lambda: ("log", None))
    monkeypatch.setattr(owner, "goals_of", lambda _log, _tasks: {str(UUID(int=9)): GOAL})
    declared = SimpleNamespace(title="Which factors work", objective="Which still tell?")
    monkeypatch.setattr(owner, "factor_test", lambda body, horizon: body | {"horizon": horizon})

    def planned(task):
        if "unbound" in task.document:
            raise AuthoringError(MISMATCH)
        return SimpleNamespace(document=task.document), None

    def made(*tasks, lost=(), spoiled=None):
        def readback(task_id):
            reads.append(task_id.int)
            if task_id.int == spoiled:
                raise AuthoringError("factor_research.verified_readback_unavailable")
            return {"read": task_id.int, "factors": [{"factor": "rev_5"}, {"factor": "mine"}]}

        batch = SimpleNamespace(records=tasks, refused_task_ids=lost)
        registry = SimpleNamespace(record_collection=lambda: batch)
        studies = SimpleNamespace(_of=planned)
        return SimpleNamespace(
            workspace_session=SimpleNamespace(task_control_registry=registry),
            goals=SimpleNamespace(store=SimpleNamespace(declaration_of=lambda _goal: declared)),
            experiments=SimpleNamespace(
                plans=lambda some: ResearchExperimentApplication.plans(studies, some),
                readback=readback,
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
    assert newest["running"] == 1
    sources = newest["sources"]
    known = "factor/short-term-reversal"
    rev_5 = {"family": "reversal", "paper": "jegadeesh90", "known": known}
    assert (sources["factors"], sources["papers_at"]) == ({"rev_5": rev_5}, "https://doi.org/")
    paper = {"by": "Jegadeesh 1990", "doi": "10.1111/j.1540-6261.1990.tb05110.x"}
    assert sources["papers"]["jegadeesh90"] == paper
    limits = [getattr(known_entries()[known], part) for part in ("fails", "against")]
    assert [(one["en"], one["zh"]) for one in sources["known"][known]] == [
        (one.en, one.zh) for one in limits
    ]
    assert (newest["test"]["read"], newest["test"]["horizon"]) == (12, 21)
    named = owner.read_workbench_factors(own, {"study": [str(UUID(int=9))]})
    assert (named["test"]["read"], named["test"]["horizon"], own.reads) == (9, 1, [12, 9])


@pytest.mark.proves("composition.the_factor_page_reads_one_study_at_a_time")
def test_a_test_a_session_ran_by_itself_has_no_question_of_a_persons(host):
    """Its page names it by its day, and still leads to the work it stands in."""
    own = host(_experiment(9))
    opened = SimpleNamespace(**session_work_declaration("EXPERIMENT_PLAN", "codex"))
    own.goals.store.declaration_of = lambda _goal: opened

    (row,) = owner.read_workbench_factors(own, {})["studies"]

    assert (row["title"], row["question"], row["goal_id"]) == (None, None, GOAL)


@pytest.mark.proves("composition.one_bad_study_never_takes_the_factor_page")
def test_a_study_whose_plan_cannot_be_read_is_named_beside_those_that_can(host):
    """regression: one saved study of an older workspace, refused by its own plan, took the whole
    page away. A Task whose record is lost is named too, and one of them asked for by its address
    leaves the list to choose another from."""
    gone = str(UUID(int=20))
    own = host(_experiment(9), _experiment(10, unbound=True), _experiment(12), lost=(gone,))

    page = owner.read_workbench_factors(own, {})

    assert [UUID(row["study"]).int for row in page["studies"]] == [12, 9]
    assert (page["test"]["read"], page["unread"]) == (12, None)
    named = [(one["task_id"], one["failure_code"]) for one in page["lost"]]
    unread = "task_control.database_authority_unreadable"
    assert named == [(gone, unread), (str(UUID(int=10)), MISMATCH)]
    asked = owner.read_workbench_factors(own, {"study": [str(UUID(int=10))]})
    assert (asked["test"], asked["unread"]["failure_code"], len(asked["studies"])) == (
        None,
        MISMATCH,
        2,
    )


@pytest.mark.proves("composition.one_bad_study_never_takes_the_factor_page")
def test_the_list_stands_where_the_newest_studys_results_cannot_be_read_back(host):
    """regression: the page had nothing left to choose another study from."""
    own = host(_experiment(9), _experiment(12), spoiled=12)

    page = owner.read_workbench_factors(own, {})

    assert [UUID(row["study"]).int for row in page["studies"]] == [12, 9]
    assert (page["test"], page["lost"]) == (None, [])
    assert (page["unread"]["task_id"], page["unread"]["failure_code"]) == (
        str(UUID(int=12)),
        "factor_research.verified_readback_unavailable",
    )
    other = owner.read_workbench_factors(own, {"study": [str(UUID(int=9))]})
    assert (other["test"]["read"], other["unread"]) == (9, None)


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
