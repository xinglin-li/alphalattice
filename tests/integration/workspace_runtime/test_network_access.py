"""Network refusals and admitted network work read the workspace control's effective decision."""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from alphalattice.control.workspace_runtime.network_access import (
    CONTROL_PATH,
    network_access,
    set_network_access,
)


@pytest.mark.parametrize("state", ["operator", "run", "closed", "open", "default", "unlocated"])
def test_every_network_way_on_reads_the_effective_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """Coded network questions follow the effective owner without lifting offline holds."""

    import alphalattice.interface.local_application as local_application
    from alphalattice.capabilities.domain_contracts.environment import held_offline
    from alphalattice.control.product_host.composition.plain_refusals import explain
    from alphalattice.control.workspace_runtime.network_access import set_network_access
    from alphalattice.interface.local_application.cli_contract import (
        NETWORK_ACCESS_REFUSALS,
        refusal_words,
        worded_refusal,
    )
    from alphalattice.interface.local_application.questions import person_question

    table = json.loads(Path(local_application.__file__).with_name("refusal_words.json").read_text())
    network_codes = {
        code
        for code, words in table.items()
        if words.get("next_action") == "ASK_A_PERSON_TO_ALLOW_NETWORK_ACCESS"
    }
    assert (
        network_codes | {"evidence_review.workspace_network_not_allowed"} == NETWORK_ACCESS_REFUSALS
    )
    assert {
        code for code, words in table.items() if "network set" in words["detail"]
    } <= NETWORK_ACCESS_REFUSALS
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    now = datetime.now(UTC)
    if state not in {"default", "unlocated"}:
        set_network_access(tmp_path, enabled=state != "closed", now=now)
    if state == "operator":
        monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    workspace = None if state == "unlocated" else tmp_path
    with held_offline() if state == "run" else nullcontext():
        direct = explain("local_application.network_access_human_only", workspace=workspace)
        assert direct["person_questions"] == [person_question("network.workspace_access")]
        assert direct["detail"] == direct["person_questions"][0]["words"]
        for base in NETWORK_ACCESS_REFUSALS:
            code = base + (":2026-09-11,DATA" if base.startswith("research_update.") else "")
            owner = explain(code, workspace=workspace, now=now)
            fresh = worded_refusal(
                {
                    "status": "REFUSED",
                    "failure_code": code,
                    "detail": owner["detail"],
                    "network_access": {"decided_by": "WORKSPACE_CONTROL", "network_allowed": False},
                    "next_requests": {
                        "set": {"operation": "NETWORK_ACCESS_SET", "network_enabled": True}
                    },
                },
                workspace=workspace,
                now=now,
            )
            words = refusal_words(code, workspace=workspace, now=now)
            assert bool(fresh.get("person_questions")) == (state in {"closed", "default"})
            assert fresh["next_action"] == words["next_action"]
            assert fresh["next_requests"] == {"network": {"operation": "NETWORK_ACCESS"}}
            if state in {"operator", "run"}:
                access = fresh["network_access"]
                assert access["decided_by"] == (
                    "OPERATOR_OFFLINE_SWITCH" if state == "operator" else "RUN_HELD_OFFLINE"
                )
                assert not access["network_allowed"] and not access["next_requests"]
                assert "network set" not in fresh["detail"]
                assert (
                    "ALPHALATTICE_NETWORK_DISABLED=1" in fresh["detail"]
                    if state == "operator"
                    else fresh["detail"]
                )
                if state == "operator":
                    assert fresh["detail"]
                else:
                    assert fresh["next_action"] == "WAIT_FOR_THE_OFFLINE_RUN_TO_FINISH"
            elif state in {"closed", "default"}:
                questions = fresh.get("person_questions", [])
                asks = "asked_prices" if base.startswith("asked_names.") else "workspace_access"
                assert [q["code"] for q in questions] == [f"network.{asks}"]
                assert questions[0]["words"] and questions[0]["words_zh"] != questions[0]["words"]
                assert (
                    "set the workspace control"
                    if base == "evidence_review.workspace_network_not_allowed"
                    else "network set"
                ) in fresh["detail"]
                offered = fresh["network_access"]["next_requests"]  # none past the person's stop
                assert ("set" in offered) == (state == "default")
            elif state == "open":
                assert fresh["network_access"]["network_allowed"]
                assert fresh["next_action"] == "RETRY_THE_REFUSED_STEP"
                assert fresh["detail"]
                assert "network set" not in fresh["detail"]
            else:
                # No located control: a read is actionable without claiming its state.
                assert fresh["next_action"] == "READ_NETWORK_ACCESS"
                assert "network show" in fresh["detail"] and "network set" not in fresh["detail"]
                assert "network_access" not in refusal_words(code)
                assert "network_access" not in fresh
            if base.startswith("research_update."):
                assert "2026-09-11" in fresh["detail"]
                assert "2026-09-11,DATA" not in fresh["detail"]


def test_admitted_network_work_names_whose_setting_allowed_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement (the review of a36e210c4): an answer that admits network work names whose
    setting allowed it and the line said for it; its activity row keeps it, so a Host-run
    update is disclosed too."""
    from alphalattice.interface.local_application.activity import returned_subject
    from alphalattice.interface.local_application.cli_contract import disclosed

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    now = datetime.now(UTC)
    admitted = {"status": "ADMITTED", "task_id": "t1"}
    control = lambda: {"workspace": tmp_path, "now": now}
    delegated = {"delegation": "first-use-goal:g", "until": now + timedelta(hours=1)}
    trial = {**delegated, "delegation": "tryout-goal:g"}
    yes = {"relayed": ("claude-code:s", "Yes.", "Keep the network on?")}
    for setting, under in (
        (yes, "RELAYED_YES"),
        (delegated, "FIRST_USE_DELEGATION"),
        (trial, "TRYOUT_DELEGATION"),
        ({}, "PERSON"),
    ):
        (tmp_path / CONTROL_PATH).unlink(missing_ok=True)
        shown = set_network_access(tmp_path, enabled=True, now=now, **setting).body()
        # A trial has no daily question, so only a first use's opening speaks of one.
        assert ("daily_question" in shown) is (setting is delegated)
        answer = disclosed(admitted, "RESEARCH_UPDATE_RUN", control)
        assert answer["network_use"]["under"] == under
        assert answer["ask_now"] == [answer["network_use"]["words"]]  # said, as the guide says
        assert returned_subject(answer)["network_used_under"] == under
        origin = answer["network_use"].get("yes", {})
        assert (origin.get("words"), origin.get("asked")) == (
            yes["relayed"][1:] if setting is yes else (None, None)
        )
    assert disclosed(admitted, "RECOVER", control)["network_use"]
    assert "network_use" not in disclosed(admitted, "STATUS", lambda: 1 / 0)  # type: ignore
    set_network_access(tmp_path, enabled=False, now=now)
    closed = disclosed(admitted, "RESEARCH_UPDATE_RUN", control)
    assert "network_use" not in closed


def test_the_persons_stop_closes_the_network_before_it_revokes_sec_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression (the review of a28b30c73): the stop wrote the consent first, so a failed
    consent write left the network on."""
    from alphalattice.evidence.alternative_evidence.sources import admission

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    now = datetime.now(UTC)
    set_network_access(tmp_path, enabled=True, now=now)

    def unwritable(*_: object) -> None:
        raise OSError("consent unwritable")

    monkeypatch.setattr(admission, "record_evidence_source_consent", unwritable)
    with pytest.raises(OSError):
        admission.set_workspace_network(tmp_path, enabled=False, now=now)
    assert not network_access(tmp_path, now=now).allowed
