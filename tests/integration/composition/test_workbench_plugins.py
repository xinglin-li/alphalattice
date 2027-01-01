"""The Plugins page's read: each kind from the owner that holds it, with whether a part is in use,
the request that turns it over and how often a tool's commands ran."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid7

import pytest

from alphalattice.capabilities.domain_contracts.telemetry_names import SPAN_CLI_CALL
from alphalattice.capabilities.knowledge.known import KINDS, known_entries
from alphalattice.control.product_host.composition import workbench_plugins
from alphalattice.control.product_host.composition.workbench_plugins import (
    calls,
    read_workbench_plugins,
)
from alphalattice.control.product_host.plugins.authoring import new_plugin
from alphalattice.control.product_host.plugins.registry import (
    PluginListing,
    PluginRefused,
    PluginRegistry,
    PluginState,
    workspace_plugin,
)
from alphalattice.control.product_host.research_authoring.feature_extensions import (
    FeatureExtensions,
)
from alphalattice.control.product_host.research_authoring.model_extensions import ModelExtensions
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.native_setup import Older, declare_project
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    REBOUND_RETURN_STRATEGY_ID,
    TREND_REBOUND_STRATEGY_ID,
)
from alphalattice.investment.portfolio_strategy_lab.policies.post_observed_authority import (
    FAST_REBOUND_COMPONENT_ID,
    TREND_CANDIDATE_COMPONENT_ID,
)
from alphalattice.kernel.door import DECISIONS_DATABASE, Decisions
from alphalattice.protocols.plugin_contract.contracts import EffectMode
from tests._support.history_fixtures import recording_history as recording_history
from tests.integration.composition.test_record_operations import Bench
from tests.integration.composition.test_record_operations import bench as bench

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_plugins.py"
RUNS, HALTED = TREND_REBOUND_STRATEGY_ID, REBOUND_RETURN_STRATEGY_ID
NEVER = "FOUR_COMPONENT_BOOK"
"""Installed, and no book was saved of it."""
VOLUME = "factor.session_dollar_volume"
"""The capability that every release has built in."""
TRIED = {"at": "2026-12-01T10:00:00+00:00", "passed": False}
LOST = {"status": "REFUSED", "feature_plan_hash": "blake3:" + "b" * 64}
CHINESE = range(0x4E00, 0x9FFF)


def _strategy(key: str, state: str, package: str = "", named: str = "") -> SimpleNamespace:
    return SimpleNamespace(key=key, state=state, package=package, named=named)


def _package(*components: str) -> SimpleNamespace:
    return SimpleNamespace(component_plan=[SimpleNamespace(component_id=one) for one in components])


def _formula(name: str, state: str, **requests: object) -> dict[str, Any]:
    formula = "ts_mean(close, 5)"
    return {"factor_id": name, "formula": formula, "state": state, "next_requests": requests}


@pytest.fixture
def host(bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A workspace with one strategy that runs, one that is stopping and a file of its own; a
    formula that may be started, one in use and one never tried; and a model of its own."""
    held = [
        _strategy("book-1", "in_use", RUNS),
        _strategy("book-2", "stopping", HALTED),
        _strategy("mine", "stopped", "MINE", "My own"),
    ]
    monkeypatch.setattr(workbench_plugins, "standing_strategies", lambda _host: (held, []))
    monkeypatch.setattr(
        workbench_plugins,
        "strategy_page",
        lambda some, _language: {
            "strategies": [
                {
                    "name": one.key,
                    "said": "It.",
                    "judged": (
                        {"word": "failed", "to": "2026-08-18"}
                        if one.state == "saved"
                        else {"kind": "none", "to": None}
                    ),
                }
                for one in some
            ]
        },
    )
    start, stop = {"operation": "FEATURE_ACTIVATE"}, {"operation": "FEATURE_DEACTIVATE"}
    formulas = [
        _formula("calm", "NOT_ACTIVE", activate=start),
        _formula("steep", "ACTIVE", deactivate=stop),
        _formula("untried", "NOT_ACTIVE"),
    ]
    monkeypatch.setattr(FeatureExtensions, "standing", lambda _self: (formulas, [LOST]))
    own = [{"model_id": "MY_SCORES", "state": "NOT_ACTIVE", "next_requests": {}, "trial": TRIED}]
    monkeypatch.setattr(ModelExtensions, "standing", lambda _self: own)
    signal = PluginListing(
        capability="mine.signal",
        plugin="mine.signal",
        effect_mode=EffectMode.STAGING_WRITE,
        network=True,
        workspace=True,
        state=PluginState.DISCOVERED,
        input_schema={},
        inputs=("market.bars",),
    )
    return SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=tmp_path),
        dispatcher=SimpleNamespace(clock=lambda: datetime.now(UTC)),
        activations=SimpleNamespace(
            packages=lambda: {
                RUNS: _package(TREND_CANDIDATE_COMPONENT_ID, FAST_REBOUND_COMPONENT_ID),
                HALTED: _package(FAST_REBOUND_COMPONENT_ID),
                NEVER: _package(TREND_CANDIDATE_COMPONENT_ID),
            },
            starts=lambda package: pytest.fail(f"{package} runs or is stopping: nothing is asked"),
        ),
        trials=None,
        goals=SimpleNamespace(store=None),
        plugins=SimpleNamespace(listing=lambda: [signal], refusals=()),
    )


def _read(host: SimpleNamespace, language: str = "en") -> dict[str, dict[str, dict[str, Any]]]:
    answer: Any = read_workbench_plugins(host, {"language": [language]})
    return {one["kind"]: {part["id"]: part for part in one["parts"]} for one in answer["kinds"]}


def _called(bench: Bench, command: str, times: int = 1, workspace: str | None = None) -> None:
    for _ in range(times):
        said = {"command": command}
        where = workspace or bench.workspace
        step = history.begin(SPAN_CLI_CALL, said, None, workspace=where)
        history.finish(step, SPAN_CLI_CALL, said, None, failed=False, workspace=where)


@pytest.mark.proves("composition.a_part_says_what_it_does_in_both_languages")
@pytest.mark.parametrize("language", ["en", "zh"])
def test_a_tool_names_its_methods_and_each_is_told_once(
    host: SimpleNamespace, language: str
) -> None:
    """In the language asked, with no code, formula or path; a tool that works nothing out names
    none."""
    answer: Any = read_workbench_plugins(host, {"language": [language]})
    tools = {one["id"]: one for one in answer["kinds"][0]["parts"]}
    named = {by["id"] for tool in tools.values() for by in tool["methods"]}
    assert named == set(answer["methods"])
    assert tools["filing_search"]["methods"] == []
    risk = {by["id"]: by.get("when") for by in tools["book_risk"]["methods"]}
    assert risk["value-at-risk"] is None
    assert risk["principal-directions"]
    for name, told in answer["methods"].items():
        for part in ("name", "how", "assumes", "needs"):
            chinese = any(ord(sign) in CHINESE for sign in told[part])
            assert chinese == (language == "zh"), f"{name}.{part}: {told[part]}"
        assert told["sources"] or told["ours"], name
    said = json.dumps(answer["methods"], ensure_ascii=False)
    assert [one for one in ("alphalattice", ".py", "\\\\frac", "import ") if one in said] == []


@pytest.mark.proves("composition.a_part_says_what_it_does_in_both_languages")
@pytest.mark.parametrize("language", ["en", "zh"])
def test_no_part_stands_without_a_name_and_a_sentence(host: SimpleNamespace, language: str) -> None:
    """Of all seven kinds, in the language asked; and nothing of it is a path or a digest."""
    kinds = _read(host, language)
    assert list(kinds) == ["tool", "strategy", "factor", "model", "source", "app", "known"]
    assert tuple(kinds["known"]) == KINDS
    assert kinds["known"]["method"]["entries"] == [
        {"title": getattr(entry.title, language), "claim": getattr(entry.claim, language)}
        for name, entry in known_entries().items()
        if name.startswith("method/")
    ]
    for kind, parts in kinds.items():
        assert parts, kind
        for key, part in parts.items():
            assert part["name"] and part["says"] and part["glyph"], f"{kind}:{key}"
            if not part.get("own") and kind != "strategy":
                chinese = any(ord(sign) in CHINESE for sign in part["says"])
                assert chinese == (language == "zh"), f"{kind}:{key}: {part['says']}"
                assert part["says"][-1] in ".\u3002", f"{kind}:{key}: {part['says']}"
    said = json.dumps(kinds, ensure_ascii=False)
    assert "blake3" not in said
    assert str(host.workspace_session.workspace) not in said


@pytest.mark.proves("composition.an_app_says_when_its_project_has_older_texts")
def test_an_app_is_connected_only_by_the_current_texts(
    host: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project an earlier release set up works on under that one's guides, so its app says which
    they are and what to ask for; the other apps of the project stand as they did."""
    project = Path(host.workspace_session.workspace)
    for app in ("codex", "claude-code"):
        declare_project(project, app)
    older = {"codex": Older("0.3.1"), "opencode": Older("0.3.0", ".opencode/opencode.json")}
    declare_project(project, "opencode")
    monkeypatch.setattr(workbench_plugins, "older_texts", lambda _project, app: older.get(app))
    apps = _read(host)["app"]
    assert (apps["codex"]["state"], apps["codex"]["on"]) == ("older", True)
    assert "AlphaLattice 0.3.1" in apps["codex"]["says"]
    assert apps["codex"]["asks"] == ["Renew AlphaLattice's texts in this project for Codex."]
    assert (apps["claude-code"]["state"], apps["claude-code"]["asks"]) == ("connected", [])
    assert apps["cursor"]["state"] == "apart"
    # An entry that setup leaves to the person says what to write there, never to renew it.
    assert apps["opencode"]["state"] == "older_server"
    assert "starts AlphaLattice 0.3.0" in apps["opencode"]["says"]
    (ask,) = apps["opencode"]["asks"]
    assert ".opencode/opencode.json" in ask and "`alphalattice==0.3.0`" in ask


@pytest.mark.proves("composition.a_switch_stands_where_the_host_turns_a_part")
def test_a_switch_is_the_hosts_own_request(host: SimpleNamespace) -> None:
    """A strategy is turned by its package; a formula by the request its owner offers, and one it
    offers none for has no switch."""
    kinds = _read(host)
    strategies, factors = kinds["strategy"], kinds["factor"]
    assert (strategies["book-1"]["on"], strategies["book-1"]["package"]) == (True, RUNS)
    assert "package" not in strategies["mine"], "a file is started in the chat"
    assert factors["calm"]["switch"] == {"operation": "FEATURE_ACTIVATE"}
    assert (factors["steep"]["on"], factors["steep"]["switch"]) == (
        True,
        {"operation": "FEATURE_DEACTIVATE"},
    )
    assert "switch" not in factors["untried"]
    assert factors["mom_252_21"]["state"] == "built_in" and "on" not in factors["mom_252_21"]


@pytest.mark.proves("composition.a_switch_stands_where_the_host_turns_a_part")
@pytest.mark.parametrize("starts", [True, False], ids=["its start", "none"])
def test_a_saved_strategy_has_a_switch_only_where_the_host_offers_its_start(
    host: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, starts: bool
) -> None:
    held = [_strategy("book-9", "saved", HALTED)]
    monkeypatch.setattr(workbench_plugins, "standing_strategies", lambda _host: (held, []))
    host.activations.starts = lambda package: starts and package == HALTED
    saved = _read(host)["strategy"]["book-9"]
    assert (saved["on"], "package" in saved) == (False, starts)
    assert (saved["judged"], saved["at"]) == ("failed", "2026-08-18")


@pytest.mark.proves("composition.a_part_that_cannot_be_read_is_named")
def test_a_strategy_whose_start_cannot_be_read_is_named_and_the_rest_stand(
    host: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def damaged(_package: str) -> bool:
        raise ValueError("strategy_activation.checkpoint_damaged")

    held = [_strategy("book-9", "saved", HALTED), _strategy("book-1", "in_use", RUNS)]
    monkeypatch.setattr(workbench_plugins, "standing_strategies", lambda _host: (held, []))
    host.activations.starts = damaged
    answer: Any = read_workbench_plugins(host, {})
    strategies = {one["id"]: one for one in answer["kinds"][1]["parts"]}
    assert "package" not in strategies["book-9"] and strategies["book-1"]["package"] == RUNS
    (named,) = (one for one in answer["lost"] if "task_id" in one)
    assert named["task_id"] == "book-9" and named["failure_code"].startswith("strategy_activation.")


@pytest.mark.proves("composition.a_switch_stands_where_the_host_turns_a_part")
def test_a_strategy_is_offered_where_the_host_has_it_installed(host: SimpleNamespace) -> None:
    """One with no book yet stands as not in use; one this Host could not run is not offered."""
    strategies = _read(host)["strategy"]
    states = {key: one["state"] for key, one in strategies.items()}
    assert states == {
        "book-1": "in_use",
        "book-2": "stopping",
        "mine": "stopped",
        NEVER: "available",
    }
    asked = strategies[NEVER]["asks"]
    assert asked[-1] == "Start using Four Component."
    assert strategies["book-1"]["asks"][-1] == "Stop using book-1 and keep its history."


@pytest.mark.proves("composition.a_switch_stands_where_the_host_turns_a_part")
def test_a_model_stands_where_a_strategy_of_this_host_is_made_of_it(host: SimpleNamespace) -> None:
    """Then the methods one can be trained with, and the workspace's own."""
    models = _read(host)["model"]
    assert list(models) == [
        "TREND_REBOUND_LGBM",
        "FAST_REBOUND_RECAPTURE",
        "regularized_linear",
        "dynamic_panel_lightgbm",
        "MY_SCORES",
    ]
    assert models["dynamic_panel_lightgbm"]["name"] == "LightGBM"
    assert models["MY_SCORES"]["trial"] == TRIED
    said = _read(host, "zh")["model"]
    assert said["dynamic_panel_lightgbm"]["asks"] == [
        "用 LightGBM 模型学习全部因子\uff0c检验对此后一个月收益的预测\u3002",
        "LightGBM 模型是否优于因子等权\uff1f",
    ]
    assert said["TREND_REBOUND_LGBM"]["asks"][1].startswith("用趋势候选模型为")


@pytest.mark.proves("composition.a_part_says_what_it_may_touch")
def test_a_part_says_what_it_may_reach(host: SimpleNamespace) -> None:
    kinds = _read(host)
    assert kinds["model"]["MY_SCORES"]["reaches"] == ["OPEN"], "nothing holds it back"
    assert kinds["model"]["TREND_REBOUND_LGBM"].get("reaches") is None
    assert kinds["source"]["filings"]["reaches"] == ["SEC_EDGAR"]
    asking = {name for name, one in kinds["tool"].items() if one.get("reaches")}
    assert asking == {"data_query", "filing_review", "filing_search", "new_source"}


@pytest.mark.proves("composition.a_part_says_what_it_may_touch")
def test_a_capability_touches_what_its_manifest_declares(host: SimpleNamespace) -> None:
    """The built-in one is handed two rows of numbers and no kept price; one written for the
    workspace is handed the kept data it names, records a result and may use the network."""

    def may(part: dict[str, Any]) -> list[Any]:
        return [part[one] for one in ("reads", "writes", "reaches")]

    assert may(_read(host)["factor"]["mine.signal"]) == [
        ["ENTERED", "STORED"],
        ["RESULTS"],
        ["NETWORK"],
    ]
    host.plugins = PluginRegistry(host.workspace_session.workspace)
    assert may(_read(host)["factor"][VOLUME]) == [["ENTERED"], [], []]


def _enabled(workspace: Path, *names: str) -> PluginRegistry:
    rows = [f'"{one}" = "{workspace_plugin(workspace, one).spec.code_role_hash}"' for one in names]
    (workspace / "plugins.toml").write_text("\n".join(["[enabled]", *rows]), encoding="utf-8")
    return PluginRegistry(workspace)


@pytest.mark.proves("composition.a_part_that_cannot_be_read_is_named")
@pytest.mark.parametrize("fault", ["a name that is taken", "a kind of no release", "no manifest"])
def test_a_refused_capability_is_named_and_every_other_part_stands(
    host: SimpleNamespace, fault: str
) -> None:
    """The built-in whose name a plugin took is refused with it, and neither can be run."""
    workspace = host.workspace_session.workspace
    name = VOLUME if fault == "a name that is taken" else "mine"
    new_plugin(workspace, name)
    host.plugins = _enabled(workspace, name)
    manifest = workspace / "plugins" / name / "plugin.json"
    if fault == "a kind of no release":
        manifest.write_text('{"kind": "gone"}', encoding="utf-8")
    elif fault == "no manifest":
        manifest.unlink()
    host.plugins = PluginRegistry(workspace)
    answer: Any = read_workbench_plugins(host, {})
    assert [one["kind"] for one in answer["kinds"] if not one["parts"]] == []
    code = "capability_conflict" if name == VOLUME else "manifest_invalid"
    refusal = {"failure_code": f"plugin_registry.{code}", "capability": name}
    assert [one for one in answer["lost"] if "capability" in one] == [
        {"status": "REFUSED", **refusal}
    ]
    factors = {one["id"] for one in answer["kinds"][2]["parts"]}
    assert name not in factors and (VOLUME in factors) == (name != VOLUME)
    with pytest.raises(PluginRefused, match=code):
        host.plugins.verify(name)


@pytest.mark.proves("composition.a_part_says_what_it_may_touch")
def test_a_source_is_in_use_only_once_its_fingerprint_has_a_yes(
    host: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An open network says where it may reach, never that the person let it run; a yes to less
    than a run does is none."""
    workspace = host.workspace_session.workspace
    network = SimpleNamespace(allowed=True)
    monkeypatch.setattr(workbench_plugins, "network_access", lambda *_a, **_k: network)
    for name in ("mine", "yours"):
        new_plugin(workspace, name, kind="data")
    host.plugins = _enabled(workspace, "mine", "yours")
    decisions = Decisions(workspace / DECISIONS_DATABASE, uuid7)

    def answered(name: str, answer: str, *effects: str) -> None:
        role = workspace_plugin(workspace, name).spec.code_role_hash
        _, question = decisions.plugin_confirmation(name, role, effects, attended=True)
        assert question is not None
        if answer:
            decisions.answer(question, answer, by_person=True)

    def stands(name: str) -> tuple[str, bool]:
        part = _read(host)["source"][name]
        assert part["own"] and part["reaches"] == [*workspace_plugin(workspace, name).source.reach]
        assert name not in _read(host)["factor"]
        return part["state"], part["on"]

    assert _read(host)["source"]["prices"]["state"] == "in_use", "the network is open"
    assert stands("mine") == ("unanswered", False), "nobody was asked"
    answered("mine", "", "result", "network")
    assert stands("mine") == ("unanswered", False), "the question waits"
    answered("mine", "approve", "result", "network")
    answered("yours", "approve", "network")
    assert stands("mine") == ("in_use", True)
    assert stands("yours") == ("unanswered", False), "its rows are kept, which was not asked"
    answered("yours", "decline", "result", "network")
    assert stands("yours") == ("declined", False)
    network.allowed = False
    assert (stands("mine"), stands("yours")) == (("offline", False), ("declined", False))


@pytest.mark.proves("composition.a_tools_uses_are_its_commands_calls")
def test_a_tools_uses_are_the_calls_of_its_commands(host: SimpleNamespace, bench: Bench) -> None:
    """Of this workspace and the last thirty days, each call once."""
    assert _read(host)["tool"]["strategy_test"]["uses"] == 0
    _called(bench, "strategy judge", 2)
    _called(bench, "strategy show")
    _called(bench, "analyze look")
    _called(bench, "task list")
    _called(bench, "strategy judge", workspace="w2")
    tools = _read(host)["tool"]
    assert {key: one["uses"] for key, one in tools.items() if one["uses"]} == {
        "strategy_test": 3,
        "look": 1,
    }
    soon = datetime.now(UTC) + timedelta(hours=1)
    assert not calls(bench.log, bench.workspace, soon), "an older call counts no more"


@pytest.mark.proves("composition.a_part_that_cannot_be_read_is_named")
def test_what_cannot_be_read_is_named_beside_the_rest(host: SimpleNamespace) -> None:
    answer = read_workbench_plugins(host, {})
    assert answer["lost"] == [LOST]


@pytest.mark.parametrize(
    ("asked", "code"),
    [
        ({"who": ["me"]}, "workbench.query_field_unknown"),
        ({"language": ["fr"]}, "local_web.query_parameter_invalid:language"),
    ],
    ids=["a word it does not know", "no such language"],
)
@pytest.mark.proves("composition.a_part_that_cannot_be_read_is_named")
def test_a_question_it_does_not_know_is_refused_by_name(
    host: SimpleNamespace, asked: dict[str, list[str]], code: str
) -> None:
    with pytest.raises(LocalWebError, match=code):
        read_workbench_plugins(host, asked)
