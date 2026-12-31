"""What AlphaLattice is made of, for the Workbench's Plugins page: its tools, strategies, factors,
models, sources, agent apps and knowledge, each named by the one that owns it, with whether it is in
use, how often its commands ran in the last 30 days, and what it may read, write or reach."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.capabilities.knowledge.known import KINDS, known_entries
from alphalattice.capabilities.knowledge.methods import method_told
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.strategy_board import standing_strategies
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.feature_engine.catalog.papers import factor_formulas
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.labels import label_table
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.native_bridge import (
    NativeBridgeError,
    session_project,
)
from alphalattice.interface.local_application.native_setup import (
    Older,
    older_texts,
    program_version,
)
from alphalattice.interface.local_application.strategy_page import (
    strategy_name,
    strategy_page,
    worded,
)
from alphalattice.interface.local_application.tool_shelf import method_uses, shelf_tools
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import AGENT_HOSTS, UNNAMED, project_declared
from alphalattice.protocols.plugin_contract.source_reference import declarations
from alphalattice.protocols.plugin_contract.tool_declaration import NOTHING_WORKED_OUT

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.plugins.registry import PluginListing
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.person_report import Language
    from alphalattice.interface.local_application.strategy_page import Strategy
    from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
        FrozenStrategyPackage,
    )

DAYS: Final = 30
"""How far back a tool's uses are counted."""
_WORD: Final = "workbench.page.plugins_"
type Kind = Literal["tool", "strategy", "factor", "model", "source", "app", "known"]
_MARKS: Final[Mapping[Kind, str]] = {
    "strategy": "strategy",
    "factor": "factor",
    "model": "model",
    "app": "app",
    "known": "known",
}
"""The glyph every part of a kind has; a tool and a source have their own."""
_MAY: Final[Mapping[str, Mapping[str, Sequence[str]]]] = {
    "strategy": {"reads": ("PRICES",), "writes": ("RESULTS",)},
    "own_model": {"reads": ("PRICES",), "writes": ("RESULTS",), "reaches": ("OPEN",)},
    "factor": {"reads": ("PRICES",)},
    "model": {"reads": ("PRICES",), "writes": ("RESULTS",)},
    "prices": {"writes": ("PRICES",), "reaches": ("YAHOO_FINANCE",)},
    "filings": {"writes": ("FILINGS",), "reaches": ("SEC_EDGAR",)},
    "own_source": {"writes": ("TABLES",)},
    "capability": {},
}
"""What the parts that are no tool may touch. A strategy file runs apart under `strategy_guard`,
with no network and no other file; our own factors and models read the prices kept here. A model
written for the workspace runs in the Host, where nothing holds it back (`OPEN`). What a capability
touches, its own manifest says (`_declared`)."""
_WRITES: Final[Mapping[str, Sequence[str]]] = {
    "READ_ONLY": (),
    "STAGING_WRITE": ("RESULTS",),
    "LEDGER_COMMIT": ("STORED",),
}
"""What a capability's effect mode lets it write."""
_ANSWERED: Final[Mapping[str, str]] = {"UNANSWERED": "unanswered", "DECLINED": "declined"}
"""How a data source stands that the person has not said yes to; one confirmed stands as our own
sources do, by the network."""
ON_THE_PAGE: Final = ("name", "gives", "how", "assumes", "needs", "fails", "ours", "sources")
"""What of a method's record its page tells as it stands."""
_BETWEEN: Final[Mapping[Language, str]] = {"en": " ", "zh": ""}
"""What stands between two sentences."""


def read_workbench_plugins(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """The Plugins page's one read, in the language the query names.

    Args:
        operations: The Host's operations: its strategies, its factors and models, its workspace.
        query: The request's query, which names the language of the words.

    Returns:
        Each of the `kinds` with its `parts`: a part's name and what it does in one sentence,
        whether it is `on` where it can be off, the operation that turns it over (`switch`), its
        `uses` over the last `days` where its commands are counted, what a person may ask of it,
        and what it may read, write and reach. A tool names the methods its answer rests on, and
        `methods` tells each of them once, by its record. `lost` holds a refusal for each strategy
        and each formula whose record cannot be read, and for each plugin the workspace enables
        that this Host cannot run.
    """
    if set(query) - {"language"}:
        raise LocalWebError("workbench.query_field_unknown")
    language = _optional(query, "language")
    if language not in {None, "en", "zh"}:
        raise LocalWebError("local_web.query_parameter_invalid:language")
    said: Language = "zh" if language == "zh" else "en"
    plugins = operations.plugins
    listed = () if plugins is None else plugins.listing()  # one read, for two kinds
    lost: list[dict[str, Any]] = [
        refused(one.code) | {"capability": one.name}
        for one in (() if plugins is None else plugins.refusals)
    ]
    kinds: dict[Kind, Iterable[dict[str, Any]]] = {
        "tool": _tools(said),
        "strategy": _strategies(operations, said, lost),
        "factor": _factors(operations, listed, said, lost),
        "model": _models(operations, said),
        "source": _sources(operations, listed, said),
        "app": _apps(operations, said),
        "known": _known(said),
    }
    return {
        "status": "PLUGINS",
        "days": DAYS,
        "kinds": [
            {
                "kind": kind,
                "parts": [({"glyph": _MARKS[kind]} if kind in _MARKS else {}) | one for one in all],
            }
            for kind, all in kinds.items()
        ],
        "methods": {name: _method(name, said) for name in method_uses()},
        "lost": lost,
    }


def _method(name: str, language: Language) -> dict[str, Any]:
    """A method's record as the page opens it. Its formula, the objects of a library and an
    example's lines are its documents' to show: the page tells an example in words."""
    told = method_told(name, language)
    example = told.get("example")
    return {
        **{part: told[part] for part in ON_THE_PAGE if part in told},
        "parts": [part["name"] for part in told["parts"]],
        "example": example and f"{example['given']}{_BETWEEN[language]}{example['means']}",
    }


def _word(key: str, language: Language, **slots: object) -> str:
    return worded(f"{_WORD}{key}", language).format(**slots)


def _of(sort: str, language: Language, name: str, *asks: str) -> dict[str, Any]:
    """What a part of this sort may touch, and what a person may ask of the one of this name."""
    return {
        "asks": [_naming(worded(f"{_WORD}ask_{one}", language), name) for one in asks],
        **{thing: list(all) for thing, all in _MAY[sort].items()},
    }


def _naming(words: str, name: str) -> str:
    """The words with the name in its place; a Latin one stands apart from the Chinese around it."""
    before, _, after = words.partition("{name}")
    if before == words:
        return words
    ends = [one.isascii() and one.isalnum() for one in (name[0], name[-1])]
    left = " " if ends[0] and before[-1:].isalpha() and not before[-1:].isascii() else ""
    right = " " if ends[1] and after[:1].isalpha() and not after[:1].isascii() else ""
    return f"{before}{left}{name}{right}{after}"


def calls(log: HostLog, workspace: str, since: datetime) -> Counter[str]:
    """How often each command was called since then, each call once, by its end."""
    rows = log.read(
        # The workspace is asked of the rows: its own index holds every event of its life.
        "SELECT json_extract(attrs, '$.command'), count(*) FROM event"
        " WHERE type = ? AND phase <> 'started' AND occurred_us >= ? AND +workspace_id = ?"
        " GROUP BY 1",
        (telemetry.SPAN_CLI_CALL, int(since.timestamp() * 1_000_000), workspace),
    )
    return Counter({command: times for command, times in rows if command})


def _tools(language: Language) -> Iterator[dict[str, Any]]:
    used = None
    if (opened := opened_log()) is not None:
        log, workspace = opened
        used = calls(log, workspace, utc_now() - timedelta(days=DAYS))
    for one in shelf_tools():
        shelf = one.shelf
        yield {
            "id": one.id,
            "name": getattr(one.name, language),
            "says": getattr(shelf.does, language),
            "unfit": getattr(shelf.unfit, language),
            "glyph": shelf.glyph,
            **({"picture": shelf.picture} if shelf.picture else {}),
            "uses": None if used is None else sum(used[command] for command in one.commands),
            "asks": list(one.says[language]),
            "takes": list(one.takes),
            "methods": [
                {"id": by.id, **({"when": getattr(by.when, language)} if by.when else {})}
                for by in (() if shelf.methods == NOTHING_WORKED_OUT else shelf.methods)
            ],
            "reads": list(shelf.reads),
            "writes": list(shelf.writes),
            "reaches": list(shelf.reaches),
        }


def _strategies(
    operations: _PortfolioOperationsCore, language: Language, lost: list[dict[str, Any]]
) -> Iterator[dict[str, Any]]:
    """Those the workspace holds, as the Strategies page has them, then those this Host has
    installed and no book was saved of. One with a book is started and stopped here."""
    held, unread = standing_strategies(operations)
    lost += unread
    for one, card in zip(held, strategy_page(held, language)["strategies"], strict=True):
        on = one.state == "in_use"
        judged = card["judged"]
        asks = ("lately", "beats", "stop") if on else ("test", "start")
        yield {
            "id": one.key,
            "name": card["name"],
            "says": card["said"],
            "state": one.state,
            "on": on,
            "judged": judged.get("word") or judged["kind"],
            "at": judged["to"],
            **({"package": one.package} if _turns(operations, one, lost) else {}),
            **_of("strategy", language, card["name"], *asks),
        }
    installed, shown = _installed(operations), {one.package for one in held}
    for label in label_table().labels:
        if label.kind == "strategy" and label.id in installed and label.id not in shown:
            name = strategy_name(label.id, language)
            yield {
                "id": label.id,
                "name": name,
                "says": worded(f"workbench.page.strategy_says_{label.id.lower()}", language),
                "state": "available",
                "on": False,
                **_of("strategy", language, name, "test", "start"),
            }


def _turns(operations: _PortfolioOperationsCore, one: Strategy, lost: list[dict[str, Any]]) -> bool:
    """Whether the Host turns this strategy over now: it stops one that runs, and starts the newest
    book of another. It offers no start of a book it would refuse, and none in the place of another
    strategy that runs; a record that cannot be read is named beside the rest. A strategy file is
    started and stopped in the chat."""
    if operations.activations is None or not one.package or one.named or one.state == "stopping":
        return False
    if one.state == "in_use":
        return True
    try:
        return operations.activations.starts(one.package)
    except (ValueError, LookupError, OSError, DataError) as error:
        code = public_failure(error, "strategy_activation.book_refused")
        lost.append(refused(code) | {"task_id": one.key})
        return False


def _installed(operations: _PortfolioOperationsCore) -> Mapping[str, FrozenStrategyPackage]:
    """The strategies this Host can run, which depends on what the workspace holds."""
    return {} if operations.activations is None else operations.activations.packages()


def _factors(
    operations: _PortfolioOperationsCore,
    listed: Sequence[PluginListing],
    language: Language,
    lost: list[dict[str, Any]],
) -> Iterator[dict[str, Any]]:
    """The factors a day is worked out for, then this workspace's own: a formula, which a person
    turns on and off, and a factor written as a plugin."""
    from alphalattice.control.product_host.research_authoring import (  # lazy: numpy
        feature_extensions,
    )

    workspace, words = operations.workspace_session.workspace, catalog_words()

    def rest(name: str, sort: str = "factor") -> dict[str, Any]:
        return {"name": name, **_of(sort, language, name, "tells", "picks")}

    formulas_of = factor_formulas()
    for factor in workspace_feature_catalog(workspace).factor_ids:
        if f"workbench.page.factor_name_{factor}" in words:
            yield {
                "id": factor,
                "says": worded(f"workbench.page.factor_says_{factor}", language),
                "family": formulas_of[factor]["family"],
                "state": "built_in",
                **rest(worded(f"workbench.page.factor_name_{factor}", language)),
            }
    formulas, unread = feature_extensions.FeatureExtensions(
        workspace,
        operations.dispatcher.clock,
        trials=operations.trials,
        goals=operations.goals.store,
    ).standing()
    lost += unread
    for row in formulas:
        yield {
            "id": row["factor_id"],
            "says": _word("own_formula", language, formula=row["formula"]),
            "own": True,
            **_switched(row["state"] == "ACTIVE", row["next_requests"]),
            **rest(row["factor_id"]),
        }
    for entry in listed:
        if entry.source is not None:
            continue
        key = f"{_WORD}part_{entry.capability}"
        family = formulas_of.get(entry.capability.removeprefix("factor."), {}).get("family")
        yield {
            "id": entry.capability,
            "says": worded(f"{key}_says", language)
            if key in words
            else _word("own_plugin", language),
            "own": entry.workspace,
            "state": "own" if entry.workspace else "built_in",
            "capability": True,
            **({"family": family} if family else {}),
            **rest(worded(key, language) if key in words else entry.capability, "capability"),
            **_declared(entry),
        }


def _declared(entry: PluginListing) -> dict[str, Any]:
    """What a capability may touch, as its manifest declares it: what a person enters in its form,
    the kept data it is handed, what its effect mode lets it write, and the network."""
    return {
        "reads": ["ENTERED", *(["STORED"] if entry.inputs else [])],
        "writes": list(_WRITES[entry.effect_mode.value]),
        "reaches": ["NETWORK"] if entry.network else [],
    }


def _switched(on: bool, requests: Mapping[str, Any]) -> dict[str, Any]:
    """Whether a part is in use, and the request that turns it over where the Host offers one."""
    offered = requests.get("deactivate" if on else "activate")
    return {
        "state": "in_use" if on else "available",
        "on": on,
        **({"switch": offered} if offered else {}),
    }


def _models(operations: _PortfolioOperationsCore, language: Language) -> Iterator[dict[str, Any]]:
    """The models that the strategies this Host can run are made of, then the methods a research
    may train one with, then those written for this workspace."""
    from alphalattice.capabilities.alpha_modeling import catalog  # lazy: the models' libraries
    from alphalattice.control.product_host.research_authoring import (  # lazy: as above
        model_extensions,
    )
    from alphalattice.investment.alpha_research.scores.heterogeneous_product import (  # lazy: numpy
        INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
    )

    packages = _installed(operations).values()
    parts = {part.component_id for package in packages for part in package.component_plan}
    components = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.components
    trained = {one.family_id for one in components if one.component_id in parts}
    for label in label_table().labels:
        if label.kind == "model_family" and label.id in trained:
            name = label.title_zh if language == "zh" else label.title
            yield {
                "id": label.id,
                "name": name,
                "says": worded(f"workbench.page.model_says_{label.id.lower()}", language),
                "state": "built_in",
                **_of("model", language, name, "scores", "ranks"),
            }
    for method in catalog.build_installed_alpha_model_catalog().adapter_ids:
        name = worded(f"workbench.page.method_{method}", language)
        yield {
            "id": method,
            "name": name,
            "says": worded(f"workbench.page.method_{method}_says", language),
            "state": "built_in",
            **_of("model", language, name, "trains", "versus"),
        }
    workspace = operations.workspace_session.workspace
    for row in model_extensions.ModelExtensions(workspace, operations.dispatcher.clock).standing():
        yield {
            "id": row["model_id"],
            "name": row["model_id"],
            "says": _word("own_model", language),
            "own": True,
            "trial": row["trial"],
            **_switched(row["state"] == "ACTIVE", row["next_requests"]),
            **_of("own_model", language, row["model_id"], "scores", "ranks"),
        }


def _sources(
    operations: _PortfolioOperationsCore, listed: Sequence[PluginListing], language: Language
) -> Iterator[dict[str, Any]]:
    """Where data comes from; each is asked only while the workspace may use the network. A
    person's own is told by the hosts it declares, and is in use only once its fingerprint has
    their yes."""
    workspace = operations.workspace_session.workspace
    open_now = network_access(workspace, now=operations.dispatcher.clock()).allowed
    stands = {"state": "in_use" if open_now else "offline", "on": open_now}
    declared = declarations()
    for source, provider, asks in (
        ("prices", "yahoo-finance", ("update", "paid")),
        ("filings", "sec-edgar", ("risks", "new")),
    ):
        row = declared[provider][language]
        name = row["name"]
        yield {
            "id": source,
            "name": name,
            "says": row["brings"],
            "glyph": source,
            **stands,
            **_of(source, language, name, *asks),
        }
    for entry in listed:
        if (own := entry.source) is not None:
            asked = _ANSWERED.get(str(entry.admission))
            yield {
                "id": entry.capability,
                "name": entry.capability,
                "says": _word(
                    f"own_source_{own.serves}", language, hosts=", ".join(own.reach) or own.whose
                ),
                "glyph": "prices",
                "own": True,
                "capability": True,
                **({"state": asked, "on": False} if asked else stands),
                **_of("own_source", language, entry.capability, "sample"),
                "reaches": list(own.reach),
            }


def _apps(operations: _PortfolioOperationsCore, language: Language) -> Iterator[dict[str, Any]]:
    """The agent apps this release works with, and which of them this project is set up for."""
    project = _project(operations.workspace_session.workspace)
    for host, app in AGENT_HOSTS.items():
        if host == UNNAMED:
            continue
        on = project is not None and _set_up(project, app.configuration, host)
        older = _older(project, host) if on and project is not None else None
        says, state = _word("app_says", language), "connected" if on else "apart"
        asks = [] if on else [_word("app_ask", language, app=app.title)]
        if older is not None and older.server is None:
            says, state = _word("app_older_says", language, release=older.release), "older"
            asks = [_word("app_renew_ask", language, app=app.title)]
        elif older is not None:
            slots = {"file": str(older.server), "release": older.release}
            says = _word("app_older_server_says", language, release=older.release)
            state = "older_server"
            asks = [_word("app_server_ask", language, now=program_version(), **slots)]
        yield {
            "id": host,
            "name": app.title,
            "says": says,
            "state": state,
            "on": on,
            "asks": asks,
        }


def _project(workspace: Path) -> Path | None:
    try:
        return session_project(workspace.resolve(), None)
    except NativeBridgeError as error:
        if str(error) != "native_bridge.project_declaration_missing":
            raise
        return None


def _set_up(project: Path, configuration: str, host: str) -> bool:
    try:
        return project_declared(project, configuration, host)
    except ValueError:
        return False  # a mark that is not setup's own sets nothing up


def _older(project: Path, host: str) -> Older | None:
    """What of an earlier release the project's agents still read or start, if anything."""
    try:
        return older_texts(project, host)
    except (OSError, ValueError):
        return None  # a text that cannot be read is told by setup itself


def _known(language: Language) -> Iterator[dict[str, Any]]:
    """What is known of each subject before a research begins, by its kind."""
    entries = known_entries()
    for kind in KINDS:
        held = [one for key, one in entries.items() if key.startswith(f"{kind}/")]
        yield {
            "id": kind,
            "name": _word(f"known_{kind}", language),
            "says": _word(f"known_{kind}_says", language),
            "asks": [_word(f"known_{kind}_ask_{nth}", language) for nth in (1, 2)],
            "entries": [
                {name: getattr(getattr(one, name), language) for name in ("title", "claim")}
                for one in held
            ],
        }


__all__ = ["DAYS", "calls", "read_workbench_plugins"]
