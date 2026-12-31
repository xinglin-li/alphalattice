from __future__ import annotations

import ast
import importlib
import json
import os
import shutil
import sys
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import identity_successors
from alphalattice.capabilities.domain_contracts.identity_successors import (
    IdentitySuccessorError,
    is_current,
    latest,
    predecessors,
    recorded_moves,
    recorded_origin,
)
from alphalattice.capabilities.domain_contracts.source_identity import (
    current_module_name,
    number_deciding_rule,
    observe_source_closures,
    source_component_id_from_tracked_path,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    VALUE_ROLE_PREFIXES,
    recipe_hashes_match,
)

ROOT = Path(__file__).resolve().parents[2]


def test_old_and_namespaced_paths_resolve_the_same_semantic_component() -> None:
    assert source_component_id_from_tracked_path(
        "src/alpha_modeling/runtime/service.py"
    ) == source_component_id_from_tracked_path(
        "src/alphalattice/capabilities/alpha_modeling/runtime/service.py"
    )
    assert (
        source_component_id_from_tracked_path(
            "src/alphalattice/capabilities/alpha_modeling/runtime/service.py"
        )
        == "alpha_modeling.runtime.service"
    )


_A, _B, _C, _D = ("blake3:" + digit * 64 for digit in "abcd")


def _successors(root: Path, moves: list[dict[str, str]], *, version: int = 1) -> Path:
    directory = root / "config" / "identity-successors"
    directory.mkdir(parents=True)
    header = {"schema": "identity-successors", "version": version}
    directory.with_suffix(".json").write_text(
        json.dumps(dict(header, moves=moves[:1])), encoding="utf-8"
    )
    for index, move in reversed(list(enumerate(moves[1:]))):
        (directory / f"{index:02d}.json").write_text(
            json.dumps(dict(header, moves=[move])), encoding="utf-8"
        )
    return root


def _move(role: str, predecessor: str, successor: str) -> dict[str, str]:
    return {
        "role": role,
        "predecessor": predecessor,
        "successor": successor,
        "change": "test",
        "reason": "test",
    }


@pytest.fixture
def successor_chain(tmp_path: Path) -> Path:
    return _successors(
        tmp_path,
        [
            _move("role", _A, _B),
            _move("role", _B, _C),
            _move("other", _C, _D),
            _move("loop", _A, _B),
            _move("loop", _B, _A),
        ],
    )


def test_a_recorded_move_names_the_installed_authority_for_its_role_only(
    successor_chain: Path,
    monkeypatch,
) -> None:
    """Control: Recorded move names installed authority for its role only."""
    root = successor_chain
    recorded_moves(root)
    monkeypatch.setattr(identity_successors, "is_blake3", lambda _: pytest.fail("digest rechecked"))
    assert is_current("role", _C, _C, root=root)
    assert is_current("role", _A, _C, root=root), "two recorded moves lead to the installed value"
    assert not is_current("role", _C, _A, root=root), "a move is one way"
    assert not is_current("role", _C, _D, root=root), "another role's move is not this one's"
    assert not is_current("role", _D, _C, root=root), "an unrecorded value is historical"
    assert not is_current("loop", _A, _C, root=root), "a recorded cycle ends, not current"


def test_a_bound_value_is_held_at_the_origin_its_recorded_moves_lead_from(
    successor_chain: Path,
) -> None:
    """Control: Bound value is held at origin its recorded moves lead from."""

    root = successor_chain

    assert recorded_origin("role", _C, root=root) == _A
    assert recorded_origin("role", _A, root=root) == _A
    assert recorded_origin("role", _D, root=root) == _D, "an unrecorded value is its own"
    assert recorded_origin("other", _D, root=root) == _C, "each role follows its own moves"
    assert recorded_origin("loop", _A, root=root) in {_A, _B}, "a recorded cycle ends"

    tied = _successors(root.parent / "tied", [_move("role", _A, _C), _move("role", _B, _C)])
    assert recorded_origin("role", _C, root=tied) == _A
    assert predecessors("role", _C, root=tied) == (_C, _A, _B)

    # A historical audit record cannot make a pre-BLAKE3 identity current.
    retired = "a" * 64
    root = _successors(root.parent / "retired", [_move("role", retired, _B), _move("role", _B, _C)])

    assert [move.predecessor for move in recorded_moves(root)] == [retired, _B]
    assert not is_current("role", retired, _C, root=root)
    assert predecessors("role", _C, root=root) == (_C, _B)
    assert recorded_origin("role", _C, root=root) == _B


def test_a_keyed_store_finds_what_was_sealed_before_a_recorded_move(tmp_path: Path) -> None:
    """requirement (LAWS.md ID1, W9a): a store keyed by a recorded value finds the entries
    sealed under a value recorded moves lead from -- through ``latest`` on both sides of a
    key, or ``predecessors`` of the installed value -- and no other role's."""

    root = _successors(
        tmp_path,
        [_move("role", _A, _B), _move("role", _B, _C), _move("other", _D, _C)],
    )

    assert latest("role", _A, root=root) == latest("role", _C, root=root) == _C
    assert latest("role", _D, root=root) == _D, "another role's move is not this one's"
    assert predecessors("role", _C, root=root) == (_C, _B, _A), "nearest first"
    assert predecessors("role", _A, root=root) == (_A,), "a move is one way"
    assert all(
        is_current("role", value, _C, root=root) for value in predecessors("role", _C, root=root)
    )

    # A value moved back to one held before (A to B, B to C, C back to B) moves again (B to D): the
    # later move from the revisited B supersedes the earlier one, and A, B and C all lead to D.
    revisited = _successors(
        tmp_path / "revisited",
        [
            _move("role", _A, _B),
            _move("role", _B, _C),
            _move("role", _C, _B),
            _move("role", _B, _D),
        ],
    )
    for value in (_A, _B, _C):
        assert latest("role", value, root=revisited) == _D, value
        assert is_current("role", value, _D, root=revisited), value
        assert value in predecessors("role", _D, root=revisited), value
    for value in (_A, _B, _C, _D):  # backward and forward agree: the superseded B to C is not read
        assert all(
            is_current("role", earlier, value, root=revisited)
            for earlier in predecessors("role", value, root=revisited)
        ), value
    assert predecessors("role", _C, root=revisited) == (_C,)
    assert recorded_origin("role", _D, root=revisited) == _A
    returned = _successors(
        tmp_path / "returned",
        [_move("role", _A, _B), _move("role", _B, _A), _move("role", _A, _D)],
    )
    assert recorded_origin("role", _D, root=returned) == _A, "an origin bound before a revisit"
    recipe = f"{VALUE_ROLE_PREFIXES[-1]}book"  # a recipe hash moved back and on matches from each
    recipes = _successors(
        tmp_path / "recipes",
        [
            _move(recipe, _A, _B),
            _move(recipe, _B, _C),
            _move(recipe, _C, _B),
            _move(recipe, _B, _D),
        ],
    )
    assert all(recipe_hashes_match(value, _D, root=recipes) for value in (_A, _B, _C))
    assert not recipe_hashes_match(_A, _D, root=revisited), "only a value role's moves join"


@pytest.mark.parametrize(
    ("moves", "version", "code"),
    [
        pytest.param(
            [_move("role", _A, _B)],
            2,
            "shared_kernel.identity_successors_from_another_build",
            id="foreign-version",
        ),
        pytest.param(
            [_move("role", _A, _A)],
            1,
            "shared_kernel.identity_successor_invalid",
            id="self-successor",
        ),
        pytest.param(
            [_move("role", _A, "blake3:" + "F" * 64)],
            1,
            "shared_kernel.identity_successor_invalid",
            id="invalid-hash",
        ),
        pytest.param(
            [{"role": "role", "predecessor": _A}],
            1,
            "shared_kernel.identity_successor_invalid",
            id="incomplete-move",
        ),
        pytest.param(
            [_move("role", _A, _B), _move("role", _A, _B)],
            1,
            "shared_kernel.identity_successor_invalid: duplicate role " + _A,
            id="duplicate-predecessor",
        ),
        pytest.param(
            [_move("role", _A, _B), _move("role", _A, _C)],
            1,
            "shared_kernel.identity_successor_invalid: duplicate role " + _A,
            id="conflicting-successor",
        ),
        pytest.param(
            [_move("role", _A, _B), _move("role", _B, _C), _move("role", _B, _D)],
            1,
            "shared_kernel.identity_successor_invalid: duplicate role " + _B,
            id="repeated-without-a-cycle",
        ),
    ],
)
def test_moves_this_build_cannot_read_are_refused_not_ignored(
    tmp_path: Path, moves: list[dict[str, str]], version: int, code: str
) -> None:
    root = _successors(tmp_path, moves, version=version)

    with pytest.raises(IdentitySuccessorError, match=code) as refusal:
        is_current("role", _A, _B, root=root)
    assert "identity-successors" in str(refusal.value)


def test_the_committed_moves_read_and_each_predecessor_moves_once_per_role(
    tmp_path: Path,
) -> None:
    # Once per link: a landing's next move from the value a role's last move reached, a value
    # it moved back to included, reads and leads that chain to the new value.
    moves = recorded_moves(ROOT)
    reached = {move.role: move.successor for move in moves}
    composed = tmp_path / "composed" / "config" / "identity-successors"
    composed.mkdir(parents=True)
    ledger = ROOT / "config" / "identity-successors"
    composed.with_suffix(".json").write_bytes(ledger.with_suffix(".json").read_bytes())
    for path in ledger.glob("*.json"):
        (composed / path.name).write_bytes(path.read_bytes())
    (composed / "9-landing.json").write_text(
        json.dumps(
            {
                "schema": "identity-successors",
                "version": 1,
                "moves": [_move(role, value, _D) for role, value in reached.items()],
            }
        ),
        encoding="utf-8",
    )

    for move in moves:
        if latest(move.role, move.predecessor, root=ROOT) == reached[move.role]:
            assert latest(move.role, move.predecessor, root=composed.parents[1]) == _D, move.role


def test_study_identities_track_no_platform_or_build_file() -> None:
    """A study's replay compares its kind's implementation closure; a
    composition, storage, Task or build file there made an edit that decides no number
    refuse every saved study of the kind."""

    from devtools.architecture.identity_closures import closure_sites, path_class, report

    study = {
        site.numerical_role: site
        for site in closure_sites(ROOT)
        if site.numerical_role
        in {
            "FACTOR_DEVELOPMENT_EXPERIMENT | ALPHA_DEVELOPMENT_EXPERIMENT",
            "RISK_DEVELOPMENT",
            "RISK_DEVELOPMENT_HANDOFF",
        }
    }

    assert len(study) == 3 and all(site.tracked_paths for site in study.values())
    platform = sorted(
        f"{role}: {path}"
        for role, site in study.items()
        for path in site.tracked_paths or ()
        if path_class(path) != "DOMAIN"
    )
    assert not platform
    assert report(ROOT, ["src/alphalattice/foundation/factor_research/experiments/execution.py"])


# identity_readout.py at the BLAKE3 cutover d1ffa1481fb4e2a7ee3fedc181688a210880940e.
_BLAKE3_CUTOVER = """\
alpha_research.campaign_decision_policy=blake3:a91eabd195c767a22b9a61fc3f4dfddf6cc4389775aa4a8876a3d9ab4c5eabc1
alpha_research.campaign_scale_catalog=blake3:486d0964ab174952511bcc5d42840fb99359bb3dbe383376819e9e2a86205c3b
alpha_research.component_recipe.broad_feature=blake3:790e60f69bce202333ffc5a62d883d2b320045675241dfa7e3cbaaa27cd0654d
alpha_research.component_recipe.contextual_momentum=blake3:6a5bebfa765ddebbfda61ad8497b90ca704eea408d027e800f4e33b2ea807152
alpha_research.component_recipe.fast_rebound=blake3:2047b16f505035d6427ee97aa3338d84f95a7c37060308ca79bfb4253873839d
alpha_research.component_recipe.trend_candidate=blake3:04c8dc7a2c3beece8f9f52ca5736a47c670764f7bcb63b64e9704584ceef4f04
alpha_research.model_lifecycle_replay=blake3:d8ef361daed33f2df49ea9c356c652b29ac855cf55f15e027316c3bf207b978e
alpha_research.product_recipe=blake3:f70b08583d2350e547b9f227ae73c6a1f55b059dde2fc1cf9d4d2bfc7e3369b6
alpha_research.return_unit_capability=blake3:06a2fb8bb5aec5920e9e826e09cd178ef85f3ff62098a78ab4bae1fa00d592ef
alpha_research.scale_implementation.ASYMMETRIC_EWMA_XS_DISPERSION=blake3:7a5a45cc2f3cc78f7b3edcd1e4adca3dc8db062111a3a4ec945af3ff9c7972f5
alpha_research.scale_implementation.EWMA_XS_DISPERSION=blake3:f0439a6bccb8ee1cd2a5fdf034b23fe42e933df89475cce621675c00a9eb6a2d
alpha_research.scale_implementation.HAR_XS_DISPERSION=blake3:e29e321897683372e943e99bef5e5474e09f250431f1e7717ec2a8a090191b15
alpha_research.scale_implementation.LAGGED_XS_DISPERSION=blake3:04a12a40346790443a0e9eeaecd31cf31672a5bd1858748c5b399db4fd98eb3a
alpha_research.strategy_recipe=blake3:aea75074b428d69d54e5cdcc0092d334364a52223d6a877c10954440edbac53d
alternative_evidence.acquisition_binding=blake3:02cbca47334aaec71fe962a334e1207399e8ad169411f4514f56691ab69abdf5
alternative_evidence.analysis_policy=blake3:2d95a4bf9e6d6a8ca9eff6acbafa624de1fd004a2c343ff5c9f51abf458e200f
alternative_evidence.canonicalization_binding=blake3:ec4be0c1f9309cdfac08a2e9e84b1ce9cc1608e2a8b44c40ca16ab629e7df443
alternative_evidence.decision_policy=blake3:ce2c85a7930e3336840d939a0ac98a08e691bd6ba2702799919965291b00830e
alternative_evidence.publication_binding=blake3:b45031d606e0056ce6c8e5a080b4da82489dfbdd27384c2af223e02c03fa9bb7
alternative_evidence.retrieval_binding=blake3:1fb22f90bf1940aa09a0641e2f360b657ddb80fe37e06aee76d3c8970d09f5fb
chief_risk_officer.portfolio_review_policy=blake3:b7b50cc7bc1caf346cfceb564fe44e46f7b4d92b04f06fa0c5c1969f77fb0054
factor_research.review_decision_policy=blake3:a074bd833a4ef29cfe50283af0cf8a97fa881d1158ebd5508ddc7dfa6105501a
feature_engine.factor_value.ABSOLUTE_STATE=blake3:c86db890de8d96a5ac780259e1a3e9e27e7af8023c5f0b0e4491d0417f26902a
feature_engine.factor_value.DOWNSIDE_TAIL=blake3:25a0de341ba7de83a6587a23445896da42e24e706a7cf5d4e764775f8e25e44d
feature_engine.factor_value.FACTOR_FORMULA=blake3:7d7e87c49bd258fb6e07431529b25c9e7d1becf35a6b96ecbc6f0f14665ab373
feature_engine.factor_value.OPEN_INTRADAY=blake3:e16d5b391596574cc8a33f4fca3e81325cece66e33d5802b3dad350f6458721a
feature_engine.factor_value.RESIDUAL_REVERSAL=blake3:1fcedb2f8ac6e124a8d82622a67031e17a5e6549e8e264870de8ea5dd8f8b128
feature_engine.factor_value.SECTOR_LEADER_LAG=blake3:685a78ceac8f94e19f14164e110dd5eb7327eae0d91fc985bc9612fc49334f99
feature_engine.factor_value.SESSION_LIQUIDITY=blake3:c05dd87857d6deacb780238bd0e562644b2666714faeffbe5178c7a631e4dc72
feature_engine.factor_value.SESSION_OBSERVATION=blake3:8927882c5e4a2afb3dff6fb21f0a14361d9b7bda8d152304c48736f415d148ed
feature_engine.factor_value.STATE_INTERACTION=blake3:a37873eb6a0ea6f8ab111e7e388dab12ad6d501ac697665e14c5dde4e69a7ce7
feature_engine.factor_value.controls=blake3:01eee097e672b554bf2a3ea164dcac51c35b70ea369078db7da8bfc4a438787c
feature_engine.preprocessing_catalog=blake3:6c3ce17c27fd7f40119770c4184be70ae96128c27d58df882aac6efb2af8996d
feature_engine.preprocessing_implementation.JOINT_PRIMARY_RELATIVE_FACTOR_STD_Z=blake3:68c004b90038633764740612c995357fd5907885a38e8b27254e511a917f7e28
feature_engine.preprocessing_implementation.JOINT_PRIMARY_STATE_INTERACTION_BLOCK=blake3:4ebba87ab5ee232b3b748ed2f689364652364d211d7e50e7dea361e3c64b4ebf
feature_engine.preprocessing_implementation.ROBUST_SECTOR_NEUTRAL_Z=blake3:7d3e28df3c378851dc0e3fdca66f6c08f6b70593b639fba7336a1ec128b972d6
feature_engine.preprocessing_implementation.ROBUST_UNIVERSE_Z=blake3:485ef42f3b2966c4d1e9db5866ca0e7c61889acf51df6118b3e3107d9978706b
feature_engine.preprocessing_implementation.STATE_INTERACTION_BLOCK=blake3:722d7455ab52ca15dfc5cea6a77abef4bc98fad9f3b969b5a9d25c9412b90d40
feature_engine.preprocessing_implementation.TIME_SERIES_ABSOLUTE_STATE_ROBUST=blake3:10366307d67708806bfcf79647729164d9c02cc4a1b11052b9bd0d5417364767
feature_engine.source_availability_catalog=blake3:f7bb6c113c96bd5ce64e85629718f95cf91003ecf3f0f563775ddfe4c6e57c04
portfolio_strategy_lab.book_alpha_recipe.rebound_return=blake3:ff304940c26bb80b2994126ffa4e10d2b30dd4e0c9a165ced28210bb5bce8f7b
portfolio_strategy_lab.book_alpha_recipe.trend_rebound=blake3:6dac0cd9dcfb69a4bef11f4392a7cfceda95d8f0ff1ace0feb61b346265cc86a
portfolio_strategy_lab.book_recipe.four_component=blake3:4b5c963e095804592b59cadc0014a9826832847c49f8598feaeda30ddccd78cb
portfolio_strategy_lab.book_recipe.rebound_return=blake3:672131fdcd3525241c0a2d60078c27597774701570a6e521f525ce0b1c8db27d
portfolio_strategy_lab.book_recipe.trend_rebound=blake3:230ad6f413560f12fa8d8de67b468f3a1ca274a46446b0dea7f366626868bf63
portfolio_strategy_lab.policy_binding.four_component=blake3:491e5abe4d4e69675b7953a1d13c716f2b887fdc2117bf529fd09c18865f374c
portfolio_strategy_lab.policy_binding.rebound_return=blake3:29a9fdb69793b72be5565329f09a02b04eb05f24d82ebbf348f49e2ab8646480
portfolio_strategy_lab.policy_binding.trend_rebound=blake3:415b825e402cb62514a135b8bb3032f47aa6328f78a95c35f672335c9d0e5640
portfolio_strategy_lab.policy_catalog.four_component=blake3:928556dfff44c78a936eae71657cfbfb3f569448ed7bd2b3670dbd1214d0fd51
portfolio_strategy_lab.policy_catalog.rebound_return=blake3:ab7fc8193a6c129883d0d6bf31579f3e5911ade26302ff706c2f710993b4e8c1
portfolio_strategy_lab.policy_catalog.trend_rebound=blake3:3157be7b33e74011ceb7fa020cc07f0144fb6da799665f10be0b3581dc966745
portfolio_strategy_lab.public_path=blake3:187d66fc2fb5fa0a824944d63940c75269bfd4631394bc171dcdf0a815283776
product_host.conditional_decision_advancement=blake3:0bdb0377ce7e0c3b0a7daee2cc4376ccb7f6c1fbb7c25efb9b75a0b2b8715ae2
product_host.portfolio_updates=blake3:324c1cefb5367d4205ef4b40a8a990b797bcc2c1db021e47df3e137190927927
product_host.research_component_training_input=blake3:277898e863979410a3e1eb19d8a1671f7b33f72c4e390a2347c36dda30460165
product_host.research_feature_materialization=blake3:c9c4afc468d8624a8c90a7bfd1324f6701964676484c6fdce1f9f4b65563756e
product_host.research_feature_materialization.prepared=blake3:e68915b4c1329cc834ee1b3ec9a608c4e45873000e591e567174fad5889dbe03
product_host.research_feature_source_projection=blake3:1a31c473ccfbd20ce9f2456c9ad7b9c018feec7ca86dbf698d46ee5f286a15ea
product_host.research_input_capture=blake3:1bf376e4e4d8893647c08b21a081e0ce1c0c52cfc0a92b1d2863c9dfae1a6146
product_host.research_input_materializer=blake3:e4be43fa8d05740c8b1fcf5e41d527390511aec22bb94c4ee6e7fb91769ddbae
product_host.research_strategy_preparation=blake3:c515537c4d819fda88761bf981dee55ad663ade4b792e58995a1a448e4c9bffd
product_host.strategy_calibration=blake3:d6fdf7b9859d32233088ec64a55af1a81bb25caea334c66f2afd6ded202dc1d2
product_host.strategy_scoring=blake3:62b14eefc2931be1ca23ab7aac17e9ae0c3d47ab6765010c9ca9fcfae1955cc8
product_host.workspace_preparation=blake3:15f838d2416eff1d4cdda6e7a7e7177adc51bf9aa5d0e0ad8045c23535f154f1
research_experiment.alpha.model-development.implementation=blake3:3176b9ef4eb43d3e2de51aad90f2a2bb225fe379b0db4295bbd210d63caed7ec
research_experiment.alpha.model-development.lifecycle.implementation=blake3:3176b9ef4eb43d3e2de51aad90f2a2bb225fe379b0db4295bbd210d63caed7ec
research_experiment.alpha.qualification.implementation=blake3:9e8394867368a40fb57c5e9cd220d5f99692157afd315ba63df349af7763126e
research_experiment.factor.screening-development.implementation=blake3:37aff63db38dbbd2dd703b65eefa3f89594ff4b5337d8a6e0fadfbdd35b26a35
research_experiment.portfolio.policy-development.implementation=blake3:f5c735fad0fe5b1c8e4d985dacf382abf871e69b0e945dd64dd150ec46445b12
research_experiment.risk.covariance-development.implementation=blake3:95154eef6a594ebefa9c210afc81401fb9b8466e3d30bcd00f76774b604297b6
risk_research.estimator.risk-covariance-diagonal-shrunk-ledoit-wolf=blake3:2bcffb523239bd90b0bdc3bbabed849ca6ac5610b0f6c891130aa19317bfb859
risk_research.estimator.risk-covariance-ewma-standardized-ledoit-wolf=blake3:956c987a536fe2b64a201b79625ee0279ef43b7f1386dbf3ce5d651b785b271a
risk_research.estimator.risk-covariance-fast-slow-ledoit-wolf=blake3:ea7b790a6ecbcb810727c1b3693435b2b8e900f5fc8337a5313210d66f386183
risk_research.estimator_catalog=blake3:c934fc2d397cc0d54aa9db21b9dac2a71ee27bc40a3e9f420a8f8e83584132d1
sector_research.development_execution=blake3:41ca001f89fdde6b6b14d06f50b231b9b095faf53048b8cca8638acb9294289c
sector_research.forecast_catalog=blake3:2341d7d6e080b58d5419adeac3a3663ffdbe009679e78c7d56bf472b34ab30f8
sector_research.method.DISTRIBUTED_LAG_ELASTIC_NET=blake3:77fea2fb68feeab345ce2104f9f74274e952d97bffcf10d492650cf285cdf8cc
sector_research.method.EWMA_SECTOR_MEAN=blake3:82157ba52e90d3fabb616e228dd671742d641a60a888e7caba7aa5b8faa6a151
sector_research.method.SECTOR_RELATIVE_STRENGTH_126=blake3:799e2add62ddea400a86b9c7b5189844bd82ea1e336cfbd69fe9ac53eb7746c0
sector_research.method.ZERO_SECTOR_FORECAST=blake3:7dfb551d1fca4c326a0638121a7560ba044525f0503600a97bfb046ab1cdd2ae
"""


@pytest.mark.proves("domain_contracts.installed_roles_reach_the_blake3_cutover")
def test_every_recorded_role_is_in_the_roles_table_and_resolves() -> None:
    """Each installed role keeps its cutover and effective recorded BLAKE3 values current."""
    import identity_readout
    from devtools.architecture.identity_closures import successor_problems

    table = json.loads((ROOT / "config" / "identity-roles.json").read_text(encoding="utf-8"))
    roles = {entry["role"]: entry for entry in table["roles"]}
    assert len(roles) == len(table["roles"]), "a role listed twice"
    retired = {entry["role"]: entry for entry in table["retired"]}
    assert len(retired) == len(table["retired"]), "a role retired twice"
    assert not set(roles) & set(retired), "a retired role is still installed"
    for role, entry in retired.items():
        assert set(entry) == {"role", "retired_by", "reason"} and all(entry.values()), role
    assert successor_problems(ROOT) == []  # the hook's identity-successors rule
    for role, entry in roles.items():
        assert entry["comparison"] in {"IS_CURRENT", "EXACT"}, role
        assert entry["closure"] in {"LISTED", "BY_RULE"}, role
        module_name, _, qualname = entry["installed"].partition(":")
        target = importlib.import_module(module_name)
        for part in qualname.split("."):
            target = getattr(target, part)
        assert callable(target), role
    installed = identity_readout.readout()
    cutover = dict(line.split("=", 1) for line in _BLAKE3_CUTOVER.splitlines())
    assert cutover
    required = {role: {anchor} for role, anchor in cutover.items() if role not in retired}
    for move in identity_successors.effective_moves(ROOT):
        if move.role not in retired:
            required.setdefault(move.role, set()).update((move.predecessor, move.successor))
    disconnected = {}
    for role, values in required.items():
        value = installed.get(role)
        chain = set(predecessors(role, value, root=ROOT)) if value is not None else set()
        if missing := values - chain:
            disconnected[role] = (value, sorted(missing))
    assert not disconnected, f"BLAKE3 identities disconnected: {disconnected}"

    architecture = ROOT / "config" / "package-architecture.json"
    registry = json.loads(architecture.read_text(encoding="utf-8"))
    packages = {package["package_id"] for package in registry["packages"]}
    assert set(table["number_deciding_packages"]) <= packages
    # The rule leaves out what B5's scanner classes as platform, and nothing else.
    from devtools.architecture.identity_closures import path_class

    for segment in table["platform_segments"]:
        assert path_class(f"src/alphalattice/investment/desk/{segment}/module.py") != "DOMAIN"
    assert path_class("src/alphalattice/investment/desk/models/module.py") == "DOMAIN"


def test_every_factor_value_has_a_readout_role_and_binds_its_recorded_origin() -> None:
    """Every factor value has a readout role and binds its recorded origin."""

    from alphalattice.foundation.feature_engine.catalog.contracts import (
        SOURCE_AVAILABILITY_ROLE,
        FeatureCatalog,
    )
    from alphalattice.foundation.feature_engine.catalog.observation_clock import (
        installed_source_availability_catalog,
    )
    from alphalattice.foundation.feature_engine.producers.arithmetic_identity import (
        FACTOR_METHOD_FAMILY_OWNERS,
        FACTOR_VALUE_ROLE,
        control_arithmetic_content_hash,
        control_arithmetic_rule_identity,
        method_family_content_hash,
        method_family_rule_identity,
    )

    table = json.loads((ROOT / "config" / "identity-roles.json").read_text(encoding="utf-8"))
    values = {
        entry["role"]: entry
        for entry in table["roles"]
        if entry["role"].startswith(f"{FACTOR_VALUE_ROLE}.")
    }
    assert set(values) == {
        f"{FACTOR_VALUE_ROLE}.{name}" for name in (*FACTOR_METHOD_FAMILY_OWNERS, "controls")
    }
    assert {(v["comparison"], v["closure"]) for v in values.values()} == {("IS_CURRENT", "BY_RULE")}
    assert control_arithmetic_content_hash() == recorded_origin(
        f"{FACTOR_VALUE_ROLE}.controls", control_arithmetic_rule_identity()
    )
    for family, owners in FACTOR_METHOD_FAMILY_OWNERS.items():
        assert method_family_content_hash(family, owners) == recorded_origin(
            f"{FACTOR_VALUE_ROLE}.{family}", method_family_rule_identity(family, owners)
        )
    assert FeatureCatalog.load().binding.source_availability_policy_hash == recorded_origin(
        SOURCE_AVAILABILITY_ROLE, installed_source_availability_catalog().catalog_hash
    )


MODEL = (
    '"""Fit."""\n'
    "from typing import TYPE_CHECKING\n\n"
    "from . import helper\n"
    "from .storage import reader\n"
    "from .storage import writer\n"
    "from .helper import offset\n"
    "from .helper import scale as step, Y\n"
    "from .helper import offset as step\n"
    "from .helper import scale as rate\n\n"
    "if TYPE_CHECKING:\n    from .helper import Y\n\n"
    "SHIFT = 1\n\n\n"
    "def fit():\n"
    "    total: int = SHIFT\n"
    "    return rate() + total + helper.Y + offset()\n\n\n"
    "def twice():\n"
    "    helper.scale()\n"
    "    return offset() + step()\n\n\n"
    "READY = twice()\n"
)


class Seen(StrEnum):
    SAME = "same"
    ROTATES = "rotates"


def _replaced(relative: str, *pairs: tuple[str, str]) -> Callable[[Path], None]:
    def edit(source: Path) -> None:
        path = source / relative
        text = path.read_text(encoding="utf-8")
        for old, new in pairs:
            assert old in text
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8")

    return edit


def _moved(source: Path) -> None:
    desk = source / "investment" / "desk"
    (desk / "model.py").rename(desk / "fitting.py")
    for relative in ("control/host/entry.py", "investment/desk/__init__.py"):
        _replaced(relative, (".model import", ".fitting import"))(source)


MODEL_PATH = "investment/desk/model.py"
EDITS: dict[str, tuple[Callable[[Path], None], Seen]] = {
    "unchanged": (lambda _source: None, Seen.SAME),
    "module shared by two roles": (lambda _source: None, Seen.ROTATES),
    "same-tick rewrite": (_replaced(MODEL_PATH, ("SHIFT = 1", "SHIFT = 2")), Seen.ROTATES),
    "rewrite with restored mtime": (
        _replaced(MODEL_PATH, ("SHIFT = 1", "SHIFT = 2")),
        Seen.ROTATES,
    ),
    "comment": (_replaced(MODEL_PATH, ("SHIFT = 1\n", "SHIFT = 1  # a shift\n")), Seen.SAME),
    "docstring": (_replaced(MODEL_PATH, ('"""Fit."""', '"""Fit, in other words."""')), Seen.SAME),
    "import moved into a function": (
        _replaced(
            MODEL_PATH,
            ("from .helper import scale as rate\n", ""),
            ("def fit():\n", "def fit():\n    from .helper import scale as rate\n\n"),
        ),
        Seen.SAME,
    ),
    "import alias renamed": (
        _replaced(MODEL_PATH, ("scale as rate", "scale as speed"), ("rate()", "speed()")),
        Seen.SAME,
    ),
    "import through a re-export": (
        _replaced("control/host/entry.py", ("desk.model import fit", "desk import fit")),
        Seen.ROTATES,
    ),
    "module moved, same body": (_moved, Seen.SAME),
    "constant changed": (_replaced(MODEL_PATH, ("SHIFT = 1", "SHIFT = 2")), Seen.ROTATES),
    "called body changed": (
        _replaced("investment/desk/helper.py", ("return 2", "return 3")),
        Seen.ROTATES,
    ),
    "operator changed": (_replaced(MODEL_PATH, ("rate() + total", "rate() - total")), Seen.ROTATES),
    "import moved into one of its two readers": (
        _replaced(
            MODEL_PATH,
            ("from .helper import offset\n", ""),
            ("def fit():\n", "def fit():\n    from .helper import offset\n\n"),
        ),
        Seen.ROTATES,
    ),
    "imports kept for their effect reordered": (  # a leading block is a set: a sort moves nothing
        _replaced(
            MODEL_PATH,
            (
                "from .storage import reader\nfrom .storage import writer\n",
                "from .storage import writer\nfrom .storage import reader\n",
            ),
        ),
        Seen.SAME,
    ),
    "imports that rebind one name reordered": (  # the later binding is the one read
        _replaced(
            MODEL_PATH,
            (
                "from .helper import scale as step, Y\nfrom .helper import offset as step\n",
                "from .helper import offset as step\nfrom .helper import scale as step, Y\n",
            ),
        ),
        Seen.ROTATES,
    ),
    "import moved below a guard": (
        _replaced(
            MODEL_PATH,
            ("from .helper import offset\n", ""),
            ("import Y\n\n", "import Y\nfrom .helper import offset\n\n"),
        ),
        Seen.ROTATES,
    ),
    "import moved below an annotation": (
        _replaced(
            MODEL_PATH,
            ("from .helper import scale as rate\n", ""),
            ("total: int = SHIFT\n", "total: int = SHIFT\n    from .helper import scale as rate\n"),
        ),
        Seen.ROTATES,
    ),
    "import moved below a call": (
        _replaced(
            MODEL_PATH,
            ("from .helper import offset as step\n", ""),
            ("helper.scale()\n", "helper.scale()\n    from .helper import offset as step\n"),
        ),
        Seen.ROTATES,
    ),
}


def _settled_clock(monkeypatch: pytest.MonkeyPatch) -> int:
    """A clock past every scratch file's racy window: its first identity is held."""
    from alphalattice.capabilities.domain_contracts import source_identity
    from alphalattice.kernel.clock import wall_time_ns

    clock = wall_time_ns() + 10_000_000_000
    monkeypatch.setattr(source_identity, "wall_time_ns", lambda: clock, raising=False)
    return clock


def _written(path: Path, text: str) -> None:
    """Written in place with its write time put back, so the change time alone tells of it."""
    times = path.stat()
    path.write_text(text, encoding="utf-8")
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))


def _past_its_tick(path: Path) -> None:
    """The clock leaves the tick of this file's last change, so that the next change shows."""
    from alphalattice.kernel.identity.file_facts import file_stamp

    clock = path.with_suffix(".clock")
    clock.touch()
    while file_stamp(clock)[-1] <= file_stamp(path)[-1]:
        os.utime(clock)


def _replaced_whole(path: Path) -> None:
    beside = path.with_suffix(".next")
    shutil.copy2(path, beside)
    beside.replace(path)


MEANWHILE: dict[str, tuple[Callable[[Path], object], bool]] = {
    "linked": (lambda path: os.link(path, path.with_suffix(".link")), True),
    "unlinked": (lambda path: path.with_suffix(".held").unlink(), True),
    "linked and written": (
        lambda path: (os.link(path, path.with_suffix(".link")), _written(path, "X = 2\n")),
        False,
    ),
    "written": (lambda path: _written(path, "X = 2\n"), False),
    "written back to the same bytes": (lambda path: path.write_bytes(path.read_bytes()), False),
    "replaced by a file of the same bytes": (_replaced_whole, False),
}


def _held_elsewhere(
    root: Path, named: str, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Callable[[str], str], list[Callable[[Path], object]]]:
    """A module or a resource that is linked elsewhere, the identity of a role that reads it, and
    the changes made to it, one a role, between that role's read of its files and its last look."""
    from alphalattice.capabilities.domain_contracts import source_identity

    config, module = root / "config", root / "src/alphalattice/control/host/entry.py"
    for path, text in (
        (
            config / "identity-roles.json",
            '{"number_deciding_packages": ["desk"], "platform_segments": [], "roles": []}',
        ),
        (config / "some.lock", "X = 1\n"),
        (module, "X = 1\n"),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.link(path, path.with_suffix(".held"))
        long_ago = path.stat().st_mtime_ns - 3600 * 10**9
        os.utime(path, ns=(long_ago, long_ago))
    file = module if named == "module" else config / "some.lock"
    changes: list[Callable[[Path], object]] = []
    hash_closure = source_identity.canonical_hash

    def hashed(one: object) -> object:
        if changes:
            changes.pop(0)(file)
        return hash_closure(one)

    def identity(role: str) -> str:
        return source_identity.source_rule_closure_hash(
            root=root,
            tracked_paths=("config/some.lock", "src/alphalattice/control/host/entry.py"),
            semantic_owner="host",
            numerical_role=f"{role}:{root}",
        )

    monkeypatch.setattr(source_identity, "canonical_hash", hashed)
    return file, identity, changes


@pytest.mark.proves("domain_contracts.a_link_made_elsewhere_is_no_write")
@pytest.mark.parametrize("named", ["module", "resource"])
@pytest.mark.parametrize("meanwhile", MEANWHILE, ids=list(MEANWHILE))
def test_a_file_linked_while_an_identity_is_read_stands_and_a_written_one_is_refused(
    tmp_path: Path, meanwhile: str, named: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A link moves a file's change time alone; the bytes, size, write time and file decide."""
    from alphalattice.capabilities.domain_contracts import source_identity

    file, identity, changes = _held_elsewhere(tmp_path, named, monkeypatch)
    change, stands = MEANWHILE[meanwhile]
    before = [identity("AT REST"), identity("IN A PHASE")]
    changes.append(change)
    source_identity._ROLE_CLOSURES.clear()
    with source_identity.source_role_acquisition(fresh=True):
        if not stands:
            with pytest.raises(ValueError, match="source_identity_unsettled:AT REST"):
                identity("AT REST")
            return
        assert identity("AT REST") == before[0]
        os.link(file, file.with_suffix(".later"))  # and once more, before the phase's next read
        assert identity("IN A PHASE") == before[1]


@pytest.mark.proves("domain_contracts.a_link_made_elsewhere_is_no_write")
@pytest.mark.parametrize("named", ["module", "resource"])
def test_a_file_written_after_one_role_looked_at_it_is_refused_to_the_next(
    tmp_path: Path, named: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What an earlier role of the same phase compared says nothing of a later role's read."""
    from alphalattice.capabilities.domain_contracts import source_identity

    _, identity, changes = _held_elsewhere(tmp_path, named, monkeypatch)
    changes += [MEANWHILE["linked"][0], lambda path: _written(path, "X = 2\n")]
    with source_identity.source_role_acquisition(fresh=True):
        identity("FIRST")
        with pytest.raises(ValueError, match="source_identity_unsettled:NEXT"):
            identity("NEXT")


@pytest.mark.proves("domain_contracts.a_link_made_elsewhere_is_no_write")
@pytest.mark.parametrize("moment", ["before its checksum", "after its checksum"])
@pytest.mark.parametrize(
    "meanwhile",
    [
        "linked",
        "linked and written",
        "linked, then written",  # the first while it is read, the other while it is read again
        "replaced by a file of the same bytes",
    ],
)
def test_an_installed_file_linked_while_it_is_checked_is_still_the_one_installed(
    tmp_path: Path, meanwhile: str, moment: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The launcher's bytes prove themselves by the installation's record, whoever links it."""
    from alphalattice.kernel.identity import file_facts

    launcher = tmp_path / "launcher.py"
    launcher.write_text("X = 1\n", encoding="utf-8")
    checksum = file_facts.integrity_sha256_install_record
    with launcher.open("rb") as body:
        recorded = checksum(body)
    told = [MEANWHILE[one] for one in meanwhile.split(", then ")]
    changes, stands, moved = [one for one, _ in told], told[-1][1], []

    def checked(stream):
        found = checksum(stream) if moment == "after its checksum" else None
        _past_its_tick(launcher)
        try:
            moved.extend([changes.pop(0)(launcher)] if changes else [])
        except PermissionError:  # Windows lets no one replace a file that is open
            assert os.name == "nt" and meanwhile.startswith("replaced")
        return found or checksum(stream)

    monkeypatch.setattr(file_facts, "integrity_sha256_install_record", checked)
    size = launcher.stat().st_size
    assert file_facts.verified_install_file(launcher, recorded, size) is (stands or not moved)


@pytest.mark.parametrize("edit", EDITS, ids=list(EDITS))
def test_a_rule_closure_follows_imports_inside_the_deciding_packages_and_ignores_prose(
    tmp_path: Path, edit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rule closure follows the deciding imports and moves only with the code that runs."""

    from alphalattice.capabilities.domain_contracts.source_identity import (
        NumberDecidingRule,
        number_deciding_closure,
        source_rule_closure_hash,
    )

    source = tmp_path / "src" / "alphalattice"

    def write(relative: str, text: str) -> None:
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    for package in ("investment", "investment/desk/storage", "control"):
        write(f"{package}/__init__.py", "")
    write("investment/desk/__init__.py", "from .model import fit\n")
    write(
        "control/host/entry.py",
        "from typing import TYPE_CHECKING\n"
        "from alphalattice.investment.desk.model import fit\n"
        "from alphalattice.control.host import other\n"
        "if TYPE_CHECKING:\n    from alphalattice.investment.desk import typing_only\n\n\n"
        "def run():\n    return fit()\n",
    )
    write("control/host/other.py", "X = 1\n")
    write(MODEL_PATH, MODEL)
    write(
        "investment/desk/helper.py",
        "Y = 2\n\n\ndef scale():\n    return 2\n\n\ndef offset():\n    return 1\n",
    )
    write("investment/desk/storage/reader.py", "W = 4\n")
    write("investment/desk/storage/writer.py", "V = 5\n")
    write("investment/desk/typing_only.py", "Z = 3\n")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "identity-roles.json").write_text(
        json.dumps(
            {"number_deciding_packages": ["desk"], "platform_segments": ["storage"], "roles": []}
        ),
        encoding="utf-8",
    )
    entry = ("alphalattice.control.host.entry",)
    rule = NumberDecidingRule(frozenset({"desk"}), frozenset({"storage"}))
    modules = [
        "alphalattice.control.host.entry",
        "alphalattice.investment.desk",
        "alphalattice.investment.desk.helper",
        "alphalattice.investment.desk.model",
    ]
    assert sorted(number_deciding_closure(entry, root=tmp_path, rule=rule)) == modules

    from alphalattice.capabilities.domain_contracts import source_identity

    clock = _settled_clock(monkeypatch)
    if edit == "same-tick rewrite":
        model = source / MODEL_PATH
        # A same-size rewrite sees the exact same stamp on a coarse filesystem within its tick.
        trust = source_identity.FileDigestTrust
        version, opened = trust.version, trust.stamp
        racy = (*opened(model)[:3], clock, clock)

        def same_tick(path, *, handle=None):
            return racy if path == model else opened(path, handle=handle)

        monkeypatch.setattr(trust, "stamp", staticmethod(same_tick))
        monkeypatch.setattr(
            trust,
            "version",
            staticmethod(lambda path: (True, racy) if path == model else version(path)),
        )

    closures: list[object] = []
    source_reads: list[Path] = []
    hash_closure = source_identity.canonical_hash
    read_file = Path.read_bytes

    def hashed(payload):
        closures.append(payload)
        return hash_closure(payload)

    def read(path):
        if path.is_relative_to(source):
            source_reads.append(path)
        return read_file(path)

    monkeypatch.setattr(source_identity, "canonical_hash", hashed)
    monkeypatch.setattr(Path, "read_bytes", read)

    run = uuid4().hex

    def identity(role="EXAMPLE") -> str:
        return source_rule_closure_hash(
            root=tmp_path,
            tracked_paths=("src/alphalattice/control/host/entry.py",),
            semantic_owner="host",
            numerical_role=f"{role}:{run}",  # this run's own: a process holds what it read
        )

    if edit == "unchanged":
        model = source / MODEL_PATH
        observations = []
        read_version = source_identity.FileDigestTrust.version

        def observe_version(path):
            if path == model:
                observations.append(path)
            return read_version(path)

        with monkeypatch.context() as probe:
            probe.setattr(source_identity.FileDigestTrust, "version", staticmethod(observe_version))
            before = identity()
        assert len(observations) == 2  # opening and final confirmation for one acquired source
    elif edit == "same-tick rewrite":  # its stamp cannot tell, so its bytes are read twice
        with source_identity.observe_source_closures(lambda _closure: None):
            before = identity()
        original = model.read_bytes()
        with monkeypatch.context() as probe:
            rewrite = EDITS[edit][0]
            probe.setattr(
                source_identity, "canonical_hash", lambda one: (rewrite(source), hash_closure(one))
            )
            with pytest.raises(ValueError, match="source_identity_unsettled:EXAMPLE"):
                identity()
        model.write_bytes(original)
        closures.clear()
        assert identity() == before
    else:
        before = identity()
    assert identity() == before
    assert len(closures) == 1
    initial_reads = source_reads.copy()
    change, expected = EDITS[edit]
    if edit == "rewrite with restored mtime":
        from os import utime

        model = source / MODEL_PATH
        before_edit = model.stat()
        change(source)
        utime(model, ns=(before_edit.st_atime_ns, before_edit.st_mtime_ns))
    else:
        change(source)
    role = "ALSO_EXAMPLE" if edit == "module shared by two roles" else "EXAMPLE"
    assert identity() == before  # this process keeps what it first read
    with source_identity.observe_source_closures(lambda _closure: None):  # a new process's read
        after = identity(role)
    assert (Seen.SAME if after == before else Seen.ROTATES) is expected
    if edit == "unchanged":
        assert len(closures) == 2 and source_reads == initial_reads
        reached: list[dict[str, str]] = []
        with source_identity.observe_source_closures(reached.append):
            assert identity() == before
        assert [sorted(closure) for closure in reached] == [modules]
    elif edit == "module shared by two roles":
        assert len(closures) == 2 and source_reads == initial_reads
        _assert_shared_advancement_source_stamp(source / MODEL_PATH, identity, monkeypatch)
    elif edit in ("constant changed", "same-tick rewrite", "rewrite with restored mtime"):
        assert len(closures) == 2 and source_reads[len(initial_reads) :] == [source / MODEL_PATH]


def _assert_shared_advancement_source_stamp(model, identity, monkeypatch):
    from os import utime

    from alphalattice.capabilities.domain_contracts import source_identity
    from alphalattice.control.product_host.composition import decision_advancement

    monkeypatch.setattr(
        decision_advancement, "source_rule_closure_hash", lambda **_: identity("ADVANCEMENT")
    )
    for getter in ("scoring_identity", "calibration_identity", "decision_identity"):
        monkeypatch.setattr(decision_advancement, getter, lambda role=getter: identity(role))
    implementation = decision_advancement.DecisionAdvancementApplication.implementation
    before = implementation(None)
    versions = []
    trust = source_identity.FileDigestTrust
    read_version = trust.version

    def counted(path):
        versions.append(path)
        return read_version(path)

    monkeypatch.setattr(trust, "version", staticmethod(counted))
    stamp = model.stat()
    original = model.read_text(encoding="utf-8")

    def replace_source(contents):
        staged = model.with_suffix(".next")
        staged.write_text(contents, encoding="utf-8", newline="\n")
        utime(staged, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        staged.replace(model)

    with source_identity.source_read_admission(lambda: None):  # one process reads one identity
        assert implementation(None) == before
        with source_identity.source_role_acquisition(fresh=True):
            assert implementation(None) == before
            assert implementation(None) == before
        assert versions.count(model) == 0  # each call, each acquisition: the process's read
        with source_identity.source_role_acquisition():
            assert identity("COLD_FIRST") != identity("COLD_SECOND")
        assert versions.count(model) == 1  # both roles use the scope's proved observation
        replace_source(original.replace("SHIFT = 1", "SHIFT = 2"))
        with source_identity.source_role_acquisition(fresh=True):
            assert implementation(None) == before  # this process runs the code it imported
        with source_identity.observe_source_closures(lambda _closure: None):
            assert implementation(None) != before  # a process started after the edit
        replace_source(original)
        with source_identity.observe_source_closures(lambda _closure: None):
            assert implementation(None) == before


@pytest.mark.proves("domain_contracts.source_identity_survives_relocation")
@pytest.mark.parametrize("numerical", [False, True], ids=["external", "numerical"])
def test_a_rule_closure_carries_the_semantic_binding_of_an_import(
    tmp_path: Path, numerical: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Requirement (LAWS.md ID3): both closure forms preserve resolved source identity on a move."""
    from alphalattice.capabilities.domain_contracts.source_identity import (
        number_deciding_closure,
        number_deciding_rule,
        source_rule_closure_hash,
    )

    _settled_clock(monkeypatch)
    entry = "src/alphalattice/control/host/entry.py"
    entry_module = "alphalattice.control.host.entry"
    binding = "alphalattice.kernel.storage"
    layouts = (
        (binding, binding),
        ("alphalattice.foundation.moved_storage", binding),
        ("alphalattice.foundation.other_storage", "alphalattice.foundation.other_storage"),
    )
    values = []
    for index, (package, semantic_name) in enumerate(layouts):
        root = tmp_path / ("numerical" if numerical else "external") / str(index)
        paths = {
            entry: "from .bridge import value\n",
            "src/alphalattice/control/host/bridge.py": (
                f"from {package} import reader\nvalue = reader.load()\n"
            ),
            "src/" + package.replace(".", "/") + "/reader.py": "def load():\n    return 7\n",
            "config/identity-roles.json": json.dumps(
                {
                    "number_deciding_packages": ["host", "storage"] if numerical else ["host"],
                    "platform_segments": [],
                    "module_bindings": {semantic_name: package},
                }
            ),
        }
        for name, text in paths.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        bound_entry = "src/" + semantic_name.replace(".", "/") + "/reader.py"
        form_one = tuple(
            number_deciding_closure(entries, root=root, rule=number_deciding_rule(root))
            for entries in ((entry_module,), (entry_module, semantic_name + ".reader"))
        )
        form_two = tuple(
            source_rule_closure_hash(
                root=root, tracked_paths=entries, semantic_owner="host", numerical_role="EXAMPLE"
            )
            for entries in ((entry,), (entry, bound_entry))
        )
        values.append((*form_one, *form_two))
    before, moved, different = values
    assert (binding + ".reader" in before[0]) is numerical
    assert before == moved
    assert before[0] != different[0]
    assert before[1] != different[1]
    assert before[2] != different[2]


_CACHED_TREE = {
    "investment/__init__.py": "",
    "investment/desk/__init__.py": "",
    "investment/desk/model.py": (
        "from alphalattice.investment.desk.helper import scale\n\n\ndef fit():\n"
        "    return scale() + 1\n"
    ),
    "investment/desk/helper.py": "def scale():\n    return 2\n",
}


def _resealed(entry: Path, old: str, new: str) -> None:
    """The entry rewritten and named after its new bytes, as a writer that sealed it would."""
    from alphalattice.kernel.identity import FileDigestTrust, blake3_hex

    text = entry.read_text(encoding="utf-8").replace(old, new, 1)
    entry.unlink()
    partial = entry.with_name("rewritten")
    partial.write_text(text, encoding="utf-8")
    own = blake3_hex(FileDigestTrust.fresh_digest(partial))
    partial.replace(entry.with_name(f"{entry.name.rsplit('.', 2)[0]}.{own}.json"))


def _altered(entry: Path) -> None:
    """The entry's template changed in place, its name kept: still a form the walk reads."""
    text = entry.read_text(encoding="utf-8")
    entry.write_text(text.replace('"template": ["', '"template": ["x', 1), encoding="utf-8")


_DAMAGED = {  # the file's own digest no longer matches its name
    "corrupt entry": lambda entry: entry.write_bytes(b"not json"),
    "partial entry": lambda entry: entry.write_bytes(
        entry.read_bytes()[: entry.stat().st_size // 2]
    ),
    "altered form": _altered,
    # resealed: its digest matches, its key or its form does not
    "another key": lambda entry: _resealed(entry, '"package": "', '"package": "other.'),
    "damaged form, key kept": lambda entry: _resealed(
        entry, '"imports": [', '"imports": [["bogus"], '
    ),
}
_RESEALED = ("another key", "damaged form, key kept")
CACHE_CASES = (
    "miss",
    "hit",
    *_DAMAGED,
    "changed between reads",
    "changed canonicaliser",
    "changed bytes",
    "settled source stamp",
    "recent source stamp",
)


@pytest.mark.proves("domain_contracts.source_identity_cache_keyed_by_what_decides")
@pytest.mark.parametrize(
    "case", CACHE_CASES, ids=[case.replace(",", "").replace(" ", "-") for case in CACHE_CASES]
)
def test_a_cached_canonical_form_hashes_as_the_parsed_one_and_a_bad_entry_is_parsed_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """requirement (LAWS.md ID1): a cached canonical form gives a cold parse's digests, any entry
    it cannot prove from the one read it decodes is parsed again, and no older file is removed."""

    from alphalattice.capabilities.domain_contracts import source_identity
    from alphalattice.capabilities.domain_contracts.source_identity import (
        NumberDecidingRule,
        canonical_closure,
    )
    from alphalattice.kernel.config import CACHE_ROOT_ENV
    from alphalattice.kernel.identity import file_facts

    tree = tmp_path / "tree"
    for relative, text in _CACHED_TREE.items():
        path = tree / "src" / "alphalattice" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    entry, rule = (
        ("alphalattice.investment.desk.model",),
        NumberDecidingRule(frozenset({"desk"}), frozenset()),
    )
    if case == "recent source stamp":
        helper = tree / "src" / "alphalattice" / "investment" / "desk" / "helper.py"
        stamp = source_identity.FileDigestTrust.stamp(helper)
        now = max(stamp[-2:]) + 1
        monkeypatch.setattr(source_identity, "wall_time_ns", lambda: now)
        monkeypatch.setenv(CACHE_ROOT_ENV, str(tmp_path / "stamp-cache"))
        with source_identity.source_syntax_proofs():
            original = source_identity.source_syntax_digest(helper)
            assert source_identity.source_syntax_digest(helper) == original
            before = canonical_closure(entry, root=tree, rule=rule)
            closure = source_identity._ClosureInputs(source_identity.open_source_role_acquisition())
            assert closure.is_file(helper)
            closure.canonical(helper, "alphalattice.investment.desk")
            helper.write_text("def scale():\n    return 300\n", encoding="utf-8")
            with pytest.raises(ValueError, match=r"source_identity_unsettled:.*helper\.py"):
                source_identity.source_syntax_digest(helper)
            with pytest.raises(ValueError, match=r"source_identity_unsettled:.*helper\.py"):
                canonical_closure(entry, root=tree, rule=rule)
            with pytest.raises(ValueError, match=r"source_identity_unsettled:.*helper\.py"):
                closure.canonical(helper, "alphalattice.investment.desk")
        assert source_identity.source_syntax_digest(helper) != original
        assert canonical_closure(entry, root=tree, rule=rule) != before
        return
    if case == "settled source stamp":
        _settled_clock(monkeypatch)
        monkeypatch.setenv(CACHE_ROOT_ENV, str(tmp_path / "stamp-cache"))
        sources = tree / "src" / "alphalattice"
        helper = sources / "investment" / "desk" / "helper.py"
        trust = source_identity.FileDigestTrust
        original_read = Path.read_bytes
        original_stamp = trust.stamp
        original_version = trust.version
        reads: list[Path] = []
        observed: list[Path] = []

        def counted(path: Path) -> bytes:
            if path.is_relative_to(sources):
                reads.append(path)
            return original_read(path)

        def bracketed(path: Path, *, handle=None):
            if handle is not None and path.is_relative_to(sources):
                reads.append(path)
            return original_stamp(path, handle=handle)

        def observe(path: Path):
            observed.append(path)
            return original_version(path)

        monkeypatch.setattr(Path, "read_bytes", counted)
        monkeypatch.setattr(trust, "stamp", staticmethod(bracketed))
        monkeypatch.setattr(trust, "version", staticmethod(observe))

        def identities() -> tuple[str, dict[str, str]]:
            return source_identity.source_syntax_digest(helper), canonical_closure(
                entry, root=tree, rule=rule
            )

        original = identities()
        assert helper in reads
        warm_bytes = original_read(helper)
        reads.clear()
        observed.clear()
        with source_identity.source_syntax_proofs() as proofs:
            assert identities() == original
            assert identities() == original
            assert reads == []
            closure = source_identity._ClosureInputs(source_identity.open_source_role_acquisition())
            assert closure.is_file(helper)
            closure.canonical(helper, "alphalattice.investment.desk")
            closure.canonical(helper, "alphalattice.investment.desk.other")
            assert closure.stable()
            assert observed.count(helper) == 1
            helper.write_text("def scale():\n    return 3\n", encoding="utf-8")
            with pytest.raises(ValueError, match=r"source_identity_unsettled:.*helper\.py"):
                source_identity._parsed(helper, "alphalattice.investment.desk.cold")
        warm_key = (source_identity.identity_blake3(warm_bytes).digest(), "", ())
        assert proofs[warm_key][1][0] == original[0]
        reads.clear()
        changed = identities()
        assert all(before != after for before, after in zip(original, changed, strict=True))
        assert reads and set(reads) == {helper}
        reads.clear()
        monkeypatch.setenv("ALPHALATTICE_FILE_TRUST", "0")
        assert identities() == changed
        assert helper in reads
        return

    # each call keys its process memo anew, as a new process would, unique to this run
    keyed: Counter[bytes] = Counter()
    monkeypatch.setattr(
        source_identity, "change_xxh3_128_hex", lambda data: keyed.update([data]) or uuid4().hex
    )
    parses: list[bytes] = []  # each parse's source, so each source's parses are counted
    parse = ast.parse
    monkeypatch.setattr(
        ast,
        "parse",
        lambda source, *args, **kwargs: parses.append(source) or parse(source, *args, **kwargs),
    )
    syntax = 0  # each request parses every source's syntax once, its process memo empty
    listed: list[Path] = []  # each listing of the cache's folder
    scan = os.scandir

    def listing(path: object) -> object:
        if isinstance(path, Path):  # a folder's removal lists it by a number or a string
            listed.append(path)
        return scan(path)

    monkeypatch.setattr(os, "scandir", listing)

    def digests(cache: Path) -> tuple[dict[str, str], int]:
        monkeypatch.setenv(CACHE_ROOT_ENV, str(cache))
        parses.clear()
        source_identity._PARSED.clear()
        source_identity._LISTED.clear()
        keyed.clear()
        listed.clear()
        # one request parses the closure, then reads its canonical form: each source keyed once
        source_identity.number_deciding_closure(entry, root=tree, rule=rule)
        digests = canonical_closure(entry, root=tree, rule=rule), len(parses) - syntax
        assert set(keyed.values()) <= {1}
        assert [path.parent.parent for path in listed] == [cache], "its folder is listed once"
        if case != "changed between reads":  # what the process kept itself is found again
            assert canonical_closure(entry, root=tree, rule=rule) == digests[0]
            assert (len(parses) - syntax, len(listed)) == (digests[1], 1)
        return digests

    cold, _ = digests(tmp_path / "cold")
    per_source = Counter(parses)  # cold, a source parses its one bound key and its canonical form
    assert per_source and set(per_source.values()) == {2}
    syntax = modules = len(per_source)
    (folder,) = (tmp_path / "cold" / "source-identity").iterdir()  # <cache tag>-<canonicaliser>
    assert folder.name.startswith(f"{sys.implementation.cache_tag}-")
    cache = tmp_path / "cache"
    folder = cache / "source-identity" / folder.name
    older = folder.with_name(f"{sys.implementation.cache_tag}-{'0' * 64}")
    expected, parsed, left = cold, modules, set()
    if case == "changed canonicaliser":
        older.mkdir(parents=True)
        (older / f"{'1' * 64}-alphalattice.{'2' * 64}.json").write_text("{}", encoding="utf-8")
        (older / "notes.txt").write_text("not the cache's", encoding="utf-8")
        left = {kept.name for kept in older.iterdir()}
    elif case != "miss":
        digests(cache)
    for kept in folder.glob("*.json") if case in _DAMAGED else ():
        _DAMAGED[case](kept)
    hashed = file_facts.whole_digest
    if case == "changed between reads":

        def changing(handle: Any, kept: list[bytes] | None = None) -> str:
            digest = hashed(handle, kept)
            _altered(Path(handle.name))  # after its one read, before any decode
            return digest

        monkeypatch.setattr(file_facts, "whole_digest", changing)
    if case in ("hit", "changed between reads"):
        parsed = 0  # the bytes decoded are the bytes proved, so the form is the one written
    if case == "changed bytes":
        helper = tree / "src" / "alphalattice" / "investment" / "desk" / "helper.py"
        helper.write_text("def scale():\n    return 3\n", encoding="utf-8")
        expected, parsed = digests(tmp_path / "cold-changed")[0], 1
        assert expected != cold
    assert digests(cache) == (expected, parsed)
    if case == "changed between reads":  # each entry, changed in place, is now a miss
        monkeypatch.setattr(file_facts, "whole_digest", hashed)
        assert digests(cache) == (expected, modules)
    assert digests(cache) == (expected, 0)  # every entry now reads back
    assert {kept.name for kept in older.iterdir()} == left if older.exists() else not left
    stale = modules if case in _RESEALED else 0  # a resealed entry stays beside the new one
    assert len(list(folder.glob("*.json"))) == modules + stale + (case == "changed bytes")


def test_a_span_moves_no_identity_and_any_other_form_reads_as_written() -> None:
    """A span moves no identity and any other form reads as written."""

    from alphalattice.capabilities.domain_contracts.source_identity import (
        source_bytes_syntax_digest as digest,
    )

    plain = (
        "import numpy as np\n\n\n"
        "def fit(x):\n    total = np.sum(x)\n    return total * 2\n\n\n"
        "class Model:\n    def score(self):\n        return 1\n"
    )
    measured = (
        "import numpy as np\n"
        "from alphalattice.capabilities.domain_contracts.spans import span, spanned\n\n\n"
        "def fit(x):\n"
        '    with span("compute", detail="sum"):\n        total = np.sum(x)\n'
        '    with span("score"):\n        return total * 2\n\n\n'
        'class Model:\n    @spanned("predict", None)\n    def score(self):\n        return 1\n'
    )
    assert digest(measured.encode()) == digest(plain.encode())
    for written in (
        measured.replace("import span, spanned", "import span as timed, spanned").replace(
            'with span("score")', 'with timed("score")'
        ),
        measured.replace('span("score")', "span(stage)"),
        measured + "\nspan = None\n",
    ):
        assert digest(written.encode()) != digest(plain.encode())


def test_every_span_in_the_source_is_literal_and_names_a_category_its_ledger_counts() -> None:
    """requirement (A4): every span in the product names a category the ledger counts under a
    class, with literal arguments, so it lands in its ledger class and reads as its body in every
    identity that holds its module."""

    from alphalattice.capabilities.domain_contracts.source_identity import SPAN_MODULE
    from alphalattice.capabilities.domain_contracts.spans import SPAN_CLASSES

    found: list[str] = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if SPAN_MODULE not in text:
            continue
        tree = ast.parse(text)
        names = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == SPAN_MODULE
            for alias in node.names
            if alias.name in {"span", "spanned"} and alias.asname is None
        }
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in names
            ):
                continue
            where = f"{path.relative_to(ROOT).as_posix()}:{node.lineno}"
            arguments = [*node.args, *(keyword.value for keyword in node.keywords)]
            assert all(
                isinstance(value, ast.Constant)
                and (value.value is None or isinstance(value.value, str))
                for value in arguments
            ), f"{where}: a span's arguments are literal text"
            assert node.args and node.args[0].value in SPAN_CLASSES, (  # type: ignore[attr-defined]
                f"{where}: unknown span category"
            )
            found.append(where)
    assert found


def test_an_area_reaching_a_role_outside_its_row_is_named_with_its_import() -> None:
    """requirement (GB, LAWS.md ID8): the reach table only shrinks, and a growth names the
    import that caused it."""

    import identity_readout

    recorded = {"a.b": ["role.one"], "a.c": ["role.one"]}
    areas = {"a.b": {"role.one", "role.two"}, "a.c": {"role.one"}}
    edges = {
        ("a.b", "role.one"): "a.b.m is an entry of the role",
        ("a.b", "role.two"): "a.d imports a.b.m",
        ("a.c", "role.one"): "a.b.m imports a.c.n",
    }
    assert identity_readout.reach_growth(areas, edges, recorded) == [
        "a.b now reaches role.two: a.d imports a.b.m"
    ]
    assert identity_readout.reach_growth({"a.c": {"role.one"}}, edges, recorded) == []


def test_the_recorded_reach_names_real_areas_and_roles() -> None:
    """requirement (GB): each row is a package of the tree, each role one the readout computes."""

    root = Path(__file__).resolve().parents[2]
    table = json.loads((root / "config/registries/identity-reach.json").read_text(encoding="utf-8"))
    roles = {
        str(entry["role"])
        for entry in json.loads((root / "config/identity-roles.json").read_text(encoding="utf-8"))[
            "roles"
        ]
    }
    assert table["areas"]
    for area, area_roles in table["areas"].items():
        assert (root / "src" / Path(*area.split("."))).is_dir(), area
        assert set(area_roles) <= roles, area


_ENVIRONMENT_READERS = {
    # The one helper (LAWS.md ID6).
    "src/alphalattice/capabilities/domain_contracts/environment.py": "the helper",
    # Rebuild keys of caches whose content the environment decides, and packs it gates.
    "src/alphalattice/capabilities/knowledge/model_store.py": "a stored model's rebuild key",
    "src/alphalattice/capabilities/knowledge/catalog.py": (
        "a knowledge pack's installed distributions"
    ),
    "src/alphalattice/capabilities/alpha_modeling/runtime/lightgbm_threads.py": (
        "the LightGBM thread canary is sealed per installed version (PA3)"
    ),
    "src/alphalattice/foundation/market_data_ops/sources/providers.py": (
        "the library that fetched the observations, recorded with them"
    ),
    "src/alphalattice/evidence/alternative_evidence/runtime/execution.py": (
        "the machine a Task ran on, recorded beside its reuse"
    ),
    "src/alphalattice/interface/local_application/example_pack.py": (
        "the installed release, set against the one the example was recorded on"
    ),
}
"""Every module that reads the interpreter, the platform or an installed version, and why.

The environment is provenance (LAWS.md ID6): the helper reads it and a result records it
beside itself. A module outside this table that reads it is refused by name; one that stops
reading it leaves the table in the same change (sets, not counts)."""


def _environment_readers(source: Path) -> set[str]:
    found: set[str] = set()
    platform_calls = {"python_version", "platform", "python_implementation", "python_version_tuple"}
    for path in sorted(source.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        version_names = {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "importlib.metadata"
            for alias in node.names
            if alias.name == "version"
        }
        for node in ast.walk(tree):
            reads = False
            if isinstance(node, ast.Attribute):
                text = ast.unparse(node)
                reads = (
                    node.attr == "__version__"
                    or text in {"sys.version", "sys.version_info"}
                    or (text.startswith("platform.") and node.attr in platform_calls)
                    or text.endswith("metadata.version")
                )
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                reads = node.func.id in version_names
            if reads:
                found.add(path.relative_to(ROOT).as_posix())
                break
    return found


def test_u0_records_an_opened_reads_numbers_and_names_the_sections_that_moved() -> None:
    """regression: U0 compared each read's verdict, so a result whose `rank_ic` moved from
    0.01 to 0.9 read OPENS both times; an opened read records its numbers by section, what the
    clock decides left out, and the comparison names each section that moved."""

    from scripts.u0_probe import moved_numbers, numbers

    def answer(rank_ic: float, seconds: float) -> bytes:
        data = {
            "status": "SUCCEEDED",
            "result": {"rank_ic": rank_ic, "reused": True},
            "elapsed_seconds": seconds,
            "timing": {"wall": seconds},
        }
        return json.dumps({"data": data}).encode("utf-8")

    before = numbers(200, answer(0.01, 1.0))
    assert list(before) == ["result.rank_ic"]
    assert moved_numbers(before, numbers(200, answer(0.01, 9.0))) == []
    assert moved_numbers(before, numbers(200, answer(0.9, 1.0))) == ["result.rank_ic"]
    assert numbers(409, answer(0.01, 1.0)) == {}
    assert moved_numbers(None, before) is None


def test_the_environment_is_read_by_one_helper_and_the_named_keys() -> None:
    """The environment is read by one helper and the named keys."""

    assert _environment_readers(ROOT / "src" / "alphalattice") == set(_ENVIRONMENT_READERS)


@pytest.mark.proves("domain_contracts.schema_hash_ignores_prose_and_binds_structure")
def test_a_schema_hash_binds_the_structure_and_never_the_prose() -> None:
    """requirement (SH, LAWS.md SC3, V98): a schema's words -- a model's docstring, a
    field's description, an enum's docstring, a title, examples -- move no schema hash; a type,
    a constraint, a default or a required field does. A property named like prose keeps its name."""

    from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

    from alphalattice.capabilities.domain_contracts.identity import canonical_hash, schema_structure

    def contract(*, words: bool, bound: int = 3, default: str = "A", required: bool = True):
        class Colour(StrEnum):
            """Words about the colours."""

            RED = "RED"

        if not words:
            Colour.__doc__ = "Other words."

        class Part(BaseModel):
            model_config = ConfigDict(title="A part" if words else "Another")
            title: str = Field(description="a filing's own title", examples=["10-K"])

        class Whole(BaseModel):
            colour: Colour = Field(description="the colour" if words else "its hue")
            parts: list[Part] = Field(max_length=bound)
            mode: str = default
            note: str | None = None if not required else Field(...)

        Whole.__doc__ = "One." if words else "Two, and longer."
        Whole.model_rebuild(force=True)
        return Whole

    base = schema_structure(contract(words=True))
    # The words differ in the schema a reader sees, and in no structure.
    assert contract(words=False).model_json_schema() != contract(words=True).model_json_schema()
    assert schema_structure(contract(words=False)) == base
    assert "title" in base["$defs"]["Part"]["properties"]  # a property, not a keyword
    assert "description" not in json.dumps(base) and '"examples"' not in json.dumps(base)
    for changed in (
        contract(words=True, bound=4),
        contract(words=True, default="B"),
        contract(words=True, required=False),
    ):
        assert canonical_hash(schema_structure(changed)) != canonical_hash(base)
    whole = contract(words=True)
    assert schema_structure(whole.model_json_schema()) == base
    assert schema_structure(TypeAdapter(whole)) == base

    schema = {
        "title": "Original words",
        "type": "object",
        "properties": {"exposure": {"type": "number", "default": 1.0}},
    }
    same = "blake3:0ec3e68bc13c78ea0f15224c610d0dca2f85ecc17994aa6fac186cf9dabd8c64"
    golden = [
        (schema_structure(schema), same),
        (schema_structure(schema), same),
        (schema_structure({**schema, "title": "Other words"}), same),
        (
            schema_structure(
                {
                    **schema,
                    "properties": {"exposure": {"type": "number", "default": 2.0}},
                }
            ),
            "blake3:8a653ee96783d88ca5b143112b30a5c15cdb194562a8ad1cbf32f211b1f0fbad",
        ),
        (
            {"fees": [float("nan"), -0.0]},
            "blake3:93c1bea9c9fef87315b8341c258a5f9a092b03485bd572613142f265c107bfcc",
        ),
    ]
    for value, expected in golden:
        assert canonical_hash(value) == expected


@pytest.mark.proves("identity.recorded_json_wires_are_stable")
def test_kernel_encoding_retains_recorded_json_digests() -> None:
    """Previously recorded JSON values keep their digests through the kernel owner."""
    from alphalattice.capabilities.domain_contracts.domain.errors import DomainValidationError
    from alphalattice.capabilities.domain_contracts.domain.serialization import normalize_json
    from alphalattice.capabilities.validation.contracts import holdout_sessions_hash
    from alphalattice.kernel.identity import (
        blake3_digest,
        canonical_hash,
        canonical_json,
        cro_review_register_hash,
        provider_adjusted_close_wire_hash,
        sec_campaign_line_hash,
    )

    unicode_name = "\u682a"
    document = {"kind": "Manifest", "name": unicode_name, "n": -0.0}
    utf8 = {"kind": "retained", "reason": unicode_name, "at": date(2026, 1, 2)}
    publication = [{"listing_id": unicode_name, "provider": "sample", "date": "2026-01-02"}]
    rebase = {"listing_id": unicode_name, "observed_at": datetime(2026, 1, 2, tzinfo=UTC)}
    campaign = {"kind": "OBSERVATION", "previous": "prior", "name": unicode_name}
    cases = (
        ("metadata", canonical_hash({"label": unicode_name, "unit": "USD"}),
         "2d3c5d502832b41e32a643c296eb2c2bb3f4ddb4b0ca4c15f5ba296bc409f5f5"),
        ("market publication", canonical_hash(publication),
         "598b98a5f0e23b787239ab654dd8fe28ef3a9d97e7a7242c3b818511b7ce66e9"),
        ("rebase receipt", canonical_hash(rebase),
         "4d601beee6c6f69d629e77594ceef586bfe9b21b00bb9e7ca5e96547067a0960"),
        ("escaped file seal", canonical_hash(document),
         "4b3ab6456c61c99e85ac02bd9e333b8f9a49840454480172d794f93e759d72af"),
        ("UTF-8 file seal", blake3_digest(canonical_json(document, ensure_ascii=False).encode()),
         "d863f626622fc5dc39dbb2320419c6885d91a2f0c64e47e55babd6723f5cd06d"),
        ("UTF-8 identity", canonical_hash(utf8, ensure_ascii=False),
         "7781d516ef88e9d52ed7a9c86e67b13f02c7dfcc364009ac6827357fb1e4b202"),
        ("CRO register", cro_review_register_hash({"entry": unicode_name, "ok": True}),
         "0442a38df730c01f608429d52ea745df428281487bcbc1f91d18507a54f7d543"),
        ("SEC chain", sec_campaign_line_hash("prior", campaign),
         "6b43683cd445970b3971fcb1681ab85b509df59fdf802ede8f31f34a0806f391"),
    )  # fmt: skip
    for name, actual, recorded in cases:
        assert actual == f"blake3:{recorded}", name

    sessions = (date(2026, 1, 2), date(2026, 1, 5))
    strict_wires = (
        ({"sessions": sessions}, '{"sessions":["2026-01-02","2026-01-05"]}'),
        (
            {
                "host": "e\u0301-node",
                "owner_token": "owner",
                "pid": 42,
                "process_started_at": datetime(2026, 1, 2, tzinfo=UTC),
            },
            '{"host":"é-node","owner_token":"owner","pid":42,'
            '"process_started_at":"2026-01-02T00:00:00.000000Z"}',
        ),
        (
            {"confidence": -0.0, "findings": ("e\u0301", unicode_name)},
            '{"confidence":0.0,"findings":["é","株"]}',
        ),
        (
            {"decision": "KEEP", "major_negatives": ["e\u0301"]},
            '{"decision":"KEEP","major_negatives":["é"]}',
        ),
        (["e\u0301", -0.0], '["é",0.0]'),
    )
    for value, recorded in strict_wires:
        assert canonical_json(normalize_json(value), ensure_ascii=False).encode("utf-8") == (
            recorded.encode("utf-8")
        )
    assert holdout_sessions_hash(sessions) == (
        "blake3:d174ce1f953f46ef2f6129ca28d25625be1fb830adb9922e89806a26fa65c07a"
    )
    for bad, code in (
        ({"e\u0301": 0, "é": 1}, "json.key_collision"),
        ({"bad": float("nan")}, "json.non_finite"),
        ({"at": datetime(2026, 1, 2)}, "json.naive_time"),
    ):
        with pytest.raises(DomainValidationError) as refusal:
            normalize_json(bad)
        assert refusal.value.failure.code == code

    for value, recorded in (
        (1e-7, "82cad03c2ef2be4fe03d80e17a807ea7dca172d7e6d088eb648f0f1a5cf804fb"),
        (float("inf"), "ce05d9e42ca416eb4bdd92d4379142368c0230cddf156a2b0efd330f67f02826"),
    ):
        points = [
            SimpleNamespace(
                listing_id=unicode_name,
                provider='p"q',
                session_date=date(2026, 1, day),
                adjusted_close=close,
            )
            for day, close in ((5, value), (2, -0.0))
        ]
        assert provider_adjusted_close_wire_hash(points) == f"blake3:{recorded}"


# Raw schemas below are display-only; hashes use the kernel schema_structure (SH).
_SCHEMA_DISPLAYS = frozenset(
    {
        *(
            ("src/alphalattice/interface/local_application/goals.py", m)
            for m in ("GoalDeclaration", "GoalEnding", "GoalReferenceRequest", "GoalStatement")
        ),
        (  # a refused goal says which of its fields to correct
            "src/alphalattice/control/product_host/composition/portfolio_operations_dispatch.py",
            "document",
        ),
        (
            "src/alphalattice/control/product_host/composition/portfolio_operations_settings.py",
            "full_request_document",
        ),
        (
            "src/alphalattice/control/product_host/data_preparation/research_strategy.py",
            "FrozenPortfolioPreparationRequest",
        ),
        (
            "src/alphalattice/evidence/alternative_evidence/runtime/task_adapter.py",
            "AlternativeEvidenceAnalystAnswer",
        ),
        ("src/alphalattice/foundation/feature_engine/catalog/research.py", "ResearchFeatureChange"),
        ("src/alphalattice/interface/local_application/answers.py", "model"),
        ("src/alphalattice/interface/local_application/cli.py", "AlphaDevelopmentSection"),
        ("src/alphalattice/interface/local_application/cli.py", "AlphaLifecycleSection"),
        ("src/alphalattice/interface/local_application/cli.py", "FactorSection"),
        ("src/alphalattice/interface/local_application/cli.py", "PortfolioExperimentSpec"),
        ("src/alphalattice/interface/local_application/cli.py", "full_request_document"),
        ("src/alphalattice/interface/local_application/cli.py", "RiskSection"),
        ("src/alphalattice/interface/local_application/cli.py", "answer"),
        # The command table is written from these two; it is read by the command line alone.
        ("src/alphalattice/interface/local_application/operations.py", "full_request_document"),
        ("src/alphalattice/interface/local_application/operations.py", "shape"),
        ("src/alphalattice/interface/local_application/portfolio_research.py", "_request_document"),
        # What a tool says its answer holds, shown to the app that lists it.
        ("src/alphalattice/interface/local_application/tool_forms.py", "model"),
        ("src/alphalattice/capabilities/domain_contracts/identity.py", "cast"),
        ("src/alphalattice/capabilities/domain_contracts/identity.py", "schema"),
        (
            "src/alphalattice/oversight/chief_risk_officer/decision/book_evidence.py",
            "PortfolioReviewAnswer",
        ),
        # The interface inventory displays the plugin contract schemas and has no identity readers.
        ("src/devtools/architecture/interface_registry.py", "TypeAdapter"),
        ("src/devtools/architecture/interface_registry.py", "contract"),
        # The compatibility manifest displays typed contracts; neither schema feeds a hash.
        ("src/devtools/architecture/operation_registry.py", "PortfolioResearchRequestDocument"),
        ("src/devtools/architecture/operation_registry.py", "model"),
    }
)


def test_every_hashed_schema_goes_through_the_kernel() -> None:
    """Pin raw schemas to displays; hashed schemas use kernel schema_structure (SH/SC3)."""

    found: set[tuple[str, str]] = set()
    for base in ("src", "scripts"):
        for path in sorted((ROOT / base).rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            if "json_schema(" not in text:
                continue
            for node in ast.walk(ast.parse(text)):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"model_json_schema", "json_schema"}
                ):
                    receiver = node.func.value
                    while isinstance(receiver, ast.Call):
                        receiver = receiver.func
                    name = (
                        receiver.attr
                        if isinstance(receiver, ast.Attribute)
                        else getattr(receiver, "id", type(receiver).__name__)
                    )
                    found.add((path.relative_to(ROOT).as_posix(), name))
    assert found == _SCHEMA_DISPLAYS


def test_preparation_identity_tracks_the_data_rule_and_not_grant_mechanics(tmp_path, monkeypatch):
    """Grant mechanics leave preparation identity unchanged; data decision logic rotates it."""
    from alphalattice.control.product_host.data_preparation import application

    tree = ast.parse(Path(application.__file__).read_text(encoding="utf-8"))
    function = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_implementation"
    )
    paths = next(
        ast.literal_eval(k.value)
        for n in ast.walk(function)
        if isinstance(n, ast.Call)
        for k in n.keywords
        if k.arg == "tracked_paths"
    )
    (tmp_path / "config").mkdir()
    (tmp_path / "config/identity-roles.json").write_bytes(
        (ROOT / "config/identity-roles.json").read_bytes()
    )
    bindings = number_deciding_rule(ROOT)  # a stable path's file sits where its binding puts it
    for relative in paths:
        module = relative.removeprefix("src/").removesuffix(".py").replace("/", ".")
        file = tmp_path / "src" / (current_module_name(module, bindings).replace(".", "/") + ".py")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("VALUE = 1\n", encoding="utf-8")
    grant = tmp_path / "src/alphalattice/control/data_platform/delegation.py"
    grant.write_text("GRANT = 1\n", encoding="utf-8")
    monkeypatch.setattr(application, "resolve_playpen_root", lambda _: tmp_path)
    _settled_clock(monkeypatch)

    def started() -> str:  # a process started now; this one holds what it first read
        with observe_source_closures(lambda _closure: None):
            return str(application._implementation())

    before = application._implementation()
    grant.write_text("GRANT = 2\n", encoding="utf-8")
    assert application._implementation() == before == started()
    rule = tmp_path / "src/alphalattice/control/data_platform/data_decision_rule.py"
    rule.write_text("VALUE = 2\n", encoding="utf-8")
    assert application._implementation() == before != started()


@pytest.mark.proves("domain_contracts.source_identity_reads_alike_on_every_python")
def test_a_module_reads_the_same_syntax_on_every_supported_python() -> None:
    """A module's identity text is the one Python 3.12 wrote, so moving the interpreter moves no
    identity: newer interpreters' empty fields stay written, and a type parameter's absent default
    (PEP 696) writes nothing."""
    from alphalattice.capabilities.domain_contracts import source_identity

    text = "def f[T](x: T) -> T:\n    return x\n"
    assert source_identity._dumped(ast.parse(text)) == (
        "Module(body=[FunctionDef(name='f', args=arguments(posonlyargs=[], args=[arg(arg='x', "
        "annotation=Name(id='T', ctx=Load()))], kwonlyargs=[], kw_defaults=[], defaults=[]), "
        "body=[Return(value=Name(id='x', ctx=Load()))], decorator_list=[], "
        "returns=Name(id='T', ctx=Load()), type_params=[TypeVar(name='T')])], type_ignores=[])"
    )
    template = source_identity._canonical_tree(ast.parse(text), ("module", "alphalattice")).template
    assert template == (
        "Module([FunctionDef('f',arguments([],[arg('x',Name('T',Load),None,),],None,[],[],None,[],),"
        "[Return(Name('x',Load),),],[],Name('T',Load),None,[TypeVar('T',None,),],),],[],)",
    )
