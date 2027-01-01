"""Prepare the bilingual MkDocs inputs and Markdown downloads from their owners."""

from __future__ import annotations

import argparse
import inspect
import json
import posixpath
import re
import shutil
import tomllib
from collections.abc import Iterable
from functools import cache, partial
from pathlib import Path, PurePosixPath
from statistics import NormalDist
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import numpy as np
import yaml
from drawing import drawn
from task_page import Page
from verify_reference import explained, functions, glyphs, inventory, read_example, releases

from alphalattice.capabilities.knowledge.known import known_sources
from alphalattice.capabilities.knowledge.methods import (
    in_code,
    library_page,
    method_told,
    methods,
)
from alphalattice.capabilities.knowledge.pages import page_sections, with_example_intro
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.validation.chance import bar
from alphalattice.interface.local_application.cli_contract import EXIT_CODES
from alphalattice.interface.local_application.glossary import glossary
from alphalattice.interface.local_application.tool_shelf import method_uses
from alphalattice.protocols.plugin_contract.source_reference import Language, source_rows

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "docs" / "site"
PUBLIC_SOURCE = ROOT / "docs" / "public-source"
LANGUAGES = ("en", "zh")
PUBLIC_SITE = "https://alphalattice.dev/"
CASES = yaml.safe_load((SITE / "cases.yml").read_text("utf-8"))
NOTATION = SITE / "notation.yml"
OUTCOMES = SITE / "outcomes.yml"
PREFIXES = {"en": "docs/", "zh": "docs/zh/"}
TITLES = {
    "en": {
        "use": "In AlphaLattice",
        "when": " ({})",
        "verdicts": "How to read the result",
        "says": "Result",
        "met": "When",
        "calculation": "The calculation",
        "sources": "Sources",
        "uses": "Methods it uses",
        "real": "In the example",
        "follows": " Source: {}.",
        "colon": ": ",
        "python": "In Python",
        "since": "Available since {}.",
        "parameters": "Parameters",
        "returns": "Returns",
        "notes": "Notes and limits",
        "see": "See also",
        "examples": "Examples",
        "fields": "Answer fields",
        "name": "Name",
        "question": "Question",
        "library": "Library",
        "command": "Command",
        "methods": "Methods behind the figures",
        "meaning": "Meaning",
        "kind": "Type",
        "admission": "Admission",
        "required": "Required",
        "optional": "Optional",
    },
    "zh": {
        "use": "在 AlphaLattice 中使用",
        "when": "\uff08{}\uff09",  # full width, as Chinese sets them
        "verdicts": "结果怎样判读",
        "says": "结论",
        "met": "条件",
        "calculation": "计算方法",
        "sources": "出处",
        "uses": "用到的方法",
        "real": "示例中的结果",
        "follows": "出处：{}。",  # noqa: RUF001
        "colon": "：",  # noqa: RUF001  # noqa: RUF001
        "python": "用 Python 计算",
        "since": "{} 起提供。",
        "parameters": "参数",
        "returns": "返回值",
        "notes": "说明与限制",
        "see": "另见",
        "examples": "示例",
        "fields": "返回字段",
        "name": "名称",
        "question": "问题",
        "library": "计算库",
        "command": "命令",
        "methods": "结果的计算方法",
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


def figures_of(language: str) -> dict[str, float]:
    """The example's own figures: the best version of its first study beside its list, and the
    newest portfolio beside the index."""
    held, read = read_example(ROOT)
    study = read(language, "experience-research?goal_id={study}")["tries"]
    best = max(study, key=lambda one: one["t"])
    judged = read(language, f"workbench/try?trial={best['trial']}")
    risks = [
        json.loads(held["files"][at])
        for address, at in held["reads"].items()
        if address.startswith(f"{language} /api/tools/book-risk?")
    ]
    book = max(risks, key=lambda one: one["beside_index"]["since"])
    past, (_, year) = book["historical_tail_loss"], book["model_record"]["spans"]
    worst = min(book["past_falls"], key=lambda one: one["index"])
    sector = max(book["sectors"], key=lambda one: one["share"])
    tested = [
        json.loads(held["files"][at])["test"]
        for address, at in held["reads"].items()
        if address.startswith(f"{language} /api/workbench/factors?study=")
    ]
    month = next(one for one in tested if one["horizon"] == 21)
    factor = max(month["factors"], key=lambda one: one["t"] or 0.0)
    beside = {
        f"{of}_{name}": abs(judged[path][field]) * scale
        for of, path in (("best", "strategy"), ("base", "list"))
        for name, field, scale in (
            ("volatility", "yearly_volatility", 100),
            ("sharpe", "sharpe", 1),
            ("fall", "deepest_fall", 100),
        )
    }
    return {
        **beside,
        "book_beta": book["beside_index"]["beta"],
        "book_swing": 100 * book["volatility_per_session"],
        "book_loss": 100 * book["loss_one_day_in_twenty"],
        "book_shortfall": 100 * book["expected_shortfall_one_day_in_twenty"],
        "book_past_loss": 100 * past["loss_one_day_in_twenty"],
        "book_past_shortfall": 100 * past["expected_shortfall_one_day_in_twenty"],
        "book_companies": book["companies"],
        "book_as_many_as": book["as_many_as"],
        "book_shared": 100 * book["shared_share"],
        "book_directions": book["directions"]["effective_directions"],
        "book_first_direction": 100 * book["directions"]["largest_share"],
        "group_names": len(book["groups"][0]["names"]),
        "group_weight": 100 * book["groups"][0]["weight"],
        "group_share": 100 * book["groups"][0]["share"],
        "sector_weight": 100 * sector["weight"],
        "sector_share": 100 * sector["share"],
        "model_expected": 100 * year["expected_volatility_annualized"],
        "model_came": 100 * year["came_volatility_annualized"],
        "model_beyond": year["days_beyond_the_loss"],
        "model_beyond_expected": year["days_beyond_expected"],
        "factors_tested": month["tested"],
        "factors_passed": month["passed"],
        "factor_cutoff": month["needed"],
        "factor_t": factor["t"],
        "factor_ic": factor["ic"],
        "factor_spread": 100 * factor["spread"],
        "factor_q": factor["q"],
        "worst_index": -100 * worst["index"],
        "worst_book": -100 * worst["book"],
        "best_lead": 100 * best["lead"]["yearly"],
        "best_error": 100 * best["lead"]["error"],
        "best_t": best["t"],
        "best_cutoff": study[-1]["mark"],
    }


@cache
def in_the_example() -> dict[str, float]:
    """The example's figures. One study is told in both languages, so they may not differ."""
    told, other = figures_of("en"), figures_of("zh")
    if differ := sorted(name for name in told if told[name] != other[name]):
        raise ValueError(f"the example's English and Chinese differ in: {', '.join(differ)}")
    return told


def spoken(text: str, language: str) -> str:
    """Words folded over lines, joined as the language joins them."""
    if language == "en":
        return " ".join(text.split())
    wide = r"[\u3000-\u9fff\uff00-\uffef]"
    return re.sub(rf"(?<={wide})\s+(?={wide})", "", " ".join(text.split()))


def products(first: list[float], second: list[float]) -> float:
    """The sum of two runs' products, each less its own mean."""
    return float(np.cov(first, second, ddof=0)[0, 1] * len(first))


def means_of_runs(days: list[float], long: int) -> list[float]:
    """The mean of the run of days that starts on each, the last ones going round."""
    around = [*days, *days[: long - 1]]
    return [float(np.mean(around[at : at + long])) for at in range(len(days))]


NORMAL = NormalDist()
WORKS = {
    "average": np.mean,
    "means_of_runs": means_of_runs,
    "bar": bar,
    "deviation": partial(np.std, ddof=1),
    "density": NORMAL.pdf,
    "log": np.log,
    "exp": np.exp,
    "quantile": NORMAL.inv_cdf,
    "products": products,
    "root": np.sqrt,
}
"""What a case may work its numbers out with."""


def notation(language: str) -> str:
    """The symbols every method shares, as a table."""
    heads = ["Symbol", "Meaning"] if language == "en" else ["符号", "含义"]
    return grid(heads, [[f"${one['tex']}$", one[language]] for one in read_yaml(NOTATION)])


def exit_codes(language: str) -> str:
    """Each outcome of a command with its exit code, as the code has them."""
    said = read_yaml(OUTCOMES)
    if said.keys() != EXIT_CODES.keys():
        raise ValueError(f"outcomes without their words: {sorted(said.keys() ^ EXIT_CODES.keys())}")
    heads = ["Exit code", "Meaning"] if language == "en" else ["退出码", "含义"]
    rows = [[f"{code} `{name}`", said[name][language]] for name, code in EXIT_CODES.items()]
    return grid(heads, rows)


def words_told(language: Language, route: str, records: dict[str, str]) -> str:
    """The words the product shows, each with its meaning, the pages that show it and the page that
    says more."""
    heads = ["Word", "Meaning", "Shown on"] if language == "en" else ["词", "含义", "出现在"]
    parts, comma = [], ", " if language == "en" else "\u3001"
    for at, group in enumerate(glossary().groups, 1):
        rows = []
        for key, word in group.words.items():
            target = records[word.method] if word.method else word.page
            named = f"{link(word.written(language), route, target)}{{#{key}}}"
            shown = f"{comma}<br>".join(word.places(language))
            rows.append([named, getattr(word.means, language), shown])
        table = f'<div class="glossary" markdown="1">\n\n{grid(heads, rows)}\n\n</div>'
        parts += [heading(getattr(group.title, language), f"words-{at}"), table]
    return "\n\n".join(parts)


def told_by_a_case(case: dict[str, Any], language: str) -> dict[str, str]:
    """A case's words, picture and formulas in one language, each number worked out here."""
    numbers: dict[str, Any] = {
        "year": TRADING_SESSIONS_PER_YEAR,
        **case["given"],
        **in_the_example(),
    }
    for name, work in case["works"].items():
        numbers[name] = eval(work, dict(WORKS), numbers)

    def put(text: str) -> str:
        return re.sub(r"<(\w+):([^>]+)>", lambda m: format(numbers[m[1]], m[2]), text)

    told = {
        part: spoken(put(case[part][language]), language)
        for part in ("says", "case", "where", "then", "reads", "real")
        if part in case
    }
    if shape := case.get("picture"):
        names = {of: put(name[language]) for of, name in case["names"].items()}
        told["picture"] = drawn(shape["kind"], [numbers[name] for name in shape["of"]], names)
    told["formula"] = f"$$\n{case['formula']} \\qquad {put(case['worked'])}\n$$"
    return told


def in_python(example: dict[str, Any] | None, calls: list[str]) -> list[str]:
    """For a reader of code, at the end: the example as a program, then the calls behind it."""
    ran = (
        [
            fenced("python docs-example", "\n".join(example["run"])),
            fenced("text", "\n".join(example["prints"])),
        ]
        if example
        else []
    )
    return [*ran, *([fenced("python", "\n".join(calls))] if calls else [])]


def answer_fields(key: str, language: str, *, subsection: bool = False) -> list[str]:
    fields = ANSWER_FIELDS.get(key)
    if not fields:
        return []
    words = TITLES[language]
    lane = LANGUAGES.index(language)
    rows = [[f"{chr(96)}{name}{chr(96)}", meaning[lane]] for name, meaning in fields.items()]
    return [
        heading(words["fields"], "answer-fields", subsection=subsection),
        grid([words["name"], words["meaning"]], rows),
    ]


def reference_path(kind: str, key: str) -> str:
    return f"reference/{kind}s/{key.replace(' ', '-')}.md"


def link(label: str, source: str, target: str) -> str:
    local = posixpath.relpath(target, posixpath.dirname(source))
    return f"[{label}]({local})"


def reference_label(source: dict[str, str]) -> str:
    """A source as a reader reads it: who, when and what, once, its address behind the link."""
    label = source["cited"].replace(source["address"], "").strip()
    return label if source["title"] in label else f"{label} {source['title']}"


def powers(words: str) -> str:
    """A number the code writes as 1e-09, as a reader writes it."""
    return re.sub(r"\b1e-0*(\d+)\b", r"$10^{-\1}$", words)


def section(parts: list[str], title: str, anchor: str, *content: str) -> None:
    if present := [each for each in content if each.strip()]:
        parts.extend((heading(title, anchor), *present))


def formulas(item: dict[str, Any], language: str) -> list[str]:
    """Each calculation a method declares, numbered: what it gives, its symbols, then the formula,
    with the paper it follows."""
    said = []
    for number, one in enumerate(item["formulas"], start=1):
        where = powers(one["where"])
        if one.get("source"):
            paper = known_sources()[one["source"]]
            cited = re.split(r"(?<=\(\d{4}\))", paper.cited)[0]
            where += TITLES[language]["follows"].format(f"[{cited}]({paper.address})")
        tag = f" \\tag{{{number}}}" if len(item["formulas"]) > 1 else ""
        said.extend((f"**{one['gives']}**", where, f"$$\n{one['tex']}{tag}\n$$"))
    return said


def joined(sentences: Iterable[str], language: str) -> str:
    return ("" if language == "zh" else " ").join(sentences)


def method(
    key: str, language: str, records: dict[str, str], commands: dict[str, str]
) -> tuple[dict[str, Any], str]:
    """Render the same localized method projection the product supplies."""
    named, item, words = methods()[key], method_told(key, language), TITLES[language]
    title = item["name"]
    route = records[key]
    sections = [f"# {title}"]
    case = CASES.get(key)
    example = item.get("example")
    if case:
        told = told_by_a_case(case, language)
        order = ("says", "case", "picture", "where", "formula", "then")
        sections.extend(told[part] for part in order if part in told)
    asked = item.get("tests")
    if case or asked:
        sections.append(heading(words["verdicts"], "verdicts"))
    if case:
        sections.append(told["reads"])
    if asked:
        verdicts = [[f"**{one['says']}**", one["when"]] for one in asked["verdicts"]]
        sections.append(grid([words["says"], words["met"]], verdicts))
    if case and "real" in told:
        section(sections, words["real"], "examples", told["real"])
    section(sections, words["calculation"], "calculation", item["how"])
    sections.extend(formulas(item, language))
    if example and not case:
        worked = (example["given"], example["means"])
        sections.extend((heading(words["examples"], "examples", subsection=True), *worked))
    if parts := [method_told(part["id"], language) for part in item["parts"]]:
        led = [
            f"- {link(part['name'], route, records[part['id']])}{words['colon']}{part['question']}"
            for part in parts
        ]
        at = "uses" if item["library"] or item.get("guide") else "see-also"
        sections.extend((heading(words["uses"], at, subsection=True), "\n".join(led)))
    limits = (item["assumes"], item["needs"], joined(item["fails"].values(), language))
    section(sections, words["notes"], "notes", *limits, item.get("ours", ""))
    applications = []
    for use in method_uses().get(key, ()):
        command = commands.get(use.command)
        shown = link(use.command, route, command) if command else f"`{use.command}`"
        fields = ", ".join(f"`{name}`" for name in use.fields)
        when = words["when"].format(getattr(use.when, language).rstrip("。")) if use.when else ""
        applications.append(f"- {shown} — {fields}{when}")
    section(sections, words["use"], "in-alphalattice", "\n".join(applications))
    sections.extend((heading(words["returns"], "returns", subsection=True), item["gives"]))
    if key == "strategy-lead" and "strategy judge" in commands:
        sections.extend(answer_fields("strategy judge", language, subsection=True))
    signatures = []
    for reference in named.code:
        call = in_code(reference)
        if callable(call) and not call.__name__.startswith("_"):
            try:
                signature = inspect.signature(call, eval_str=False)
            except (TypeError, ValueError):
                continue  # an object whose library does not publish a Python signature
            # A module that defers its annotations gives each as text; the page shows the type.
            typed = re.sub(r"(:|->) '([^']+)'", r"\1 \2", str(signature))
            signatures.append(f"{call.__name__}{typed}")
    related = [f"[{part['name']}]({part['address']})" for part in item["library"]]
    if guide := item.get("guide"):
        related.append(f"[{guide['name']}]({guide['address']})")
    if related:
        sections.extend((heading(words["see"], "see-also"), " · ".join(related)))
    if shown := in_python(example, signatures):
        given = [example["given"], example["means"]] if example and case else []
        sections.extend((heading(words["python"], "python"), *given[:1], *shown, *given[1:]))
    cited = [f"- [{reference_label(source)}]({source['address']})" for source in item["sources"]]
    section(sections, words["sources"], "sources", "\n".join(cited))
    meta = {"title": title, "description": item["question"], "asks": getattr(named.asks, language)}
    return meta, "\n\n".join(sections)


def command(
    key: str, language: str, declarations: dict[str, Any], behind: tuple[str, ...]
) -> tuple[dict[str, Any], str]:
    """Render a command's declared use, fields, conditions and recorded example."""
    words = TITLES[language]
    contract = declarations["operations"]
    declared = declarations["requests"]["commands"][key]
    reference = declared["reference"]
    sections = [f"# {key}"]
    operation = contract["commands"].get(key)
    if operation:
        (operation_id,) = operation
        fields = contract["fields"][operation_id]
        operand = contract["positional"].get(operation_id)
        signature = f"alphalattice {key}" + (f" <{operand}>" if operand else "")
        section(sections, words["use"], "in-alphalattice", fenced("console", signature))
        rows = [
            [
                f"`{field if field == operand else contract['flags'][field]}`",
                " / ".join(contract["types"][field]),
                words["required" if field in fields["required"] else "optional"],
            ]
            for field in fields["allowed"]
        ]
        if rows:
            sections.extend(
                (
                    heading(words["parameters"], "parameters"),
                    grid([words["name"], words["kind"], words["admission"]], rows),
                )
            )
    for group, flags in contract["conditional_arguments"].get(key, {}).items():
        explanation = reference["options"][group][language]
        named = ", ".join(f"{chr(96)}{flag}{chr(96)}" for flag in flags)
        sections.append(f"**{named}**\n\n{explanation}")
    sections.extend(answer_fields(key, language))
    section(
        sections,
        words["notes"],
        "notes",
        reference["instead"][language],
        reference.get("next", {}).get(language, ""),
    )
    links = [
        link(
            method_told(method_id, language)["name"],
            reference_path("command", key),
            reference_path("method", method_id),
        )
        for method_id in behind
    ]
    section(sections, words["methods"], "methods", " · ".join(links))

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
            *(
                f"`{file}`:\n\n{fenced('json', json.dumps(held, indent=2, ensure_ascii=False))}"
                for file, held in case.get("files", {}).items()
            ),
            fenced("json", json.dumps(shown, indent=2, ensure_ascii=False)),
        )
    )
    meta = {"title": key, "description": reference["when"][language], "asks": declared[language]}
    return meta, "\n\n".join(sections)


def data_sources(language: Language) -> tuple[dict[str, str], str]:
    """The public list, using the same source facts as the Workbench and the search."""
    if language == "en":
        title = "Data sources"
        description = "What AlphaLattice reads, how to start, and what the last check found."
        columns = ["Source and coverage", "Access and first command", "Last check"]
        terms = "Data terms"
        said = ("Markets: ", "History: ", "Key: ", "Cost: ", "Start with: ")
        footer = [
            "## Add a source",
            "Use the [data source plugin template](plugins.md#add-a-source-of-data) to declare "
            "coverage and access, provide a sample, and verify the plugin.",
            "## Sources wanted",
            "- Official index archives for dated constituent changes.",
            "- Economic release archives for the values known on the original release date.",
            "- Official filings outside the US for company reports and filing dates.",
        ]
        note = (
            "A check is a small sample of the source. Coverage and access depend on the provider. "
            "Follow the provider's terms."
        )
    else:
        title = "数据来源"
        description = "列明 AlphaLattice 读取的数据、接入方式和最近一次核验结果。"
        columns = ["来源与覆盖", "访问条件与起始命令", "最近核验"]
        terms = "来源条款"
        said = tuple(f"{word}\uff1a" for word in ("市场", "历史", "密钥", "费用", "起始命令"))
        footer = [
            "## 接入数据来源 {#add-a-source}",
            "按[数据源插件模板](plugins.md#add-a-source-of-data)声明覆盖范围及访问条件。"
            "提交样本后验证插件。",
            "## 待补充的数据来源 {#sources-wanted}",
            "- 指数发布方的历史档案可补充按日期记录的成分股变更。",
            "- 经济指标发布档案可提供首次公布时可见的数值。",
            "- 美国以外的官方披露渠道可提供公司报告及申报日期。",
        ]
        note = "核验采用小样本。覆盖范围和访问条件以来源方条款为准。"
    rows = []
    for source, row in source_rows(language).items():
        check = " · ".join(
            row[field] for field in ("last_checked", "check", "check_age") if field in row
        )
        heading = f'<strong id="source-{source}">{row["name"]}</strong>'
        rows.append(
            [
                "<br>".join(
                    (heading, row["brings"], said[0] + row["markets"], said[1] + row["first_day"])
                ),
                "<br>".join(
                    (
                        said[2] + row["key"],
                        said[3] + row["cost"],
                        f"[{terms}]({row['terms']})",
                        f"{said[4]}`{row['start']}`",
                        row["setup"],
                    )
                ),
                check,
            ]
        )
    table = f'<div class="data-source-table" markdown="1">\n\n{grid(columns, rows)}\n\n</div>'
    return {"title": title, "description": description}, "\n\n".join(
        [f"# {title}", table, note, *footer[:3], "\n".join(footer[3:])]
    )


def agent_app_status(language: Language) -> str:
    """Build the developer installation table from the dated verification declarations."""
    rows = json.loads((SITE / "agent-apps.json").read_bytes())
    if language == "en":
        header = "| App | Setup host | Verified use | Date |"
        levels = {
            "installed": "Setup files installed",
            "scripted_walk": "Walked with a scripted model",
            "scripted_first_use": "First use with a scripted model",
            "real_first_use": "First use with a real model",
            "resume_after_close": "Resumed after the app closed",
            "host_survived_close": "Host continued after the app closed",
            "overnight": "Continued overnight with the app closed",
        }
        unchecked, plugin = "No recorded verification", "Plugin"
    else:
        header = "| 应用 | 接入标识 | 验证范围 | 日期 |"
        levels = {
            "installed": "已安装",
            "scripted_walk": "以测试脚本验证启动和调用",
            "scripted_first_use": "以测试脚本代替模型完成首次使用",
            "real_first_use": "使用真实模型完成首次使用",
            "resume_after_close": "关闭应用后可恢复",
            "host_survived_close": "关闭应用后 Host 继续运行",
            "overnight": "应用关闭后持续运行一夜",
        }
        unchecked, plugin = "暂无验证记录", "插件"
    table = [header, "| --- | --- | --- | --- |"]
    for key, app in rows.items():
        host = f"`{key}`" if app["target"] else plugin
        verified = app.get("verified")
        result = ", ".join(levels[level] for level in verified["levels"]) if verified else unchecked
        date = verified["date"] if verified else "—"
        table.append(f"| {app['title']} | {host} | {result} | {date} |")
    return "\n".join(table)


def agent_app_first_request(language: Language) -> str:
    """Show what the measured apps gave the model on the first request."""
    rows = json.loads((SITE / "agent-apps.json").read_bytes())
    profiles = ROOT / "src/alphalattice/control/product_host/plugins/agent_apps"
    apps = [
        (app["title"], json.loads((profiles / f"{key}.json").read_bytes())["first_request"])
        for key, app in rows.items()
        if (profiles / f"{key}.json").is_file()
    ]
    apps.extend(
        (app["title"], app["first_request"]) for app in rows.values() if "first_request" in app
    )
    if language == "en":
        columns = ["App", "First request"]
        guide_label, tools_label = "Where to ask", "MCP tools"
        routes = {
            "automatic": "In the first request",
            "absent": "Absent from the recorded request",
            "explicit": "After the optional connection",
            "release_boot": "Available on startup",
            "project": "From the project guide",
            "underlying": "From the app Orca launches",
            "unmeasured": "Unmeasured",
        }
    else:
        columns = ["应用", "首个请求"]
        guide_label, tools_label = "查询指引", "MCP 工具"
        routes = {
            "automatic": "随首个请求提供",
            "absent": "录制的请求未包含",
            "explicit": "完成可选连接后可用",
            "release_boot": "启动时可用",
            "project": "从项目指南载入",
            "underlying": "由 Orca 启动的应用提供",
            "unmeasured": "未测量",
        }
    return grid(
        columns,
        [
            [
                f"{title}<br>{request.get('version', '—')}",
                f"**{guide_label}** {routes[request['guidance']]}<br>"
                f"**{tools_label}** {routes[request['tools']]}",
            ]
            for title, request in apps
        ],
    )


def reference_pages(layout: dict[str, Any], kind: str, known: set[str]) -> dict[str, str]:
    """Give every record one group and one route, refusing incomplete or ambiguous navigation."""
    memberships: dict[str, list[str]] = {}
    index_group = kind + "s"
    for group, entry in layout["groups"].items():
        if entry["tab"] == kind and "ids" in entry:
            for key in entry["ids"]:
                memberships.setdefault(key, []).append(group)
    missing = sorted(known - memberships.keys())
    unknown = sorted(memberships.keys() - known)
    repeated = {key: groups for key, groups in memberships.items() if len(groups) > 1}
    if missing or unknown or repeated:
        raise ValueError(
            f"{kind} groups: ungrouped {missing}; unknown {unknown}; repeated {repeated}"
        )
    layout["pages"].append(
        {"path": f"reference/{kind}s/index.md", "kind": "index", "group": index_group}
    )
    routes = {key: reference_path(kind, key) for key in memberships}
    layout["pages"].extend(
        {"path": route, "record": key, "group": memberships[key][0], "kind": kind}
        for key, route in routes.items()
    )
    return routes


def command_methods(commands: dict[str, str]) -> dict[str, tuple[str, ...]]:
    used: dict[str, list[str]] = {key: [] for key in commands}
    for method_id, uses in method_uses().items():
        for key in dict.fromkeys(use.command for use in uses):
            if key in used:
                used[key].append(method_id)
    return {key: tuple(ids) for key, ids in used.items()}


def library_links(names: tuple[str, ...]) -> str:
    return " · ".join(f"[{name}]({library_page(name)})" for name in names)


def reference_index(
    kind: str,
    language: str,
    layout: dict[str, Any],
    rendered: dict[str, dict[str, Any]],
    commands: dict[str, str],
    behind: dict[str, tuple[str, ...]],
) -> tuple[dict[str, Any], str]:
    group_name = kind + "s"
    title = layout["groups"][group_name]["index"][language]
    route = f"reference/{group_name}/index.md"
    words = TITLES[language]
    columns = [words["question"], words["name"], words["library"]]
    if kind == "method":
        columns.append(words["command"])
    sections = [f"# {title}"]
    for group, entry in layout["groups"].items():
        if entry["tab"] != kind or "ids" not in entry:
            continue
        rows = []
        for key in entry["ids"]:
            target = reference_path(kind, key)
            page = rendered[target]
            ids = (key,) if kind == "method" else behind[key]
            libraries = tuple(
                dict.fromkeys(name for method_id in ids for name in methods()[method_id].library)
            )
            row = [
                page["description"],
                link(page["title"], route, target),
                library_links(libraries),
            ]
            if kind == "method":
                names = dict.fromkeys(use.command for use in method_uses().get(key, ()))
                row.append(
                    " · ".join(
                        link(name, route, commands[name]) if name in commands else f"`{name}`"
                        for name in names
                    )
                )
            rows.append(row)
        sections.extend((heading(entry[language], group), grid(columns, rows)))
    return {"title": title, "reference_index": True}, "\n\n".join(sections)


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
    # A repository page's own first lines: the stamp for who keeps it, and the way to its English.
    kept = r"Last checked: .*" if language == "en" else r"Last checked: .*|\[English]\(.*\)"
    text = re.sub(rf"^(?:{kept})\n\n?", "", text, flags=re.M)
    text = with_example_intro(text, path, language)
    if old:
        return front, legacy_links(text, old, path, routes)
    prefix = re.escape(PUBLIC_SITE + PREFIXES[language])
    rebased = re.sub(
        rf"\]\({prefix}([^\s#?]+?\.md)(?=[)#?])",
        lambda match: "](" + posixpath.relpath(match[1], PurePosixPath(path).parent.as_posix()),
        text,
    )
    return front, rebased


def functions_told(
    content: str, route: str, works: dict[str, dict[str, str]], language: str
) -> str:
    """The page of a function ends on the version it is from."""
    since = [row["since"] for row in works.values() if row["page"] == route]
    return (
        content.rstrip() + f"\n\n{TITLES[language]['since'].format(since[0])}\n"
        if since
        else content
    )


def markdown_download(content: str, description: str) -> str:
    """Keep next-page links, formulas, examples and tables in their plain-text form."""
    content = re.sub(r"!\[\]\(icon:\w+\) ?", "", content)
    content = re.sub(r"\n\{: [^\n]+}|(?<=\))\{[ #][^}\n]*\}", "", content)
    content = re.sub(r" \{#[^}\n]*}$", "", content, flags=re.M)
    content = re.sub(r"^(\x60{3}python) docs-example.*$", r"\1", content, flags=re.M)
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
            path.removesuffix("index.md")
            if path.endswith("index.md")
            else path.removesuffix(".md") + "/",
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
    records = reference_pages(layout, "method", set(methods()))
    explained(methods(), read_yaml(NOTATION))
    commands = reference_pages(layout, "command", set(declarations["command-examples"]))
    behind = command_methods(commands)
    works = functions(ROOT)
    # One tab's pages after another's, each with its index first.
    tabs = list(layout["tabs"])
    layout["pages"].sort(
        key=lambda page: (
            tabs.index(layout["groups"][page["group"]]["tab"]),
            page["path"] != "index.md" and page["kind"] != "index",
        )
    )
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
        rendered = {
            route: method(key, language, records, commands) for key, route in records.items()
        } | {
            route: command(key, language, declarations, behind[key])
            for key, route in commands.items()
        }
        search = {}
        for page in layout["pages"]:
            route, kind = page["path"], page["kind"]
            if kind == "index":
                metadata, content = reference_index(
                    layout["groups"][page["group"]]["tab"],
                    language,
                    layout,
                    {key: value[0] for key, value in rendered.items()},
                    commands,
                    behind,
                )
            elif kind in {"method", "command"}:
                source, content = rendered[route]
                metadata = {key: value for key, value in source.items() if key != "asks"}
                search[route.removesuffix(".md") + "/"] = {
                    "question": metadata["description"],
                    "terms": [
                        metadata["description"],
                        layout["groups"][page["group"]][language],
                        *source["asks"],
                    ],
                }
            elif kind == "data-sources":
                metadata, content = data_sources(language)
            else:
                metadata, content = manuscript(page, language, routes)
            if metadata["title"] == layout["groups"][page["group"]][language]:
                raise ValueError(f"documents.title_repeats_its_group: {route}: {metadata['title']}")
            if "<!-- agent-app-status -->" in content:
                content = content.replace("<!-- agent-app-status -->", agent_app_status(language))
            if "<!-- agent-first-request -->" in content:
                content = content.replace(
                    "<!-- agent-first-request -->", agent_app_first_request(language)
                )
            if "<!-- script-libraries -->" in content:
                catalog = ROOT / "src/alphalattice/foundation/resources/script-libraries.json"
                libraries = json.loads(catalog.read_bytes())
                told = {name: entry["use"] for name, entry in libraries.items()}
                if language == "zh":
                    told = read_yaml(SITE / "prose/zh/script-libraries.yml")
                if told.keys() != libraries.keys():
                    odd = sorted(told.keys() ^ libraries.keys())
                    raise ValueError(f"script libraries without a Chinese line: {odd}")
                table = [
                    "| Import | Use |" if language == "en" else "| 导入名 | 用途 |",
                    "| --- | --- |",
                    *(f"| `{row['module']}` | {told[name]} |" for name, row in libraries.items()),
                ]
                content = content.replace("<!-- script-libraries -->", "\n".join(table))
            content = content.replace("<!-- notation -->", notation(language))
            content = content.replace("<!-- exit-codes -->", exit_codes(language))
            if "<!-- glossary -->" in content:
                told = words_told(language, route, records)
                content = content.replace("<!-- glossary -->", told)
            content = functions_told(content, route, works, language)
            plain = content
            if "<!-- tasks -->" in content:
                told = Page(language, works, *releases(ROOT))
                content = content.replace("<!-- tasks -->", told.html(records.__getitem__))
                plain = plain.replace("<!-- tasks -->", told.plain())
            title, description = metadata["title"], metadata.get("description", "")
            if route in titles:
                raise ValueError(f"{route}: repeated navigation entry")
            titles[route] = title
            metadata["tab"] = layout["groups"][page["group"]]["tab"]
            front = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False)
            write(stage / "input" / language / route, f"---\n{front}---\n\n{content}")
            write(
                stage / "markdown" / PREFIXES[language] / route,
                markdown_download(plain, description),
            )
            index.append(f"- [{title}]({site}{PREFIXES[language]}{route})")
        assets = SITE / "prose" / language / "assets"
        if assets.is_dir():
            shutil.copytree(assets, stage / "input" / language / "assets")
        write(
            stage / "input" / language / "search" / "reference.json",
            json.dumps(search, ensure_ascii=False),
        )
        configuration(stage, language, site, layout, titles)
    write(stage / "markdown" / "docs" / "llms.txt", "\n".join(index))
    shutil.copyfile(SITE / "NOTICE.md", stage / "markdown" / "docs" / "NOTICE.md")
    told = [address for language in LANGUAGES for address in page_sections(language)]
    write(stage / "search.json", json.dumps(told, ensure_ascii=False))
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
