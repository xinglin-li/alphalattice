"""What a dated delivery's page shows of its disputes, read off its markup."""

import re

from alphalattice.interface.local_application.message_catalog import catalog_words


def label(page: str, key: str) -> str:
    """One of the report's own words, in the language the page speaks."""
    language = re.search(r'(?:<html lang="|html_open:)([\w-]+)', page)  # framed, or not yet
    assert language is not None
    return catalog_words()[f"report.{key}"][language[1]]


def disputes_shown(page: str) -> dict[str, dict[str, str]]:
    """Each disputed holding, by its name as shown: each member's ruling beside it, the one said
    once for the holding or the one on the member's own line, in the page's language."""
    column = page[page.index(f"<h2>{label(page, 'disputes')}</h2>") :].partition("</section>")[0]
    shown = {}
    for row in re.findall(r"<li[^>]*><details><summary>(.*?)</summary>", column, re.S):
        name = re.search(r'<b class="co">(.*?)</b>', row)
        once = re.search(r'</span><span class="ruled">(.*?)</span><span class="share">', row)
        lines = re.findall(r'<em>(.*?)</em> <i>.*?</i> (?:<span class="ruled">(.*?)</span>)?', row)
        assert name is not None
        shown[name[1]] = {member: own or (once[1] if once else "") for member, own in lines}
    return shown
