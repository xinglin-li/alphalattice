"""What an agent's scripts leave at the Host: each run's file and print, and what it owes a judge.

`alphalattice script run` tells the Host of its run before the file's first line and after its last.
The run belongs to the goal its session works for, or else to the session, as a look ahead does."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol

from alphalattice.foundation.data_layer import history, scripts
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application.call_span import REQUEST_CALL
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    SCRIPT_PATH,
    worded,
)

if TYPE_CHECKING:
    from alphalattice.interface.local_application.web import LocalWebApplication


class _Host(Protocol):
    @property
    def goals(self) -> Any: ...


def work_of(host: _Host) -> tuple[str | None, str]:
    """The goal the request works for, None where it has none, and its session."""
    sent = REQUEST_PROVENANCE.get()
    goal = host.goals.attributed_goal(sent)
    named = sent is not None and sent.session
    session = f"{sent.vendor}:{sent.session}" if named else "unnamed"
    return None if goal is None else str(goal.goal_id), session


def asking() -> str | None:
    """The run whose call the request is, which stands under it; None of any other request."""
    call, opened = REQUEST_CALL.get(), history.opened_log()
    if call is None or call.parent is None or opened is None:
        return None
    return call.parent if scripts.begun(*opened, call.parent) else None


def asks() -> bool:
    """Whether the request is a call a script made."""
    return asking() is not None


def said(host: _Host, request: Any, chose: str) -> scripts.Said | None:
    """How many versions the request says its scripts compared, and whose, before they `chose` the
    file or the set it names; None of one that says none."""
    if request.tried_in_scripts is None:
        return None
    another = bool(request.another_comparison)
    return scripts.Said(*work_of(host), request.tried_in_scripts, chose, asking(), another)


def taken(told: scripts.Said) -> dict[str, str]:
    """The warning that a number is taken for one said before, and how to say that it is not."""
    code = "strategy_judge.same_comparison"
    return {"code": code, "detail": str(worded(code, slots={"tried": f"{told.tried:,}"}))}


def taken_again(log: HostLog, workspace: str, told: scripts.Said | None) -> list[dict[str, str]]:
    """That warning where the number would be taken so now, and something rests on it: a number to
    count, or a run that is owed one."""
    if told is None or not scripts.speaks(log.read, workspace, told).again:
        return []
    rests = told.tried or scripts.unsaid(log.read, workspace, told.goal, told.session)
    return [taken(told)] if rests else []


def warned(answer: dict[str, Any], warnings: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    """An answer with these warnings beside its own."""
    return answer | {"warnings": [*answer.get("warnings", ()), *warnings]} if warnings else answer


def serve_script_runs(web: LocalWebApplication, host: _Host) -> None:
    """Hear of each run's beginning and end."""

    @web.route("POST", SCRIPT_PATH, external_client=True)
    def script_told(_query: Mapping[str, list[str]], payload: dict[str, Any]) -> object:
        return told(host, payload)


def told(host: _Host, payload: Mapping[str, Any]) -> dict[str, object]:
    """Keep a run's beginning (`name`, `text`) or its end (`exit_code`, `printed`)."""
    call, opened = REQUEST_CALL.get(), history.opened_log()
    if call is None or call.command != "script run":
        raise ValueError("local_web.call_context_missing")
    if opened is None:
        raise ValueError("experience.history_unavailable")
    log, workspace = opened
    store = log, history.data_root(), workspace, call.span
    goal, session = work_of(host)
    held = goal is not None
    match payload:
        case {"name": str(name), "text": str(text)}:
            by = goal or session
            scripts.begin(*store, trace=call.trace, by=by, held=held, name=name, text=text)
        case {"exit_code": int(code), "printed": str(printed)}:
            scripts.end(*store, held=held, code=code, printed=printed)
        case _:
            raise ValueError("local_web.call_end_invalid")
    return {"status": "RECORDED"}


__all__ = ["asking", "asks", "said", "serve_script_runs", "told", "work_of"]
