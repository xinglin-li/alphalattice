"""Who does a project's research and by which instructions, as the log and the kept texts say: each
member and skill by its versions, the works that began under each, and what one version changed in
the one before it.

A member's text is what its agent is told. The lines at the head of its file (its model, its effort,
its tools) are facts of the version, beside the text and not in it. Several apps may each have a
file of one member: those that say the same are one part.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath
from typing import Any, Final, NamedTuple

from alphalattice.foundation.data_layer.chain import digest
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application.native_usage import native_profile
from alphalattice.interface.local_application.project_instructions import (
    INSTRUCTED,
    LATER,
    LEAD,
    SKILL,
    TEAM,
    card,
)
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.identity import blake3_hex

OWN: Final = "own"
"""The place of what an app tells an agent."""
ADDITION: Final = "addition"
"""The place of what the person added to a member."""
_VERSIONS: Final = (
    "SELECT v.definition_id, l.family, l.name, v.version, v.text, v.spec, e.occurred_us"
    " FROM definition_lineage l JOIN definition_version v USING (definition_id)"
    " JOIN event e ON e.seq = v.registered_seq WHERE l.family IN ('agent', 'skill', 'team')"
    " AND l.name >= ?1 || '/' AND l.name < ?1 || '0' ORDER BY v.version"
)
_BEGUN: Final = (
    "SELECT json_extract(e.attrs, '$.set[1]'), json_extract(e.attrs, '$.member'),"
    f" json_extract(e.attrs, '$.{LATER}'),"
    " coalesce(json_extract(e.attrs, '$.goal'), k.goal_id, k.task_id, e.subject_id)"
    " FROM event e LEFT JOIN task k ON k.task_id = CASE e.subject_kind WHEN 'task'"
    f" THEN e.subject_id ELSE json_extract(e.attrs, '$.task') END WHERE e.type = '{INSTRUCTED}'"
    " AND e.workspace_id = ? ORDER BY e.seq"
)
_TOKENS: Final = re.compile(r"[㐀-鿿豈-﫿]|\w+|\s+|[^\w\s]")
"""A word; in Chinese, which has no spaces, a character."""
_COMPARED: Final = 4_000_000
"""The pairs of words of two texts that are held against each other at most: a passage past them is
shown as gone and come whole."""


class Version(NamedTuple):
    """One version of a member or skill."""

    number: int
    text: str
    """Its line in the registry."""
    spec: dict[str, Any]
    at_us: int


class Begun(NamedTuple):
    """A start: the work of the log it belongs to, and the member that read it, for a bundle."""

    work: str
    member: str | None
    standing: Mapping[str, int]
    """The version of each member and skill that the look found."""
    sure: bool
    """Whether they stood as the work began: nothing of theirs was written to before the look."""


class Member(NamedTuple):
    """A member or a skill of the project, with its versions, the first of them first."""

    lineage: str
    family: str
    key: str
    versions: list[Version]
    stands: bool
    """Whether the last look found it."""


class Team(NamedTuple):
    """All that is known of a workspace's project."""

    members: list[Member]
    begun: list[Begun]

    def member(self, lineage: str) -> Member | None:
        """The member or skill of this lineage."""
        return next((one for one in self.members if one.lineage == lineage), None)

    def works(self, member: Member, reader: bool) -> dict[str, set[int]]:
        """Each work of a member with every version it is known to have had there: of a `reader`
        those whose bundles it read, of any other those that began while it stood. A start whose
        version is not sure adds the work and no version."""
        found: defaultdict[str, set[int]] = defaultdict(set)
        for one in self.begun:
            asked = one.member == member.key if reader else one.member is None
            if asked and (number := one.standing.get(member.lineage)) is not None:
                found[one.work] |= {number} if one.sure else set()
        return dict(found)


def leads(member: Member) -> bool:
    """Whether a member is the guide or a skill of the session that leads the works, and so has its
    part in every one."""
    skills = {PurePosixPath(native_profile(host).skill).parent.name for host in AGENT_HOSTS}
    return member.key == LEAD or (member.family == SKILL and member.key in skills)


def project_team(log: HostLog, workspace: str) -> Team:
    """Read the team of the project a workspace belongs to."""
    versions: defaultdict[tuple[str, str, str], list[Version]] = defaultdict(list)
    for lineage, family, name, number, text, spec, at_us in log.read(_VERSIONS, (workspace,)):
        key = (lineage, family, name.removeprefix(f"{workspace}/"))
        versions[key].append(Version(number, text, json.loads(spec), at_us))
    looks = next((held for (_, family, _), held in versions.items() if family == TEAM), [])
    named = {one.number: dict(one.spec["members"]) for one in looks}
    last = named[looks[-1].number] if looks else {}
    return Team(
        [
            Member(lineage, family, key, held, lineage in last)
            for (lineage, family, key), held in versions.items()
            if family != TEAM
        ],
        [
            Begun(work, member, named.get(number, {}), not later)
            for number, member, later, work in log.read(_BEGUN, (workspace,))
        ],
    )


class Part(NamedTuple):
    """A text of a member, known by its place in it and by the apps it is for."""

    place: str
    """`OWN`, `ADDITION`, or where the file stands in the skill or the guide."""
    hosts: Mapping[str, Mapping[str, str]]
    """The apps that read it by themselves, each with the lines at the head of its file; none for
    one that the guide hands to every app."""
    name: str
    """What the text calls itself; empty for one that is named by its apps."""
    text: str | None
    lost: str | None
    """Why there is no text."""


def bodies(blobs: Path, versions: Iterable[Version]) -> dict[str, bytes]:
    """The kept files of these versions by their address, each read once however many of them hold
    it. One that is no longer there as it was kept is left out."""
    files = (one for version in versions for one in version.spec["files"] if "not_kept" not in one)
    found: dict[str, bytes] = {}
    for address in {one["blake3"] for one in files}:
        with suppress(FileNotFoundError):
            body = (blobs / blake3_hex(address)).read_bytes()
            if digest(body) == address:
                found[address] = body
    return found


def parts(kept: Mapping[str, bytes], member: Member, version: Version) -> list[Part]:
    """The texts of a version, the first the one to open on. What several apps are told in the same
    words is one."""
    found: list[Part] = []
    for one in version.spec["files"]:
        path = str(one["path"])
        place = _place(member, path)
        said, text, lost = _told(kept, one)
        hosts = {host: said | dict(named) for host, named in one.get("hosts", {}).items()}
        for at, held in enumerate(found):
            if text is not None and (held.place, held.text) == (place, text):
                found[at] = held._replace(hosts={**held.hosts, **hosts})
                break
        else:
            own = "" if place in (OWN, ADDITION) else _titled(text) or PurePosixPath(place).stem
            found.append(Part(place, hosts, own, text, lost))
    return sorted(found, key=lambda part: (part.place == ADDITION, part.place not in _FIRST))


_FIRST: Final = frozenset({OWN, LEAD, "SKILL.md"})
"""The places a member's own text stands at."""


def _place(member: Member, path: str) -> str:
    if path.startswith(".alphalattice/"):
        return ADDITION
    if member.key == LEAD:
        return path
    return path.partition(f"/{member.key}/")[2] if member.family == SKILL else OWN


def _told(
    kept: Mapping[str, bytes], one: Mapping[str, Any]
) -> tuple[dict[str, str], str | None, str | None]:
    """The facts at the head of a kept file and its text, or why there is none."""
    if (lost := one.get("not_kept")) is not None:
        return {}, None, str(lost)
    if (body := kept.get(one["blake3"])) is None:
        return {}, None, "gone"
    if b"\0" in body:
        return {}, None, "binary"
    head, text = card(str(one["path"]), body.decode("utf-8", errors="replace"))
    said = {name: str(head.get(name) or "").strip() for name in ("description", "tools")}
    return {name: line for name, line in said.items() if line}, text.strip(), None


def _titled(text: str | None) -> str:
    """The first heading of a text."""
    lines = (text or "").splitlines()
    return next((line[2:].strip() for line in lines if line.startswith("# ")), "")


def described(part: Part) -> str:
    """The line that says when an app is to call on a member or a skill."""
    return next((said["description"] for said in part.hosts.values() if "description" in said), "")


def paired(old: Sequence[Part], new: Sequence[Part]) -> list[tuple[Part, Part]]:
    """The texts of `new`, each beside what its apps were told there in `old`; last, those of `old`
    that an app has no more, for the apps that lost them. Where one of the two has none, the
    other's place stands `absent`. Apps that are told the same now and were not before are a pair
    each, so that what changed for one is not hidden by another. An app that is new there stands
    with the first of the others."""
    found: list[tuple[Part, Part]] = []
    met: defaultdict[int, set[str]] = defaultdict(set)
    for part in new:
        there = [at for at, one in enumerate(old) if one.place == part.place]
        if not there:
            found.append((_absent(part), part))
            continue
        before = {host: at for at in there for host in old[at].hosts}
        home = next((before[host] for host in part.hosts if host in before), there[0])
        apps: defaultdict[int, dict[str, Mapping[str, str]]] = defaultdict(dict)
        for host, said in part.hosts.items():
            apps[before.get(host, home)][host] = said
        for at, hosts in (apps or {home: {}}).items():
            was = old[at]
            met[at] |= was.hosts.keys() & hosts.keys()
            shared = {host: said for host, said in was.hosts.items() if host in hosts}
            found.append((was._replace(hosts=shared or was.hosts), part._replace(hosts=hosts)))
    for at, one in enumerate(old):
        lost = {host: said for host, said in one.hosts.items() if host not in met.get(at, ())}
        if lost or at not in met:
            found.append((one._replace(hosts=lost), _absent(one._replace(hosts=lost))))
    return found


def _absent(part: Part) -> Part:
    """The place of a text in a version that has none there."""
    return part._replace(text=None, lost="absent")


class Passage(NamedTuple):
    """A run of lines of two texts: `same` in both, or what stood (`old`) and what stands, by its
    words that are `same`, `gone` and `new`."""

    same: str | None
    old: str
    words: list[tuple[str, str]]


def difference(old: str, new: str) -> list[Passage]:
    """What stands otherwise in `new`, line by line, and within lines that moved word by word."""
    before, after = old.splitlines(keepends=True), new.splitlines(keepends=True)
    found, left = [], _COMPARED
    for kind, a, b, c, d in SequenceMatcher(None, before, after).get_opcodes():
        gone, come = "".join(before[a:b]), "".join(after[c:d])
        if kind == "equal":
            found.append(Passage(gone, "", []))
            continue
        was, now = _TOKENS.findall(gone), _TOKENS.findall(come)
        if (left := left - len(was) * len(now)) < 0:
            was, now = [gone], [come]
        found.append(Passage(None, gone, list(_words(was, now))))
    return found


def _words(before: Sequence[str], after: Sequence[str]) -> Iterator[tuple[str, str]]:
    """The runs of words of two passages. Two changes with nothing but a space between them are
    one, so that a line written anew reads as what went and what came, not word upon word."""
    gone = come = space = ""
    for kind, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        was, now = "".join(before[a:b]), "".join(after[c:d])
        if kind == "equal" and was.isspace():
            space = was
        elif kind == "equal":
            yield from _runs(gone, come, space + was)
            gone = come = space = ""
        elif gone or come:
            gone, come, space = gone + space + was, come + space + now, ""
        else:
            yield from _runs("", "", space)
            gone, come, space = was, now, ""
    yield from _runs(gone, come, space)


def _runs(gone: str, come: str, same: str) -> Iterator[tuple[str, str]]:
    return ((kind, text) for kind, text in (("gone", gone), ("new", come), ("same", same)) if text)


class Change(NamedTuple):
    """What a version did to the one before it."""

    added: int
    removed: int
    """The lines that came and went. A place whose text several apps have is counted once."""
    facts: tuple[str, ...]
    """The lines at a file's head that moved: `model`, `effort`, `tools`, `description`."""
    apps: bool
    """Whether other apps read it than before."""


def changed(old: Sequence[Part], new: Sequence[Part]) -> Change:
    """Compare the texts of two versions of a member."""
    moved: defaultdict[str, list[tuple[int, int]]] = defaultdict(list)
    facts: set[str] = set()
    for was, now in paired(old, new):
        moved[now.place].append(_lines(was.text, now.text))
        for host in was.hosts.keys() & now.hosts.keys():
            before, said = was.hosts[host], now.hosts[host]
            names = before.keys() | said.keys()
            facts |= {name for name in names if before.get(name) != said.get(name)}
    most = [max(counts, key=sum) for counts in moved.values()]
    apps = [{host for part in held for host in part.hosts} for held in (old, new)]
    return Change(
        sum(added for added, _ in most),
        sum(removed for _, removed in most),
        tuple(sorted(facts)),
        apps[0] != apps[1],
    )


def _lines(old: str | None, new: str | None) -> tuple[int, int]:
    before, after = (old or "").splitlines(), (new or "").splitlines()
    codes = SequenceMatcher(None, before, after).get_opcodes()
    moved = [(d - c, b - a) for kind, a, b, c, d in codes if kind != "equal"]
    return sum(added for added, _ in moved), sum(removed for _, removed in moved)


__all__ = [
    "ADDITION",
    "Begun",
    "Change",
    "Member",
    "Part",
    "Passage",
    "Team",
    "Version",
    "bodies",
    "changed",
    "described",
    "difference",
    "leads",
    "paired",
    "parts",
    "project_team",
]
