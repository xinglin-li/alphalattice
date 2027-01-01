"""The users' pages against their ceiling, and each way a page or its register can go wrong."""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from devtools.architecture import user_pages

TEST_SOURCE = "src/devtools/architecture/user_pages.py"
TEST_SCOPE = "whole-tree"
ROOT = Path(__file__).resolve().parents[2]
WORDS = {"receipt": "the record of it", "orchestrat*": "run in order"}


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
def test_no_page_a_user_reads_is_worse_than_its_ceiling() -> None:
    """Every fault that stands is counted, and one that was repaired is counted no more."""
    held, rows = user_pages.ledger(ROOT), user_pages.found(ROOT)
    assert user_pages.worse(held["ceiling"], rows, held["words"]) == []
    assert user_pages.lowered(held["ceiling"], rows) == held["ceiling"], (
        "a page is better than its ceiling: python -m devtools.architecture.user_pages --write"
    )


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
def test_a_bare_opening_example_is_introduced_in_both_builds_and_search(monkeypatch) -> None:
    """The rendered page, its download and search introduce the same unintroduced example."""
    monkeypatch.syspath_prepend(str(ROOT / "docs"))
    from docs.generate_reference import manuscript, markdown_download

    from alphalattice.capabilities.knowledge.pages import SITE, page_sections

    groups = {"ask", "extend", "positions", "record"}
    layout = tomllib.loads((ROOT / user_pages.NAVIGATION).read_text(encoding="utf-8"))
    routes = [page["path"] for page in layout["pages"] if page["path"].partition("/")[0] in groups]
    bare = re.compile(r"^# [^\n]+\n\s*(?P<block>(?:`{3,}|~{3,})[^\n]*\n[^\n]+)", re.M)
    by_language = {}
    for language, intro in (("en", "Ask your agent:"), ("zh", "对智能体说\uff1a")):
        sections = page_sections(language)
        supplied = set()
        for route in routes:
            path = f"{user_pages.PROSE}/{language}/{route}"
            source = (ROOT / path).read_text(encoding="utf-8")
            metadata, built = manuscript({"path": route}, language, {})
            example = bare.search(source)
            if example is None:
                assert built.count(intro) == source.count(intro), path
                continue
            assert source.count(intro) == 0, path
            first = example["block"]
            assert first in built and built.split(first, 1)[0].rstrip().endswith(intro), path
            download = markdown_download(built, metadata.get("description", ""))
            assert first in download and download.split(first, 1)[0].rstrip().endswith(intro), path
            address = f"{SITE}{'zh/' * (language == 'zh')}{route.removesuffix('.md')}/"
            assert f"{intro}\n\n{first}" in sections[address].words, path
            supplied.add(route)
        by_language[language] = supplied
    assert by_language["en"] and by_language["en"] == by_language["zh"]
    print("Opening examples in both languages:", ", ".join(sorted(by_language["en"])))


def _workbench_names() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """The names of the pages in the Workbench's navigation and of the rows its Settings page
    offers, in each language, as it draws them."""
    source = ROOT / "src/alphalattice/interface/local_application/assets/workbench-source/js"
    window = (source / "app/window.js").read_text(encoding="utf-8")
    rail = window.split("const PAGE_GROUPS", 1)[0]
    dock = window.split("const DOCK_WORDS", 1)[1].split("};", 1)[0]
    keys = dict(re.findall(r"['\s{]([\w-]+)'?: '([\w.]+)'", dock))
    said = json.loads((ROOT / "config/registries/messages.json").read_text(encoding="utf-8"))
    chinese = dict(
        re.findall(r'^  "([^"]+)": "([^"]+)"', (source / "data/zh.js").read_text("utf-8"), re.M)
    )

    def named(words: list[str]) -> dict[str, set[str]]:
        told = [(one, said["entries"].get(one, {}).get("words")) for one in words]
        return {
            "en": {both["en"] if both else word for word, both in told},
            "zh": {both["zh-CN"] if both else chinese[word] for word, both in told},
        }

    pages = re.findall(r"\['([\w-]+)', '\w+'\]", rail)
    rows = named([keys.get(page, page.capitalize()) for page in pages])  # else its own title
    for tool in (ROOT / "src/alphalattice/tools").glob("*/tool.json"):
        declared = json.loads(tool.read_text(encoding="utf-8"))
        if "page" in declared:
            for tongue, shown in rows.items():
                shown.add(declared["name"][tongue])
    settings = (source / "app/pages-settings.js").read_text(encoding="utf-8")
    drawn = settings.split("Board.rooms(t(dockWord('settings')), [", 1)[1].split("], app.page", 1)[
        0
    ]
    offered = re.findall(r"name: (t|say)\('([\w.]+)'\)", drawn)
    assert len(offered) == drawn.count("{page: ")
    own = {"t": "", "say": "workbench.page.settings_"}  # the page's short form for its own words
    return rows, named([own[how] + word for how, word in offered])


_ROW = {
    "en": r"[Ii]n the Workbench,? (?:open )?\*\*(.+?)\*\*|[Oo]pen \*\*([^*]+)\*\* in the Workbench"
    r"|the Workbench's \*\*(.+?)\*\* page",
    "zh": r"工作台中?的\*\*([^*]+)\*\*(?:页|中)|工作台中?打开\*\*(.+?)\*\*",
}
"""How a page of ours sends a reader to one of the Workbench's. What one presses is no page."""
_UNDER_SETTINGS = {
    "en": r"\*\*Settings\*\* in the Workbench, then \*\*(.+?)\*\*",
    "zh": r"工作台中?的\*\*设置\*\*中打开\*\*(.+?)\*\*",
}


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
def test_a_page_of_the_workbench_goes_by_the_name_in_its_navigation() -> None:
    """A reader who is sent to a page of the navigation, or to a row of Settings, in one of the
    forms above finds that word there. A view inside a page is not read here."""
    rows, under = _workbench_names()
    assert {"Research log", "Settings"} <= rows["en"] and {"研究记录", "设置"} <= rows["zh"]
    texts = {
        page: (ROOT / page).read_text(encoding="utf-8")
        for page in user_pages.pages(ROOT, user_pages.ledger(ROOT)["developers"])
    }
    for forms, names in ((_ROW, rows), (_UNDER_SETTINGS, under)):
        sent = {"en": 0, "zh": 0}
        for page, text in texts.items():
            tongue = user_pages.language(page)
            for hit in re.finditer(forms[tongue], text):
                named = next(filter(None, hit.groups()))
                sent[tongue] += 1
                assert named in names[tongue], (page, named, sorted(names[tongue]))
        assert all(sent.values()), sent


@pytest.mark.proves("architecture.a_users_page_discloses_outbound_hosts")
def test_both_languages_disclose_the_product_and_install_hosts() -> None:
    """A new declared outbound host requires a disclosure in each language."""
    from alphalattice.foundation.market_data_ops.sources.h10_rates import H10_PAGE
    from alphalattice.kernel.egress.http import HttpSource

    sources = [source for source in vars(HttpSource).values() if isinstance(source, HttpSource)]
    product_hosts = {host for source in sources for host in (*source.hosts, *source.domains)}
    product_hosts.add(urlsplit(H10_PAGE).netloc)
    installers = "\n".join(
        (ROOT / "scripts/install" / name).read_text(encoding="utf-8")
        for name in ("install.sh", "install.ps1")
    )
    # uv uses the package index when the scripts invoke it without an index URL.
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    package_indexes = {
        urlsplit(package["source"]["registry"]).netloc
        for package in lock["package"]
        if "registry" in package["source"]
    }
    hosts = product_hosts | set(re.findall(r"https://([a-z0-9.-]+)", installers)) | package_indexes
    family = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,63}\b")

    for folder in ("docs/public-source", "docs/site/prose/zh/guide/handbook"):
        shown = {
            host
            for name in ("privacy.md", "third-party-and-data.md")
            for host in family.findall((ROOT / folder / name).read_text(encoding="utf-8"))
        }
        assert not (missing := hosts - shown), f"{folder}: disclose {sorted(missing)}"


@pytest.mark.proves("architecture.a_command_changes_with_its_page")
def test_each_command_is_as_its_page_was_last_read_against() -> None:
    """A command, an option or a value that changed names the pages that tell it."""
    held = user_pages.ledger(ROOT)["commands"]
    now = user_pages.commands(ROOT)
    assert user_pages.untold(ROOT, held, now) == []
    changed = user_pages.untold(ROOT, held, now | {"analyze compare": "names! since"})
    assert len(changed) == 1
    for said in ("until", "prose/en/ask/compare.md", "prose/zh/ask/compare.md", "--why"):
        assert said in changed[0]


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
@pytest.mark.parametrize(
    ("text", "tongue", "kind", "line"),
    [
        pytest.param(
            "a\n\n```text\nshort\n" + "x" * 111 + "\n```\n", "en", "code", 5, id="long-code"
        ),
        pytest.param("a\n\n```text\n" + "x" * 110 + "\n```\n", "en", None, 0, id="code-that-fits"),
        pytest.param("one\nthe `max_wait` field\n", "en", "name", 2, id="a-name"),
        pytest.param(
            "Run `alphalattice data take --rows_from x`.\n", "en", None, 0, id="a-typed-line"
        ),
        pytest.param(
            "```python\nrows_from = 1\n```\n[a](b_c.md)\n", "en", None, 0, id="in-code-or-a-link"
        ),
        pytest.param("a\n\n" + "word " * 96, "en", "wall", 3, id="a-wall"),
        pytest.param("- " + "word " * 96, "en", None, 0, id="a-list-is-no-wall"),
        pytest.param("字" * 261, "zh", "wall", 1, id="a-chinese-wall"),
        pytest.param("字" * 260, "zh", None, 0, id="chinese-that-fits"),
        pytest.param("two\nReceipts of it\n", "en", "inside", 2, id="our-word"),
        pytest.param("it is orchestrated\n", "en", "inside", 1, id="our-words-family"),
        pytest.param("a receipted bill\n", "en", None, 0, id="another-word"),
        pytest.param("---\ntitle: receipt\n---\nplain\n", "en", None, 0, id="the-front-matter"),
        pytest.param("\ufeff# Heading\n", "en", "bom", 1, id="byte-order-mark"),
    ],
)
def test_each_fault_of_a_text_is_found_on_its_line(text, tongue, kind, line) -> None:
    """A phone's width, a name, a wall and a word of our inside, each beside one that is none."""
    found = [(kind, line) for kind, _, line in user_pages.faults(text, tongue, WORDS)]
    assert found == ([] if kind is None else [(kind, line)])


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
def test_a_passage_with_the_releases_own_number_stays_the_same_passage() -> None:
    """A cut writes its number into a long line, which is no new fault; an older one is another."""
    line = "```sh\nget v{0}/alphalattice-{0}-py3 " + "x" * 111 + "\n```\n"
    marks = [
        [*user_pages.faults(user_pages.as_marked(line.format(at), "0.3.3.1", "0.3.3"), "en", {})]
        for at in ("0.3.3", "0.3.3.1", "0.3.2")
    ]
    assert marks[0] == marks[1] != marks[2]


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
def test_a_page_without_its_twin_its_sentence_or_its_time_is_found(tmp_path, monkeypatch) -> None:
    """A function's page has the sentence that asks for it, and both languages move together."""
    register = {
        "release": "0.3.3",
        "developers": ["docs/public-source/makers.md"],
        "words": {"en": WORDS, "zh": {}},
    }
    prose = "docs/site/prose"
    asks = "# T\n\n```text\nDo it?\n```\n"
    files = {
        user_pages.LEDGER: json.dumps(register),
        user_pages.FUNCTIONS: "f:\n  page: ask/f.md\n  commands: []\n",
        user_pages.NAVIGATION: "".join(
            f'[[pages]]\npath = "{path}"\nkind = "prose"\n' for path in ("ask/f.md", "ask/late.md")
        ),
        "pyproject.toml": '[project]\nversion = "0.3.4"\n',
        "README.md": "a receipt\n",
        "README.zh-CN.md": "a\n",
        "docs/public-source/makers.md": "a_name\n",
        f"{prose}/en/ask/f.md": asks,
        f"{prose}/zh/ask/f.md": "# T\n\n## Later\n\n```text\nDo it?\n```\n",
        f"{prose}/en/ask/late.md": "a\n",
        f"{prose}/zh/ask/late.md": "a\n",
        f"{prose}/en/ask/one.md": "a\n",
    }
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    late = f"{prose}/en/ask/late.md"
    monkeypatch.setattr(user_pages, "behind", lambda *_: {late})
    rows = user_pages.found(tmp_path)
    assert rows == [
        ("README.md", "inside", "receipt", 1),
        (late, "behind", "", 1),
        (f"{prose}/en/ask/one.md", "alone", "", 1),
        (f"{prose}/zh/ask/f.md", "sentence", "", 1),
    ]
    told = user_pages.worse({}, rows, register["words"])
    assert told[0].startswith("README.md:1: ") and 'write "the record of it"' in told[0]
    assert len(told) == 4 and all(user_pages.ASK_FIRST in line for line in told)
    assert user_pages.worse(user_pages.counted(rows), rows, register["words"]) == []


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
@pytest.mark.parametrize(
    ("moved", "ages", "late"),
    [
        pytest.param(["en"], {"en": 1, "zh": 16}, {"en"}, id="its-twin-stood-still"),
        pytest.param(["en"], {"en": 13, "zh": 15}, set(), id="days-apart-only"),
        pytest.param(["en", "zh"], {"en": 1, "zh": 13}, set(), id="both-moved"),
        pytest.param([], {"en": 20, "zh": 40}, set(), id="found-when-it-was-written"),
        pytest.param(["en*"], {"en": 30, "zh": 15}, {"en"}, id="changed-here-and-now"),
        pytest.param(None, {}, set(), id="no-history"),
    ],
)
def test_a_page_is_behind_by_the_days_between_two_commits(monkeypatch, moved, ages, late) -> None:
    """The time between the two changes counts, never the day the check runs."""

    def git(argv, **_):
        words, out = argv[1:], ""
        if words[0] == "rev-list":
            out = "" if moved is None else "old"
        elif words[0] == "diff":
            out = "\n".join(p.strip("*") for p in moved if words[2] == "old" or p.endswith("*"))
        elif words[0] == "log":
            out = str(int(user_pages.time.time()) - ages[words[-1]] * 24 * 3600)
        else:
            out = words[-1]
        return subprocess.CompletedProcess(argv, 0, out, "")

    monkeypatch.setattr(user_pages.subprocess, "run", git)
    assert user_pages.behind(ROOT, {"en": "zh", "zh": "en"}) == late


def _held(count: int, command: str = "names!", why: str = "") -> dict[str, object]:
    ceiling = {"a.md": {"inside": {"receipt": count}}} if count else {}
    return {"ceiling": ceiling, "commands": {"x y": command}, "why": {"x y": why} if why else {}}


@pytest.mark.proves("architecture.a_command_changes_with_its_page")
@pytest.mark.parametrize(
    ("before", "after", "changed", "says"),
    [
        pytest.param(_held(2), _held(1), [], None, id="a-count-falls"),
        pytest.param(_held(1), _held(2), [], "rose from 1 to 2", id="a-count-rises"),
        pytest.param(_held(0), _held(1), [], "rose from 0 to 1", id="a-new-page-is-not-clean"),
        pytest.param(_held(0), _held(0, "names"), [], "en.md and zh.md", id="no-page-moved"),
        pytest.param(
            _held(0), _held(0, "names"), ["en.md"], "`x y` changed and zh.md", id="one-language"
        ),
        pytest.param(_held(0), _held(0, "names"), ["en.md", "zh.md"], None, id="both-pages-moved"),
        pytest.param(_held(0), _held(0, "names", "a default"), [], None, id="it-says-why"),
        pytest.param(
            _held(0, why="old"), _held(0, "names", "old"), [], "changed", id="an-older-why"
        ),
    ],
)
def test_the_register_only_falls_and_a_command_moves_with_its_page(before, after, changed, says):
    """What a commit may do to the register, by itself and beside the pages it changes."""
    found = user_pages.grew(before, after, {"x y": ["en.md", "zh.md"]}, changed)
    assert len(found) == (says is not None)
    assert says is None or says in found[0]


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
def test_a_repaired_page_lowers_its_ceiling_and_a_worse_one_raises_none() -> None:
    """What `--write` keeps: the smaller of what was held and what stands."""
    held = {"a.md": {"name": {"x_y": 3, "z_z": 1}}, "gone.md": {"alone": {"": 1}}}
    rows = [("a.md", "name", "x_y", 1), ("a.md", "name", "new_one", 2)]
    assert user_pages.lowered(held, rows) == {"a.md": {"name": {"x_y": 1}}}


@pytest.mark.proves("architecture.a_users_page_never_grows_worse")
@pytest.mark.parametrize(
    ("was", "told", "says"),
    [
        pytest.param("", "", None, id="as-it-stands"),
        pytest.param("| +1.5% |", "| -1.5% |", "+1.5%", id="a-change-reversed"),
        pytest.param("earned 14.3%", "earned 11.0%", "earned 14.3%", id="the-two-swapped"),
        pytest.param("## Limits", "It made 11.0% once.\n\n## Limits", "11.0", id="one-more"),
        pytest.param("## Limits", "It made 90% once.\n\n## Limits", "90", id="one-more-whole"),
        pytest.param(
            '5.0,\n      "first": "2019',
            '8.0,\n      "first": "2019',
            "charged 8 basis",
            id="its-cost",
        ),
    ],
)
def test_a_page_told_with_one_answer_tells_each_figure_by_its_name(
    tmp_path: Path, was: str, told: str, says: str | None
) -> None:
    """The page of a found strategy against the answer kept for it, in both languages."""
    from docs import verify_reference  # as the other scripts of the documentation are read here

    row = user_pages.functions(ROOT)["research-outside"]
    pages = [f"docs/site/prose/{one}/{row['page']}" for one in ("en", "zh")]
    for name in (user_pages.FUNCTIONS, row["answer"], *pages):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        text = (ROOT / name).read_text("utf-8")
        (tmp_path / name).write_text(text.replace(was, told, 1) if was else text, "utf-8")

    if says is None:
        verify_reference.check_kept_answers(tmp_path)
        return
    with pytest.raises(ValueError, match=re.escape(says)):
        verify_reference.check_kept_answers(tmp_path)
