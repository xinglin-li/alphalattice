"""The document frame shared by workspace reports and the Local Web shell."""

from __future__ import annotations

import re
from pathlib import Path

from .project_layout import read_workspace_purpose

DOCTYPE = "<!doctype html>"
HTML_OPEN = '<html lang="{}">'
TITLE_OPEN = "<title>"
TITLE_CLOSE = "</title>"
TRYOUT_LABEL = "Five-minute trial: an illustration, not positions to hold"
DOCUMENT_OPEN_SLOT = "{{doctype}}{{html_open}}"
TITLE_SLOT = "{{title_open}}"

_BANNER = f'<aside id="tryout-banner" role="note"><strong>{TRYOUT_LABEL}</strong></aside>'
_OPEN = re.compile(r"\{\{doctype\}\}\{\{html_open(?::([\w-]+))?\}\}")
_FRAME = re.compile(
    r"<!doctype[^>]*>|</?(?:html|head|body)\b[^>]*>|<meta\b[^>]*>"
    r"|<title\b.*?</title>|<style\b.*?</style>|" + re.escape(_BANNER),
    re.IGNORECASE | re.DOTALL,
)
"""What frames a document apart from its content, a trial's banner included."""
_BODY = re.compile(r"<body(?:\s[^>]*)?>", re.IGNORECASE)
_IMPLICIT_BODY = re.compile(r"<(?:main|h1)(?:\s[^>]*)?>", re.IGNORECASE)


def document_open_slot(language: str) -> str:
    """The opening slot of a page written in another language than English."""
    return DOCUMENT_OPEN_SLOT.replace("open", f"open:{language}")


def page_content(document: str) -> str:
    """A page's content, framed or not yet, to show inside another page: all it says, without its
    frame. The slots of its own opening are filled first, so the same marks in its words stay."""
    return _FRAME.sub("", "".join(_document_title(document)))


def _document_title(document: str) -> tuple[str, str, str]:
    opened = _OPEN.match(document)
    if opened is None:
        return document.partition(TITLE_OPEN)
    head, slot, title = document[opened.end() :].partition(TITLE_SLOT)
    if not slot:
        raise ValueError("local_application.review_export_html_invalid")
    return f"{DOCTYPE}{HTML_OPEN.format(opened[1] or 'en')}{head}", TITLE_OPEN, title


def matches_research_page(document: str, template: str) -> bool:
    """Verify an archived research document against its template without rendering a page."""
    return document == "".join(_document_title(template))


def page_frame(workspace: Path | None, document: str) -> str:
    """Label the output from its manifest, including historical pages embedded in new exports.

    A page for a reader the Host does not know names no workspace, and so carries no label.
    """
    purpose = "RESEARCH" if workspace is None else read_workspace_purpose(workspace)
    if purpose == "RESEARCH" and _OPEN.match(document) is None:
        return document
    head, opening, title = _document_title(document)
    if not opening or TITLE_CLOSE not in title:
        raise ValueError("local_application.review_export_html_invalid")
    if purpose == "TRYOUT" and not title.startswith(f"{TRYOUT_LABEL} — "):
        title = f"{TRYOUT_LABEL} — {title}"
    document = f"{head}{opening}{title}"

    if purpose == "TRYOUT" and _BANNER not in document:
        body = _BODY.search(document)
        if body is not None:
            offset = body.end()
        elif (implicit := _IMPLICIT_BODY.search(document)) is not None:
            offset = implicit.start()
        else:
            raise ValueError("local_application.review_export_html_invalid")
        document = document[:offset] + _BANNER + document[offset:]
    return document
