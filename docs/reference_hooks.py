"""Render the site theme from the Markdown the generator prepared."""

from __future__ import annotations

import posixpath
import re
from html import escape

ICONS = {
    "test": "M4 19h16M7 19V9m5 10V4m5 15v-7",
    "data": (
        "M4 6.5C4 4.600 7.600 3 12 3s8 1.600 8 3.500S16.400 10 12 10 4 8.400 4 6.500"
        "Zm0 0v5.500C4 13.900 7.600 15.500 12 15.500s8-1.600 8-3.500V6.500M4 12v5.50"
        "0C4 19.400 7.600 21 12 21s8-1.600 8-3.500V12"
    ),
    "risk": (
        "M12 3 4.500 6v5.500c0 4.500 3.100 7.900 7.500 9.500 4.400-1.600 7.500-5 7.5"
        "00-9.500V6L12 3Zm-3 9 2.200 2.200L15.200 10"
    ),
    "record": "M6 3.500h12v17H6zM9.500 8h5M9.500 12h5M9.500 16h3",
    "daily": "M12 7v5.200l3.300 2M20.500 12a8.500 8.500 0 1 1-3-6.500M20.500 3.500v4h-4",
    "code": "m8.500 7-5 5 5 5m7-10 5 5-5 5M13.500 4.500l-3 15",
}


def github_slug(value: str, separator: str) -> str:
    """Keep the Unicode heading and the spaces around punctuation in GitHub links."""
    return re.sub(r"[^\w\- ]", "", value.lower()).replace(" ", separator)


def on_config(config):
    """Give retained handbook anchors the same IDs as their GitHub projections."""
    config["mdx_configs"].setdefault("toc", {})["slugify"] = github_slug
    return config


def on_page_markdown(markdown: str, page, config, files) -> str:
    """Render display formulas outside fenced examples, and refuse an unmatched delimiter."""
    lines, rendered = markdown.splitlines(), []
    listed = False
    math: list[str] | None = None
    fence: str | None = None
    for line in lines:
        if line.lstrip().startswith(("~~~", "\x60\x60\x60")) and math is None:
            mark = line.lstrip()[:3]
            # The mark that names an example for its check is no language a fence knows.
            line = line.replace(" docs-example", "")
            if line.lstrip()[3:].startswith("mermaid"):
                raise ValueError(f"{page.file.src_uri}: a reader would see the diagram's code")
            fence = mark if fence is None else None if fence == mark else fence
        if fence is None and line.strip() == "$$":
            if math is None:
                math = []
            else:
                formula = "\n".join(math).strip()
                if not formula:
                    raise ValueError(f"{page.file.src_uri}: an empty formula")
                formula, _, tag = formula.partition(r"\tag{")
                number = f'<span class="number">({tag.rstrip("}")})</span>' if tag else ""
                shown = "".join(map(display, beside(formula.strip())))
                rendered.append(f'<div class="math"><div>{shown}</div>{number}</div>')
                math = None
        elif math is not None:
            math.append(line)
        else:
            if fence is None and line.startswith("<details>"):
                # Without the mark, what it folds is shown as it was typed.
                line = line.replace("<details>", '<details markdown="1">')
            # GitHub begins a list right under its sentence; this renderer needs a line between.
            item = fence is None and LIST_ITEM.match(line)
            above = rendered[-1] if rendered else ""
            if item and not listed and above.strip() and not above.startswith(("#", "|")):
                rendered.append("")
            listed = bool(item) or (listed and bool(line.strip() or fence))
            rendered.append(line if fence else INLINE.sub(inline, line))
    if math is not None:
        raise ValueError(f"{page.file.src_uri}: an unterminated display formula")
    return "\n".join(rendered)


def beside(formula: str) -> list[str]:
    """The formulas written beside each other in one display, each for a line of its own."""
    depth, parts = 0, [""]
    for piece in re.split(r"(\\qquad|\\begin\{\w+\}|\\end\{\w+\}|(?<!\\)[{}])", formula):
        if piece == r"\qquad" and depth == 0:
            parts.append("")
            continue
        depth += (piece == "{" or piece.startswith(r"\begin")) - (
            piece == "}" or piece.startswith(r"\end")
        )
        parts[-1] += piece
    return [part.strip().rstrip(",") for part in parts]


def display(formula: str) -> str:
    return f'<div class="tex">{escape(formula)}</div>'


def inline(found: re.Match[str]) -> str:
    """A symbol in a sentence, kept from the Markdown renderer; a code span stays as written."""
    if found.group("tex") is None:
        return found.group(0)
    kept = "".join(f"&#{ord(one)};" if one in '\\_*|&<>"' else one for one in found.group("tex"))
    shown, mark = f'<span class="tex">{kept}</span>', found.group("mark")
    return f'<span class="keep">{shown}{mark}</span>' if mark else shown


# A closing mark follows no space and precedes no digit, so two prices are no formula.
INLINE = re.compile(
    r"\x60[^\x60]*\x60|(?<![\w\\$])\$(?P<tex>[^\s$](?:[^$]*[^\s$])?)\$(?![\d$])"
    "(?P<mark>[\uff0c\u3002\u3001\uff1b\uff1a\uff09,.;:)]?)"  # it never begins the next line
)
LIST_ITEM = re.compile(r"\s*(?:[-*+]|1\.)\s+\S")
CODE = re.compile(r'<(pre|code)\b.*?</\1>|<(div|span) class="tex">.*?</\2>', re.S)
LEFT_AS_WRITTEN = re.compile(
    r"\x60{3}|docs-example|\]\([^)\s]+\)|\{#[\w-]+\}|\*\*\S|&lt;/?(?:details|summary)"
    "|[\u3002\uff1a\uff1b.:;]\\s+-\\s+\\S"  # a list that ran on as one paragraph
)
CHINESE = re.compile(r"[\u4e00-\u9fff]")


def check_shown(html: str, page, config) -> None:
    """Refuse a page that shows its own markup, or the other language, to its reader."""
    shown = re.sub(r"<[^>]+>", " ", CODE.sub(" ", html))
    faults = [LEFT_AS_WRITTEN] + ([CHINESE] if config["extra"]["code"] == "en" else [])
    for fault in faults:
        if found := fault.search(shown):
            near = " ".join(shown[max(0, found.start() - 40) : found.end() + 40].split())
            raise ValueError(f"{page.file.src_uri}: a reader would see {near!r}")


SAID = re.compile(
    r'<pre class="highlight">(<code class="language-text">'
    r"[^<]*[.?!\u3002\uff1f\uff01]\s*</code></pre>)"
)
"""A block that ends as a sentence does: what a person says to an agent, and no output."""


def on_page_content(html: str, page, config, files) -> str:
    check_shown(html, page, config)
    html = SAID.sub(r'<pre class="highlight say">\1', html)
    said = page.meta.get("description")
    if "</h1>" not in html:
        raise ValueError(f"{page.file.src_uri}: a first-level heading is required")
    head, rest = html.split("</h1>", 1)
    rest = (
        f'\n<p class="lede">{escape(said)}</p>{rest}'
        if said
        else re.sub(r"<p>", '<p class="lede">', rest, count=1)
    )
    html = f"{head}</h1>{rest}"

    def icon(found: re.Match[str]) -> str:
        return (
            '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
            f'stroke-linejoin="round"><path d="{ICONS[found.group(1)]}"/></svg>'
        )

    html = re.sub(r'<img alt="" src="icon:(\w+)" ?/?>', icon, html)
    html = re.sub(
        r"(</svg>\s*<strong>.*?</strong>)\s*(.*?)\s*(<a )",
        r'\1<span class="say">\2</span>\3',
        html,
        flags=re.S,
    )

    pictures = {posixpath.basename(file.src_uri) for file in files}

    def shot(found: re.Match[str]) -> str:
        """The picture for each theme; a phone gets the one taken at its own width, where it is. A
        cover whose film stands beside it plays that on a wide screen."""
        alt, src = found.group(1), found.group(2)
        shown = ""
        for theme, name in (("dark", "dk"), ("light", "lt")):
            wide = src.replace("-dark.", f"-{theme}.")
            phone = wide.replace(f"-{theme}.", f"-phone-{theme}.")
            source = (
                f'<source media="(max-width: 600px)" srcset="{phone}">'
                if posixpath.basename(phone) in pictures
                else ""
            )
            image = f'<img class="{name}" alt="{alt}" src="{wide}" loading="lazy">'
            film = re.sub(r"cover(-\w+-\w+)\.webp$", r"replay\1.mp4", wide)
            if posixpath.basename(film) not in pictures:
                shown += f"<picture>{source}{image}</picture>"
                continue
            shown += (
                f'<picture class="still">{source}{image}</picture>'
                f'<video class="film {name}" aria-label="{alt}" poster="{wide}" width="1620" '
                f'height="1002" muted loop playsinline preload="none">'
                f'<source data-src="{film}" type="video/mp4"></video>'
            )
        return f'<figure class="shotbox">{shown}<figcaption>{alt}</figcaption></figure>'

    return re.sub(r'<p><img alt="([^"]*)" class="shot"[^>]*? src="([^"]*)" ?/?></p>', shot, html)
