"""The MCP argument boundary prepares only declared workspace operations."""

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import pytest
from mcp import MCPError

from alphalattice.capabilities.domain_contracts.project_layout import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    record_research_workspace,
)
from alphalattice.interface.local_application import mcp_stdio, native_bridge
from alphalattice.interface.local_application.cli_contract import command_table, tool_name
from alphalattice.interface.local_application.host_lookup import (
    question_workspace,
    standing_workspaces,
)
from alphalattice.interface.local_application.mcp_stdio import TOOLS, tool_request
from alphalattice.interface.local_application.tool_forms import FormRefused
from alphalattice.kernel.config.agent_hosts import PROJECT_DECLARATION_NAME
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/interface/local_application/mcp_stdio.py"
_ISSUE = {
    "data_issue_case_token": fixture_digest("a"),
    "data_issue_evidence_hash": fixture_digest("b"),
    "data_issue_option_id": "retain_isolated_raw_move_with_caveat",
    "data_issue_option_hash": fixture_digest("c"),
}
_PREPARATION_TASK = str(UUID(int=1, version=4))


@pytest.mark.proves("local_application.mcp_unheld_answer_explains_its_connection")
def test_an_unheld_answer_link_names_its_connection_without_guessing_the_question(tmp_path):
    address = f"alphalattice://answers/{UUID(int=1, version=4)}"
    with pytest.raises(MCPError) as missing:
        mcp_stdio._Resources(tmp_path).read(address, tmp_path)
    error = missing.value.error
    assert error.message == "local_client.document_missing"
    assert "The workspace is unchanged" in error.data["detail"]
    assert set(error.data) == {"detail"}


@pytest.mark.proves("local_application.a_reflection_tool_takes_one_read_selector")
def test_the_reflection_tool_takes_one_read_selector() -> None:
    """Each question selector is sufficient, and no request can name two."""
    key = str(UUID(int=1))
    assert mcp_stdio._ANNOTATIONS["reflection_read"].read_only_hint is True
    for field in ("goal_id", "road_id", "task_id"):
        assert tool_request("reflection_read", {field: key}) == {
            "operation": "REFLECTION_READ",
            field: key,
        }
    for invalid in ({}, {"goal_id": key, "road_id": key}, {"task_id": key, "subscribe": True}):
        with pytest.raises(FormRefused):
            tool_request("reflection_read", invalid)


@pytest.mark.proves("local_application.mcp_tools_bind_only_declared_read_fields")
@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        *[
            ("data_ask", {name: "SELECT 1"}, {"operation": "DATA_ASK", "sql": "SELECT 1"})
            for name in ("sql", "experience_statement", "statement", "sentence", "query")
        ],
        ("data_ask", {"sql": "SELECT 1", "sentence": "SELECT 2"}, None),
        ("activity_list", {}, {"operation": "ACTIVITY_LIST", "limit": 10}),
        ("activity_list", {"limit": 20}, {"operation": "ACTIVITY_LIST", "limit": 20}),
        ("activity_list", {"limit": 21}, None),
        ("activity_list", {"after": "a" * 257}, None),
        ("activity_list", {"operation": "HOST_STOP"}, None),
        ("workspace_show", {"workspace": "other"}, None),
        ("task_show", {}, None),
        ("task_show", {"task_id": "one", "wait_seconds": 600}, None),
        (
            "task_show",
            {"task_id": "12345678-abc"},
            {"operation": "STATUS", "task_id": "12345678-abc"},
        ),
        ("task_show", {"task_id": "one"}, None),
        ("decision_answer", {}, None),
        ("strategy_book_run", {"spec": {}}, {"operation": "RUN", "spec": {}}),
        ("strategy_book_run", {"spec": {}, "operation": "CANCEL"}, None),
        (
            "wait_task",
            {"task_id": "12345678-abc", "deadline_seconds": 540},
            {"operation": "STATUS", "task_id": "12345678-abc"},
        ),
        ("wait_task", {"task_id": "12345678-abc", "deadline_seconds": 541}, None),
        ("wait_task", {"task_id": "12345678-abc"}, None),
        ("wait_task", {"task_id": "12345678-abc", "deadline_seconds": 0}, None),
        (
            "task_cancel",
            {"task_id": "12345678-abc"},
            {"operation": "CANCEL", "task_id": "12345678-abc"},
        ),
        ("issue_list", {}, {"operation": "DATA_ISSUES"}),
        (
            "resolve_data_issue",
            {**_ISSUE, "task_id": _PREPARATION_TASK},
            {"operation": "DATA_ISSUE_CONFIRM", **_ISSUE},
        ),
        (
            "resolve_data_issue",
            {**_ISSUE, "data_issue_grant_hash": fixture_digest("d")},
            {
                "operation": "DATA_ISSUE_CONFIRM",
                **_ISSUE,
                "data_issue_grant_hash": fixture_digest("d"),
            },
        ),
        (
            "resolve_data_issue",
            {**_ISSUE, "task_id": _PREPARATION_TASK, "data_issue_grant_hash": fixture_digest("d")},
            None,
        ),
        ("resolve_data_issue", _ISSUE, None),
        ("resolve_data_issue", {**_ISSUE, "task_id": _PREPARATION_TASK, "approve": True}, None),
        ("serve_workspace", {"workspace": "w"}, {"operation": "SERVE", "workspace": "w"}),
        ("serve_workspace", {}, {"operation": "SERVE"}),
        (
            "serve_workspace",
            {"workspace": "w", "port": 8080, "no_resident": True},
            {"operation": "SERVE", "workspace": "w", "port": 8080, "no_resident": True},
        ),
        ("serve_workspace", {"workspace": "w", "data_root": "/root"}, None),
        ("serve_workspace", {"workspace": "w", "new_research": True}, None),
        (
            "serve_workspace",
            {"workspace": "w", "resident": True},
            {"operation": "SERVE", "workspace": "w", "resident": True},
        ),
        ("serve_workspace", {"workspace": "w", "resident": True, "no_resident": True}, None),
    ],
    ids=[
        "data-sql",
        "data-sql-legacy-field",
        "data-sql-statement",
        "data-sql-sentence",
        "data-sql-query",
        "data-sql-conflict",
        "activity-default",
        "activity-limit",
        "activity-over-limit",
        "activity-overlong-cursor",
        "operation-override",
        "workspace-override",
        "missing-task-id",
        "undeclared-wait",
        "task-status",
        "malformed-task-id",
        "person-decision",
        "start-portfolio",
        "start-operation-override",
        "wait-bound-stays-at-adapter",
        "wait-deadline-capped",
        "wait-deadline-required",
        "wait-deadline-positive",
        "cancel-registered-operation",
        "data-issues",
        "pending-exact-data-issue",
        "data-issue-with-person-grant",
        "grant-refuses-a-competing-task",
        "missing-preparation-id",
        "tool-approval-cannot-grant",
        "serve-a-workspace",
        "serve-the-recorded-workspace",
        "serve-keeps-its-launch-settings",
        "serve-takes-no-data-root",
        "serve-takes-no-consent",
        "serve-keeps-its-residency",
        "serve-takes-one-residency",
    ],
)
def test_mcp_tool_arguments_bind_to_one_declared_read(name, arguments, expected):
    if expected is not None:
        assert tool_request(name, arguments) == expected
        if name == "wait_task":
            host = Mock()
            host.exchange.side_effect = [
                ({"lifecycle": state}, b"") for state in ("RUNNING", "SUCCEEDED")
            ]
            mcp_stdio._wait_task(host, expected, mcp_stdio.monotonic() + 432, None)
            reads = host.exchange.call_args_list
            assert len(reads) == 2
            assert all(read.kwargs["timeout"] <= 120 for read in reads)
            assert all(read.args[0]["task_id"] == expected["task_id"] for read in reads)
        return

    with pytest.raises(FormRefused if name in TOOLS else MCPError) as refused:
        tool_request(name, arguments)
    if name == "data_ask":
        assert refused.value.code == "local_client.field_given_twice:sql,sentence"


def _wrong(schema: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """A call for each rule of form a tool's declaration has: with one it needs left out, with one
    it has not, with a value of another kind in each, and past each bound a field states."""
    yield "no_field", {"no_field": 1}
    for name in schema.get("required", ()):
        yield name, {}
    check = type(mcp_stdio._VALIDATORS["look"])
    for name, own in schema["properties"].items():
        tried: list[Any] = [[[None]], {}]
        for form in (own, *own.get("anyOf", ())):
            tried += ["\n" * (form.get("maxLength", 0) + 1), []]
            tried += [["A"] * (form.get("maxItems", 0) + 1)]
            bounds = (("maximum", 1), ("minimum", -1), ("exclusiveMinimum", 0))
            tried += [form[bound] + step for bound, step in bounds if bound in form]
        rule = check({"properties": {name: own}, "$defs": schema.get("$defs", {})})
        yield from ((name, {name: one}) for one in tried if not rule.is_valid({name: one}))


@pytest.mark.proves("local_application.mcp_tools_bind_only_declared_read_fields")
@pytest.mark.parametrize("name", TOOLS, ids=str)
def test_a_call_refused_for_its_form_is_told_each_field_that_is_wrong(name: str) -> None:
    """In words, and none of the declaration's own."""
    said = []
    for field, arguments in _wrong(TOOLS[name][2]):
        with pytest.raises(FormRefused) as refused:
            tool_request(name, arguments)
        assert refused.value.code == "local_client.call_invalid"
        assert field in {one.partition(".")[0] for one in refused.value.fields}, refused.value
        said.append(refused.value.detail)
        assert not re.search("oneOf|anyOf|required|additionalP|pattern|property", said[-1])
    assert said


@pytest.mark.proves("local_application.mcp_tools_bind_only_declared_read_fields")
@pytest.mark.parametrize(
    ("name", "arguments", "words"),
    [
        ("look", {}, "`names` is missing."),
        ("look", {"names": [*"ABCDEF"]}, "`names` holds at most 5, and 6 were given."),
        (
            "look",
            {"names": ["KO"], "since": "last year"},
            "`since` has to be a day, written YYYY-MM-DD.",
        ),
        ("look", {"name": "KO"}, "`names` is missing. There is no field `name` here."),
        ("look", {"names": "KO"}, "`names` has to be a list."),
        ("foretell", {"names": ["KO"], "ahead": "year"}, "`ahead` has to be day or week or month."),
        ("task_show", {"task_id": "the last"}, "`task_id` has to be an id, as an answer gives it."),
        ("activity_list", {"limit": 10.0}, "`limit` has to be a whole number."),
        ("run", {}, "`command` is missing."),
        ("run", {"names": []}, "`command` is missing. There is no field `names` here."),
        (
            "run",
            {"command": "goal list", "document": {}},
            "`command` cannot be given beside `document`. `document.operation` is missing.",
        ),
        (
            "reflection_read",
            {},
            "One of these is missing: `goal_id`; `road_id`; `task_id`.",
        ),
        (
            "book_export",
            {},
            "One of these is missing: `task_id` with `experiment_receipt_hash` with"
            " `portfolio_session`; `update_task_id` with `update_publication_hash` with"
            " `position_basis`.",
        ),
        (
            "wait_task",
            {"deadline_seconds": 60},
            "`task_id` or `step` is needed, one of them alone.",
        ),
        (
            "wait_task",
            {},
            "`task_id` or `step` is needed, one of them alone. `deadline_seconds` is missing.",
        ),
        (
            "serve_workspace",
            {"resident": True, "no_resident": True},
            "`resident` and `no_resident` cannot both be given.",
        ),
        (
            "serve_workspace",
            {"resident": True, "no_resident": True, "workspace": ""},
            "`resident` and `no_resident` cannot both be given. `workspace` is empty.",
        ),
    ],
    ids=(
        *("nothing-named", "one-too-many", "a-date-in-words", "a-name-misspelt", "text-for-a-list"),
        *(
            "no-such-choice",
            "words-for-an-id",
            "a-broken-number",
            "no-command",
            "a-field-of-another-tool",
        ),
        *("a-command-beside-a-document", "none-of-three", "neither-group", "neither-of-two"),
        *("nothing-to-wait-for", "both-of-two", "both-of-two-and-an-empty-folder"),
    ),
)
def test_a_refused_form_names_the_field_and_its_bound(name, arguments, words) -> None:
    with pytest.raises(FormRefused) as refused:
        tool_request(name, arguments)
    assert refused.value.detail == words


_FIRST_USE = frozenset(
    {
        *("WORKSPACE_SHOW", "ACTIVITY_LIST", "STATUS", "CANCEL", "RUN", "GOAL_SHOW", "GOAL_SUBMIT"),
        *("DATA_ISSUES", "NETWORK_ACCESS_SET", "EVIDENCE_CONSENT_SET", "ANALYST_READS_SET"),
        *("COMMITTEE_DAILY_SET", "CONTROLS", "STRATEGY_ACTIVATE", "RESEARCH_UPDATE_PLAN"),
        *("RESEARCH_UPDATE_RUN", "RESEARCH_UPDATE_READBACK", "ROAD_RUN"),
        *("AGENT_ANSWER_SUBMIT", "COMMITTEE_OPEN", "COMMITTEE_SUBMIT", "COMMITTEE_READ"),
        "EXPERIMENT_DELIVERY_EXPORT",
    }
)
"""The Host operations a Claude Code first use sent, from its lead's and specialists' commands,
less `bundle prepare`, whose client writes the folder it names."""


@pytest.mark.proves("local_application.mcp_tools_bind_only_declared_read_fields")
def test_the_tools_are_the_registrys_own_each_named_by_its_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each operation the registry lists, or named a tool before, is one named by its command."""
    table = command_table()
    named = {op: tool_name(line) for line, ops in table["commands"].items() for op in ops}
    composed = {
        "wait_task": "STATUS",
        "resolve_data_issue": "DATA_ISSUE_CONFIRM",
        "serve_workspace": "SERVE",
        "search_docs": "SEARCH_DOCS",
        "workbench_show": "WORKBENCH_SHOW",
        "read": "READ",
        "run": "RUN_COMMAND",
    }
    served = {name: operation for name, (operation, _, _) in TOOLS.items()}
    assert served == {named[op]: op for op in {*table["journey"], *table["listed"]}} | composed
    assert set(table["journey"]) >= _FIRST_USE, _FIRST_USE - set(table["journey"])
    road = tool_request("road_run", {"road_id": str(UUID(int=9)), "wait_seconds": 20})
    assert road == {"operation": "ROAD_RUN", "road_id": str(UUID(int=9)), "wait_seconds": 20}
    for refused in ({"wait_seconds": 21}, {"road": "x", "workspace": "other"}):
        with pytest.raises(FormRefused):
            tool_request("road_run", refused)
    assert "AGENT_BUNDLE_PREPARE" not in table["journey"]
    # A tool keeps its operation's selector groups: the export takes exactly one, whole.
    export = TOOLS["book_export"][2]
    groups = table["alternatives"]["EXPERIMENT_DELIVERY_EXPORT"]
    assert export["oneOf"] == [{"required": group} for group in groups]
    assert "operation" not in export["properties"]
    study = {"task_id": str(UUID(int=1)), "experiment_receipt_hash": "a" * 64}
    for arguments in ({}, study, {**study, "update_task_id": str(UUID(int=2))}):
        with pytest.raises(FormRefused):
            tool_request("book_export", arguments)
    whole = {**study, "portfolio_session": "2026-12-04"}
    assert tool_request("book_export", whole)["operation"] == "EXPERIMENT_DELIVERY_EXPORT"

    # The start and a review's answer declare themselves additive and local, so Codex admits
    # each with no approval of its own. It holds the Host of a Windows Codex client alone.
    for name in ("serve_workspace", *mcp_stdio.ANSWERS):
        hint = mcp_stdio._ANNOTATIONS[name]
        assert (hint.destructive_hint, hint.open_world_hint) == (False, False)
    windows = os.name == "nt"
    assert mcp_stdio.holds_its_host("codex-mcp-client") is windows
    assert not any(mcp_stdio.holds_its_host(client) for client in ("claude-code", None))
    monkeypatch.setattr(mcp_stdio, "os", SimpleNamespace(name="posix"))
    assert not mcp_stdio.holds_its_host("codex-mcp-client")

    # It serves only a workspace inside the opened folder, with the root the data-root owner
    # gives a new one; a bound one keeps its own.
    project = tmp_path / "project"
    project.mkdir()
    workspace = project.resolve() / "workspaces" / "w"
    target = mcp_stdio.serve_target({"workspace": "workspaces/w"}, cwd=project)
    assert target == (workspace, project.resolve() / "alphalattice-data")
    for elsewhere in (str(tmp_path / "elsewhere"), "../project-copy"):
        refused = mcp_stdio.serve_target({"workspace": elsewhere}, cwd=project)
        assert isinstance(refused, dict)
        assert refused["failure_code"] == "local_client.workspace_outside_project"
        assert str(project.resolve()) in refused["detail"]
    # An installation inside the opened folder is refused, since the turn can write its code;
    # one beside it, as a real-use leg's uv tools sit beside its release folder, serves.
    leg = tmp_path / "leg"
    release = leg / "alphalattice-release"
    beside = leg / "uv-tools" / "alphalattice" / "Lib" / "site-packages" / "alphalattice"
    inside = release / ".venv" / "Lib" / "site-packages" / "alphalattice"
    named = {"workspace": "workspaces/w"}
    served = mcp_stdio.serve_target(named, cwd=release, installation=beside)
    workspaces = release.resolve()
    assert served == (workspaces / "workspaces" / "w", workspaces / "alphalattice-data")
    refused = mcp_stdio.serve_target(named, cwd=release, installation=inside)
    assert isinstance(refused, dict)
    assert refused["failure_code"] == "local_client.installation_inside_project"
    assert refused["next_action"] == "INSTALL_THE_PRODUCT_OUTSIDE_THE_PROJECT"
    assert str(inside) in refused["detail"]

    # A bound workspace keeps its recorded root, named to the start, and a missing one is
    # refused before the serve, whose resolution would relocate it to an inherited override.
    recorded = tmp_path / "recorded"
    workspace.mkdir(parents=True)
    (workspace / "research-workspace.json").write_text(
        json.dumps({"data_root": str(recorded)}), encoding="utf-8"
    )
    missing = mcp_stdio.serve_target({"workspace": str(workspace)}, cwd=project)
    assert isinstance(missing, dict)
    assert missing["failure_code"] == "research_workspace.data_root_missing"
    assert missing["recorded_data_root"] == str(recorded)
    recorded.mkdir()
    monkeypatch.delenv("ALPHALATTICE_DATA_ROOT", raising=False)  # another root would be refused
    assert mcp_stdio.serve_target({"workspace": str(workspace)}, cwd=project) == (
        workspace,
        recorded,
    )

    # regression (Codex Daily, 12-20): a later session's start with no workspace named serves
    # the one the project recorded when its first use opened, in a release folder too.
    release = tmp_path / "release"
    first = release / "workspaces" / "first-use"
    # With none recorded its launch looks for the project's own first use, or refuses.
    assert mcp_stdio.serve_target({}, cwd=release) == (release.resolve(), None)
    # The opened folder itself names no workspace either.
    assert mcp_stdio.serve_target({"workspace": str(release)}, cwd=release)[1] is None
    record_research_workspace(release, first)  # as its first use's goal opens
    recorded = mcp_stdio.serve_target({}, cwd=release)
    assert recorded == (first.resolve(), release.resolve() / "alphalattice-data")
    record_research_workspace(release, tmp_path / "elsewhere")  # outside: never recorded
    assert mcp_stdio.serve_target({}, cwd=release) == recorded
    record = release / ".alphalattice" / "research-workspace.json"
    record.write_text(json.dumps({"workspace": "../elsewhere"}), encoding="utf-8")
    unreadable = mcp_stdio.serve_target({}, cwd=release)
    assert isinstance(unreadable, dict)
    assert unreadable["failure_code"] == "local_client.research_workspace_record_unreadable"
    # A metadata folder linked into another project's is neither read nor written through.
    linked, foreign = tmp_path / "linked", tmp_path / "foreign" / ".alphalattice"
    foreign.mkdir(parents=True)
    linked.mkdir()
    (linked / ".alphalattice").symlink_to(foreign, target_is_directory=True)
    record_research_workspace(linked, linked / "workspaces" / "first-use")
    assert list(foreign.iterdir()) == []
    (foreign / "research-workspace.json").write_bytes(record.read_bytes())
    refused = mcp_stdio.serve_target({}, cwd=linked)
    assert isinstance(refused, dict)
    assert refused["failure_code"] == "local_client.research_workspace_record_unreadable"
    # Nor is a workspace whose own manifest is another's: the data root it names is not read.
    (borrowed := tmp_path / "borrowed" / "workspaces" / "mine").mkdir(parents=True)
    record_research_workspace(tmp_path / "borrowed", borrowed)
    (borrowed / "research-workspace.json").symlink_to(workspace / "research-workspace.json")
    monkeypatch.setattr(mcp_stdio, "recorded_data_root", Mock(side_effect=AssertionError("read")))
    for named, code in (
        ({}, "research_workspace_record_unreadable"),
        ({"workspace": str(borrowed)}, "workspace_outside_project"),
    ):
        refused = mcp_stdio.serve_target(named, cwd=tmp_path / "borrowed")
        assert isinstance(refused, dict) and refused["failure_code"] == f"local_client.{code}"
    assert not standing_workspaces(tmp_path / "borrowed")  # nor is the record's own folder one

    # Its answer is the launch line and the Workbench step, or the launch's own answer.
    printed = "STARTED: it serves.\nPortfolio Research workspace: http://h/launch?key=k\n"
    answer = mcp_stdio.served_answer(workspace, 0, printed)
    assert answer["status"] == "STARTED" and "next_action" not in answer
    assert answer["lines"][1].endswith("launch?key=k")
    own = {"status": "REFUSED", "failure_code": "local_web.service_not_started"}
    assert mcp_stdio.served_answer(workspace, 2, json.dumps(own)) == own
    assert mcp_stdio.served_answer(workspace, 2, "")["next_action"] == "READ_THE_HOST_LOG"


@pytest.mark.proves("local_application.a_question_chooses_among_no_workspaces")
def test_a_question_goes_to_the_one_workspace_that_stands_and_chooses_among_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Of several the agent names one; in a folder of anything else nothing is made."""
    for number, name in enumerate(("mine", "workspaces/other")):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / RESEARCH_WORKSPACE_MANIFEST_NAME).write_text("{}", encoding="utf-8")
        assert question_workspace(tmp_path) == (None if number else tmp_path / name)
    kept = tmp_path / "kept"
    (kept / "workspaces" / "my-research").mkdir(parents=True)
    (kept / "workspaces" / "my-research" / "thesis.docx").touch()
    assert question_workspace(kept) is None
    monkeypatch.setattr(native_bridge, "native_configuration", lambda host: f".{host}/settings")
    declared = tmp_path / "declared"
    configuration = declared / ".codex"
    configuration.mkdir(parents=True)
    (configuration / PROJECT_DECLARATION_NAME).write_text("{}", encoding="utf-8")
    child = declared / "child"
    child.mkdir()
    assert question_workspace(child) is None


SEARCHES = (
    ("look", "alpaca|market data|stock.*price|quote|bars"),
    ("look", "stock|quote|ticker"),
    ("look", "price|return|performance"),
    ("look", "volatil"),
    ("look", "drawdown|falls|volatility"),
    ("look", "finance|market.?data"),
    ("look", r"\b(etf|fund|index)\b"),
    ("compare", "compare.*stock"),
    ("compare", "compar|versus|benchmark"),
    ("relate", "correlat"),
    ("relate", "beta|sensitiv"),
    ("foretell", "forecast|predict"),
    ("foretell", "expected.move|volatility"),
    ("data_ask", "price.?history|historical"),
    ("data_ask", "earnings|eps"),
    ("data_ask", "revenue|income|fundamental"),
    ("data_ask", "filing|10-k|edgar"),
    ("data_ask", r"\bsql\b|select"),
    ("search_docs", "back.?test"),
    ("search_docs", "price.?gap|come.back.together"),
    ("search_docs", "spread|pairs"),
    ("search_docs", "screen(er)?|strateg"),
    ("search_docs", "alphalattice"),
)
"""A regular expression a model writes over the tools' names and descriptions, the first one from
a recorded Codex turn, and the tool that answers what it was after."""


@pytest.mark.parametrize(("tool", "search"), SEARCHES, ids=[search for _, search in SEARCHES])
@pytest.mark.proves("local_application.a_search_of_the_tools_finds_the_one_that_answers")
def test_a_search_a_model_writes_finds_the_tool_that_answers(tool: str, search: str) -> None:
    """As Codex's `ALL_TOOLS` is filtered: by name and description, in any case."""
    told = {one.name: f"{one.name} {one.description}" for one in mcp_stdio.tool_list()}
    assert tool in {name for name, words in told.items() if re.search(search, words, re.IGNORECASE)}


@pytest.mark.proves("local_application.a_search_of_the_tools_finds_the_one_that_answers")
def test_the_first_words_of_the_introduction_say_what_it_is_for() -> None:
    """Codex shows its first line alone, and has cut it at 190 characters; Claude Code cuts the
    whole at 4,096."""
    whole, line = mcp_stdio.INTRODUCTION, mcp_stdio.INTRODUCTION.splitlines()[0]
    assert len(whole) <= 2_250 and len(line) <= 250
    assert 'five-minute trial" asks' in whole and '"command": "tryout run"' in whole
    first = line[:190].partition(". ")[0]
    for said in ("Prices", "US-listed stocks and funds", "filings", "strategy"):
        assert said in first
