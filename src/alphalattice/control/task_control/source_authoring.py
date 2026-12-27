"""A data source written from a template, recorded from its real addresses, and checked.

`plugin new --kind data` writes a declaration and one function that pass as they stand. The author
edits both, `plugin record` asks the real addresses once and keeps their answers in
`recorded.json`, and `plugin verify` runs the function again from that file, offline.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Final
from uuid import uuid4

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.control.task_control.source_rows import (
    Brought,
    SourcePlugin,
    asking,
    bring,
    declaration,
    person_key,
)
from alphalattice.control.task_control.source_run import (
    Answers,
    Recorded,
    recorded_answers,
    refused,
)
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.egress import SentKey
from alphalattice.kernel.execution import execution_publication
from alphalattice.kernel.files import replace_with_retry
from alphalattice.protocols.plugin_contract.data_source import DataSource, key_variable

ASK: Final = "sample.json"
RECORDED: Final = "recorded.json"
_DECLARED: Final[dict[str, Any]] = {
    "serves": "series",
    "names": "The series' own code, as our name for it.",
    "public_on": "field",
    "may_change": "versions",
    "reach": ["api.example.com"],
    "pace": 2,
    "terms": {"page": "https://example.com/terms", "may_keep": True},
    "answers": "application/json",
    "no_value": ["."],
    "unit": "percent",
}
_ENTRY_TEXT: Final = '''"""{name}: a source of data. plugin.json declares it; this file only asks.

`alphalattice plugin record {name}` asks the real addresses for what sample.json names and keeps
their answers; `alphalattice plugin verify {name}` then runs this file from them, offline.
"""

from __future__ import annotations

from typing import Any


def fetch(ask: Any, get: Any) -> list[dict[str, Any]]:
    """The rows of what is asked, as the source gives them: nothing filled, adjusted or dropped.

    Args:
        ask: `names`, `first_day`, `last_day`, and `part`, which rows are wanted ("series").
        get: Asks one address of plugin.json's `reach` with these query values, and answers what
            its JSON holds. The pace, the key, the pages and every refusal are the Host's.

    Returns:
        One row a value: its `name` as asked, its `day`, its `value`, and `public`, the day it
        was published. A name the source does not hold has no row.
    """
    rows = []
    for name in ask.names:
        body = get(
            "https://api.example.com/observations",
            series=name,
            start=ask.first_day,
            end=ask.last_day,
        )
        if body is None:
            continue
        for one in body["observations"]:
            rows.append(
                {{
                    "name": name,
                    "day": one["date"],
                    "value": one["value"],
                    "public": one["published"],
                }}
            )
    return rows
'''


def template(name: str, module: str) -> dict[str, str]:
    """A data plugin's files, which verify passes as they stand; the sample's answers are made up.

    Args:
        name: The plugin's name.
        module: Its module's.

    Returns:
        Each file's text by its name.
    """
    ask = {"names": ["RATE"], "first_day": "2024-01-01", "last_day": "2024-03-31"}
    held = [
        {"date": "2024-01-01", "value": "5.33", "published": "2024-02-01"},
        {"date": "2024-02-01", "value": ".", "published": "2024-03-01"},
        {"date": "2024-03-01", "value": "5.31", "published": "2024-04-01"},
    ]
    answer = {
        "address": "https://api.example.com/observations"
        "?series=RATE&start=2024-01-01&end=2024-03-31",
        "status": 200,
        "type": "application/json",
        "link": None,
        "cursor": None,
        "body": json.dumps({"observations": held}),
    }
    manifest = {
        "kind": "data",
        "entry": f"{module}:fetch",
        "files": [f"{module}.py"],
        "source": _DECLARED,
    }
    return {
        "plugin.json": json.dumps(manifest, indent=2) + "\n",
        f"{module}.py": _ENTRY_TEXT.format(name=name),
        ASK: json.dumps(ask, indent=1) + "\n",
        RECORDED: _recording("2024-04-02T00:00:00+00:00", [answer]),
    }


def _recording(at: str, answers: list[dict[str, Any]]) -> str:
    return json.dumps({"recorded_at": at, "answers": answers}, indent=1) + "\n"


def recording_of(workspace: Path, name: str) -> Path:
    """Where a source's recording stands: a file of its own folder, never a link out of it."""
    try:
        path: Path = resolve_confined(workspace, f"plugins/{name}/{RECORDED}")
        return path
    except WorkspaceSecurityError as error:
        raise refused(
            "task_control.source_not_recorded",
            f"plugins/{name}/{RECORDED} is a link, not a file of the source's own: remove it",
        ) from error


def recorded(workspace: Path, verified: SourcePlugin) -> list[dict[str, Any]]:
    """The recording beside a source.

    Raises:
        StagingRefused: `task_control.source_not_recorded` where there is none to read.
    """
    path = recording_of(workspace, verified.spec.plugin_id)
    try:
        return recorded_answers(path)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise refused(
            "task_control.source_not_recorded", f"{verified.spec.plugin_id} has no {RECORDED}"
        ) from error


def replayed(
    verified: SourcePlugin, answers: list[dict[str, Any]]
) -> Callable[[Mapping[str, Any], Callable[[], None] | None], Brought]:
    """A source's run answered from a recording, with no network and no key."""
    source, name = declaration(verified), verified.spec.plugin_id

    def run(params: Mapping[str, Any], started: Callable[[], None] | None = None) -> Brought:
        with TemporaryDirectory(prefix="plugin-verify-") as folder:
            return bring(
                Path(folder).resolve(),
                verified,
                asking(verified, params),
                answers=lambda _key: Recorded(name, source, answers),
                started=started,
            )

    return run


def record(
    workspace: Path,
    verified: SourcePlugin,
    params: Mapping[str, Any],
    *,
    allowed: Callable[[], bool],
    answers: Callable[[SentKey | None], Answers] | None = None,
) -> Brought:
    """Ask the real addresses once and keep their answers beside the source, without the key: the
    one run of a source that is not yet enabled. Nothing is written unless its rows are sound."""
    kept: list[dict[str, Any]] = []
    name = verified.spec.plugin_id
    path = recording_of(workspace, name)  # refused before anything is asked
    with TemporaryDirectory(prefix="plugin-record-") as folder:
        brought = bring(
            Path(folder).resolve(),
            verified,
            asking(verified, params),
            allowed=allowed,
            answers=answers,
            record=kept,
        )
    staged = path.with_name(f".{RECORDED}.{uuid4().hex}.tmp")
    try:
        with staged.open("x", encoding="utf-8", newline="\n") as sink:
            sink.write(_recording(utc_now().isoformat(timespec="seconds"), kept))
        with execution_publication():
            replace_with_retry(staged, recording_of(workspace, name))
    finally:
        staged.unlink(missing_ok=True)
    return brought


class Unsound(Exception):
    """What a source's own check found: the check, its code, what is wrong and what to change."""

    def __init__(self, check: str, code: str, what: str, change: str) -> None:
        """Name it."""
        super().__init__(code)
        self.check, self.code, self.what, self.change = check, code, what, change


CHECKS: Final = ("rows", "changed_form", "address", "market", "splits")
"""What verify asks of a source after what it asks of every plugin."""


def checks(
    verified: SourcePlugin,
    params: Mapping[str, Any],
    answers: list[dict[str, Any]],
    first: Brought,
) -> Iterator[str]:
    """Yield each of a source's own checks as it passes, or raise `Unsound`; `splits` is left out
    where the recording holds none.

    That a row was asked for and that a refusal is never an empty table are held in every run, here
    and live (`source_rows`, `source_run`). A live run leaves out a row its form refuses and says
    so; here one that is the source's own fault ends the check.
    """
    source = declaration(verified)
    if not first.table.num_rows:
        raise Unsound(
            "rows",
            "plugin_verify.source_empty",
            "the recording gives no row at all, so nothing is shown of the source",
            f"name something it holds in {ASK}, then `plugin record` again",
        )
    if faults := first.filled.faults():
        raise _refused_by_its_form(source, faults[0])
    yield "rows"
    _refuses_a_changed_form(verified, params, answers)
    yield "changed_form"
    held, key = json.dumps(answers), _key_where_set(source)
    if key is not None and key.hidden(held) != held:
        raise Unsound(
            "address",
            "plugin_verify.key_recorded",
            f"{RECORDED} holds the value of {key_variable(key.host)}",
            "delete the file and run `plugin record` again; never write it by hand",
        )
    yield "address"
    if source.market is None:
        return
    yield "market"
    if _splits_told(source, first):
        yield "splits"


def _key_where_set(source: DataSource) -> SentKey | None:
    """The person's key, or None where it is not set here: verify sends nothing and needs none."""
    try:
        return person_key(source)
    except StagingRefused:
        return None


def _refuses_a_changed_form(
    verified: SourcePlugin,
    params: Mapping[str, Any],
    answers: list[dict[str, Any]],
) -> None:
    """Answer the same requests in another form, which must be a fault and never no rows."""
    changed = [one | {"body": '{"changed": true}'} for one in answers]
    try:
        brought = replayed(verified, changed)(params, None)
    except StagingRefused as error:
        if error.code in ("task_control.plugin_failed", "task_control.source_rows_invalid"):
            return
        raise
    raise Unsound(
        "changed_form",
        "plugin_verify.changed_form_accepted",
        f"when the source answered in another form, fetch returned {brought.table.num_rows} rows "
        "and said nothing",
        'read what must be there by its name (body["observations"]), never with a default',
    )


def _refused_by_its_form(source: DataSource, fault: dict[str, Any]) -> Unsound:
    """The first row its form does not take, as the check it fails."""
    where = f"{fault['name']} on {fault['day']}"
    if fault["why"] == "no_session" and source.market is not None:
        return Unsound(
            "market",
            "plugin_verify.market_closed",
            f"it has prices of {where}, when {source.market.calendar} was closed",
            "name the market these prices are made in, and give each day as that market counts it",
        )
    held = ", ".join(f"{name} {value}" for name, value in fault["held"].items())
    return Unsound(
        "rows",
        "task_control.source_rows_invalid",
        f"{where}{held and ' holds '}{held}: {fault['says']}",
        "correct what `fetch` hands over, or which column `columns` says is which",
    )


def _splits_told(source: DataSource, first: Brought) -> bool:
    """Whether a split in the recording proved what `prices_are` says; one that contradicts it is
    a fault, and none proves nothing."""
    if source.actions == "none":
        return False
    import numpy as np  # lazy: a priced source's splits

    rows = first.table.sort_by([("name", "ascending"), ("day", "ascending")])
    name, close, split = (rows.column(one).to_numpy() for one in ("name", "close", "split"))
    before, on, new = close[:-1], close[1:], split[1:]
    told = (name[1:] == name[:-1]) & (new > 0) & (new != 1) & (before > 0) & (on > 0)
    at = np.flatnonzero(told)
    fell = np.log(before[at] / on[at])
    raw = np.abs(fell - np.log(new[at])) < np.abs(fell)
    if (wrong := at[raw != (source.prices_are == "raw")]).size:
        one = int(wrong[0])
        raise Unsound(
            "splits",
            "plugin_verify.split_contradicts",
            f"{name[one + 1]} split {new[one]:g} for one on {rows.column('day')[one + 1]} and its "
            f"close went from {before[one]:g} to {on[one]:g}, but the prices are declared "
            f"{source.prices_are}",
            "correct `prices_are`, or ask the source for the prices it declares",
        )
    return bool(at.size)


UNPROVED: Final = {
    "splits": "the recording holds no split with a close on each side of it, so nothing shows "
    "that `prices_are` is true: name a company and days that have one in sample.json"
}
"""A source's check that a passing verify leaves unproved, with why."""
