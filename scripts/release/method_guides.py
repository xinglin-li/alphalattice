"""Package the exact upstream sections named by the product's method records."""

from __future__ import annotations

import argparse
import ast
import inspect
import json
import re
import tomllib
from base64 import urlsafe_b64encode
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from typing import Any, Final

ROOT = Path(__file__).resolve().parents[2]
BUNDLE: Final = Path("src/alphalattice/foundation/resources/knowledge/library-guides.json")
RECORDS: Final = Path("src/alphalattice/methods")
UPSTREAM: Final = {
    "scikit-learn": (
        "1.10.0",
        "6bc0bbcca5e0d30fec68ec4be8363e5a1a787516",
        "COPYING",
        "50d6a9d340f19ab355609917993114daf5f47e3161067bcf34955bbd05cd9cb0",
    ),
    "scipy": (
        "1.18.1",
        "e4e854eaa8f18d807cd3496028e257e36caa93cc",
        "LICENSE.txt",
        "221e59f5e910fd7f94e44f0dac77436a11338c285c6346232e4a850a50da0e94",
    ),
    "statsmodels": (
        "0.15.0",
        "278ff9950636cdd4939b4055e339a8e681d79cab",
        "LICENSE.txt",
        "1ca78e1dec9dcebc55f3b96a862317f23e76422c5fc943568d955aad1f6b5fad",
    ),
}
# Digests of the verbatim cuts and notices from UPSTREAM's revisions. They are
# kept outside the bundle so the wheel can verify its contents offline.
SECTION_DIGESTS: Final = {
    (
        "6bc0bbcca5e0d30fec68ec4be8363e5a1a787516",
        "doc/modules/model_evaluation.rst",
        "Brier score loss",
    ): "3cde53578e1f134cf47a664a7eb073a3d83dd074456c9cc8d17d14c2652a9e84",
    (
        "278ff9950636cdd4939b4055e339a8e681d79cab",
        "docs/source/stats.rst",
        "Multiple Tests and Multiple Comparison Procedures",
    ): "cc3d449004a243254f9c0f8a60475dfebcf534f3bd940d6d76dbc0dcbc416059",
    (
        "6bc0bbcca5e0d30fec68ec4be8363e5a1a787516",
        "doc/modules/decomposition.rst",
        "Exact PCA and probabilistic interpretation",
    ): "d8d4b0afd59f739936db643e8e0beebc92dfb424f3378b5b90d5d89b864cc869",
    (
        "e4e854eaa8f18d807cd3496028e257e36caa93cc",
        "doc/source/tutorial/stats/hypothesis_spearmanr.md",
        "Spearman correlation coefficient",
    ): "bb9e8bdf257263f960b3284047257a15b1462b329c1a281bd82dbb2852ea2c54",
    (
        "6bc0bbcca5e0d30fec68ec4be8363e5a1a787516",
        "doc/modules/cross_validation.rst",
        "Time Series Split",
    ): "40e6ba246552269d4561a45c592f19aa2965bd111b123fd07aecbd9818d77d37",
}
LIMIT: Final = 3_000_000
_MARKDOWN_HEADING = re.compile(r"(#{1,6}) +(.+?) *#*$")
_FENCE = re.compile(r" {0,3}([~\x60])\1{2,}")
_RST_RULE = re.compile(r"([=\-~^*+_\x60\"'<>.!:#])\1{2,}")


def _rst_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    levels: dict[str, int] = {}
    headings = []
    for at, (line, rule) in enumerate(pairwise(lines)):
        title, underline = line.rstrip(), rule.rstrip()
        if (
            title
            and not title.startswith((" ", "\t", ".. "))
            and (at == 0 or not lines[at - 1].strip())
            and len(underline) >= len(title)
            and _RST_RULE.fullmatch(underline)
        ):
            level = levels.setdefault(underline[0], len(levels))
            headings.append((at, level, title))
    return headings


def _markdown_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    headings = []
    fence = None
    for at, line in enumerate(lines):
        if boundary := _FENCE.match(line):
            mark = boundary[1]
            if fence == mark or fence is None:
                fence = None if fence == mark else mark
        elif fence is None and (heading := _MARKDOWN_HEADING.fullmatch(line.rstrip())):
            headings.append((at, len(heading[1]), heading[2].strip()))
    return headings


def section(text: str, heading: str, suffix: str) -> str:
    """Use the exact heading up to its next sibling or ancestor, including nested sections."""
    lines = text.splitlines(keepends=True)
    read = _rst_headings if suffix == ".rst" else _markdown_headings
    headings = read(lines)
    found = [(at, level) for at, level, title in headings if title == heading]
    if len(found) != 1:
        raise ValueError(f"guide.section_not_unique: {heading!r} ({len(found)} matches)")
    start, level = found[0]
    end = next((at for at, depth, _ in headings if at > start and depth <= level), len(lines))
    return "".join(lines[start:end]).rstrip("\r\n") + "\n"


def _references(root: Path) -> dict[str, dict[str, str]]:
    kept = {}
    records = sorted(file for file in (root / RECORDS).iterdir() if file.suffix == ".json")
    for file in records:
        if guide := json.loads(file.read_bytes()).get("guide"):
            kept[file.stem] = guide
    return kept


def _releases(
    root: Path, references: dict[str, dict[str, str]]
) -> dict[str, tuple[str, str, str, str]]:
    lock = tomllib.loads((root / "uv.lock").read_text("utf-8"))
    releases = {}
    for guide in references.values():
        distribution = guide["distribution"]
        if distribution not in UPSTREAM:
            raise ValueError(f"guide.upstream_release_missing: {distribution}")
        release, revision, _, _ = UPSTREAM[distribution]
        locked = {row["version"] for row in lock["package"] if row["name"] == distribution}
        if locked != {release} or guide["revision"] != revision:
            raise ValueError(
                f"guide.upstream_release_changed: {distribution} "
                f"lock={sorted(locked)} guide={guide['revision']}"
            )
        releases[distribution] = UPSTREAM[distribution]
    return releases


def _license_key(guide: dict[str, str]) -> str:
    return f"{guide['distribution']}@{guide['revision']}"


def _verify_text(kind: str, key: str, text: str, expected: str | None) -> None:
    if expected is None or sha256(text.encode("utf-8")).hexdigest() != expected:
        raise ValueError(f"guide.{kind}_does_not_match_pinned_source: {key}")


def _section_digest(guide: dict[str, str]) -> str | None:
    return SECTION_DIGESTS.get((guide["revision"], guide["path"], guide["section"]))


def _read_source(source: Path, relative: str) -> str:
    path = (source / relative).resolve()
    if not path.is_relative_to(source.resolve()):
        raise ValueError(f"guide.source_path_outside_revision: {relative}")
    return path.read_bytes().decode("utf-8")


def _def_doc(raw: bytes, obj: Any, start: int) -> ast.Constant | ast.JoinedStr | None:
    for node in ast.walk(ast.parse(raw)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and (
            node.name == obj.__name__
            and min([node.lineno, *(part.lineno for part in node.decorator_list)]) == start
        ):
            break
    else:
        return None
    first = node.body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
        return first.value
    for statement in node.body:
        if (
            isinstance(statement, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "__doc__"
                for target in statement.targets
            )
            and isinstance(statement.value, (ast.Constant, ast.JoinedStr))
        ):
            return statement.value
    return None


def _installed_literal(
    name: str, obj: Any, home: Path
) -> tuple[Path, bytes, ast.Constant | ast.JoinedStr] | None:
    source = inspect.unwrap(obj)
    if not (inspect.isclass(source) or inspect.isroutine(source)):
        source = type(source)
    try:
        path = Path(inspect.getfile(source))
        _, start = inspect.getsourcelines(source)
    except (OSError, TypeError):
        # SciPy installs the literals it uses to document its generated special ufuncs.
        package, _, member = name.rpartition(".")
        if package != "scipy.special":
            return None
        path = home / "scipy/special/_add_newdocs.py"
        if not path.is_file():
            return None
        raw = path.read_bytes()
        for call in ast.walk(ast.parse(raw)):
            if (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "add_newdoc"
                and len(call.args) == 2
                and isinstance(call.args[0], ast.Constant)
                and call.args[0].value == member
                and isinstance(call.args[1], ast.Constant)
            ):
                return path, raw, call.args[1]
        return None
    raw = path.read_bytes()
    node = _def_doc(raw, source, start)
    return (path, raw, node) if node is not None else None


def api_sources() -> dict[str, dict[str, Any]]:
    """Locate installed literals and bind only ranges that match the callable's docstring."""
    from importlib.metadata import distribution

    from alphalattice.capabilities.domain_contracts.environment import package_versions
    from alphalattice.capabilities.knowledge.library_guides import (
        installed_literal_text,
        installed_passage_ranges,
    )
    from alphalattice.capabilities.knowledge.methods import (
        library_distribution,
        library_object,
        methods,
    )

    locator = {}
    for name in sorted({name for record in methods().values() for name in record.library}):
        package = library_distribution(name)
        home = Path(distribution(package).locate_file("")).resolve()
        obj = library_object(name)
        found, doc = _installed_literal(name, obj, home), inspect.getdoc(obj)
        if found is None or not doc:
            continue
        path, raw, node = found
        if node.end_lineno is None or node.end_col_offset is None:
            continue
        lines = raw.splitlines(keepends=True)
        start = sum(map(len, lines[: node.lineno - 1])) + node.col_offset
        end = sum(map(len, lines[: node.end_lineno - 1])) + node.end_col_offset
        literal = raw[start:end]
        ranges = installed_passage_ranges(installed_literal_text(literal), doc)
        if not ranges:
            continue
        ((_, release),) = package_versions((package,))
        locator[name] = {
            "path": path.resolve().relative_to(home).as_posix(),
            "version": release,
            "offset": start,
            "length": end - start,
            "checksum": urlsafe_b64encode(sha256(raw).digest()).decode("ascii").rstrip("="),
            "size": len(raw),
            "passages": [list(span) for span in ranges],
        }
    return locator


def check_api_sources(root: Path) -> None:
    from alphalattice.capabilities.domain_contracts.environment import package_versions
    from alphalattice.capabilities.knowledge.library_guides import installed_source_path
    from alphalattice.capabilities.knowledge.methods import library_distribution, methods

    held = json.loads((root / BUNDLE).read_bytes())["api_sources"]
    declared = {name for record in methods().values() for name in record.library}
    if extra := held.keys() - declared:
        raise ValueError(f"guide.api_sources_undeclared: {sorted(extra)}")
    current = api_sources()
    for name, pinned in held.items():
        if pinned == current.get(name):
            continue
        package = library_distribution(name)
        ((_, release),) = package_versions((package,))
        if release == pinned["version"] and installed_source_path(package, pinned) is not None:
            raise ValueError(f"guide.api_sources_stale: {name}")


def compile_guides(root: Path, sources: Path) -> dict[str, Any]:
    """Read prepared, pinned sources without fetching anything."""
    references = _references(root)
    releases = _releases(root, references)
    pages, notices = {}, {}
    for key, guide in references.items():
        distribution, revision = guide["distribution"], guide["revision"]
        release, _, license_path, notice_digest = releases[distribution]
        location = (sources / distribution / revision).resolve()
        if not location.is_relative_to(sources.resolve()):
            raise ValueError(f"guide.source_revision_outside_inputs: {key}")
        path = guide["path"]
        content = section(_read_source(location, path), guide["section"], Path(path).suffix)
        _verify_text("section", key, content, _section_digest(guide))
        license_key = _license_key(guide)
        if license_key not in notices:
            notice = _read_source(location, license_path)
            _verify_text("notice", license_key, notice, notice_digest)
            notices[license_key] = notice
        pages[key] = {"source": guide, "version": release, "text": content}
    return {"guides": pages, "licenses": notices, "api_sources": api_sources()}


def check_guides(root: Path) -> None:
    """A wheel includes precisely the recorded sections and their upstream notices."""
    raw = (root / BUNDLE).read_bytes()
    if len(raw) >= LIMIT:
        raise ValueError("guide.bundle_too_large")
    bundle = json.loads(raw)
    expected = _references(root)
    releases = _releases(root, expected)
    pages = bundle["guides"]
    if pages.keys() != expected.keys():
        raise ValueError("guide.bundle_does_not_match_method_records")
    for key, guide in expected.items():
        page = pages[key]
        if page["source"] != guide or page["version"] != releases[guide["distribution"]][0]:
            raise ValueError(f"guide.section_stale: {key}")
        _verify_text("section", key, page["text"], _section_digest(guide))
    notices = bundle["licenses"]
    if notices.keys() != {_license_key(guide) for guide in expected.values()}:
        raise ValueError("guide.bundle_licenses_do_not_match_sources")
    for key, notice in notices.items():
        _verify_text("notice", key, notice, releases[key.partition("@")[0]][3])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", required=True, type=Path)
    args = parser.parse_args()
    payload = json.dumps(compile_guides(ROOT, args.sources), ensure_ascii=False, indent=1) + "\n"
    if len(payload.encode("utf-8")) >= LIMIT:
        raise ValueError("guide.bundle_too_large")
    (ROOT / BUNDLE).write_text(payload, encoding="utf-8", newline="\n")
    check_guides(ROOT)


if __name__ == "__main__":
    from alphalattice.kernel.config import maintainer_entry

    maintainer_entry(main)()
