"""Prepare the bilingual MkDocs inputs and Markdown downloads from their owners."""

from __future__ import annotations

import argparse
import inspect
import json
import posixpath
import re
import shutil
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import yaml
from verify_reference import glyphs, inventory

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "docs" / "site"
PUBLIC_SOURCE = ROOT / "docs" / "public-source"
LANGUAGES = ("en", "zh")
PUBLIC_SITE = "https://alphalattice.dev/"
PREFIXES = {"en": "docs/", "zh": "docs/zh/"}
TITLES = {
    "en": {
        "use": "In AlphaLattice",
        "calculation": "The calculation",
        "parameters": "Parameters",
        "returns": "Returns",
        "notes": "Notes and limits",
        "see": "See also",
        "examples": "Examples",
        "fields": "Answer fields",
        "name": "Name",
        "meaning": "Meaning",
        "kind": "Type",
        "admission": "Admission",
        "required": "Required",
        "optional": "Optional",
    },
    "zh": {
        "use": "在 AlphaLattice 中使用",
        "calculation": "计算方法",
        "parameters": "参数",
        "returns": "返回值",
        "notes": "说明与限制",
        "see": "另见",
        "examples": "示例",
        "fields": "返回字段",
        "name": "名称",
        "meaning": "含义",
        "kind": "类型",
        "admission": "要求",
        "required": "必填",
        "optional": "选填",
    },
}
ANSWER_FIELDS = {
    "strategy judge": {
        "word": (
            "Verdict with the trials recorded at the test (text).",
            "按检验当时的记录给出的判定。用文本表示。",
        ),
        "word_today": (
            "Verdict with the trials recorded today (text).",
            "按当前记录给出的判定。用文本表示。",
        ),
        "lead.yearly": (
            "Lead over the control (return fraction per year).",
            "相对对照组合的超额收益。用每年的小数收益率表示。",
        ),
        "lead.error": (
            "Block standard error (return fraction per year).",
            "区块标准误。用每年的小数收益率表示。",
        ),
        "lead.needed_today": (
            "Lead needed with the current trial count (return fraction per year).",
            "按当前试验次数需达到的超额收益。用每年的小数收益率表示。",
        ),
    },
}
FENCE = chr(96) * 3


def read_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8", newline="\n")


def heading(title: str, anchor: str, *, subsection: bool = False) -> str:
    return f"{'###' if subsection else '##'} {title} {{#{anchor}}}"


def fenced(kind: str, content: str) -> str:
    return f"{FENCE}{kind}\n{content}\n{FENCE}"


def cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def grid(columns: list[str], rows: list[list[str]]) -> str:
    return "\n".join(
        "| " + " | ".join(cell(value) for value in row) + " |"
        for row in (columns, ["---"] * len(columns), *rows)
    )


def examples(example: dict[str, Any], words: dict[str, str]) -> list[str]:
    return [
        heading(words["examples"], "examples"),
        example["given"],
        fenced("python docs-example", "\n".join(example["run"])),
        fenced("text", "\n".join(example["prints"])),
        example["means"],
    ]


def answer_fields(key: str, language: str) -> list[str]:
    fields = ANSWER_FIELDS.get(key)
    if not fields:
        return []
    words = TITLES[language]
    lane = LANGUAGES.index(language)
    rows = [[f"{chr(96)}{name}{chr(96)}", meaning[lane]] for name, meaning in fields.items()]
    return [
        heading(words["fields"], "answer-fields"),
        grid([words["name"], words["meaning"]], rows),
    ]


def method(key: str, language: str, pages: dict[str, str]) -> tuple[dict[str, str], str]:
    """Render the same localized method projection the product supplies."""
    from alphalattice.capabilities.knowledge.methods import in_code, method_told, methods

    named, item, words = methods()[key], method_told(key, language), TITLES[language]
    title = item["name"]
    sections = [f"# {title}"]
    command = "strategy judge" if key == "strategy-lead" else None
    if command:
        sections += [
            heading(words["use"], "in-alphalattice"),
            fenced("console", f"alphalattice {command} my-idea"),
            f"[{command}](../commands/strategy-judge.md)",
            *answer_fields(command, language),
        ]
    sections.extend((heading(words["calculation"], "calculation"), item["how"]))
    signatures = []
    for reference in named.code:
        call = in_code(reference)
        if callable(call):
            signatures.append(f"{call.__name__}{inspect.signature(call, eval_str=False)}")
    if signatures:
        sections.append(fenced("python", "\n".join(signatures)))
    sections.extend((heading(words["returns"], "returns", subsection=True), item["gives"]))
    sections.extend((heading(words["notes"], "notes"), item["assumes"], item["needs"]))
    parts = [method_told(part["id"], language) for part in item["parts"]]
    for record in (item, *parts):
        for formula in record["formulas"]:
            sections.extend(
                (f"**{formula['gives']}**", f"$$\n{formula['tex']}\n$$", formula["where"])
            )
    sections.extend(item["fails"].values())
    if item.get("ours"):
        sections.append(item["ours"])
    for source in item["sources"]:
        sections.append(f"[{source['cited']}: {source['title']}]({source['address']})")
    related = [
        f"[{part['name']}]({Path(pages[part['id']]).name})"
        for part in item["parts"]
        if part["id"] in pages
    ]
    related.extend(f"[{part['name']}]({part['address']})" for part in item["library"])
    if guide := item.get("guide"):
        related.append(f"[{guide['name']}]({guide['address']})")
    if related:
        sections.extend((heading(words["see"], "see-also"), " · ".join(related)))
    if example := item.get("example"):
        sections.extend(examples(example, words))
    return {"title": title, "description": item["question"]}, "\n\n".join(sections)


def command(key: str, language: str, declarations: dict[str, Any]) -> tuple[dict[str, str], str]:
    """Render a command's declared use, fields, conditions and recorded example."""
    words = TITLES[language]
    contract = declarations["operations"]
    reference = declarations["requests"]["commands"][key]["reference"]
    (operation,) = contract["commands"][key]
    mandatory = contract["fields"][operation]["required"]
    permitted = contract["fields"][operation]["allowed"]
    operand = contract["positional"].get(operation)
    signature = f"alphalattice {key}" + (f" <{operand}>" if operand else "")
    rows = [
        [
            f"{chr(96)}{field if field == operand else contract['flags'][field]}{chr(96)}",
            " / ".join(contract["types"][field]),
            words["required" if field in mandatory else "optional"],
        ]
        for field in permitted
    ]
    sections = [
        f"# {key}",
        heading(words["use"], "in-alphalattice"),
        fenced("console", signature),
        heading(words["parameters"], "parameters"),
        grid([words["name"], words["kind"], words["admission"]], rows),
    ]
    for group, flags in contract["conditional_arguments"].get(key, {}).items():
        explanation = reference["options"][group][language]
        named = ", ".join(f"{chr(96)}{flag}{chr(96)}" for flag in flags)
        sections.append(f"**{named}**\n\n{explanation}")
    sections.extend(answer_fields(key, language))
    sections.extend(
        (
            heading(words["notes"], "notes"),
            reference["instead"][language],
            reference["next"][language],
        )
    )

    case = reference["example"]
    fields = [field.removeprefix("data.") for field in case["fields"]]
    recorded = declarations["command-examples"][key]
    if set(fields) != recorded.keys():
        raise ValueError(f"{key}: declared example fields differ from its recorded answer")
    shown = {field: recorded[field] for field in fields}
    sections.extend(
        (
            heading(words["examples"], "examples"),
            fenced("console", case["line"]),
            fenced("json", json.dumps(shown, indent=2, ensure_ascii=False)),
        )
    )
    return {"title": key, "description": reference["when"][language]}, "\n\n".join(sections)


def legacy_links(text: str, old: str, route: str, routes: dict[str, str]) -> str:
    """Keep local guide links local, and identify links that leave the documentation."""
    here = PurePosixPath("docs/public-source", old).parent

    def move(match: re.Match[str]) -> str:
        address = match.group(1)
        link = urlsplit(address)
        if link.scheme or link.netloc or not link.path or link.path.startswith("/"):
            return match.group(0)
        destination = posixpath.normpath(str(here / link.path))
        if migrated := routes.get(destination):
            resolved = (
                migrated
                if urlsplit(migrated).netloc
                else posixpath.relpath(migrated, PurePosixPath(route).parent.as_posix())
            )
        else:
            tree = (ROOT / destination).resolve()
            if not tree.is_relative_to(ROOT) or not tree.exists():
                raise ValueError(f"{old}: missing source link {address}")
            kind = "tree" if tree.is_dir() else "blob"
            resolved = f"https://github.com/xinglin-li/alphalattice/{kind}/main/{destination}"
        return "](" + urlunsplit(("", "", resolved, link.query, link.fragment)) + ")"

    lines, fenced_by = [], ""
    for line in text.splitlines():
        if marker := re.match(r"^\s*([~\x60]{3,})", line):
            sign = marker[1][0]
            if not fenced_by or fenced_by == sign:
                fenced_by = "" if fenced_by else sign
        lines.append(line if fenced_by else re.sub(r"\]\(([^)\s]+)\)", move, line))
    return "\n".join(lines)


def manuscript(
    page: dict[str, Any], language: str, routes: dict[str, str]
) -> tuple[dict[str, str], str]:
    path, old = page["path"], page.get("legacy", {}).get(language)
    source = PUBLIC_SOURCE / old if old else SITE / "prose" / language / path
    incoming = source.read_bytes()
    text = incoming.decode("utf-8-sig").replace("\r\n", "\n")
    if text.startswith("---\n"):
        _, metadata, text = text.split("---\n", 2)
        front = yaml.safe_load(metadata)
    else:
        title = re.search(r"^# (.+)$", text, re.M)
        if not title:
            raise ValueError(f"{source}: missing first-level title")
        front = {"title": title[1]}
    text = text.lstrip("\n")
    if old:
        return front, legacy_links(text, old, path, routes)
    prefix = re.escape(PUBLIC_SITE + PREFIXES[language])
    rebased = re.sub(
        rf"\]\({prefix}([^\s#?]+?\.md)(?=[)#?])",
        lambda match: "](" + posixpath.relpath(match[1], PurePosixPath(path).parent.as_posix()),
        text,
    )
    return front, rebased


def markdown_download(content: str, description: str) -> str:
    """Keep next-page links, formulas, examples and tables in their plain-text form."""
    content = re.sub(r"!\[\]\(icon:\w+\) ?", "", content)
    content = re.sub(r"\n\{: [^\n]+}|(?<=\))\{ [^}\n]*\}", "", content)
    content = re.sub(r" \{#[^}\n]*}$", "", content, flags=re.M)
    content = re.sub(r"</?(?:div|figure|details)[^>]*>\n?", "", content)
    content = re.sub(r"<(?:figcaption|summary)>(.*?)</(?:figcaption|summary)>", r"**\1**", content)
    if description:
        first, _, rest = content.partition("\n")
        content = f"{first}\n\n{description}\n{rest}"
    return content


def configuration(
    stage: Path, language: str, site: str, layout: dict[str, Any], titles: dict[str, str]
) -> None:
    groups = layout["groups"]
    nav = {}
    tabs = {}
    for page in layout["pages"]:
        path, group = page["path"], page["group"]
        name, tab = groups[group][language], groups[group]["tab"]
        nav.setdefault(name, []).append({titles[path]: path})
        tabs.setdefault(
            tab,
            path.removesuffix("index.md") if path == "index.md" else path.removesuffix(".md") + "/",
        )
    other = "zh" if language == "en" else "en"
    config = read_yaml(SITE / f"mkdocs.{language}.yml")
    config["extra"].update(
        other=site + PREFIXES[other],
        other_path=urlsplit(site + PREFIXES[other]).path,
        tabs=[
            {"id": name, "title": row[language], "url": tabs[name] or "."}
            for name, row in layout["tabs"].items()
            if name in tabs
        ],
        group_tabs={row[language]: row["tab"] for row in groups.values()},
    )
    config.update(
        INHERIT=str(ROOT / "mkdocs.yml"),
        theme={"custom_dir": str(SITE / "theme")},
        hooks=[str(ROOT / "docs" / "reference_hooks.py")],
        docs_dir=str(stage / "input" / language),
        site_dir=str(stage / "html" / language),
        site_url=site + PREFIXES[language],
        nav=[{name: pages} for name, pages in nav.items()],
    )
    write(
        stage / f"mkdocs.{language}.yml",
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
    )


def prepare(
    stage: Path,
    site: str,
    *,
    command_root: Path = ROOT / "src/alphalattice/interface/local_application",
) -> None:
    """Write an isolated input tree without touching the source or a previous build."""
    stage.mkdir(parents=True, exist_ok=False)
    site = site.rstrip("/") + "/"
    layout = tomllib.loads((SITE / "navigation.toml").read_text(encoding="utf-8"))
    declarations = {
        name: json.loads((command_root / f"{name}.json").read_bytes())
        for name in ("requests", "operations", "command-examples")
    }
    records = {page["record"]: page["path"] for page in layout["pages"] if page["kind"] == "method"}
    index = ["# AlphaLattice documentation"]
    for language in LANGUAGES:
        routes = {}
        for page in layout["pages"]:
            legacy = page.get("legacy", {})
            for old_language, old in legacy.items():
                route = page["path"]
                if len(legacy) > 1 and old_language != language:
                    route = site + PREFIXES[old_language] + route.removesuffix(".md") + "/"
                routes[f"docs/public-source/{old}"] = route
        index.append("\n## " + ("English" if language == "en" else "简体中文"))
        titles = {}
        for page in layout["pages"]:
            route, kind = page["path"], page["kind"]
            if kind == "method":
                metadata, content = method(page["record"], language, records)
            elif kind == "command":
                metadata, content = command(page["record"], language, declarations)
            else:
                metadata, content = manuscript(page, language, routes)
            title, description = metadata["title"], metadata.get("description", "")
            if route in titles:
                raise ValueError(f"{route}: repeated navigation entry")
            titles[route] = title
            metadata["tab"] = layout["groups"][page["group"]]["tab"]
            front = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False)
            write(stage / "input" / language / route, f"---\n{front}---\n\n{content}")
            write(
                stage / "markdown" / PREFIXES[language] / route,
                markdown_download(content, description),
            )
            index.append(f"- [{title}]({site}{PREFIXES[language]}{route})")
        assets = SITE / "prose" / language / "assets"
        if assets.is_dir():
            shutil.copytree(assets, stage / "input" / language / "assets")
        configuration(stage, language, site, layout, titles)
    write(stage / "markdown" / "docs" / "llms.txt", "\n".join(index))
    shutil.copyfile(SITE / "NOTICE.md", stage / "markdown" / "docs" / "NOTICE.md")
    write(stage / "noto-docs-glyphs.txt", glyphs(stage, SITE / "theme"))
    write(stage / "generated.json", json.dumps(inventory(stage), indent=2, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for the site inputs")
    parser.add_argument("--site-url", default=PUBLIC_SITE)

    parser.add_argument(
        "--command-root",
        type=Path,
        default=ROOT / "src/alphalattice/interface/local_application",
        help="directory holding a declaration tree when proving an unmerged command change",
    )
    args = parser.parse_args()
    prepare(
        args.output.resolve(),
        args.site_url,
        command_root=args.command_root.resolve(),
    )


if __name__ == "__main__":
    main()
