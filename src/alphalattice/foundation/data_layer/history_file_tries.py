"""The tries of the files people write, a strategy's or a model's: each entered on the log
before its first day, and counted. Models and strategies are one count, since a strategy built on
the best of fifty models is the fifty-first look at the same years.

`enter` writes the whole entry as one transaction and commits it: what the file is, the list and
span it is judged on, the idea, the try it was changed from, the answers to the brief and the
chance its writer gives it. The same bytes on the same list and judge are answered with the try
that stands, and neither is answered before it is on the disk. `start` is the one step between an
entry and its first day, on every road and after every stop. Only what the file itself caused ends
a try as failed (`FileFault`); anything else leaves it running, and the same command goes on.
Nothing here judges a file or says what a result means."""

from __future__ import annotations

import json
import secrets
import sqlite3
from calendar import monthrange
from collections.abc import Mapping, Sequence
from dataclasses import InitVar, dataclass, field, replace
from datetime import date
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final, Literal, NamedTuple
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import project, scripts
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.history_runtime import (
    opened_log,
    recipe_in,
    select_in,
)
from alphalattice.foundation.data_layer.log import ATTRS_CHARACTERS, HostLog, define_in, uuid7
from alphalattice.foundation.data_layer.scripts import Said
from alphalattice.kernel.identity import blake3_digest

METHOD: Final = "strategy_file"
"""The method a file's recipe is of, whatever its kind; its parameters are the file, its list,
the judge and the costs, which a model has none of."""
_METHOD_TEXT: Final = "A strategy file judged day by day, holding what the file answers."
CHANCE_OF: Final = {
    "strategy": ("lead_above_zero", "The file beats holding its own list, after costs."),
    "model": ("ranking_above_zero", "The file's scores rank the returns that followed."),
}
"""What an entry's chance is of, for each kind of file."""
_LONGEST: Final = {
    **{"idea": 300, "label": 60, "why": 120, "change": 150, "considered": 110},
    "claim": 200,
}
_MOST_ANSWERS: Final = 3
_MOST_CONSIDERED: Final = 5
_MOST_BYTES: Final = {"context": 2048, "event": ATTRS_CHARACTERS}
"""What the log lets a trial's context and one event hold, here in bytes as they are written: the
longest idea, label and answers pass in any script."""
_UNMADE: Final = {
    **dict.fromkeys(("renews", "selection_id", "hypothesis_id"), str(UUID(int=0))),
    "recipe_key": blake3_digest(b""),
}
"""The ids an entry is written with, at their one length, before any is made."""

_TRIES_OF: Final = (
    "SELECT t.trial_id, t.state, t.registered_seq, s.valid_to, s.spec FROM trial t"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " WHERE t.recipe_key = ? AND s.universe_id = ? AND s.workspace_id = ?"
)
_OPEN: Final = (
    "SELECT json_group_array(json_object('trial_id', trial_id, 'state', state,"
    " 'valid_to', valid_to, 'spec', spec) ORDER BY registered_seq DESC)"
    f" FROM ({_TRIES_OF} AND t.state IN ('registered', 'running'))"
)
"""The tries of a file that are still open, from whatever first day, the newest first: two are open
at once where its list had other names between them."""
_OPEN_OF: Final = (
    "SELECT json_group_array(json_array(t.trial_id, json(r.params))"
    " ORDER BY t.registered_seq DESC) FROM recipe r"
    " JOIN trial t ON t.recipe_key = r.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " WHERE r.method_id = ? AND json_extract(r.params, '$.file') = ? AND s.workspace_id = ?"
    " AND t.state IN ('registered', 'running')"
)
_STANDING: Final = (
    f"{_TRIES_OF} AND s.valid_from = ? AND t.state <> 'cancelled'"
    " ORDER BY t.registered_seq DESC LIMIT 1"
)
"""The newest try of a file from one first day; one whose own entry names none is never it."""
_IDEA: Final = (
    "SELECT x.text FROM trial t JOIN hypothesis h ON h.hypothesis_id = t.hypothesis_id"
    " JOIN event_text x ON x.seq = h.stated_seq WHERE t.trial_id = ?"
)
_ENTERED: Final = (
    "SELECT s.workspace_id, t.state, r.params, t.selection_id, t.recipe_key,"
    " u.name, s.valid_from, s.valid_to, s.spec,"
    " ifnull(json_extract(t.context, '$.claim'), '{}') FROM trial t"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN definition_lineage u ON u.definition_id = s.universe_id"
    " JOIN recipe r ON r.recipe_key = t.recipe_key WHERE t.trial_id = ? AND r.method_id = ?"
)
_HELD: Final = (
    "SELECT json_group_array(t.trial_id) FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " WHERE r.method_id = ? AND t.trial_id IN (SELECT value FROM json_each(?))"
)
SET_ENTERED: Final = "strategy_set.entered"
SET_ENDED: Final = "strategy_set.ended"
SET_SAID: Final = "strategy_set.scripts_said"
SEALED_AGAIN: Final = (
    "(SELECT json_extract(z.attrs, '$.files') FROM event o JOIN event z"
    f" ON z.type = '{SET_ENDED}' AND z.subject_id = json_extract(o.attrs, '$.set')"
    " AND ({until} IS NULL OR z.seq <= {until})"
    " WHERE o.type = 'trial' AND o.subject_id = {trial} AND o.phase = 'started'"
    " ORDER BY z.seq LIMIT 1)"
)
"""How many files the bar of a set's version counts since the set was ended with versions that
never began, which it counts no more (`bar_of_ended`). It is a fact of that moment: a reader as of
the event `until` sees it once the set had ended by then, and `NULL` reads the log as it stands.
Null for any other try."""
_AT_START: Final = "json_extract(b.attrs, '$.files_at_start.' || json_quote({trial}))"
_BROUGHT: Final = (
    " FROM event b WHERE b.type = 'record.brought'"
    " AND json_type(b.attrs, '$.files_at_start.' || json_quote({trial})) = 'integer' LIMIT 1)"
)
BACKUP_START_COUNT: Final = f"(SELECT {_AT_START}{_BROUGHT}"
"""A backed-up try's count at its own start, stored outside its sealed events on restore."""
BACKUP_FILE_COUNT: Final = f"(SELECT coalesce({SEALED_AGAIN}, {_AT_START}){_BROUGHT}"
"""How many the bar of a backed-up try counts, as of `until` like any other's."""

_STARTED: Final = (
    "SELECT seq, span_id, trace_id, occurred_us FROM event"
    " WHERE type = 'trial' AND subject_id = ? AND phase = 'started'"
)
_VERSION_KEY: Final = (
    "json_array(json_extract(r.params, '$.file'),"
    " json_extract(r.params, '$.tables'), s.universe_id)"
)
"""One version, as a search counts it: the file, the held table rows and the list."""
_TRIAL_VERSION_KEYS: Final = (
    f"SELECT t.trial_id, {_VERSION_KEY} AS version_key FROM trial t"
    " JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
)
_START_COUNT: Final = (
    f"SELECT seq, {BACKUP_FILE_COUNT.format(trial='?1', until='NULL')},"
    f" coalesce({SEALED_AGAIN.format(trial='?1', until='NULL')}, json_extract(attrs, '$.files'))"
    " FROM event"
    " WHERE type = 'trial' AND subject_id = ?1 AND phase = 'started'"
)
_LOOKS: Final = (
    f"SELECT b.seq, t.trial_id, {_VERSION_KEY} AS version_key,"
    " iif(json_extract(b.attrs, '$.from') IS NULL, first_value(s.valid_from) OVER"
    f" (PARTITION BY {_VERSION_KEY} ORDER BY b.seq), s.valid_from) AS first"
    " FROM recipe r JOIN trial t ON t.recipe_key = r.recipe_key"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN event b ON b.type = 'trial' AND b.subject_id = t.trial_id AND b.phase = 'started'"
    " WHERE r.method_id = ?"
)
"""The look each start is of, as a bar counts it: a version over the days from one first day on. A
start says the day it is counted `from`. One of before that was said is of its version's first
look, whatever its own first day: a bar counted a version once then, and its verdict keeps that."""
FIRST_STARTS: Final = f"SELECT min(seq) AS seq FROM ({_LOOKS}) GROUP BY version_key, first"
"""Each file once on each list, on the rows of the tables it named and from each first day, at its
first start: what a bar counts, whatever research asked."""
_IN_CONTEXT: Final = scripts.COUNTS.format(said="json_extract(t.context, '$.scripts')")
_COUNTED_THERE: Final = "json_extract(t.context, '$.scripts.counted') IS NOT NULL"
STARTS: Final = (
    f"SELECT seq, 1 AS files FROM ({FIRST_STARTS.replace('= ?', '= ?1')}) UNION ALL"
    f" SELECT iif({_COUNTED_THERE}, t.registered_seq, b.seq), {_IN_CONTEXT} FROM recipe r"
    " JOIN trial t ON t.recipe_key = r.recipe_key LEFT JOIN event b"
    " ON b.type = 'trial' AND b.subject_id = t.trial_id AND b.phase = 'started'"
    f" WHERE r.method_id = ?1 AND {_IN_CONTEXT} > 0 AND ({_COUNTED_THERE} OR b.seq IS NOT NULL)"
    " UNION ALL"
    f" SELECT seq, {scripts.COUNTS.format(said='attrs')} FROM event"
    f" WHERE type = '{scripts.COMPARED}' AND {scripts.COUNTS.format(said='attrs')} > 0"
)
"""What a bar counts, by where it began: a file is one, and a try whose agent chose it among
versions it compared in scripts of its own brings those too, as its agent said them, but for a
number sent again (`scripts.speaks`). They count from where they were said, whether or not that file
ever runs; ones said before a saying told what is `counted`, from the start of their file."""
HELD_FIRST: Final = (
    "(SELECT json_extract(b.attrs, '$.files') FROM event b WHERE b.type = 'trial'"
    " AND b.subject_id = t.trial_id AND b.phase = 'started')"
)
"""How many files the bar of a try `t` counted when it was started as a version of a set: all that
had started by the first of the set, and the set whole (`_whole_set`). Null for a file judged by
itself, whose bar counts those that had started by its own start."""
HELD_TO: Final = (
    f"coalesce({SEALED_AGAIN.format(trial='t.trial_id', until='{until}')}, {HELD_FIRST})"
)
"""How many it counts as of `until`: once the set was ended, its versions that never began are out
of it."""
_SET_BAR: Final = (
    "SELECT json_extract(b.attrs, '$.files'), json_extract(b.attrs, '$.from') IS NOT NULL"
    " FROM event s, json_each(s.attrs, '$.tries') v"
    " JOIN event b ON b.type = 'trial' AND b.subject_id = v.value AND b.phase = 'started'"
    f" AND json_extract(b.attrs, '$.set') = s.subject_id WHERE s.type = '{SET_ENTERED}'"
    " AND s.subject_id = ? LIMIT 1"
)
_NOT_BEGUN: Final = (
    f"WITH begun AS ({_LOOKS.replace('= ?', '= ?1')}),"
    f" held AS ({_TRIAL_VERSION_KEYS.replace(' AS version_key', ' AS version_key, s.valid_from')}"
    " WHERE r.method_id = ?1)"
    " SELECT count(DISTINCT json_array(held.version_key, iif(?3, held.valid_from, NULL)))"
    " FROM event s, json_each(s.attrs, '$.tries') v JOIN held ON held.trial_id = v.value"
    f" WHERE s.type = '{SET_ENTERED}' AND s.subject_id = ?2 AND NOT EXISTS"
    " (SELECT 1 FROM begun WHERE begun.trial_id = held.trial_id"
    " OR begun.version_key = held.version_key AND (NOT ?3 OR begun.first IS held.valid_from))"
)
"""How many versions of a set no try has started yet: each from its own first day, or, for a set
that began before a start said its day, from any."""
SAID_IN_SCRIPTS: Final = (
    "(SELECT sum(iif(nth = 1, tried, counts)) FROM (SELECT *, row_number() OVER (ORDER BY seq) AS"
    " nth FROM (SELECT 0 AS seq, json_extract(t.context, '$.scripts.tried') AS tried,"
    f" {_IN_CONTEXT} AS counts UNION ALL SELECT c.seq, json_extract(c.attrs, '$.tried'),"
    f" {scripts.COUNTS.format(said='c.attrs')} FROM event c WHERE c.type = '{scripts.COMPARED}'"
    " AND c.subject_id = t.trial_id) WHERE tried IS NOT NULL))"
)
"""How many versions the agents of a try `t` said their scripts compared: the first number said with
it, though another file brought those to the bar, and what each later one added. Null where none
was said."""
TRIES_TOLD: Final = "strategy_file.tries_told"
"""How many versions the maker of a file is said to have tried, where it is more than was said of
the same bytes before, and where that was said: in a `claim` about a file that is judged, beside
the `returns` of a rule by day, or in the `backup` a restore brought."""
TOLD: Final = (
    "ifnull((SELECT max(json_extract(w.attrs, '$.tried')) FROM event w"
    f" WHERE w.type = '{TRIES_TOLD}' AND w.subject_id = {{file}}), 1)"
)
"""The most versions the maker of a file was ever said to have tried, this one among them. It is of
the file's bytes, whatever try, workspace or month it was said with, and of what was done before
its first day was judged: so it is read as it is known now, and asking again lowers no mark."""
_COUNTED: Final = (
    "SELECT coalesce(sum(begun.files), 0), min(e.recorded_us), max(e.recorded_us) FROM event e"
    f" JOIN ({STARTS}) begun ON begun.seq = e.seq WHERE ?2 IS NULL OR e.seq <= ?2"
)
_WORKS_FOR: Final = (
    "SELECT 1 FROM hypothesis h JOIN event e ON e.seq = h.stated_seq"
    " LEFT JOIN trial t ON t.hypothesis_id = h.hypothesis_id"
    " WHERE h.goal_id = ? AND coalesce(t.trial_id, json_extract(e.attrs, '$.trial_id')) = ?"
)
_VERSIONS: Final = (
    "SELECT t.trial_id, t.recipe_key, json_extract(t.context, '$.label') AS label,"
    f" {_VERSION_KEY} AS version_key, s.workspace_id,"
    " json_extract(e.attrs, '$.change') AS change,"
    " json_extract(e.attrs, '$.considered') AS considered"
    " FROM hypothesis h JOIN event e ON e.seq = h.stated_seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id"
    " JOIN trial t ON t.trial_id = coalesce(own.trial_id, json_extract(e.attrs, '$.trial_id'))"
    " JOIN selection s ON s.selection_id = t.selection_id"
    " JOIN recipe r ON r.recipe_key = t.recipe_key WHERE r.method_id = ? AND h.goal_id IS ?"
)
"""The files judged for a goal, each with what was said beside its idea there."""
_REPEATED: Final = (
    f"WITH held AS ({_VERSIONS}) SELECT label, trial_id FROM held"
    " WHERE change = ? AND ? NOT IN (SELECT recipe_key FROM held) LIMIT 1"
)
"""The version of a goal that has a change's words, unless this file is a version of it already."""
_UNWEIGHED: Final = (
    f"WITH held AS ({_VERSIONS}) SELECT count(*) > 0 AND count(considered) = 0 FROM held"
)
_SHOWN: Final = (
    f"SELECT min(trial_id) FROM ({_VERSIONS} AND EXISTS (SELECT 1 FROM event b"
    " WHERE b.type = 'trial' AND b.subject_id = t.trial_id AND b.phase = 'completed'"
    " AND b.recorded_us <= ifnull(?, b.recorded_us))) GROUP BY version_key, workspace_id"
)
_LET_GO: Final = (
    "(NOT EXISTS (SELECT 1 FROM event b WHERE b.type = 'trial' AND b.subject_id = t.trial_id"
    " AND b.phase = 'started') AND (SELECT min(EXISTS (SELECT 1 FROM event x"
    f" WHERE x.type = '{SET_ENDED}' AND x.subject_id = n.subject_id)) FROM event n,"
    f" json_each(n.attrs, '$.tries') v WHERE n.type = '{SET_ENTERED}'"
    " AND v.value = t.trial_id) IS 1)"
)
"""A try `t` that never began, of sets that were all ended: a search counts it no more."""
_SEARCH_COUNT: Final = (
    f"WITH held AS ({_VERSIONS} AND NOT {_LET_GO})"
    " SELECT count(DISTINCT version_key), ifnull(max(version_key = ?), 0) FROM held"
)


class FileFault(StrEnum):
    """What a file can do to end its own try: the only causes a try fails for."""

    REFUSED_ANSWER = "refused_answer"
    OVER_TIME = "over_time"
    OVER_MEMORY = "over_memory"


class BriefAnswer(NamedTuple):
    """What an agent did with one try the brief showed it, and why."""

    trial: str
    used: bool
    why: str


class Considered(NamedTuple):
    """An idea that was weighed and not run, and why."""

    idea: str
    why: str


class Claim(NamedTuple):
    """What the one who published a strategy said of it. Only where it comes from is always known;
    None is what was not said."""

    source: str
    public: str | None = None
    """The day it was first public: its maker had not seen the days after it."""
    yearly: float | None = None
    """What it is said to earn a year."""
    costs: float | None = None
    """What a trade was charged in that figure, in basis points a side."""
    first: str | None = None
    last: str | None = None
    """The days that figure is over."""
    tried: int | None = None
    """How many versions its maker says to have tried, this one among them."""


class TableRead(NamedTuple):
    """A kept table as a file is judged on it."""

    content: str
    """What its rows hash to."""
    artifact: str
    """The artifact that holds them, held for the try."""


class FileTry(NamedTuple):
    """The try an entry is answered with, and its state."""

    trial_id: str
    state: str
    spoken: scripts.Spoken | None = None
    """What the number said with it came to; None where none was."""


_ISSUED: Final = object()


@dataclass(frozen=True, slots=True)
class RunningTry:
    """What a day is judged under, as it was entered: a judge asks for one, and only `start` gives
    it, or `ended` for a try that has its result, so no road reaches a day without an entry, or on
    another span, list or judge."""

    trial_id: str
    file: str
    recipe_key: str
    """The file, its list, the judge and the costs."""
    selection_id: str
    universe: str
    """The list it was entered on, by name."""
    first: date
    last: date
    """The span it was entered on, whatever day it goes on."""
    tables: Mapping[str, str]
    """What the rows of each kept table it was entered on hash to."""
    issued: InitVar[object]
    spec: Mapping[str, Any] = MappingProxyType({})
    """What the entry says of its list; nothing for the workspace's own."""
    claim: Claim | None = None
    """What its publisher said of it, for a strategy that was seen elsewhere."""

    def __post_init__(self, issued: object) -> None:
        """Refuse one that neither `start` nor `ended` gave."""
        if issued is not _ISSUED:
            raise TypeError("a running try is given by start or ended, never made")


@dataclass(frozen=True, slots=True)
class Entered:
    """An entry as the log holds it, with what it was entered to be judged by."""

    workspace: str
    state: str
    params: Mapping[str, Any]
    selection_id: str
    recipe_key: str
    universe: str
    first: str
    last: str
    spec: Mapping[str, Any] = MappingProxyType({})
    claim: Claim | None = None


class FilesTried(NamedTuple):
    """How many files this store has started, each once on each list and with the versions its
    agent said it compared in scripts, and when it counted the
    first and the last: a restored or a second store holds fewer, and its days say so."""

    files: int
    first_us: int | None
    last_us: int | None


type VersionKey = tuple[str, tuple[tuple[str, str], ...]]
"""A file, and what the rows of each table it names hash to."""


class SearchEntry(NamedTuple):
    """A file's entry in a goal's declared search, with its caller's reason if it goes over."""

    versions: int
    reason: str | None


@dataclass(frozen=True)
class FileEntry:
    """What is written before a file's first day; one out of form is refused naming its field.

    `window` is a selection's (its cutoff_us, universe, valid_from, valid_to and spec), and
    `closes_us` the close of its last session, when `chance` has come true or not. `model` is
    the one its writer ran on, named only when the session reported one."""

    file: str
    judge: int
    costs: Mapping[str, Any]
    window: Mapping[str, Any]
    closes_us: int
    idea: str
    label: str
    chance: float
    product_version: str
    parent: str | None = None
    answers: tuple[BriefAnswer, ...] = ()
    model: str | None = None
    kind: str = "strategy"
    """A `strategy`'s file or a `model`'s."""
    goal: str | None = None
    """The research it is entered for: a goal of the workspace. It is no part of what makes two
    tries the same; a try entered for none stands among the workspace's loose ones."""
    change: str | None = None
    """What was changed from `parent`, in one sentence."""
    considered: tuple[Considered, ...] | None = None
    """What was weighed and not run; () says that nothing was, and None that nobody said."""
    same_list: str | None = None
    """For a window that says who its list holds (`spec`): the try whose list still comes to the
    same. Beside it only a try entered with that very `spec` can stand for this entry."""
    scripts: Said | None = None
    """How many versions its agent said its scripts compared. None where it said none."""
    search: SearchEntry | None = None
    file_name: str | None = None
    """The requested name of a goal's file, even before that goal declares its search."""
    tables: Mapping[str, TableRead] = field(default_factory=dict)
    """The kept tables it is judged on: the same file on other rows is another try."""
    claim: Claim | None = None
    """What its publisher said of it. It is no part of what makes two tries the same, so a try that
    stands keeps what was said when it was entered."""

    def __post_init__(self) -> None:
        """Refuse an entry the ledger could not read back as it was meant."""
        if self.claim is not None:
            _sentence("claim", self.claim.source, _LONGEST["claim"])
        for name in ("idea", "label"):
            _sentence(name, getattr(self, name), _LONGEST[name])
        if self.change is not None:
            _sentence("change", self.change, _LONGEST["change"])
        if len(self.considered or ()) > _MOST_CONSIDERED:
            raise _invalid("considered", f"at most {_MOST_CONSIDERED}")
        for one in self.considered or ():
            for part in one:
                _sentence("considered", part, _LONGEST["considered"])
        if len(self.answers) > _MOST_ANSWERS:
            raise _invalid("answers", f"at most {_MOST_ANSWERS}, one for each try shown")
        for answer in self.answers:
            _sentence("answers", answer.why, _LONGEST["why"])
        if not 0 <= self.chance <= 1:  # false for NaN too
            raise _invalid("chance", "a number from 0 to 1")
        if not all(self.window.get(name) for name in ("universe", "valid_from", "valid_to")):
            raise _invalid("window", "names its list, its first and its last session")


def ledger() -> tuple[HostLog, str]:
    """The Host's log and workspace for a judge to enter a file in; refused by name when no
    history is open, since a file is never judged without its entry."""
    opened = opened_log()
    if opened is None:
        raise DataError(
            "no history is open to enter a strategy file in", code="data_layer.file_ledger_closed"
        )
    return opened


def enter(log: HostLog, workspace: str, entry: FileEntry, *, actor: tuple[str, str]) -> FileTry:
    """The try of `entry` in `workspace`, on the disk when this returns: the one that stands for
    the same file, list, judge and costs, else a new one, `registered`.

    A judged try stands for its own first day alone, and is renewed, as a try of its own, once the
    span asked for ends a month later; one still open goes on from the day it was entered with. One
    a person cancelled never stands. An entry too long for the log is refused by name, and so is
    one inside an open unit of the log, before anything is written.
    A version whose change repeats another's in the same research is refused with both named.
    A try that stands joins the research the entry names, under the entry's idea (`join`), and what
    the entry says of its agent's scripts is kept with it."""
    require_room(entry)
    with log.unit(durable=True) as con:  # a try that stands may be one whose own sync failed
        return enter_in(log, con, workspace, entry, actor=actor)


def enter_in(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    entry: FileEntry,
    *,
    of_a_set: bool = False,
    actor: tuple[str, str],
) -> FileTry:
    """`enter`, in `log`'s open unit `con`. The change of a version `of_a_set` is made of the lines
    that differ, so its words may be another's too."""
    require_goal(con, workspace, entry.goal)
    name = str(entry.window["universe"])
    universe = define_in(log, con, "universe", name, project.UNIVERSE_TEXT, workspace=workspace)
    define_in(log, con, "method", METHOD, _METHOD_TEXT, workspace=workspace)
    params = {"file": entry.file, "judge": entry.judge, "costs": dict(entry.costs)}
    params["universe"] = universe
    if entry.tables:
        params["tables"] = {name: one.content for name, one in sorted(entry.tables.items())}
    recipe = recipe_in(log, con, METHOD, params, workspace=workspace, actor=actor)
    if entry.search is not None:
        version = con.execute(
            f"SELECT {_VERSION_KEY} FROM recipe r CROSS JOIN (SELECT ? AS universe_id) s"
            " WHERE r.recipe_key = ?",
            (universe, recipe),
        ).fetchone()[0]
        if _search_overrun(con, entry.goal, version, entry.search) is None:
            entry = replace(entry, search=None)
    if not of_a_set:
        _require_own_change(con, entry, recipe)
    if entry.claim is not None:
        told = (entry.file, entry.claim.tried)
        tell_tries_in(log, con, workspace, *told, source="claim", actor=actor)
    of = (recipe, universe, workspace)
    judged = con.execute(_STANDING, (*of, entry.window["valid_from"])).fetchone()
    answers = (
        FileTry(str(one["trial_id"]), str(one["state"]))
        for one in (*json.loads(con.execute(_OPEN, of).fetchone()[0]), judged)
        if one is not None
        and still_stands(one["state"], one["valid_to"], entry.window["valid_to"])
        and on_the_same_list(entry, str(one["trial_id"]), json.loads(one["spec"]))
    )
    if (stands := next(answers, None)) is not None:
        own = (stands.trial_id, entry.goal, entry.idea)
        _join(log, con, workspace, *own, beside=stated(entry), actor=actor)
        spoken = _compared(log, con, workspace, stands.trial_id, entry.scripts, actor=actor)
        return stands._replace(spoken=spoken)
    renews = None if judged is None else str(judged["trial_id"])
    return _write(log, con, workspace, entry, recipe, renews, actor=actor)


def join(
    log: HostLog,
    workspace: str,
    trial: str,
    goal: str | None,
    *,
    compared: Said | None = None,
    actor: tuple[str, str],
    file_name: str | None = None,
    search: SearchEntry | None = None,
    told: tuple[str, int | None] | None = None,
) -> scripts.Spoken | None:
    """Make a standing try one of `goal`'s, under the idea it was entered with, and keep how many
    versions its agent said its scripts `compared`, and how many the maker of its file is `told` to
    have tried, by the file's bytes. Once all are kept, or with none, nothing is written; the entry
    never changes. What the number compared came to is answered."""
    with log.unit(durable=told is not None) as con:
        require_goal(con, workspace, goal)
        idea = con.execute(_IDEA, (trial,)).fetchone()["text"]
        overrun = None
        if search is not None:
            version = con.execute(
                f"{_TRIAL_VERSION_KEYS} WHERE t.trial_id = ?",
                (trial,),
            ).fetchone()["version_key"]
            overrun = _search_overrun(con, goal, version, search)
        beside = _search_words(file_name, overrun)
        _join(log, con, workspace, trial, goal, idea, actor=actor, beside=beside)
        spoken = _compared(log, con, workspace, trial, compared, actor=actor)
        if told is not None:
            tell_tries_in(log, con, workspace, *told, source="claim", actor=actor)
    log.flush()
    return spoken


def _search_overrun(
    con: sqlite3.Connection, goal: str | None, version: str, search: SearchEntry
) -> str | None:
    """Return the reason only when a new version would exceed the declared limit."""
    method = project.lineage(con, "method", METHOD)
    count, known = con.execute(_SEARCH_COUNT, (method, goal, version)).fetchone()
    if known or count < search.versions:
        return None
    if search.reason is None:
        raise DataError(
            "This version exceeds the declared limit. Give a reason with --search-overrun-reason.",
            code="strategy_judge.search_overrun_reason_required",
        )
    return search.reason


def _compared(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    trial: str,
    said: Said | None,
    *,
    actor: tuple[str, str],
) -> scripts.Spoken | None:
    """Keep what an agent said of its scripts with a try that stands (`compared_in`)."""
    if said is None:
        return None
    return compared_in(log, con, workspace, trial, said, actor=actor)


def compared_in(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    trial: str,
    said: Said,
    *,
    actor: tuple[str, str],
) -> scripts.Spoken:
    """Keep what an agent said of its scripts, in `log`'s open unit `con`, with what it is of and
    how many versions count from here (`scripts.speaks`), which is decided here alone and answered.
    Nothing is kept where it adds none and settles none: the same command is given again when it
    goes on."""
    spoken = scripts.speaks(log.read, workspace, said)
    if not spoken.counts and not spoken.settles:
        return spoken
    spec = {"work": False, "subject": "trial", "required": ["goal", "session", "tried"]}
    text = "An agent said how many versions its scripts compared, with a file judged before."
    define_in(
        log, con, "event_type", scripts.COMPARED, text, spec | {"text": "none"}, workspace=workspace
    )
    log.record(
        scripts.COMPARED, ("trial", trial), spoken.kept(said), workspace=workspace, actor=actor
    )
    return spoken


def _join(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    trial: str,
    goal: str | None,
    idea: str,
    *,
    beside: Mapping[str, Any] = MappingProxyType({}),
    actor: tuple[str, str],
) -> None:
    """State `idea` on `goal` as one this try already answers, unless the try works for it."""
    if goal is None or con.execute(_WORKS_FOR, (goal, trial)).fetchone() is not None:
        return
    log.record(
        "hypothesis.stated",
        ("hypothesis", uuid7()),
        {**beside, "goal_id": goal, "trial_id": trial},
        text=idea,
        workspace=workspace,
        actor=actor,
    )


def require_goal(
    con: sqlite3.Connection, workspace: str, goal: str | None, until: int | None = None
) -> None:
    """Refuse a goal the log does not hold in `workspace`, or did not at the event `until`."""
    held = (
        "SELECT 1 FROM goal WHERE goal_id = ? AND workspace_id = ?"
        " AND set_seq <= ifnull(?, set_seq)"
    )
    if goal is not None and con.execute(held, (goal, workspace, until)).fetchone() is None:
        raise DataError(
            f"goal {goal!r} is not in the Host's history as known then",
            code="experience.goal_unknown",
        )


def _write(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    entry: FileEntry,
    recipe: str,
    renews: str | None,
    *,
    actor: tuple[str, str],
) -> FileTry:
    """A new try of `entry`: its idea, its selection, itself and the chance it was given."""
    _require_named(con, entry)
    said = entry.scripts
    spoken = None if said is None else scripts.speaks(log.read, workspace, said)
    selection, _ = select_in(log, con, entry.window, workspace=workspace, actor=actor)
    idea, trial = uuid7(), uuid7()
    log.record(
        "hypothesis.stated",
        ("hypothesis", idea),
        stated(entry) | ({} if entry.goal is None else {"goal_id": entry.goal}),
        text=entry.idea,
        workspace=workspace,
        actor=actor,
    )
    named = {"selection_id": selection, "recipe_key": recipe, "hypothesis_id": idea}
    registered = registration(entry, renews=renews, spoken=spoken, **named)
    log.record(
        "trial.registered",
        ("trial", trial),
        registered,
        workspace=workspace,
        actor=actor,
        version=project.FILE_TRIAL_VERSION,
    )
    log.record_set(
        [
            ("artifact.pinned", ("artifact", artifact), {"pin_id": trial}, workspace)
            for artifact in sorted({one.artifact for one in entry.tables.values()})
        ]
    )
    true_when, said = CHANCE_OF[entry.kind]
    expected = {
        "trial_id": trial,
        "target": {"kind": METHOD, "true_when": true_when},
        "horizon_us": entry.closes_us,
        "confidence": entry.chance,
    }
    log.record(
        "prediction.registered",
        ("prediction", uuid7()),
        expected,
        text=said,
        workspace=workspace,
        actor=actor,
    )
    return FileTry(trial, "registered", spoken)


def stated(entry: FileEntry) -> dict[str, Any]:
    """What is said beside the entry's idea: its change from its parent, and what was weighed and
    not run. What nobody said is left out."""
    said: dict[str, Any] = {} if entry.change is None else {"change": entry.change}
    if entry.considered is not None:
        said["considered"] = [one._asdict() for one in entry.considered]
    return said | _search_words(
        entry.file_name, None if entry.search is None else entry.search.reason
    )


def _search_words(file_name: str | None, overrun: str | None) -> dict[str, str]:
    """The recorded request name and reason for an entry that exceeded its search limit."""
    said = {} if file_name is None else {"search_name": file_name}
    if overrun is not None:
        said["search_overrun_reason"] = overrun
    return said


def require_room(entry: FileEntry) -> None:
    """Refuse an entry whose bytes, as they are written, pass what the log holds: a text within
    its characters can still take six bytes for one, a control character's escape."""
    most = (
        scripts.Spoken(entry.scripts.tried, _UNMADE["renews"], settles=True)
        if entry.scripts
        else None
    )
    written = registration(entry, spoken=most, **_UNMADE)
    field = "answers" if entry.claim is None else "claim"
    for part, value in (("context", written["context"]), ("event", written)):
        if len(canonical(value)) > _MOST_BYTES[part]:
            beside = "the label" if entry.claim is None else "the label and the answers"
            raise _invalid(field, f"with {beside} at most {_MOST_BYTES[part]} bytes written")
    ids = dict.fromkeys(("goal_id", "trial_id"), _UNMADE["hypothesis_id"])
    if len(canonical(stated(entry) | ids)) > _MOST_BYTES["event"]:
        raise _invalid(
            "considered", f"with the change at most {_MOST_BYTES['event']} bytes written"
        )


def _require_named(con: sqlite3.Connection, entry: FileEntry) -> None:
    """Refuse an entry that names a try this store does not hold."""
    shown = {answer.trial for answer in entry.answers}
    parent = set() if entry.parent is None else {entry.parent}
    method = project.lineage(con, "method", METHOD)
    found = con.execute(_HELD, (method, json.dumps(sorted(shown | parent)))).fetchone()
    held = set(json.loads(found[0]))
    for part, tries in (("answers", shown), ("parent", parent)):
        if not held.issuperset(tries):
            raise _invalid(part, "a try of this store, by its id")


def _require_own_change(con: sqlite3.Connection, entry: FileEntry, recipe: str) -> None:
    """Refuse a change in the words another version of the same research has, since neither then
    says what it changed. A file that is a version of it already goes on under any words."""
    if entry.goal is None or entry.change is None:
        return
    method = project.lineage(con, "method", METHOD)
    said = con.execute(_REPEATED, (method, entry.goal, entry.change, recipe)).fetchone()
    if said is not None:
        raise DataError(
            f"'{entry.change}' is already the change of '{said['label']}' ({said['trial_id']});"
            " say the one thing this file changes, with its new and its old value",
            code="data_layer.file_change_repeated",
        )


def nothing_weighed(log: HostLog, goal: str) -> bool:
    """Whether files were judged for `goal` and none says what was weighed and not run."""
    ((unweighed,),) = log.read(_UNWEIGHED, (log.lineage("method", METHOD), goal))
    return bool(unweighed)


def is_version_of(log: HostLog, goal: str, trial: str) -> bool:
    """Whether `trial` is one of the versions `goal` has, shown or not."""
    asked = f"SELECT 1 FROM ({_VERSIONS}) WHERE trial_id = ? LIMIT 1"
    return bool(log.read(asked, (log.lineage("method", METHOD), goal, trial)))


def versions_shown(
    log: HostLog, goal: str | None, *, known_us: int | None = None
) -> frozenset[str]:
    """The versions of `goal` that showed a result, by `known_us` where a moment is given, each by
    its first try: what a person or an agent is told that a question has tried. One only entered,
    refused before it began, still at work or stopped by its own file has shown none, and the same
    version by another name or a later judge is one."""
    rows = log.read(_SHOWN, (log.lineage("method", METHOD), goal, known_us))
    return frozenset(trial for (trial,) in rows)


def versions_held(log: HostLog, goal: str) -> set[VersionKey]:
    """The versions a goal's search counts, each by its file and the rows of the tables it names;
    the list is the file's own to name."""
    with log.reading() as con:
        method = project.lineage(con, "method", METHOD)
        counted = f"SELECT DISTINCT version_key FROM ({_VERSIONS} AND NOT {_LET_GO})"
        whole = f"SELECT json_group_array(json(version_key)) FROM ({counted})"
        found = json.loads(con.execute(whole, (method, goal)).fetchone()[0])
    return {version_key(file, tables) for file, tables, _ in found}


def version_key(file: str, tables: Mapping[str, str] | None) -> VersionKey:
    """A version as a search counts it."""
    return file, tuple(sorted((tables or {}).items()))


def version_keys(log: HostLog, trials: Sequence[str]) -> dict[str, str]:
    """Read the counted identity of each held trial in the search, less those it counts no more."""
    return dict(
        log.read(
            f"{_TRIAL_VERSION_KEYS} WHERE t.trial_id IN (SELECT value FROM json_each(?))"
            f" AND NOT {_LET_GO}",
            (json.dumps(trials),),
        )
    )


def registration(
    entry: FileEntry, *, renews: str | None, spoken: scripts.Spoken | None, **parts: str
) -> dict[str, Any]:
    """What `trial.registered` carries for `entry`, whose selection, recipe and idea are `parts`:
    its label, and the tries it renews, was changed from and was shown, stand in its context, with
    what its agent said of its scripts and what that was `spoken` of."""
    context: dict[str, Any] = {"label": entry.label}
    if renews is not None:
        context["renews"] = renews
    if entry.parent is not None:
        context["parent"] = entry.parent
    if entry.claim is not None:
        said = entry.claim._asdict().items()
        context["claim"] = {name: value for name, value in said if value is not None}
    if entry.answers:
        context["answers"] = [answer._asdict() for answer in entry.answers]
    if entry.scripts is not None and spoken is not None:
        context["scripts"] = spoken.kept(entry.scripts)
    model = {} if entry.model is None else {"model": entry.model}
    version = entry.product_version
    return {"seeds": [], "product_version": version, "context": context} | model | parts


def start(
    log: HostLog,
    workspace: str,
    trial: str,
    file: str,
    *,
    judge: int,
    costs: Mapping[str, Any],
    of_set: str | None = None,
    actor: tuple[str, str],
) -> RunningTry:
    """Admit the run of `file` by `judge` at `costs` under its entry `trial`, before any day of
    it: the first run marks the try started, and as a version `of_set` where one sent it, with how
    many files the bar of that set counts; a later one goes on under that start. Refused by name
    when `trial` is no open entry of just these in `workspace`, whatever sent the run. What it
    answers is what a day is judged under, and it and the entry are on the disk by then."""
    run = {"file": file, "judge": judge, "costs": dict(costs)}
    with log.unit(durable=True) as con:
        entered = _entered(con, trial)
        if first_run(entered, workspace, run, trial):
            assert entered is not None
            counts = {} if of_set is None else {"set": of_set, "files": _whole_set(con, of_set)}
            log.record(
                "trial",
                ("trial", trial),
                {"from": entered.first} | counts,
                phase="started",
                span=secrets.token_hex(8),
                workspace=workspace,
                actor=actor,
            )
    assert entered is not None  # `first_run` refused none
    return _running(trial, file, entered)


def _whole_set(con: sqlite3.Connection, set_id: str) -> int:
    """How many files the bar of every version of a set counts: those that had started by its
    first, and the versions of it that had not."""
    if (first := con.execute(_SET_BAR, (set_id,)).fetchone()) is not None:
        return int(first[0])
    method = project.lineage(con, "method", METHOD)
    started = con.execute(_COUNTED, (method, None)).fetchone()[0]
    return int(started + con.execute(_NOT_BEGUN, (method, set_id, True)).fetchone()[0])


def bar_of_ended(con: sqlite3.Connection, set_id: str) -> tuple[int, int] | None:
    """How many files the bar of a set counted that is ended now, and how many it counts without
    its versions that never began; None where all of them did or none has, so that it stays."""
    first = con.execute(_SET_BAR, (set_id,)).fetchone()
    method = project.lineage(con, "method", METHOD)
    if first is None:
        return None
    files, by_day = map(int, first)
    never = int(con.execute(_NOT_BEGUN, (method, set_id, by_day)).fetchone()[0])
    return (files, files - never) if never else None


def open_tries(
    log: HostLog, workspace: str, run: Mapping[str, Any]
) -> list[tuple[str, dict[str, str]]]:
    """The tries still open of `run`, a file, its judge and its costs, the newest first, each with
    the rows of the tables it was entered on: whatever days a new one would have, one goes on over
    its own."""
    with log.reading() as con:
        of = (project.lineage(con, "method", METHOD), run["file"], workspace)
        held = json.loads(con.execute(_OPEN_OF, of).fetchone()[0])
    return [
        (str(trial), params.get("tables", {}))
        for trial, params in held
        if all(params[name] == run[name] for name in run)
    ]


def entry_of(log: HostLog, trial: str) -> Entered:
    """A file's try as it was entered.

    Raises:
        DataError: The log holds no such try.
    """
    with log.reading() as con:
        entered = _entered(con, trial)
    if entered is None:
        raise _not_open(trial)
    return entered


def ended(log: HostLog, workspace: str, trial: str) -> RunningTry:
    """A try that has its result, as it was entered, for a judge that works the result out once
    more. Nothing is written: it is the same try, and no other is counted.

    Raises:
        DataError: `data_layer.file_try_not_ended`: `workspace` has no such try with a result.
    """
    with log.reading() as con:
        entered = _entered(con, trial)
    of = None if entered is None else (entered.workspace, entered.state)
    if entered is None or of not in {(workspace, "completed"), (workspace, "failed")}:
        raise DataError(
            f"{trial} is no try of this workspace that ended with a result",
            code="data_layer.file_try_not_ended",
        )
    return _running(trial, str(entered.params["file"]), entered)


def _running(trial: str, file: str, entered: Entered) -> RunningTry:
    return RunningTry(
        trial,
        file,
        entered.recipe_key,
        entered.selection_id,
        entered.universe,
        date.fromisoformat(entered.first),
        date.fromisoformat(entered.last),
        entered.params.get("tables", {}),
        _ISSUED,
        entered.spec,
        entered.claim,
    )


def complete(log: HostLog, workspace: str, trial: str, *, actor: tuple[str, str]) -> None:
    """End a running try whose every day was judged."""
    _end(log, workspace, trial, "completed", {}, actor)


def fail(
    log: HostLog, workspace: str, trial: str, fault: FileFault, *, actor: tuple[str, str]
) -> None:
    """End a running try by what its own file did."""
    _end(log, workspace, trial, "failed", {"cause": FileFault(fault).value}, actor)


def cancel(log: HostLog, workspace: str, trial: str, *, person: str) -> None:
    """End a running try at the person's word; no one else ends one so."""
    _end(log, workspace, trial, "cancelled", {}, ("person", person))


def _end(
    log: HostLog,
    workspace: str,
    trial: str,
    phase: str,
    attrs: Mapping[str, Any],
    actor: tuple[str, str],
) -> None:
    with log.unit() as con:
        entered = _entered(con, trial)
        if entered is None or (entered.workspace, entered.state) != (workspace, "running"):
            raise _not_open(trial)
        began = con.execute(_STARTED, (trial,)).fetchone()
        log.record(
            "trial",
            ("trial", trial),
            attrs,
            phase=phase,
            span=began["span_id"],
            trace=began["trace_id"],
            started_us=began["occurred_us"],
            cause=began["seq"],
            workspace=workspace,
            actor=actor,
        )
    log.flush()


def first_run(entered: Entered | None, workspace: str, run: Mapping[str, Any], trial: str) -> bool:
    """Whether `run`, a file, its judge and its costs, is in `workspace` the first of `trial`, held
    as `entered`; refused by name when that is no open entry of just these there."""
    if (
        entered is None
        or entered.workspace != workspace
        or entered.state not in {"registered", "running"}
        or {name: entered.params.get(name) for name in run} != dict(run)
    ):
        raise _not_open(trial)
    return entered.state == "registered"


def counted(log: HostLog, trial: str | None = None) -> FilesTried:
    """The files this store has started, whatever their span, judge, workspace or end; as they
    stood at the start of `trial` when one is named, a version of a set with the whole of it."""
    with log.reading() as con:
        files, origin = counted_in(con, trial)
    return files if origin is None else files._replace(files=origin)


def counted_in(con: sqlite3.Connection, trial: str | None = None) -> tuple[FilesTried, int | None]:
    """The counts in this read scope, a version of a set with the whole of it, and
    with the count at its start from its backup if known."""
    began = None if trial is None else con.execute(_START_COUNT, (trial,)).fetchone()
    if trial is not None and began is None:
        raise _not_open(trial)
    until, origin, held = (None, None, None) if began is None else began
    method = project.lineage(con, "method", METHOD)
    found = FilesTried(*con.execute(_COUNTED, (method, until)).fetchone())
    return found if held is None else found._replace(files=held), origin


def tries_told(log: HostLog, file: str) -> int:
    """The most versions the maker of these bytes was ever said to have tried (`TOLD`)."""
    return int(log.read(f"SELECT {TOLD.format(file='?')}", (file,))[0][0])


def tell_tries_in(
    log: HostLog,
    con: sqlite3.Connection,
    workspace: str,
    file: str,
    tried: int | None,
    *,
    source: Literal["claim", "returns", "backup"],
    actor: tuple[str, str],
) -> None:
    """Keep how many versions the maker of a file is said to have tried, where that is more than
    was said of these bytes before: fewer said later takes nothing away. It is written in `log`'s
    open unit `con`, with what the request that says it writes: one that is refused tells none."""
    standing = con.execute(f"SELECT {TOLD.format(file='?')}", (file,)).fetchone()[0]
    if tried is None or tried <= standing:
        return
    text = "The maker of a strategy file is said to have tried so many versions of it."
    spec = {"work": False, "subject": "strategy_file", "required": ["tried", "source"]}
    define_in(
        log, con, "event_type", TRIES_TOLD, text, spec | {"text": "none"}, workspace=workspace
    )
    attrs = {"tried": tried, "source": source}
    log.record(TRIES_TOLD, ("strategy_file", file), attrs, workspace=workspace, actor=actor)


def said_in_scripts(log: HostLog, trial: str) -> int | None:
    """How many versions a try's agent said its scripts compared; None where nobody was asked."""
    found = log.read(f"SELECT {SAID_IN_SCRIPTS} FROM trial t WHERE t.trial_id = ?", (trial,))
    return None if not found or found[0][0] is None else int(found[0][0])


def on_the_same_list(entry: FileEntry, trial: str, spec: Mapping[str, Any]) -> bool:
    """Whether `trial`, whose own entry says `spec` of its list, is of the names `entry` is of.
    The workspace's own list is, by its name. A list the file names is where both say the same,
    as two askers at once do, or where the asker worked out the try's own again and it still
    comes to the same."""
    asked = entry.window.get("spec")
    return not asked or trial == entry.same_list or dict(asked) == dict(spec)


def still_stands(state: str, judged_to: str, asked_to: str) -> bool:
    """Whether a try in `state`, over a span ending on `judged_to`, answers for one ending on
    `asked_to`: an open one always goes on, a judged one until the span is a month further."""
    return state in {"registered", "running"} or not moved_on_a_month(
        date.fromisoformat(judged_to), date.fromisoformat(asked_to)
    )


def moved_on_a_month(judged: date, asked: date) -> bool:
    """Whether a span that ends on `asked` ends a calendar month or more after `judged`: the
    same day of the next month, or that month's last day when it has no such day."""
    year, month = judged.year + judged.month // 12, judged.month % 12 + 1
    return asked >= date(year, month, min(judged.day, monthrange(year, month)[1]))


def _entered(con: sqlite3.Connection, trial: str) -> Entered | None:
    """A file's try as it was entered; None for anything else."""
    method = project.lineage(con, "method", METHOD)
    found = con.execute(_ENTERED, (trial, method)).fetchone()
    if found is None:
        return None
    workspace, state, params, *binding = map(str, found)
    selection, recipe, universe, first, last, spec, said = binding
    claim = Claim(**json.loads(said)) if said != "{}" else None
    of = (selection, recipe, universe, first, last, json.loads(spec), claim)
    return Entered(workspace, state, json.loads(params), *of)


def _sentence(field: str, text: str, longest: int) -> None:
    whole = text.encode(errors="ignore").decode() == text  # half a surrogate pair is no text
    if not whole or not text.strip() or len(text) > longest or len(text.splitlines()) > 1:
        raise _invalid(field, f"one line of 1 to {longest} characters")


def _invalid(field: str, form: str) -> DataError:
    return DataError(f"{field}: {form}", code="data_layer.file_entry_invalid")


def _not_open(trial: str) -> DataError:
    return DataError(
        f"{trial} is no open entry of this strategy file, judge and costs in this workspace",
        code="data_layer.file_try_not_open",
    )
