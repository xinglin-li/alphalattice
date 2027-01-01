"""`strategy deploy`: one question to the person, and on their yes the swap of what runs.

It takes an installed strategy or a judged strategy file, by name (`strategy_file_start`); the
question, the yes and the swap are the same.

The question says what starts, what stops, from which session, what the daily schedule does and
what the strategy's own past shows. Those facts are its terms, and the Host keeps them on the
question it asked: a yes names that question, and where one of them has changed since, nothing
starts and the person is asked again. They are read once more under the workspace writer's gate
before any work, and the same write that starts the new strategy closes the one it replaces, so
a Host stopped at any moment comes back to one or the other, never to both or neither.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Annotated, Any, Final, Protocol
from uuid import UUID

from pydantic import ConfigDict, Field, TypeAdapter
from pydantic.dataclasses import dataclass

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceTakeover,
)
from alphalattice.control.product_host.composition.strategy_activation import (
    Record,
    StrategyActivation,
)
from alphalattice.control.product_host.composition.strategy_file_start import (
    FileHost,
    example_file,
    example_opening,
    file_opening,
    named_file,
)
from alphalattice.control.product_host.composition.strategy_judge_task import (
    enter_example,
    file_refused,
)
from alphalattice.control.task_control.strategy_authoring import EXAMPLE, example
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE
from alphalattice.interface.local_application.failure_codes import located_failure
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.interface.local_application.person_report import Language
from alphalattice.interface.local_application.questions import (
    BESIDE,
    DEPLOY_QUESTION,
    REPLACES,
    person_question,
)
from alphalattice.interface.local_application.strategy_page import strategy_name
from alphalattice.investment.portfolio_strategy_lab.application.file_day import DayList
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.kernel.telemetry import resolved_input

if TYPE_CHECKING:
    from .operation_route_families import WorkspaceOperationCall
    from .strategy_activation import _Book


@dataclass(frozen=True, config=ConfigDict(extra="forbid"))
class FileTerms:
    """What a yes to a judged strategy file is a yes to beside what any strategy's is."""

    title: str
    """What the question calls it: the name it gives itself."""
    runs_as: str
    """The name its record is kept under, its own for its exact bytes."""
    trial: str
    """The try it was judged under, whose run goes on to open it."""
    list_revision: Annotated[str, Field(pattern=BLAKE3_PATTERN)]
    """The names its list holds, by that version's hash: what its book opens on."""
    year: tuple[date, date] | None
    """The prices this yes opens, which it was not judged on: the session they come after, and
    the last of them."""
    judged_on: DayList | None = Field(default=None, exclude_if=lambda value: value is None)
    """What the list it names comes to today; None where it is the workspace's own."""
    opened: date | None = Field(default=None, exclude=True)
    """The day an earlier yes opened them. The question says it and it is no term: the start's
    own opening comes before the terms are read again."""
    seen: date | None = Field(default=None, exclude=True)
    """The last session of them another version of the file was shown, said as `opened` is."""


@dataclass(frozen=True, config=ConfigDict(extra="forbid"))
class DeployTerms:
    """What a yes to one strategy is a yes to. An installed strategy's keep the fields they had
    before a file could be asked about, so a yes given then is still read as it was."""

    strategy: str
    """The strategy or the file, as it was asked for."""
    version: Annotated[str, Field(pattern=BLAKE3_PATTERN)]
    """The strategy's own content: one changed since is another strategy."""
    book_task_id: str | None
    """The run whose last book opens it; None for a file."""
    universe: str
    decides_on: date
    """The first session it decides after, whose next open its first book is entered at."""
    enters_on: date
    closes_after: date
    """The last session what runs now decides, whose results still come in under its own name."""
    record: Record
    since: date
    """The last session its record, or for a new record its book, has decided."""
    behind: int
    """The sessions after it that are worked out afterwards, before its first in time."""
    replaces: tuple[str, ...]
    """What runs now: the one that goes, or, where more run, those the person chooses one of."""
    schedule: str | None
    """The daily schedule's setting that moves to it, by its hash; None where none is on."""
    past: dict[str, str]
    """The one line on its own past, in each language."""
    file: FileTerms | None = Field(default=None, exclude_if=lambda value: value is None)
    """What only a judged file's have."""
    called: dict[str, dict[str, str]] = Field(default_factory=dict, exclude=True)
    """What the question calls each that runs now, in each language; no term, as its id is one."""

    def document(self) -> dict[str, Any]:
        """The terms as the question keeps them."""
        kept: dict[str, Any] = _TERMS.dump_python(self, mode="json")
        return kept


_TERMS: Final = TypeAdapter(DeployTerms)


class _Host(FileHost, Protocol):
    """What a start needs of the Host, whose operations load this module: so it names no class."""

    automation: Any
    dispatcher: Any
    goals: Any
    research_updates: Any

    def admit_activation(
        self, book_task_id: UUID | None, bundle_directory: str | None, deployment: dict[str, Any]
    ) -> dict[str, Any]:
        """Admit the start of one saved book or of a judged file, which has none, in the place of
        what the person agreed goes."""


def deploy_terms(
    host: _Host,
    name: str,
    opened: _Book | None = None,
    *,
    asked: bool = False,
    first_use: bool = False,
) -> DeployTerms:
    """What putting a strategy to work would do now.

    Args:
        host: The workspace's operations.
        name: The strategy, as `strategy show` names it.
        opened: The book a start has already verified under the gate it holds.
        asked: Whether that start has asked there that no daily update is in its way.
        first_use: The start a first use delegates: its example, from cash, not judged yet.

    Raises:
        ValueError: No strategy has this name, it already runs, or its book or its judged run
            cannot start it, by the start's own refusals.
        StrategyRefused: The file is no strategy, or no check passed it as it stands.
    """
    activations = host.activations
    if activations is None:
        raise ValueError("strategy_activation.research_strategy_required")
    file = example_file() if first_use else named_file(host, name)
    opening = (
        example_opening(host, asked=asked)
        if first_use
        else activations.opening(name, opened, asked=asked)
        if file is None
        else file_opening(host, file, asked=asked)
    )
    own = name if file is None else file.runs_as
    said, slots = opening.past
    settings = host.automation.settings() if host.automation is not None else None
    replaces = tuple(each for each in activations.running() if each != own)
    return DeployTerms(
        strategy=name,
        version=opening.package_hash,
        book_task_id=None if opening.book_task_id is None else str(opening.book_task_id),
        universe=opening.universe,
        decides_on=opening.decides_on,
        enters_on=opening.enters_on,
        closes_after=opening.closes_after,
        record=opening.record,
        since=opening.since,
        behind=opening.behind,
        replaces=replaces,
        called=_called(activations, replaces),
        schedule=settings.content_hash if settings is not None and settings.enabled else None,
        past={
            "en": filled(said, slots, locale="en"),
            "zh-CN": catalog_words()[said]["zh-CN"].format(**slots),
        },
        file=None
        if file is None
        else FileTerms(
            title=file.strategy.name,
            runs_as=own,
            trial=str(opening.trial),
            list_revision=str(opening.list_revision),
            year=opening.year,
            judged_on=opening.judged_on,
            opened=opening.opened,
            seen=opening.seen,
        ),
    )


_RECORD: Final[dict[Record, str]] = {
    "FIRST": "strategy_deploy.starts",
    "GOES_ON": "strategy_deploy.goes_on",
    "BEGINS_AGAIN": "strategy_deploy.begins_again",
}


def _called(activations: StrategyActivation, running: Sequence[str]) -> dict[str, dict[str, str]]:
    """What a person knows each running strategy by, in each language: its own name, with its id
    where two have the same one."""
    names: dict[str, dict[str, str]] = {each: {} for each in running}
    own = activations.own_names() if running else {}
    languages: dict[str, Language] = {"en": "en", "zh-CN": "zh"}
    for locale, language in languages.items():
        said = {each: own.get(each) or strategy_name(each, language) for each in running}
        alike = Counter(said.values())
        for each, name in said.items():
            names[each][locale] = name if alike[name] == 1 or name == each else f"{name} ({each})"
    return names


def deploy_question(terms: DeployTerms, minutes: int | None = None) -> dict[str, Any]:
    """The one question on these terms, worded for this asking. Where more than one strategy runs
    it asks which one goes, a choice each; and a file may also run beside what runs, which is one
    choice more.

    Args:
        terms: What a yes is a yes to.
        minutes: About how long the missed sessions take, where an update here tells.
    """
    catalog, file = catalog_words(), terms.file
    judged_on = None if file is None else file.judged_on
    beside = file is not None and bool(terms.replaces)
    year, opened = (None, None) if file is None else (file.year, file.opened)
    parts = (
        "strategy_deploy.begins_again_from_its_judgement"
        if terms.record == "BEGINS_AGAIN" and file is not None
        else _RECORD[terms.record],
        *(() if judged_on is None else _said_of(judged_on)),
        *(
            ()
            if not terms.behind
            else ("strategy_deploy.catches_up",)
            if minutes is None
            else ("strategy_deploy.catches_up", "strategy_deploy.catches_up_minutes")
        ),
        *(
            ()
            if year is None
            else ("strategy_deploy.opens_the_year",)
            if opened is None
            else ("strategy_deploy.the_year_is_open",)
        ),
        *(
            ()
            if year is None or file is None or file.seen is None
            else ("strategy_deploy.the_year_was_seen",)
        ),
        "strategy_deploy.replaces_nothing"
        if not terms.replaces
        else "strategy_deploy.replaces_or_beside"
        if beside
        else "strategy_deploy.replaces"
        if len(terms.replaces) == 1
        else "strategy_deploy.replaces_one",
        "strategy_deploy.schedule_is_off"
        if not terms.schedule
        else "strategy_deploy.schedule_moves"
        if len(terms.replaces) < 2 and not beside
        else "strategy_deploy.schedule_joins",
        *(("strategy_deploy.schedule_may_leave_out",) if terms.schedule and beside else ()),
    )
    question = person_question(DEPLOY_QUESTION)

    def worded(language: str, asked: str) -> str:
        said = {
            "name": terms.strategy if file is None else file.title,
            "replaced": (", " if language == "en" else "、").join(
                terms.called[each][language] for each in terms.replaces
            ),
            "universe": terms.universe,
            "decides_on": terms.decides_on.isoformat(),
            "enters_on": terms.enters_on.isoformat(),
            "since": terms.since.isoformat(),
            "sessions": terms.behind,
            "minutes": minutes,
            "after": year and year[0].isoformat(),
            "through": year and year[1].isoformat(),
            "opened": opened and opened.isoformat(),
            "seen": file and file.seen and file.seen.isoformat(),
        }
        if judged_on is not None:
            out = sorted({*judged_on.not_held, *judged_on.lacking})
            said |= {
                "companies": judged_on.companies,
                "held": judged_on.held,
                "told": judged_on.told and judged_on.told.isoformat(),
                "missing": (", " if language == "en" else "、").join(out),
            }
        between = " " if language == "en" else ""
        return between.join(
            (
                asked,
                *(
                    filled(part, said, locale="en")
                    if language == "en"
                    else catalog[part][language].format(**said)
                    for part in parts
                ),
                terms.past[language],
                catalog["strategy_deploy.nothing_else"][language],
            )
        )

    if len(terms.replaces) > 1 or beside:
        instead = catalog["strategy_deploy.in_place_of"]
        question["choices"] = {
            **{
                REPLACES + each: {
                    locale: words.format(name=terms.called[each][locale])
                    for locale, words in instead.items()
                }
                for each in terms.replaces
            },
            **({BESIDE: dict(catalog["strategy_deploy.beside"])} if beside else {}),
            "NO": question["choices"]["NO"],
        }
    return question | {
        "words": worded("en", question["words"]),
        "words_zh": worded("zh-CN", question["words_zh"]),
        "strategy_name": terms.strategy,
        "terms": terms.document(),
    }


def _said_of(judged_on: DayList) -> tuple[str, ...]:
    """What the question says of a list of a file's own: how many companies it is, how many of
    them are held, of which day an index is, and who stays out."""
    return (
        "strategy_deploy.list_today",
        *(() if judged_on.told is None else ("strategy_deploy.list_told",)),
        *(("strategy_deploy.list_left_out",) if judged_on.not_held or judged_on.lacking else ()),
    )


def takeover(
    host: _Host, agreed: Mapping[str, Any], opened: _Book | None = None
) -> ResearchWorkspaceTakeover:
    """What the person's yes lets the start take over, read again under the writer's gate.

    Args:
        host: The workspace's operations.
        agreed: The yes as its Task keeps it: the terms, and when and how it was given.
        opened: The book the start has verified there; None where it goes on in its own record.

    Raises:
        ValueError: `strategy_deploy.terms_changed`: one of the terms is not what they agreed to.
    """
    delegation = agreed.get("delegation")
    terms = deploy_terms(
        host, agreed["terms"]["strategy"], opened, asked=True, first_use=delegation is not None
    )
    if terms.document() != agreed["terms"]:
        raise ValueError("strategy_deploy.terms_changed")
    return ResearchWorkspaceTakeover(
        replaced=tuple(agreed["replaced"]),
        closes_after=terms.closes_after,
        schedule=None if agreed.get("off_schedule") else terms.schedule,
        approved_at=agreed["approved_at"],
        relayed=agreed["relayed"],
        delegation=delegation,
    )


def _started_by_first_use(host: _Host, request: Any, delegation: str) -> dict[str, Any]:
    """Start the example a first use begins with, whose sentence is the person's yes to it. Its
    idea and its chance are entered in the workspace's history first."""
    enter_example(host.workspace_session.workspace, example())
    terms = deploy_terms(host, EXAMPLE, first_use=True)
    resolved_input("strategy_name", EXAMPLE, terms.strategy)
    return host.admit_activation(
        None,
        request.bundle_directory,
        {
            "terms": terms.document(),
            "replaced": [],
            "approved_at": host.dispatcher.clock().isoformat(),
            "relayed": None,
            "delegation": delegation,
        },
    )


def route(call: WorkspaceOperationCall[_Host]) -> dict[str, Any]:
    """Ask the person to put a strategy to work, or start it on their yes to the same terms.

    A yes names the question it answers, by either road; the same request without one asks. A yes
    to terms that have moved starts nothing and is answered with the question as it stands now.
    An open first use on the Nasdaq-100 has said yes to one start, its example where nothing has
    run yet, and is not asked.
    """
    request, host = call.request, call.operations
    name, said = str(request.strategy_name), REQUEST_PROVENANCE.get()
    answers = None if said is None else said.answers
    delegation = None if said is None else said.delegation
    begins = delegation is not None and answers is None and name == EXAMPLE and _unused(host)
    try:
        if begins:
            return _started_by_first_use(host, request, str(delegation))
        terms = deploy_terms(host, name)
        resolved_input("strategy_name", name, terms.strategy)
    except StrategyRefused as error:
        return file_refused(error, name)
    except (DataError, ValueError, OSError, KeyError) as error:
        answer = refused(str(located_failure(error, "strategy_deploy.refused")["failure_code"]))
        return answer | ({"detail": error.failure.message} if isinstance(error, DataError) else {})
    asked = next(iter(host.goals.store.decisions.asked(answers)), None) if answers else None
    if asked is None or said is None or asked.request.get("terms") != terms.document():
        return {
            **(
                {"status": "PERSON_DECISION_REQUIRED"}
                if asked is None
                else refused("strategy_deploy.terms_changed")
            ),
            "strategy_name": name,
            "terms": terms.document(),
            "person_questions": [deploy_question(terms, _minutes(host, terms))],
        }
    chosen = request.strategy_replaced
    goes = terms.replaces if chosen is None else (chosen,)
    if request.strategy_beside:
        if chosen is not None:  # one goes, or none does
            return refused("strategy_deploy.which_goes")
        goes = ()
    elif request.strategy_off_schedule:  # the schedule goes on without it as it stood before
        return refused("strategy_deploy.off_schedule_beside")
    if len(goes) > 1 or not set(goes) <= set(terms.replaces):
        return refused("strategy_deploy.which_goes")
    if chosen is not None:
        resolved_input("strategy_replaced", chosen, chosen)
    at, words = host.dispatcher.clock().isoformat(), request.person_confirmation
    relayed = (
        None
        if words is None
        else {
            "question": str(asked.request["words"]),
            "shown": str(words.shown or asked.request["words"]),
            "words": words.words,
            "relayed_at": at,
            "agent_vendor": str(said.vendor),
            "agent_session": str(said.session),
        }
    )
    return host.admit_activation(
        None if terms.book_task_id is None else UUID(terms.book_task_id),
        request.bundle_directory,
        {
            "terms": terms.document(),
            "replaced": list(goes),
            "approved_at": at,
            "relayed": relayed,
            **({"off_schedule": True} if request.strategy_off_schedule else {}),
        },
    )


def _unused(host: _Host) -> bool:
    """Whether no strategy runs or closes here, nor ever did."""
    return host.activations is not None and not host.activations.manifest().decision_updates


def _minutes(host: _Host, terms: DeployTerms) -> int | None:
    updates = host.research_updates if terms.behind else None
    return None if updates is None else updates.expected_minutes(terms.behind)


__all__ = ["DeployTerms", "deploy_question", "deploy_terms", "route", "takeover"]
