"""Build the two prepared inputs and verify the assembled public documentation."""

from __future__ import annotations

import argparse
import io
import json
import logging
import re
import shutil
from collections.abc import Iterator
from contextlib import redirect_stdout
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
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
TARGETS = {
    "a": "href",
    "link": "href",
    "img": "src",
    "script": "src",
    "source": "data-src",
    "video": "poster",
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
        if target := values.get(TARGETS.get(tag, "")):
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
