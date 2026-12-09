"""An installed research strategy is served by the running Host, with no restart."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from alphalattice.control.product_host.composition import research_workspace
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.data_preparation import research_strategy
from alphalattice.control.product_host.data_preparation.research_strategy import (
    ARTIFACT_KEY,
    CATEGORY,
)
from alphalattice.interface.local_application.cli import main
from alphalattice.investment.alpha_research.scores.product_replay import EVIDENCE_PACKAGE_ID
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioResearchSpec,
)
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    FROZEN_RESEARCH_BOOK_RECIPES,
    PRODUCT_EVIDENCE_ROOT_KEY,
    install_frozen_strategies,
)
from tests._support.portfolio_strategy_lab_fixtures import _write_package
from tests.portfolio_strategy_lab.local_web_support import _harness, _run


def _cli(live: LocalPortfolioWebSession, capsys, *arguments: str) -> dict:  # type: ignore[no-untyped-def,type-arg]
    main(["--workspace", str(live.workspace), "--view", "full", *arguments], serve=lambda _: 99)
    return json.loads(capsys.readouterr().out)


def test_an_installed_strategy_is_served_by_the_running_host_without_a_restart(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    """An installed strategy reaches controls, planning and report disclosure without a restart.

    About 13 s: one real Host and a three-formation report."""
    evidence = _write_package(tmp_path / "broad")
    shipped = install_frozen_strategies(artifacts={PRODUCT_EVIDENCE_ROOT_KEY: evidence})
    # The installed artifact's registry reads name the shipped package: a real preparation
    # runs whole Alpha and Risk studies.
    for module in (research_strategy, research_workspace):
        monkeypatch.setattr(
            module,
            "install_frozen_strategies",
            lambda artifacts, research_strategies=None, workspace=None: shipped,
        )
    live = LocalPortfolioWebSession.from_workspace(tmp_path / "workspace")
    package_id = shipped[0].package.strategy_id
    with live:
        assert not live.operations.installed()
        file = tmp_path / "book.json"
        file.write_text("{}", encoding="utf-8")
        for action in ("controls", "preview", "run"):
            code = main(
                [
                    "--workspace",
                    str(live.workspace),
                    "--view",
                    "full",
                    "strategy-book",
                    action,
                    *([] if action == "controls" else ["--file", str(file)]),
                ],
                serve=lambda _: 99,
            )
            before = json.loads(capsys.readouterr().out)
            assert (code, before["failure_code"]) == (
                2,
                "research_workspace.strategy_not_installed",
            )
            assert before["failure_code"] == "research_workspace.strategy_not_installed", before
            assert before["detail"]
            assert before["data"]["next_action"] == "PREPARE_AND_INSTALL_A_RESEARCH_STRATEGY"
            assert before["next_requests"]["strategies"] == {
                "operation": "RESEARCH_STRATEGY_CONTROLS"
            }
        relative = f"artifacts/research-strategy-inputs/p/portfolio-strategy-lab/{CATEGORY}/a.json"
        (live.workspace / relative).parent.mkdir(parents=True)
        (live.workspace / relative).write_text("{}", encoding="utf-8")
        binding = research_workspace.ResearchWorkspaceArtifact(
            artifact_key=ARTIFACT_KEY, relative_path=relative
        )

        def pointed(now: research_workspace.ResearchWorkspaceManifest):  # type: ignore[no-untyped-def]
            values = {
                name: getattr(now, name)
                for name in type(now).model_fields
                if name not in {"kind", "manifest_schema", "manifest_hash"}
            }
            values.update(
                strategy_artifacts=(binding,), strategy_installation="NON_DEFAULT_RESEARCH"
            )
            return research_workspace.ResearchWorkspaceManifest.create(**values)

        def install(_task_id):  # type: ignore[no-untyped-def]
            # The install owner's one write, the pointer the Host reads; its own preparation
            # reads need a whole preparation.
            gate = live.session.mutation_gate
            research_workspace.update_research_workspace_manifest(
                live.workspace, pointed, gate=gate
            )
            return {
                "status": "INSTALLED_NON_DEFAULT_RESEARCH",
                "authority_hash": "a",
                "strategy_package_ids": [r.strategy_id for r in FROZEN_RESEARCH_BOOK_RECIPES],
            }

        monkeypatch.setattr(live.operations.research_strategies, "install", install)
        answer = _cli(live, capsys, "strategy", "install", "--task", str(uuid4()))["data"]
        assert answer["status"] == "INSTALLED_NON_DEFAULT_RESEARCH", answer
        # The research books in their shipped order, Rebound Return first: the Host names the
        # Trend Rebound Book for a first use.
        assert answer["strategy_package_ids"][0] == "RETURN_G6_MU_ONLY", answer
        assert answer["first_use_strategy_package_id"] == "BALANCED_G2_G6_EQUAL_CAPITAL", answer
        assert live.operations.installed()

        packages = live.application.resolver.installed_packages()
        assert live.application.executor.packages == dict(packages)
        proof_root = tmp_path / "disclosure"
        proof_root.mkdir()
        with _harness(proof_root) as harness:
            result = _run(harness, PortfolioResearchSpec.default())
            program = harness.application.program(result.result_hash)
            report = harness.application.report(result.result_hash)
        assert program.strategy_package_hash not in packages
        with pytest.raises(
            ValueError, match=r"^portfolio_application\.program_package_not_installed$"
        ):
            live.application.executor.disclosure(report=report, program=program)

        controls = _cli(live, capsys, "strategy-book", "controls", "--package", package_id)["data"]
        assert controls.get("template"), controls
        (evidence / f"{EVIDENCE_PACKAGE_ID}.json").unlink()
        plan_file = tmp_path / "plan.json"
        plan_file.write_text(
            json.dumps({"operation": "PLAN", "spec": controls["template"]}), encoding="utf-8"
        )
        planned = _cli(live, capsys, "request", "--file", str(plan_file))
    # The installed package owns the plan's refusal when its admitted score evidence is gone.
    assert planned["failure_code"] == "alpha_research.replay_manifest_absent", planned


@pytest.mark.proves("product_host.the_strategy_install_releases_a_builds_kept_decodes")
def test_the_strategy_install_releases_the_decodes_its_build_kept() -> None:
    """requirement: installing a prepared strategy ends its build and drops the decodes its
    Tasks kept, so a later read decodes again."""
    from types import SimpleNamespace
    from typing import Any, cast

    from alphalattice.control.product_host.composition import portfolio_research_operations as ops
    from alphalattice.control.workspace_runtime import content_store as store

    built: list[str] = []
    build = lambda: built.append("a") or ("decoded", "a")
    tasks = SimpleNamespace(task_control_registry=SimpleNamespace(tasks=tuple))
    installs = SimpleNamespace(install=lambda _task: {"status": "INSTALLED"})
    host = SimpleNamespace(workspace_session=tasks, research_strategies=installs, application=None)
    store.release_verified_kept_values()
    for install in (False, False, True):
        if install:
            ops.PortfolioResearchOperations._install(cast(Any, host), uuid4())
        with store.verified_array_read_scope():
            store.verified_request_value(("kept", "a"), build, nbytes=8, _kept=True)
    assert built == ["a", "a"]
