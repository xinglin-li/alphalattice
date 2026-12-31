"""How a work was done, for the page that opens it: every step its agent took, what the step took
in and what came of it, how long it lasted, and what was lost on the way.

A step is a run of calls that do one thing: the Tasks begun in them, the files tried, the answers
of the readers and what the committee said stand under it. A call is known by its command from one
table (`_DOES`); reading what is kept already is no step, and a command the table does not know is
a step of its own, by its own name. Nothing here decides anything and nothing is recorded: the log
says when, the owners' own records say what, and the words are the catalogue's.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from itertools import groupby
from operator import itemgetter
from typing import Any, Final, NamedTuple

from alphalattice.interface.local_application.cli_contract import EXIT_CODES, command_table
from alphalattice.interface.local_application.labels import by_name
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.record_report import step_word, why_said
from alphalattice.interface.local_application.strategy_lines import change_said, titled
from alphalattice.interface.local_application.strategy_page import model_name, worded
from alphalattice.interface.local_application.tool_shelf import tools_by_command

STEPS: Final = 500
"""The most steps one read gives; the rest are counted."""
TEXT: Final = 900
"""How much of a text a step gives in a read of them all; one read by its key gives it whole."""
FEWEST: Final = 3
"""A work of fewer steps shows none: its row says as much."""
_NEXT: Final = 3
_LONG_US: Final = 60 * 1_000_000
"""How long a step lasted before it is worth telling the next agent that it need not be done
again."""
_REFUSED: Final = frozenset({EXIT_CODES["INVALID_INPUT"], EXIT_CODES["REFUSED"]})
_TAKEN: Final = frozenset({EXIT_CODES["OK"], EXIT_CODES["PENDING"]})
"""How a call that was let in ends, one that still works among them."""
_DOES: Final[Mapping[str, str]] = {
    **dict.fromkeys(
        (
            "first-use prepare",
            "preparation confirm",
            "data-update confirm",
            "data-update run",
            "training run",
            "score run",
            "calibration run",
            "input confirm",
            "evidence install",
            "evidence refresh",
            "foundation seal",
            "incident remediate",
            "issue confirm",
        ),
        "prepare",
    ),
    **dict.fromkeys(
        (
            "network set",
            "evidence-consent set",
            "analyst-reads set",
            "committee daily",
            "committee ask-daily",
            "automation set",
            "decision answer",
        ),
        "questions",
    ),
    **dict.fromkeys(("bundle submit", "evidence submit", "evidence run"), "reading"),
    "review submit": "risks",
    **dict.fromkeys(
        ("committee open", "committee submit", "committee wait", "committee verdict"), "meeting"
    ),
    **dict.fromkeys(
        (
            "road run",
            "review continue",
            "evidence continue",
            "portfolio-update run",
            "research-update run",
            "strategy-book run",
        ),
        "update",
    ),
    **dict.fromkeys(("strategy check", "model check", "tryout run"), "check"),
    "strategy judge": "judge",
    **dict.fromkeys(
        ("study run", "study continue", "study promote", "study verify", "trial run", "plugin run"),
        "study",
    ),
    **dict.fromkeys(
        (
            "strategy build",
            "strategy install",
            "strategy run",
            "strategy activate",
            "strategy deactivate",
            "strategy-book review",
            "model activate",
            "model deactivate",
        ),
        "strategy",
    ),
    **dict.fromkeys(("feature run", "feature activate", "feature deactivate"), "feature"),
    **dict.fromkeys(("goal note", "curation submit", "review finding", "risk-link add"), "finding"),
    **dict.fromkeys(
        ("goal submit", "goal abandon", "goal export", "book export", "result export"), "deliver"
    ),
    "experience record": "lesson",
    "script run": "script",
}
"""What a call does, by its command: the name of the step it belongs to."""
_LOOKS: Final = frozenset(
    {
        "attach",
        "bind",
        "brief",
        "cap",
        "class",
        "compare",
        "continue",
        "controls",
        "convert",
        "documents",
        "dossier",
        "draft",
        "ledger",
        "limits",
        "link",
        "list",
        "narrative",
        "new",
        "notify",
        "open",
        "packet",
        "plan",
        "prepare",
        "preview",
        "profile",
        "propose",
        "read",
        "readback",
        "recall",
        "recent",
        "reference",
        "refusals",
        "research",
        "review",
        "revise",
        "schema",
        "show",
        "sql",
        "summary",
        "take",
        "unbind",
        "usage",
        "wait",
    }
)
"""The last word of a command that only looks at what is kept, or makes a step ready: it is no step
of its own."""
_BARE: Final = frozenset({"update", "check"})
"""What is a step only where something stands under it."""
_MANY: Final = 5
"""From how many on the calls of one command in a row are one step, with their number."""
_TAKES_IN: Final = frozenset({"reading", "risks"})
"""The steps whose Tasks take an answer in: the answer stands there, never its Task."""
_TILE: Final[Mapping[str, str]] = {
    "asked": "person",
    "prepare": "data",
    "questions": "person",
    "reading": "filing",
    "risks": "review",
    "meeting": "review",
    "update": "positions",
    "check": "strategy",
    "judge": "backtest",
    "study": "study",
    "strategy": "strategy",
    "feature": "data",
    "finding": "note",
    "deliver": "work",
    "lesson": "note",
    "script": "script",
    "other": "other",
}
"""What kind of thing a step is: the tile its row carries."""
_TASK_TILE: Final[Mapping[str, str]] = {
    "workspace_preparation": "data",
    "workspace_data_update": "data",
    "years_behind": "data",
    "reported_figures": "filing",
    "model_training_input_preparation": "data",
    "research_feature_materialization": "data",
    "research_input_capture": "data",
    "research_experiment": "study",
    "research_strategy_preparation": "strategy",
    "strategy_activation": "strategy",
    "strategy_reproduce": "backtest",
    "strategy_set": "backtest",
    "portfolio_public_development_replay": "backtest",
    "portfolio_public_watermark_advancement": "positions",
    "portfolio_decision_update": "positions",
    "evidence_install": "filing",
    "alternative_evidence.document_intelligence": "filing",
    "chief_risk_officer.portfolio_review": "review",
}
_KEPT: Final = frozenset(
    {
        "workspace_preparation",
        "model_training_input_preparation",
        "evidence_install",
        "research_experiment",
    }
)
"""The Tasks whose result this computer keeps: the next work goes on from it."""
_ENDED: Final[Mapping[str, str]] = {"SUCCEEDED": "done", "CANCELLED": "failed", "BLOCKED": "failed"}
_CRO: Final = "alphalattice_cro"
_HANDS_OUT: Final = frozenset({"road run", "review continue", "bundle prepare"})
"""The calls that bring a reader what it has to read."""
_PAUSE_US: Final = 30 * 60 * 1_000_000
"""The longest stretch with no record in it that is still work."""
_RULINGS: Final = frozenset({"ADOPT", "REJECT", "FOR_THE_PERSON", "PERSON_ANSWER"})
_WAYS: Final[Mapping[str, str]] = {"ADVERSE": "bad", "MIXED": "mid", "MITIGATING": "good"}


class Work(NamedTuple):
    """The work whose steps are asked, as its entry says it."""

    id: str
    title: str
    asked: str | None
    conclusion: str | None
    opened_us: int
    ended_us: int | None
    tries: Sequence[Mapping[str, Any]]
    """Each file tried by its own name, with what it came to (`tries_list`)."""
    session: str | None = None
    """The agent's conversation it was asked in."""
    state: str = "OPEN"
    """Its own: OPEN, COMPLETE or ABANDONED."""


class Told(NamedTuple):
    """What the owners' own records say of a work's steps."""

    said: Sequence[Mapping[str, Any]] = ()
    """What was said on its committee's floor, in order (`committee.said_on`)."""
    questions: Sequence[Mapping[str, Any]] = ()
    """What the person was asked and answered: `code`, `words` and `answer`."""
    companies: Mapping[str, str] = {}
    """A company's name by its ticker, in the reader's language."""
    one_agent: bool = False
    """Whether the work's app starts no helpers, so a part of it names no analyst."""


class Lost(NamedTuple):
    """An operation that was refused before it was taken."""

    refused: tuple[Mapping[str, Any], ...]
    taken: Mapping[str, Any]

    @property
    def seconds(self) -> float:
        """From the first refusal to the call that was taken."""
        return float(self.taken["started_us"] - self.refused[0]["started_us"]) / 1e6


def lost_steps(calls: Iterable[Mapping[str, Any]]) -> list[Lost]:
    """The operations of a work that were refused and then taken, each run of refusals once.

    A call is refused by how it ended; one that ended still working was taken. What was taken has
    to come after the refusals of the same operation in the same conversation: two agents of one
    conversation call side by side, and the one is no second try of the other.
    """
    runs: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    found = []
    for call in calls:
        if call["conversation"] is None or call["ended_us"] is None:
            continue
        if call["name"] == "script run":  # one that failed is a file being written, not refused
            continue
        refused = runs[call["conversation"], _operation(call)]
        if call["exit_code"] in _REFUSED:
            refused.append(call)
        elif (
            refused and call["exit_code"] in _TAKEN and call["started_us"] >= refused[0]["ended_us"]
        ):
            found.append(Lost(tuple(refused), call))
            refused.clear()
    return found


def _operation(call: Mapping[str, Any]) -> str:
    """What a call asked for: its command, or that of the operation a bare request carried."""
    if call["name"] != "request":
        return str(call["name"])
    inside = (one["name"] for one in call["steps"] if one["type"] == "product.operation")
    carried, table = next(inside, None), command_table()["commands"]
    return next((command for command, names in table.items() if carried in names), "request")


def _does(call: Mapping[str, Any], reader: str | None) -> str | None:
    """The step a call belongs to; None for one that only looks."""
    operation = _operation(call)
    if operation == "bundle submit" and reader == _CRO:
        return "risks"
    if (step := _DOES.get(operation)) is not None:
        return step
    looks = operation.rpartition(" ")[2] in _LOOKS or operation == "strategy new"
    return None if looks else "other"


class _Step:
    """A step while its parts are gathered."""

    def __init__(self, key: str, name: str, kind: str, began: int, ended: int | None) -> None:
        self.key, self.name, self.kind = key, name, kind
        self.began, self.ended = began, ended
        self.state = "done" if ended is not None else "running"
        self.more = ""
        self.takes: list[dict[str, Any]] = []
        self.gives: list[dict[str, Any]] = []
        self.under: list[_Step] = []
        self.asks = ""
        """What was asked, by its key among the catalogue's words (`_asked_for`)."""
        self.ran: list[tuple[int, int]] = [] if ended is None else [(began, ended)]
        self.refused: list[dict[str, str | None]] = []

    def spans(self) -> list[tuple[int, int]]:
        """When it and what stands under it ran."""
        return [*self.ran, *(span for one in self.under for span in one.spans())]


class ProcessPage:
    """One work's steps in one language."""

    def __init__(
        self,
        work: Work,
        trace: Mapping[str, Any] | None,
        kept: Mapping[str, Sequence[Mapping[str, Any]]],
        told: Told,
        language: Language,
    ) -> None:
        """Compose a work's steps.

        Args:
            work: The work, as its entry says it.
            trace: Its calls, as the log gives them (`history.goal_trace`); None outside a Host.
            kept: What the log holds beside them (`history_steps.steps_kept`).
            told: What the owners' own records say of it.
            language: The language of the words; an author's stay as written.
        """
        self.work, self.kept, self.told, self.language = work, kept, told, language
        made: Sequence[Mapping[str, Any]] = () if trace is None else trace["calls"]
        # what its conversation went on to do once it had ended is no step of it
        until = work.ended_us
        calls = [call for call in made if until is None or call["started_us"] <= until]
        self.calls = _scripts_as_one(calls, {one["run"]: one for one in kept["scripts"]})
        self.lost = lost_steps(self.calls)
        self.at: dict[str, _Step] = {}
        self.tried = self._tried()
        asked = {one["trial"]: one["asked_us"] for one in self.tried}
        self.judges: dict[str, list[Mapping[str, Any]]] = {trial: [] for trial in asked}
        self.own_tasks: list[Mapping[str, Any]] = []
        for task in kept["tasks"]:
            if (task["ended_us"] or asked.get(task["trial"], 0)) >= asked.get(task["trial"], 0):
                self.judges.get(task["trial"], self.own_tasks).append(task)
        self.pauses = self._paused()
        self.root = self._whole()

    # ---- its time ----

    def _paused(self) -> list[tuple[int, int]]:
        """When it stood still: each stretch of more than half an hour with no record in it while
        no call, no Task and no file ran, as when its agent's app had used up its allowance. What
        has no end on record may be running still, so none is found after it began."""
        kept, opened, ended = self.kept, self.work.opened_us, self.work.ended_us
        ran = [(one["started_us"], one["ended_us"]) for one in self.calls]
        ran += [
            (one["began_us"] or one["asked_us"], one["ended_us"])
            for one in (*kept["tasks"], *kept["tries"])
        ]
        said = [one["at_us"] for name in ("handed", "asked", "notes") for one in kept[name]]
        said += [_said_at(line) for line in self.told.said]
        records = [(opened, opened), *ran, *((at, at) for at in said)]
        if ended is not None:
            records.append((ended, ended))
        pauses, until = [], min(at for at, _ in records)
        for at, end in sorted(records, key=itemgetter(0)):
            if at - until > _PAUSE_US:
                pauses.append((until, at))
            if end is None:
                break
            until = max(until, end)
        return pauses

    def _seconds(self, began: int, ended: int) -> tuple[float, float]:
        """The seconds worked from one time to another, and those of the pauses between them."""
        paused = sum(max(0, min(ended, end) - max(began, at)) for at, end in self.pauses)
        return (ended - began - paused) / 1e6, paused / 1e6

    def paused_seconds(self) -> float:
        """The seconds of its pauses from its opening to its end, which no figure of its time
        holds."""
        last = self.pauses[-1][1] if self.pauses else self.work.opened_us
        return self._seconds(self.work.opened_us, self.work.ended_us or last)[1]

    # ---- the steps ----

    def _word(self, key: str, **slots: object) -> str:
        return filled(
            f"report.process.{key}", slots, locale="zh-CN" if self.language == "zh" else "en"
        )

    def _whole(self) -> _Step:
        work = self.work
        root = _Step(work.id, self._word("whole"), "work", work.opened_us, work.ended_us)
        asked = _Step("asked", self._word("asked"), "person", work.opened_us, work.opened_us)
        asked.asks = "asked"
        if work.asked:
            asked.gives.append(self._said(work.asked, self._word("you"), person=True))
        root.under = [asked, *sorted(self._groups(), key=lambda one: (one.began, one.ended or 0))]
        for lost in self.lost:  # a refused look is no step: it is told at the one it stood before
            first = lost.refused[0]
            after = (one for one in root.under if one.began >= first["started_us"])
            self.at.setdefault(first["span_id"], next(after, root.under[-1]))
        if work.asked:
            root.takes.append(self._said(work.asked, self._word("you"), person=True))
        if work.conclusion:
            root.gives.append(self._said(work.conclusion, self._word("agent")))
        if self._one_session_did_all():
            root.gives.append(self._said(self._word("one_agent"), None))
        spans = root.spans()
        root.began = min(start for start, _ in spans)
        if work.ended_us is not None:
            root.ended = max(work.ended_us, *(end for _, end in spans))
        root.ran = [] if root.ended is None else [(root.began, root.ended)]
        self._say_what_was_asked(root)
        return root

    def _say_what_was_asked(self, step: _Step) -> None:
        """A step that nothing is told of but its attempts says what was asked: none opens empty."""
        if not (step.takes or step.under or any("attempts" not in one for one in step.gives)):
            step.takes.append(self._said(self._asked_for(step.asks), None))
        for one in step.under:
            self._say_what_was_asked(one)

    def _asked_for(self, what: str) -> str:
        """What a command, a step or a Task is asked for, in a sentence."""
        key = f"asks.{_key(what)}"
        if f"report.process.{key}" in catalog_words():
            return self._word(key, title=self.work.title)
        tool = tools_by_command().get(what)
        does = self._word("asks.task") if tool is None else getattr(tool.shelf.does, self.language)
        return str(does)

    def _named(self, command: str) -> str:
        """What a command that has no kind of step did: its own name, else its tool's."""
        key = f"did.{_key(command)}"
        if f"report.process.{key}" in catalog_words():
            return self._word(key)
        tool = tools_by_command().get(command)
        name = self._word("did.unknown") if tool is None else getattr(tool.name, self.language)
        return str(name)

    def _one_session_did_all(self) -> bool:
        """Whether the filings, the risks and the verdict were each accepted, and every answer
        taken and every word said on the floor came from one recorded session."""
        took = [one for one in self.kept["handed"] if one["kind"] == "acceptance"]
        readers = {one["to"] == _CRO for one in took}
        ruled = any(line["kind"] == "VERDICT" for line in self.told.said)
        if not (self.told.one_agent and ruled and readers == {True, False}):
            return False
        by = {call["trace_id"]: call["conversation"] for call in self.calls}
        sessions = {by.get(one["trace"]) for one in took}
        for line in self.told.said:
            sessions |= self._sent_in(_said_at(line)) or {None}
        return len(sessions) == 1 and None not in sessions

    def _sent_in(self, at_us: int) -> set[str | None]:
        """The sessions with a call under way at this moment that was taken."""
        return {
            call["conversation"]
            for call in self.calls
            if call["exit_code"] in _TAKEN and call["started_us"] <= at_us <= call["ended_us"]
        }

    def _groups(self) -> list[_Step]:
        """Each run of calls that do one thing, with what stands under it."""
        readers = {
            one["trace"]: one["by"] for one in self.kept["handed"] if one["kind"] == "answer"
        }
        again = {call["span_id"]: one for one in self.lost for call in (*one.refused, one.taken)}
        does = [(call, _does(call, readers.get(call["trace_id"]))) for call in self.calls]
        named = [(call, step) for call, step in does if step is not None]
        tasks, tries = self._homes(named, self.own_tasks), self._homes(named, self.tried)
        groups: list[tuple[str, list[Mapping[str, Any]]]] = []
        for call, step in named:
            lost = again.get(call["span_id"])
            if step in _BARE and not tasks[call["span_id"]] and lost is None:
                continue
            if step != "other":
                same = groups[-1][1] if groups and groups[-1][0] == step else None
            else:  # each a step of its own, but one refused and the one then taken
                tried = (calls for _, calls in groups if lost and calls[0] is lost.refused[0])
                same = next(tried, None)
            if same is None:
                groups.append((step, [call]))
            else:
                same.append(call)
        return [
            *(self._group(step, calls, tasks, tries) for step, calls in _gathered(groups)),
            *map(self._task, tasks[None]),
            *map(self._try, tries[None]),
        ]

    def _homes(
        self, named: Sequence[tuple[Mapping[str, Any], str]], things: Iterable[Mapping[str, Any]]
    ) -> dict[str | None, list[Mapping[str, Any]]]:
        """Each thing at the call it began in: the last to have begun of those then under way, else
        the last begun before it. None for what no call of this work asked for."""
        homes: dict[str | None, list[Mapping[str, Any]]] = defaultdict(list)
        for thing in things:
            at = thing["asked_us"]
            before = [call for call, _ in named if call["started_us"] <= at]
            within = [call for call in before if (call["ended_us"] or at) >= at]
            home = next(reversed(within or before), None)
            homes[None if home is None else home["span_id"]].append(thing)
        return homes

    def _tried(self) -> list[Mapping[str, Any]]:
        """The strategy files tried, each by its own name with what it came to. One that had ended
        when this work asked for it ran in an earlier one, and took none of this one's time."""
        named = {one["trial"]: one for one in self.work.tries}
        return [
            {**one, **named[one["trial"]]}
            | {
                moment: one[moment] and max(one[moment], one["asked_us"])
                for moment in ("began_us", "ended_us")
            }
            for one in self.kept["tries"]
            if one["trial"] in named
        ]

    def _group(
        self,
        does: str,
        calls: Sequence[Mapping[str, Any]],
        tasks: Mapping[str | None, Sequence[Mapping[str, Any]]],
        tries: Mapping[str | None, Sequence[Mapping[str, Any]]],
    ) -> _Step:
        """One step: its calls together, and what stands under it."""
        ends = [call["ended_us"] for call in calls]
        # a call whose program was stopped never says that it ended; the work's own end does
        still = None in ends and self.work.ended_us is None
        ended = None if still else max(filter(None, ends), default=calls[-1]["started_us"])
        first, other = calls[0], does == "other"
        asks = _operation(first) if other else does
        name = self._named(asks) if other else self._word(does)
        step = _Step(first["span_id"], name, _TILE[does], first["started_us"], ended)
        step.asks = asks
        step.ran = [(call["started_us"], call["ended_us"]) for call in calls if call["ended_us"]]
        own = [call["span_id"] for call in calls]
        refused = [call for call in calls if call["exit_code"] in _REFUSED]
        step.refused = [
            {"call": call["span_id"], "code": call.get("failure_code")} for call in refused
        ]
        if refused and calls[-1]["exit_code"] in _REFUSED:
            step.state = "failed"
        again = {call["span_id"] for one in self.lost for call in one.refused}
        if never := [call for call in refused if call["span_id"] not in again]:
            step.gives.append({"attempts": [self._attempt(call) for call in never]})
        if does not in _TAKES_IN:
            step.under += [self._task(one) for call in own for one in tasks[call]]
        step.under += [self._try(one) for call in own for one in tries[call]]
        tells: Mapping[str, Callable[[_Step, Sequence[Mapping[str, Any]]], None]] = {
            "reading": self._reading,
            "risks": self._risks,
            "meeting": self._meeting,
            "questions": self._questions,
            "deliver": self._deliver,
            "lesson": self._lesson,
            "script": self._scripts,
        }
        if (told := tells.get(does)) is not None:
            told(step, calls)
        for one in self.lost:
            if one.refused[0]["span_id"] in own:
                attempts = [
                    *map(self._attempt, one.refused),
                    self._attempt(one.refused[-1], one.taken),
                ]
                step.gives.insert(0, {"attempts": attempts})
                step.more = step.more or self._word("more.attempts", n=len(attempts))
        if other and (n := sum(call not in again for call in own)) >= _MANY:
            step.more = self._word("more.calls", n=n)
        self.at |= dict.fromkeys(own, step)
        if step.under:
            step.under.sort(key=lambda one: one.began)
            step.began = min(step.began, *(one.began for one in step.under))
            if step.ended is not None:
                still = any(one.ended is None for one in step.under)
                last = max(step.ended, *(one.ended or 0 for one in step.under))
                step.ended = None if still else last
                step.state = "running" if still else step.state
        return step

    def _task(self, task: Mapping[str, Any]) -> _Step:
        """A Task: what its plan reads, and why it stopped where it did."""
        name = step_word(task["study"] or task["kind"], self.language)
        kind = _TASK_TILE.get(task["kind"], "work")
        began = task["began_us"] or task["asked_us"]
        ended = (task["ended_us"] or began) if task["lifecycle"] in _ENDED else None
        step = _Step(task["id"], name, kind, began, ended)
        step.asks = task["kind"]
        step.state = _ENDED.get(task["lifecycle"], "running")
        reads = {name: value for name, value in task["reads"].items() if value is not None}
        if (model := reads.pop("model", None)) is not None:
            step.more = model_name(model, self.language) or str(model)
            reads["model"] = step.more
        elif kind == "filing" and "companies" in reads:
            step.more = self._word("more.companies", n=_figure(reads["companies"]))
        if facts := [
            {"label": self._word(f"fact.{name}"), "value": _figure(value)}
            for name, value in reads.items()
            if value is not None
        ]:
            step.takes.append({"facts": facts})
        if step.state == "failed":
            row = {"state": "stopped", "reason_code": task["failure"], "reason": None}
            step.gives.append(self._said(why_said(row, "goal", self.language) or "", None))
        return step

    def _try(self, one: Mapping[str, Any]) -> _Step:
        """A strategy file judged: what was changed and how sure its agent was, and its result. The
        Task that judged it stands in it and gives it its time."""
        began, ended = one["began_us"] or one["asked_us"], one["ended_us"]
        ran = [self._task(task) for task in self.judges[one["trial"]]]
        if ran:
            began, ended = ran[0].began, ran[-1].ended
        step = _Step(one["trial"], titled(one["name"]), "backtest", began, ended)
        step.under = ran
        facts = []
        if one["change"]:
            step.takes.append(self._said(change_said(one["change"]), self._word("agent")))
        if one["chance"] is not None:
            chance = {"label": self._word("fact.chance"), "value": f"{100 * one['chance']:.0f}%"}
            facts.append(chance)
        if one["scripts"] is not None:
            tried = {"label": self._word("fact.scripts"), "value": _figure(one["scripts"])}
            facts.append(tried)
        if facts:
            step.takes.append({"facts": facts})
        if one["lead"] is not None:
            points = f"{100 * one['lead']:+.1f}".replace("-", "\u2212")
            step.more = self._word("more.lead", points=points)
            result = {"label": self._word("fact.result"), "value": f"{points}%"}
            step.gives.append({"facts": [result]})
        if one["left"]:
            step.gives.append(self._said(one["left"], None))
        if one["state"] == "failed" or (ran and ran[-1].state == "failed"):
            step.state = "failed"
        return step

    # ---- what stands in each kind of step ----

    def _handed(self, call: Mapping[str, Any]) -> int:
        """When what a reader answered had reached it: when it was handed out, or the call that
        brought it back returned, whichever came last."""
        rows = self.kept["handed"]
        mine = next(
            (r for r in rows if r["kind"] == "answer" and r["trace"] == call["trace_id"]), None
        )
        issued = [
            r["at_us"]
            for r in rows
            if mine is not None and r["kind"] == "issue" and r["bundle"] == mine["bundle"]
        ]
        brought = [
            one["ended_us"]
            for one in self.calls
            if _operation(one) in _HANDS_OUT
            and (one["ended_us"] or 0) in range(1, call["started_us"])
        ]
        began: int = call["started_us"]
        return min(began, max([*issued[-1:], *brought[-1:]], default=began))

    def _answers(
        self, calls: Sequence[Mapping[str, Any]]
    ) -> list[tuple[Mapping[str, Any], dict[str, Any] | None]]:
        """Each call that brought an answer in, with the answer to its own bundle; None for one
        whose words are not kept."""
        bundles = {
            one["trace"]: one["bundle"] for one in self.kept["handed"] if one["kind"] == "answer"
        }
        found = []
        for call in calls:
            if call["exit_code"] in _TAKEN:
                mine = (
                    one["said"]
                    for one in self.kept["answers"]
                    if one["bundle"] is not None
                    and one["bundle"] == bundles.get(call["trace_id"])
                    and call["started_us"] <= one["at_us"] <= call["ended_us"]
                )
                found.append((call, next(mine, None)))
        return found

    def _reading(self, step: _Step, calls: Sequence[Mapping[str, Any]]) -> None:
        every = 0
        for place, (call, wrote) in enumerate(self._answers(calls), 1):
            answer = wrote or {}
            found = answer.get("findings") or []
            every += len(found)
            one = _Step(
                call["span_id"] + "-read",
                self._word("part" if self.told.one_agent else "analyst", n=place),
                "agent",
                self._handed(call),
                call["ended_us"],
            )
            read = dict.fromkeys(self._company(finding["issuer"]) for finding in found)
            facts = [{"label": self._word("fact.material"), "value": self._word("material")}]
            if read:
                names = {"label": self._word("fact.read"), "value": self._word("and").join(read)}
                facts.insert(0, names)
            one.takes.append({"facts": facts})
            if found:
                one.gives.append({"findings": [self._finding(finding) for finding in found]})
                one.more = self._word("more.findings", n=len(found))
            elif wrote is None:
                one.gives.append(self._said(self._word("not_kept"), None))
            else:
                one.gives.append(self._said(self._word("nothing_found"), None))
                one.more = self._word("more.none")
            if answer.get("notes"):
                one.gives.append(self._said(answer["notes"], one.name))
            step.under.append(one)
        if step.under:
            readers = "parts" if self.told.one_agent else "readers"
            step.name = self._word(readers, n=len(step.under))
            step.more = self._word("more.findings", n=every)

    def _finding(self, finding: Mapping[str, Any]) -> dict[str, Any]:
        way, topic = _WAYS.get(finding.get("direction", "")), finding.get("topic")
        return {
            "name": self._company(finding["issuer"]),
            "ticker": finding["issuer"],
            "way": way,
            "says": None if way is None else self._word(f"way.{way}"),
            "topic": None
            if topic is None
            else worded(f"workbench.page.review_topic_{topic.lower()}", self.language),
            "text": by_name(finding["summary"]),
        }

    def _company(self, ticker: str) -> str:
        return self.told.companies.get(ticker, ticker)

    def _risks(self, step: _Step, calls: Sequence[Mapping[str, Any]]) -> None:
        for call, wrote in self._answers(calls):
            step.began = min(step.began, self._handed(call))
            answer = wrote or {}
            if wrote is None:
                step.gives.append(self._said(self._word("not_kept"), None))
            if risks := answer.get("risks"):
                step.gives.append(
                    {
                        "findings": [
                            {
                                "name": by_name(one["line"]),
                                "text": by_name(one["why"]),
                                "next": by_name(one["recommendation"]),
                            }
                            for one in risks
                        ]
                    }
                )
                step.more = self._word("more.risks", n=len(risks))
            if answer.get("summary"):
                step.gives.append(self._said(answer["summary"], self._member("CRO")))

    def _member(self, member: str) -> str:
        return worded(f"report.member.{member.lower()}", self.language)

    def _meeting(self, step: _Step, _calls: Sequence[Mapping[str, Any]]) -> None:
        """What was said, a ruling under the challenge it answers. A message begins where the one
        before it ended: the log holds when it was sent and not when its author began."""
        said: dict[str, _Step] = {}
        before = step.ran[0][1] if step.ran else step.began
        for line in self.told.said:
            at = _said_at(line)
            who, rules = self._member(line["member"]), line["kind"] in _RULINGS
            name = f"{who} \u00b7 {self._word(f'said.{line["kind"].lower()}')}"
            one = _Step(
                f"{step.key}-{line['id']}",
                name,
                "review" if rules else "agent",
                min(before, at),
                at,
            )
            answers = said.get(line["of"])
            if answers is not None:
                one.takes.append(answers.gives[0])
            one.gives.append(
                self._said(_numbered(line["words"]), who) | {"rests_on": line["facts"]}
            )
            (step if answers is None or not rules else answers).under.append(one)
            said[line["id"]], before = one, max(before, at)
        if said:
            step.more = self._word("more.said", n=len(said))

    def _questions(self, step: _Step, calls: Sequence[Mapping[str, Any]]) -> None:
        traces = {call["trace_id"] for call in calls}
        rows, put = self.kept["asked"], {one["code"]: one for one in self.told.questions}
        codes = dict.fromkeys(
            r["code"] for r in rows if r["state"] == "ANSWERED" and r["trace"] in traces
        )
        asked = [
            max(
                (
                    r["at_us"]
                    for r in rows
                    if r["code"] == code
                    and r["state"] == "ASKED"
                    and r["at_us"] <= calls[0]["started_us"]
                ),
                default=None,
            )
            for code in codes
        ]
        step.began = min([step.began, *filter(None, asked)])
        found = [put[code] for code in codes if code in put]
        step.takes += [self._said(one["words"], self._word("agent")) for one in found]
        answers = dict.fromkeys(one["answer"] for one in found if one["answer"])
        step.gives += [self._said(one, self._word("you"), person=True) for one in answers]
        if found:
            step.name = self._word("questions_n", n=len(found))

    def _deliver(self, step: _Step, _calls: Sequence[Mapping[str, Any]]) -> None:
        if self.work.conclusion:
            step.gives.append(self._said(self.work.conclusion, self._word("agent")))

    def _lesson(self, step: _Step, calls: Sequence[Mapping[str, Any]]) -> None:
        traces = {call["trace_id"] for call in calls}
        for note in self.kept["notes"]:
            if note["trace"] in traces:
                held = (note["said"] or {}).get("lessons", ())
                lines = [str(one["lesson"] if isinstance(one, dict) else one) for one in held]
                step.gives.append(self._said("\n".join(lines), self._word("agent")))

    def _scripts(self, step: _Step, calls: Sequence[Mapping[str, Any]]) -> None:
        """Each run of a file of the agent's own: how it ended, how many calls it made and what it
        printed. Its code stands on no page: `record show` gives it to an agent."""
        gone = None if self.work.ended_us is None else 0  # nothing runs on past its work
        ran = {call["span_id"]: call["ended_us"] or gone for call in calls}
        for run in self.kept["scripts"]:
            if run["run"] not in ran:
                continue
            ended = run["ended_us"] or ran[run["run"]]
            ended = None if ended is None else max(ended, run["began_us"])
            name = str(run["name"]).removesuffix(".py")
            one = _Step(f"{run['run']}-run", name, "script", run["began_us"], ended)
            one.more = self._word("more.calls", n=run["calls"])
            how = {None: "stopped", 0: "whole"}.get(run["exit_code"], "error")
            if ended is not None and how != "whole":
                one.state = "failed"
            facts = {"calls": _figure(run["calls"]), "end": self._word(f"script.{how}")}
            told = [{"label": self._word(f"fact.{k}"), "value": v} for k, v in facts.items()]
            one.gives.append({"facts": told})
            if run["printed"]:
                one.gives.append({"printed": True, "text": run["printed"]})
            elif run["exit_code"] is not None and run["printed"] is None:
                one.gives.append(self._said(self._word("not_kept"), None))
            step.under.append(one)

    def _said(self, words: str, who: str | None, *, person: bool = False) -> dict[str, Any]:
        return {"text": by_name(words), "who": who, "person": person}

    # ---- what the read answers ----

    def steps(self) -> list[tuple[_Step, str | None]]:
        """Every step with its parent's key, each before what stands under it."""
        found: list[tuple[_Step, str | None]] = []

        def walk(step: _Step, parent: str | None) -> None:
            found.append((step, parent))
            for one in step.under:
                walk(one, step.key)

        walk(self.root, None)
        return found

    def count(self) -> int | None:
        """How many steps it took; None for a work of too few to show."""
        taken = len(self.steps())
        return taken if taken >= FEWEST else None

    def tally(self) -> dict[str, Any]:
        """How many steps it took, the seconds of its pauses, and how many operations were refused
        before they were taken, with the seconds that went by until they were."""
        lost = sum(one.seconds for one in self.lost)
        return {
            "steps": self.count(),
            "lost": len(self.lost),
            "lost_seconds": lost,
            "paused_seconds": self.paused_seconds(),
        }

    def answer(self) -> dict[str, Any]:
        """The steps, the first of them the whole, what was lost and what the next work should
        know, each line with the step it rests on."""
        every = self.steps()
        shown = every[:STEPS]
        return {
            "status": "PROCESS",
            "id": self.work.id,
            "total": self.count(),
            "more": len(every) - len(shown),
            "busy": self._busy(),
            "steps": [self._shown(step, parent) for step, parent in shown],
            "lost": [
                {
                    "step": self.at[one.refused[0]["span_id"]].key,
                    "seconds": one.seconds,
                    "said": self._lost(one),
                }
                for one in self.lost
            ],
            "next": self.later(),
        }

    def _busy(self) -> float:
        """The seconds in which any of its steps ran, those side by side counted once."""
        spent, until = 0.0, 0
        for step in self.root.under:  # in the order they began
            ended = step.ended or step.began
            if ended > until:
                spent += self._seconds(max(until, step.began), ended)[0]
                until = ended
        return spent

    def whole(self, key: str) -> dict[str, Any] | None:
        """One step by its key, its texts whole; None where the work has no such step."""
        found = next(((one, parent) for one, parent in self.steps() if one.key == key), None)
        return None if found is None else self._shown(*found, cut=False)

    def _shown(self, step: _Step, parent: str | None, *, cut: bool = True) -> dict[str, Any]:
        ended = step.ended
        worked, paused = (None, 0.0) if ended is None else self._seconds(step.began, ended)
        return {
            "key": step.key,
            "parent": parent,
            "kind": step.kind,
            "name": step.name,
            "began": _moment(step.began),
            "ended": None if ended is None else _moment(ended),
            "seconds": worked,
            "paused": paused,
            "state": step.state,
            "more": step.more,
            "refused": step.refused,
            "takes": [_part(one, cut) for one in step.takes],
            "gives": [_part(one, cut) for one in step.gives],
        }

    def _lost(self, lost: Lost) -> str:
        why = {self._reason(call) for call in lost.refused}
        key = why.pop() if len(why) == 1 else "plain"
        return self._word(f"lost.{key}", step=self._lost_at(lost), nth=len(lost.refused) + 1)

    def _lost_at(self, lost: Lost) -> str:
        """What was refused, by its step's name; a look, by the step it made ready, or the work."""
        step = self.at[lost.refused[0]["span_id"]]
        if _does(lost.taken, None) is not None:
            return step.name
        return self._word("opening" if step.key == "asked" else "before", step=step.name)

    def _reason(self, call: Mapping[str, Any]) -> str:
        """What a refusal was about: how the request was written, or that its time had not come. By
        the call's own code; a trace, which may hold many calls, tells it only of one without."""
        if call["exit_code"] == EXIT_CODES["INVALID_INPUT"]:
            return "wrong"
        code = call.get("failure_code")
        by, value = ("code", code) if code else ("trace", call["trace_id"])
        kinds = {one[by]: one["category"] for one in self.kept["refused"]}
        return {"INVALID_ARGUMENT": "wrong", "FAILED_PRECONDITION": "early"}.get(
            kinds.get(value) or "", "plain"
        )

    def _attempt(
        self, refused: Mapping[str, Any], taken: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """One submission: why it was refused, or what had changed when it was `taken`."""
        said = self._word(f"{'why' if taken is None else 'changed'}.{self._reason(refused)}")
        at = _moment((taken or refused)["started_us"])
        return {"at": at, "ok": taken is not None, "said": said}

    def later(self) -> list[dict[str, str]]:
        """At most three lines the next agent reads before it begins: what was refused more than
        once, what this computer keeps by now, and what a ruling took up or the tries came to."""
        lines = []
        lost = max(self.lost, key=lambda one: len(one.refused), default=None)
        if lost is not None and (n := len(lost.refused)) > 1:
            step, name = self.at[lost.refused[0]["span_id"]], self._lost_at(lost)
            lines.append((step, self._word("next.refused", step=name, n=n, of=n + 1)))
        every = [step for step, _ in self.steps()]
        kept = {task["id"] for task in self.kept["tasks"] if task["kind"] in _KEPT}
        long = max((s for s in every if s.key in kept and s.ended), key=_lasted, default=None)
        if long is not None and _lasted(long) >= _LONG_US:
            minutes = round(_lasted(long) / _LONG_US)
            lines.append((long, self._word("next.kept", step=long.name, n=minutes)))
        judged = next((step for step in every if step.kind == "backtest" and step.under), None)
        words = [one["word"] for one in self.work.tries]
        if judged is not None and len(words) > 1:
            passed = words.count("passed")
            lines.append((judged, self._word("next.tried", n=len(words), passed=passed)))
        adopted = [line["id"] for line in self.told.said if line["kind"] == "ADOPT"]
        if adopted:
            step = next(one for one in every if one.key.endswith(f"-{adopted[0]}"))
            lines.append((step, self._word("next.adopted", n=len(adopted))))
        return [{"step": step.key, "said": said} for step, said in lines[:_NEXT]]


def _scripts_as_one(
    calls: Sequence[Mapping[str, Any]], runs: Mapping[str, Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """The calls with each script's own in its one. A script that was stopped never says so: it had
    ended once its agent went on to another call, at the last thing it is known to have done."""
    inner: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    outer: list[Mapping[str, Any]] = []
    for call in calls:
        (inner[call["parent_span_id"]] if call["parent_span_id"] in runs else outer).append(call)
    last = {call["conversation"]: call["started_us"] for call in outer}
    found: list[Mapping[str, Any]] = []
    for call in outer:
        began = call["started_us"]
        if (
            call["span_id"] in runs
            and call["ended_us"] is None
            and last[call["conversation"]] > began
        ):
            did = [one["ended_us"] or one["started_us"] for one in inner[call["span_id"]]]
            call = {**call, "ended_us": max([began, *did])}
        found.append(call)
    return found


def _lasted(step: _Step) -> int:
    return (step.ended or step.began) - step.began


def _gathered(
    groups: Iterable[tuple[str, list[Mapping[str, Any]]]],
) -> Iterable[tuple[str, list[Mapping[str, Any]]]]:
    """The steps, those of one command as one where they are many in a row."""
    for (does, _), run in groupby(groups, lambda one: (one[0], _operation(one[1][0]))):
        same = list(run)
        if does == "other" and len(same) >= _MANY:
            yield does, [call for _, calls in same for call in calls]
        else:
            yield from same


def _key(name: str) -> str:
    """A command's, a step's or a Task's name as the catalogue's keys spell it."""
    return name.replace(" ", "_").replace("-", "_").replace(".", "_")


def _said_at(line: Mapping[str, Any]) -> int:
    """When a word was said on the floor."""
    return round(datetime.fromisoformat(line["at"]).timestamp() * 1e6)


def _moment(at_us: int) -> str:
    return datetime.fromtimestamp(at_us / 1e6, UTC).isoformat()


def _figure(value: object) -> str:
    return f"{value:,}" if isinstance(value, int) else str(value)


def _numbered(words: Sequence[str | int]) -> str:
    """A message with the number of each fact it names in brackets."""
    return "".join(f"[{one}]" if isinstance(one, int) else one for one in words)


def _cut(text: str, at: int) -> tuple[str, bool]:
    """A text up to `at` characters, ended at a word, and whether anything was left out."""
    if len(text) <= at:
        return text, False
    return text[:at].rsplit(" ", 1)[0].rstrip(" ,.;:\uff0c\u3002\uff1b") + "\u2026", True


def _part(part: Mapping[str, Any], cut: bool) -> dict[str, Any]:
    """A part of a step; its text, or each of its findings', is cut where asked and says so."""
    if "findings" in part:
        return {"findings": [_part(one, cut) for one in part["findings"]]}
    if not cut or "text" not in part:
        return dict(part)
    text, short = _cut(part["text"], TEXT)
    return {**part, "text": text, "cut": short}


__all__ = ["FEWEST", "STEPS", "TEXT", "Lost", "ProcessPage", "Told", "Work", "lost_steps"]
