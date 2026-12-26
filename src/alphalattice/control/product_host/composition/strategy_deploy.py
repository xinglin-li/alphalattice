"""`strategy deploy`: one question to the person, and on their yes the swap of what runs.

The question says what starts, what stops, from which session, what the daily schedule does and
what the strategy's own past shows. Those facts are its terms, and the Host keeps them on the
question it asked: a yes names that question, and where one of them has changed since, nothing
starts and the person is asked again. They are read once more under the workspace writer's gate
before any work, and the same write that starts the new strategy closes the one it replaces, so
a Host stopped at any moment comes back to one or the other, never to both or neither.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING, Annotated, Any, Final, Protocol
from uuid import UUID

from pydantic import ConfigDict, Field, TypeAdapter
from pydantic.dataclasses import dataclass

from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceTakeover,
)
from alphalattice.control.product_host.composition.strategy_activation import Record
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE
from alphalattice.interface.local_application.failure_codes import located_failure
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.questions import (
    DEPLOY_QUESTION,
    REPLACES,
    person_question,
)
from alphalattice.kernel.identity import BLAKE3_PATTERN

if TYPE_CHECKING:
    from .operation_route_families import WorkspaceOperationCall
    from .strategy_activation import _Book


@dataclass(frozen=True, config=ConfigDict(extra="forbid"))
class DeployTerms:
    """What a yes to one strategy is a yes to."""

    strategy: str
    version: Annotated[str, Field(pattern=BLAKE3_PATTERN)]
    """The strategy's own content: one changed since is another strategy."""
    book_task_id: str
    """The run whose last book opens it."""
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

    def document(self) -> dict[str, Any]:
        """The terms as the question keeps them."""
        kept: dict[str, Any] = _TERMS.dump_python(self, mode="json")
        return kept


_TERMS: Final = TypeAdapter(DeployTerms)


class _Host(Protocol):
    """What a start needs of the Host, whose operations load this module: so it names no class."""

    activations: Any
    automation: Any
    dispatcher: Any
    goals: Any
    research_updates: Any

    def admit_activation(
        self, book_task_id: UUID, bundle_directory: str | None, deployment: dict[str, Any]
    ) -> dict[str, Any]:
        """Admit the start of one saved book, in the place of what the person agreed goes."""


def deploy_terms(
    host: _Host, name: str, opened: _Book | None = None, *, asked: bool = False
) -> DeployTerms:
    """What putting a strategy to work would do now.

    Args:
        host: The workspace's operations.
        name: The strategy, as `strategy show` names it.
        opened: The book a start has already verified under the gate it holds.
        asked: Whether that start has asked there that no daily update is in its way.

    Raises:
        ValueError: No strategy has this name, it already runs, or its book cannot start it, by
            the start's own refusals.
    """
    activations = host.activations
    if activations is None:
        raise ValueError("strategy_activation.research_strategy_required")
    opening = activations.opening(name, opened, asked=asked)
    settings = host.automation.settings() if host.automation is not None else None
    return DeployTerms(
        strategy=name,
        version=opening.package_hash,
        book_task_id=str(opening.book_task_id),
        universe=opening.universe,
        decides_on=opening.decides_on,
        enters_on=opening.enters_on,
        closes_after=opening.closes_after,
        record=opening.record,
        since=opening.since,
        behind=opening.behind,
        replaces=tuple(each for each in activations.running() if each != name),
        schedule=settings.content_hash if settings is not None and settings.enabled else None,
        past={
            language: words.format(
                first=opening.first, last=opening.last, earned=f"{opening.earned:+.1%}"
            )
            for language, words in catalog_words()["strategy_deploy.past_of_a_book"].items()
        },
    )


_RECORD: Final[dict[Record, str]] = {
    "FIRST": "strategy_deploy.starts",
    "GOES_ON": "strategy_deploy.goes_on",
    "BEGINS_AGAIN": "strategy_deploy.begins_again",
}


def deploy_question(terms: DeployTerms, minutes: int | None = None) -> dict[str, Any]:
    """The one question on these terms, worded for this asking, with about how many minutes the
    missed sessions take where the workspace has an update to judge by. Where more than one
    strategy runs it asks which one goes, a choice each."""
    catalog = catalog_words()
    parts = (
        _RECORD[terms.record],
        *(
            ()
            if not terms.behind
            else ("strategy_deploy.catches_up",)
            if minutes is None
            else ("strategy_deploy.catches_up", "strategy_deploy.catches_up_minutes")
        ),
        "strategy_deploy.replaces_nothing"
        if not terms.replaces
        else "strategy_deploy.replaces"
        if len(terms.replaces) == 1
        else "strategy_deploy.replaces_one",
        "strategy_deploy.schedule_is_off"
        if not terms.schedule
        else "strategy_deploy.schedule_moves"
        if len(terms.replaces) < 2
        else "strategy_deploy.schedule_joins",
    )
    question = person_question(DEPLOY_QUESTION)

    def worded(language: str, asked: str) -> str:
        said = {
            "name": terms.strategy,
            "replaced": (", " if language == "en" else "、").join(terms.replaces),
            "universe": terms.universe,
            "decides_on": terms.decides_on.isoformat(),
            "enters_on": terms.enters_on.isoformat(),
            "since": terms.since.isoformat(),
            "sessions": terms.behind,
            "minutes": minutes,
        }
        between = " " if language == "en" else ""
        return between.join(
            (
                asked,
                *(catalog[part][language].format(**said) for part in parts),
                terms.past[language],
                catalog["strategy_deploy.nothing_else"][language],
            )
        )

    if len(terms.replaces) > 1:
        instead = catalog["strategy_deploy.in_place_of"]
        question["choices"] = {
            **{
                REPLACES + name: {lang: words.format(name=name) for lang, words in instead.items()}
                for name in terms.replaces
            },
            "NO": question["choices"]["NO"],
        }
    return question | {
        "words": worded("en", question["words"]),
        "words_zh": worded("zh-CN", question["words_zh"]),
        "strategy_name": terms.strategy,
        "terms": terms.document(),
    }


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
    terms = deploy_terms(host, agreed["terms"]["strategy"], opened, asked=True)
    if terms.document() != agreed["terms"]:
        raise ValueError("strategy_deploy.terms_changed")
    return ResearchWorkspaceTakeover(
        replaced=tuple(agreed["replaced"]),
        closes_after=terms.closes_after,
        schedule=terms.schedule,
        approved_at=agreed["approved_at"],
        relayed=agreed["relayed"],
    )


def route(call: WorkspaceOperationCall[_Host]) -> dict[str, Any]:
    """Ask the person to put a strategy to work, or start it on their yes to the same terms.

    A yes names the question it answers, by either road; the same request without one asks. A yes
    to terms that have moved starts nothing and is answered with the question as it stands now.
    """
    request, host = call.request, call.operations
    name, said = str(request.strategy_name), REQUEST_PROVENANCE.get()
    answers = None if said is None else said.answers
    try:
        terms = deploy_terms(host, name)
    except (ValueError, OSError, KeyError) as error:
        return refused(str(located_failure(error, "strategy_deploy.refused")["failure_code"]))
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
    if len(goes) > 1 or not set(goes) <= set(terms.replaces):
        return refused("strategy_deploy.which_goes")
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
        UUID(terms.book_task_id),
        request.bundle_directory,
        {
            "terms": terms.document(),
            "replaced": list(goes),
            "approved_at": at,
            "relayed": relayed,
        },
    )


def _minutes(host: _Host, terms: DeployTerms) -> int | None:
    updates = host.research_updates if terms.behind else None
    return None if updates is None else updates.expected_minutes(terms.behind)


__all__ = ["DeployTerms", "deploy_question", "deploy_terms", "route", "takeover"]
