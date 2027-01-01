"""The front's rows of every tool, written from src/alphalattice/tools.

Never edited by hand: change the tool's tool.json, then run
`python -m devtools.architecture.operation_registry --write`.
"""

from dataclasses import dataclass
from typing import Any, Final, Literal

# An assignment alias lets Literal flatten these into the public operation enum.
ToolOperation = Literal[
    "BOOK_RISK",
    "DIRECTION_LIST",
    "ANALYZE_TABLE",
    "ANALYZE_COMPARE",
    "ANALYZE_FORETELL",
    "ANALYZE_GAP",
    "ANALYZE_LOOK",
    "ANALYZE_RELATE",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolInputs:
    """The request fields the tools bring, which the shared request takes in."""

    beside: str | None = None
    rows_from: str | None = None
    steps: tuple[dict[str, Any], ...] | None = None
    save_as: str | None = None
    keep_always: bool | None = None
    ahead: str | None = None
    pair: tuple[str, ...] | None = None
    names: tuple[str, ...] | None = None
    since: str | None = None
    amount: float | None = None
    until: str | None = None


_FORM: Final[dict[str, dict[str, Any]]] = {
    "status": {
        "name": "status",
        "kind": "string",
        "required": True,
        "meaning": ("The operation's own name, or `REFUSED` with the code that says why."),
    },
    "sentence": {
        "name": "sentence",
        "kind": "string",
        "required": False,
        "meaning": ("The answer in a sentence, in the language asked (`--lang`)."),
    },
    "basis": {
        "name": "basis",
        "kind": "string",
        "required": False,
        "meaning": (
            "`CLOSE_TO_CLOSE`, or `OPEN_TO_OPEN` with the book or a strategy "
            "among the names, since it trades at the open. Dividends are put back "
            "in and splits taken out on both."
        ),
    },
    "subjects": {
        "name": "subjects",
        "kind": "array",
        "required": False,
        "meaning": (
            "One row for each name asked, in order, then for each the tool set "
            "beside them itself: `name` as the front knows it, `title`, and "
            "`figures`, each with its `value`, its `unit`, an `error` where it is "
            "an estimate, and the `from`, `through` and `count` of the days or "
            "months it rests on. "
        ),
    },
    "lacks": {
        "name": "lacks",
        "kind": "array",
        "required": False,
        "meaning": (
            "What is left out: whose, which figure, what it needs and how much "
            "there is; for anything but a short history also `why`, its `detail`, "
            "the `next_step` and the `nearest` names."
        ),
    },
    "deceives": {
        "name": "deceives",
        "kind": "array",
        "required": False,
        "meaning": ("What would mislead a reader of this very answer, a sentence each."),
    },
    "warnings": {
        "name": "warnings",
        "kind": "array",
        "required": False,
        "meaning": ("Each limitation with a stable `code` and local `detail`."),
    },
    "checks": {
        "name": "checks",
        "kind": "array",
        "required": False,
        "meaning": ("The `name`, `state` and `reason` of each check reported."),
    },
    "network_use": {
        "name": "network_use",
        "kind": "object",
        "required": False,
        "meaning": (
            "Only where something was read from the network for this question: "
            "`words`, the one line that says what and from whom, and `under`, "
            "whose yes it was read by; `ASKED` is the question's own, for this "
            "call alone."
        ),
    },
    "next_requests": {
        "name": "next_requests",
        "kind": "object",
        "required": False,
        "meaning": ("What to ask next, each a request ready to send."),
    },
}
"""What every question answers alike, by the name of its part."""
COMMANDS: Final[dict[str, tuple[str, str, str, str | None]]] = {
    "BOOK_RISK": (
        "portfolio",
        "risk",
        (
            "Shows how a dated book could lose, and how much: what carries its "
            "risk, what past falls would have cost, and whether the model was "
            "right."
        ),
        "task_id",
    ),
    "DIRECTION_LIST": (
        "direction",
        "list",
        (
            "Lists what the person said of how research should go, in their own "
            "words: the directions that stand, the newest first, and those they "
            "took back."
        ),
        None,
    ),
    "ANALYZE_TABLE": (
        "analyze",
        "table",
        (
            "Answers a question over one share, a few or the whole list in steps: "
            "fetches the prices missing for a symbol its SELECT names, describes "
            "a column, makes new ones, and says what came after a signal and "
            "whether chance alone would bring it."
        ),
        "rows_from",
    ),
    "ANALYZE_COMPARE": (
        "analyze",
        "compare",
        ("Which did better, and is the difference real?"),
        "names",
    ),
    "ANALYZE_FORETELL": (
        "analyze",
        "foretell",
        ("How far may it move next, and how sure is that?"),
        "names",
    ),
    "ANALYZE_GAP": ("analyze", "gap", ("Does the gap between two prices close again?"), "pair"),
    "ANALYZE_LOOK": ("analyze", "look", ("How has it done, and how does it move?"), "names"),
    "ANALYZE_RELATE": (
        "analyze",
        "relate",
        ("What does it move with, and has that changed?"),
        "names",
    ),
}
"""Each operation's noun, verb, purpose and positional field."""
REQUIREMENTS: Final[dict[str, tuple[tuple[str, ...], tuple[str, ...]]]] = {
    "BOOK_RISK": (("task_id",), ("beside", "task_id", "update_publication_hash")),
    "DIRECTION_LIST": ((), ()),
    "ANALYZE_TABLE": (("rows_from",), ("keep_always", "rows_from", "save_as", "steps")),
    "ANALYZE_COMPARE": (("names",), ("names", "since", "until")),
    "ANALYZE_FORETELL": (("names",), ("ahead", "names")),
    "ANALYZE_GAP": (("pair",), ("pair",)),
    "ANALYZE_LOOK": (("names",), ("amount", "names", "since", "until")),
    "ANALYZE_RELATE": (("names",), ("names", "since", "until")),
}
"""The fields each operation needs, and every field it takes."""
FIELDS: Final[dict[str, dict[str, Any]]] = {
    "beside": {
        "type": "string",
        "description": (
            "The Task of another dated update, whose own whole answer stands under `beside`."
        ),
    },
    "rows_from": {
        "type": "string",
        "description": (
            "A table kept here by name, a SELECT over the views of `data show` "
            "with `symbol` and `day`, or a CSV or Parquet file, by its name in "
            "the folder you are in or its full path."
        ),
    },
    "steps": {
        "type": "array",
        "items": {"type": "object"},
        "maxItems": 20,
        "description": (
            "Steps in order, each by its `do`: transform, describe, check, sort, "
            "regress or test; positions or curve only first. Transform adds "
            "columns or declares a model (made_by); describe reads columns; check "
            "reads coverage and counts no look; sort groups by a signal; regress "
            "tests a signal (on) against a forward return (outcome) with controls "
            "(beside); test compares outcomes or a sort by regime. Positions lays "
            "out shares held by day (of); curve sets an account (of), or the best "
            "of many, beside cash (or its rate a year), a fund and a pool column, "
            "as share, percent or worth."
        ),
    },
    "save_as": {
        "type": "string",
        "pattern": "^[A-Za-z][A-Za-z0-9_-]{0,63}$",
        "description": (
            "The name to keep the table under, for a later question to begin "
            "from. It is kept for seven days."
        ),
    },
    "keep_always": {
        "type": "boolean",
        "description": ("With --save-as, keep the saved table indefinitely instead of seven days."),
    },
    "ahead": {
        "type": "string",
        "pattern": "^(day|week|month)$",
        "description": (
            "How far: `day` (the next session), `week` (5 sessions) or `month` "
            "(21). Left out, `day`."
        ),
    },
    "pair": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "Exactly two names of stocks, funds or indices, in the order to fit "
            "them. A CSV or Parquet file of your own stands by its path: "
            "`prices.csv`, or `prices.csv:close` for one column."
        ),
    },
    "names": {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 1,
        "maxItems": 5,
        "description": (
            "1-5 symbols, company names, `SPY`, `book` (your latest research "
            "positions), `strategy:<name>`, `sector:<name>` or your own CSV or "
            "Parquet file: an account's `statement.csv`, money paid in and out "
            "left aside, or `prices.csv:close`. A name is read once the SEC's "
            "file of companies is here. A company no index list here holds is "
            "fetched from Yahoo where the workspace's network allows it. If Yahoo "
            "is unavailable, Market History can answer for a recent window of US "
            "prices alone, and the answer says so."
        ),
    },
    "since": {
        "type": "string",
        "pattern": "^\\d{4}-\\d{2}-\\d{2}$",
        "description": (
            "The day to count from, at its close (YYYY-MM-DD). Left out, `look` "
            "and `relate` take the last 252 sessions; `compare` gives the returns "
            "of those, and its leads over every day all of them have."
        ),
    },
    "amount": {
        "type": "number",
        "exclusiveMinimum": 0,
        "description": ("Dollars put in at that close, to say what they are worth now."),
    },
    "until": {
        "type": "string",
        "pattern": "^\\d{4}-\\d{2}-\\d{2}$",
        "description": (
            "The ending close, inclusive (YYYY-MM-DD). Leave it out to use the "
            "newest close. If the market was closed that day, the answer uses the "
            "previous close and names it."
        ),
    },
}
"""The request fields a tool brings, each with its JSON schema."""
ANSWERS: Final[dict[str, list[dict[str, Any]]]] = {
    "BOOK_RISK": [
        {
            "name": "status",
            "kind": "string",
            "required": True,
            "meaning": (
                "`BOOK_RISK`: the book was weighed under its day's model. `REFUSED`: "
                "it was not, and the code says why."
            ),
        },
        {
            "name": "risk_as_of",
            "kind": "string",
            "required": False,
            "meaning": ("The session whose close the model reads through."),
        },
        {
            "name": "positions_for",
            "kind": "string",
            "required": False,
            "meaning": ("The session the positions are for."),
        },
        {
            "name": "covered_part",
            "kind": "object",
            "required": False,
            "meaning": (
                "Present where the model leaves a holding out: the `weight` it "
                "covers, the `figures` of this answer that are of that part alone, "
                "and what that means (`in_words`). The whole book's figures are not "
                "known from them."
            ),
        },
        {
            "name": "volatility_annualized",
            "kind": "number",
            "required": False,
            "meaning": (
                "How much the return of the holdings the model covers is expected to "
                "vary in a year, as a fraction. It is the whole book's only where "
                "`covered_part` is absent."
            ),
        },
        {
            "name": "volatility_per_session",
            "kind": "number",
            "required": False,
            "meaning": ("The same for one session."),
        },
        {
            "name": "loss_one_day_in_twenty",
            "kind": "number",
            "required": False,
            "meaning": (
                "The loss the covered holdings pass on one day in twenty, if returns "
                "are normal: 1.645 of its volatilities, the 95% value at risk."
            ),
        },
        {
            "name": "expected_shortfall_one_day_in_twenty",
            "kind": "number",
            "required": False,
            "meaning": (
                "The covered holdings' average loss in the worst twentieth of a "
                "zero-mean normal return model, as a fraction of the book: 2.063 "
                "daily volatilities."
            ),
        },
        {
            "name": "historical_tail_loss",
            "kind": "object",
            "required": False,
            "meaning": (
                "One-session 95% value at risk and expected shortfall for the book's "
                "dated weights replayed over the last 252 exchange sessions or the "
                "shorter available history. A return must join consecutive exchange "
                "sessions. The distribution of past returns may differ from future "
                "returns. Reports usable sessions, tail sessions, and holdings with "
                "incomplete prices by name and weight. Missing holding returns use "
                "the weighted mean of the priced holdings, with cash unchanged. With "
                "no usable returns, status is NOT_HELD, with the reason and any known "
                "incomplete prices."
            ),
        },
        {
            "name": "shared_share",
            "kind": "number",
            "required": False,
            "meaning": (
                "The part of the covered holdings' risk that their Sectors carry "
                "together; the rest is each company's own."
            ),
        },
        {
            "name": "companies",
            "kind": "integer",
            "required": False,
            "meaning": ("How many of the companies held the model covers."),
        },
        {
            "name": "as_many_as",
            "kind": "number",
            "required": False,
            "meaning": (
                "How many holdings that moved each on its own would spread the "
                "covered holdings' risk as far: the square of the diversification "
                "ratio."
            ),
        },
        {
            "name": "sectors",
            "kind": "array",
            "required": False,
            "meaning": (
                "Each Sector held: its weight and its share of the covered holdings' "
                "risk, the largest first. The shares sum to one. The holdings of "
                "which no Sector is held stand in one row whose `sector` is null."
            ),
        },
        {
            "name": "industries_fitted_on",
            "kind": "object",
            "required": False,
            "meaning": (
                "How many `companies` the risk model's industries are fitted on, and "
                "`both_lists`, true where they are the strategy's own list and the "
                "workspace's together, as known when the holdings were chosen."
            ),
        },
        {
            "name": "without_a_sector",
            "kind": "object",
            "required": False,
            "meaning": (
                "The holdings of which no Sector is held here (`names`), what that "
                "does to the figures and what brings the Sectors (`in_words`). Left "
                "out where every holding has one."
            ),
        },
        {
            "name": "holdings",
            "kind": "array",
            "required": False,
            "meaning": (
                "Each company held that the model covers: its Sector (null where none "
                "is held), its weight and its share of the covered holdings' risk, "
                "the largest share first. The shares sum to one."
            ),
        },
        {
            "name": "beside_index",
            "kind": "object",
            "required": False,
            "meaning": (
                "The whole book beside the S&P 500 over the last 252 sessions: "
                "`beta`, how far the book moves when the index moves by one, from "
                "each session both have a price on to the next, `since` the first and "
                "`through` the last of them, and the index's own yearly volatility "
                "over its own exchange's sessions. It needs more than 21 sessions of "
                "prices. `without_a_price` names the holdings with incomplete prices "
                "in that time, with their weights; their missing returns are given "
                "the priced holdings' weighted mean."
            ),
        },
        {
            "name": "groups",
            "kind": "array",
            "required": False,
            "meaning": (
                "The covered holdings whose prices moved together over the last 252 "
                "sessions, each pair over those both have, the largest share of risk "
                "first: their `names`, the weight in each of their `sectors`, the "
                "group's weight and share of the covered holdings' risk, and "
                "`moves_alike`, the mean correlation of its names. Two groups are one "
                "from a mean of 0.4. A holding in no group moved by itself, or is "
                "named in `without_a_group` or `uncovered`."
            ),
        },
        {
            "name": "closest",
            "kind": "object",
            "required": False,
            "meaning": (
                "For each covered holding with a price on half of the last 252 "
                "sessions or more, the three others whose prices moved closest with "
                "its own, each with their correlation over the sessions both have."
            ),
        },
        {
            "name": "over_fewer_sessions",
            "kind": "object",
            "required": False,
            "meaning": (
                "Present where a covered holding was compared over fewer than the "
                "last 252 sessions: each of the `names` with its weight and the "
                "`sessions` it was compared over, and the same in a sentence "
                "(`in_words`)."
            ),
        },
        {
            "name": "together_lately",
            "kind": "object",
            "required": False,
            "meaning": (
                "Present where two covered holdings move together more in the last 63 "
                "sessions than over the last 252: more standard errors above that "
                "year's correlation than any pair in other stretches of 63 sessions "
                "taken from it, one from every third session, its end joined to its "
                "start, none that begins within 18 sessions of the last. The hundred "
                "largest holdings are looked at. The more pairs, the more it takes. "
                "In simulated portfolios where nothing changed a pair was still told "
                "in about 1 of 20, and a rise to a correlation of 0.6 was seldom "
                "found. It holds how many pairs (`count`), the ten of the largest "
                "weight (`pairs`: their `names`, the correlation over the "
                "`last_quarter` and over the `year`), and the same in a sentence "
                "(`in_words`)."
            ),
        },
        {
            "name": "without_a_group",
            "kind": "object",
            "required": False,
            "meaning": (
                "Present where a covered holding was compared with no other: each of "
                "the `names` with its weight and its sessions without a price, and in "
                "a sentence why: too few returns, its own or shared with any other, "
                "or returns that vary too little (`in_words`)."
            ),
        },
        {
            "name": "past_falls",
            "kind": "array",
            "required": False,
            "meaning": (
                "The whole book, its cash too, bought at the start of each bad "
                "stretch and held to its end: every fall of the index by a tenth or "
                "more since the prices begin, and the book's own worst month of the "
                "last year, each beside the index, whose own figures are null where "
                "it has no price for the stretch. A fall is told between the last "
                "sessions both the index and the book have by its high and by its "
                "low; `index_fall` gives the index's own days and fall where those "
                "are others, and `index_over` the days the index is told between "
                "where they are not `from` and `to`. A fall the holdings' exchange "
                "has not opened since is the index's alone, its `book` null. Where "
                "there is an `index_fall`, `path` draws each on its own exchange's "
                "days, null on the others. `path` holds what both had come to by each "
                "session. `without_a_price` names what was not listed yet, with its "
                "weight; it is given what the others came to on average."
            ),
        },
        {
            "name": "tilts",
            "kind": "array",
            "required": False,
            "meaning": (
                "What the book leans on: its mean rank in momentum, reversal, "
                "volatility and liquidity beside the plain mean of the list the book "
                "was chosen from. A rank is a name's place from 0 to 1 inside its own "
                "Sector. It is no share of risk."
            ),
        },
        {
            "name": "tilts_as_of",
            "kind": "string",
            "required": False,
            "meaning": (
                "The day the ranks in `tilts` are of, where that is not `risk_as_of`: "
                "the day the book was chosen, with the factors it was chosen by."
            ),
        },
        {
            "name": "model_record",
            "kind": "object",
            "required": False,
            "meaning": (
                "Whether the model was right: the volatility it expected of the "
                "study's own book against what came, over the last 60 and 250 "
                "sessions, and the days that lost more than its one day in twenty. "
                "`days` holds, for each session of the shorter one, what the book "
                "came to and the loss the model gave one day in twenty to pass. It is "
                "the study's book under each day's own model, not today's holdings."
            ),
        },
        {
            "name": "covered_weight",
            "kind": "number",
            "required": False,
            "meaning": (
                "The part of the book's weight the model covers. The rest is included "
                "in the price-based analysis where prices are available."
            ),
        },
        {
            "name": "uncovered",
            "kind": "array",
            "required": False,
            "meaning": (
                "Each holding the model does not cover, with its weight: it has no "
                "Sector there, or no return for a session up to this day. The "
                "price-based analysis includes it where prices are available."
            ),
        },
        {
            "name": "not_held",
            "kind": "array",
            "required": False,
            "meaning": (
                "Each part left out because the workspace does not hold what it is "
                "worked out from, or too little of it, with the reason's code and, of "
                "the ranks, why in words (`in_words`)."
            ),
        },
        {
            "name": "beside",
            "kind": "object",
            "required": False,
            "meaning": ("The whole answer of the update asked for as `beside`."),
        },
        {
            "name": "warnings",
            "kind": "array",
            "required": False,
            "meaning": ("An agent's notice when the risk answer could reach a study's held dates."),
        },
        {
            "name": "claim",
            "kind": "string",
            "required": False,
            "meaning": ("`REPORT_ONLY_NEVER_USED_FOR_WEIGHTS`: nothing here decides a holding."),
        },
        {
            "name": "directions",
            "kind": "object",
            "required": False,
            "meaning": (
                "The effective number of directions, largest share and daily variance "
                "under the current weights, with both halves when supported. Close to "
                "1 is usual for stocks, since the market moves them all: it is not "
                "the number of unrelated holdings. `groups` names holdings that moved "
                "together. Eigenvalues within 1% of each group's largest are grouped. "
                "If any weighted holding has no prices, the answer names it and "
                "withholds the result."
            ),
        },
    ],
    "DIRECTION_LIST": [
        {
            "name": "status",
            "kind": "string",
            "required": True,
            "meaning": (
                "`DIRECTIONS`, also where there is none. `REFUSED`: the history is "
                "not open, and the code says why."
            ),
        },
        {
            "name": "directions",
            "kind": "array",
            "required": False,
            "meaning": (
                "Each direction of the person's that stands, the newest first: its "
                "`id`, their words (`said`), when they said it (`said_at`), the goal "
                "it was said in (`goal_id`) and `taken_back_at`, null while it "
                "stands."
            ),
        },
        {
            "name": "taken_back",
            "kind": "array",
            "required": False,
            "meaning": ("Each one the person took back, the newest first, in the same form."),
        },
    ],
    "ANALYZE_TABLE": [
        {
            "name": "status",
            "kind": "string",
            "required": True,
            "meaning": (
                "`ANALYZE_TABLE`, or `REFUSED` with the code that says why and the "
                "`step` it stopped at."
            ),
        },
        {
            "name": "in_words",
            "kind": "array",
            "required": False,
            "meaning": (
                "The answer in sentences, first of all: one for each `sort`, `test` "
                "and `regress`, in their order, saying what came after and whether "
                "luck alone brings it. Of a curve asked alone, first real or luck, "
                "with how often luck alone does as well and what a record can never "
                "show; then what it made by itself with its error, and how its lead "
                "over cash, over the fund and over its pool stands to luck, for "
                "versions all fixed before any was tested. It is no judge's verdict."
            ),
        },
        {
            "name": "found",
            "kind": "array",
            "required": False,
            "meaning": (
                "What each `describe`, `check`, `sort`, `regress` and `test` said, in "
                "their order. `shape` is what a row was set beside: `ONE`, one "
                "share's days beside each other; `SEVERAL`, a few shares on the days "
                "they share; `LIST`, thirty or more beside each other on each day. A "
                "judged value has its error and the bar it must pass for all the "
                "looks taken; stands is null where the days are too few to say. What "
                "a later split may change, a price's level or a form that does not "
                "show otherwise, is told as a look back: a `detail` and its figures, "
                "with no verdict. `would_have_seen` is the difference that would be "
                "seen 8 times in 10. Set describe's expected to an array of symbols, "
                "the workspace's recorded roster (list), or a dated roster from a "
                "kept table or SELECT. Set outcome to a saved forward-return column "
                "or a horizon such as after_21. Coverage separates missing end prices "
                "from a missing requested outcome when the prices are present. When "
                "made_by declares a language model and knowledge_ends, sort and test "
                "show the earlier sample separately and judge only later sessions. A "
                "regime is a binary state known at the day's close. Each figure over "
                "names has the fewest and the most it compared on one of its days "
                "(`names_a_day`). A list sort also counts the names it put in groups "
                "(`ranked_a_day`), the rows of them with no outcome yet "
                "(`without_an_outcome`), and with a sector column the leading "
                "industry in its highest group. Regress reports a daily-standardized "
                "signal slope, its same-sample unadjusted slope, their signed ratio, "
                "and descriptive control slopes."
            ),
        },
        {
            "name": "table",
            "kind": "object",
            "required": False,
            "meaning": (
                "The table's card: its rows, names and days, and for each column "
                "`known`, how many sessions after the row's close its value was known "
                "(null where nothing says), `spans`, how many sessions an outcome "
                "runs over, `none`, how many rows have no price at its end, and "
                "`hides`, what misleads in it. `kept` is `SEVEN_DAYS`, `ALWAYS` or "
                "`NOT_KEPT` where the disk is nearly full; `moved` says whether the "
                "same steps gave other rows than last time, null where nothing of "
                "that time is left to compare."
            ),
        },
        {
            "name": "first_rows",
            "kind": "array",
            "required": False,
            "meaning": (
                "Five rows, of the newest day, without the returns ahead: to see one "
                "is a look, which `describe` takes."
            ),
        },
        {
            "name": "looks",
            "kind": "integer|null",
            "required": False,
            "meaning": (
                "How many looks at a return ahead were taken in this goal, or this "
                "session outside one, with this question's. Every one raises the bar "
                "of the next. Null where this question took no look."
            ),
        },
        {
            "name": "deceives",
            "kind": "array",
            "required": False,
            "meaning": ("What would mislead a reader of this very table, a sentence each."),
        },
        {
            "name": "warnings",
            "kind": "array",
            "required": False,
            "meaning": (
                "The limits this table has, each with a stable code and words in the "
                "requested language."
            ),
        },
        {
            "name": "checks",
            "kind": "array",
            "required": False,
            "meaning": (
                "Named checks, the state passed, failed, not_run or not_applicable, and the reason."
            ),
        },
    ],
    "ANALYZE_COMPARE": [
        _FORM["status"],
        _FORM["sentence"],
        _FORM["basis"],
        {
            **_FORM["subjects"],
            "meaning": _FORM["subjects"]["meaning"]
            + (
                "`return` (fraction): What a dollar put in came to over the last 252 "
                "sessions, or from the day named, its dividends put back in; "
                "`return_a_year` (fraction): Beside a file of your own: what a dollar "
                "came to a year, over all the days they share or from the day named; "
                "from 252 sessions; `deepest_fall_since` (fraction): Its deepest fall "
                "in those days, from its high to its low; `volatility_annualized` "
                "(fraction): How far its daily returns spread over the last 252 "
                "sessions, as a yearly rate; `lead_a_year` (fraction): How much more "
                "its daily returns came to than the first one's, on average over all "
                "the days they share, or from the day named, as a yearly rate; from "
                "252 sessions; `lead_over_the_days` (fraction): The same for those "
                "days as they are, where they are fewer; `lead_needed` (fraction): "
                "How large a yearly lead these days would take to tell the two apart, "
                "either way; `more_years` (years): How many more whole years would "
                "tell them apart, at this lead and as they swing now; absent past 50. "
                "`own_file`: Of a file of your own: the `column` read, what it was "
                "`read_as`, how far apart its rows stand (`a_row_is`), its days, each "
                "column `left_out` with why, and what is `not_in_it`. `verdict`: By "
                "the average day, not by what each came to: `better` or `worse` than "
                "the first, `not told apart`, `cannot be told` where the one ahead is "
                "a strategy tested on today's companies, or `too short` under 504 "
                "sessions. Absent wherever either is a strategy file that was judged: "
                "the versions tried are not counted here, and its own judge gave its "
                "one verdict with them counted. `beside`: The first name, which each "
                "of the others is compared with. A share no index list here holds "
                "says so in `in_a_list`, with the first day of its prices in "
                "`prices_from` and whether they came for this very question in "
                "`fetched_now`."
            ),
        },
        _FORM["lacks"],
        _FORM["deceives"],
        _FORM["warnings"],
        _FORM["checks"],
        _FORM["network_use"],
        _FORM["next_requests"],
    ],
    "ANALYZE_FORETELL": [
        _FORM["status"],
        _FORM["sentence"],
        _FORM["basis"],
        {
            **_FORM["subjects"],
            "meaning": _FORM["subjects"]["meaning"]
            + (
                "`low` (fraction): The return it ends above in 9 of 10 cases, from "
                "the last close to the close it settles at; `high` (fraction): The "
                "return it ends below in 9 of 10 cases, so 8 of 10 end between the "
                "two; `low_price` (usd): The price at `low`; of a share and SPY; "
                "`high_price` (usd): The price at `high`; `volatility_over_the_span` "
                "(fraction): How far its return spreads over the whole span, one "
                "standard deviation; `held_before` (fraction): Of the ranges worked "
                "out the same way over the last ten years or as far back as prices "
                "are held here, on spans that do not overlap and each from the days "
                "before it alone, the part that held, `count` being how many; "
                "`held_since` (fraction): Of the ranges said here of it for this span "
                "and settled by now, the part that held, `count` being how many; "
                "`traded_middle` (usd): The money traded in it a day over the span, "
                "as likely more as less; of a share and SPY; `traded_low` (usd): The "
                "money traded a day it stays above in 9 of 10 cases; `traded_high` "
                "(usd): The money traded a day it stays below in 9 of 10 cases. "
                "`own_file`: Of a file of your own: the `column` read, what it was "
                "`read_as`, how far apart its rows stand (`a_row_is`), its days, each "
                "column `left_out` with why, and what is `not_in_it`. `settles`: The "
                "session whose close the range is for. `method`: How the range was "
                "worked out: its `name`, and `how` in a sentence. `kept`: Whether "
                "this range stands in the record, to be marked when its day has come. "
                "`said_before`: The last five ranges said here of it, of any span: "
                "the day each was `said`, the day it `settles`, its `low` and `high`, "
                "what `came`, and whether it `held`; `state` is `SETTLED`, `OPEN`, or "
                "`NOT_SETTLED` where it had no close within five sessions of that "
                "day. A share no index list here holds says so in `in_a_list`, with "
                "the first day of its prices in `prices_from` and whether they came "
                "for this very question in `fetched_now`."
            ),
        },
        _FORM["lacks"],
        _FORM["deceives"],
        _FORM["warnings"],
        _FORM["checks"],
        _FORM["network_use"],
        _FORM["next_requests"],
    ],
    "ANALYZE_GAP": [
        _FORM["status"],
        _FORM["sentence"],
        _FORM["basis"],
        {
            **_FORM["subjects"],
            "meaning": _FORM["subjects"]["meaning"]
            + (
                "`ratio` (ratio): The fitted coefficient on the second log price.; "
                "`gap_now` (ratio): The latest gap in standard deviations of the "
                "fitted gap.; `wide_days` (count): Later sessions beyond two standard "
                "deviations of the fitted gap.; `closed_within` (fraction): The share "
                "of eligible later episodes that reached the fitted center within "
                "three half-times.; `engle_granger_statistic` (ratio): The "
                "Engle-Granger test statistic (statsmodels coint).; "
                "`engle_granger_p_value` (fraction): The Engle-Granger p-value.; "
                "`adf_statistic` (ratio): Augmented Dickey-Fuller statistic on the "
                "fitted gap.; `adf_p_value` (fraction): The Augmented Dickey-Fuller "
                "p-value.; `kpss_statistic` (ratio): KPSS level-stationarity "
                "statistic on the fitted gap.; `kpss_p_value` (fraction): The KPSS "
                "p-value, bounded by its reference table.. `own_file`: Of a file of "
                "your own: the `column` read, what it was `read_as`, how far apart "
                "its rows stand (`a_row_is`), its days, each column `left_out` with "
                "why, and what is `not_in_it`. `verdict`: The three tests' joint "
                "answer over the first half. `ratio_broke`: Whether a gap that had "
                "been returning widened and failed to reach the fitted center in the "
                "later check. `common_days`: Common sessions with usable prices. "
                "`omitted_days`: Sessions missing one or both usable prices in the "
                "shared span. `pairs_looked_at`: Pair questions counted under the "
                "current goal. `half_time`: Fitted sessions to halve the gap with its "
                "95% range. A null upper bound means the interval has no finite upper "
                "end. A share no index list here holds says so in `in_a_list`, with "
                "the first day of its prices in `prices_from` and whether they came "
                "for this very question in `fetched_now`."
            ),
        },
        _FORM["lacks"],
        _FORM["deceives"],
        _FORM["warnings"],
        _FORM["checks"],
        _FORM["network_use"],
        _FORM["next_requests"],
    ],
    "ANALYZE_LOOK": [
        _FORM["status"],
        _FORM["sentence"],
        _FORM["basis"],
        {
            **_FORM["subjects"],
            "meaning": _FORM["subjects"]["meaning"]
            + (
                "`return` (fraction): What a dollar put in came to, its dividends put "
                "back in; `return_by_price` (fraction): The same by its price alone; "
                "of a share and SPY; `return_this_year` (fraction): The same as "
                "`return` from the last close of the year before, whatever day was "
                "asked; `index_return` (fraction): SPY's over the same days, with its "
                "dividends; `deepest_fall_since` (fraction): Its deepest fall in "
                "those days, from its high to its low; `worth` (usd): What the amount "
                "is worth now, its dividends put back in; `worth_by_price` (usd): The "
                "same by its price alone; `last_day` (fraction): Its last session's "
                "return; `last_day_stands` (fraction): The part of all its days that "
                "returned less than the last one; `last_day_in_swings` (ratio): The "
                "size of its last session's return divided by the spread of its daily "
                "returns, one standard deviation, over the 21 sessions before; "
                "`volatility_annualized` (fraction): How far its daily returns spread "
                "over the last 252 sessions, as a yearly rate; `deepest_fall` "
                "(fraction): Its deepest fall in the last 252 sessions, from its high "
                "to its low; `falls_of_5pct` (count): How many of its days lost 5% or "
                "more; `share_of_falls_of_5pct` (fraction): The part of its days "
                "those are; `worst_month` (fraction): Its worst whole month, `count` "
                "being how many there are; `mean_of_worst_months` (fraction): The "
                "mean of the worst twentieth of its whole months, `count` being how "
                "many those are; `traded_a_day` (usd): The money traded in it a day, "
                "over the last 20 sessions; of a share and SPY; `holdings` (count): "
                "How many companies the book holds; `largest_weight` (fraction): The "
                "weight of the largest of them; `last_price` (usd): Its last close; "
                "with a strategy among the names, its last open; "
                "`volatility_21_sessions` (fraction): Annualized volatility over the "
                "last 21 exchange sessions; `usual_volatility_21_sessions` "
                "(fraction): Median volatility of earlier complete 21-session blocks "
                "that do not overlap; `volatility_21_sessions_q25` (fraction): Lower "
                "quartile of the earlier complete blocks; "
                "`volatility_21_sessions_q75` (fraction): Upper quartile of the "
                "earlier complete blocks; `volatility_21_sessions_ratio` (ratio): "
                "Recent annualized volatility divided by the earlier median; "
                "`volatility_21_sessions_percentile` (fraction): Recent volatility's "
                "midrank where at least five earlier blocks lie on each side. "
                "`own_file`: Of a file of your own: the `column` read, what it was "
                "`read_as`, how far apart its rows stand (`a_row_is`), its days, each "
                "column `left_out` with why, and what is `not_in_it`. `sector`: A "
                "share's Sector. `filings`: Its last three filings held here, each "
                "with its `form`, the day it was `public`, the end of its `period` "
                "and its `title`. `in_the_book`: Its observed `weight` and `rank` by "
                "weight in the running strategy's book, and `of` how many positions. "
                "`largest`: The book's largest holding. `positions_for`: The session "
                "the book's positions are for. `positions_strategy`: The strategy "
                "whose delivered positions are being described. `positions_in_use`: "
                "Whether that strategy was at work when the holdings were requested. "
                "`other_running_strategies`: The other strategies running alongside "
                "the one whose holdings are shown. `strategies_at_work`: Each of "
                "several at work: its day, `holdings` and what it `waits` for. "
                "`stopped_on`: The recorded day the strategy stopped. "
                "`position_basis`: The delivery's basis: a conditional estimate for "
                "the next entry or an observed research entry. `volatility_history`: "
                "Complete and omitted earlier 21-session windows, with counts above "
                "and below the recent one when available. `market_quote`: One local "
                "daily quote with its market, day, UTC exchange close or midnight "
                "boundary, currency, quote unit and scale, and price basis. A share "
                "no index list here holds says so in `in_a_list`, with the first day "
                "of its prices in `prices_from` and whether they came for this very "
                "question in `fetched_now`."
            ),
        },
        _FORM["lacks"],
        _FORM["deceives"],
        _FORM["warnings"],
        _FORM["checks"],
        _FORM["network_use"],
        _FORM["next_requests"],
    ],
    "ANALYZE_RELATE": [
        _FORM["status"],
        _FORM["sentence"],
        _FORM["basis"],
        {
            **_FORM["subjects"],
            "meaning": _FORM["subjects"]["meaning"]
            + (
                "`explained` (fraction): The part of its daily moves that all the "
                "others explain together; `correlation` (ratio): How alike its days "
                "and this one's are, from -1 to 1; `adds` (fraction): How much more "
                "of its moves is explained with this one beside those before it; "
                "`slope_alone` (ratio): How far it moved for each 1% of this one, "
                "taken alone; on SPY, its beta; `slope` (ratio): The same with the "
                "others held still; `slope_before` (ratio): `slope_alone` over the "
                "252 sessions before the last 63; `slope_lately` (ratio): "
                "`slope_alone` over the last 63 sessions; `slope_change` (ratio): How "
                "far the second is from the first; `on_its_worst_days` (fraction): "
                "Its mean return on SPY's worst twentieth of days, `count` being how "
                "many; `its_worst_days` (fraction): SPY's own mean return on those "
                "days. `own_file`: Of a file of your own: the `column` read, what it "
                "was `read_as`, how far apart its rows stand (`a_row_is`), its days, "
                "each column `left_out` with why, and what is `not_in_it`. "
                "`companies`: How many companies a Sector is the mean of. `without`: "
                "The company left out of its own Sector. A share no index list here "
                "holds says so in `in_a_list`, with the first day of its prices in "
                "`prices_from` and whether they came for this very question in "
                "`fetched_now`."
            ),
        },
        _FORM["lacks"],
        _FORM["deceives"],
        _FORM["warnings"],
        _FORM["checks"],
        _FORM["network_use"],
        _FORM["next_requests"],
    ],
}
"""Each answer's fields, in the form of a row of answers.json."""
ROUTES: Final[dict[str, str]] = {
    "BOOK_RISK": "/api/tools/book-risk",
    "DIRECTION_LIST": "/api/tools/directions",
}
"""The path each operation's page reads."""
WORK: Final[dict[str, tuple[str, tuple[str, ...]]]] = {
    "BOOK_RISK": ("book_risk", ("book_day", "price_history", "day_ranks", "study_record")),
    "DIRECTION_LIST": ("directions", ("kept_directions",)),
    "ANALYZE_TABLE": (
        "table",
        (
            "courses",
            "keep_table",
            "table_bars",
            "table_cases",
            "table_factors",
            "table_look",
            "table_rows",
            "table_tries",
            "session_after",
        ),
    ),
    "ANALYZE_COMPARE": ("compare", ("courses", "market_comparison")),
    "ANALYZE_FORETELL": ("foretell", ("courses", "said_ranges", "session_after", "keep")),
    "ANALYZE_GAP": ("gap", ("courses", "market_comparison", "pair_look")),
    "ANALYZE_LOOK": ("look", ("book_now", "courses", "last_filings", "market_quote")),
    "ANALYZE_RELATE": ("relate", ("courses", "market_comparison")),
}
"""Each operation's folder and the Host's readers it is handed."""
KEPT: Final[dict[str, str]] = {"BOOK_RISK": "update"}
"""What each operation's answer is kept with, where it is."""
EFFECTS: Final[dict[str, str]] = {
    "ANALYZE_TABLE": "KEEPS_A_TABLE",
    "ANALYZE_FORETELL": "KEEPS_A_PREDICTION",
    "ANALYZE_GAP": "COUNTS_PAIR_LOOKS",
}
"""What an operation leaves behind; no other is handed a reader that writes."""
LISTED: Final[dict[str, str]] = {
    "ANALYZE_COMPARE": (
        "Use to compare stocks, funds or indexes: which had the better "
        "return, and whether the difference is real."
    ),
    "ANALYZE_FORETELL": (
        "Use for a forecast of how far a US-listed stock or fund may move "
        "next: its volatility ahead, and how sure that is."
    ),
    "ANALYZE_LOOK": (
        "Use for a US stock or fund in daily market data: price quote, "
        "return, volatility, falls; of a Hong Kong one, its quote."
    ),
    "ANALYZE_RELATE": (
        "Use for the correlation and beta of a stock or fund with the market, "
        "an index or another, and whether it changed."
    ),
}
"""When to use each of theirs that every app's list of tools has."""
FIGURES: Final[dict[str, dict[str, str]]] = {
    "ANALYZE_COMPARE": {
        "return": "fraction",
        "return_a_year": "fraction",
        "deepest_fall_since": "fraction",
        "volatility_annualized": "fraction",
        "lead_a_year": "fraction",
        "lead_over_the_days": "fraction",
        "lead_needed": "fraction",
        "more_years": "years",
    },
    "ANALYZE_FORETELL": {
        "low": "fraction",
        "high": "fraction",
        "low_price": "usd",
        "high_price": "usd",
        "volatility_over_the_span": "fraction",
        "held_before": "fraction",
        "held_since": "fraction",
        "traded_middle": "usd",
        "traded_low": "usd",
        "traded_high": "usd",
    },
    "ANALYZE_GAP": {
        "ratio": "ratio",
        "gap_now": "ratio",
        "wide_days": "count",
        "closed_within": "fraction",
        "engle_granger_statistic": "ratio",
        "engle_granger_p_value": "fraction",
        "adf_statistic": "ratio",
        "adf_p_value": "fraction",
        "kpss_statistic": "ratio",
        "kpss_p_value": "fraction",
    },
    "ANALYZE_LOOK": {
        "return": "fraction",
        "return_by_price": "fraction",
        "return_this_year": "fraction",
        "index_return": "fraction",
        "deepest_fall_since": "fraction",
        "worth": "usd",
        "worth_by_price": "usd",
        "last_day": "fraction",
        "last_day_stands": "fraction",
        "last_day_in_swings": "ratio",
        "volatility_annualized": "fraction",
        "deepest_fall": "fraction",
        "falls_of_5pct": "count",
        "share_of_falls_of_5pct": "fraction",
        "worst_month": "fraction",
        "mean_of_worst_months": "fraction",
        "traded_a_day": "usd",
        "holdings": "count",
        "largest_weight": "fraction",
        "last_price": "usd",
        "volatility_21_sessions": "fraction",
        "usual_volatility_21_sessions": "fraction",
        "volatility_21_sessions_q25": "fraction",
        "volatility_21_sessions_q75": "fraction",
        "volatility_21_sessions_ratio": "ratio",
        "volatility_21_sessions_percentile": "fraction",
    },
    "ANALYZE_RELATE": {
        "explained": "fraction",
        "correlation": "ratio",
        "adds": "fraction",
        "slope_alone": "ratio",
        "slope": "ratio",
        "slope_before": "ratio",
        "slope_lately": "ratio",
        "slope_change": "ratio",
        "on_its_worst_days": "fraction",
        "its_worst_days": "fraction",
    },
}
"""Each number a question gives, by its operation, with the unit it is in."""
TAKES: Final[dict[str, tuple[str, ...]]] = {
    "ANALYZE_COMPARE": ("SHARE", "INDEX", "SECTOR", "STRATEGY", "BOOK", "FILE"),
    "ANALYZE_FORETELL": ("SHARE", "INDEX", "SECTOR", "FILE"),
    "ANALYZE_GAP": ("SHARE", "INDEX", "FILE"),
    "ANALYZE_LOOK": ("SHARE", "INDEX", "SECTOR", "STRATEGY", "BOOK", "FILE"),
    "ANALYZE_RELATE": ("SHARE", "INDEX", "SECTOR", "STRATEGY", "BOOK", "FILE"),
}
"""The kinds of thing each question can be asked about."""
