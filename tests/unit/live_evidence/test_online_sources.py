"""A filing's text holds every passage the filing shows, or says how many it does not."""

from __future__ import annotations

import pytest

from alphalattice.evidence.live_evidence.online_sources import (
    FilingText,
    TableCarryPolicy,
    extract_canonical_markdown,
    extract_filing,
)

TEST_SOURCE = "src/alphalattice/evidence/live_evidence/online_sources.py"
PAGE = "".join(
    f"<p>Paragraph {n} of this filing says something long enough to be read as its narrative.</p>"
    for n in range(8)
)
LONG = (
    "Interest on the notes is payable twice a year, on the first business day of the month, "
    "to the holders of record"
)


class _EveryTable:
    """Carries every table of ordinary size, as a filing's disclosure sections do."""

    def observe(self, text: str) -> None:
        """No heading changes what is carried."""

    def carries(self) -> bool:
        return True


def _read(body: str, *, head: str = "", tables: TableCarryPolicy | None = None) -> FilingText:
    html = f"<html><head>{head}</head><body>{body}</body></html>".encode()
    return extract_filing(html, input_cap_bytes=1_000_000, tables=tables)


@pytest.mark.proves("live_evidence.a_filing_sentence_keeps_its_words")
def test_only_a_filing_has_its_emphasis_flattened() -> None:
    """An ordinary page's text keeps the marks it had: the repair is a filing's alone."""
    page = f"{PAGE}<p>The <b><i>Issuer</i></b> sold notes in May.</p>"
    ordinary = extract_canonical_markdown(page.encode(), input_cap_bytes=1_000_000).decode()
    assert "Issuer" in ordinary and "The **Issuer** sold" not in ordinary
    assert "The **Issuer** sold" in _read(page).markdown.decode()


@pytest.mark.proves("live_evidence.a_filing_sentence_keeps_its_words")
@pytest.mark.parametrize(
    ("opened", "closed"),
    [("<b><i>", "</i></b>"), ("<u><b>", "</b></u>"), ("<b><span><i>", "</i></span></b>")],
)
@pytest.mark.parametrize("block", ["<p>{}</p>", "<div>{}</div>", "<ul><li>{}</li></ul>"])
def test_a_sentence_goes_on_past_its_second_defined_term(opened, closed, block) -> None:
    """EQIX's 8-K defines its terms in bold italics; the text ended at the second one."""
    sentence = (
        f"The {opened}Issuer{closed} sold notes that the {opened}Guarantor{closed} guarantees, "
        "and the Trustee holds them for the owners."
    )
    text = _read(PAGE + block.format(sentence)).markdown.decode()
    assert "Guarantor" in text and "the Trustee holds them for the owners." in text


@pytest.mark.proves("live_evidence.a_filing_sentence_keeps_its_words")
def test_a_line_break_inside_bold_ends_no_text() -> None:
    """A line break set inside a bold run is a space of its sentence, never the text's end."""
    text = _read(f"{PAGE}<p><b>Item 8.01<br/>Other Events</b> and <b>the<br/>rest</b> stands.</p>")
    said = " ".join(text.markdown.decode().replace("*", "").split())
    assert "8.01 Other Events" in said and "the rest stands" in said


@pytest.mark.proves("live_evidence.a_filing_sentence_keeps_its_words")
def test_a_shown_word_tied_to_a_hidden_fact_stays_in_its_sentence() -> None:
    """The SEC's own style marks a shown word whose fact is hidden: DELL's "two to five years"."""
    marked = '<span style="-sec-ix-hidden:f-545;color:#000">two</span>'
    text = _read(f"{PAGE}<p>The units vest over {marked} to five years.</p>").markdown.decode()
    assert "over two to five" in text


@pytest.mark.proves("live_evidence.a_filing_counts_what_its_text_misses")
def test_a_passage_the_first_reading_drops_is_read_again() -> None:
    """A page container's name decides the first reading, which keeps the first page alone: a last
    page of one passage was lost unsaid. The second reading goes without names."""
    read = _read(
        "".join(
            f'<div class="page"><div class="main-content-container">{page}</div></div>'
            for page in (PAGE + PAGE.replace("Paragraph", "Section"), f"<p>{LONG}.</p>")
        )
    )
    assert LONG in read.markdown.decode() and read.missing_passages == 0


@pytest.mark.proves("live_evidence.a_filing_counts_what_its_text_misses")
def test_an_exhibit_set_as_a_link_is_a_line_of_the_filing() -> None:
    """MRVL's 8-K names its press release in a link alone; a page's link lines are dropped."""
    exhibit = f'<div><span>99.1</span> <a href="ex991.htm">{LONG}</a></div>'
    read = _read(PAGE.replace("<p>", "<div>").replace("</p>", "</div>") + exhibit)
    assert LONG in read.markdown.decode() and read.missing_passages == 0


@pytest.mark.proves("live_evidence.a_filing_counts_what_its_text_misses")
def test_a_carried_tables_row_is_no_passage_of_the_filing() -> None:
    """A row becomes a line of its own, and one the extractor drops was counted as lost prose."""
    rows = "".join(f"<tr><td>{LONG}, {n}</td><td>open {n}</td></tr>" for n in (7, 8))
    table = f"<table><tr><th>Matter</th><th>Status</th></tr>{rows}</table>"
    end = PAGE.replace("Paragraph", "Section")
    assert f"Matter: {LONG}, 7" in _read(PAGE + table + end, tables=_EveryTable()).markdown.decode()
    dropped = _read(f"{PAGE}<aside>{table}</aside>{end}", tables=_EveryTable())
    assert LONG not in dropped.markdown.decode() and dropped.missing_passages == 0


@pytest.mark.proves("live_evidence.a_filing_counts_what_its_text_misses")
def test_a_pages_title_is_no_passage_of_the_filing() -> None:
    assert _read(PAGE, head=f"<title>{LONG}</title>").missing_passages == 0


@pytest.mark.proves("live_evidence.a_filing_counts_what_its_text_misses")
@pytest.mark.parametrize(
    ("body", "missing"),
    [
        (f"<aside><p>{LONG}.</p></aside>", 1),
        (f"<aside><p>{LONG}.</p></aside><aside><p>{LONG}.</p></aside>", 1),
        (f"<aside><p>{LONG}.</p></aside><p>{LONG}.</p>", 0),
        (f'<aside style="display:none"><p>{LONG}.</p></aside>', 0),
        (f"<aside hidden><p>{LONG}.</p></aside>", 0),
        (f"<script>{LONG}</script><style>{LONG}</style><!-- {LONG} -->", 0),
        (f"<table><tr><td>{LONG}</td><td>7</td></tr><tr><td>{LONG}</td><td>8</td></tr></table>", 0),
        ("<aside><p>A short line that is lost.</p></aside>", 0),
    ],
    ids=["lost", "lost-twice", "repeated", "hidden", "hidden-mark", "script", "table", "short"],
)
def test_a_text_says_how_many_shown_passages_it_does_not_hold(body, missing) -> None:
    """Only a passage the filing shows and its text lacks is counted, and once."""
    read = _read(f"{PAGE}{body}{PAGE.replace('Paragraph', 'Section')}")
    assert read.missing_passages == missing
    assert b"Section 7 of this filing" in read.markdown
