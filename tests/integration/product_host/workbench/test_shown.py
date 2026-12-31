"""What a real page of a real Host tells the person's agent, and what is kept of it: nothing."""

import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from urllib.parse import urlencode
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import (
    company_days,
    company_name_display,
    record_operations,
    strategy_board,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    DECISION_ADVANCEMENT_SCHEMA,
)
from alphalattice.control.product_host.workbench import shown as workbench_shown
from alphalattice.interface.local_application.cli_contract import refusal_code
from alphalattice.interface.local_application.client import LocalResearchClient
from alphalattice.interface.local_application.shown_pages import Kind, ShownPage, read_address
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import data_root
from tests._support.portfolio_strategy_lab_fixtures import live  # noqa: F401
from tests.portfolio_strategy_lab.host_requests import _json

TEST_SOURCE = "src/alphalattice/control/product_host/workbench/shown.py"
WORK, TASK, OTHER = str(UUID(int=7)), str(UUID(int=8)), str(UUID(int=0xD))
TRY, STUDY, MODEL, UPDATE = (str(UUID(int=0x10 + n)) for n in range(4))
KINDS = {TASK: "portfolio.policy", STUDY: "factor.screening", MODEL: "alpha.model"}


def _task(value: str) -> Any:
    """A Task of the workspace as Task Control records it: a study by its program's kind, one of
    another owner, or a dated update by its schema."""
    if value not in (*KINDS, UPDATE, OTHER):
        raise KeyError(value)
    plan = {"plan": {"program": {"kind": KINDS.get(value)}}}
    schema = DECISION_ADVANCEMENT_SCHEMA if value == UPDATE else "plan"
    return SimpleNamespace(
        task_kind="research_experiment" if value in KINDS else "workspace_data_update",
        input=SimpleNamespace(payload=plan, input_schema_id=schema),
    )


DAY = "1987-10-19"


def _read(host: Any, page: str | None, **more: str) -> dict[str, Any]:
    said = None if page is None else urlencode({"id": page, **more})
    return _json(host, "/api/activity?limit=1", page=said)


def _kept(root: Path) -> Iterator[tuple[Path, bytes]]:
    for path in root.rglob("*"):
        if path.is_file():
            yield path, path.read_bytes()


@pytest.mark.proves("product_host.an_agent_is_told_what_is_open")
def test_a_page_tells_the_agent_what_is_open_and_nothing_keeps_it(
    live,  # noqa: F811
    tmp_path,
    caplog,
    monkeypatch,
) -> None:
    """The boundary is the served Host itself: the page's read, the client's command and every file
    the Host writes. Only the whole of them shows that an address told is an address nobody kept."""
    agent, page = LocalResearchClient(live.workspace), "f" * 32
    assert agent.workbench_show()["pages"] == []
    assert "show" not in _read(live, None)
    assert len(agent.workbench_show()["said"]) == 1, "a page of an older version is open"
    factor = live.operations.workspace_session  # a factor of this workspace, and one of nobody's
    from alphalattice.control.product_host.research_authoring.feature_activations import (
        workspace_feature_catalog,
    )

    known = workspace_feature_catalog(factor.workspace).factor_ids[0]
    at = {"page": "factor", "card": known, "date": DAY, "study": WORK, "q": "zebrafish"}
    _read(live, page, at=urlencode(at))
    (shown,) = agent.workbench_show()["pages"]
    assert (shown["page"], shown["days"]) == ("factor", [DAY])
    assert [(one["kind"], one["id"]) for one in shown["opens"]] == [("factor", known)]
    assert shown["command"].endswith("study list")
    # A page that is asked says in its next read what it did, and the command waits for it.
    assert refusal_code(agent.workbench_open("nobody's")) == "workbench.record_unknown"
    asked = ("Calm ten", {"page": "strategies", "strategy": "S"})
    monkeypatch.setattr(workbench_shown.Owners, "address", lambda *_: asked)
    answers: list[dict[str, Any]] = []
    asking = threading.Thread(target=lambda: answers.append(agent.workbench_open("S", "NVDA")))
    asking.start()
    while (offer := _read(live, page, at=urlencode(at)).get("show")) is None:
        assert asking.is_alive()
    assert offer["address"] == {"page": "strategies", "strategy": "S"}
    _read(live, page, at="page=strategies&strategy=S", opened=offer["id"])
    asking.join(timeout=30)
    assert [one["status"] for one in answers] == ["WORKBENCH_OPENED"]
    roots = {tmp_path, data_root()}  # the workspace, and the history of this machine
    live.stop()  # and lets go of its files
    said = (DAY, "zebrafish", page, offer["id"])
    held = [
        (path.name, one)
        for root in roots
        for path, body in _kept(root)
        for one in said
        if one.encode() in body
    ]
    assert held == []
    assert not [one for one in said if one in caplog.text]


@pytest.fixture
def owners(tmp_path, monkeypatch) -> workbench_shown.Owners:
    """The owners of one workspace: a work, a Task, a strategy at work and one company."""
    rows = [{"key": TASK, "runs_as": "MY_OWN", "name": "Calm ten", "forward": True}]
    monkeypatch.setattr(strategy_board, "strategy_board", lambda *_: {"strategies": rows})
    entry = {WORK: (WORK, "Which factors"), WORK[-8:]: (WORK, "Which factors")}
    monkeypatch.setattr(record_operations, "entry_title", entry.get)
    monkeypatch.setattr(workbench_shown, "opened_log", lambda: (None, "w"))
    tried = {TRY: (WORK, "Lowest beta"), OTHER: (OTHER, "Alone")}
    monkeypatch.setattr(workbench_shown, "tried_for", lambda _log, _w, value: tried.get(value))
    monkeypatch.setattr(company_name_display, "company_names", lambda *_: {"NVDA": "Nvidia"})
    registry = SimpleNamespace(task=lambda task: _task(str(task)))
    session = SimpleNamespace(workspace=tmp_path, task_control_registry=registry)
    operations: Any = SimpleNamespace(workspace_session=session, review=None)
    made = workbench_shown.Owners(operations)
    return made


@pytest.mark.parametrize(
    ("kind", "value", "name", "operation"),
    [
        pytest.param("work", WORK, "Which factors", "RECORD_SHOW", id="work"),
        pytest.param("strategy", "MY_OWN", "Calm ten", "STRATEGY_WATCH", id="strategy"),
        pytest.param("strategy", TASK, "Calm ten", "STRATEGY_WATCH", id="strategy by its id"),
        pytest.param("company", "NVDA", "Nvidia", "ANALYZE_LOOK", id="company"),
        pytest.param("book", TASK, "Calm ten", "PORTFOLIO_READBACK", id="book"),
        pytest.param("study", STUDY, None, "EXPERIMENT_READBACK", id="study"),
        pytest.param("update", UPDATE, None, "RESEARCH_UPDATE_READBACK", id="update"),
        pytest.param("task", OTHER, None, "STATUS", id="task"),
        pytest.param("model", MODEL, None, "EXPERIMENT_READBACK", id="model"),
        pytest.param("try", TRY, "Lowest beta", "EXPERIENCE_RESEARCH", id="try"),
        pytest.param("try", OTHER, "Alone", "RECORD_SHOW", id="try of no goal"),
    ],
)
@pytest.mark.proves("product_host.an_agent_is_told_what_is_open")
def test_each_thing_has_its_owners_name_and_read(
    owners, kind: Kind, value: str, name: str | None, operation: str
) -> None:
    """A thing of the workspace is told by its owner's name, with the request that reads it."""
    told = owners.told(kind, value)
    assert (told[0], told[1]["operation"]) == (name, operation)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        pytest.param("work", TASK, id="work"),
        pytest.param("strategy", "THEIRS", id="strategy"),
        pytest.param("company", "ZZZZ", id="company"),
        pytest.param("study", WORK, id="study"),
        pytest.param("study", OTHER, id="study of another owner"),
        pytest.param("update", STUDY, id="update of another owner"),
        pytest.param("book", STUDY, id="book of another owner"),
        pytest.param("model", STUDY, id="model of another kind"),
        pytest.param("try", WORK, id="try"),
        pytest.param("factor", "no_such_factor", id="factor"),
        pytest.param("foundation", "blake3:" + "0" * 64, id="foundation"),
        pytest.param("step", "s1", id="step"),
    ],
)
@pytest.mark.proves("product_host.an_agent_is_told_what_is_open")
def test_an_id_of_nobodys_is_not_told(owners, kind: Kind, value: str) -> None:
    """What no owner of this workspace holds is dropped, whatever its form."""
    assert owners.told(kind, value) is None


@pytest.mark.proves("product_host.an_agent_is_told_what_is_open")
def test_a_company_is_told_with_the_reason_its_page_gives(owners, monkeypatch) -> None:
    """Of the day and the book the page shows; a company of a page with no book has no reason."""
    asked = []
    page = {"date": DAY, "said": "momentum rank up from 40 to 6", "places": {"in": 35}}
    monkeypatch.setattr(
        company_days, "read_workbench_company", lambda _, query: asked.append(query) or page
    )

    def said(at: str) -> dict[str, object]:
        shown = ShownPage(read_address(at), utc_now(), hidden=False, touched=0.0, heard=0.0)
        return workbench_shown.page_told(shown, owners)

    def held(at: str) -> object:
        opens: Any = said(at)["opens"]
        return opens[-1 if opens[-1]["kind"] == "company" else 0].get("held")

    reason = {"day": DAY, "why": page["said"], "ranks": page["places"]}
    assert held(f"page=portfolio&book={TASK}&date={DAY}&card=held:NVDA") == reason
    assert held(f"page=strategies&strategy={TASK}&card=held:NVDA") == reason
    assert [{k: v for k, v in one.items() if k != "language"} for one in asked] == [
        {"company": ["NVDA"], "book": [TASK], "date": [DAY]},
        {"company": ["NVDA"], "book": [TASK]},
    ]
    older = f"page=portfolio&book={TASK}&date={DAY}&forward_update={UPDATE}&card=held:NVDA"
    assert held(older) == reason
    assert asked[-1]["update"] == [UPDATE], "of the update the page shows"
    verified = []
    owners.operations._read_review_update = lambda task, publication, *, proved: verified.append(
        (task, publication, proved)
    )
    for publication in ("blake3:" + "a" * 64, "blake3:" + "b" * 64):
        whole = said(older + "&update_publication_hash=" + publication)
        request = {
            "operation": "RESEARCH_UPDATE_READBACK",
            "task_id": UPDATE,
            "update_publication_hash": publication,
        }
        assert whole["request"] == request
        opens = cast(list[dict[str, Any]], whole["opens"])
        assert next(one for one in opens if one["kind"] == "update")["request"] == request
        assert next(one for one in opens if one["kind"] == "company")["held"] == reason
        assert asked[-1]["update_publication_hash"] == [publication]
        assert verified[-1] == (UUID(UPDATE), publication, False)
    assert held("page=strategies&card=held:NVDA") is None, "of a strategy nobody named"
    assert held("page=evidence&card=held:NVDA") is None
    del page["said"]
    assert held("page=overview&card=held:NVDA") is None


@pytest.mark.proves("product_host.an_agent_is_told_what_is_open")
def test_a_step_is_told_by_the_work_that_took_it(owners, monkeypatch) -> None:
    """By the name its work's record gives it; a step the work never took is not told."""

    def process(_host: Any, query: Any) -> dict[str, Any]:
        if query != {"goal_id": [WORK], "step": ["s1"]}:
            raise LocalWebError("local_web.query_parameter_invalid:step")
        return {"step": {"key": "s1", "name": "Judged Lowest beta"}}

    monkeypatch.setattr(record_operations, "read_workbench_process", process)

    def kinds(step: str) -> list[Any]:
        at = read_address(f"page=requests&card={WORK}&step={step}")
        shown = ShownPage(at, utc_now(), hidden=False, touched=0.0, heard=0.0)
        opens: Any = workbench_shown.page_told(shown, owners)["opens"]
        return [(one["kind"], one["name"]) for one in opens]

    work = ("work", "Which factors")
    assert kinds("s1") == [work, ("step", "Judged Lowest beta")]
    assert kinds("s2") == [work]


@pytest.mark.proves("product_host.an_agent_is_told_what_is_open")
def test_a_record_opens_on_the_page_that_shows_it(owners, monkeypatch) -> None:
    """By its name, its id or the end of it; a company only on the page of a strategy."""
    rows = [{"ticker": "NVDA", "now": 2.0}, {"ticker": "INTC", "now": 0.0}]
    monkeypatch.setattr(company_days, "read_workbench_companies", lambda *_: {"rows": rows})
    strategy = {"page": "strategies", "strategy": TASK}
    assert owners.address("Calm ten", None) == ("Calm ten", strategy)
    assert owners.address("MY_OWN", "NVDA") == ("Calm ten", strategy | {"card": "held:NVDA"})
    assert owners.address(WORK[-8:], None) == ("Which factors", {"page": "requests", "card": WORK})
    assert owners.address(UPDATE.upper(), None) == (UPDATE, {"page": "tasks", "task": UPDATE})
    for record, company in ((WORK, "NVDA"), ("MY_OWN", "ZZZZ"), ("MY_OWN", "INTC")):
        assert owners.address(record, company) is None
    shown = {"page": "portfolio-studies", "goal": WORK, "card": TRY}
    assert owners.address(TRY, None) == ("Lowest beta", shown)
    assert owners.address(OTHER, None) == ("Alone", {"page": "portfolio-studies", "card": OTHER})
