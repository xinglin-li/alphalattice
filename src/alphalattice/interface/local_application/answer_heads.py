"""The head of an answer an agent acts on: what it needs, first and whole.

Each command of `HEADS` prints its step in the names the answer gives it: where it stands with its
sentence, the words the person is asked, the one next command as it is run, what stopped it, then
the facts its row names. Every other part is named by the path `--section` reads it by.

A command added here keeps the same rules:

- The head stands within `HEAD_BYTES` and the whole print, its progress lines with it, under
  `PRINT_BYTES`, whatever the answer holds.
- The words for the person and the next command are never cut. One that does not fit the head stands
  whole right after it; one too long even for the whole print is named by its path.
- Templates of one choice, as a verdict's outcomes or the members' bundles, stand as one.
- Names too many for the print give way to the part that holds them, in the end to `data`, the
  whole answer.
- `committee wait` alone prints past the bound: the floor's messages addressed to its reader
  (`for_you`) are what it waited for, so they stand whole, up to `MESSAGE_BYTES` together.
- A command run again answers the same, a write among them joining the work it already sent, so
  `--section` on it reads each part named. An answer nothing reads a second time says so
  (`kept_by`), and only that one is saved unasked.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterator, Mapping
from typing import Any, Final, Literal, NamedTuple

from alphalattice.interface.local_application.cli_contract import outcome_of, task_runs

HEAD_BYTES: Final = 1_500
"""What the step and its facts print at most."""
PRINT_BYTES: Final = 4_000
"""What one of these commands prints at most, its progress lines and its answer together."""
MESSAGE_BYTES: Final = 12_000
"""What the floor's messages one wait delivers print at most beside that."""
WHOLE: Final = "data"
"""The path of the whole answer, by the envelope's own name for it."""


class Head(NamedTuple):
    """One command's row: at most eight facts by their paths in the answer, and the offers of a
    step it owes, or of a way back, in the order they are held while the print has room.

    ``kept_by`` marks an answer no command reads a second time, by the path of the id its one file
    in the workspace's `output/answers` is named by: a goal is submitted once, and a first use goes
    on with its work each time it runs. Its next answer is written over it."""

    facts: tuple[str, ...]
    leads: tuple[str, ...] = ()
    kept_by: str = ""


_COMPLETION: Final = "next_requests.complete.goal_submission"
_TASK: Final = Head(
    (
        "lifecycle",
        "current_stage",
        "verified_stage_count",
        "total_stage_count",
        "wait_event.event",
        "latest_failure_code",
        "last_activity_at",
        "progress",
    ),
    ("wait", "issues", "resume"),
)
HEADS: Final[Mapping[tuple[str, str], Head]] = {
    ("first-use", "prepare"): Head(
        (
            "first_use.stopped_at",
            "first_use.strategy_package_id",
            "current_stage",
            "first_use.stop",
            "checkpoint.cro_bundle",
            "checkpoint.analyst_packs",
            "first_use.date",
        ),
        ("activity", "run"),
        kept_by="first_use.date.named_date",
    ),
    ("road", "run"): Head(
        (
            "step",
            "answers_received",
            "answers_awaited",
            "running_task_id",
            "stalled_at",
            "checkpoint.cro_bundle",
            "checkpoint.analyst_packs",
            _COMPLETION,
        ),
        ("relay", "report", "complete", "committee", "run"),
    ),
    ("research-update", "show"): Head(
        (
            "schedule.entry_session",
            "schedule.formation_session",
            "filings_read_to",
            "update.claim",
            "review_standing.status",
            "summary",
            "committee_context.verdict",
            _COMPLETION,
        ),
        ("complete", "committee_report", "published_review", "review", "plan"),
    ),
    ("research-update", "plan"): Head(
        (
            "positions_for",
            "work",
            "source_access",
            "cached",
            "limitation",
            "resource_estimate.wall_seconds",
            "resource_estimate.wall_status",
            "resource_estimate.peak_memory_bytes",
        ),
        ("run",),
    ),
    ("research-update", "run"): _TASK,
    ("goal", "submit"): Head(
        (
            "state",
            "outcome",
            "goal_hash",
            "missing",
            "fields",
            "reasons",
            "open_assignments",
            _COMPLETION,
        ),
        ("complete", "schema", "experience", "export"),
        kept_by="goal_id",
    ),
    ("goal", "show"): Head(
        (
            "state",
            "outcome",
            "goal_hash",
            "evidence_verification",
            "gaps",
            "open_choices",
            "goal.declaration.objective",
            _COMPLETION,
        ),
        ("complete", "take", "export"),
    ),
    ("review", "continue"): Head(
        (
            "answers_received",
            "answers_awaited",
            "remaining_bundles",
            "evidence.disposition",
            "checkpoint.cro_bundle",
            "evidence.coverage",
            "evidence.reasons",
            _COMPLETION,
        ),
        ("relay", "report", "complete", "committee", "run"),
    ),
    ("committee", "open"): Head(
        ("pm_key", "stage", "points", "pm_route"),
        ("bundle:ALPHA", "stance"),
    ),
    ("committee", "wait"): Head(
        (
            "waiting_on",
            "for_you",
            "settled",
            "stances_in",
            "message_count",
            "discussion_closes_at",
            "standing_dissents",
            "person_items",
        ),
        ("wait",),
    ),
    ("activity", "wait"): _TASK,
    ("task", "show"): _TASK,
}
"""The commands whose answers the recorded runs read most, each with the facts their agents took
from its answer by a script."""

ASKS: Final = ("first_use.ask_now", "checkpoint.ask_now", "ask_now")
"""Where an answer holds what the person is asked, its own first."""
_STEP: Final = ("status", "next_action", "detail")
_OFFERED: Final = ("next_requests", "next_templates")
"""The parts of an answer whose members are each an offer of its own."""
_OFFERS: Final = ("next_command", "next_commands", "next_templates", "next_requests", "next_left")
_STOP: Final = (
    "failure_code",
    "configuration_field",
    "configuration_file",
    "wait_status",
    "retry_after_at",
)
_ALWAYS: Final = ("status", "detail", "failure_code", "next_requests", "next_commands")
"""What every envelope holds, null where an answer has none."""
_GIVES_WAY: Final = ("context", "titles")
"""What the envelope says beside the answer, which gives way first."""
_FOR_THE_PERSON: Final = ("report_page", "person_review", "workbench")


def size(value: object) -> int:
    """The bytes a value prints as in the command's JSON."""
    return len(json.dumps(value, default=str))


def at(body: Mapping[str, Any], path: str) -> Any:
    """The part of an answer at a dotted path of its keys, or None."""
    value: Any = body
    for part in path.split("."):
        value = value.get(part) if isinstance(value, Mapping) else None
    return value


def _put(shown: dict[str, Any], path: str, value: object) -> None:
    *above, last = path.split(".")
    for part in above:
        shown = shown.setdefault(part, {})
    shown[last] = value


def asked(body: Mapping[str, Any], language: Literal["en", "zh"]) -> tuple[str, list[Any]]:
    """What the person is asked now: its path, and the words alone in the person's language."""
    for path in ASKS:
        if asks := at(body, path):
            other = "prompt" if language == "zh" else "prompt_zh"
            return path, [
                {
                    key: ask[key]
                    for key in ("kind", "prompt", "prompt_zh")
                    if key in ask and not (key == other and {"prompt", "prompt_zh"} <= set(ask))
                }
                if isinstance(ask, Mapping)
                else ask
                for ask in asks
            ]
    return "", []


def leaves_open(answer: Mapping[str, Any], body: Mapping[str, Any]) -> bool:
    """Whether an answer that succeeded owes no step: what may follow is its reader's choice, so
    it is held as it is printed, by name, and nothing goes before another for what it is. One
    that offers the wait for what it began is not open: the rest is there once that has ended."""
    if answer.get("failure_code") or answer.get("next_action") or body.get("next_action"):
        return False
    if any("wait" in (answer.get(key) or ()) for key in ("next_commands", "next_requests")):
        return False
    return (answer.get("outcome") or outcome_of({**body})) in {"OK", "PENDING"}


def _ways(
    answer: Mapping[str, Any], body: Mapping[str, Any], head: Head, *, choice: bool
) -> list[tuple[str, str, Any]]:
    """The offers of the answer, each one's key, its name and what it prints: by name where they
    are a ``choice`` (`leaves_open`), else the one an owed step sends first, and before any the
    wait of a Task that runs. The road's run comes last where it waits on a condition, or on the
    step a blocked Task owes first. A way back the client gives as plain lines has no name."""
    if line := answer.get("next_command"):
        return [("next_command", "", line)]
    if isinstance(lines := answer.get("next_commands"), list):
        return [("next_commands", "", lines)]
    ways = [
        (key, name, offer)
        for key in ("next_commands", "next_templates", "next_requests")
        for name, offer in (answer.get(key) or {}).items()
        if not (isinstance(offer, Mapping) and "mcp_tool" in offer)
    ]
    leads = () if choice else head.leads
    order = {name: at for at, name in enumerate(leads)}
    if task_runs({**body}):
        order["wait"] = -1
    if "run" in (answer.get("next_templates") or {}) or (
        at(answer, "data.checkpoint.lifecycle") == "BLOCKED"
    ):
        order["run"] = len(leads) + 1
    # Stable: past its leads an answer's offers keep the owner's order.
    return sorted(ways, key=lambda way: (order.get(way[1], len(leads)), way[1] if choice else ""))


def _of_one_choice(ways: list[tuple[str, str, Any]]) -> tuple[dict[str, Any], set[str]]:
    """The next offer by its name, and the names it stands for: templates that differ by their
    name's last word alone, as a verdict's outcomes do, are one with those words to choose from,
    since the first of them alone would read as the answer's own choice."""
    key, name, offer = ways[0]
    choice = name.rpartition(":")[0]
    same = {way: line for part, way, line in ways if part == key and way.startswith(f"{choice}:")}
    if key == "next_templates" and choice and len(same) > 1:
        words = "|".join(way.rpartition(":")[2] for way in same)
        forms = {
            json.dumps(line).replace(way.rpartition(":")[2], f"<{words}>")
            for way, line in same.items()
        }
        if len(forms) == 1:
            line = json.loads(forms.pop())
            line = {**line, "choose": [*(line.get("choose") or ()), words]}
            return {f"{choice}:<{words}>": line}, set(same)
    return {name: offer}, {name}


def _weigh(
    value: Any,
    path: str,
    wanted: Collection[str],
    sizes: dict[str, int],
    measure: Callable[[object], int],
) -> int:
    """The bytes a part prints as, and into ``sizes`` its own and those of the parts within it
    that may stand alone: each value is encoded once, however often the print is fitted."""
    apart = path in _OFFERED or any(name.startswith(f"{path}.") for name in wanted)
    if isinstance(value, Mapping) and apart:
        members = (
            measure(str(key)) + 2 + _weigh(part, f"{path}.{key}", wanted, sizes, measure)
            for key, part in value.items()
        )
        sizes[path] = sum(members) + 2 * max(len(value), 1)  # its braces and separators
    else:
        sizes[path] = measure(value)
    return sizes[path]


def _left(
    body: Mapping[str, Any], shown: set[str], told: Mapping[str, Any], sizes: Mapping[str, int]
) -> Iterator[tuple[str, Any]]:
    """Each part of the answer the print does not hold whole, by its path: a part too long for one
    print gives its members, and the offers are each their own. ``told`` are the values the step
    prints already."""
    for key, value in body.items():
        path = str(key)
        if path in shown or (path in told and told[path] == value):
            continue
        if path == "detail" and path in told and " " not in str(value):
            continue  # the name of the words the step prints
        members = isinstance(value, Mapping) and (
            path in _OFFERED
            or (sizes[path] > PRINT_BYTES and any(part.startswith(f"{path}.") for part in shown))
        )
        for name, part in value.items() if members else ((None, value),):
            whole = path if name is None else f"{path}.{name}"
            if whole not in shown and (part is None or part != told.get("next_command")):
                yield whole, part


def _fewer(names: list[str]) -> list[str]:
    """The same parts by fewer names: the deepest give way to the part that holds them, an offer's
    own name after the others; with none left, the last give way to the whole answer."""
    deep = max(names, key=lambda path: ("." in path, path[:5] != "next_", path.count(".")))
    if above := deep.rpartition(".")[0]:
        return list(dict.fromkeys(above if n.startswith(f"{above}.") else n for n in names))
    return [*[name for name in names if name != WHOLE][:-1], WHOLE]


def weigh(
    body: Mapping[str, Any], head: Head, *, measure: Callable[[object], int] | None = None
) -> dict[str, int]:
    """The bytes of each part `draw` may print or leave by its path, for every layout of it."""
    measure = size if measure is None else measure
    sizes: dict[str, int] = {}
    for part, value in body.items():
        _weigh(value, str(part), {*head.facts, *ASKS}, sizes, measure)
    return sizes


def addressed(
    body: Mapping[str, Any], *, measure: Callable[[object], int] | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """The floor's messages addressed to the reader (`for_you`), each whole but for the row its
    page draws it as, in the floor's order while they fit `MESSAGE_BYTES`, and the paths of what
    is left of the first that does not: the wait's cursor stops before it. Where that is the first
    of all, it stands without its words, whose path the next wait reads."""
    measure = size if measure is None else measure
    wanted, printed, room = set(body.get("for_you") or ()), list[dict[str, Any]](), MESSAGE_BYTES
    for place, message in enumerate(body.get("messages") or ()):
        if not isinstance(message, Mapping) or message.get("id") not in wanted:
            continue
        whole = {key: value for key, value in message.items() if key != "row"}
        room -= measure(whole) + 2
        if room < 0 and printed:
            return printed, [f"messages.{place}"]
        if room < 0:
            words = [key for key in ("text", "lines") if whole.get(key)]
            about = {key: value for key, value in whole.items() if key not in words}
            most = len(str(whole["text"]).encode("utf-8"))
            about["text"] = {"_omitted": "text", "utf8_bytes": most}
            return [about], [f"messages.{place}.{key}" for key in words]
        printed.append(whole)
    return printed, []


def _step_of(
    answer: Mapping[str, Any],
    body: Mapping[str, Any],
    ways: list[tuple[str, str, Any]],
    words: list[Any],
) -> tuple[dict[str, Any], set[str]]:
    """The answer's step in the order it prints, whole, and the offers its next one stands for."""

    def said(keys: tuple[str, ...]) -> dict[str, Any]:
        found = ((key, answer.get(key) or body.get(key)) for key in keys)
        return {key: value for key, value in found if value is not None}

    step = said(_STEP)
    if words:
        step["ask_now"] = words
    key, name, offer = ways[0] if ways else ("", "", None)
    choice, stands_for = _of_one_choice(ways) if name else ({}, set())
    if key:
        step[key] = choice or offer
    if key == "next_command" and (launch := body.get("next_command_launch")):
        step["next_command_launch"] = launch  # how that command runs and waits
    # The steps a session takes as a tool call are its own way on, beside or in place of a command.
    tools = {
        name: way
        for name, way in (answer.get("next_requests") or {}).items()
        if isinstance(way, Mapping) and "mcp_tool" in way
    }
    if tools:
        step["next_requests"] = {**(step.get("next_requests") or {}), **tools}
    step |= said(_STOP)
    if (answer.get("error_info") or {}).get("field_violations"):
        step["error_info"] = answer["error_info"]
    step |= {key: answer[key] for key in _FOR_THE_PERSON if key in answer}
    return step, stands_for


def draw(
    answer: Mapping[str, Any],
    head: Head,
    *,
    room: int = PRINT_BYTES,
    language: Literal["en", "zh"] = "en",
    messages: tuple[list[dict[str, Any]], list[str]] | None = None,
    asked_already: bool = False,
    template: Mapping[str, Any] | None = None,
    sizes: Mapping[str, int] | None = None,
    measure: Callable[[object], int] | None = None,
) -> dict[str, Any]:
    """The answer as its command prints it: its head, then what else the print holds.

    Args:
        answer: The command's envelope, the owner's whole answer in its `data`.
        head: The command's row.
        room: What the command's progress lines left of its print.
        language: The person's, for the words they are asked.
        messages: The floor's messages this print delivers, past the bound (`addressed`).
        asked_already: Whether a line of the command printed the person's words before it.
        template: The next command's form without its long words, for one the print cannot hold.
        sizes: What `weigh` found of this answer's `data`, where another layout of it was drawn.
        measure: Bytes the output's serialization takes.

    Returns:
        The envelope's own keys and names: those of the head first, then its `data`, then what did
        not fit the head, with `omitted_sections` naming every other part of `data` by its path.
    """
    measure = size if measure is None else measure
    body = data if isinstance(data := answer.get("data"), Mapping) else {}
    if head is HEADS[("road", "run")] and body.get("status") == "ENDED" and body.get("summary"):
        # An ended road has no running Task to put beside its step.
        ended_facts = ("summary", *(path for path in head.facts if path != "running_task_id"))
        head = head._replace(facts=ended_facts)

    asks, words = ("", []) if asked_already else asked(body, language)
    choice = leaves_open(answer, body)
    ways = _ways(answer, body, head, choice=choice)
    key, name, _offer = ways[0] if ways else ("", "", None)
    step, stands_for = _step_of(answer, body, ways, words)
    held = {*_STEP, *_STOP, *_OFFERS, *_FOR_THE_PERSON, "data", "error_info"}
    rest = {key: value for key, value in answer.items() if key not in held and value is not None}

    def laid(
        kept: Mapping[str, Any], names: list[str], beside: Mapping[str, Any] = rest
    ) -> dict[str, Any]:
        """The print: the step as far as the head holds it with ``kept``, then the rest of it."""
        first: dict[str, Any] = {}
        for part, value in step.items():
            alone = part == "next_command_launch" and "next_command" not in first
            if not alone and measure({**first, part: value, "data": {}}) <= HEAD_BYTES:
                first[part] = value
        return {
            **first,
            "data": kept if isinstance(data, Mapping) else data,
            **step,
            **{key: None for key in _ALWAYS if key not in step},
            **beside,
            **({"next_left": {"count": len(unnamed), "list": "--view full"}} if unnamed else {}),
            "omitted_sections": names,
        }

    offered = {f"{part}.{way}" for part in _OFFERED for way in (body.get(part) or {})}
    unnamed = {
        way
        for _part, way, _line in ways[1:]
        if way not in stands_for and not offered & {f"next_requests.{way}", f"next_templates.{way}"}
    }
    needed = {key: value for key, value in rest.items() if key not in _GIVES_WAY}
    by_path: list[str] = []
    # Where the print cannot hold both the question and the way on, the longer gives way first.
    # An offer with no name that is no part of the owner's answer has no path: the client made it,
    # so it gives way last, and then only to the envelope that holds it.
    paths = (key, "first_use.continuation") if key and not name else ()
    own = next((path for path in paths if at(body, path) == step[key]), "")
    long = [part for part in ("ask_now", key) if part in step]
    for part in sorted(
        long, key=lambda p: (p == key and bool(paths) and not own, -measure(step[p]))
    ):
        if measure(laid({}, [WHOLE], needed)) <= room:
            break
        del step[part]
        if part == "ask_now":
            by_path.append(asks)
            asks = ""
            continue
        step.pop("next_command_launch", None)
        stands_for = set()
        if template:
            step["next_templates"] = dict(template)
        elif own:
            by_path.append(own)
        elif not offered & {f"{part}.{name}" for part in _OFFERED}:
            unnamed.add(name or key)

    sizes = weigh(body, head, measure=measure) if sizes is None else sizes

    def holds(kept: Mapping[str, Any], *within: str) -> bool:
        """Whether the head holds these beside its step, ``within`` it that part of the step too,
        and the whole print holds both."""
        printed = laid(kept, [WHOLE], needed)
        first = {key: printed[key] for key in [*printed][: [*printed].index("data") + 1]}
        return (
            measure(first) <= HEAD_BYTES and measure(printed) <= room and first.keys() >= {*within}
        )

    kept: dict[str, Any] = {}
    chosen: list[str] = []
    facts = [path for path in head.facts if at(body, path) not in (None, [], {})]
    for path in facts:
        trial: dict[str, Any] = {}
        for one in (*chosen, path):
            _put(trial, one, at(body, one))
        if sizes[path] <= HEAD_BYTES and holds(trial):
            kept = trial
            chosen.append(path)
    # Beside the next command, while the print holds it: an offer the sentence names too, as the
    # stance that follows the bundles, one no part of the answer holds, which has no path, and
    # each other way back from a refusal that is short enough for the head.
    sentence = str(step.get("detail"))
    named = (
        {way for _part, way, _line in ways if way}  # each offer of a choice that fits
        if choice
        else {*head.leads} & set(re.findall(r"\w+", sentence))
    )
    if "`retry_after_at`" in sentence and "retry_after_at" not in step:
        named.add("read")  # the sentence names a time only the Task's own read gives
    back = {way: part for part, way, _line in reversed(ways)} if answer.get("failure_code") else {}
    for part, way, line in ways[1:]:
        wanted = way in named | unnamed
        if way in stands_for or not (wanted or back.get(way) == part):
            continue
        alone = step.get(part)
        step[part] = {**(alone or {}), way: line}
        if holds(kept, *(() if wanted else (part,))):
            stands_for.add(way)
            unnamed.discard(way)
        elif alone is None:
            del step[part]
        else:
            step[part] = alone
    # A way back that stands in one part, as a line, stands in the other too, as the request an
    # agent sends, while the print holds both.
    for part, way, line in ways[1:]:
        alone = step.get(part) or {}
        if back.get(way, part) != part and way not in alone:
            step[part] = {**alone, way: line}
            if not holds(kept):
                step = {**step, part: alone} if alone else {k: step[k] for k in step if k != part}
    shown = {*chosen, *([asks] if asks else ()), *(f"next_requests.{way}" for way in stands_for)}
    names = [*by_path, *(path for path in facts if path not in chosen)]
    if asks:
        names += [
            f"{asks}.{place}.{part}"
            for place, (ask, printed) in enumerate(zip(at(body, asks), words, strict=True))
            if isinstance(ask, Mapping)
            for part in ask
            if part not in printed
        ]
    names += messages[1] if messages else []
    for path, value in _left(body, shown, {**rest, **step}, sizes):
        if "." not in path and sizes[path] <= len(path) + 2 and holds({**kept, path: value}):
            kept[path] = value  # no longer than its own name
        elif path not in names:
            names.append(path)
    printed = laid(kept, names)
    for part in _GIVES_WAY:
        if measure(printed) > room:
            printed.pop(part, None)
    while measure(printed) > room and names != [WHOLE]:
        printed["omitted_sections"] = names = _fewer(names)
    if messages and messages[0]:
        printed["data"] = {**kept, "messages": messages[0]}
    return printed
