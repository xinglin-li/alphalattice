"""Bounded representations of local-application answers, emitted by the final serializer."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from alphalattice.interface.local_application import cli_contract as contract
from alphalattice.interface.local_application.cli_profile import note_loaded

if TYPE_CHECKING:
    from alphalattice.interface.local_application import client


def emit_owner(
    args: argparse.Namespace,
    result: dict[str, Any],
    *,
    output_error: client.LocalResearchClientError | None = None,
    replace: bool | None = None,
) -> int:
    """Save exact owner JSON and render its selected view with named local file failures."""
    from alphalattice.interface.local_application import client  # lazy: save answer

    note_loaded(client.__name__)

    output: Path | None = getattr(args, "output", None)
    line: tuple[str, ...] = args.command_line
    indent: int | None = getattr(args, "legacy_indent", None)
    view: str | None = getattr(args, "view", None)
    if output is not None and replace is None and output_error is None:
        try:
            replace = client.output_replacement(
                output, line=line, prefix=(), stdin=contract.reads_stdin(args)
            )
        except client.LocalResearchClientError as error:
            output_error, result = error, {}
    if output is not None and output_error is None:
        try:
            raw = json.dumps(result, indent=indent, default=str).encode("utf-8")
            client._write_new(output, raw, replace=bool(replace))
            result.update(client.output_fields(output, replaced=bool(replace)))
        except client.LocalResearchClientError as error:
            output_error = error
    if output_error is not None:
        code = str(output_error)
        refusal = contract.client_refusal(code)
        failure = {
            "failure_code": code,
            "detail": contract.worded(refusal.detail),
            "next_action": refusal.next_action,
            "path": str(output),
            "next_commands": output_error.next_commands,
        }
        result = (
            {**result, "local_failure": failure} if result else {"status": "REFUSED", **failure}
        )
    reading = contract.READ_VIEW.set((view or "compact", line, summary_display))
    try:
        print(
            json.dumps(result, indent=indent, default=str)
            if view is None
            else contract.answer_json(result, default=str)
        )
        return 2 if result.get("status") == "REFUSED" else 0
    finally:
        contract.READ_VIEW.reset(reading)


def summary_display(
    answer: dict[str, Any], *, default: Callable[[object], Any] | None = None
) -> dict[str, Any]:
    """Bound the whole encoded read; keep references and offers as indivisible units."""
    from alphalattice.interface.local_application import client  # lazy: bound summary

    note_loaded(client.__name__)
    budget = client.answer_budget()  # what this command's progress lines left

    def size(value: object) -> int:
        return len(json.dumps(value, default=default).encode("utf-8"))

    body = answer.get("data", answer)
    data = body if isinstance(body, dict) else {}

    def pointer_to_full() -> dict[str, Any]:
        snapshot = data.get("snapshot")
        saved = answer.get("output_file") or (
            snapshot.get("file") if isinstance(snapshot, dict) else None
        )
        line = list(contract.READ_VIEW.get()[1])
        end = line.index("--") if "--" in line else len(line)
        for index, part in enumerate(line[:end]):
            option, equal, _value = part.partition("=")
            if len(option) > 2 and option.startswith("--") and "--view".startswith(option):
                if equal:
                    line[index] = option + "=full"
                else:
                    line[index + 1] = "full"
        reads = contract.command_table()["reads"]
        read = data.get("read_request")
        read = read if isinstance(read, dict) and read.get("operation") in reads else None
        pointer = {"file": saved} if saved else {"request": read} if read else {"command": line}
        if not saved and not read and not line:
            pointer = {"available": False, "local_failure": answer.get("local_failure")}
        if size(pointer) > budget // 8:
            pointer = {"argument": "--output" if saved else "command_line", "view": "full"}
        return pointer

    pointer = pointer_to_full()
    shown: dict[str, Any] = {
        "representation": "alphalattice.read-summary.v1",
        "message_id": "read.summary",
        "summary_detail": str(contract.worded("read.summary")).format(pointer="full_answer"),
        "full_answer": pointer,
        "omitted_sections": [],
    }
    if "workbench" in answer:
        shown["workbench"] = answer["workbench"]
    views = ("next_requests", "next_commands", "next_templates")
    skip = (*views, "data", *shown)
    for key, value in answer.items():
        if key not in skip and size(shown | {key: value}) < budget // 2:
            shown[key] = value
    shown.update({key: answer.get(key) for key in views})
    client._hold_next(shown, client.next_share(budget), strict=True)
    if left := shown.get("next_left"):
        shown["next_page"] = {"full_answer": pointer, **left}
    measured: dict[int, int] = {}  # each part's bytes, measured once per answer

    def part_size(value: object) -> int:
        if id(value) not in measured:
            measured[id(value)] = size(value)
        return measured[id(value)]

    def fill(items: dict[str, Any], first: tuple[str, ...] = ()) -> None:
        def rank(item: tuple[str, Any]) -> tuple[bool | int, ...]:
            key = item[0]
            leads = (
                key not in first,
                key != "person_questions",
                key not in contract.STEP_FIELDS,
                key not in client._IMPORTANT,
            )
            # What leads keeps the answer's own order; the rest goes smallest first, so the most
            # parts fit whole and those left out are the largest, each named in omitted_sections.
            # The step's own parts keep the step's order (`client.STEP_PAYLOAD`).
            order = first.index(key) if key in first else len(first)
            return (leads[0], order, *leads[1:], part_size(item[1]) if all(leads) else 0)

        shown["data"] = {}
        for key, value in sorted(items.items(), key=rank):
            candidate = {**shown["data"], key: value}
            if (
                key not in views
                # A part larger than the whole bound never fits: no need to draw it.
                and part_size(value) < budget
                and size({**shown, "data": candidate}) < room
            ):
                shown["data"] = candidate

    # What the next move reads leads, whole (`client.step_payload`); the rest fills after it.
    # The floor's original messages stay where they fit beside the other selected parts; their
    # reduced drawing only where they do not.
    # The step's parts are drawn in the bytes the envelope above leaves.
    payload, marks = client.step_payload(data, budget - size(shown))
    # The omission names' room, held back from the fill so naming a part never costs one it kept:
    # the names of every part that may be left out, within their eighth of the bound, and a count.
    held = min(size([*data, *marks]), budget // 8)
    room = budget - held - size({"omitted_left": len(data) + len(marks)})
    digest = data.get("summary")
    if isinstance(digest, dict) and "positions_count" in digest:
        # A positions readback: the rows its report to the person reads lead after its digest.
        payload |= {key: data[key] for key in POSITION_TABLES if key in data}
    original = {**payload, **{key: data[key] for key in ("messages",) if key in payload}}
    fill({**data, **original}, first=tuple(original))
    if not set(payload) <= set(shown["data"]):
        fill({**data, **payload}, first=tuple(payload))
    info = data.get("error_info")
    if isinstance(info, dict) and "error_info" not in shown["data"]:
        # Too large whole: its category, reason and whole leading field paths read first, the
        # rest counted with the page that reads them; full_answer holds every violation.
        fill(
            {**data, **payload, "error_info": client.bounded_error_info(info)},
            first=("error_info", *payload),
        )
    # Preserve the projection and its field paths, but let the agent read its next move first.
    decision: tuple[str, ...] = ("status", "next_action", "next_command")
    kept = shown["data"]
    if client.first_use_has_asks(kept):
        shown["data"] = {"first_use": kept["first_use"], **kept}
        decision = ("data", *decision)
    elif "next_command" in kept:
        # First use carries its runnable command in data, beside its launch instructions.
        shown["data"] = {**{key: kept[key] for key in decision if key in kept}, **kept}
        decision = (*decision, "data")
    first = (
        *decision,
        "next_commands",
        "next_templates",
        "representation",
        "message_id",
        "summary_detail",
        "full_answer",
        *contract.STEP_FIELDS,
        *views,
    )
    shown = {**{key: shown[key] for key in first if key in shown}, **shown}
    return _name_omissions(shown, data, marks, size, budget)


POSITION_TABLES = ("position_rows", "exit_rows")
"""A positions readback's tables, which its report to the person reads row by row."""


def _name_omissions(
    shown: dict[str, Any],
    data: dict[str, Any],
    marks: list[str],
    size: Callable[[object], int],
    budget: int,
) -> dict[str, Any]:
    """``shown`` naming in `omitted_sections` each part of ``data`` it leaves out, as a
    --section path, the names within an eighth of ``budget`` (as the pointer's) and any past
    it counted in `omitted_left`; the fill held back their room within ``budget``."""
    kept: dict[str, Any] = shown["data"]
    left = [key for key in data if key not in kept]
    section = data.get("section")
    if isinstance(section, str) and "snapshot" in data and "value" in left:
        # A saved answer's part (`answer show --section`) is left out under the paths --section
        # reads, its own parts when it has them, never the reading's "value": the 12-14 Luna
        # lead asked for `report.value` and was refused.
        value = data["value"]
        parts = [f"{section}.{key}" for key in value] if isinstance(value, dict) else [section]
        at = left.index("value")
        left[at : at + 1] = parts or [section]
    # A part shown in its reduced drawing (the floor's messages) names what that drawing omits.
    left += [
        mark
        for mark in marks
        if (root := mark.split(".")[0]) in kept and kept[root] is not data.get(root)
    ]
    names: list[str] = []
    uncounted = 0

    def omit(part: str) -> None:
        nonlocal uncounted
        if size([*names, part]) <= budget // 8:
            names.append(part)
        else:
            uncounted += 1

    def drawn() -> dict[str, Any]:
        counted = {"omitted_left": uncounted} if uncounted else {}
        return {**shown, "data": kept, "omitted_sections": names, **counted}

    for part in left:
        omit(part)
    return drawn()
