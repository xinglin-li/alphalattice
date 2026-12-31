"""Versions of a strategy named together, and judged as one set through a running Host.

integration: the request, its Task, the check, the machine's ledger and the workspace's market are
the product's own. A file's code is asked in this process, since its own takes seconds to start.
A set that ends its Host has one of its own; the others share one.
That a set counts whole is the log's own test (`test_history_file_sets`).
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final
from unittest.mock import Mock
from uuid import UUID, uuid4

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import waits
from alphalattice.control.product_host.composition import (
    agent_tables,
    data_question,
    strategy_documents,
    strategy_judge_task,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.strategy_judge_task import (
    checked_entry,
    checked_file,
)
from alphalattice.control.product_host.verdicts import strategy_set
from alphalattice.control.task_control import file_list, strategy_authoring
from alphalattice.control.task_control.authored_file import identity
from alphalattice.control.task_control.strategy_child import NO_ROOM
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.foundation.data_layer import scripts
from alphalattice.foundation.data_layer.history_file_results import file_result
from alphalattice.foundation.data_layer.history_file_sets import read_set
from alphalattice.foundation.data_layer.history_file_tries import counted, enter, ledger
from alphalattice.foundation.feature_engine.runtime import file_lists
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    closed_sessions,
    sessions_held,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.list_book import ListBookRefused
from alphalattice.investment.portfolio_strategy_lab.application.strategy_run import FileRun
from alphalattice.kernel.clock import utc_now
from alphalattice.markets import market
from alphalattice.protocols.plugin_contract.readers import TableColumn
from tests._support.judged_strategies import (
    ENTRY,
    answered,
    finished,
    judge,
    script_asked_for_prices,
    stopped,
    written,
)
from tests._support.judged_strategies import served as served
from tests.integration.composition.test_strategy_judge_task import InThisProcess, asking, learned
from tests.portfolio_strategy_lab.host_requests import _json
from tests.workspace_maintenance.data_update_support import data_update_session

TEST_SOURCE = "src/alphalattice/control/product_host/verdicts/strategy_set.py"
FEW = """    few = day.names[:count]
    return dict.fromkeys(few, share / len(few))
"""
"""The first `count` of the list, with `share` of the money."""
READS: Final = 'tables = {"Order": ["score"]}\nrows_within = 200\n'
FIRST = """    score = day.tables["Order"]["score"].dropna()
    best = score.sort_values(ascending=False, kind="stable").index[:count]
    return dict.fromkeys(best, share / len(best))
"""
"""The `count` that stand first in the kept table `Order`."""


DECLARED = {
    "operation": "GOAL_OPEN",
    "goal_declaration": {
        "title": "How few names are enough.",
        "objective": "Judge two versions, no more.",
        "kind": "RESEARCH",
        "criteria": [{"criterion_id": "few", "text": "Read both."}],
        "search": {"versions": 2, "lead_that_matters": 1, "ends_when": "Both have been judged."},
    },
}
"""A research that says how many versions it will try."""


@pytest.fixture(autouse=True)
def checked_here(monkeypatch: pytest.MonkeyPatch) -> None:
    """A version is checked by its own code, in this process."""
    examined = partial(strategy_authoring.examined, child=InThisProcess)
    monkeypatch.setattr(strategy_set, "examined", examined)


@pytest.fixture(scope="class")
def live(
    served: Callable[[str], LocalPortfolioWebSession],
) -> Iterator[LocalPortfolioWebSession]:
    """The Host of `TestOnOneHost`."""
    service = served("sets")
    service.start()
    try:
        yield service
    finally:
        service.stop()


@pytest.fixture
def own(served: Callable[[str], LocalPortfolioWebSession]) -> Iterator[LocalPortfolioWebSession]:
    """A Host for one test, which may end it."""
    service = served("one-set")
    service.start()
    try:
        yield service
    finally:
        service.stop()


def few(
    live: LocalPortfolioWebSession, name: str, *, count: int = 8, body: str = FEW, top: str = ""
) -> None:
    """A file with lines to vary; `written` keeps its bytes as checked."""
    top += f"count = {count}\nshare = 0.9\n"
    written(live, name, body, above=top)


def ordered(live: LocalPortfolioWebSession, by: int) -> None:
    """The table `Order`, made again: each company scored by its place in the list, times `by`."""
    workspace, known_us = live.session.workspace, world_reads.cutoff(utc_now())
    names = [one.symbol for one in workspace_manifest(MarketDataRepository(workspace)).listings]
    days = closed_sessions(*sessions_held(workspace), known_us=known_us)[::200]
    columns = {
        "day": np.repeat(np.array(days, dtype="datetime64[D]"), len(names)),
        "symbol": np.array(names * len(days), dtype=object),
        "score": np.tile(np.arange(len(names)) * float(by), len(days)),
    }
    held = {name: TableColumn(values, 0) for name, values in columns.items()}
    steps = {"from": "D:/order.csv", "do": []}
    agent_tables.keep_table(None, "Order", held, steps, days[-1].isoformat())


def table(live: LocalPortfolioWebSession, sent: dict[str, Any]) -> dict[str, Any]:
    """The table of a set that was sent, once its Task has ended."""
    status = finished(live, sent)
    assert stopped(status) is None
    found: dict[str, Any] = status["versions"]
    return found


def states(found: dict[str, Any]) -> list[str]:
    return [row["state"] for row in found["rows"]]


def card(live: LocalPortfolioWebSession, trial: str) -> dict[str, Any]:
    """A version's whole document, less the moment its prices were read at."""
    result = file_result(ledger()[0], trial)
    assert result is not None
    whole = strategy_documents.read(live.session.workspace, result.scorecard)
    return {**whole, "read_from": whole["read_from"] | {"known_us": None}, "before_it": None}


@pytest.fixture
def judged_here(monkeypatch: pytest.MonkeyPatch) -> None:
    """A version is judged by its own code, in this process."""
    monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=InThisProcess))


@pytest.mark.usefixtures("judged_here")
class TestOnOneHost:
    """Sets that need no stop of their Host."""

    @pytest.mark.proves("product_host.a_set_answers_with_one_table_in_the_order_named")
    def test_the_versions_of_a_file_are_one_set(self, live: LocalPortfolioWebSession) -> None:
        """Each combination is a file a person can read, all are held to one bar, and the same set
        is joined however it is named."""
        few(live, "calm")
        before = counted(ledger()[0]).files
        sent = judge(live, "calm", **ENTRY, strategy_vary=["count=6,8", "share=0.9"])
        found = table(live, sent)

        assert [(row["name"], row["varies"]) for row in found["rows"]] == [
            ("calm-count-6-share-0-9", {"count": "6", "share": "0.9"}),
            ("calm", {"count": "8", "share": "0.9"}),
        ]
        assert {row["files_counted"] for row in found["rows"]} == {before + 2}
        assert (found["of"], found["done"], states(found)) == (2, 2, ["judged"] * 2)
        assert [round(row["cash"], 2) for row in found["rows"]] == [0.1, 0.1]
        assert (live.session.workspace / "strategies/calm-count-6-share-0-9.py").is_file()
        assert not any((live.session.workspace / "strategies/.named").iterdir())
        (entry, *others) = _json(live, "/api/workbench/record?kind=backtest")["entries"]
        assert (entry["id"], entry["source"], entry["state"]) == (sent["set"], "set", "finished")
        assert (entry["tries"], entry["tries_judged"]) == (2, 2)
        assert not {row["trial"] for row in found["rows"]} & {one["id"] for one in others}
        opened = _json(live, "/api/workbench/record?id=" + entry["id"])
        assert (opened["sets"], opened["tries_judged"]) == ([found], 2)
        assert "judged" not in opened, "the person's word, which a research alone takes"
        names = [row["name"] for row in reversed(found["rows"])]
        assert judge(live, names)["versions"] == found
        assert judge(live, "calm", strategy_vary=["share=0.9", "count=8,6"])["set"] == sent["set"]

    @pytest.mark.proves("product_host.a_set_is_judged_anew_from_another_first_day")
    def test_a_set_is_judged_anew_once_earlier_years_are_in(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its table is given back over the days it was judged on. Once its versions begin on
        another day, the same request asks for its idea, and with it each is one more try."""
        names, whole = ["years-3", "years-4"], strategy_trial.judged_span
        for count in (3, 4):
            few(live, f"years-{count}", count=count)

        def from_a_later_day(*args: Any, **more: Any) -> Any:
            span = whole(*args, **more)
            days = closed_sessions(span.first, span.last, known_us=more["now_us"])
            return replace(span, first=days[30])

        with monkeypatch.context() as before:
            before.setattr(strategy_trial, "judged_span", from_a_later_day)
            sent = judge(live, names, **ENTRY)
            old = table(live, sent)
            assert judge(live, names)["set"] == sent["set"]
        tried = counted(ledger()[0]).files

        bare = judge(live, names)
        assert bare["failure_code"] == "strategy_judge.entry_needed"
        assert "years-3" in bare["detail"]
        again = judge(live, names, **ENTRY)
        new = table(live, again)
        assert again["set"] != sent["set"]
        assert {row["trial"] for row in new["rows"]}.isdisjoint(row["trial"] for row in old["rows"])
        assert counted(ledger()[0]).files == tried + 2

    @pytest.mark.proves("product_host.a_set_is_judged_anew_from_another_first_day")
    def test_a_set_is_judged_anew_once_its_table_has_other_rows(
        self, live: LocalPortfolioWebSession
    ) -> None:
        """No verdict on the rows of before is given for those the table has now, though it would
        begin on the same day: not of the set, nor of one of its files asked for by its name. Nor
        does the name go on with a try that is open on them."""
        ordered(live, 1)
        names = ["ranked-5", "ranked-6"]
        for count in (5, 6, 7):
            few(live, f"ranked-{count}", count=count, body=FIRST, top=READS)
        _left_open(live, ["ranked-7", "ranked-6"])
        sent = judge(live, names, **ENTRY)
        old = table(live, sent)
        assert judge(live, names)["set"] == sent["set"]
        assert judge(live, "ranked-5")["trial"] == old["rows"][0]["trial"]
        tried = counted(ledger()[0]).files

        ordered(live, -1)
        for asked in (names, "ranked-5"):
            bare = judge(live, asked)
            assert bare["failure_code"] == "strategy_judge.entry_needed", asked
            assert "ranked-5" in bare["detail"] and "Order" in bare["detail"]
            shown = bare["next_requests"]["earlier_verdict"]
            assert shown == {"operation": "RECORD_SHOW", "record_id": old["rows"][0]["trial"]}
        assert judge(live, "ranked-7")["failure_code"] == "strategy_judge.entry_needed"
        # On the rows of now, which are one try more of the first; and they change once more.
        _left_open(live, ["ranked-7", "ranked-5"])
        ordered(live, 2)
        bare = judge(live, "ranked-5")
        assert bare["next_requests"]["earlier_verdict"] == shown, "the one that ended, not that one"
        ordered(live, -1)
        again = judge(live, names, **ENTRY)
        new = table(live, again)
        assert again["set"] != sent["set"]
        assert {row["trial"] for row in new["rows"]}.isdisjoint(row["trial"] for row in old["rows"])
        assert counted(ledger()[0]).files == tried + 3

        ordered(live, 1)  # its first rows again: those verdicts are of them, and no try is new
        assert judge(live, names)["failure_code"] == "strategy_judge.entry_needed"
        back = table(live, judge(live, names, **ENTRY))
        assert [row["trial"] for row in back["rows"]] == [row["trial"] for row in old["rows"]]
        assert counted(ledger()[0]).files == tried + 3

    @pytest.mark.proves("product_host.a_set_is_judged_anew_from_another_first_day")
    def test_a_set_takes_up_a_version_whose_try_is_open(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each goes on over the days it was entered with, though years came in since that no file
        can be judged on, and though a newer one is open too, on a list that has other names now.
        So does a file that is asked for by itself."""
        log, held = ledger()
        workspace, opened, newer = live.session.workspace, [], []
        for count in (5, 6, 7):
            few(live, f"open-{count}", count=count)
            file = checked_file(workspace, f"open-{count}", STRATEGY)
            now_us = world_reads.cutoff(utc_now())
            entry = checked_entry(workspace, file, ("Hold a few.", "few", 0.5), None, now_us)
            for names, tries in (("then", opened), ("since", newer)):
                on_names = replace(entry, window=dict(entry.window) | {"spec": {"members": names}})
                made = enter(log, held, on_names, actor=("agent", "claude"))
                tries.append(made.trial_id)
        assert not {*opened} & {*newer}

        def stands(_workspace: Any, trials: Any, *_: Any, **__: Any) -> bool:
            return {*trials}.isdisjoint(newer)

        def refuses(*_: Any, **__: Any) -> Any:
            raise DataError("an industry lacks the earlier years", code="strategy_judge.refused")

        monkeypatch.setattr(strategy_trial, "judged_span", refuses)
        monkeypatch.setattr(strategy_judge_task, "lists_stand", stands)
        found = table(live, judge(live, ["open-5", "open-6"], **ENTRY))
        assert [row["trial"] for row in found["rows"]] == opened[:2]
        alone = finished(live, judge(live, "open-7", **ENTRY))
        assert stopped(alone) is None and alone["scorecard"]["trial"] == opened[2]

    @pytest.mark.proves("product_host.a_set_is_judged_anew_from_another_first_day")
    def test_a_file_asked_for_by_its_name_goes_on_with_its_open_try(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Though a newer one has ended, and stands as well: the name alone and the name with an
        idea find the same try."""
        log, held = ledger()
        workspace = live.session.workspace
        few(live, "still-open", count=8)
        file = checked_file(workspace, "still-open", STRATEGY)
        now_us = world_reads.cutoff(utc_now())
        entry = checked_entry(workspace, file, ("Hold a few.", "few", 0.5), None, now_us)
        opened, newer = (
            enter(
                *(log, held, replace(entry, window=dict(entry.window) | {"spec": {"members": of}})),
                actor=("agent", "claude"),
            ).trial_id
            for of in ("then", "since")
        )
        with monkeypatch.context() as moved:
            gone = lambda _workspace, trials, *_, **__: opened not in trials
            moved.setattr(strategy_judge_task, "lists_stand", gone)
            ended = finished(live, judge(live, "still-open", **ENTRY))["scorecard"]["trial"]
        assert ended == newer != opened

        monkeypatch.setattr(strategy_judge_task, "lists_stand", lambda *_, **__: True)
        assert finished(live, judge(live, "still-open"))["scorecard"]["trial"] == opened

    @pytest.mark.proves("product_host.a_set_answers_with_one_table_in_the_order_named")
    def test_files_named_together_are_each_checked_first(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One judged before gives the scorecard it has; the same file twice is one version; one
        its check refuses, or that learns from what this list lacks, is no try; one its own code
        stops on a later day ends, and the next goes on."""
        few(live, "known", count=7)
        known = finished(live, judge(live, "known", **ENTRY))["scorecard"]
        few(live, "next", count=5)
        few(live, "broken", body="    return {'NOBODY': 1.0}\n")
        late = "    if day.returns.index[-1].month == 12:\n        return {'NOBODY': 1.0}\n"
        few(live, "late", count=4, body=late + FEW)
        (broken,) = _checked(live, "broken")
        broken.unlink()  # nothing checked it yet
        before = counted(ledger()[0]).files

        few(live, "learns", count=9)
        (live.session.workspace / "strategies/unfinished.py").write_text("name = 'No rule'\n")

        def checked_entry(workspace: Path, file: Any, *asked: Any, **more: Any) -> Any:
            if file.name == "learns":
                raise DataError("no sectors", code="strategy_judge.learns_without_sectors")
            return strategy_judge_task.checked_entry(workspace, file, *asked, **more)

        monkeypatch.setattr(strategy_set, "checked_entry", checked_entry)
        sent = judge(
            live, ["known", "broken", "learns", "unfinished", "late", "known", "next"], **ENTRY
        )
        found = table(live, sent)

        assert states(found) == ["judged", *["refused"] * 3, "failed", "judged"]
        first, refused, learns, unfinished, failed, last = found["rows"]
        assert (unfinished["trial"], unfinished["varies"]) == (None, {})
        assert learns["failed"]["code"] == "strategy_judge.learns_without_sectors"
        assert (first["trial"], first["judged_before"]) == (known["trial"], True)
        assert (first["title"], last["title"]) == (ENTRY["strategy_label"], "next")
        assert found["notes"][-1].endswith(f": {ENTRY['strategy_label']}.")
        assert first["files_counted"] == known["files_tried"]["when_judged"]
        assert (refused["trial"], refused["varies"]) == (None, {"count": "8"})
        assert refused["failed"]["code"] == "task_control.strategy_answer_invalid"
        assert failed["failed"]["code"] == "task_control.strategy_answer_invalid"
        assert failed["files_counted"] == last["files_counted"] == before + 2
        assert (found["of"], found["done"], counted(ledger()[0]).files) == (3, 3, before + 2)

    @pytest.mark.proves("product_host.a_set_answers_with_one_table_in_the_order_named")
    def test_a_version_no_file_may_be_is_refused_in_its_row(
        self, live: LocalPortfolioWebSession
    ) -> None:
        """Its sibling is judged; and two values a file's name would say alike are two files, each
        row opening its own."""
        few(live, "split", top="offset = 1\n", body=FEW + "    # split\n")
        sent = judge(live, "split", **ENTRY, strategy_vary=["parts=0,1", "offset=-1,2"])
        found = table(live, sent)

        assert states(found) == ["refused", "refused", "judged", "judged"]
        assert found["rows"][0]["failed"]["code"].startswith("strategy_file.")
        assert found["lines"] == {"parts": "Tranches", "offset": "offset"}
        assert {row["title"] for row in found["rows"][2:]} == {
            "offset -1, 1 tranche",
            "offset 2, 1 tranche",
        }
        for row in found["rows"]:
            source = (live.session.workspace / f"strategies/{row['name']}.py").read_text("utf-8")
            assert f"offset = {row['varies']['offset']}\n" in source
            assert f"parts = {row['varies']['parts']}\n" in source

        # of a set no version of which may be a file, the number said with it counts nowhere
        before, number = counted(ledger()[0]).files, {"tried_in_scripts": 40}
        sent = judge(live, "split", **ENTRY, **number, strategy_vary=["parts=0", "offset=-1,2"])
        none = table(live, sent)
        assert states(none) == ["refused", "refused"]
        assert none["scripts"] == [{"said": 40, "counted": 0}]
        assert [one for one in none["notes"] if "scripts" in one] == [
            "None of the 40 versions its agent said its scripts compared are counted, since no"
            " version of this set could be tested."
        ]
        again = judge(live, "split", **number, strategy_vary=["parts=0", "offset=-1,2"])
        assert [one["code"] for one in again["warnings"]] == ["strategy_set.count_none"]
        assert counted(ledger()[0]).files == before

    @pytest.mark.proves("product_host.a_set_answers_with_one_table_in_the_order_named")
    def test_each_version_runs_on_the_list_its_file_names(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Each is measured against its own, and none leads. One whose list is not held here is
        refused in its row, and one bar counts them all. Once the market of one of them has a
        month more of prices, the set is asked for again, though the first's has none."""
        monkeypatch.setattr(file_list, "LEAST_NAMES", 3)  # this workspace holds ten names
        monkeypatch.setattr(file_lists, "LEAST_NAMES", 3)
        few(live, "wide", count=5, body=FEW + "    # on lists\n")
        before = counted(ledger()[0]).files
        lists = f"universe={LIST},largest:6,industry: Nowhere"
        sent = judge(live, "wide", **ENTRY, strategy_vary=[lists])
        found = table(live, sent)

        assert states(found) == ["judged", "judged", "refused"]
        own, largest, nowhere = found["rows"]
        assert [row["varies"]["universe"] for row in found["rows"]] == [
            LIST,
            "largest: 6",
            "industry: Nowhere",
        ]
        assert nowhere["failed"]["code"] == "strategy_judge.list_not_held"
        assert own["files_counted"] == largest["files_counted"] == before + 2
        assert "judged_on" not in card(live, own["trial"])
        assert card(live, largest["trial"])["judged_on"]["line"] == "largest: 6"
        assert "first" not in found["in_words"][0]
        assert "one contest" in found["notes"][0]
        assert judge(live, "wide", strategy_vary=[lists])["set"] == sent["set"]

        whole, there = strategy_trial.judged_span, SimpleNamespace(venue=market("XHKG"))

        def a_month_further_there(*args: Any, of: Any = None, **more: Any) -> Any:
            span = whole(*args, **more)
            return span if of is None else replace(span, last=span.last + timedelta(days=31))

        with monkeypatch.context() as later:
            later.setattr(strategy_trial, "judged_span", a_month_further_there)
            assert judge(live, "wide", strategy_vary=[lists])["set"] == sent["set"]
            later.setattr(strategy_set, "read_list", {LIST: None, "largest: 6": there}.get)
            anew = judge(live, "wide", strategy_vary=[lists])
        assert anew["failure_code"] == "strategy_judge.entry_needed"

        # one all of whose lists are missing is looked at again: they may be here by now
        sent = judge(live, "wide", **ENTRY, strategy_vary=["universe=industry: Nowhere"])
        assert states(table(live, sent)) == ["refused"]
        again = judge(live, "wide", **ENTRY, strategy_vary=["universe=industry: Nowhere"])
        assert states(table(live, again)) == ["refused"] and again["set"] != sent["set"]

    @pytest.mark.proves("product_host.a_stopped_set_goes_on_where_it_stood")
    def test_a_stopped_set_whose_list_has_other_names_is_asked_for_again(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """As a file alone is: it does not go on by itself, and asked with its idea it is another
        set, which ends the one that stopped."""

        def full(*_: Any, **__: Any) -> FileRun:
            raise StrategyRefused(NO_ROOM, "not now")

        names = ["moved-1", "moved-2"]
        for count, name in enumerate(names, 1):
            few(live, name, count=count, body=FEW + "    # moved\n")
        monkeypatch.setattr(strategy_trial, "FileRun", full)
        sent = judge(live, names, **ENTRY)
        assert (stopped(finished(live, sent)) or [])[:2] == ["BLOCKED", NO_ROOM]
        monkeypatch.setattr(strategy_set, "lists_stand", lambda *_: False)

        assert judge(live, names)["failure_code"] == "strategy_judge.entry_needed"
        again = judge(live, names, **ENTRY)
        assert again["set"] != sent["set"]
        left = read_set(*ledger(), sent["set"])
        assert left is not None and left.ended == {"ran": 1, "of": 2}
        assert (stopped(finished(live, again)) or [])[:2] == ["BLOCKED", NO_ROOM]

    @pytest.mark.proves("product_host.two_sets_that_share_a_version_judge_it_once")
    def test_two_sets_at_once_share_a_version(self, live: LocalPortfolioWebSession) -> None:
        """It has one try and one scorecard, whichever of them ran it. What else each names is
        refused by its check, so that only the shared one runs."""
        few(live, "shared", count=1, body=FEW + "    # shared\n")
        for count, name in enumerate(("first", "second")):
            few(live, name, count=count, body="    return {'NOBODY': 1.0}\n")
            (kept,) = _checked(live, name)
            kept.unlink()  # nothing checked it yet
        before = counted(ledger()[0]).files
        sent = [judge(live, [name, "shared"], **ENTRY) for name in ("first", "second")]
        first, second = (table(live, one) for one in sent)

        assert sent[0]["set"] != sent[1]["set"]
        assert states(first) == states(second) == ["refused", "judged"]
        assert first["rows"][1]["trial"] == second["rows"][1]["trial"]
        assert counted(ledger()[0]).files == before + 1

    @pytest.mark.parametrize(
        ("names", "more", "code"),
        [
            pytest.param(["base", "absent"], {}, "strategy_check.file_absent", id="no-such-file"),
            pytest.param(
                "base", {"strategy_vary": ["width=1"]}, "strategy_set.line_unknown", id="line"
            ),
            pytest.param(
                "base",
                {"strategy_vary": ["count=" + ",".join(map(str, range(31)))]},
                "strategy_set.too_many",
                id="thirty-one",
            ),
            pytest.param(
                "base",
                {
                    "strategy_vary": [
                        f"{line}=" + ",".join(map(str, range(1000)))
                        for line in ("count", "share", "parts", "largest_name")
                    ]
                },
                "strategy_set.too_many",
                id="a-million-million",
            ),
            pytest.param(
                ["base", "other"],
                {"strategy_vary": ["count=1"]},
                "strategy_set.one_file_varies",
                id="two-files-varied",
            ),
            pytest.param(
                ["base", "other"],
                {"file_kind": "model"},
                "strategy_set.strategies_only",
                id="models",
            ),
            pytest.param(
                "base",
                {"strategy_vary": ["count=3"]},
                "strategy_set.file_exists",
                id="a-file-there",
            ),
            pytest.param(
                ["base", "other"],
                {"strategy_idea": None},
                "strategy_judge.entry_needed",
                id="no-idea",
            ),
        ],
    )
    @pytest.mark.proves("product_host.a_set_that_cannot_be_judged_starts_nothing")
    def test_a_set_that_cannot_be_judged_starts_nothing(
        self, live: LocalPortfolioWebSession, names: Any, more: dict[str, Any], code: str
    ) -> None:
        """Nothing is written and no Task is sent."""
        few(live, "base", body=FEW + "    # base\n")
        few(live, "other", count=9, body=FEW + "    # base\n")
        few(live, "base-count-3", count=2)
        held = sorted((live.session.workspace / "strategies").iterdir())
        said = {name: value for name, value in (ENTRY | more).items() if value is not None}
        answer = judge(live, names, **said)
        assert (answer["status"], answer["failure_code"]) == ("REFUSED", code)
        assert sorted((live.session.workspace / "strategies").iterdir()) == held

    @pytest.mark.proves("product_host.a_set_that_cannot_be_judged_starts_nothing")
    def test_a_set_a_script_chose_counts_what_it_compared(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without the number, or changed from a try nobody made, nothing is sent. Each number said
        by the time it is entered is in every version's bar and in its table; one said again adds
        nothing, and one of another comparison counts whole."""
        session = str(uuid4())
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
        monkeypatch.setattr(data_question, "told", lambda *_: None)
        client, before = asking(live, None), counted(ledger()[0]).files
        few(live, "one")
        few(live, "two", count=7)
        asked = {"operation": "STRATEGY_JUDGE", "strategy_file": ["one", "two"]} | ENTRY

        script_asked_for_prices(session)
        owed = client.request(asked)
        unknlive = client.request(asked | {"tried_in_scripts": 40, "changed_from": "nobody"})
        assert owed["failure_code"] == "strategy_judge.script_tries_needed"
        assert unknlive["status"] == "REFUSED" and counted(ledger()[0]).files == before

        def full(*_: Any, **__: Any) -> Any:
            raise StrategyRefused(NO_ROOM, "not now")

        codes = lambda answer: [one["code"] for one in answer.get("warnings", ())]
        said, others = {"tried_in_scripts": 40}, {"tried_in_scripts": 5}
        with monkeypatch.context() as busy:
            busy.setattr(strategy_set, "checked_entry", full)
            with monkeypatch.context() as released:  # 0.3.3.1 sent a set with three items of it
                released.setattr(scripts.Said, "__iter__", lambda one: iter(one[:3]))
                sent = client.request(asked | said)
            assert codes(sent) == ["strategy_set.count_waits"]
            assert (stopped(finished(live, sent)) or [])[:2] == ["BLOCKED", NO_ROOM]
            for _ in range(2):  # the same command given again says nothing more
                waiting = client.request(asked | others)
                finished(live, waiting)
                (late,) = waiting["warnings"]
                assert late["code"] == "strategy_set.count_waits" and " 5 " in late["detail"]
            assert counted(ledger()[0]).files == before, "it is not entered yet"
        same = ["strategy_judge.same_comparison"]
        again = client.request(asked | said)
        found, log = table(live, again), ledger()[0]
        assert codes(again) == ["strategy_set.count_waits"]
        both = [{"said": 40, "counted": 40}, {"said": 5, "counted": 5}]
        assert found["scripts"] == both
        assert [" 40 " in one or " 5 " in one for one in found["notes"][-2:]] == [True, True]
        bars = [counted(log, row["trial"]).files for row in found["rows"]]
        assert bars == [before + 47] * 2 and counted(log).files == before + 47

        more = ["strategy_set.count_added"]
        assert codes(client.request(asked | others)) == same
        assert counted(log).files == before + 47
        added = client.request(asked | others | {"another_comparison": True})
        assert codes(added) == more and " 5 " in added["warnings"][0]["detail"]
        assert added["versions"]["scripts"] == both, "as it was entered"
        few(live, "three", count=9)
        table(live, client.request(asked | {"strategy_file": ["two", "three"]} | said))
        assert counted(log).files == before + 93, "one version more, and those it was chosen from"

    @pytest.mark.proves("product_host.a_set_that_cannot_be_judged_starts_nothing")
    @pytest.mark.parametrize(
        ("reads", "counts"),
        [pytest.param(False, 0, id="none"), pytest.param(True, 40, id="prices-read-since")],
    )
    def test_a_waiting_set_says_what_its_number_came_to_once_it_is_entered(
        self,
        live: LocalPortfolioWebSession,
        monkeypatch: pytest.MonkeyPatch,
        reads: bool,
        counts: int,
    ) -> None:
        """The set of a number said before is asked for anew. Whether that is one comparison is
        decided when it is entered, by what its script has read by then, and until then nothing is
        said of it."""
        session = str(uuid4())
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
        monkeypatch.setattr(data_question, "told", lambda *_: None)
        client = asking(live, None)
        names = [f"waits-{counts}-{at}" for at in (1, 2)]
        for at, name in enumerate(names, start=3):
            few(live, name, count=at, body=FEW + f"    # {name}\n")
        asked = {"operation": "STRATEGY_JUDGE", "strategy_file": names, "tried_in_scripts": 40}
        run = script_asked_for_prices(session)
        table(live, client.request(asked | ENTRY))
        first = counted(ledger()[0]).files

        def full(*_: Any, **__: Any) -> Any:
            raise StrategyRefused(NO_ROOM, "not now")

        with monkeypatch.context() as moved:
            moved.setattr(strategy_set, "lists_stand", lambda *_: False)
            with monkeypatch.context() as busy:
                busy.setattr(strategy_set, "checked_entry", full)
                finished(live, client.request(asked | ENTRY))
            if reads:
                script_asked_for_prices(session, run)
            waits = client.request(asked | ENTRY)
            found = table(live, waits)

        assert [one["code"] for one in waits["warnings"]] == ["strategy_set.count_waits"]
        assert found["scripts"] == [{"said": 40, "counted": counts}]
        (note,) = [one for one in found["notes"] if "scripts" in one]
        assert note.startswith("When this set was entered") and "--" not in note
        assert ("counted once" in note) is not reads
        assert counted(ledger()[0]).files == first + counts

        added = client.request(asked | {"another_comparison": True})
        assert [one["code"] for one in added["warnings"]] == ["strategy_set.count_added"]
        assert note in added["versions"]["notes"]
        assert counted(ledger()[0]).files == first + counts + 40

    @pytest.mark.proves("product_host.a_set_is_held_to_the_number_its_research_declared")
    def test_a_set_is_held_to_the_number_its_research_declared(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """It holds its places from when it is sent, and one that would pass the number is refused
        whole, before a file is written. With a reason it is entered, and the versions of it that
        never began give their places back when it is ended."""
        goal = asking(live, None).request(DECLARED)["goal_id"]
        client = asking(live, goal)
        for count in (1, 2, 3, 4):
            few(live, f"told-{count}", count=count, body=FEW + "    # declared\n")

        def asked(*counts: int, **more: Any) -> dict[str, Any]:
            names = [f"told-{count}" for count in counts]
            request = {"operation": "STRATEGY_JUDGE", "strategy_file": names} | ENTRY | more
            found: dict[str, Any] = client.request(request)
            return found

        def search(sent: dict[str, Any]) -> dict[str, Any]:
            read: dict[str, Any] = client.request(
                {"operation": "STATUS", "task_id": sent["task_id"]}
            )["search"]
            return read

        def full(*_: Any, **__: Any) -> Any:
            raise StrategyRefused(NO_ROOM, "not now")

        over = "strategy_judge.search_overrun_reason_required"
        with monkeypatch.context() as busy:
            busy.setattr(strategy_set, "checked_entry", full)
            sent = asked(1, 2)
            assert (stopped(finished(live, sent)) or [])[:2] == ["BLOCKED", NO_ROOM]
            alone = client.request(
                {"operation": "STRATEGY_JUDGE", "strategy_file": "told-3"} | ENTRY
            )
            assert alone["failure_code"] == over, "the set that waits holds both places"

        found = table(live, asked(1, 2))
        assert states(found) == ["judged"] * 2
        held = sorted((live.session.workspace / "strategies").iterdir())
        refused = asked(2, 3, 4)
        varied = client.request(
            {"operation": "STRATEGY_JUDGE", "strategy_file": "told-1", "strategy_vary": ["count=5"]}
            | ENTRY
        )
        assert (refused["failure_code"], refused["versions_left"]) == (over, 0)
        assert "2 not tried yet" in refused["detail"] and varied["failure_code"] == over
        assert sorted((live.session.workspace / "strategies").iterdir()) == held

        monkeypatch.setattr(strategy_trial, "FileRun", full)
        reason = "Two more tell whether three names are enough."
        beyond = asked(3, 4, search_overrun_reason=reason)
        assert (stopped(finished(live, beyond)) or [])[:2] == ["BLOCKED", NO_ROOM]
        said = search(beyond)
        assert (said["versions_left"], said["over_limit"], said["overrun_reason"]) == (0, 2, reason)
        client.request({"operation": "CANCEL", "task_id": beyond["task_id"]})
        said = search(sent)
        assert (said["versions_left"], said["over_limit"]) == (0, 1), "the first of them began"

    @pytest.mark.proves("product_host.a_stopped_set_goes_on_where_it_stood")
    def test_a_set_stopped_between_two_versions_is_judged_as_they_are_alone(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """This computer has no room for the second. Asked again, the set goes on with it, to the
        scorecard a file that answers the same has by itself."""
        few(live, "alone", count=4, body=FEW + "    # by itself\n")
        few(live, "kept-3", count=3)
        few(live, "kept-4", count=4)
        alone = finished(live, judge(live, "alone", **ENTRY))["scorecard"]
        room = strategy_trial.FileRun

        def full(*args: Any, **more: Any) -> FileRun:
            monkeypatch.setattr(strategy_trial, "FileRun", busy)
            return room(*args, **more)

        def busy(*_: Any, **__: Any) -> FileRun:
            raise StrategyRefused(NO_ROOM, "not now")

        monkeypatch.setattr(strategy_trial, "FileRun", full)
        blocked = finished(live, judge(live, ["kept-3", "kept-4"], **ENTRY))
        assert (stopped(blocked) or [])[:2] == ["BLOCKED", NO_ROOM]
        assert states(blocked["versions"]) == ["judged", "waiting"]
        assert blocked["versions"]["ends_at"] is None, "nothing goes on"

        monkeypatch.setattr(strategy_trial, "FileRun", room)
        found = table(live, judge(live, ["kept-3", "kept-4"]))
        assert states(found) == ["judged"] * 2
        assert found["rows"][0] == blocked["versions"]["rows"][0]
        by_itself, in_set = (card(live, one["trial"]) for one in (alone, found["rows"][1]))
        assert in_set | {"file": None} == by_itself | {"file": None}

    @pytest.mark.proves("product_host.a_set_can_be_ended_and_asked_again")
    def test_a_set_is_ended_where_it_stands_and_asked_again(
        self, live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What never began counts no more; asked again, each version is judged under its first
        try. The one under way is asked in its own process, which is what a cancel ends. A number
        said while it goes on is counted, though its list comes to other names by then."""
        names = ["long-1", "long-2"]
        few(live, "long-1", body=f"    time.sleep(0.05)\n{FEW}", top="import time\n\n")
        few(live, "long-2", count=2)
        before = counted(ledger()[0]).files
        monkeypatch.setattr(strategy_trial, "FileRun", FileRun)
        sent = judge(live, names, **ENTRY)
        answered(live, {"trial": _first(live, sent)})
        at_work = _json(live, "/api/status?task_id=" + sent["task_id"])["versions"]
        assert states(at_work) == ["running", "waiting"]
        assert counted(ledger()[0]).files == before + 1, "a file judged alone now is one more"
        with monkeypatch.context() as moved:
            moved.setattr(strategy_set, "lists_stand", lambda *_: False)
            counted_again = judge(live, names, **ENTRY, tried_in_scripts=3)
            assert [warning["code"] for warning in counted_again["warnings"]] == [
                "strategy_set.count_added"
            ]
        _json(live, "/api/cancel", method="POST", payload={"task_id": sent["task_id"]})
        ended = finished(live, sent)

        assert ended["lifecycle"] == "CANCELLED"
        assert states(ended["versions"]) == ["cut_short", "never_ran"]
        cut, never = ended["versions"]["rows"]
        assert (cut["files_counted"], cut["files_counted_first"]) == (before + 1, before + 2)
        assert "files_counted" not in never
        said = ended["versions"]["in_words"][-1]
        assert str(before + 1) in said and str(before + 2) in said
        assert counted(ledger()[0]).files == before + 1 + 3
        waiting = live.session.workspace / "strategies" / ".named"
        shutil.rmtree(waiting)
        ends = live.session.task_control_registry.task(sent["task_id"])
        live.operations.set_task.cancelled(ends)
        assert not waiting.exists(), "two may end it at once: neither makes what the other clears"

        monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=Hurried))
        again = judge(live, names, **ENTRY)
        found = table(live, again)
        assert again["set"] != sent["set"]
        assert states(found) == ["judged"] * 2
        assert [row["trial"] for row in found["rows"]] == [r["trial"] for r in at_work["rows"]]
        bars = [row["files_counted"] for row in found["rows"]]
        assert bars == [before + 1, before + 2 + 3], "each by its own start"
        (first,) = _json(live, "/api/workbench/record?id=" + sent["set"])["sets"]
        assert first == ended["versions"], "what came later is the later set's"


@pytest.mark.usefixtures("judged_here")
@pytest.mark.proves("product_host.a_stopped_set_goes_on_where_it_stood")
def test_a_set_goes_on_when_its_host_starts_again(
    own: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Host ends in the middle of a version, and prices are corrected meanwhile. That version
    goes on at its own moment, under its own try; the next reads the prices of now, and the table
    names it."""
    workspace, here = own.session.workspace, strategy_trial.FileRun
    for count in (4, 5):
        few(own, f"kept-{count}", count=count)
    monkeypatch.setattr(strategy_trial, "FileRun", partial(FileRun, child=Slowly))
    sent = judge(own, ["kept-4", "kept-5"], **ENTRY)
    trial = _first(own, sent)
    answered(own, {"trial": trial})
    held = read_set(*ledger(), sent["set"])
    assert held is not None
    learned(workspace, date.fromisoformat(held.valid_to))
    own.stop()
    monkeypatch.setattr(strategy_trial, "FileRun", here)
    later = data_update_session(workspace, own.workspace_manifest)
    later.start()
    try:
        found = table(later, sent)
    finally:
        later.stop()

    assert later.resumed_task_ids == (UUID(sent["task_id"]),)
    assert states(found) == ["judged"] * 2
    assert found["rows"][0]["trial"] == trial
    assert {row["files_counted"] for row in found["rows"]} == {2}
    first, second = (row["prices"]["content"] for row in found["rows"])
    assert first != second, "the first goes on at its first moment"
    assert found["notes"][-1].endswith(": kept-5.")


@pytest.mark.usefixtures("judged_here")
@pytest.mark.proves("product_host.a_stopped_set_goes_on_where_it_stood")
def test_a_version_refused_before_it_began_reads_its_own_day_after_a_restart(
    own: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It finds a price of its list missing. The Host ends, the price comes, and the same request
    judges it, under the same try, on what stands then."""
    workspace = own.session.workspace
    few(own, "lacks")
    with monkeypatch.context() as lacking:
        lack = Mock(side_effect=ListBookRefused("AAA has no price"))
        lacking.setattr(strategy_trial, "hold_the_list", lack)
        sent = judge(own, "lacks", **ENTRY)
        assert "strategy_judge.list_cannot_be_held" in (stopped(finished(own, sent)) or [])
    own.stop()
    repaired = world_reads.cutoff(utc_now())
    later = data_update_session(workspace, own.workspace_manifest)
    later.start()
    try:
        assert finished(later, judge(later, "lacks"))["scorecard"]["trial"] == sent["trial"]
        result = file_result(ledger()[0], sent["trial"])
        assert result is not None
        judged = strategy_documents.read(workspace, result.scorecard)
    finally:
        later.stop()
    assert judged["read_from"]["known_us"] >= repaired


class Slowly(InThisProcess):
    """A file that takes its time over each day, so that a test can stop it in the middle."""

    def _line(self, message: bytes, seconds: float, longest: int) -> bytes:
        time.sleep(0.05)
        return super()._line(message, seconds, longest)


class Hurried(InThisProcess):
    """A file that waits for nothing, however long it says to."""

    def _line(self, message: bytes, seconds: float, longest: int) -> bytes:
        self._file["time"] = SimpleNamespace(sleep=lambda _: None)
        return super()._line(message, seconds, longest)


def _checked(live: LocalPortfolioWebSession, name: str) -> list[Path]:
    """What is kept of a file's check."""
    folder = live.session.workspace / "strategies"
    digest = identity((folder / f"{name}.py").read_bytes()).rpartition(":")[2]
    return list((folder / ".checked").glob(f"*{digest}*"))


def _left_open(live: LocalPortfolioWebSession, names: list[str]) -> None:
    """These files are entered on what their tables hold now, and stop with no room to run."""

    def full(*_: Any, **__: Any) -> Any:
        raise StrategyRefused(NO_ROOM, "not now")

    with pytest.MonkeyPatch.context() as busy:
        busy.setattr(strategy_trial, "FileRun", full)
        blocked = finished(live, judge(live, names, **ENTRY))
    assert (stopped(blocked) or [])[:2] == ["BLOCKED", NO_ROOM]


def _first(live: LocalPortfolioWebSession, sent: dict[str, Any]) -> str:
    """The try of a set's first version, once the set is entered."""
    held = waits.wait_until(
        lambda _: read_set(*ledger(), sent["set"]), timeout=60, what="the set's entry"
    )
    return str(held.tries[0])
