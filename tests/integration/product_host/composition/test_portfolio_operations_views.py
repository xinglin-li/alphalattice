"""Which date Home shows, and what it says of one whose review is not finished."""

import json
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from http import HTTPStatus
from threading import get_ident
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import (
    committee,
    day_facts,
    portfolio_operations_views,
    research_delivery,
    workbench_review,
)
from alphalattice.control.product_host.composition.local_web_session import read_workbench_today
from alphalattice.control.product_host.composition.portfolio_operations_views import (
    PortfolioOperationsViews,
)
from alphalattice.interface.local_application.person_report import Reading
from alphalattice.interface.local_application.web import (
    LocalWebApplication,
    LocalWebError,
    LocalWebResponse,
    LocalWebService,
    report_policy,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import format_book_weight
from tests._support.identity_fixtures import fixture_digest
from tests._support.listed_company import CHINESE, ENGLISH, ROWS, reviewer
from tests.integration.portfolio_strategy_lab.test_updated_recommendation_review import (
    seed_update,
)
from tests.portfolio_strategy_lab.activation_review_support import (
    activation_review_host,
    daily_inputs,
)
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.node_runner import run_node

TEST_SOURCE = "src/alphalattice/control/product_host/composition/portfolio_operations_views.py"


def _book(name: str, session: str, final: bool = True, of: str = "saved") -> dict[str, object]:
    book = {"update_task_id": name, "update_publication_hash": name}
    said = {"positions_session": session, "final_delivery": final}
    said["recorded_at"] = f"{session}T12:00:00+00:00"
    return {"book": book, "strategy_package_id": "STRATEGY", "checkpoint_hash": of, **said}


def _lost(kind, admitted=None, ended=None):
    """A record History could not read, as it lists one: a Task's says when it was admitted, and
    when it ended once it has."""
    at = (
        {}
        if admitted is None
        else {"recorded_at": f"{admitted}T12:00:00.5+00:00", "ended_at": None}
    )
    if ended is not None:
        at["ended_at"] = f"{ended}T12:00:00.5+00:00"
    return {"kind": kind, "failure_code": f"store.lost_{kind.lower()}", **at}


LOST_REVIEW, UPDATE = _lost("CRO_REVIEW"), "portfolio_public_watermark_advancement"


def _asked(books, reviewed, still_open, day, monkeypatch, of=None, update=None):
    """Ask for a day over what History lists; the first screen is its book's."""
    lost = [book for book in books if "failure_code" in book]
    books = [book for book in books if "failure_code" not in book]
    listed = [
        *({**book, "kind": "CONTINUOUS_UPDATE"} for book in books),
        *({"kind": "CRO_REVIEW", "book": {"update_publication_hash": name}} for name in reviewed),
    ]
    asked = []

    def listing(*, limit):
        asked.append(limit)
        return {"entries": listed, "blocked_entries": lost}

    read = []

    def published_floor(_store, task, _hash):
        read.append(task)
        return task

    monkeypatch.setattr(committee, "published_floor", published_floor)
    monkeypatch.setattr(committee, "verdict", lambda name, _now: None if name in still_open else {})
    host = SimpleNamespace(
        dispatcher=SimpleNamespace(serving_request=_nothing_held, clock=lambda: NOW),
        goals=SimpleNamespace(store=None),
        _research_history=lambda: SimpleNamespace(listing=listing, checkpoint=_sealed),
        _first_screen=lambda entry, standing, review, _language, _now, floor: {
            "floor": floor(*entry["book"].values()),
            "earlier_update": None,
            "book": entry["book"]["update_task_id"],
            "date": entry["positions_session"],
            "review": standing,
            "reviewed": review is not None,
        },
    )
    answer = PortfolioOperationsViews.today(host, day, "en", of, update)
    assert asked == [None], "History is asked once, for every entry"
    assert len(read) == len(set(read)), "and each committee once"
    return answer


def _sealed(checkpoint):
    return SimpleNamespace(book_task_id=checkpoint)


def _counted(read, reads, asking):
    """`read`, its calls by this test's own thread counted; the Host's other threads are not."""

    def counted(*args, **named):
        reads[read.__name__] += get_ident() == asking
        return read(*args, **named)

    return counted


class _nothing_held:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


NOW = datetime(2026, 12, 17, tzinfo=UTC)
READING, HASH = Reading(), fixture_digest("a day's publication")
MON, TUE, WED = "2026-12-14", "2026-12-15", "2026-12-16"
TWO_DAYS = [_book("tue", TUE), _book("mon", MON)]
NONE, DELIVERED = (None, None, False), ("DELIVERED", None, True)


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("books", "reviewed", "still_open", "day", "shown", "standing", "newer", "on_its_page"),
    [
        (TWO_DAYS, "tue mon", "", None, "tue", "DELIVERED", None, True),
        (TWO_DAYS, "mon", "", None, "mon", "DELIVERED", (TUE, "REVIEW_UNFINISHED"), False),
        (TWO_DAYS, "tue mon", "tue", None, "mon", "DELIVERED", (TUE, "COMMITTEE_OPEN"), False),
        (TWO_DAYS, "mon", "", TUE, "tue", "REVIEW_UNFINISHED", None, True),
        (TWO_DAYS, "tue mon", "", MON, "mon", "DELIVERED", None, False),
        (TWO_DAYS, "", "", None, "tue", "REVIEW_UNFINISHED", None, True),
        (TWO_DAYS[::-1], "tue mon", "", None, "tue", "DELIVERED", None, False),
        (TWO_DAYS[::-1], "tue mon", "", MON, "mon", "DELIVERED", None, False),
        (
            [_book("part", WED, final=False), *TWO_DAYS],
            "tue",
            "",
            None,
            "tue",
            "DELIVERED",
            None,
            True,
        ),
        ([_book("again", TUE), *TWO_DAYS], "again tue", "", None, "again", "DELIVERED", None, True),
        (TWO_DAYS, "tue mon", "", WED, None, None, None, False),
        ([], "", "", None, None, None, None, False),
        ([*TWO_DAYS, LOST_REVIEW], "mon", "", None, "store.lost_cro_review", None, None, False),
        ([*TWO_DAYS, LOST_REVIEW], "mon", "", TUE, "store.lost_cro_review", None, None, False),
        ([*TWO_DAYS, LOST_REVIEW], "tue", "", None, "tue", "DELIVERED", None, True),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", "", None, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", "", WED, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", "", TUE, "tue", "DELIVERED", None, True),
        ([*TWO_DAYS, _lost(UPDATE, MON, MON)], "tue mon", "", None, "tue", *DELIVERED),
        ([*TWO_DAYS, _lost(UPDATE, MON, WED)], "tue mon", "", None, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost(UPDATE, MON)], "tue mon", "", None, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost("research_experiment", WED)], "tue", "", None, "tue", *DELIVERED),
    ],
    ids=[
        "the latest delivered",
        "a newer book is not reviewed yet",
        "a newer book's committee is open",
        "an unfinished day by its name",
        "an older day by its name",
        "nothing delivered yet",
        "an older day computed later",
        "that older day by its name, though computed last",
        "a book its Task has not finished",
        "a day computed twice",
        "a day without a book",
        "no book at all",
        "the latest day's review cannot be read",
        "a named day's review cannot be read",
        "a review of another day cannot be read",
        "a later update cannot be read",
        "the named day's update cannot be read",
        "a day by its name though a later update cannot be read",
        "an update that had ended before cannot be read",
        "one that began before and ended after cannot be read",
        "one that began before and still runs cannot be read",
        "a study cannot be read",
    ],
)
def test_home_shows_the_latest_delivered_day_or_the_day_named(
    books, reviewed, still_open, day, shown, standing, newer, on_its_page, monkeypatch
):
    if str(shown).startswith("store."):  # never another day in its place, nor one unreviewed
        with pytest.raises(ValueError, match=shown):
            _asked(books, reviewed.split(), still_open.split(), day, monkeypatch)
        return
    answer = _asked(books, reviewed.split(), still_open.split(), day, monkeypatch)
    if shown is None:
        assert answer == {"status": "NO_BOOK", "date": day}
        return
    assert (answer["book"], answer["review"]) == (shown, standing)
    assert answer["reviewed"] is (shown in reviewed.split())
    assert answer["earlier_update"] == (None if on_its_page else shown), "any other, by its update"
    named = answer.get("newer")
    assert (named and (named["date"], named["review"])) == newer


TWO_BOOKS = [
    _book("new-wed", WED, of="new"),
    _book("new-tue", TUE, of="new"),
    _book("old-tue", TUE, of="old"),
    _book("old-mon", MON, of="old"),
]


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("of", "day", "shown", "days", "on_its_page"),
    [
        (None, None, "new-wed", [WED, TUE], True),
        ("old", None, "old-tue", [TUE, MON], True),
        ("old", TUE, "old-tue", [TUE, MON], True),
        ("old", MON, "old-mon", [TUE, MON], False),
        ("new", TUE, "new-tue", [WED, TUE], False),
        ("old", WED, None, None, None),
        ("never run", None, None, None, None),
    ],
    ids=[
        "any book's latest",
        "a replaced book's own latest",
        "a day both ran",
        "a day before its last",
        "the other's on that day",
        "a day only the other ran",
        "a book that never ran",
    ],
)
def test_a_saved_books_day_is_its_own_whatever_else_ran_on_it(
    of, day, shown, days, on_its_page, monkeypatch
):
    names = [str(book["book"]["update_task_id"]) for book in TWO_BOOKS]
    answer = _asked(TWO_BOOKS, names, [], day, monkeypatch, of)
    if shown is None:
        assert answer == {"status": "NO_BOOK", "date": day}
        return
    assert (answer["book"], answer["days"]) == (shown, days)
    assert answer["earlier_update"] == (None if on_its_page else shown)


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("books", "reviewed", "asked", "shown", "latest"),
    [
        (TWO_BOOKS, "all", {}, "new-wed", True),
        (TWO_BOOKS, "all", {"update": "old-tue"}, "old-tue", False),
        (TWO_BOOKS, "all", {"update": "new-tue"}, "new-tue", False),
        (TWO_BOOKS, "all", {"day": TUE}, "new-tue", False),
        (TWO_BOOKS, "all", {"update": "new-wed"}, "new-wed", True),
        (TWO_BOOKS, "all", {"day": WED}, "new-wed", True),
        (TWO_BOOKS, "all", {"of": "old"}, "old-tue", False),
        (TWO_BOOKS, "new-tue", {"day": WED}, "new-wed", False),
        (TWO_BOOKS, "new-tue", {"day": TUE}, "new-tue", True),
        (TWO_BOOKS, "all", {"update": "old-tue", "day": MON}, None, None),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", {"day": TUE}, "tue", False),
        ([*TWO_DAYS, LOST_REVIEW], "mon", {"day": MON}, "mon", False),
    ],
    ids=[
        "nothing named",
        "an update beside another book's of that day",
        "that other one",
        "that day alone, which is the newest book's",
        "the latest one by its update",
        "the latest one by its day",
        "a book whose own latest is not the workspace's",
        "a newer day not delivered yet",
        "the delivered day before it",
        "an update that is not of the day named",
        "a later update that cannot be read",
        "a later day's review that cannot be read",
    ],
)
def test_a_day_says_whether_it_is_the_one_an_unnamed_ask_answers(
    books, reviewed, asked, shown, latest, monkeypatch
):
    """An address keeps the day it names unless the unnamed one opens that same update."""
    names = [str(b["book"]["update_task_id"]) for b in books if "book" in b]
    reviews = names if reviewed == "all" else reviewed.split()
    day = asked.get("day")
    answer = _asked(books, reviews, [], day, monkeypatch, asked.get("of"), asked.get("update"))
    if shown is None:
        assert answer == {"status": "NO_BOOK", "date": day}
        return
    assert (answer["book"], answer["latest"]) == (shown, latest)


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
def test_a_day_is_composed_once_until_its_words_change(monkeypatch):
    """Its digests hold it, a language at a time, until its entry opens; a day whose committee
    still talks is composed without what the members have said."""
    composed, opened = [], {**_book("tue", TUE)["book"], "session": ("vendor", "session")}
    realized = {"source_book_task_id": "book", "publication_hash": HASH}
    said = SimpleNamespace(messages=[{"id": "first"}], opened=opened)
    opens = {"schedule": {"entry_open_at": (NOW + timedelta(hours=1)).isoformat()}}
    snapshot = {"sections": {"positions": {"value": opens}, "evidence_cro": {}}}

    def compose(**parts):
        composed.append(parts)
        return snapshot, replace(READING, companies=ENGLISH)

    views = portfolio_operations_views
    monkeypatch.setattr(research_delivery, "update_delivery", compose)
    line = [
        {"date": day, "ours": n / 100, "index": 0.0} for n, day in enumerate(["12-14", "12-15"])
    ]
    facts = iter([{"result": {"line": line}, "first": None}])  # and no second read
    monkeypatch.setattr(workbench_review, "workbench_review", lambda *_: None)
    monkeypatch.setattr(day_facts, "day_facts", lambda _host, _readback: next(facts))
    monkeypatch.setattr(
        views,
        "first_screen",
        lambda _, reading: SimpleNamespace(
            answer=lambda: {
                "verdict": reading.language,
                "names": reading.companies,
                "compared": None,
                "holdings": [],
            }
        ),
    )
    host = SimpleNamespace(
        todays={},
        readbacks=SimpleNamespace(read=lambda _key, compose: compose()),
        _published_day=lambda book, _floor: str(book.update_task_id),
        _delivery_parts=lambda *_, positions, floor, day: {
            "day": day,
            "committee": ["a word"],
            "floor": said,
            "readback": {"realized_performance": realized, "position_rows": ROWS},
            "review": reviewer(),
        },
    )
    host._day_facts = partial(PortfolioOperationsViews._day_facts, host)
    entry = {**_book("tue", TUE), "strategy_package_id": "BOOK"}
    entry["book"] = {
        "update_task_id": str(UUID(int=1)),
        "update_publication_hash": HASH,
        "position_basis": "CONDITIONAL_ESTIMATE",
    }
    review = {"review_publication_hash": HASH, "recorded_at": "2026-12-15T20:00:00+00:00"}

    def ask(standing, language, at=NOW):
        return PortfolioOperationsViews._first_screen(
            host, entry, standing, review, language, at, lambda *_: said
        )

    assert [ask("DELIVERED", tongue)["verdict"] for tongue in ("en", "zh", "en")] == [
        "en",
        "zh",
        "en",
    ]
    assert [ask("DELIVERED", tongue)["names"] for tongue in ("en", "zh")] == [ENGLISH, CHINESE]
    assert [parts["floor"] is said for parts in composed] == [True, True], "once a language"
    assert {parts["day"] for parts in composed} == {str(UUID(int=1))}, "read as published"
    assert ask("COMMITTEE_OPEN", "en")["verdict"] is None
    assert (composed[-1]["committee"], composed[-1]["floor"]) == (None, None)
    assert ask("DELIVERED", "en", NOW + timedelta(hours=2))["book_task_id"] == "book"
    assert len(composed) == 4, "its entry opened, so its words are composed again"
    assert ask("DELIVERED", "zh")["result"]["ours"] == "+1.0%", "one result, whatever the language"


TODAYS_LISTS = r"""
const assert=require('node:assert/strict');const {chromium}=require('playwright-core');
(async()=>{
 const [launch,books]=process.argv.slice(1),sealed=Object.entries(JSON.parse(books));
 const browser=await chromium.launch({headless:true});
 const at=(page,address)=>
  page.goto(new URL('/workbench.html'+address,launch).href).then(()=>page.reload());
 const named=page=>page.locator('.page-card .page-name').evaluateAll(all=>
  all.map(one=>(one.querySelector('small')||one).textContent.trim()));
 try {
  const page=await browser.newPage();await page.goto(launch.replace(/#.*/,'')+'#page=overview');
  const failures=[];page.on('pageerror',error=>failures.push(error.message));
  for (const [day,held] of sealed) {
   const rows=Object.entries(held).map(([ticker,[was,now]])=>({ticker,was,now}));
  const now=rows.filter(row=>row.now!=='0.00%'),tickers=some=>some.map(row=>row.ticker).sort();
  const moved=rows.filter(row=>(row.was==='0.00%')!==(row.now==='0.00%'));
   // Each list of the day is whole on a press, and names what the day's own sealed update records.
   for (const key of ['holdings','changes']) {
    await at(page,'#page=overview&card='+key+'&date='+day);
    await page.waitForSelector('.page-card[data-card="'+key+'"]');
    const rest=page.locator('[data-action="today-all"]');if (await rest.count()) await rest.click();
    await rest.waitFor({state:'detached'});
    const names=(await named(page)).sort();
    assert.deepEqual(names,tickers(key==='changes'?moved:now),day+': each of '+key);
    if (key==='changes') continue;
    const weights=await page.locator('.page-card .page-figure').allTextContents();
    assert.deepEqual(weights.sort(),now.map(row=>row.now).sort(),day+': at its own weight');
   }
   const said=await page.evaluate(()=>window.AlphaLattice.data.today().value);
   assert.deepEqual([said.date,said.review,said.cards.watch],[day,'REVIEW_UNFINISHED',null]);
   // The book's own page stands at the same day, each share before and now the update's.
   await at(page,'#'+new URLSearchParams({page:'portfolio',book:said.book_task_id,
    performance:'forward',date:day,forward_update:said.earlier_update||''}));
   await page.waitForSelector('.holdings-page:not([aria-busy]) .hold-row');
   const read=await page.evaluate(()=>({day:window.AlphaLattice.data.today().value.date,
    rows:[...document.querySelectorAll('.hold-row')].map(row=>
     [row.dataset.value,...['.today-was','.today-share'].map(share=>
      row.querySelector(share).textContent.trim())])}));
   assert.equal(read.day,day);
   assert.ok(read.rows.length>9,'its holdings are listed: '+JSON.stringify(read.rows.slice(0,2)));
   const shown=read.rows.map(([ticker,was,now])=>[ticker,[was,now.endsWith('%')?now:'0.00%']]);
   assert.deepEqual(Object.fromEntries(shown),held,
    day+': each share before and now is the one its own sealed update records');
   // A page of the same group keeps the day, and never shows another.
   await page.evaluate(()=>window.AlphaLattice.navigate('performance'));
   await page.waitForSelector('.performance-page:not([aria-busy])');
   const kept=await page.evaluate(()=>[window.AlphaLattice.data.today().value.date,
    window.AlphaLattice.data.raw().forward_holdings.entry_session]);
   assert.deepEqual(kept,[day,day],'Performance stands at the same day');
  }
  // Beside a conversation the list keeps each holding's sector and its order.
  await page.setViewportSize({width:560,height:900});await page.goBack();
  const sector=page.locator('.hold-row .hold-sector').first();
  await sector.waitFor({state:'attached'});
  assert.notEqual(await sector.evaluate(cell=>getComputedStyle(cell).display),'none');
  const order='[data-action="holding-sort"][data-value="sector"]';await page.locator(order).click();
  await page.locator(order+'[aria-pressed="true"]').waitFor();
  assert.deepEqual(failures,[]);console.log('Each list tells its own day');
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
"""


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
def test_todays_lists_tell_an_unreviewed_days_own_shares(tmp_path, monkeypatch):
    """A saved book run forward for three days, none reviewed: the latest day and an older one
    list what their own sealed updates hold, bought and sold, and the book's page stands at the
    same day with the shares before and now."""
    with activation_review_host(tmp_path / "workspace") as book:
        live, n = book.live, daily_inputs(book)
        service = SimpleNamespace(
            session=live,
            registry=live.operations.workspace_session.task_control_registry,
            get=partial(_json, live),
        )
        published, books = (), {}
        for day in range(3):
            value, _ = seed_update(
                service, n, previous=published[-1] if published else None, day=day
            )
            published = (*published, value)
            sealed = portfolio_update_positions(value, published)
            books[sealed.schedule.entry_session.isoformat()] = {
                name: [format_book_weight(was, precision=2), format_book_weight(now, precision=2)]
                for name, was, now in zip(
                    n.checkpoint.listing_labels, sealed.preceding, sealed.weights, strict=True
                )
                if was or now
            }
        days = sorted(books)
        history = _json(live, "/api/research-history")["entries"]
        assert {
            row["positions_session"] for row in history if row["kind"] == "CONTINUOUS_UPDATE"
        } == set(days)
        saved = str(n.checkpoint.book_task_id)
        own = _json(live, f"/api/workbench/today?book={saved}")
        assert (own["date"], own["days"], own["book_task_id"]) == (days[-1], days[::-1], saved)
        assert _json(live, f"/api/workbench/today?book={UUID(int=1)}")["status"] == "NO_BOOK"
        # The days are found in the history's one pass: no Task again, each plan and the one saved
        # checkpoint once.
        reads, asking = Counter(), get_ident()
        updates = live.operations.updates
        with monkeypatch.context() as patch:
            for owner, name in (
                (type(service.registry), "task"),
                (type(updates), "_plan_of"),
                (type(updates.store), "load_decision_checkpoint"),
            ):
                patch.setattr(owner, name, _counted(getattr(owner, name), reads, asking))
            live.operations.today(None, "en", str(UUID(int=1)))
        assert reads == Counter(_plan_of=3, load_decision_checkpoint=1)
        run_node(
            ["-e", TODAYS_LISTS, live.launch_url, json.dumps({d: books[d] for d in days[:0:-1]})],
            required=True,
            check=True,
            text=True,
            timeout=180,
            pinned_browser=True,
        )


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("query", "refused"),
    [
        ({"day": ["2026-12-14"]}, "workbench.query_field_unknown"),
        ({"date": ["yesterday"]}, "local_web.query_parameter_invalid:date"),
        ({"book": ["mine"]}, "local_web.query_parameter_invalid:book"),
        ({"update": ["mine"]}, "local_web.query_parameter_invalid:update"),
        ({"language": ["fr"]}, "local_web.query_parameter_invalid:language"),
    ],
    ids=["an unknown field", "no date", "no saved book", "no update", "an unknown language"],
)
def test_a_day_or_language_it_cannot_read_is_refused_by_name(query, refused):
    with pytest.raises(LocalWebError, match=refused):
        read_workbench_today(SimpleNamespace(), query)


_FRAMED = """
const assert=require('node:assert/strict'),{chromium}=require('playwright-core');
(async()=>{
 const [launch,foreign]=process.argv.slice(1),origin=new URL(launch).origin;
 const browser=await chromium.launch({headless:true});
 try {
  const context=await browser.newContext(),page=await context.newPage();
  const unsigned=await page.goto(origin+'/report/day');
  assert.equal(unsigned.status(),403);
  assert.ok((await page.content()).includes('local_web.session_token_absent'));
  await page.goto(launch);
  const inside=async url=>{await page.goto(url);
   const frame=await (await page.waitForSelector('iframe')).contentFrame();
   await frame.waitForLoadState();
   return frame.evaluate(()=>({said:document.querySelector('p')?.textContent||'',
    ran:document.documentElement.dataset.ran||'',
    styled:document.querySelector('p')?getComputedStyle(document.querySelector('p')).color:'',
    kept:document.querySelector('pre')?getComputedStyle(document.querySelector('pre')).whiteSpace
     :''})).catch(()=>null);};
  const read={said:'The day',ran:'',styled:'rgb(1, 2, 3)',kept:'pre-wrap'};
  assert.deepEqual(await inside(origin+'/workbench.html'),read);
  assert.notEqual((await inside(foreign+'/workbench.html'))?.said,'The day');
  await page.goto(origin+'/report/day');
  assert.equal(await page.evaluate(()=>document.documentElement.dataset.ran||''),'');
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
"""


@pytest.mark.proves("local_application.only_the_workbench_frames_a_days_report")
def test_a_days_report_shows_in_the_workbenchs_own_frame_alone():
    """A real browser: the signed-in Workbench frames the page with its own styles; a page of
    another origin is refused it, a browser without the session too, and a script in it never
    runs, framed or not."""
    page = (
        "<!doctype html><html><style>p{color:rgb(1,2,3)}</style><p>The day</p>"
        '<pre style="white-space:pre-wrap">A note</pre>'
        "<script>document.documentElement.dataset.ran='script'</script>"
        "<img src=/none.png onerror=\"document.documentElement.dataset.ran='handler'\"></html>"
    )

    def serving(address):
        web = LocalWebApplication()
        frame = f'<!doctype html><iframe src="{address}/report/day"></iframe>'
        web.add_asset("/workbench.html", frame.encode(), "text/html")

        @web.route("GET", "/report/day", session=True)
        def report(_query, _payload):
            return LocalWebResponse(
                HTTPStatus.OK,
                page.encode(),
                "text/html; charset=utf-8",
                content_security_policy=report_policy(page, framed=True),
                framed=True,
            )

        return LocalWebService(web, port=0)

    own = serving("")
    own.start()
    foreign = serving(own.url.rstrip("/"))
    foreign.start()
    try:
        run_node(
            ["-e", _FRAMED, own.launch_url, foreign.url.rstrip("/")],
            required=True,
            check=True,
            text=True,
            timeout=90,
            pinned_browser=True,
        )
    finally:
        foreign.stop()
        own.stop()
