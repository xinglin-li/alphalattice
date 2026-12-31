"""Goals: what an agent is asked to achieve, the Host's record of it and its checked submission.

No numerical or execution authority (LAWS OP13): an agent's own goal mode runs a goal; the Host
keeps the declaration, records what the sessions bound to it did, and checks the submission
against that record, sealing it or naming each missing item.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, Self, cast
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from alphalattice.capabilities.causal_inputs.availability import information_available_at
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import project_asked_in
from alphalattice.capabilities.domain_contracts.sealing import (
    scoped_model_digest,
    seal_scoped_model,
)
from alphalattice.interface.local_application.cli_contract import (
    LARGE_LIST as LARGE_LIST,
)
from alphalattice.interface.local_application.cli_contract import (
    first_use_command as first_use_command,
)
from alphalattice.interface.local_application.cli_contract import (
    join,
    shell,
    worded,
)
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.interface.local_application.portfolio_request_fields.contracts import (
    EMBEDDED_OPERATION,
)
from alphalattice.interface.local_application.portfolio_research import (
    PersonConfirmation,
    decision_hash,
)
from alphalattice.interface.local_application.questions import (
    ANALYST_READS_QUESTION,
    BESIDE,
    DEPLOY_QUESTION,
    FIRST_USE_ANALYST_SCOPE,
    LIMITS_QUESTION,
    OPEN_AGAIN_QUESTION,
    REPLACES,
    AnalystReadLimit,
    analyst_subagent_minutes,
    one_agent_question,
    person_question,
    relayed_question,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import TERMINAL_SETUP_APP, agent_app, declared_host
from alphalattice.kernel.identity import BLAKE3_PATTERN, identity_blake3, tagged_blake3
from alphalattice.markets import market

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.history_file_research import ResearchTry


type ResearchStage = Literal[
    "DATA_FEATURES", "FACTOR_FOUNDATION", "ALPHA", "RISK", "PORTFOLIO", "EVIDENCE_CRO"
]
type GoalKind = Literal["RESEARCH", "DATA", "OPERATIONS", "REVIEW", "FIRST_USE", "TRYOUT"]


FirstUseList = Literal["nasdaq-100", "large"]
NASDAQ_100: Final = "nasdaq-100"
"""The list a first use starts on: the Nasdaq-100, with a strategy file the person can read."""


def is_first_use(kind: object) -> bool:
    """Whether a goal kind admits the first-use road and its delegation."""
    return kind == "FIRST_USE"


_ID = r"^[a-z][a-z0-9_-]{0,63}$"
_HASH = BLAKE3_PATTERN

FIRST_USE_HOURS: Final = 24
"""How long a first-use goal's delegation, or a trial's, lasts from its opening."""

GOAL_DELEGATIONS: Final = {"FIRST_USE": "first-use-goal", "TRYOUT": "tryout-goal"}
"""The goal kinds whose sentence delegates steps to its agent, with the name each records."""

_DELEGATED_OPENING: Final = {
    "FIRST_USE": "SET_NETWORK_UNDER_FIRST_USE_DELEGATION",
    "TRYOUT": "SET_NETWORK_UNDER_THE_TRIALS_DELEGATION",
}
"""The next action by which a plan offers each kind of goal the network's opening."""

_ASKS_FOR_TRIAL: Final = re.compile(
    r"(?:(?:please|yes|ok|okay|sure)[,.]? )*"
    r"(?:(?:i want|i would like|i'd like)(?: to (?:see|start|run|try|do|take))?"
    r"|(?:let's |let me |i want to |i'd like to )?"
    r"(?:(?:show|give|get) me|show|see|start|run|open|begin|do|try|take|continue|resume)) "
    r"(?:(?:a|an|the|your|my) )?(?:alphalattice )?(?:(?:five|5)[- ]minute )?(?:trial|tryout)"
    r"(?: of alphalattice)?(?:,? please)?[.!]*"
    r"|(?:(?:好的?|可以|行)[\uff0c,。 ]?)?(?:请|麻烦|帮我|给我|让我|我想要?|我要|先|来"
    r"|看|做|跑|试|运行|开始|打开|体验|继续)+(?:一下)?(?:[一这那]?[个次])?"
    r"(?: ?alphalattice ?的? ?)?(?:[五5] ?分钟的?)?试用(?:一下)?(?: ?alphalattice)?吧?"
    r"[\u3002\uff01.!]*",
    re.IGNORECASE,
)
"""The whole of a sentence that asks for the trial, in either language. A question, a no and a
sentence that says anything beside the request do not match."""


def asks_for_a_trial(sentence: str) -> bool:
    """Whether the person's sentence asks for the five-minute trial and says nothing else, which
    is what lets its agent take the trial's steps; any other sentence leaves them the person's."""
    said = " ".join(sentence.replace("\u2019", "'").split())
    return _ASKS_FOR_TRIAL.fullmatch(said.strip("\"'\u201c\u201d")) is not None


def goal_delegation(kind: str, goal_id: object) -> str:
    """The name a goal's delegation is recorded under: its kind's, and the goal."""
    return f"{GOAL_DELEGATIONS[kind]}:{goal_id}"


def by_goal_delegation(actor: str) -> bool:
    """Whether a recorded actor is a goal's delegation, not the person."""
    return actor.startswith(tuple(f"{name}:" for name in GOAL_DELEGATIONS.values()))


DAILY_NETWORK_ASK: Final = str(person_question("network.daily_updates")["words"])
"""The one line a first use asks at its start, word for word: the person's yes is theirs until
they say stop, which is relayed to `network set --enabled false`; the delegation ends with its
goal and never answers it."""

DAILY_ASK_ONE_AGENT: Final = str(one_agent_question("network.daily_updates")["words"])
"""The same line where the agent's app starts no helpers: it reads the filings itself."""

_ASKED_WITHOUT_THE_INDEX: Final = (
    "May AlphaLattice keep this workspace up to date until you say stop? Each day it downloads new "
    "market data and SEC filings, within 3 filings per company, 600 documents and 3 GB overall. "
    "Your agent reads the filings with up to three helpers, usually in under 10 minutes, on your "
    "own agent plan's usage. You can change any part by saying so, now or later. If you say no, "
    "this first use still finishes, asks before any helper reads, and no daily updates follow."
)
"""The question as the release before asked it: a yes to it covers no change of the index."""
DAILY_NETWORK_ASKS: Final = frozenset(
    {
        DAILY_NETWORK_ASK,
        DAILY_ASK_ONE_AGENT,
        _ASKED_WITHOUT_THE_INDEX,
        "May AlphaLattice keep this workspace's network on for your daily updates, to fetch new "
        "market data and SEC filings within the default budget (3 per issuer, 600 documents and "
        "3 GB overall), until you tell me to stop? Each use is recorded in the activity log and "
        "shown in the Workbench.",
    }
)
"""The question's words, and those an earlier release asked: a yes to any stands."""
INDEX_CHANGE_ASKS: Final = frozenset({DAILY_NETWORK_ASK, DAILY_ASK_ONE_AGENT})
"""The words whose yes covers the changes an index makes to its own companies."""

FIRST_USE_ASK_NOW: Final = (
    catalog_words()["first_use.ask_now_delegated"]["en"],
    DAILY_NETWORK_ASK,
)
"""What a first use answers at its start: its delegated steps, said in one line, and the one
question only the person answers; the client adds the relay's commands."""
FIRST_USE_ON_HOME: Final = catalog_words()["first_use.on_home"]["en"]
"""The same start while the open Workbench shows its questions: said in one line, never asked."""
WATCH_IN_WORKBENCH: Final = catalog_words()["first_use.watch_in_workbench"]["en"]
"""The first line a first use asks the lead to relay, with its Workbench link command."""

FIRST_USE_ANALYST_BUNDLES: Final = 512
"""The bundle ceiling the opening's answer covers, equal to one Evidence run's unit limit."""
FIRST_USE_ANALYST_MINUTES: Final = analyst_subagent_minutes(FIRST_USE_ANALYST_BUNDLES * 150_000)
"""The opening estimates 150,000 bytes per bundle before the review prepares its actual files.
A ceiling, never said to the person as what their review would take."""


def _who_reads(mode: str) -> tuple[tuple[str, ...], dict[str, Any]]:
    bundles = FIRST_USE_ANALYST_BUNDLES
    return (
        ("analyst-reads", "set", "--mode", mode, "--bundles", str(bundles)),
        {
            "operation": "ANALYST_READS_SET",
            "analyst_reads_mode": mode,
            "analyst_reads_bundles": bundles,
        },
    )


DAILY_REQUESTS: Final = (
    (
        ("evidence-consent", "set", "--per-issuer", "3"),
        {"operation": "EVIDENCE_CONSENT_SET", "evidence_documents_per_issuer": 3},
    ),
    _who_reads("SUBAGENTS"),
    (  # last: its record is what says the opening was answered, so a crash before it asks again
        ("network", "set", "--enabled", "true"),
        {"operation": "NETWORK_ACCESS_SET", "network_enabled": True},
    ),
    _who_reads("IN_SESSION"),
    (
        ("network", "set", "--enabled", "false"),
        {"operation": "NETWORK_ACCESS_SET", "network_enabled": False},
    ),
)


@cache
def daily_network_decisions() -> frozenset[str]:
    """The requests an answer to `DAILY_NETWORK_ASK` answers, each once; the Host takes no other.

    Hashed on the first relay rather than at import: validating them loads request families a
    Host start never reads.
    """
    return frozenset(decision_hash(r) for _words, r in DAILY_REQUESTS)


def one_answer_requests(code: str, issued: Mapping[str, Any]) -> frozenset[str]:
    """The requests a yes to an issued question is sent as, by decision hash, where they are
    several: the daily yes is the SEC budget, who reads the filings and the network, and a yes
    that keeps the reading with the agent is its one more. A question an earlier release issued
    named no helpers, so its yes is the budget and the network alone."""
    if code != "network.daily_updates":
        return frozenset()
    if one_agent_reads(issued):
        return frozenset(decision_hash(r) for r in yes_requests(code, issued))
    yes = (request for _words, request in DAILY_REQUESTS[:4])
    return frozenset(decision_hash(r) for r in yes if asks_who_reads(issued) or not _reads(r))


def yes_requests(code: str, issued: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    """The requests a yes to an issued question stands for, in the order they are recorded, where
    they are several: what the Host sends when that yes is relayed by its question alone."""
    if code != "network.daily_updates":
        return ()
    alone = one_agent_reads(issued)
    yes = (DAILY_REQUESTS[at][1] for at in ((0, 3, 2) if alone else (0, 1, 2)))
    return tuple(dict(each) for each in yes if asks_who_reads(issued) or not _reads(each))


def asks_who_reads(issued: Mapping[str, Any]) -> bool:
    """Whether an issued daily question asked who reads the filings; an earlier release's did
    not, and neither road grants it on that question's yes."""
    asked = {DAILY_NETWORK_ASK, _ASKED_WITHOUT_THE_INDEX}
    return issued.get("words") in asked or one_agent_reads(issued)


def one_agent_reads(issued: Mapping[str, Any]) -> bool:
    """Whether an issued daily question said that the agent reads the filings itself, since its
    app starts no helpers."""
    return bool(issued.get("words") == DAILY_ASK_ONE_AGENT)


def _reads(request: Mapping[str, Any]) -> bool:
    return bool(request["operation"] == "ANALYST_READS_SET")


_NETWORK_QUESTIONS: Final = (
    "network.workspace_access",
    "network.asked_prices",
    "network.daily_updates",
)

SETTING_QUESTIONS: Final[dict[str, tuple[str, ...]]] = dict.fromkeys(
    _NETWORK_QUESTIONS, _NETWORK_QUESTIONS
)
"""Per registered question about the workspace's network, every question about it: the network's
owner keeps only what is on, so the question keeps the answer, and a no to one is a no to them
all until the person acts on the network again. The daily committee's owner keeps its yes and its
no itself."""


def page_answers(code: str, question: Mapping[str, Any]) -> dict[str, tuple[dict[str, Any], ...]]:
    """Each choice the page offers for a registered question, with the requests that write it,
    in order; none for a question the page does not ask. The daily yes grants exactly the SEC
    budget its question names, whatever was granted before, then who reads the filings where
    its words asked that, and opens the network last. A no to the network sends none: it stays
    as it is and the question keeps the answer."""
    if code == ANALYST_READS_QUESTION:
        bundles = question.get("analyst_reads_bundles")
        return {
            mode: (
                {
                    "operation": "ANALYST_READS_SET",
                    "analyst_reads_mode": mode,
                    "analyst_reads_bundles": bundles,
                },
            )
            for mode in question["choices"]
            if bundles is not None
        }
    if code == DEPLOY_QUESTION:
        name = question["strategy_name"]
        yes = {"operation": "STRATEGY_DEPLOY", "strategy_name": name}
        goes = [choice for choice in question["choices"] if choice.startswith(REPLACES)]
        each: dict[str, tuple[dict[str, Any], ...]] = {
            choice: ({**yes, "strategy_replaced": choice.removeprefix(REPLACES)},)
            for choice in goes
        }
        if BESIDE in question["choices"]:
            each[BESIDE] = ({**yes, "strategy_beside": True},)
        return {**(each or {"approve": (yes,)}), "decline": ()}
    if code in {LIMITS_QUESTION, OPEN_AGAIN_QUESTION}:
        return {"approve": (dict(question["request"]),), "decline": ()}
    if code == "committee.daily":
        return {
            choice: ({"operation": "COMMITTEE_DAILY_SET", "committee_daily_enabled": enabled},)
            for choice, enabled in (("approve", True), ("decline", False))
        }
    budget, network = DAILY_REQUESTS[0][1], DAILY_REQUESTS[2][1]
    readers = DAILY_REQUESTS[3 if one_agent_reads(question) else 1][1]
    named = {"evidence_total_documents": 600, "evidence_total_bytes": 3_000_000_000}
    helpers = (dict(readers),) if asks_who_reads(question) else ()
    opens = {
        "network.daily_updates": ({**budget, **named}, *helpers, dict(network)),
        "network.workspace_access": (dict(network),),
        "network.asked_prices": (dict(network),),
    }.get(code)
    return {} if opens is None else {"approve": opens, "decline": ()}


_ANSWERED: Final = {"approve": "on_yes", "decline": "on_no"}


def whole_answers(question: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Each answer the person may give to an offered question, as the requests that relay it, in
    order and whole but for their own words (None): `on_yes`, `on_no`, or `on_` and the choice's
    name. A no that sets nothing, and a yes that is several requests, answer the question itself.
    None for a question the Host gave no id, unless it brings the one request a yes to it is
    (`request`): a no to it sends nothing."""
    issued, code = question.get("question_id"), str(question.get("code"))
    said: dict[str, Any] = {"words": None, "question": question.get("words")}
    if issued is None:
        own = question.get("request")
        return {} if code != "None" or own is None else {"on_yes": [{**own, _SAID: said}]}
    answers: dict[str, list[dict[str, Any]]] = {}
    several = yes_requests(code, question)  # the Host sends them in turn, on one answer to it
    for choice, clicked in page_answers(code, question).items():
        requests = () if several else clicked
        relay = {**said, "question_id": issued}
        told = {"operation": "DECISION_ANSWER", "decision_id": issued, "decision_answer": choice}
        answers[_ANSWERED.get(choice, f"on_{choice.lower()}")] = [
            {**each, _SAID: {**relay, "question_code": code}} for each in requests
        ] or [{**told, _SAID: relay}]
    return answers


_SAID: Final = "person_confirmation"


def relayed_choice(request: Any) -> str:
    """Whether a request that relays the person's answer says yes or no to its question."""
    if request.strategy_beside:
        return BESIDE
    if request.strategy_replaced is not None:
        return f"{REPLACES}{request.strategy_replaced}"
    no = request.network_enabled is False or request.committee_daily_enabled is False
    return "decline" if no else "approve"


_DAILY_RELAYS: Final = tuple(
    (
        *words,
        "--person-said",
        "<their words>",
        "--asked",
        DAILY_NETWORK_ASK,
        "--question-code",
        "network.daily_updates",
    )
    for words, _request in DAILY_REQUESTS
)
DAILY_NETWORK_RELAY: Final = _DAILY_RELAYS[:3]
"""The yes's requests as commands of their own, verbatim but its words, in order: the relay of a
question that carries no id, and of one an earlier release offered. Each names its question's
code, so the Host records the answer as that question's."""


def daily_reading_limit(goal: object) -> AnalystReadLimit:
    """What a yes to a first use's daily question covers of the reading: its own review and,
    since its words say so, later ones in the workspace within the same limits."""
    limits = FIRST_USE_ANALYST_BUNDLES, FIRST_USE_ANALYST_MINUTES
    return AnalystReadLimit(
        f"{FIRST_USE_ANALYST_SCOPE}:{goal}", *limits, standing=True, yields=True
    )


NOT_A_PERSON: Final = re.compile(
    r"\bno (?:person|human) is (?:here|present)\b|\b(?:person|human) is (?:not present|absent)\b"
    r"|\bwithout (?:a|the) person\b|\banswered yes as authori[sz]ed\b|\boperator rule\b"
    r"|^\s*<[^<>]+>\s*$",
    re.IGNORECASE,
)
"""Words that say no person gave them, as a run's operator rule wrote them, or the place an offered
call leaves for them (`<their words>`): they relay nothing.
Narrow on purpose: a person's own yes is never refused for its phrasing."""


_YES: Final = frozenset(
    [
        "yes",
        "yes please",
        "yep",
        "yeah",
        "ok",
        "okay",
        "sure",
        "go ahead",
        "please do",
        "agreed",
        "i agree",
        "是",
        "是的",
        "好",
        "好的",
        "可以",
        "行",
        "同意",
        "没问题",
    ]
)
_NO: Final = frozenset(
    [
        "no",
        "nope",
        "no thanks",
        "no thank you",
        "thanks",
        "don't",
        "do not",
        "please don't",
        "not now",
        "not yet",
        "never",
        "不",
        "不行",
        "不要",
        "不要了",
        "不用",
        "不用了",
        "不可以",
        "不能",
        "不好",
        "不同意",
        "别",
        "否",
        "拒绝",
        "先不要",
        "暂时不要",
        "算了",
    ]
)
"""The short replies that are a yes or a no and nothing else, in both languages."""


def plain_reply(words: str) -> str | None:
    """`approve` or `decline` where the whole of a person's reply is one of those short words, or
    several that agree; None for any other, whose meaning is the agent's to read."""
    said = re.split(r"[^\w' ]+", words.replace("\u2019", "'").casefold())
    parts = {" ".join(one.strip("' ").split()) for one in said} - {""}
    if parts <= _YES and parts:
        return "approve"
    return "decline" if parts <= _NO and parts - {"thanks"} else None


def _contradicts(request: Mapping[str, object], confirmation: PersonConfirmation) -> bool:
    """Whether a plain yes or no relays the other answer. A no relays nothing that is done or
    turned on. A yes turns something off only where the question was the agent's own, since a
    registered question asks whether to turn it on."""
    said = plain_reply(confirmation.words)
    if said is None or request.get("analyst_reads_mode") == "IN_SESSION":
        return False  # that the agent reads by itself is what a no to helpers says
    answer = request.get("decision_answer")
    off = any(key.endswith("_enabled") and value is False for key, value in request.items())
    declines = answer == "decline" or (answer is None and off)
    registered = confirmation.question_code or confirmation.question_id
    return not declines if said == "decline" else declines and bool(registered)


def persons_words(request: Mapping[str, object], confirmation: PersonConfirmation) -> str:
    """The decision the person's words were relayed for, whatever they were asked.

    Raises:
        ValueError: `person_confirmation.not_the_persons_words`, `.contradicts` or
            `.decision_mismatch`.
    """
    if NOT_A_PERSON.search(confirmation.words):
        raise ValueError("person_confirmation.not_the_persons_words")
    if _contradicts(request, confirmation):
        raise ValueError("person_confirmation.contradicts")
    decision = decision_hash(request)
    if confirmation.decision_hash != decision:
        raise ValueError("person_confirmation.decision_mismatch")
    return decision


def relayed_decision(request: Mapping[str, object], confirmation: PersonConfirmation) -> str:
    """The decision a relayed yes answers: the one it was bound to.

    For the daily question it is only one of its offered requests (`daily_network_decisions`),
    or the answer that sends none, whose owner takes only a no from an agent.

    Raises:
        ValueError: `person_confirmation.not_the_persons_words`, `.contradicts`,
            `.decision_mismatch`,
            `.beyond_its_question`, or the question's own refusal (`relayed_question`): a
            registered question's relay carries its registered words, never a paraphrase.
    """
    decision = persons_words(request, confirmation)
    relayed_question(str(request["operation"]), confirmation.question_code, confirmation.question)
    asks_daily = (
        confirmation.question == DAILY_NETWORK_ASK
        or confirmation.question_code == "network.daily_updates"
    )
    sends_none = request["operation"] == "DECISION_ANSWER"
    if asks_daily and not sends_none and decision not in daily_network_decisions():
        raise ValueError("person_confirmation.beyond_its_question")
    return decision


def opened_goal(
    answer: dict[str, Any],
    declaration: Mapping[str, Any] | None,
    *,
    daily_answered: bool = False,
    held_offline: str | None = None,
    one_agent: bool = False,
) -> dict[str, Any]:
    """Project a first use's one question while the person has not answered it: its daily
    updates, with who reads the filings, in the words of an app with `one_agent` where it is
    asked from one. With `held_offline`, why a yes would wait."""
    asks = answer.get("goal_id") and is_first_use((declaration or {}).get("kind"))
    if asks and not daily_answered:
        waits = {"yes_waits": held_offline} if held_offline else {}
        question = one_agent_question if one_agent else person_question
        answer["person_questions"] = [question("network.daily_updates") | waits]
    return answer


def delegated_network(answer: dict[str, Any], goal: str | None) -> dict[str, Any] | None:
    """The network request a first-use or trial plan delegates to this Goal, which its own flow
    sends: only the opening the plan offers under this Goal's delegation, never another."""
    access = (answer.get("source_access") or {}).get("network_access") or {}
    network = (access.get("next_requests") or {}).get("set")
    offered = access.get("next_action"), access.get("delegation")
    if offered in {
        (_DELEGATED_OPENING[k], goal_delegation(k, goal)) for k in GOAL_DELEGATIONS
    } and network == {"operation": "NETWORK_ACCESS_SET", "network_enabled": True}:
        return dict(network)
    return None


def delegated_downloads(plan: dict[str, Any], goal: str) -> tuple[dict[str, Any], ...]:
    """What a trial's own flow sends before its prices, while its goal delegates them: the
    network's opening where the plan offers it, and the default SEC budget. A plan that already
    offers its confirmation needs no opening; one that offers neither leaves both to the person."""
    consent = dict(DAILY_REQUESTS[0][1])
    if (network := delegated_network(plan, goal)) is not None:
        return network, consent
    return (consent,) if "confirm" in (plan.get("next_requests") or {}) else ()


FIRST_USE_LAUNCH: Final = catalog_words()["first_use.launch_terminal"]["en"]


def first_use_launch(host: object = None) -> str:
    """How the agent's app runs a first use's command: by its own file where these words do not
    name it."""
    app = agent_app(host)
    if host is None:
        return FIRST_USE_LAUNCH
    if message := app.behavior.first_use_launch_message:
        return str(worded(message))
    return f"{app.follow[0].upper()}{app.follow[1:]}."


def app_call(line: str) -> bool:
    """Whether a next step is the app's own call, as `Agent(...)`, by its form: no shell runs it."""
    return re.match(r"\w+\(", line) is not None


def launched(answer: dict[str, Any], host: object) -> None:
    """Say beside an answer's next command, where a shell runs it, how the app runs and waits."""
    if (line := answer.get("next_command")) and not app_call(line):
        answer["next_command_launch"] = first_use_launch(host)


FIRST_USE_ASK_FIRST: Final = (
    "Ask the person first_use.ask_now's one question now, printed whole, with AskUserQuestion; "
    "without that tool, write it. Asking needs no relay. When the reply comes, relay it, "
    "then run the command in the foreground (Bash timeout 600000). The Host prepares meanwhile."
)
"""The one step of an early answer that holds the opening's question, and what its reply starts."""
FIRST_USE_ON_HOME_NOW: Final = (
    "The opening's one question waits for the person on Overview in the open Workbench. Say so "
    "in one sentence, ask nothing here, and run the command now, in the foreground (Bash "
    "timeout 600000): it needs no reply."
)
"""The same early answer while the open Workbench shows the question."""


def first_use_ask(words: str, host: object) -> str:
    """An early answer's step, written with Claude Code's wait, with the reading app's own."""
    if (launch := first_use_launch(host)) == FIRST_USE_LAUNCH:
        return words
    return re.sub(r",? in the foreground \(Bash timeout 600000\)", "", words) + " " + launch


def first_use_begins(
    project: Path, workspace: Path | None = None, *, host: str | None = None
) -> dict[str, str]:
    """What a project with no recorded research workspace answers: its first use begins here.

    Args:
        project: The folder the agent opened.
        workspace: The workspace just started in it, else the guide's own name for a first one.
        host: The app of the session that reads it. A Codex one's review finishes in a folder it
            only reads.
    """
    begins = agent_app(host).behavior.first_use_message
    started = workspace or project / "workspaces" / "my-research"
    return {
        "detail": str(worded(begins)),
        "next_command": first_use_command(started, "<their exact sentence>", "<date>"),
        "next_command_launch": first_use_launch(host),
    }


def first_use_here(workspace: Path) -> dict[str, str]:
    """The same for the workspace a Host serves: of one that holds a project's questions alone, the
    first use begins in the project's own, which takes it over."""
    if (project := project_asked_in(workspace)) is not None:
        return first_use_begins(project)
    return first_use_begins(workspace.parent, workspace)


def _first_use_prompt(
    question: dict[str, Any],
    prefix: Sequence[str],
    vendor: str,
    folder: Mapping[str, str] | None,
) -> dict[str, Any]:
    """The opening's question, with tool options and the one command for each answer, which names
    the question by the id the Host issued it under: a yes sends what the question's words offer.
    What the person should know of their `folder` is said before its words.
    `yes_but` is the one more command of a yes that keeps the reading with the agent. A question
    without an id keeps the yes's own requests, in order."""
    issued = question.get("question_id")
    said = ("--person-said", "<their words>")

    def answers(choice: str) -> tuple[str, ...]:
        # A no changes no setting: this first use keeps the network its own delegation opened.
        asked = () if issued else ("--asked", question["words"])
        return "decision", "answer", "--decision", str(issued), "--answer", choice, *said, *asked

    you_read = (*DAILY_REQUESTS[3][0], *said, "--question-id", str(issued))
    options = (
        ("Yes, every day", "每天更新"),
        ("No, only this first use", "只做这一次"),
    )
    alone = one_agent_reads(question)
    details = (
        ("As described above", "按上面所说进行")
        if alone
        else ("Downloads and helpers as described", "按上面所说下载文件并使用助手"),
        ("Daily updates stay off", "不开启每日更新"),
    )

    def prompt(i: int, words: str) -> dict[str, Any]:
        if folder is not None:
            words = f"{folder[('en', 'zh-CN')[i]]} {words}"
        if agent_app(vendor).behavior.question_form == "described_choices":
            offered = [
                {"label": label[i], "description": detail[i]}
                for label, detail in zip(options, details, strict=True)
            ]
            return dict(header="Daily", question=words, multiSelect=False, options=offered)
        return {"title": words, "options": [label[i] for label in options]}

    def relays(*commands: tuple[str, ...]) -> list[list[str]]:
        return [[*prefix, *command] for command in commands]

    return {
        "kind": question["code"],
        "prompt": prompt(0, question["words"]),
        "prompt_zh": prompt(1, question["words_zh"]),
        "relay": [
            relays(answers("approve")) if issued else relays(*DAILY_NETWORK_RELAY),
            relays(answers("decline")),
        ],
        "yes_but": {}
        if alone
        else {"you_read_the_filings_yourself": relays(you_read if issued else _DAILY_RELAYS[3])[0]},
    }


def first_use_asks(
    prefix: Sequence[str],
    road: Iterable[tuple[str, Sequence[str], str]],
    questions: Iterable[dict[str, Any]] = (),
    *,
    roles: Mapping[str, tuple[str, ...]] | None = None,
    vendor: str = TERMINAL_SETUP_APP,
    plain: bool = False,
    folder: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Format the first-use road and the Host's questions, with any native role checks, or with
    the plain agents a session that lists no such roles starts. The questions an open Workbench
    shows on Overview are not asked in the conversation too: their prompts and relays serve only an
    answer the person gives there. A `folder` that goes with its task is told with the question, or
    among what is told first where the question is not asked here."""
    selected_shell = shell()
    watch = WATCH_IN_WORKBENCH.format(command=join([*prefix, "workbench", "link"], selected_shell))
    questions = list(questions)
    on_home = any(question.get("on_the_page") for question in questions)
    asked_here = None if on_home else folder
    prompts = [_first_use_prompt(one, prefix, vendor, asked_here) for one in questions]
    return {
        "road": [
            {
                "step": step,
                "command": join([*prefix, *words], selected_shell, native=True),
                "does": f"{does} {first_use_launch(vendor)}" if step == "prepare" else does,
                **(
                    {
                        "role_checkpoint": {
                            "required_roles": list(roles[step]),
                            "on_unavailable": "START_A_PLAIN_AGENT"
                            if plain
                            else "STOP_BEFORE_ROLE",
                            "detail": (
                                "This session's spawn_agent lists none of our roles: start each "
                                "as a plain agent, with the call in the `next_command` of the "
                                "answer that hands out its bundle."
                            )
                            if plain
                            else (
                                "Before dispatching a required role, check that spawn_agent "
                                'offers it and start it with fork_turns="none". If it is missing '
                                "or cannot start, stop here without filing its answer."
                            ),
                        }
                    }
                    if roles and step in roles
                    else {}
                ),
            }
            for step, words, does in road
        ],
        "before_first_use": [
            watch,
            FIRST_USE_ON_HOME
            if on_home
            else FIRST_USE_ASK_NOW[0]
            if questions
            else filled("first_use.evidence_setup_notice", {}, locale="en"),
            *(question["yes_waits"] for question in questions if "yes_waits" in question),
            *([folder["en"]] if folder is not None and (on_home or not questions) else []),
        ],
        "ask_now": [] if on_home else prompts,
        **({"if_answered_here": prompts} if on_home else {}),
        "person_questions": questions,
    }


class GoalContract(BaseModel):  # type: ignore[misc]
    """Frozen, closed-field base for a goal's records."""

    model_config = ConfigDict(extra="forbid", frozen=True)


def _distinct(values: tuple[Any, ...], field: str) -> None:
    names = [getattr(v, field) for v in values]
    if len(set(names)) != len(names):
        raise ValueError("goal.duplicate_identifier")


class GoalBudget(GoalContract):
    """Declared bounds, shown beside what was used; never a permission grant."""

    maximum_tasks: int = Field(ge=0, le=100)
    maximum_numerical_calls: int = Field(ge=0, le=1_000_000)
    maximum_model_calls: int = Field(ge=0, le=100)


class GoalCriterion(GoalContract):
    """One completion criterion: a sentence the submission answers with evidence."""

    criterion_id: str = Field(pattern=_ID)
    text: str = Field(min_length=1, max_length=600)


class GoalDeliverable(GoalContract):
    """A slot the submission fills with references."""

    deliverable_id: str = Field(pattern=_ID)
    kind: Literal["RESULT", "REPORT", "FINDINGS", "DECISION"]
    description: str = Field(min_length=1, max_length=600)
    required: bool = True


class GoalResearchDesign(GoalContract):
    """A research goal's design: its purpose, its comparison and the stages it must evidence."""

    purpose: Literal["NEW_RESEARCH", "EXISTING_RESULTS", "CONTINUATION"]
    comparison_design: str = Field(min_length=1, max_length=4000)
    required_stages: tuple[ResearchStage, ...] = Field(min_length=1, max_length=6)


class GoalStrategySearch(GoalContract):
    """The limits a research declares before it starts judging strategies."""

    versions: int = Field(strict=True, ge=1)
    lead_that_matters: float = Field(allow_inf_nan=False, description="Percentage points per year.")
    ends_when: str = Field(pattern=r"\S")
    names: tuple[Annotated[str, Field(pattern=r"\S")], ...] = Field(
        default=(), description="File names or hashes declared for judgment."
    )


@dataclass(frozen=True, slots=True)
class SearchReading:
    """A goal's current search beside the plan that stood before its first result."""

    plan: GoalStrategySearch
    declared: GoalStrategySearch | None
    first_result_seq: int | None
    tries: Sequence[ResearchTry]
    name_key: Callable[[str], str]
    version_keys: Mapping[str, str]
    entered_at: Mapping[str, int]
    named_versions: frozenset[str]

    def _keys(self, one: ResearchTry) -> set[str]:
        return {one.file} if one.search_name is None else {one.file, self.name_key(one.search_name)}

    def kind(
        self, one: ResearchTry
    ) -> Literal["named_beforehand", "before_any_result", "after_a_result"]:
        """Which timing the goal's own record establishes for this version."""
        version = self.version_keys[one.trial_id]
        if version in self.named_versions:
            return "named_beforehand"
        if self.first_result_seq is None or self.entered_at[version] <= self.first_result_seq:
            return "before_any_result"
        return "after_a_result"

    def account(self) -> dict[str, Any]:
        """The limits and the names still owed alongside the judgment."""
        judged = {name for one in self.tries if one.result for name in self._keys(one)}
        entered = len(self.entered_at)
        return {
            "versions": self.plan.versions,
            "versions_left": max(0, self.plan.versions - entered),
            "over_limit": max(0, entered - self.plan.versions),
            "lead_that_matters": self.plan.lead_that_matters,
            "ends_when": self.plan.ends_when,
            "owed": []
            if self.declared is None
            else [name for name in self.declared.names if self.name_key(name) not in judged],
            **(
                {"first_limit": self.declared.versions}
                if self.declared is not None and self.declared.versions != self.plan.versions
                else {}
            ),
        }

    def version(self, one: ResearchTry) -> dict[str, Any]:
        """The judged version's kind and the reason it entered beyond the limit."""
        said: dict[str, Any] = {} if one.result is None else {"version_kind": self.kind(one)}
        if one.search_overrun_reason is not None:
            said["overrun_reason"] = one.search_overrun_reason
        return said

    def choices(self) -> list[dict[str, str]]:
        """The completed judgments that can be named in the conclusion."""
        return [
            {"trial": one.trial_id, "file": one.search_name or one.label}
            for one in self.tries
            if one.result is not None
        ]

    def conclusion(self, chosen: str, language: Literal["en", "zh"]) -> dict[str, Any]:
        """Read the sentence and facts for this goal's selected try, or for none."""
        words = catalog_words()

        def say(key: str, **slots: Any) -> str:
            return words[f"strategy_judge.search_{key}"][
                "zh-CN" if language == "zh" else "en"
            ].format(**slots)

        if chosen == "none":
            return {"rests_on": chosen, "sentence": say("rests_on_none")}
        one = next((one for one in self.tries if one.trial_id == chosen and one.result), None)
        if one is None:
            return {}
        assert one.result is not None
        name = one.search_name or one.label
        kind = self.kind(one)
        threshold = (self.declared or self.plan).lead_that_matters
        lead = None if one.result.is_model else one.result.lead
        meets = None if lead is None else lead >= threshold / 100
        answer = "lead_unknown" if meets is None else "lead_met" if meets else "lead_missed"
        return {
            "rests_on": chosen,
            "file": name,
            "version_kind": kind,
            "lead_that_matters": threshold,
            "lead_yearly": lead,
            "meets_lead": meets,
            "sentence": say(
                "rests_on",
                file=name,
                kind=say(kind),
                comparing=say(answer, points=f"{threshold:g}"),
            ),
        }


def planned_search(
    latest: GoalStrategySearch,
    tries: Sequence[ResearchTry],
    declared_at: Callable[[int], GoalStrategySearch | None],
    name_key: Callable[[str], str],
    version_keys: Mapping[str, str],
) -> SearchReading:
    """The first result this goal held, ordering entry and result by the log's sequence."""
    first = min(
        (
            (max(one.asked_seq, one.ended_seq), max(one.asked_us, one.ended_us))
            for one in tries
            if one.result is not None and one.ended_seq is not None and one.ended_us is not None
        ),
        default=None,
    )
    declared = latest if first is None else declared_at(first[1] - 1)
    names = set() if declared is None else {name_key(name) for name in declared.names}
    entered_at: dict[str, int] = {}
    named_files: set[str] = set()
    first_by_file: dict[str, tuple[int, str]] = {}
    for one in tries:
        key = version_keys[one.trial_id]
        entered_at[key] = min(entered_at.get(key, one.asked_seq), one.asked_seq)
        if one.result is None or one.ended_seq is None:
            continue
        judged = (max(one.asked_seq, one.ended_seq), key)
        first_by_file[one.file] = min(first_by_file.get(one.file, judged), judged)
        if one.file in names or (
            one.search_name is not None and name_key(one.search_name) in names
        ):
            named_files.add(one.file)
    return SearchReading(
        latest,
        declared,
        None if first is None else first[0],
        tries,
        name_key,
        version_keys,
        entered_at,
        frozenset(first_by_file[file][1] for file in named_files),
    )


class GoalDeclaration(GoalContract):
    """What is to be achieved and what completes it, fixed per revision."""

    title: str = Field(min_length=1, max_length=180)
    objective: str = Field(min_length=1, max_length=2400)
    kind: GoalKind
    scope: str = Field(default="", max_length=4000)
    constraints: tuple[str, ...] = Field(default=(), max_length=30)
    criteria: tuple[GoalCriterion, ...] = Field(min_length=1, max_length=20)
    deliverables: tuple[GoalDeliverable, ...] = Field(default=(), max_length=20)
    budget: GoalBudget | None = None
    research: GoalResearchDesign | None = None
    search: GoalStrategySearch | None = Field(default=None, exclude_if=lambda given: given is None)
    parent_goal_id: UUID | None = None
    target_date: date | None = Field(
        default=None,
        description="The person's common XNYS/XNAS entry session, decided at the close before. "
        "Preparation refuses non-session dates; historical goals retain their date mapping.",
    )
    first_use_list: FirstUseList | None = Field(
        default=None,
        description="The list a first use starts on. The Host names it when the declaration does "
        "not; a first use that names none is older than the choice and holds the large list.",
    )

    @model_serializer(mode="wrap")  # type: ignore[untyped-decorator]
    def _serialize_later_fields(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Keep an absent date or list absent, so every goal sealed before the field keeps its
        hash."""
        serialized: dict[str, Any] = handler(self)
        for name in ("target_date", "first_use_list"):
            if getattr(self, name) is None:
                serialized.pop(name, None)
        return serialized

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def _consistent(self) -> Self:
        _distinct(self.criteria, "criterion_id")
        _distinct(self.deliverables, "deliverable_id")
        if self.research is not None and self.kind != "RESEARCH":
            raise ValueError("goal.research_design_needs_research_kind")
        if self.search is not None and self.kind != "RESEARCH":
            raise ValueError("goal.search_needs_research_kind")
        return self

    def intent(self) -> dict[str, Any]:
        """The declared intent without its display title."""
        return cast(dict[str, Any], self.model_dump(mode="json", exclude={"title"}))


DECLARATION_ENCODING: Final = 1
"""The version of `declaration_hash`'s byte form; a change to that form takes the next number."""


def declaration_hash(declaration: GoalDeclaration, opener: object) -> str:
    """Whether this opener already opened this declaration: the goal store's declaration index
    reads it for REUSED_EXACT. Its inputs are the declaration's typed fields, as the model
    serializes them (an absent date stays absent), and the opener's id: its agent session's
    fields, else the caller. Its form is `_typed`'s tagged binary encoding, version
    DECLARATION_ENCODING, never JSON text; the digest is BLAKE3's."""
    head = b"alphalattice.goal-declaration" + bytes(1) + DECLARATION_ENCODING.to_bytes(2, "big")
    body = _typed(declaration.model_dump(mode="python")) + _typed(opener)
    return tagged_blake3(identity_blake3(head + body))


def _typed(value: object) -> bytes:
    """One value as a type tag and its body, fixed-width or length-prefixed; a mapping's keys in
    order. Equal declarations make equal bytes: -0.0 is 0.0, as the model compares them."""
    if value is None:
        return b"N"
    if isinstance(value, bool):
        return b"T" if value else b"F"
    if isinstance(value, int):
        return b"I" + _sized(value.to_bytes((value.bit_length() + 8) // 8, "big", signed=True))
    if isinstance(value, float):
        return b"D" + struct.pack(">d", value + 0.0)
    if isinstance(value, str):
        return b"S" + _sized(value.encode())
    if isinstance(value, datetime):
        raise TypeError("goal.declaration_untyped: datetime")  # a declaration names dates only
    if isinstance(value, date):
        return b"A" + value.toordinal().to_bytes(4, "big")
    if isinstance(value, UUID):
        return b"U" + value.bytes
    if isinstance(value, Mapping):
        items = sorted(value.items())
        return b"O" + _count(items) + b"".join(_typed(k) + _typed(v) for k, v in items)
    if isinstance(value, list | tuple):
        return b"L" + _count(value) + b"".join(_typed(item) for item in value)
    raise TypeError(f"goal.declaration_untyped: {type(value).__name__}")


def _sized(body: bytes) -> bytes:
    return _count(body) + body


def _count(items: Sequence[object] | bytes) -> bytes:
    return len(items).to_bytes(4, "big")


def update_offers(update: object, named: date | None, task: object) -> dict[str, object]:
    """An activation's update offers: its status once admitted, else the update to plan.

    Under a first use the update keeps the goal's named date, which never changes, and a date no
    session reads offers none, since the latest session's update is not the goal's.
    """
    if task:
        return {"update_status": {"operation": "STATUS", "task_id": str(task)}}
    if named is None or not isinstance(update, dict):
        return {} if update is None else {"update": update}
    try:
        formation = str(target_sessions(named)["formation_session"])
    except ValueError:
        return {}
    return {"update": {**update, "observed_through": formation}}


NEW_RESEARCH_SCOPE: Final = (
    "Separate new research at the person's yes, beside the project's completed first use."
)
"""A first use's scope where the person asked for separate research: the one way past the
daily road a completed first use otherwise offers (`first-use prepare --new-research`)."""


def target_sessions(
    named: date,
    now: datetime | None = None,
    here: tzinfo | None = None,
    *,
    for_preparation: bool = False,
    held: bool = True,
) -> dict[str, object]:
    """The sessions a named date's positions stand on, and when their information is available.

    Asked during the US session for the next session's positions -- the usual case -- the data
    is not ready yet: the reading gives its time in New York exchange time, and in the reader's
    own time where that zone differs, and says the work goes on and finishes itself.

    Args:
        named: The date the person named.
        now: The clock the reading is told against; the current time when omitted.
        here: The reader's zone; the machine's when omitted.
        for_preparation: Check entry admission, using the Host's clock only when supplied.
        held: Whether the Host holds the update until then (a first use) or nothing runs until
            the plan is sent again (a daily plan).

    Returns:
        The named date, whether it is a session, the entry session (the first common XNYS/XNAS
        session on or after it) and the formation session before it, whose close is the
        information cutoff; when that session's data is available, whether it is now, and when
        it is not yet, the one line that says so with its time.

    Raises:
        ValueError: `first_use.date_outside_calendar` for a date the calendars do not plan.
    """
    # The calendars load only for a dated first use, never with every client command.

    from alphalattice.foundation.causal_outcomes.execution.readers import (
        planned_local_qa_schedule,
    )

    try:
        schedule = planned_local_qa_schedule(named - timedelta(days=14), named)
    except (ValueError, KeyError, LookupError, OverflowError) as error:
        raise ValueError("first_use.date_outside_calendar") from error
    point = next((p for p in schedule if p.entry_session >= named), None)
    if point is None:
        raise ValueError("first_use.date_outside_calendar")
    ready = information_available_at(point.formation_close_at)
    available = ready <= (now or utc_now())
    exchange, mine = ready.astimezone(market(None).zone), ready.astimezone(here)
    yours = (
        ""
        if mine.utcoffset() == exchange.utcoffset()
        else f" ({mine:%H:%M}{'' if mine.date() == exchange.date() else f' on {mine.date()}'} "
        "your time)"
    )
    reading: dict[str, object] = {
        "named_date": named.isoformat(),
        "named_is_session": point.entry_session == named,
        "entry_session": point.entry_session.isoformat(),
        "formation_session": point.formation_session.isoformat(),
        "information_cutoff_at": point.formation_close_at.isoformat(),
        "information_available_at": ready.isoformat(),
        "information_available": available,
        **(
            {}
            if available
            else {
                "reading": f"The {point.entry_session} positions are decided at the "
                f"{point.formation_session} close; its data is ready after about "
                f"{exchange:%H:%M} ET{yours}. "
                + (
                    "Preparing now: the Host finishes the update itself then, and your goal wait "
                    "wakes when it ends. If the Host is not running then, serving it again runs "
                    "the update at its start."
                    if held
                    else "Nothing runs before then: send the offered plan again after that time."
                )
            }
        ),
    }
    if for_preparation:
        code, nearest = None, None
        clock_date = None if now is None else now.astimezone(market(None).zone).date()
        if clock_date is not None and point.formation_session > clock_date:
            code = "first_use.date_after_clock"
            nearest = target_sessions(clock_date + timedelta(days=1), now)["entry_session"]
        elif (earliest := _earliest_entry(point.formation_session)) is not None:
            code, nearest = "first_use.date_before_history", earliest
        elif point.entry_session != named:
            code, nearest = "first_use.date_not_session", point.entry_session.isoformat()
        if code is not None:
            reading.update(
                status="REFUSED",
                failure_code=code,
                target_date=named.isoformat(),
                nearest_date=nearest,
            )
    return reading


def _earliest_entry(formation: date) -> str | None:
    """The first entry whose formation's ten-year history the calendars plan, when this
    formation's history would start before their first session; else nothing."""

    from alphalattice.capabilities.data.market_days import first_session  # lazy: calendar.
    from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (  # lazy: date.
        history_floor,
    )

    floor = first_session(market(None))
    if history_floor(formation) >= floor:
        return None
    named = date(floor.year + 10, floor.month, min(floor.day, 28))
    reading = target_sessions(named)
    while history_floor(date.fromisoformat(str(reading["formation_session"]))) < floor:
        named += timedelta(days=1)
        reading = target_sessions(named)
    return str(reading["entry_session"])


class GoalReferenceRequest(GoalContract):
    """A proposed link from a goal to an exact product read."""

    reference_id: str = Field(pattern=_ID)
    label: str = Field(min_length=1, max_length=180)
    stage: ResearchStage
    request: Annotated[dict[str, Any], EMBEDDED_OPERATION]


class GoalReference(GoalReferenceRequest):
    """A reference sealed with its identity and timing relationship."""

    identity: dict[str, Any]
    reference_hash: str = Field(pattern=_HASH)
    intent_relation: Literal[
        "QUESTION_RECORDED_BEFORE_TASK_ADMISSION", "POST_HOC", "NO_EXECUTION_TIME_PROOF"
    ]


class GoalFile(GoalContract):
    """A text file the agent hands in, kept by its content hash."""

    reference_id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=180)
    media_type: Literal["text/markdown", "text/plain", "application/json"]
    text: str = Field(min_length=1, max_length=200_000)


class GoalCriterionAnswer(GoalContract):
    """The agent's answer to one criterion, with the references that support it."""

    criterion_id: str = Field(pattern=_ID)
    answer: Literal["MET", "NOT_MET", "NOT_ASSESSED"]
    evidence: tuple[str, ...] = Field(default=(), max_length=32)
    note: str = Field(default="", max_length=2400)


class GoalDeliverableAnswer(GoalContract):
    """What fills one deliverable slot."""

    deliverable_id: str = Field(pattern=_ID)
    references: tuple[str, ...] = Field(min_length=1, max_length=32)


class GoalFinding(GoalContract):
    """One finding, with its evidence."""

    finding_id: str = Field(pattern=_ID)
    text: str = Field(min_length=1, max_length=2400)
    evidence: tuple[str, ...] = Field(default=(), max_length=32)


class GoalProblem(GoalContract):
    """What stayed unresolved, naming the Tasks that failed on the way."""

    problem_id: str = Field(pattern=_ID)
    text: str = Field(min_length=1, max_length=2400)
    task_ids: tuple[UUID, ...] = Field(default=(), max_length=64)


class GoalConsidered(GoalContract):
    """An idea that was weighed for the goal and not run."""

    idea: str = Field(min_length=1, max_length=110)
    why: str = Field(min_length=1, max_length=110, description="Why it was not run.")


class GoalSubject(GoalContract):
    """One thing a lesson is about, that later work on the same finds it by."""

    kind: str = Field(pattern=r"^[a-z][a-z_]{1,31}$", description="As instrument or factor.")
    name: str = Field(min_length=1, max_length=120)


MOST_TRIES: Final = 16
"""How many tries one lesson names."""


class GoalLesson(GoalContract):
    """One thing a goal taught, in a sentence, with the tries it rests on."""

    lesson: str = Field(min_length=1, max_length=240)
    tries: tuple[str, ...] = Field(
        default=(), max_length=MOST_TRIES, description="Their whole IDs."
    )
    about: tuple[GoalSubject, ...] = Field(default=(), max_length=16)


class GoalTaught(GoalContract):
    """What a goal taught the next one: its lessons, or that there was nothing new and why."""

    lessons: tuple[GoalLesson, ...] = Field(default=(), max_length=3)
    nothing_new: str | None = Field(
        default=None, pattern=r"\S", max_length=240, description="Why it taught nothing new."
    )


def _one_or_the_other(taught: GoalTaught) -> GoalTaught:
    if bool(taught.lessons) == (taught.nothing_new is not None):
        raise ValueError("goal.taught_lessons_or_nothing_new")
    return taught


class GoalSubmission(GoalContract):
    """The agent's completion: its judgment only (OP11); the Host adds the facts."""

    outcome: Literal["ACHIEVED", "PARTLY_ACHIEVED", "NOT_ACHIEVED"]
    summary: str = Field(min_length=1, max_length=4000)
    rests_on: UUID | Literal["none"] | None = Field(
        default=None,
        exclude_if=lambda given: given is None,
        description="The judged try this search's conclusion relies on, or 'none'.",
    )
    criteria: tuple[GoalCriterionAnswer, ...] = Field(min_length=1, max_length=20)
    deliverables: tuple[GoalDeliverableAnswer, ...] = Field(default=(), max_length=20)
    references: tuple[GoalReferenceRequest, ...] = Field(default=(), max_length=32)
    files: tuple[GoalFile, ...] = Field(default=(), max_length=10)
    findings: tuple[GoalFinding, ...] = Field(default=(), max_length=32)
    problems: tuple[GoalProblem, ...] = Field(default=(), max_length=32)
    follow_ups: tuple[str, ...] = Field(default=(), max_length=16)
    considered: tuple[GoalConsidered, ...] | None = Field(
        default=None,
        exclude_if=lambda given: given is None,  # so every goal sealed before it keeps its hash
        max_length=5,
        description="What was considered and not run, each with why; an empty list says that "
        "nothing was. A research goal says one or the other.",
    )
    taught: Annotated[GoalTaught, AfterValidator(_one_or_the_other)] | None = Field(
        default=None,
        exclude_if=lambda given: given is None,  # so every goal sealed before it keeps its hash
        description="What it taught the next goal: one to three lessons, or why nothing new. A "
        "research goal says one or the other, and it is recorded with the goal's end.",
    )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def _distinct_ids(self) -> Self:
        for values, field in (
            (self.criteria, "criterion_id"),
            (self.deliverables, "deliverable_id"),
            (self.references, "reference_id"),
            (self.files, "reference_id"),
            (self.findings, "finding_id"),
            (self.problems, "problem_id"),
        ):
            _distinct(values, field)
        return self


class GoalDirection(GoalContract):
    """Whether a research followed one of the person's directions it was handed."""

    direction: str = Field(pattern=r"^([0-9a-f-]{36}|[0-9a-f]{8})$", description="Its ID.")
    followed: bool
    why: str | None = Field(
        default=None, pattern=r"\S", max_length=240, description="Why it was not followed."
    )


def _says_why_not(direction: GoalDirection) -> GoalDirection:
    if not direction.followed and direction.why is None:
        raise ValueError("goal.direction_reason_required")
    return direction


class GoalEnding(GoalSubmission):
    """A submission as the agent sends it: what the goal's record keeps, and beside it what stays
    on this computer, since that record is exported and handed to others."""

    directions: tuple[Annotated[GoalDirection, AfterValidator(_says_why_not)], ...] | None = Field(
        default=None,
        exclude_if=lambda given: given is None,
        max_length=16,
        description="Whether it followed each direction of the person's its opening handed over, "
        "and why not. No export of the goal carries it.",
    )

    def kept(self) -> GoalSubmission:
        """What the goal's own record keeps of it."""
        held = self.model_dump(mode="json", exclude_unset=True, exclude={"directions"})
        kept: GoalSubmission = GoalSubmission.model_validate(held)
        return kept


class GoalStatement(GoalContract):
    """An attributed decision or conclusion with explicit evidence standing."""

    statement_id: str = Field(pattern=_ID)
    kind: Literal["DECISION", "CONCLUSION", "HYPOTHESIS", "PM_RESPONSE"]
    attribution: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=12000)
    evidence: tuple[str, ...] = Field(default=(), max_length=64)
    disposition: Literal["SUPPORTS", "DOES_NOT_SUPPORT", "INSUFFICIENT", "OPEN", "REJECTED"]
    responds_to: str | None = Field(default=None, max_length=64)

    def model_post_init(self, __context: Any) -> None:
        """A stated hypothesis begins open; its standing is recorded separately."""
        if self.kind == "HYPOTHESIS" and self.disposition != "OPEN":
            raise ValueError("goal.hypothesis_must_be_open")


# Only exact read selections can be evidence. Plans, lists, newest-result defaults,
# actor requests and current activation are deliberately not evidence references.
REFERENCE_OPERATIONS = {
    "EXPERIMENT_CONTROLS": ("DATA_FEATURES",),
    "DATA_UPDATE_READBACK": ("DATA_FEATURES",),
    "EXPERIMENT_READBACK": ("FACTOR_FOUNDATION", "ALPHA", "RISK", "PORTFOLIO"),
    "EXPERIMENT_ALPHA_COMPARE": ("ALPHA",),
    "EXPERIMENT_CURATION": ("FACTOR_FOUNDATION",),
    "EXPERIMENT_FOUNDATION_READBACK": ("FACTOR_FOUNDATION",),
    "EXPERIMENT_COMPARE": ("PORTFOLIO",),
    "EXPERIMENT_RISK_EXPORT": ("RISK",),
    "REPORT": ("PORTFOLIO",),
    "COMPARE": ("PORTFOLIO",),
    "EVIDENCE_CRO_EXPORT": ("EVIDENCE_CRO",),
    "COMMITTEE_READ": ("EVIDENCE_CRO",),
    "RESEARCH_UPDATE_READBACK": ("PORTFOLIO",),
    # A formula factor's trial and its review packet, each read exactly.
    "FEATURE_TRIAL_READBACK": ("DATA_FEATURES",),
    "FEATURE_REVIEW": ("DATA_FEATURES",),
    # What the goal's own research tried: its judged files and its studies.
    "EXPERIENCE_RESEARCH": ("ALPHA", "PORTFOLIO"),
}


_DECLARATION_TEMPLATE: dict[str, object] = {
    "title": "What the goal is called",
    "objective": "What is to be achieved, in one sentence.",
    "kind": "RESEARCH",
    "criteria": [{"criterion_id": "done", "text": "What completes it, in one sentence."}],
    "deliverables": [
        {
            "deliverable_id": "result",
            "kind": "RESULT",
            "description": "The exact result it delivers.",
        }
    ],
}


def _submission_grammar() -> dict[str, Any]:
    """The words a submission is checked in, short enough to show whole in a compact view.

    Returns:
        The reference id grammar, a problem's fields and each stage's admitted reads.
    """
    stage_reads: dict[str, list[str]] = {}
    for operation, stages in REFERENCE_OPERATIONS.items():
        for stage in stages:
            stage_reads.setdefault(stage, []).append(operation)
    (pattern,) = (m.pattern for m in GoalReferenceRequest.model_fields["reference_id"].metadata)
    return {
        "reference_id": f"{pattern}: an id of the goal's own, never a Task or result id; "
        "attach a stage's read under it first, or declare it in the submission's references.",
        "deliverable": str(worded("goal.delivery.default_slot")),
        "problem": {
            "problem_id": "An id in the reference_id grammar.",
            "text": "What stayed unresolved.",
            "task_ids": "The whole Task ids it accounts for (`goal show --view full`); a stop a "
            "later Task continued and finished needs none.",
        },
        "stage_reads": stage_reads,
    }


def goal_schema() -> dict[str, Any]:
    """The existing declaration and submission schema, composed beside its grammar."""
    return {
        "status": "AVAILABLE",
        "detail": worded("goal.schema.language"),
        "grammar": _submission_grammar(),
        "schemas": {
            "declaration": GoalDeclaration.model_json_schema(),
            "reference": GoalReferenceRequest.model_json_schema(),
            "statement": GoalStatement.model_json_schema(),
            "submission": GoalEnding.model_json_schema(),
        },
        "reference_operations": REFERENCE_OPERATIONS,
        "template": GoalDeclaration.model_validate(_DECLARATION_TEMPLATE).model_dump(
            mode="json", exclude_defaults=True
        ),
        "claim": "Contracts and declared budgets are not permission grants; the Host "
        "checks a submission against its own record, never the truth of its summary.",
    }


class GoalSession(GoalContract):
    """An agent session, as its vendor names it: provenance, never identity (ID6)."""

    vendor: Annotated[str, AfterValidator(declared_host)]
    session_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")


class GoalAcceptedAnswerContext(GoalContract):
    """The original Goal frozen at genuine first acceptance.

    The assignment fields read older contexts, when a lead's assignment
    message could close at acceptance; nothing writes them now.
    """

    goal_id: UUID | None
    assignment_packet_hash: str | None = Field(default=None, pattern=_HASH)
    assignment_diagnostic: (
        Literal["native_bridge.assignment_not_observed", "native_bridge.assignment_ambiguous"]
        | None
    ) = None

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def exact_or_missing(self) -> Self:
        """An exact captured packet and a missing-link diagnostic cannot both be asserted."""
        if self.assignment_packet_hash is not None and self.assignment_diagnostic is not None:
            raise ValueError("goal.assignment_closure_invalid")
        return self


class GoalAcceptedAnswerReceipt(GoalAcceptedAnswerContext):
    """An owner-resolved accepted answer link, never a public event's assertion.

    The scientific owner has already filed the answer and its Task. The original Goal is
    retained separately before optional observation; an absent old receipt stays unknown.
    It files the accepted answer under that Goal without claiming native authorship (OP13, ID7).
    """

    session: GoalSession
    task_id: UUID
    bundle_reference: str = Field(pattern=_HASH)
    answer_reference: str = Field(pattern=_HASH)
    bundle_role: Literal["ALPHA", "ANALYST", "CRO", "DATA", "FACTOR", "PORTFOLIO", "RISK"]
    verdict: Literal["ACCEPTED", "DONE"]


class GoalTaskFact(GoalContract):
    """One Task a bound session started, as Task Control holds it."""

    task_id: UUID
    kind: str = Field(min_length=1, max_length=200)
    state: str = Field(min_length=1, max_length=64)
    updated_at: datetime | None = Field(
        default=None, description="Task Control's canonical last-update time, when available."
    )
    continued_by: UUID | None = Field(
        default=None, description="The Task that continued this stop and succeeded, if one did."
    )

    @model_serializer(mode="wrap")  # type: ignore[untyped-decorator]
    def _serialize_available_update(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Keep an absent clock or continuation absent, preserving the sealed Goal shape."""
        serialized: dict[str, Any] = handler(self)
        for field in ("updated_at", "continued_by"):
            if getattr(self, field) is None:
                serialized.pop(field, None)
        return serialized

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def update_time_is_aware(self) -> Self:
        """A present Task Control update clock identifies an unambiguous instant."""
        if self.updated_at is not None and (
            self.updated_at.tzinfo is None or self.updated_at.utcoffset() is None
        ):
            raise ValueError("goal.task_updated_at_must_be_aware")
        return self


class GoalCompletion(GoalContract):
    """The Host's own facts when it sealed the goal: what the agent never writes."""

    checked_at: datetime
    sessions: tuple[GoalSession, ...] = Field(default=(), max_length=64)
    tasks: tuple[GoalTaskFact, ...] = Field(default=(), max_length=1000)
    request_count: int = Field(ge=0)


class Goal(GoalContract):
    """One immutable revision of a goal: its declaration, its attributed record and its end."""

    kind: Literal["Goal"] = "Goal"
    goal_id: UUID
    workspace_id: str
    parent_hash: str | None = Field(default=None, pattern=_HASH)
    revision: int = Field(ge=1)
    recorded_at: datetime
    intent_registered_at: datetime
    submitted_by: str
    change_reason: str = Field(min_length=1, max_length=2400)
    declaration: GoalDeclaration
    state: Literal["OPEN", "COMPLETE", "ABANDONED"] = "OPEN"
    references: tuple[GoalReference, ...] = Field(default=(), max_length=64)
    statements: tuple[GoalStatement, ...] = Field(default=(), max_length=64)
    submission: GoalSubmission | None = None
    completion: GoalCompletion | None = None
    goal_hash: str = Field(pattern=_HASH)

    def outcome(self) -> str:
        """Read this revision's sealed outcome or its earlier conclusion standing."""
        if self.submission is not None:
            return self.submission.outcome
        return (
            "ATTRIBUTED_CONCLUSION_RECORDED"
            if any(s.kind == "CONCLUSION" for s in self.statements)
            else "QUESTION_OPEN"
        )

    @classmethod
    def seal(cls, **values: Any) -> Self:
        """Seal a revision with the canonical hash of its payload."""
        return seal_scoped_model(cls, values, field="goal_hash", digest=canonical_hash)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def identity(self) -> Self:
        """Verify the revision's hash, clocks, identifiers and end."""
        if any(
            v.tzinfo is None or v.utcoffset() is None
            for v in (self.recorded_at, self.intent_registered_at)
        ):
            raise ValueError("goal.clock_invalid")
        if self.goal_hash != scoped_model_digest(self, "goal_hash", digest=canonical_hash):
            raise ValueError("goal.identity_mismatch")
        for values, field in (
            (self.references, "reference_id"),
            (self.statements, "statement_id"),
        ):
            _distinct(values, field)
        sealed = self.submission is not None and self.completion is not None
        if (self.state == "COMPLETE") != sealed:
            raise ValueError("goal.completion_inconsistent")
        return self
