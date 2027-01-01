"""What a source of data declares, what it is asked and the rows it answers.

A source is one declaration (`DataSource`, the `source` of a `plugin.json` whose `kind` is `data`)
and one function, `fetch(ask, get)`. Each line of the declaration prevents a mistake somebody has
made with a source: adjusted prices read as raw, lots read as shares, a figure used before it was
public. The names of a key's place and of an answer's pages are dlt's.
"""

from __future__ import annotations

import ipaddress
import re
from datetime import date
from typing import Annotated, Any, Final, Literal
from zoneinfo import available_timezones

from pydantic import Field, PositiveInt, StringConstraints

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel

ASKS_LIBRARY: Final = "library:"
"""What `get` is given in place of an address by a source whose `library` asks."""
ASKS_FILE: Final = "file:"
"""What `get` is given in place of an address by a source that reads the person's own `file`."""
ASKS_DATABASE: Final = "database:"
DATABASE_FETCH: Final = "from alphalattice.protocols.plugin_contract.database_source import fetch"
KIND: Final = "data"
"""The manifest's `kind`."""
ROWS: Final = "rows.parquet"
"""The file a run's child stages its rows in."""
GET_BYTES: Final = 1 << 13
"""The most one `get`'s line to the Host holds."""

_Host = Annotated[
    str,
    StringConstraints(
        max_length=253, pattern=r"^[a-z0-9]+(-+[a-z0-9]+)*(\.[a-z0-9]+(-+[a-z0-9]+)*)+$"
    ),
]
"""An exact host. Each label begins and ends with a letter or a digit, so that no two hosts have one
`key_variable`."""
_Field = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.\[\]$-]{1,64}$")]
_Path = Annotated[str, StringConstraints(max_length=128)]
_Column = Annotated[str, StringConstraints(min_length=1, max_length=128)]
_Said = Annotated[str, StringConstraints(min_length=1, max_length=400)]
_Mime = Annotated[str, StringConstraints(pattern=r"^[a-z]+/[a-z0-9.+-]+$")]
_Name = Annotated[str, StringConstraints(min_length=1, max_length=64)]
_Package = Annotated[
    str, StringConstraints(max_length=120, pattern=r"^[a-z0-9]+([._-][a-z0-9]+)*==[0-9][a-z0-9.]*$")
]
"""A package at its one exact version."""


class Market(DomainModel):
    """Where the prices are made. The calendar gives the zone, the sessions and their closes."""

    calendar: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9/_]{2,20}$")]
    """A calendar's code in the exchange_calendars package: XNYS, XSHG, 24/7."""
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{3,8}$")]


class Key(DomainModel):
    """The person's own key: the one host it goes to, and where it stands in a request, or, for a
    `library`, which of its settings takes it. The variable that holds it is that host's
    (`key_variable`) and nothing here can name another."""

    host: _Host | None = None
    """One of `reach`; the only one where there is one."""
    name: _Field
    location: Literal["query", "header", "cookie", "library"]


class OpenBB(DomainModel):
    """What OpenBB is asked: a vendor's module of it, and which of its standard models."""

    provider: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,40}$")]
    model: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Za-z0-9]{2,60}$")]
    asks: dict[_Field, str | int | bool] = Field(default_factory=dict)
    """What this vendor is asked beside the names and the days, as whether its prices come
    adjusted."""


class Packages(DomainModel):
    """The exact packages and Python of a source's optional environment."""

    packages: Annotated[tuple[_Package, ...], Field(min_length=1, max_length=20)]
    """What its environment is made of, each at one exact version."""
    python: Annotated[str, StringConstraints(pattern=r"^3\.\d{1,2}$")] = "3.13"


class Library(Packages):
    """A library that stands and sends its own requests, in an environment of its own."""

    sends_by: Literal["python", "native"]
    """Whether what it sends goes by Python's own sockets or by native code, which its process
    cannot hold to `reach` where it ignores the proxy it is given. The same guard, gate and proxy
    hold both; `native` has the person told so before they say yes."""
    openbb: OpenBB | None = None
    """What OpenBB is asked, where that is the library; another is asked by the source's own
    `fetch`."""


class Pages(DomainModel):
    """How an answer's next page is asked for, in dlt's words. The Host counts each page."""

    type: Literal[
        "single_page",
        "offset",
        "page_number",
        "cursor",
        "json_link",
        "header_link",
        "header_cursor",
    ] = "single_page"
    data_selector: _Path = ""
    """Where the rows stand in a page, so that a short one is known as the last."""
    limit: PositiveInt = 100
    limit_param: _Field = "limit"
    offset: Annotated[int, Field(ge=0)] = 0
    offset_param: _Field = "offset"
    base_page: Annotated[int, Field(ge=0)] = 0
    page_param: _Field = "page"
    total_path: _Path | None = None
    cursor_path: _Path = "cursors.next"
    cursor_param: _Field = "cursor"
    next_url_path: _Path = "next"
    links_next_key: _Field = "next"
    cursor_key: _Field = "next"


class Terms(DomainModel):
    """The provider's own terms."""

    page: Annotated[str, StringConstraints(pattern=r"^https://", max_length=300)]
    may_keep: bool
    """Whether what is read may be kept: it binds what AlphaLattice switches on for everyone. A
    person's own source is kept like any other, by the contract between them and its owner."""


class Database(DomainModel):
    """One owned database, read by one statement."""

    engine: Literal["sqlite", "postgres", "mysql"]
    file: Annotated[str, StringConstraints(min_length=1, max_length=1024)] | None = None
    host: Annotated[str, StringConstraints(min_length=1, max_length=253)] | None = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    database: (
        Annotated[str, StringConstraints(pattern=r"^[^\x00-\x1f\x7f]+$", max_length=128)] | None
    ) = None
    encrypted: bool | None = None
    select: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16384)]
    whole: bool = False

    def model_post_init(self, _: object) -> None:
        """Admit exactly one endpoint or one local file."""
        if self.engine == "sqlite":
            if self.file is None or any(
                one is not None for one in (self.host, self.port, self.database, self.encrypted)
            ):
                raise ValueError("sqlite declares only a file")
            return
        if self.file is not None or self.host is None or self.port is None or self.database is None:
            raise ValueError("postgres and mysql declare one host, port and database")
        if "%" in self.host:
            raise ValueError("database host is localhost, an IP address, or a DNS name")
        try:
            ipaddress.ip_address(self.host)
        except ValueError:
            if self.host != "localhost" and not re.fullmatch(
                r"[A-Za-z0-9]+(?:-+[A-Za-z0-9]+)*(?:\.[A-Za-z0-9]+(?:-+[A-Za-z0-9]+)*)+",
                self.host,
            ):
                raise ValueError(
                    "database host is localhost, an IP address, or a DNS name"
                ) from None

    @property
    def local(self) -> bool:
        """Whether a network endpoint is explicitly on loopback."""
        if self.host == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.host or "").is_loopback
        except ValueError:
            return False

    @property
    def tls(self) -> bool:
        """Whether to require encryption and verify the server certificate."""
        return not self.local if self.encrypted is None else self.encrypted

    @property
    def endpoint(self) -> str:
        """The file or the network endpoint as named in an approval."""
        if self.file is not None:
            return self.file
        host = f"[{self.host}]" if ":" in (self.host or "") else self.host
        return f"{host}:{self.port}/{self.database}"


class Limits(DomainModel):
    """The most one run may ask, read and take. The Host counts all three."""

    requests: Annotated[int, Field(ge=1, le=2000)] = 100
    bytes: Annotated[int, Field(ge=1024, le=256 << 20)] = 16 << 20
    """Of every answer together, after decompression."""
    seconds: Annotated[int, Field(ge=1, le=540)] = 120
    rows: Annotated[int, Field(ge=1, le=100_000)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """A database's result rows, at most 100,000."""


class DataSource(DomainModel):
    """What a source serves and how it may be asked."""

    serves: Literal["prices", "series"]
    names: _Said
    """How one of our names is spelled there."""
    public_on: Literal["close", "field"] | Annotated[int, Field(ge=0, le=400)]
    """When a value was public: at its day's close, so many days after its day, or, for a series
    alone, on the row's own `public` day."""
    may_change: Literal["never", "versions"]
    """Whether a value already given may be given otherwise later."""
    columns: dict[_Name, _Column | None] = Field(default_factory=dict)
    """Which of its columns is which of ours, ours first: `{"close": "Adj Close"}`. One left out
    goes by our own name, and `volume` may be null where it has none."""
    file: Annotated[str, StringConstraints(max_length=1024)] | None = None
    """The person's own CSV, by its whole path, in place of an address."""
    database: Database | None = Field(default=None, exclude_if=lambda value: value is None)
    reach: Annotated[tuple[_Host, ...], Field(max_length=8)] = ()
    """The exact hosts it is asked at, over HTTPS."""
    pace: Annotated[float, Field(ge=0.01, le=50)] = 1
    """The most requests a second. A host is held to the slowest of the sources that ask it."""
    terms: Terms | None = None
    answers: _Mime = "application/json"
    """The type of every answer; another is no answer."""
    absent: tuple[Annotated[int, Field(ge=400, le=499)], ...] = (404,)
    """Statuses that say it does not hold what was asked; `get` answers None. Never one that a wrong
    key or too many requests also give."""
    no_value: tuple[Annotated[str, StringConstraints(max_length=16)], ...] = ()
    """What it writes where a value is missing."""
    key: Key | None = None
    library: Library | None = None
    """What asks in place of `get` and an address, where a library already does."""
    pages: Pages = Pages()
    limits: Limits = Limits()
    market: Market | None = None
    prices_are: Literal["raw", "split_adjusted", "adjusted"] | None = None
    """`adjusted` is for splits and dividends both."""
    volume_is: Literal["shares", "lots", "coins", "money"] | None = None
    actions: Literal["with", "apart", "none"] | None = None
    """Whether splits and dividends come with the prices, are asked apart, or do not come."""
    unit: Annotated[str, StringConstraints(pattern=r"^[a-z_]{2,32}$")] | None = None
    """What a series counts, where no column of it says so."""
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3,8}$")] | None = None
    """The currency of a series of money, where no column of it says so."""
    zone: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_+/-]{1,64}$")] | None = None
    """The IANA zone a series' public days and times are in. Prices take their market's."""

    def model_post_init(self, _: object) -> None:
        """Refuse a declaration that leaves out or adds what its kind of rows says."""
        prices = {name: getattr(self, name) for name in _PRICES_SAY}
        if self.serves == "prices" and (missing := [n for n, v in prices.items() if v is None]):
            raise ValueError(f"prices also declare {', '.join(missing)}")
        if self.serves != "prices" and (extra := [n for n, v in prices.items() if v is not None]):
            raise ValueError(f"only prices declare {', '.join(extra)}")
        if self.serves == "prices" and (self.unit or self.currency or self.zone):
            raise ValueError("only a series declares unit, currency or zone")
        if self.zone is not None and not _is_zone(self.zone):
            raise ValueError(f"zone is an IANA time zone, not {self.zone}")
        self._check_where_it_asks()
        known = self.row() | {name: "" for part in self.parts() for name in self.row(part)}
        if other := sorted(self.columns.keys() - known.keys()):
            raise ValueError(f"columns names ours first, {', '.join(known)}, not {other[0]}")
        if none := [name for name, its in self.columns.items() if its is None and name != "volume"]:
            raise ValueError(f"every row has its {none[0]}: only volume may be null in columns")
        if self.serves == "prices" and self.public_on == "field":
            raise ValueError(
                "prices are public at their close, or a number of days after their day"
            )
        if never := sorted(_NO_ABSENCE.intersection(self.absent)):
            raise ValueError(f"absent may not hold {never}: a wrong key or a rate limit gives them")
        if self.key is not None and self.key_host not in self.reach:
            raise ValueError(f"key.host names one of reach: {', '.join(self.reach)}")
        by_library = self.key is not None and self.key.location == "library"
        if self.key is not None and by_library != (self.library is not None):
            raise ValueError("a library's key has location library, and only a library's")
        if by_library and len(self.reach) > 1:  # its gate cannot see which host is sent the key
            raise ValueError("a library that is given a key reaches that key's one host alone")
        if self.library is not None and self.pages.type != "single_page":
            raise ValueError("a library asks for its own pages")
        if self.library is not None and self.answers != "application/json":
            raise ValueError("a library's answer is application/json")
        if self.key is not None and self.pages.type != "single_page":
            asked = {self.pages.limit_param, self.pages.offset_param, self.pages.page_param}
            if self.key.location == "query" and self.key.name in {*asked, self.pages.cursor_param}:
                raise ValueError("the key and a page have the same name")

    def _check_where_it_asks(self) -> None:
        """Hold a source to addresses and their owner's terms, or to one file and no address."""
        if self.database is not None:
            if (
                self.file is not None
                or self.reach
                or self.key
                or self.library
                or self.pages.type != "single_page"
                or self.answers != "application/json"
                or self.actions == "apart"
            ):
                raise ValueError(
                    "a database supplies one JSON row set without file, reach, key, library, "
                    "pages or separate actions"
                )
            return
        if self.limits.rows is not None:
            raise ValueError("only a database declares limits.rows")
        if self.file is None:
            if not self.reach or self.terms is None:
                raise ValueError("a source that asks an address declares reach and terms")
            return
        if self.reach or self.key or self.library or self.pages.type != "single_page":
            raise ValueError("a file is read here: it has no reach, key, library or pages")
        if self.answers != "text/csv":
            raise ValueError("a file's answers are text/csv")

    @property
    def asks_network(self) -> bool:
        """Whether a run of this source leaves the machine's files."""
        return self.file is None if self.database is None else self.database.host is not None

    @property
    def whose(self) -> str:
        """Whose the rows are, as a person knows it: a file's name, a library's or a host's."""
        if self.database is not None:
            return self.database.database or re.split(r"[\\/]", self.database.file or "")[-1]
        if self.file is not None:
            return re.split(r"[\\/]", self.file)[-1]
        if self.library is None:
            return self.reach[0]
        openbb = self.library.openbb
        package = self.library.packages[0].partition("==")[0]
        return package if openbb is None else f"{openbb.provider} (OpenBB)"

    @property
    def key_host(self) -> str | None:
        """The one host the key goes to; None where there is no key, or none is named of many."""
        if self.key is None or (self.key.host is None and len(self.reach) > 1):
            return None
        return self.key.host or self.reach[0]

    @property
    def looking_only(self) -> bool:
        """Whether its prices are for looking at alone: with no splits told, one reads as a fall."""
        return self.serves == "prices" and self.actions == "none"

    def parts(self) -> tuple[str, ...]:
        """What `fetch` is asked for, one call each."""
        return ("prices", "actions") if self.actions == "apart" else (self.serves,)

    def row(self, part: str | None = None) -> dict[str, str]:
        """The columns every row of a part has and what each holds: a name, a day, a moment or a
        number; with no part, the words a row may say of itself beside them."""
        if part is None:
            return {"currency": "word", _OF_ITS_OWN[self.serves]: "word"}
        if part == "actions":
            return dict(_ACTIONS)
        if self.serves == "prices":
            return {
                **_PRICES,
                **({k: _ACTIONS[k] for k in _ACTED} if self.actions == "with" else {}),
            }
        return {**_SERIES, **({"public": "moment"} if self.public_on == "field" else {})}


def _is_zone(name: str) -> bool:
    """Whether a name is one of the IANA time zones this machine knows."""
    return name in available_timezones()


def key_variable(host: str) -> str:
    """The variable a person sets to their key for `host`, and by that says where it may go: a dot
    is one underscore and a hyphen two, so `api.tiingo.com` is ALPHALATTICE_KEY_API_TIINGO_COM."""
    if ":" in host:
        address = ipaddress.IPv6Address(host)
        return "ALPHALATTICE_KEY_IPV6___" + address.packed.hex().upper()
    return "ALPHALATTICE_KEY_" + host.upper().replace("-", "__").replace(".", "_")


_NO_ABSENCE: Final = frozenset({401, 403, 407, 429})
_PRICES_SAY: Final = ("market", "prices_are", "volume_is", "actions")
_ACTED: Final = ("split", "dividend")
_OF_ITS_OWN: Final = {"prices": "bar", "series": "unit"}
"""What a row may say beside its currency: how long its bar is (`1d`), or what its value counts."""
_PRICES: Final = {
    "name": "name",
    "day": "day",
    **dict.fromkeys(("open", "high", "low", "close", "volume"), "number"),
}
_ACTIONS: Final = {"name": "name", "day": "day", "split": "number", "dividend": "number"}
"""`split` is the new shares one old share became; `dividend` is a share's, in the currency."""
_SERIES: Final = {"name": "name", "day": "day", "value": "number"}


class Ask(DomainModel):
    """One question to a source."""

    names: Annotated[tuple[_Name, ...], Field(min_length=1, max_length=500)]
    """Our names, each once; the source's own spelling of them is its author's to make."""
    first_day: date
    last_day: date
    part: Literal["prices", "actions", "series"] | None = None
    """Which rows are wanted; the Host sets it."""

    def model_post_init(self, _: object) -> None:
        """Refuse days out of order and a name asked twice."""
        if self.last_day < self.first_day:
            raise ValueError("last_day is before first_day")
        if len(set(self.names)) != len(self.names):
            raise ValueError("a name is asked twice")


INPUT_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["names", "first_day", "last_day"],
    "properties": {
        "names": {
            "type": "array",
            "items": {"type": "string", "minLength": 1, "maxLength": 64},
            "minItems": 1,
            "maxItems": 500,
            "uniqueItems": True,
        },
        "first_day": {"type": "string", "format": "date"},
        "last_day": {"type": "string", "format": "date"},
    },
}
"""What a run of a source is asked; the author never writes it."""
OUTPUT_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["file", "rows"],
    "properties": {"file": {"const": ROWS}, "rows": {"type": "integer", "minimum": 0}},
}
"""What its child answers: the staged file and how many rows it holds."""

_STEP: Final = re.compile(r"[^.\[\]$]+")


def at_path(body: object, path: str) -> object:
    """What stands at `path` in a page: names and positions joined by dots, `items.0.id`; "" is the
    page itself, and None is a path that leads nowhere."""
    for step in _STEP.findall(path):
        if isinstance(body, list) and step.isdigit():
            body = body[int(step)] if int(step) < len(body) else None
        else:
            body = body.get(step) if isinstance(body, dict) else None
    return body
