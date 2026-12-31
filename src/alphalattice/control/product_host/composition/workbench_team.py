"""The team of the project a workspace belongs to, for the Workbench's Team page: each member and
skill with whose it is, its newest version and the works done under it; and one of them opened, its
versions with the text of one or what moved between two."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from alphalattice.control.product_host.composition.committee import reads_bundles
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.goals.standing import listed_works
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.data_layer.root import data_root
from alphalattice.interface.local_application.native_usage import native_profile
from alphalattice.interface.local_application.project_instructions import shipped_digests, whose
from alphalattice.interface.local_application.project_team import (
    ADDITION,
    Member,
    Part,
    Team,
    Version,
    bodies,
    changed,
    described,
    difference,
    leads,
    paired,
    parts,
    project_team,
)
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.kernel.config import AGENT_HOSTS, UNNAMED
from alphalattice.kernel.identity import blake3_hex

BEFORE: Final = "before"
"""The version held against another where none is named: the one before it, or after the first."""


def read_workbench_team(query: Mapping[str, list[str]]) -> dict[str, object]:
    """The page's read: everyone, or one `member` with one `text` of its `version`, by the key the
    answer gives each, and beside the version `against` it what moved."""
    if set(query) - {"member", "version", "against", "text"}:
        raise LocalWebError("workbench.query_field_unknown")
    if (opened := opened_log()) is None:
        return refused("experience.history_unavailable")
    log, workspace = opened
    team, listed = project_team(log, workspace), listed_works(log, workspace)
    if (lineage := _optional(query, "member")) is None:
        shipped = shipped_digests()
        rows = [_row(team, one, listed, shipped) for one in team.members]
        return {"status": "TEAM", "members": rows}
    if (member := team.member(lineage)) is None:
        raise LocalWebError("local_web.query_parameter_invalid:member")
    return {"status": "TEAM_MEMBER"} | _opened(team, member, listed, query)


def _works(team: Team, member: Member) -> dict[str, set[int]]:
    return team.works(member, reads_bundles(member.key))


def _row(
    team: Team,
    member: Member,
    listed: frozenset[str],
    shipped: Mapping[str, frozenset[str]],
    held: Mapping[str, bytes] | None = None,
) -> dict[str, Any]:
    """A member's row; the texts already `held` for its page serve, and no other is read there."""
    newest = member.versions[-1]
    source = whose(newest.spec["files"], shipped, held or {})
    if source == "changed" and held is None:  # its texts tell an earlier release's from theirs
        source = whose(newest.spec["files"], shipped, bodies(data_root() / "blobs", [newest]))
    return {
        "id": member.lineage,
        "family": member.family,
        "key": member.key,
        "name": newest.spec["name"],
        "says": newest.text,
        "source": source,
        "stands": member.stands,
        "version": newest.number,
        "changed_at": _at(newest),
        "works": len(listed & _works(team, member).keys()),
        "known": reads_bundles(member.key) or leads(member),
        "apps": _apps({host for one in newest.spec["files"] for host in one.get("hosts", {})}),
    }


def _opened(
    team: Team, member: Member, listed: frozenset[str], query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """One version with what it did to the one before it, or two beside one another with what
    moved between them: the texts of two versions are read at most, and each once."""
    works = [at for work, at in _works(team, member).items() if work in listed]
    under = Counter(number for at in works for number in at)
    shown = _numbered(member, query, "version") or member.versions[-1]
    against = _against(member, query, shown)
    before = against or next(
        (one for one in member.versions if one.number == shown.number - 1), None
    )
    held = bodies(data_root() / "blobs", [shown] if before is None else [shown, before])
    texts = parts(held, member, shown)
    earlier = [] if before is None else parts(held, member, before)
    pairs = paired(earlier, texts) if against else [(one, one) for one in texts]
    choices = [now for _, now in pairs]
    asked = _optional(query, "text")
    at = _first_moved(pairs) if asked is None and against else _asked(choices, asked)
    gone, chosen = pairs[at]
    change = None if before is None else changed(earlier, texts)._asdict()
    answer = _row(team, member, listed, shipped_digests(), held) | {
        "versions": [
            {"number": one.number, "at": _at(one), "works": under[one.number]}
            for one in reversed(member.versions)
        ],
        "texts": [
            {
                "key": _key(one),
                "name": one.name,
                "addition": one.place == ADDITION,
                "apps": _apps(one.hosts),
            }
            for one in choices
        ],
        "heads": [head for one in texts if one.place == texts[0].place for head in _heads(one)],
        "text": _key(chosen),
        "change": change,
        "shown": _side(shown, chosen),
    }
    if against is None:
        return answer
    return answer | {
        "against": _side(against, gone),
        "described": _passages(described(gone), described(chosen)),
        "passages": _passages(gone.text or "", chosen.text or ""),
    }


def _against(member: Member, query: Mapping[str, list[str]], shown: Version) -> Version | None:
    """The version beside the one shown: never the same one, and none where there is no other."""
    if (asked := _optional(query, "against")) is None:
        return None
    named = None if asked == BEFORE else _numbered(member, query, "against")
    if named is not None and named.number != shown.number:
        return named
    earlier = [one for one in member.versions if one.number < shown.number]
    later = [one for one in member.versions if one.number > shown.number]
    return next(iter(earlier[-1:] + later), None)


def _passages(old: str, new: str) -> list[dict[str, Any]]:
    return [
        {"same": one.same} if one.same is not None else {"old": one.old, "words": one.words}
        for one in difference(old, new)
    ]


def _first_moved(pairs: Sequence[tuple[Part, Part]]) -> int:
    """The first text that is not what it was; where every one is, the first."""
    moved = ((was.text, was.lost) != (now.text, now.lost) for was, now in pairs)
    return next((at for at, one in enumerate(moved) if one), 0)


def _side(version: Version, part: Part) -> dict[str, Any]:
    """A version's text, and what each app takes from the head of its file."""
    return {
        "number": version.number,
        "heads": _heads(part),
        "text": part.text,
        "lost": part.lost,
    }


def _heads(part: Part) -> list[dict[str, str]]:
    """What each app takes from the head of a member's file."""
    return [
        {"app": native_title(host), **said} for host, said in part.hosts.items() if host != UNNAMED
    ]


def _numbered(member: Member, query: Mapping[str, list[str]], name: str) -> Version | None:
    if (asked := _optional(query, name)) is None:
        return None
    found = [one for one in member.versions if str(one.number) == asked]
    if not found:
        raise LocalWebError(f"local_web.query_parameter_invalid:{name}")
    return found[0]


def _key(part: Part) -> str:
    """The name a text goes by in the page's address: its place as a digest, since a place can be a
    path, and the first of the apps it is for."""
    return f"{blake3_hex(digest(part.place.encode()))[:12]}.{next(iter(part.hosts), '')}"


def _asked(texts: Sequence[Part], key: str | None) -> int:
    """Where the text asked for stands, by its place and the app it is for; where this version has
    none there, the first."""
    place, _, app = (key or "").partition(".")
    there = [at for at, one in enumerate(texts) if _key(one).partition(".")[0] == place]
    return next((at for at in there if app in texts[at].hosts), (there or [0])[0])


def _apps(hosts: Any) -> list[str]:
    """The apps by their names, in the order the product has them."""
    return [native_title(host) for host in AGENT_HOSTS if host in hosts and host != UNNAMED]


def native_title(host: str) -> str:
    """An app's own name; its id for one this release no longer has."""
    return native_profile(host).title if host in AGENT_HOSTS else host


def _at(version: Version) -> str:
    return datetime.fromtimestamp(version.at_us / 1_000_000, UTC).isoformat()


__all__ = ["read_workbench_team"]
