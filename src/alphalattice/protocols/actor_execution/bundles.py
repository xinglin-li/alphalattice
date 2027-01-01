"""What an agent reads: one Markdown file the Host prepared.

The required `README.md` puts the task before the material. A short bundle is one
whole read. A long bundle lists its exact, bounded line ranges at the top of the
same file. Optional Analyst excerpts can be supplied in `more.md`.
Sections keep their order and a filing stays together when it fits.

What a bundle says is the owning domain's; this module only packs it. What
the Host keeps about a bundle it wrote -- the directory, the role and the exact
submission an answer to it completes -- is an `AgentBundleRecord`, never a file
beside the bundle: an agent's files carry no hash, so its answer needs none.
An answer names the files its agent read whole (`ANSWER_READ_FIELD`): its own word,
kept beside the answer as provenance, never a condition of reading it (`answer_read`, OP11).
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from itertools import chain
from pathlib import Path
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import bundle_workspace_location
from alphalattice.kernel.files import resolved_path
from alphalattice.kernel.identity import BLAKE3_PATTERN, blake3_digest
from alphalattice.protocols.actor_execution.answers import SPECIALIST_REFERENCE_COUNT

from .projections import estimate_cl100k_proxy_tokens

BUNDLE_FILE_BYTES: int = 32 * 1024
"""A file is one whole read on every agent host. Codex hands the model at most 10,000 tokens of
one tool call's output, counted at four bytes a token, and cuts the middle of the rest: a
140,285-byte bundle read in one call came back as 35,073 tokens cut to 10,000 (
2026-09-27). 32 KB leaves the reading command room under 40,000 bytes; Claude Code reads
2,000 lines a call."""
BUNDLE_FILE_LINES: int = 1500
BUNDLE_LINE_CHARACTERS: int = 1000
BUNDLE_INDEX = "README.md"
BUNDLE_CATEGORY = "agent-bundles"
BUNDLE_ON_REQUEST = "more.md"
"""Excerpts the index lists for reading on request; the brief is sized without them."""
BUNDLE_MATERIAL = "## Material"
NATIVE_READ_BYTES = 40_000
NATIVE_READ_LINES = 2_000
NATIVE_READ_TOKENS = 10_000
READ_COMMAND_BYTES = 4_000
"""What one read's output holds besides its range: Codex's exec header and the shell's own
lines (a person's PowerShell profile printed 650 bytes on each read in the 12-14 Luna real
use). Codex 0.177.4 counts a read at four bytes a token against the budget the call names, so
a range at the whole 40,000 bytes came back cut, and its Analyst reread it in 90-line slices."""
READ_RANGE_BYTES = NATIVE_READ_BYTES - READ_COMMAND_BYTES
PACKING_RULE = (
    "One Markdown file holds the task and the material; an Analyst's routine excerpts wait in "
    "more.md, each listed in it where it stands."
)
READING_RULE = (
    "Read this file in full before you answer. When it gives line ranges, read each range once."
    f" On Codex give each read `max_output_tokens` {NATIVE_READ_TOKENS}: it then arrives whole."
)
ANALYST_CONTEXT = 200_000
"""The Analyst's working context: its shipped model's context window (Haiku, 200k tokens)."""
ANALYST_PROMPT_RESERVE = 72_000
"""Prompt space outside the rendered brief, based on the retained Daily answer call."""
ANALYST_ANSWER_ROOM = 16_000
"""Room one brief's answer needs in the Analyst's context: its reasoning, its answer file
(8 to 11 KB, about 3k tokens, in the 12-11 real use) and its submit round trip."""
ANALYST_PROMPT_LIMIT = ANALYST_CONTEXT - ANALYST_ANSWER_ROOM
"""The most one brief's prompt may estimate: the working context less its answer's room. A
brief over it is split on issuer boundaries; the limit is never cut to stay under a price
tier."""
ANALYST_PACK_ROOM = ANALYST_CONTEXT - ANALYST_PROMPT_RESERVE
"""The reading one Analyst holds after its session's own prompt: the briefs of its pack, each
with its answer's room, read one after another."""
ANALYST_EXACT_BRIEFS: Final = 16
"""The most shareable briefs packed by exact search; past it first fit packs them, as before."""
ANALYST_NOTES_SEPARATOR = "\n\n"

ANSWER_READ_FIELD = "read"
"""Beside an external answer's own fields: the names of the bundle files its agent read whole,
this index included. The Host keeps the list with the answer as provenance, reads the answer
whatever it names (OP11), and keeps it out of what it submits."""

_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")

MOMENT_READING = "{utc} (Host local: {local})"
"""Display only: preserve the UTC instant and name the serving Host's local calendar/time."""


def moment_text(value: object) -> str:
    """Read an aware instant in both clocks; a date or an absent value stays as supplied."""
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if at.tzinfo is None:
        return str(value)
    return MOMENT_READING.format(
        utc=at.astimezone(UTC).isoformat(),
        local=at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z %z"),
    )


type AgentRole = Literal["ALPHA", "ANALYST", "CRO", "DATA", "FACTOR", "PORTFOLIO", "RISK"]

CRO_COMMITTEE_AGENT: Final = "alphalattice_committee_cro"
COMMITTEE_MEMBER_AGENTS: Final = {
    "ALPHA": "alphalattice_alpha",
    "RISK": "alphalattice_risk",
    "CRO": CRO_COMMITTEE_AGENT,
}
"""Native agents for the committee role on a prepared bundle."""


def bundle_directory_key(directory: str) -> str:
    """Normalize a bundle directory to one platform-specific key.

    Callers supply an absolute directory. Path spelling follows the platform's
    separator and case rules so equivalent names share one bundle key.
    """
    return os.path.normcase(os.path.normpath(directory))


def bundle_slot(directory: str) -> str:
    """Where the Host keeps what one bundle directory binds."""
    return str(canonical_hash({"bundle_directory": bundle_directory_key(directory)}))


@dataclass(frozen=True, slots=True)
class AnalystAnswerLimits:
    """One brief's share of the sealed unit's answer capacity."""

    findings: int
    notes: int


class AgentBundleRecord(BaseModel):  # type: ignore[misc]
    """Record the Host's binding for one prepared bundle.

    The record binds the output directory, role, and exact submission
    completed by an answer. One directory holds one bundle.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["alphalattice.agent-bundle.v1"] = "alphalattice.agent-bundle.v1"
    role: AgentRole
    bundle_directory: str = Field(min_length=1, max_length=1024)
    submission: dict[str, str]
    """The domain completion request without its answer, or a generic Task id/version binding."""
    files: tuple[str, ...] = Field(min_length=1, max_length=256)
    allowed_references: tuple[str, ...] = Field(default=(), max_length=SPECIALIST_REFERENCE_COUNT)
    """Exact Task/artifact references this generic specialist bundle admits; never client text."""
    record_hash: str = Field(pattern=BLAKE3_PATTERN)
    analyst_parts: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)
    """Ordered child directories of a split Analyst unit's submission binding."""
    analyst_issuers: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)
    """Issuer scope of one brief of a split Analyst unit."""
    analyst_documents: tuple[str, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """Filing handles delivered in a bounded trial brief, including an empty set."""
    analyst_document_limit: int | None = Field(
        default=None, ge=1, le=3, exclude_if=lambda value: value is None
    )
    analyst_limits: AnalystAnswerLimits | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def _slot_matches(self) -> Self:
        if self.bundle_directory != bundle_directory_key(self.bundle_directory):
            raise ValueError("agent_bundle.directory_not_normalized")
        if self.record_hash != bundle_slot(self.bundle_directory):
            raise ValueError("agent_bundle.record_slot_mismatch")
        return self


def relocated_agent_bundle(
    directory: Path,
    workspace: Path,
    read_slot: Callable[[str], AgentBundleRecord],
    *,
    origin: Path | None = None,
) -> AgentBundleRecord | None:
    """Use the locator to name the old slot in the selected workspace's sealed store."""
    try:
        place, root = directory.resolve(), workspace.resolve()
        relative = place.relative_to(root)
        if not relative.parts:
            return None
        origin = origin if origin is not None else bundle_workspace_location(place)
        if origin is None or origin == root:
            return None
        original = bundle_directory_key(str(origin / relative))
    except (OSError, ValueError):
        return None
    try:
        record = read_slot(bundle_slot(original))
    except FileNotFoundError:
        return None
    return (
        record
        if record.bundle_directory == original and record.role in {"ANALYST", "CRO"}
        else None
    )


def bundle_origin(directory: Path, workspace: Path, original: str) -> Path | None:
    """The original root of a verified binding already placed at this directory."""
    try:
        relative = resolved_path(directory).relative_to(resolved_path(workspace))
    except ValueError:
        return None
    path = Path(original)
    depth = len(relative.parts)
    if 0 < depth < len(path.parts):
        origin = path.parents[depth - 1]
        if bundle_directory_key(str(origin / relative)) == original:
            return origin
    return None


def reopened_bundle_places(workspace: Path, original: str) -> Iterator[Path]:
    """Possible new spellings of a sealed absolute name, using only its path suffixes."""
    for relative in reversed(Path(original).parents):
        suffix = Path(original).relative_to(relative)
        if suffix.parts:
            yield workspace / suffix


@dataclass(frozen=True, slots=True)
class BundleBlock:
    """Keep related lines and their index counts together.

    A block can hold one filing's excerpts or one finding, with its counts
    for the bundle index.
    """

    lines: tuple[str, ...]
    counts: Mapping[str, int] = field(default_factory=dict)
    continuation: str | None = None


@dataclass(frozen=True, slots=True)
class BundleSection:
    """One subject of the material (an issuer): its heading and its blocks."""

    key: str
    heading: str
    blocks: tuple[BundleBlock, ...]


@dataclass(frozen=True, slots=True)
class BundleFile:
    """Hold one packed material file and its index metadata."""

    name: str
    text: str
    covers: tuple[str, ...]
    """What the file holds, as the index names it (`AAPL`, `MSFT part 2 of 3`)."""
    counts: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class BundleRoute:
    """The spellings of one held bundle's instructions, each earlier one as the index lines it
    was, and what the current one says at the index's head, under its reading rule."""

    current: tuple[str, ...]
    previous: tuple[tuple[str | BundleRoute, ...], ...] = ()
    head: str | None = None


@dataclass(frozen=True, slots=True)
class AgentBundle:
    """The files of one bundle, the index first."""

    files: tuple[tuple[str, str], ...]
    read_through: int | None = None
    """For a ranged read, the inclusive last line of the first read."""
    previous_indexes: tuple[tuple[str, int | None], ...] = ()
    """BLAKE3 digest and first read limit of each complete earlier index spelling."""
    required_tokens: int | None = field(default=None, compare=False)
    """The tokens of every file but `BUNDLE_ON_REQUEST`, as its renderer measured them, so a
    prepare that sizes, splits and packs the brief encodes its text once."""

    def text(self, name: str) -> str:
        """Read one named bundle file.

        Args:
            name: File name listed by the bundle index.

        Returns:
            The file's text.

        Raises:
            KeyError: If the bundle does not contain the name.

        """
        for file_name, text in self.files:
            if file_name == name:
                return text
        raise KeyError(name)

    def as_message(self) -> str:
        """Render the whole bundle as one text with the index first.

        The built-in agent reads this form in one call.
        """
        return "\n\n".join(
            text if name == BUNDLE_INDEX else f"<!-- file: {name} -->\n\n{text}"
            for name, text in self.files
        )

    def write(self, directory: Path) -> tuple[Path, ...]:
        """Write the bundle's files with LF into a directory.

        Args:
            directory: Destination for the index and material files.

        Returns:
            The paths written in bundle order.

        """
        directory.mkdir(parents=True, exist_ok=True)
        written = []
        for name, text in self.files:
            path = directory / name
            path.write_text(text, encoding="utf-8", newline="\n")
            written.append(path)
        return tuple(written)

    def measure(self) -> dict[str, object]:
        """Files, lines, bytes and a cl100k proxy token count, per file and in all."""
        rows = [
            {
                "name": name,
                "lines": text.count("\n") + (0 if text.endswith("\n") else 1),
                "bytes": len(text.encode("utf-8")),
                "longest_line": max((len(line) for line in text.splitlines()), default=0),
                "proxy_tokens": estimate_cl100k_proxy_tokens(text),
            }
            for name, text in self.files
        ]
        return {
            "files": len(rows),
            "lines": sum(int(str(row["lines"])) for row in rows),
            "bytes": sum(int(str(row["bytes"])) for row in rows),
            "proxy_tokens": sum(int(str(row["proxy_tokens"])) for row in rows),
            "per_file": rows,
        }


def analyst_prompt_estimate(bundle: AgentBundle) -> int:
    """Estimate the Analyst prompt it must read, with space for the native session.

    `BUNDLE_ON_REQUEST` is read only on request, so a brief that fit before still fits.
    """
    return ANALYST_PROMPT_RESERVE + _required_tokens(bundle)


def _required_tokens(bundle: AgentBundle) -> int:
    """Every file's tokens but `BUNDLE_ON_REQUEST`'s: the renderer's measure when it carried
    one, else counted here."""
    if bundle.required_tokens is not None:
        return bundle.required_tokens
    return sum(
        int(estimate_cl100k_proxy_tokens(body))
        for name, body in bundle.files
        if name != BUNDLE_ON_REQUEST
    )


def analyst_brief_tokens(bundle: AgentBundle) -> int:
    """What one brief adds to its Analyst's pack: every file's tokens, an on-request file's
    too, since the pack may read it; only that file is counted apart from the brief's measure."""
    return _required_tokens(bundle) + sum(
        int(estimate_cl100k_proxy_tokens(body))
        for name, body in bundle.files
        if name == BUNDLE_ON_REQUEST
    )


def split_analyst_bundle(
    issuers: tuple[str, ...],
    render: Callable[[tuple[str, ...], int], AgentBundle],
) -> tuple[tuple[tuple[str, ...], AgentBundle], ...]:
    """Cut an oversized Analyst brief on issuer boundaries, in packet order."""
    parts: list[tuple[tuple[str, ...], AgentBundle]] = []

    def split(scope: tuple[str, ...]) -> None:
        brief = render(scope, len(parts) + 1)
        if analyst_prompt_estimate(brief) < ANALYST_PROMPT_LIMIT:
            parts.append((scope, brief))
        elif len(scope) > 1:
            cut = len(scope) // 2
            split(scope[:cut])
            split(scope[cut:])
        else:
            raise ValueError("agent_bundle.analyst_prompt_too_large")

    cut = len(issuers) // 2
    if cut == 0:
        raise ValueError("agent_bundle.analyst_prompt_too_large")
    split(issuers[:cut])
    split(issuers[cut:])
    return tuple(parts)


def pack_analyst_briefs(tokens: Sequence[int]) -> tuple[tuple[int, ...], ...]:
    """The briefs, by their index in `tokens` (each brief's tokens, every file counted), in
    Analyst packs, each pack's briefs and their answers' room within `ANALYST_PACK_ROOM`.

    A brief too large for a pack, as one of unknown size is counted, takes a pack of its own
    first. The others share: up to `ANALYST_EXACT_BRIEFS` of them by exact search, in the fewest
    packs and then the smallest longest pack (`_fewest_shortest`); more by first fit. The packs
    are listed the most reading first, so the dispatch's first wave holds the longest; the rounds
    are the packs over the Analysts that read at once. Each pack lists its briefs in the given
    order."""
    need = [count + ANALYST_ANSWER_ROOM for count in tokens]
    alone = [at for at in range(len(tokens)) if need[at] > ANALYST_PACK_ROOM]
    shared = [at for at in range(len(tokens)) if need[at] <= ANALYST_PACK_ROOM]
    packs: list[tuple[int, ...]] = [(at,) for at in alone]
    if len(shared) <= ANALYST_EXACT_BRIEFS:
        packs += _fewest_shortest(need, shared)
    else:
        packs += _fill(tokens, shared)
    return tuple(sorted(packs, key=lambda pack: (-sum(need[at] for at in pack), pack[0])))


def _fewest_shortest(need: Sequence[int], briefs: Sequence[int]) -> list[tuple[int, ...]]:
    """`briefs` (each within the room) in the fewest packs within `ANALYST_PACK_ROOM`, and among
    those the smallest longest pack: branch and bound, largest brief first. A brief goes into
    each pack it fits, one of each load, or opens one new pack; a branch that cannot beat the
    best found, by packs and then by its longest pack, is cut."""
    order = sorted(briefs, key=lambda at: (-need[at], at))
    room = ANALYST_PACK_ROOM
    held: list[int] = []
    placed: list[list[int]] = []
    best: tuple[int, int] | None = None  # its packs, its longest pack
    best_packs: list[list[int]] = []
    left = [sum(need[at] for at in order[step:]) for step in range(len(order) + 1)]

    def place(step: int) -> None:
        nonlocal best, best_packs
        free = sum(room - used for used in held)
        fewest = len(held) + max(0, -(-(left[step] - free) // room))
        longest = max(held, default=0)
        if best is not None and (fewest, longest) >= best:
            return
        if step == len(order):
            best, best_packs = (len(held), longest), [list(pack) for pack in placed]
            return
        brief = order[step]
        tried: set[int] = set()
        for at, used in enumerate(held):
            if used in tried or used + need[brief] > room:
                continue
            tried.add(used)
            held[at] += need[brief]
            placed[at].append(brief)
            place(step + 1)
            placed[at].pop()
            held[at] -= need[brief]
        held.append(need[brief])
        placed.append([brief])
        place(step + 1)
        placed.pop()
        held.pop()

    place(0)
    return [tuple(sorted(pack)) for pack in best_packs]


def _fill(tokens: Sequence[int], briefs: Iterable[int]) -> tuple[tuple[int, ...], ...]:
    """`briefs` in the fewest packs that hold them within `ANALYST_PACK_ROOM`: first fit,
    largest brief first, each pack's briefs in the given order."""
    room = ANALYST_PACK_ROOM
    packs: list[list[int]] = []
    held: list[int] = []
    for index in sorted(briefs, key=lambda at: (-tokens[at], at)):
        need = tokens[index] + ANALYST_ANSWER_ROOM
        place = next((at for at, used in enumerate(held) if used + need <= room), None)
        if place is None:
            packs.append([index])
            held.append(need)
        else:
            packs[place].append(index)
            held[place] += need
    return tuple(tuple(sorted(pack)) for pack in packs)


def wrap_text(text: str, limit: int = BUNDLE_LINE_CHARACTERS) -> list[str]:
    """Wrap source text into lines no longer than ``limit``.

    Paragraphs remain separate. Within a paragraph, whitespace folds; long
    text wraps at sentences, then spaces, then by character for an oversized
    word.
    """
    lines: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        folded = " ".join(paragraph.split())
        if not folded:
            continue
        if lines:
            lines.append("")
        row = ""
        for sentence in _SENTENCE_END.split(folded):
            for piece in _fit(sentence, limit):
                if row and len(row) + 1 + len(piece) > limit:
                    lines.append(row)
                    row = piece
                else:
                    row = f"{row} {piece}" if row else piece
        if row:
            lines.append(row)
    return lines


def _fit(sentence: str, limit: int) -> Iterable[str]:
    if len(sentence) <= limit:
        yield sentence
        return
    row = ""
    for word in sentence.split(" "):
        while len(word) > limit:
            if row:
                yield row
                row = ""
            yield word[:limit]
            word = word[limit:]
        if row and len(row) + 1 + len(word) > limit:
            yield row
            row = word
        else:
            row = f"{row} {word}" if row else word
    if row:
        yield row


def pack_sections(sections: Sequence[BundleSection], *, stem: str) -> tuple[BundleFile, ...]:
    """Fill the sections into files in order, by size (`PACKING_RULE`)."""
    files: list[BundleFile] = []
    lines: list[str] = []
    covers: list[str] = []
    counts: dict[str, int] = {}

    def flush() -> None:
        nonlocal lines, covers, counts
        if lines:
            name = f"{stem}-{len(files) + 1:02d}.md"
            files.append(
                BundleFile(
                    name=name, text="\n".join(lines) + "\n", covers=tuple(covers), counts=counts
                )
            )
        lines, covers, counts = [], [], {}

    def fits(extra: Sequence[str]) -> bool:
        return _within_bound([*lines, "", *extra] if lines else extra)

    def add(part: Sequence[str], label: str, part_counts: Mapping[str, int]) -> None:
        if lines:
            lines.append("")
        lines.extend(part)
        covers.append(label)
        for key, value in part_counts.items():
            counts[key] = counts.get(key, 0) + value

    for section in sections:
        whole = _section_lines(section.heading, section.blocks)
        whole_counts = _counts(section.blocks)
        if fits(whole):
            add(whole, section.key, whole_counts)
            continue
        if _within_bound(whole):
            flush()
            add(whole, section.key, whole_counts)
            continue
        parts = _split(section)
        flush()
        for index, blocks in enumerate(parts, start=1):
            heading = f"{section.heading} (part {index} of {len(parts)})"
            part = _section_lines(heading, blocks)
            if not fits(part):
                flush()
            add(part, f"{section.key} part {index} of {len(parts)}", _counts(blocks))
    flush()
    return tuple(files)


def answer_read(answer: Mapping[str, object]) -> tuple[dict[str, object], tuple[str, ...]]:
    """An external answer's own fields, and the bundle files it names as read whole.

    `ANSWER_READ_FIELD` lists the file names, each once in the order given; a list that is
    missing or holds no names names none. The list is the agent's own word, kept beside its
    answer as provenance: the Host reads the answer whatever it names (OP11).
    """
    named = answer.get(ANSWER_READ_FIELD)
    read = (
        tuple(dict.fromkeys(value for value in named if isinstance(value, str)))
        if isinstance(named, list)
        else ()
    )
    own = {key: value for key, value in answer.items() if key != ANSWER_READ_FIELD}
    return own, read


def compose_bundle(
    index_lines: Sequence[str | BundleRoute], files: Sequence[BundleFile]
) -> AgentBundle:
    """Compose the task and packed material as one document."""
    bundle = _compose_index(index_lines, files)
    earlier = []
    for route in index_lines:
        for lines in route.previous if isinstance(route, BundleRoute) else ():
            spelled = (lines if line is route else (line,) for line in index_lines)
            held = _compose_index(tuple(chain.from_iterable(spelled)), files)
            if held != bundle:
                digest = blake3_digest(held.text(BUNDLE_INDEX).encode("utf-8"))
                earlier.append((digest, held.read_through))
    return replace(bundle, previous_indexes=tuple(earlier)) if earlier else bundle


def _compose_index(
    index_lines: Sequence[str | BundleRoute], files: Sequence[BundleFile]
) -> AgentBundle:
    title, *task = index_lines
    heads = [part.head for part in task if isinstance(part, BundleRoute) and part.head]
    index = [title, "", READING_RULE, *heads, "", *task]
    wrapped = []
    for part in index:
        if isinstance(part, BundleRoute):
            for line in part.current:
                wrapped.extend(_route_rows(line))
        else:
            wrapped.extend([part] if len(part) <= BUNDLE_LINE_CHARACTERS else wrap_text(part))
    if files:
        wrapped.extend(("", BUNDLE_MATERIAL))
    return single_file_bundle("\n".join(wrapped), tuple(value.text for value in files))


def _route_rows(line: str) -> list[str]:
    if len(line) <= BUNDLE_LINE_CHARACTERS:
        return [line]
    # Wrap the prose around a command. Splitting the command can start a new
    # shell statement or change the bytes of a quoted path.
    return [
        row
        for index, part in enumerate(re.split(r"(`[^`]+`)", line))
        for row in ([part] if index % 2 else wrap_text(part))
    ]


def single_file_bundle(task: str, materials: Sequence[str]) -> AgentBundle:
    """Write the task and native-bounded material in one file, with inclusive ranges."""
    task = task.rstrip("\n") + "\n"
    material = ["\n" + value.rstrip("\n") + "\n" for value in materials]
    body = task + "".join(material)
    if _native_read_fits(body):
        return AgentBundle(((BUNDLE_INDEX, body),))

    parts = [*_task_reading_parts(task), *material]
    lead = "## Read ranges\n\nRead this file once per inclusive line range, in order.\n\n"
    digits = len(str(body.count("\n") + len(parts) + lead.count("\n") + 1))
    # Reserve each range row at its widest possible spelling, so the real table fits.
    example = f"- Lines {'9' * digits}-{'9' * digits}\n"
    prefix = ""
    groups = _read_groups(parts, prefix)
    range_count = 0
    while range_count != len(groups):
        range_count = len(groups)
        prefix = lead + example * range_count + "\n"
        groups = _read_groups(parts, prefix)

    first = 1
    ranges = []
    for group in groups:
        last = first + group.count("\n") - 1
        ranges.append((first, last))
        first = last + 1
    header = lead + "".join(f"- Lines {start}-{end}\n" for start, end in ranges) + "\n"
    first_group, *remaining = groups
    first_read = header + first_group.removeprefix(prefix)
    return AgentBundle(((BUNDLE_INDEX, first_read + "".join(remaining)),), ranges[0][1])


def _native_read_fits(text: str) -> bool:
    """Whether one native read returns `text` whole beside the command's own lines: every read
    range, and so every material part, which a range never divides, leaves `READ_COMMAND_BYTES`."""
    return (
        text.count("\n") <= NATIVE_READ_LINES
        and len(text.encode("utf-8")) <= READ_RANGE_BYTES
        and estimate_cl100k_proxy_tokens(text) <= NATIVE_READ_TOKENS
    )


def _read_groups(parts: Sequence[str], prefix: str) -> list[str]:
    groups = []
    current = prefix
    for part in parts:
        if current and not _native_read_fits(current + part):
            groups.append(current)
            current = ""
        current += part
    groups.append(current)
    return groups


def _task_reading_parts(text: str) -> list[str]:
    """Keep the task together when it fits, and otherwise its paragraphs."""
    if _native_read_fits(text):
        return [text]
    parts = []
    for paragraph in re.split(r"(?<=\n\n)(?=[^\n])", text):
        if _native_read_fits(paragraph):
            parts.append(paragraph)
        else:
            parts.extend(paragraph.splitlines(keepends=True))
    return parts


def _section_lines(heading: str, blocks: Sequence[BundleBlock]) -> list[str]:
    lines = [heading]
    for block in blocks:
        lines.append("")
        lines.extend(block.lines)
    return lines


def _counts(blocks: Iterable[BundleBlock]) -> dict[str, int]:
    total: dict[str, int] = {}
    for block in blocks:
        for key, value in block.counts.items():
            total[key] = total.get(key, 0) + value
    return total


def _bytes(lines: Sequence[str]) -> int:
    return sum(len(line.encode("utf-8")) + 1 for line in lines)


def _within_bound(lines: Sequence[str]) -> bool:
    return (
        len(lines) <= BUNDLE_FILE_LINES
        and _bytes(lines) <= BUNDLE_FILE_BYTES
        and _native_read_fits("\n".join(lines) + "\n\n")
    )


def _split(section: BundleSection) -> list[tuple[BundleBlock, ...]]:
    """Split a section that exceeds one file's bounds.

    A citation block stays whole when it fits a native read. A citation that
    alone exceeds that limit repeats its alias on continuation reads.
    """
    digits = len(str(sum(len(block.lines) for block in section.blocks)))
    number = "9" * digits
    heading = f"{section.heading} (part {number} of {number})"
    pieces: list[BundleBlock] = []
    for block in section.blocks:
        if _native_read_fits("\n".join(_section_lines(heading, (block,))) + "\n\n"):
            pieces.append(block)
            continue
        chunk: list[str] = []
        first = True
        for line in block.lines:
            if chunk and not _within_bound([heading, "", *chunk, line]):
                pieces.append(BundleBlock(tuple(chunk), block.counts if first else {}))
                chunk = [block.continuation] if block.continuation else []
                first = False
            chunk.append(line)
        if chunk:
            pieces.append(BundleBlock(tuple(chunk), block.counts if first else {}))
    parts: list[list[BundleBlock]] = [[]]
    for piece in pieces:
        candidate = [*parts[-1], piece]
        if parts[-1] and not _within_bound(_section_lines(heading, candidate)):
            parts.append([piece])
        else:
            parts[-1] = candidate
    return [tuple(part) for part in parts if part]


__all__ = [
    "ANSWER_READ_FIELD",
    "BUNDLE_FILE_BYTES",
    "BUNDLE_FILE_LINES",
    "BUNDLE_INDEX",
    "BUNDLE_LINE_CHARACTERS",
    "BUNDLE_MATERIAL",
    "PACKING_RULE",
    "READING_RULE",
    "AgentBundle",
    "AgentBundleRecord",
    "AgentRole",
    "BundleBlock",
    "BundleFile",
    "BundleRoute",
    "BundleSection",
    "answer_read",
    "bundle_directory_key",
    "bundle_slot",
    "compose_bundle",
    "pack_sections",
    "single_file_bundle",
    "wrap_text",
]
