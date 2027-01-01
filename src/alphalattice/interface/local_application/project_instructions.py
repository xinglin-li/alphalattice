"""The instructions a project's agents work under, each kept by its versions, and the set of them
that stood as a work began.

An agent's prompt and a skill are definitions of the registry (families `agent` and `skill`), one
lineage a member or skill of a workspace's project. A version is its files: the text of each goes
once to the blob store, as an experience's body does, and stays on this computer. The project's
guide with the person's addition is one member, the lead. What one look finds together is a version
of the workspace's `team`, so one short event names it whole. The Host looks behind a work's start,
and the work waits for nothing here: the event says when it looked, and is marked `later` where a
file, or a folder that holds them, was written to since the beginning. Whose a version is (`whose`)
is worked out from what this release ships and never kept.
"""

from __future__ import annotations

import errno
import io
import json
import os
import re
import tomllib
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from functools import partial
from pathlib import Path, PurePosixPath
from stat import S_ISREG
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple

from alphalattice.control.workspace_runtime.verified_facts import (
    held_digest,
    verified_file_digest,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.admit import text_secret
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.foundation.data_layer.experiences import keep_body
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.interface.local_application import released_texts
from alphalattice.interface.local_application.native_bridge import (
    NativeBridgeError,
    session_project,
)
from alphalattice.interface.local_application.native_setup import (
    RESOURCE_ROOT,
    generated_apps,
    shipped_guidance,
)
from alphalattice.interface.local_application.native_usage import native_profile
from alphalattice.kernel.clock import wall_time_ns
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.execution import execution_port
from alphalattice.kernel.files import path_spelling, resolved_path

if TYPE_CHECKING:
    import sqlite3

    from alphalattice.protocols.plugin_contract.agent_host import HostProfile

AGENT: Final = "agent"
SKILL: Final = "skill"
LEAD: Final = "AGENTS.md"
"""The lead's key: the guide every session of the project reads, with the person's addition."""
TEAM: Final = "team"
"""The family, and the key, of the sets, each of which names a version of each member and skill."""
LATER: Final = "later"
"""In the event: something the look read was written to since the beginning, so the set is what the
look found and may not be what the work began under."""
INSTRUCTED: Final = "work.instructed"
"""The event of the instructions a work began under; its subject is the goal, the Task or the
bundle."""
MOST_FILES: Final = 200
MOST_BYTES: Final = 2 * 1024 * 1024
MOST_OF_A_FILE: Final = 256 * 1024
MOST_NAMED: Final = 50
"""The files a version, or a set, names at most of those whose text is not kept."""
_DESCRIBED: Final = 300
_CLOCK_TICK_NS: Final = 16_000_000
"""How far a file system's clock may stand behind the one a work's beginning is read from."""
_USER: Final = ".alphalattice/user"
_MADE: Final = re.compile(r"\A\s*<!--.*?-->\s*", re.DOTALL)
"""The note on a shipped card that says what it was made from."""
_SET: Final = "The instructions of a project's agents and skills, as one look found them together."
_DEFINITION: Final = (
    "The instructions a look found right after a work began, by the set of them. Marked `later`"
    " where a file or a folder of them was written to in between, so the work may have begun under"
    " another set. A bundle names the one member that reads it, and its goal and Task.",
    {
        "work": False,
        "subject": "work",
        "required": ["set", "began_us", "looked_us"],
        "text": "none",
        "durable": False,
    },
)
_NEWEST: Final = (
    "SELECT l.family, l.name, v.definition_id, v.version, v.spec FROM definition_lineage l"
    " JOIN definition_version v USING (definition_id) WHERE l.family IN ('agent', 'skill', 'team')"
    " AND l.name >= ?1 || '/' AND l.name < ?1 || '0' AND v.version ="
    " (SELECT max(x.version) FROM definition_version x WHERE x.definition_id = l.definition_id)"
)
"""The newest version of each of a workspace's lineages; '0' follows '/'."""
_BEGUN: Final = (
    "SELECT json_group_array(json(w.value)) FROM json_each(?) w WHERE NOT EXISTS"
    f" (SELECT 1 FROM event e WHERE e.type = '{INSTRUCTED}'"
    " AND e.subject_kind = json_extract(w.value, '$[0]')"
    " AND e.subject_id = json_extract(w.value, '$[1]'))"
)
"""Those of the works given that no event names yet."""

type _Key = tuple[str, str]
type _Reader = Callable[[str, tuple[Any, ...]], Iterable[Any]]


class _Unread(Exception):
    """A file of a member was there and cannot be read now; its words are its path."""


class Work(NamedTuple):
    """A work that begins: a goal opened, a day's Task admitted, or a bundle ready for the one
    member that reads it, with the goal and the Task it is for."""

    kind: Literal["goal", "task", "bundle"]
    id: str
    member: str | None = None
    goal: str | None = None
    task: str | None = None


class Seen(NamedTuple):
    """One member or skill as it stands in the project."""

    key: _Key
    text: str
    """What the registry says of it."""
    spec: dict[str, Any]


class Look(NamedTuple):
    """What one look found in a project."""

    seen: list[Seen]
    unread: list[str]
    """The paths that cannot be read now."""
    changed_ns: int
    """When a file of them, or a folder that holds or would hold them, was last written to."""


class _Version(NamedTuple):
    lineage: str
    version: int
    spec: dict[str, Any]


class _Found(NamedTuple):
    """The files of one member or skill in the project."""

    paths: dict[str, frozenset[str]]
    """Each by its path there, with the apps that read it by themselves."""
    links: frozenset[str]
    """Those of them that are links, which are named and not followed."""


def look_behind(workspace: Path, *works: Work) -> None:
    """Have the instructions that `works` begin under now looked at, on a thread of their own:
    nothing waits for it, and one that fails is said once in the Host's log."""
    began_ns = wall_time_ns()
    execution_port().process_threads("instructions", workers=1).submit_latest(
        works, partial(_look, workspace, works, began_ns)
    )


def _look(workspace: Path, works: Sequence[Work], began_ns: int) -> None:
    if (opened := history.opened_log()) is None:
        return
    try:
        project = session_project(workspace.resolve(), None)
    except NativeBridgeError as error:
        if str(error) != "native_bridge.project_declaration_missing":
            raise
        project = RESOURCE_ROOT  # no project above it: our members as this release ships them
    log, name = opened
    keep(log, name, data_root() / "blobs", project, works, began_ns)


def keep(
    log: HostLog,
    workspace: str,
    blobs: Path,
    project: Path,
    works: Sequence[Work],
    began_ns: int,
) -> None:
    """Keep each member and skill of `project` that changed since its last version as its next, and
    name for each of `works`, which began at `began_ns`, the set of them that a look finds. A work
    begins once, so one that is named already is left as it is. The files are read before the log's
    unit: of two looks at once the second finds the first's versions."""
    last_specs = {key: one.spec for key, one in _newest(log.read, workspace).items()}
    seen, unread, changed_ns = read_project(project, last_specs, partial(keep_body, blobs))
    looked_us = wall_time_ns() // 1000
    with log.unit() as con:
        begun = json.loads(con.execute(_BEGUN, (json.dumps(works),)).fetchone()[0])
        if not begun:
            return
        next_of = partial(_next, log, con, workspace, _newest(con.execute, workspace))
        together: dict[str, Any] = {
            "members": [next_of(one.key, one.text, one.spec) for one in seen]
        }
        if unread:
            together["unread"] = unread[:MOST_NAMED]
        if (more := len(unread) - MOST_NAMED) > 0:
            together["unread_more"] = more
        named = {
            "set": next_of((TEAM, TEAM), _SET, together),
            "began_us": began_ns // 1000,
            "looked_us": looked_us,
        }
        if changed_ns >= began_ns - _CLOCK_TICK_NS:
            named[LATER] = True
        words, spec = _DEFINITION
        define_in(log, con, "event_type", INSTRUCTED, words, spec, workspace=workspace)
        for work in (Work(*one) for one in begun):
            beside = {"member": work.member, "goal": work.goal, "task": work.task}
            said = named | {name: value for name, value in beside.items() if value is not None}
            log.record(INSTRUCTED, (work.kind, work.id), said, workspace=workspace)


def _next(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    held: Mapping[_Key, _Version],
    key: _Key,
    text: str,
    spec: dict[str, Any],
) -> list[Any]:
    """The lineage and version that hold `spec`: the last, or one registered after it."""
    last = held.get(key)
    if last is not None and last.spec == spec:
        return [last.lineage, last.version]
    version = 1 if last is None else last.version + 1
    family, name = key
    full = f"{workspace}/{name}"
    return [
        define_in(log, con, family, full, text, spec, workspace=workspace, version=version),
        version,
    ]


def read_project(
    project: Path, held: Mapping[_Key, Mapping[str, Any]], store: Callable[[str, bytes], None]
) -> Look:
    """Each member and skill of `project` as it stands, beside the paths that cannot be read now.

    The files are read one at a time, and `store` takes each text that `held`, the last versions,
    lack; one whose stamp stands is not read again. A member with a file that cannot be read is not
    among them."""
    found, unread, folders = _found(project)
    root, bounds, changed = project.resolve(), _Bounds(), [0]
    seen: list[Seen] = []
    for key in sorted(found, key=lambda one: (one[0], one[1] != LEAD, one[1])):
        before = {one["path"]: one for one in held.get(key, {"files": []})["files"]}
        try:
            seen.append(_seen(project, root, key, found[key], before, bounds, store, changed))
        except _Unread as error:
            unread.append(str(error))
    changed.extend(map(_written_ns, folders))  # last: what went since the walk left its folder so
    return Look(seen, sorted(set(unread)), max(changed))


def _written_ns(folder: Path) -> int:
    """When a name in `folder` last came or went; now, where it is gone itself."""
    try:
        facts = folder.lstat()
    except OSError:
        return wall_time_ns()
    return max(facts.st_mtime_ns, facts.st_ctime_ns)


def whose(
    files: Iterable[Mapping[str, Any]],
    shipped: Mapping[str, frozenset[str]],
    bodies: Mapping[str, bytes] = MappingProxyType({}),
) -> Literal["ours", "changed", "own"]:
    """Whose a version of these `files` is, against what was shipped (`shipped_digests`): `ours`
    as this release or an earlier one shipped it, which its texts in `bodies` tell on whatever
    computer it was written, `changed` where a file of ours reads otherwise or the person added
    to it, and the person's `own`."""
    held = {str(one["path"]): one.get("blake3") for one in files}
    if not held.keys() & shipped.keys():
        return "own"

    def same(path: str) -> bool:
        known = shipped.get(path, frozenset())
        body = bodies.get(str(held[path]))
        return held[path] in known or (
            body is not None and digest(released_texts.plain(path, body)) in known
        )

    return "ours" if all(map(same, held)) else "changed"


def shipped_digests() -> Mapping[str, frozenset[str]]:
    """The digests each guidance file of ours has in a project that has it whole: this release's,
    of its text as it ships, as this installation writes it and in its plain form, and the plain
    ones of each earlier release."""
    known: defaultdict[str, set[str]] = defaultdict(set)
    for path, kept in released_texts.released().items():
        known[path].update(kept)
    generated = generated_apps(RESOURCE_ROOT)
    for host in AGENT_HOSTS:
        shipped = shipped_guidance(host, generated.get(host))
        for path in shipped.originals.keys() | shipped.written.keys():
            for body in shipped.forms(path):
                known[path] |= {digest(body), digest(released_texts.plain(path, body))}
    return {path: frozenset(digests) for path, digests in known.items()}


def _newest(read: _Reader, workspace: str) -> dict[_Key, _Version]:
    return {
        (family, name.removeprefix(f"{workspace}/")): _Version(lineage, version, json.loads(spec))
        for family, name, lineage, version, spec in read(_NEWEST, (workspace,))
    }


class _Bounds:
    """What the texts of one project may still take."""

    def __init__(self) -> None:
        self.files, self.bytes = MOST_FILES, MOST_BYTES

    def admit(self, size: int) -> bool:
        """Whether one more file of `size` is kept."""
        if size > MOST_OF_A_FILE or self.files == 0 or size > self.bytes:
            return False
        self.files, self.bytes = self.files - 1, self.bytes - size
        return True

    def give_back(self, size: int) -> None:
        """A file of `size` that was admitted is looked at again."""
        self.files, self.bytes = self.files + 1, self.bytes + size


def _seen(
    project: Path,
    root: Path,
    key: _Key,
    found: _Found,
    before: Mapping[str, dict[str, Any]],
    bounds: _Bounds,
    store: Callable[[str, bytes], None],
    changed: list[int],
) -> Seen:
    """A member as it stands, its new texts stored; `changed` takes when each file was written."""
    files: list[dict[str, Any]] = []
    named = more = 0
    name = key[1]
    for path, hosts in found.paths.items():
        last = before.get(path, {})
        known = last.get("blake3") if last.get("hosts", {}).keys() == hosts else None
        entry: dict[str, Any] = {"path": path}
        look = partial(_taken, root, project / path, path in found.links, known, bounds)
        try:
            facts, why, read = look()
            if why is None and read is None:  # written to under the look: read once more
                changed.append(wall_time_ns())
                facts, why, read = look()
            if why is None and read is None:
                raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
        except OSError as error:
            raise _Unread(path) from error
        changed.append(max(facts.st_mtime_ns, facts.st_ctime_ns))
        if read is not None:
            blake3, fresh = read
            files.append(last if fresh is None else entry | _kept(blake3, path, fresh, name, hosts))
            if fresh is not None and "not_kept" not in files[-1]:
                store(blake3, fresh)
        elif named < MOST_NAMED:
            files.append(entry | {"size": facts.st_size, "not_kept": why} | _read_by(hosts))
            named += 1
        else:
            more += 1
    spec: dict[str, Any] = {"name": _first(files, "name") or name, "files": files}
    if more:
        spec["more"] = more
    lead = "The guide every session of the project reads."
    text = _first(files, "description") or (lead if name == LEAD else name)
    return Seen(key, text, spec)


def _taken(
    root: Path, path: Path, linked: bool, before: str | None, bounds: _Bounds
) -> tuple[os.stat_result, str | None, tuple[str, bytes | None] | None]:
    """The facts of a file with why its text is not kept, or else what `_read` made of it."""
    facts = path.lstat()
    if (why := _apart(linked, facts, bounds)) is not None:
        return facts, why, None
    if (read := _read(root, path, facts, before)) is None:
        bounds.give_back(facts.st_size)
    return facts, None, read


def _apart(
    linked: bool, facts: os.stat_result, bounds: _Bounds
) -> Literal["link", "irregular", "bounds"] | None:
    """Why the text of a file is not kept, None where it is to be read."""
    if linked:
        return "link"
    if not S_ISREG(facts.st_mode):
        return "irregular"
    return None if bounds.admit(facts.st_size) else "bounds"


def _first(files: list[dict[str, Any]], field: str) -> str | None:
    return next((str(one[field]) for one in files if field in one), None)


class _Bounded(io.BufferedReader):
    """An open file, no read of which takes more than one file of a member may have."""

    def read(self, size: int | None = -1, /) -> bytes:
        whole = size is None or size < 0
        body = super().read(MOST_OF_A_FILE + 1 if whole else size)
        if len(body) > MOST_OF_A_FILE:
            raise OSError(errno.EFBIG, os.strerror(errno.EFBIG))
        return body


def _opened(path: str, flags: int) -> int:
    """Open a file that was a regular one a moment ago: a link or a pipe now in its place is
    neither followed nor waited for."""
    apart = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    return os.open(path, flags | apart)


def _read(
    root: Path, path: Path, admitted: os.stat_result, before: str | None
) -> tuple[str, bytes | None] | None:
    """The digest of the file's bytes, and the bytes where they are not those of `before`; None for
    one that was written to since it was `admitted`. One whose stamp stands since this Host read it
    is not read. One that is not the file of the project at `root` that stands there is refused."""
    fresh: list[bytes] = []
    with _Bounded(io.FileIO(path, "rb", opener=_opened)) as stream:
        facts = os.fstat(stream.fileno())
        if not _stands(root, path, facts):
            raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
        if _stamp(facts) != _stamp(admitted):
            return None
        if before is not None and held_digest(
            path, holding=before.__eq__, whole_file=True, handle=stream
        ):
            return before, None
        known = verified_file_digest(path, handle=stream, kept=fresh)
        if _stamp(os.fstat(stream.fileno())) != _stamp(facts) or len(fresh[-1]) != facts.st_size:
            return None
    return known, None if known == before else fresh[-1]


def _stands(root: Path, path: Path, opened: os.stat_result) -> bool:
    """Whether the file that was opened is the regular one at `path` itself, in a folder of the
    project: a link that has taken its place, or its folder's, leads to another."""
    here = path.lstat()
    return (
        S_ISREG(here.st_mode)
        and os.path.samestat(here, opened)
        and resolved_path(path.parent, strict=True).is_relative_to(path_spelling(root))
    )


def _stamp(facts: os.stat_result) -> tuple[int, int]:
    return facts.st_size, facts.st_mtime_ns


def _kept(blake3: str, path: str, body: bytes, name: str, hosts: frozenset[str]) -> dict[str, Any]:
    """What a version says of one file whose text is new, with what its head says of the member. A
    text the log refuses for a credential is kept as its digest alone."""
    text = body.decode("utf-8", errors="replace")
    entry: dict[str, Any] = {"blake3": blake3, "size": len(body)}
    if text_secret(text):
        return entry | {"not_kept": "credential"} | _read_by(hosts)
    return entry | _head(path, text, name, hosts)


def _read_by(hosts: Iterable[str]) -> dict[str, Any]:
    """The apps that read a file by themselves; one the shared guide hands on names none."""
    return {"hosts": {host: {} for host in sorted(hosts)}} if hosts else {}


def _head(path: str, text: str, name: str, hosts: frozenset[str]) -> dict[str, Any]:
    """What the head of a member's own file or of a skill's says: its name and its line, and for
    each app that reads it the model and the effort it takes from there. One that cannot be read
    says nothing, and its text is kept all the same."""
    entry = _read_by(hosts)
    apps = [
        one
        for one in _profiles()
        if one.host_id in hosts and PurePosixPath(path).is_relative_to(one.roles)
    ]
    if not apps and (path.startswith(_USER) or not path.endswith(f"/{name}/SKILL.md")):
        return entry
    said, _ = card(path, text)

    def lines(**fields: str | None) -> dict[str, str]:
        found = {ours: str(said.get(theirs or "") or "").strip() for ours, theirs in fields.items()}
        return {ours: one.partition("\n")[0][:_DESCRIBED] for ours, one in found.items() if one}

    for app in apps:  # an app whose helpers run on the session's own model takes none from it
        entry["hosts"][app.host_id] = lines(model=app.role_model, effort=app.role_effort)
    return entry | lines(name="name", description="description")


def card(path: str, text: str) -> tuple[Mapping[str, Any], str]:
    """The lines at the head of a member's file, and what it tells the agent: the text under them,
    or a TOML file's instructions. A file with no head is its text alone."""
    if path.endswith(".toml"):
        with suppress(tomllib.TOMLDecodeError):
            said = tomllib.loads(text)
            return said, str(said.get("developer_instructions") or "")
    elif text.startswith("---"):
        head, _, body = text.partition("\n---")
        lines = head.replace(">-\n", "").replace(">\n", "").splitlines()
        pairs = (one.partition(":") for one in lines)
        told = _MADE.sub("", body.partition("\n")[2], count=1)
        return {key.strip(): line.strip(" \"'") for key, _, line in pairs}, told
    return {}, text


def _profiles() -> list[HostProfile]:
    return [native_profile(host) for host in AGENT_HOSTS]


def _found(project: Path) -> tuple[dict[_Key, _Found], list[str], set[Path]]:
    """The members and skills of a project, with the paths that could not be listed or belong to
    none for being a link, and the folders where one may come or go. The files of every app for one
    of them are one, by its name."""
    guides, roles, skills = _places()
    paths: defaultdict[_Key, dict[str, frozenset[str]]] = defaultdict(dict)
    links: set[str] = set()
    unread: list[str] = []
    walked: set[Path] = set()
    walk = partial(_walked, project, links=links, unread=unread, walked=walked)
    for guide, hosts in guides.items():
        paths[AGENT, LEAD].update(dict.fromkeys(walk(guide), hosts))
    for (folder, suffix), hosts in roles.items():
        for path in walk(folder):
            if path.endswith(suffix) and path != folder:
                paths[AGENT, path[len(folder) + 1 : -len(suffix)]][path] = hosts
    for folder, hosts in skills.items():
        for path in walk(folder):
            paths[SKILL, path[len(folder) + 1 :].partition("/")[0]][path] = hosts
    for key in [one for one in paths if one[0] == SKILL]:
        if not any(path.endswith(f"/{key[1]}/SKILL.md") for path in paths[key]):
            del paths[key]  # a file beside the skills, or a link in a skill's place
    if project != RESOURCE_ROOT:
        shared: frozenset[str] = frozenset()  # the guide hands these to every app
        paths[AGENT, LEAD].update(dict.fromkeys(walk(f"{_USER}/guide.md"), shared))
        for family, folder in ((AGENT, f"{_USER}/cards"), (SKILL, f"{_USER}/skills")):
            for path in walk(folder):
                if (key := (family, path[len(folder) + 1 : -len(".md")])) in paths:
                    paths[key][path] = shared
    found = {
        key: _Found(dict(sorted(held.items())), frozenset(held.keys() & links))
        for key, held in paths.items()
        if held
    }
    apart = sorted(links.difference(*(one.paths for one in found.values())))
    return found, unread + apart, walked


def _places() -> tuple[
    dict[str, frozenset[str]], dict[tuple[str, str], frozenset[str]], dict[str, frozenset[str]]
]:
    """Where the apps read their guide, their helpers and their skills, each with those that do."""
    guides: defaultdict[str, set[str]] = defaultdict(set, {LEAD: set()})
    roles: defaultdict[tuple[str, str], set[str]] = defaultdict(set)
    skills: defaultdict[str, set[str]] = defaultdict(set)
    for one in _profiles():
        guides[one.guide].add(one.host_id)
        roles[one.roles, one.role_suffix].add(one.host_id)
        skills[str(PurePosixPath(one.skill).parents[1])].add(one.host_id)

    def fixed[K](places: Mapping[K, set[str]]) -> dict[K, frozenset[str]]:
        return {place: frozenset(hosts) for place, hosts in places.items()}

    return fixed(guides), fixed(roles), fixed(skills)


def _walked(
    project: Path, folder: str, *, links: set[str], unread: list[str], walked: set[Path]
) -> Iterator[str]:
    """Each file at or under `folder` by its path in the project, no link followed: each goes to
    `links`. What cannot be listed goes to `unread`; what is not there is nothing. Each folder that
    holds one goes to `walked`; where `folder` is not there, the last on its way that is."""
    at = project
    for part in PurePosixPath(folder).parts:
        holder, at = at, at / part
        if not os.path.lexists(at):
            walked.add(holder)
            at = project / folder
            break
        if _linked(at):
            walked.add(holder)
            links.add(_inside(project, at))
            yield _inside(project, at)
            return
    if at.is_file():
        walked.add(at.parent)
        yield folder
        return

    def refused(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError):
            unread.append(_inside(project, error.filename))

    for parent, folders, names in os.walk(at, onerror=refused):
        walked.add(Path(parent))
        apart = [name for name in folders if _linked(Path(parent, name))]
        folders[:] = [name for name in folders if name not in apart]
        for name in [*names, *apart]:
            path = _inside(project, Path(parent, name))
            if text_secret(path):
                unread.append("a file whose name holds a credential")
                continue
            if name in apart or Path(parent, name).is_symlink():
                links.add(path)
            yield path


def _linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _inside(project: Path, path: str | Path) -> str:
    return Path(path).relative_to(project).as_posix()


__all__ = [
    "AGENT",
    "INSTRUCTED",
    "LATER",
    "LEAD",
    "SKILL",
    "TEAM",
    "Look",
    "Seen",
    "Work",
    "card",
    "keep",
    "look_behind",
    "read_project",
    "shipped_digests",
    "whose",
]
