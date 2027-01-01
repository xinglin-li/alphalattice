"""What the Host takes of an open page's own words, and how a page is asked to show something."""

import threading
from urllib.parse import urlencode
from uuid import UUID

import pytest

from alphalattice.interface.local_application import shown_pages
from alphalattice.interface.local_application.operations import fields
from alphalattice.interface.local_application.shown_pages import (
    Address,
    Outcome,
    ShownPage,
    ShownPages,
    read_address,
    told_pages,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/shown_pages.py"
WORK = str(UUID(int=7))
FIRST, SECOND = "a" * 32, "b" * 32


class Clock:
    """The Host's own clock, turned by the test."""

    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def said(page: str = FIRST, at: str = "page=overview", **more: str) -> str:
    """The header of one page's read."""
    return urlencode({"id": page, "at": at, **more})


@pytest.mark.parametrize(
    ("address", "told"),
    [
        pytest.param(
            f"page=requests&card={WORK}&step=s1&day=2026-10-02",
            Address("requests", (("day", "2026-10-02"), ("step", "s1"), ("work", WORK))),
            id="a work, its step and a day",
        ),
        pytest.param(
            "page=strategies&strategy=MY_OWN&card=held%3ABRK.B",
            Address("strategies", (("strategy", "MY_OWN"), ("company", "BRK.B"))),
            id="a company in a table of a strategy",
        ),
        pytest.param(
            "page=history&q=my+secret+words&kind=all&lang=zh",
            Address("history"),
            id="a typed search and a language are dropped",
        ),
        pytest.param(
            "page=requests&card=../../etc/passwd&day=yesterday&book=me%40example.com",
            Address("requests"),
            id="values of another form are dropped",
        ),
        pytest.param(
            "page=portfolio&performance=forward&session=2026-12-18&card=held:NVDA",
            Address("portfolio", (("company", "NVDA"),)),
            id="a running book's page only carries the saved book's day",
        ),
        pytest.param(
            f"page=portfolio&forward_update={WORK}&update_publication_hash=blake3:{'a' * 64}",
            Address("portfolio", (("update", WORK), ("update_publication", "blake3:" + "a" * 64))),
            id="an update publication remains distinct from its task",
        ),
        pytest.param(
            "page=portfolio&session=2026-12-18",
            Address("portfolio", (("day", "2026-12-18"),)),
            id="a saved book's page shows its day",
        ),
        pytest.param(
            "page=strategies&session=2026-12-18", Address("strategies"), id="a day left behind"
        ),
        pytest.param("page=nowhere&card=x", None, id="no page of ours"),
        pytest.param("not an address", None, id="no address"),
    ],
)
@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_an_address_is_read_by_the_grammar_alone(address: str, told: Address | None) -> None:
    """A page, ids of our forms, days and a ticker are kept; the rest is dropped without a word."""
    assert read_address(address) == told


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_a_page_is_open_until_two_of_its_reads_are_missing() -> None:
    """One in view closes after ten silent seconds, one behind another tab after two minutes."""
    clock = Clock()
    pages = ShownPages(clock)
    pages.heard(said())
    pages.heard(said(SECOND, hidden="1"))
    clock.now += 9
    assert {key for key, _ in pages.pages()} == {FIRST, SECOND}
    clock.now += 2
    assert [key for key, _ in pages.pages()] == [SECOND]
    clock.now += 120
    assert pages.pages() == []


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_the_page_touched_last_stands_first() -> None:
    """By its own last change or its reader's last input; a mere read moves nothing."""
    clock = Clock()
    pages = ShownPages(clock)
    pages.heard(said(idle="5"))
    pages.heard(said(SECOND, idle="60"))
    assert [key for key, _ in pages.pages()] == [FIRST, SECOND]
    clock.now += 3
    pages.heard(said(SECOND, idle="1"))
    pages.heard(said(idle="8"))
    assert [key for key, _ in pages.pages()] == [SECOND, FIRST]
    clock.now += 3
    before = dict(pages.pages())[FIRST].since
    pages.heard(said(at="page=portfolio", idle="11"))
    assert [key for key, _ in pages.pages()] == [FIRST, SECOND]
    assert dict(pages.pages())[FIRST].since >= before


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_sixteen_pages_are_kept_and_a_strange_header_is_none_of_them() -> None:
    """The one heard longest ago goes first; an id of another form, or a long header, is no page."""
    pages = ShownPages(Clock())
    for n in range(shown_pages.PAGES_KEPT + 1):
        pages.heard(said(f"{n:032x}"))
    kept = {key for key, _ in pages.pages()}
    assert kept == {f"{n:032x}" for n in range(1, shown_pages.PAGES_KEPT + 1)}
    pages.heard(said("<script>"))
    pages.heard(said("c" * 32, at="x" * 4_000))
    assert {key for key, _ in pages.pages()} == kept


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_a_page_of_an_older_version_is_open_and_untold() -> None:
    """A read with no header is a page that does not say what it shows, for as long as it reads."""
    clock = Clock()
    pages = ShownPages(clock)
    assert not pages.untold()
    pages.heard(None)
    assert pages.untold()
    assert pages.pages() == []
    clock.now += shown_pages.QUIET_SECONDS
    assert not pages.untold()


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_a_page_is_asked_once_and_its_word_is_the_answer() -> None:
    """The page touched last is handed the record with one read, and its next says what it did."""
    pages = ShownPages()
    pages.heard(said(SECOND, idle="60"))
    pages.heard(said())
    answers: list[tuple[ShownPage, Outcome | None] | None] = []
    asking = threading.Thread(target=lambda: answers.append(pages.ask("A", {"page": "requests"})))
    asking.start()
    handed = None
    while handed is None and asking.is_alive():  # each turn is a read of the page
        assert pages.heard(said(SECOND, idle="60")) is None, "the other page is asked nothing"
        handed = pages.heard(said())
    assert handed is not None
    assert (handed["name"], handed["address"]) == ("A", {"page": "requests"})
    assert pages.heard(said(offered=str(handed["id"]))) is None, "an id is used once"
    asking.join(timeout=20)
    assert [one and one[1] for one in answers] == ["offered"]


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_an_offer_stands_until_its_own_page_answers_it() -> None:
    """It comes with each read, since an answer can be lost; neither a later ask, nor another page,
    nor another word ends it; and what it came to frees the page for the next."""
    pages = ShownPages(Clock())
    pages.heard(said(SECOND, idle="60"))
    pages.heard(said())

    def ask(name: str) -> Outcome | None:
        done = pages.ask(name, {"page": "requests"}, seconds=0.01)
        assert done is not None
        return done[1]

    assert ask("A") is None
    assert ask("B") == "waiting"
    offer = pages.heard(said())
    assert offer is not None
    assert offer["name"] == "A"
    assert pages.heard(said(SECOND, idle="60", opened=str(offer["id"]))) is None
    assert pages.heard(said(opened="another")) == offer
    assert pages.heard(said(opened=str(offer["id"]))) is None
    assert ask("B") is None
    assert (pages.heard(said()) or {})["name"] == "B"


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_an_ask_nobody_takes_ends() -> None:
    """No page open is said at once; a page that has not read yet may take it for 30 seconds."""
    clock = Clock()
    pages = ShownPages(clock)
    assert pages.ask("A", {"page": "requests"}, seconds=0.01) is None
    pages.heard(said())
    asked = pages.ask("A", {"page": "requests"}, seconds=0.01)
    assert asked is not None
    assert asked[1] is None
    clock.now += shown_pages.OFFER_SECONDS
    assert pages.heard(said()) is None, "it is gone by then"
    assert pages.heard(said()) is None


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_the_read_of_each_page_needs_nothing_more() -> None:
    """The command told beside a page runs as it stands: no page's read asks for a field."""
    assert {page for page, (_, read) in shown_pages.PAGES.items() if fields(read)[0]} == set()


@pytest.mark.proves("local_application.an_open_page_says_what_it_shows")
def test_the_answer_says_pages_in_words_and_reads_as_commands() -> None:
    """Each page is a line of names, a thing without one goes by the end of its id, and each read
    is a command; with no page open it says so and refuses nothing."""
    strategy = {"kind": "strategy", "id": "S", "name": "Calm ten", "request": {"operation": "X"}}
    task = {"kind": "study", "id": WORK, "name": None}
    task |= {"request": {"operation": "EXPERIMENT_READBACK", "task_id": WORK}}
    page = {"page": "strategies", "title": "workbench.nav.strategies", "days": ["2026-10-02"]}
    page |= {"opens": [strategy, task], "request": {"operation": "STRATEGY_WATCH"}}
    body = {"status": "WORKBENCH_SHOWN", "pages": [page], "unsaid": True}
    answer = told_pages(body, ("alphalattice",))
    assert answer["said"][0] == "Strategies · Calm ten · ID 00000007 · 2026-10-02"
    assert len(answer["said"]) == 2, "and the page that does not say"
    (one,) = answer["pages"]
    assert one["command"] == "alphalattice strategy watch"
    assert one["opens"][1]["command"] == f"alphalattice study show {WORK}"
    none = told_pages({"status": "WORKBENCH_SHOWN", "pages": [], "unsaid": False}, ())
    assert (len(none["said"]), none["pages"]) == (1, [])
