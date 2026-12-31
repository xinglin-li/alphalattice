"""Build the two prepared inputs and verify the assembled public documentation."""

from __future__ import annotations

import argparse
import io
import json
import logging
import lzma
import re
import shutil
from collections.abc import Callable, Iterator, Mapping
from contextlib import redirect_stdout
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import yaml

EXAMPLE = re.compile(
    r"^\x60{3}python docs-example[^\n]*\n(.*?)^\x60{3}\s*"
    r"^\x60{3}text\s*\n(.*?)^\x60{3}$",
    re.M | re.S,
)
NAMED_EXAMPLE = re.compile(r"^\x60{3}python docs-example", re.M)
# Two pages stand as they were written: the versions before 0.3.0 are told in English alone, and
# 0.2.13's report keeps the sections its agent gave it.
AS_WRITTEN = {
    "docs/guide/handbook/release-notes/",
    "docs/examples/0.2.13/positions-2026-12-08/",
}
FUNCTION = re.compile(
    r"^\| \[[^\]]+\]\(\.\./(?P<page>[^)#]+)\)\{#(?P<id>[a-z0-9-]+)\}"
    r" \| .+ \| (?P<since>[\d.]+) \|$",
    re.M,
)
"""A function in the overview: its page, its id and the version it is from."""
FIGURE = re.compile(r"(?<![\w.])\d+\.\d+(?![\w.])")
TARGETS = {
    "a": ("href",),
    "link": ("href",),
    "img": ("src",),
    "script": ("src",),
    "source": ("data-src", "srcset"),
    "video": ("poster",),
}


class Page(HTMLParser):
    """The local targets and IDs as emitted in the published document."""

    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.sections: set[str] = set()
        self.links: list[str] = []
        self.math = 0
        self.markdown = ""
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if anchor := values.get("id"):
            self.ids.add(anchor)
            if tag in {"h2", "h3"}:
                self.sections.add(anchor)
        for name in TARGETS.get(tag, ()):
            if target := values.get(name):
                self.links.append(target)
        if tag == "link" and values.get("type") == "text/markdown":
            self.markdown = values.get("href") or ""
        if tag == "div" and values.get("class") == "math":
            self.math += 1


def unreadable(error: OSError) -> None:
    raise error


def files_under(root: Path) -> Iterator[Path]:
    for directory, _, files in root.walk(on_error=unreadable):
        yield from (directory / name for name in files)


def inventory(stage: Path) -> dict[str, str]:
    """The public source bytes the two builds may read."""
    roots = (stage / "input", stage / "markdown")
    files = [file for root in roots for file in files_under(root)] + [
        stage / "mkdocs.en.yml",
        stage / "mkdocs.zh.yml",
    ]
    return {
        file.relative_to(stage).as_posix(): sha256(file.read_bytes()).hexdigest()
        for file in sorted(files)
    }


SPOKEN = re.compile(r"\\(?:mathrm|operatorname)\{(\w+)\}|(\\[A-Za-z]+)|([A-Za-z])")
"""A word, a command or a letter of a formula."""
SHAPES = re.compile(
    r"\\(?:frac|sqrt|sum|prod|int|left|right|q?quad|bar|hat|tilde|widehat|math\w+|text|cdot|times"
    r"|max|min|in|le|ge|ne|[lr]Vert|[lr]vert|top|infty|ln|exp|partial|approx|log|displaystyle|perp"
    r"|tfrac|big|Big|arg|Pr|mid|dots|[lr]ceil|[lr]floor|varphi)"
)
BRACED = r"\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}"


def symbols(tex: str) -> set[str]:
    """The letters a formula speaks with, without their indices and the marks over them."""
    flat = re.sub(rf"[_^](?:{BRACED}|\\[A-Za-z]+|\w)", "", tex)
    flat = re.sub(r"\\(?:begin|end)\{\w+\}", "", flat)
    found = {word or name or letter for word, name, letter in SPOKEN.findall(flat)}
    return {one for one in found if not SHAPES.fullmatch(one)}


def explained(records: Mapping[str, Any], shared: list[dict[str, str]]) -> None:
    """Every symbol of a record's formulas is one of the notation's, in the notation's sense, or is
    explained in the record's own words."""
    kept, faults = {one["base"]: one["said"] for one in shared}, []
    for key, record in records.items():
        words = " ".join(formula.where.en for formula in record.formulas).replace("{{", "{")
        places = [(m.start(), m.end(), symbols(m[1])) for m in re.finditer(r"\$([^$]+)\$", words)]
        for symbol in sorted(set().union(*(symbols(one.tex) for one in record.formulas), set())):
            near = [
                words[max(0, start - 90) : end + 90]
                for start, end, held in places
                if symbol in held
            ]
            if symbol in kept:
                if near and not any(re.search(kept[symbol], text, re.I) for text in near):
                    faults.append(f"{key}: {symbol} is not what the notation says it is")
            elif not near:
                faults.append(f"{key}: no word explains {symbol}")
    if faults:
        raise ValueError("\n".join(faults))


def releases(root: Path) -> tuple[str, str]:
    """The newest release the notes tell, and the one that follows it."""
    told = (root / "docs/public-source/release-notes.md").read_text("utf-8")
    newest = max(
        (one for one in re.findall(r"^## (\d[\d.]*)", told, re.M)),
        key=lambda one: tuple(map(int, one.split("."))),
    )
    major, minor, patch, *_ = newest.split(".")
    return newest, f"{major}.{minor}.{int(patch) + 1}"


def functions(root: Path) -> dict[str, dict[str, str]]:
    """Each function of the overview page: its page, code and test, which stand, and its version, a
    released one or the next."""
    site = root / "docs" / "site"
    told: dict[str, dict[str, str]] = yaml.safe_load((site / "functions.yml").read_text("utf-8"))
    released = (root / "docs/public-source/release-notes.md").read_text("utf-8")
    versions = set(re.findall(r"^## (\d[\d.]*)", released, re.M))
    major, minor, patch, *_ = max(tuple(map(int, one.split("."))) for one in versions)
    versions |= {f"{major}.{minor}.{patch + 1}", f"{major}.{minor + 1}.0"}  # the one being made
    for language in ("en", "zh"):
        overview = (site / "prose" / language / "guide/what-it-does.md").read_text("utf-8")
        shown = {row["id"]: (row["page"], row["since"]) for row in FUNCTION.finditer(overview)}
        stands = {name: (row["page"], row["since"]) for name, row in told.items()}
        if odd := sorted({name for name, _ in shown.items() ^ stands.items()}):
            raise ValueError(f"docs/site/functions.yml and the {language} overview differ: {odd}")
    for name, row in told.items():
        file, _, test = row["test"].partition("::")
        missing = [
            what
            for what, stands in {
                "page": all((site / "prose" / one / row["page"]).is_file() for one in ("en", "zh")),
                "code": (root / row["code"]).is_file(),
                "test": (root / file).is_file()
                and re.search(rf"\bdef {test}\(", (root / file).read_text("utf-8")),
                "since": row["since"] in versions,
            }.items()
            if not stands
        ]
        if missing:
            raise ValueError(f"docs/site/functions.yml: {name} names no {', '.join(missing)}")
    return told


def recorded(value: Any) -> Iterator[float]:
    """Every number a record holds, and every one its sentences name."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for one in value:
            yield from recorded(one)
    elif isinstance(value, str):
        yield from map(float, re.findall(r"\d+(?:\.\d+)?", value))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield float(value)


EXAMPLE_PAGES = (
    "research/strategy",
    "research/versions",
    "research/factors",
    "guide/strategy-lead",
)
"""The pages of research that tell the example's figures beside the first study's own page."""


def read_example(root: Path) -> tuple[dict[str, Any], Callable[[str, str], Any]]:
    """The example workspace's own record, and what one of its addresses answers in a language,
    where `{study}` in an address is the first study."""
    assets = root / "src/alphalattice/interface/local_application/assets"
    held = json.loads(lzma.decompress((assets / "example.json.xz").read_bytes()))

    def read(language: str, address: str) -> Any:
        named = address.replace("{study}", held["research"][language])
        return json.loads(held["files"][held["reads"][f"{language} /api/{named}"]])

    return held, read


def check_first_study(root: Path) -> None:
    """The example is told with its own figures: the first study's table of versions row by row, and
    every figure with a decimal as a number of that study, its versions, a later one or a factor
    test."""
    example, read = read_example(root)
    for language in ("en", "zh"):
        page = root / "docs/site/prose" / language / "examples/momentum-trials.md"
        text = page.read_text("utf-8")
        study = read(language, "experience-research?goal_id={study}")
        tries = study["tries"]
        rows = [
            [cell.strip() for cell in line.strip("|\n ").split("|")]
            for line in text.partition("data-chart")[2].partition("</figure>")[0].splitlines()
            if line.startswith("|")
        ][2:]
        ends = tries[-1]["mark"]
        said = [
            [one["name"], *(f"{value:.2f}" for value in (one["t"], one["mark"], ends))]
            for one in tries
        ]
        if rows != said:
            raise ValueError(f"{page}: its versions differ from the example's: {said}")
        others = [
            json.loads(example["files"][at])
            for address, at in example["reads"].items()
            if address.startswith(f"{language} /api/experience-research?")
        ]
        judged = [read(language, f"workbench/try?trial={one['trial']}") for one in tries]
        kept = [{key: one.get(key) for key in ("strategy", "list", "at_costs")} for one in judged]
        falls = [
            1 - came[-1] / max(came)
            for one in judged
            if (came := [value for value in one["came_to"]["strategy"] if value is not None])
        ]
        factors = read(language, "workbench/factors")
        numbers = set(recorded([others, kept, falls, factors, [one["t"] for one in tries]]))
        stands = {
            f"{abs(value) * scale:.{places}f}"
            for value in numbers
            for scale in (1, 100)
            for places in (1, 2)
        }
        apart = {
            f"{abs(one['mark_today' if later else 'mark'] - best['t']):.2f}"
            for best in [max(tries, key=lambda one: one["t"])]
            for one in tries
            for later in (True, False)
        }
        for told in (page, *(page.parents[1] / f"{name}.md" for name in EXAMPLE_PAGES)):
            shown = re.sub(r"^\x60{3}.*?^\x60{3}", "", told.read_text("utf-8"), flags=re.M | re.S)
            odd = sorted(set(FIGURE.findall(shown)) - stands - apart)
            if odd:
                raise ValueError(f"{told}: figures the example's record does not hold: {odd}")


def told_figures(answer: dict[str, Any]) -> dict[str, float]:
    """What the page of one answer may tell, each by its name: a change keeps its sign, and what the
    rule trailed by is above zero only where it trailed."""
    claim, book, listed = answer["claim"], answer["strategy"], answer["held_list"]
    steps = {one["step"]: one for one in claim["priced_again"]["steps"]}
    at = {step: one["yearly_return"] for step, one in steps.items()}
    (cash,) = (one["points"] for one in answer["causes"] if one["cause"] == "cash")
    return {
        "claimed": claim["yearly"],
        "at_the_close": at["at_the_close"],
        "at_the_open": at["its_costs"],
        "cost": steps["its_days"]["basis_points_a_side"],
        "after_costs": at["its_days"],
        "judged": book["yearly_return"],
        "unexplained": at["at_the_close"] - claim["yearly"],
        "for_the_open": at["its_costs"] - at["at_the_close"],
        "for_costs": at["its_days"] - at["its_costs"],
        "for_all_days": book["yearly_return"] - at["its_days"],
        "listed": listed["yearly_return"],
        "trailed": -100 * answer["lead"]["yearly"],
        "cash_cost": -100 * cash,
        "trading_cost": 100 * (book["costs_a_year"] - listed["costs_a_year"]),
    }


def check_kept_answers(root: Path) -> None:
    """A page told with one answer names it in its row of functions.yml. The answer's file holds the
    rows and sentences the page tells it in: each stands on the page with the answer's own figures
    in its places, and the page has no other percentage and no other figure with a decimal."""
    site = root / "docs/site"
    for row in yaml.safe_load((site / "functions.yml").read_text("utf-8")).values():
        if "answer" not in row:
            continue
        kept = json.loads((root / row["answer"]).read_text("utf-8"))
        figures = told_figures(kept["answer"])
        for language in ("en", "zh"):
            page = site / "prose" / language / row["page"]
            text = page.read_text("utf-8")
            for told in (one.format(**figures) for one in kept["told"][language]):
                if text.count(told) != 1:
                    raise ValueError(f"{page}: its kept answer says: {told}")
                text = text.replace(told, "")
            if odd := re.findall(rf"{FIGURE.pattern}|\d+(?=\s?%)", re.sub(r"\.(?=\s)", " ", text)):
                raise ValueError(f"{page}: figures its kept answer does not tell: {odd}")


def check_generated(stage: Path) -> None:
    expected = json.loads((stage / "generated.json").read_text(encoding="utf-8"))
    actual = inventory(stage)
    if changed := [
        key
        for key in sorted(actual.keys() | expected.keys())
        if actual.get(key) != expected.get(key)
    ]:
        raise ValueError(f"generated documentation changed: {', '.join(changed)}")


def glyphs(stage: Path, theme: Path) -> str:
    """The Chinese glyphs used by the generated pages and their controls."""
    paths = sorted(path for path in files_under(stage / "input" / "zh") if path.suffix == ".md")
    paths.extend((theme / "main.html", theme / "assets" / "site.js"))
    written = "".join(path.read_text(encoding="utf-8") for path in paths)
    return "".join(sorted({character for character in written if ord(character) >= 0x3000}))


def check_glyphs(stage: Path) -> None:
    theme = Path(__file__).parent / "site" / "theme"
    actual = set(glyphs(stage, theme))
    kept = set((theme / "assets" / "noto-docs-glyphs.txt").read_text(encoding="utf-8").rstrip("\n"))
    if actual != kept:
        added = "".join(sorted(actual - kept))
        removed = "".join(sorted(kept - actual))
        raise ValueError(f"Noto Sans SC subset is stale. Added: {added}; removed: {removed}.")


def check_examples(stage: Path) -> None:
    """Execute declared offline examples and verify their checked output."""
    seen: set[tuple[str, str]] = set()
    for path in sorted(path for path in files_under(stage / "input") if path.suffix == ".md"):
        text = path.read_text(encoding="utf-8")
        examples = EXAMPLE.findall(text)
        if len(examples) != len(NAMED_EXAMPLE.findall(text)):
            raise ValueError(f"{path}: each declared example needs an adjacent output block")
        for source, expected in examples:
            if (source, expected) in seen:
                continue
            with redirect_stdout(io.StringIO()) as out:
                exec(compile(source, str(path), "exec"), {"__name__": "__main__"})
            if out.getvalue().rstrip() != expected.rstrip():
                raise ValueError(f"{path}: example output changed: {out.getvalue()!r}")
            seen.add((source, expected))


def public_pages(site: Path) -> Iterator[tuple[Path, Path]]:
    for file in sorted(path for path in files_under(site / "docs") if path.name == "index.html"):
        folder = file.relative_to(site).parent
        yield folder, file


def check_told(html: dict[str, Page], told: list[str]) -> None:
    """Every address the product gives for a section opens that section on the built site."""
    for address in told:
        link = urlsplit(address)
        page = html.get(unquote(link.path).removeprefix("/"))
        if page is None or (link.fragment and unquote(link.fragment) not in page.ids):
            raise ValueError(f"the search gives an address no page has: {address}")


def verify(site: Path, root: str, told: list[str]) -> None:
    """Read the built pages, internal links, anchors and Markdown twins."""
    html = {}
    for folder, source in public_pages(site):
        page = Page(source.read_text(encoding="utf-8"))
        html[folder.as_posix() + "/"] = page
        served = urlsplit(page.markdown)
        base = urlsplit(root)
        if (served.scheme, served.netloc) != (base.scheme, base.netloc):
            raise ValueError(f"{source}: invalid Markdown address {page.markdown}")
        markdown = unquote(served.path).removeprefix(base.path)
        download = (site / markdown).resolve()
        if not download.is_relative_to(site.resolve()) or download.suffix != ".md":
            raise ValueError(f"{source}: invalid Markdown path {markdown}")
        if not download.is_file():
            raise ValueError(f"{source}: missing Markdown {markdown}")
        formulas = (
            sum(row == "$$" for row in download.read_text(encoding="utf-8").splitlines()) // 2
        )
        if formulas != page.math:
            raise ValueError(f"{source}: expected {formulas} formulas, read {page.math}")

    check_told(html, told)
    for path, page in html.items():
        if path.startswith("docs/zh/") or path in AS_WRITTEN:
            continue
        chinese_page = html.get("docs/zh/" + path.removeprefix("docs/"))
        if chinese_page and (missing := page.sections - chinese_page.ids):
            raise ValueError(f"{path}: sections the Chinese page lacks: {sorted(missing)}")

    english = {path.removeprefix("docs/") for path in html if not path.startswith("docs/zh/")}
    chinese = {path.removeprefix("docs/zh/") for path in html if path.startswith("docs/zh/")}
    if english != chinese or not english:
        raise ValueError(f"unpaired pages: {', '.join(sorted(english ^ chinese))}")
    source_page = "guide/handbook/data-sources/"
    en_sources, zh_sources = (
        {anchor for anchor in html[f"{prefix}{source_page}"].ids if anchor.startswith("source-")}
        for prefix in ("docs/", "docs/zh/")
    )
    if not en_sources or en_sources != zh_sources:
        raise ValueError("The data sources reference must have the same rows in both languages")

    base = urlsplit(root)
    for path, page in html.items():
        for link in page.links:
            endpoint = urlsplit(urljoin(root + path, link))
            if endpoint.scheme != base.scheme or endpoint.netloc != base.netloc:
                continue
            local = unquote(endpoint.path).removeprefix(base.path)
            if not local.startswith("docs/"):
                continue  # The product homepage and its install anchor are served separately.
            if local.endswith("index.html"):
                local = local.removesuffix("index.html")
            if local in html:
                if endpoint.fragment and unquote(endpoint.fragment) not in html[local].ids:
                    raise ValueError(f"{path}: missing anchor {link}")
            elif not (site / local).is_file():
                raise ValueError(f"{path}: missing local target {link}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path, help="the prepared site inputs")
    parser.add_argument(
        "--examples-only", action="store_true", help="check examples on the product interpreter"
    )
    args = parser.parse_args()
    stage = args.stage.resolve()
    check_generated(stage)
    check_glyphs(stage)
    if args.examples_only:
        check_examples(stage)
        check_first_study(Path(__file__).resolve().parent.parent)
        check_kept_answers(Path(__file__).resolve().parent.parent)
        return
    logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")

    from mkdocs.commands.build import build
    from mkdocs.config import load_config

    for language in ("en", "zh"):
        build(load_config(config_file=str(stage / f"mkdocs.{language}.yml")))
    check_generated(stage)
    public = stage / "site"
    shutil.copytree(stage / "html" / "en", public / "docs")
    shutil.copytree(stage / "html" / "zh", public / "docs" / "zh")
    shutil.copytree(stage / "markdown", public, dirs_exist_ok=True)
    config = yaml.safe_load((stage / "mkdocs.en.yml").read_text(encoding="utf-8"))
    told = json.loads((stage / "search.json").read_text(encoding="utf-8"))
    verify(public, config["site_url"].removesuffix("docs/"), told)


if __name__ == "__main__":
    main()
