"""`strategy reproduce`: a kept verdict worked out once more, and whether it comes out the same.

The Task runs the judged bytes again as their scorecard says they were read: on the try's own
span, at the moment its first start read its days, by the judge that judges a file. It enters no
try and writes nothing to the record, so no count and no bar moves. What it came to is held
against the kept scorecard fact by fact (`scorecard_again`), and the answer is one of three:
`SAME`; `DIFFERENT`, with each fact that differs; or `CANNOT`, with what is missing. What it did
not compare it names, and it never says `SAME` of a verdict with a missing part.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Final

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.strategy_judge_task import (
    KEPT_IN,
    Declared,
    Judge,
    StrategyJudgeCommand,
    judge_of,
    sent_to_its_task,
    tables_of,
)
from alphalattice.control.product_host.composition.task_kinds import STRATEGY_REPRODUCE_TASK_KIND
from alphalattice.control.product_host.research_authoring.feature_activations import (
    feature_catalog_for,
)
from alphalattice.control.task_control.authored_file import kept
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
    TaskReplan,
    TaskSafeProjection,
)
from alphalattice.control.task_control.strategy_child import MACHINES
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.carried_record import begun_elsewhere
from alphalattice.foundation.data_layer.history_file_results import (
    StandingResult,
    TryResult,
    file_result,
    judged_earlier,
)
from alphalattice.foundation.data_layer.history_file_tries import (
    ended,
    entry_of,
    ledger,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import lived_days
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import is_dated
from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import versions_of
from alphalattice.investment.portfolio_strategy_lab.reporting.scorecard_again import held_against
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    on_todays_members,
)

if TYPE_CHECKING:
    from pathlib import Path

    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog

SAME: Final = "SAME"
DIFFERENT: Final = "DIFFERENT"
CANNOT: Final = "CANNOT"
_VERSIONS: Final = {"definitions": "the factors' definitions", "code": "the factors' formulas"}
"""What a run's factors were made by, as its scorecard names it."""
_UNREADABLE: Final = (ValueError, LookupError, OSError)
"""What reading a kept document may raise where it is missing or not whole."""


class _Missing(Exception):
    """A part the verdict cannot be worked out without, by the `code` that names it."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        """Name it, and say more where its owner did."""
        super().__init__(code)
        self.code, self.detail = code, detail


class StrategyReproduceCommand(StrategyJudgeCommand):
    """Work one kept verdict out again on a Task worker."""

    command_kind = task_kind = STRATEGY_REPRODUCE_TASK_KIND
    replans = (TaskReplan(task_kind=STRATEGY_REPRODUCE_TASK_KIND, admitting="STRATEGY_REPRODUCE"),)
    declared = Declared(
        "reproduce",
        "strategy-reproduce",
        "REPRODUCE_A_VERDICT",
        lambda _: "ReproducedVerdict",
        lambda _: "Work a kept verdict out again and say whether it comes out the same.",
        "strategy_reproduce.stopped",
    )

    def send(self, trial: str) -> dict[str, Any]:
        """Send a kept verdict to be worked out again; one already at work is joined."""
        workspace = self.session.workspace
        try:
            log, held = ledger()
            ended(log, held, trial)
            standing = file_result(log, trial)
            if standing is None:
                return refused("strategy_reproduce.no_verdict")
            scorecard = kept_scorecard(workspace, standing)
            recorded_catalog(workspace, scorecard)
            kind = judge_of(scorecard).kind
            file = kept(resolve_confined(workspace, kind.checked), scorecard["file"], kind)
        except _Missing as missing:
            return {"status": CANNOT, "trial": trial} | _cannot(missing)
        except StrategyRefused as error:
            return {"status": CANNOT, "trial": trial} | _cannot(_Missing(error.code, str(error)))
        except DataError as error:
            code = public_failure(error, "strategy_reproduce.stopped")
            # Another workspace's try is not known here, whatever the machine's log has of it.
            unknown = code == "data_layer.file_try_not_ended"
            return refused("strategy_reproduce.no_verdict" if unknown else code)
        return sent_to_its_task(self.host.dispatcher, self.for_try(trial, file), trial=trial)

    def _came_to(self, payload: Mapping[str, Any], _stage: str) -> str:
        """Run the bytes again and keep what the comparison came to; a stop leaves the answers for
        the next start."""
        judge, trial, file = judge_of(payload), str(payload["trial"]), str(payload["file"])
        log, _ = ledger()
        standing = file_result(log, trial)
        assert standing is not None  # only an ended try is asked for, and it stays one
        said = {"trial": trial, "file": file, "scorecard": standing.scorecard}
        try:
            came = self._again(judge, trial, standing)
        except _Missing as missing:
            came = _cannot(missing)
        return self._publish(said | came)

    def _again(self, judge: Judge, trial: str, standing: StandingResult) -> dict[str, Any]:
        workspace, kind = self.session.workspace, judge.kind
        log, held = ledger()
        scorecard = kept_scorecard(workspace, standing)
        catalog = recorded_catalog(workspace, scorecard)
        place = f"{kind.folder}/{KEPT_IN}/{trial}-again/any"
        folder = make_confined_parents(workspace, place).parent
        moment = scorecard["read_from"]["known_us"]
        known = {"known_at": datetime.fromtimestamp(moment / 1e6, UTC).isoformat()}
        try:
            file = kept(resolve_confined(workspace, kind.checked), scorecard["file"], kind)
            entered = entry_of(log, trial)
            again = judge.judge(
                workspace,
                catalog,
                file,
                entered,
                partial(ended, log, held, trial),
                folder,
                now_us=moment,
                lived=lived_days(history.read_forward_record()),
                keep=strategy_documents.name_of,
                **tables_of(workspace, file, entered.params.get("tables", {})),
            )
        except DataError as error:
            shutil.rmtree(folder)
            code = public_failure(error, "strategy_reproduce.stopped")
            raise _Missing(code, error.failure.message) from error
        except StrategyRefused as error:
            if error.code in MACHINES:
                raise
            shutil.rmtree(folder)
            ran = {"field": "failed", "kept": None, "again": error.code, "places": 1}
            return known | {"reproduced": DIFFERENT, "differs": [ran]}
        left_out = []
        if "before_it" in scorecard:
            again |= self._before(log, trial, again, {})
            kept_part, why = scorecard["before_it"], None
            if again["before_it"] != kept_part:
                if self._lost(log, trial):
                    why = "a result judged before it is not in this workspace"
                elif "days" in again["before_it"].keys() - kept_part.keys():
                    why = "it was kept before only the days both were judged on were compared"
            if why is not None:
                again["before_it"] = kept_part
                left_out.append({"field": "before_it", "why": why})
        differs, unsaid = held_against(scorecard, again)
        words = {
            name: _word(judge, one, standing)
            for name, one in (("kept", scorecard), ("again", again))
        }
        if scorecard["judge"] != judge.version:
            words = {}
            left_out.append({"field": "word", "why": "it was given by an earlier rule"})
        elif standing.files_from_backup is None and begun_elsewhere(log, trial):
            words = {}
            why = "how many files had been tried on the computer it was judged on is not known here"
            left_out.append({"field": "word", "why": why})
        elif words["kept"] != words["again"]:
            differs.append({"field": "word", **words, "places": 1})
        shutil.rmtree(folder)
        return known | {
            "reproduced": DIFFERENT if differs else SAME,
            **({"word": words["again"]} if words else {}),
            "differs": differs,
            "not_compared": [*unsaid, *left_out],
        }

    def _lost(self, log: HostLog, trial: str) -> bool:
        """Whether a result this one was set against can no longer be read here."""
        for one in judged_earlier(log, trial):
            assert one.scorecard is not None  # it has its verdict
            try:
                strategy_documents.read(self.session.workspace, one.scorecard)
            except _UNREADABLE:
                return True
        return False

    def reproduced(self, task: TaskRecord, projection: TaskSafeProjection) -> dict[str, Any]:
        """What the Task's own state adds: what it came to, or why it stopped and that the same
        command goes on."""
        if projection.lifecycle is TaskLifecycle.SUCCEEDED:
            receipt = self.session.task_control_registry.stage_receipts(task.task_id)[-1]
            (item,) = receipt.evidence
            came = strategy_documents.read(self.session.workspace, item.content_hash)
            return {"reproduced": came}
        if projection.lifecycle is TaskLifecycle.BLOCKED and projection.latest_failure_code:
            return refused(projection.latest_failure_code)
        return {}


def kept_scorecard(workspace: Path, standing: StandingResult) -> dict[str, Any]:
    """The scorecard a verdict is worked out again from.

    Raises:
        _Missing: It is not here or not whole, names no moment, or was made on today's members of
            a list that is read on each day's own by now.
    """
    try:
        scorecard = strategy_documents.read(workspace, standing.scorecard)
    except _UNREADABLE as error:
        raise _Missing("strategy_judge.scorecard_elsewhere") from error
    if "failed" in scorecard or "known_us" not in scorecard.get("read_from", {}):
        raise _Missing("strategy_reproduce.no_moment")
    strategy = judge_of(scorecard).kind is STRATEGY
    whole = "judged_on" not in scorecard  # a list a file names is entered as it is read
    if strategy and whole and on_todays_members(scorecard) and is_dated(workspace):
        raise _Missing("strategy_reproduce.todays_members")
    return scorecard


def recorded_catalog(workspace: Path, scorecard: Mapping[str, Any]) -> FeatureCatalog:
    """The factors a scorecard was judged with, by the versions it names.

    Raises:
        _Missing: The workspace has another list of them by now and kept none of that version, or
            one this product cannot read, or another version of it works their formulas out.
    """
    read_from = scorecard["read_from"]
    try:
        catalog = feature_catalog_for(workspace, str(read_from.get("definitions")))
    except _UNREADABLE:  # an earlier product's, by a clock this one does not have
        catalog = None
    has = {} if catalog is None else versions_of(catalog)
    for name, what in _VERSIONS.items():
        if has.get(name) != read_from.get(name) or name not in read_from:
            detail = f"{what} of the version {read_from.get(name, 'it does not name')}"
            raise _Missing("strategy_reproduce.other_factors", f"Not here: {detail}.")
    assert catalog is not None  # it has both versions
    return catalog


def _word(judge: Judge, scorecard: Mapping[str, Any], standing: StandingResult) -> str:
    """The word a scorecard had among the files tried when it was judged."""
    result = judge.result(dict(scorecard), standing.scorecard)
    read = judge.read_try(
        scorecard,
        TryResult(standing.scorecard, result.lead, result.error, told=standing.told),
        files_then=standing.files_then,
        files_now=standing.files_now,
    )
    return str(read["word"])


def _cannot(missing: _Missing) -> dict[str, Any]:
    words = refused(missing.code) | ({} if missing.detail is None else {"detail": missing.detail})
    del words["status"]
    return {"reproduced": CANNOT, **words}


__all__ = ["CANNOT", "DIFFERENT", "SAME", "StrategyReproduceCommand", "kept_scorecard"]
