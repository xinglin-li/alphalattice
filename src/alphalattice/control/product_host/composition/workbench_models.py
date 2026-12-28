"""The models a workspace has trained, for the Workbench's Models page: whether each still ranks the
returns that follow, month by month, which running strategy it serves, what it learned from at each
training and what its newest leans on, and the companies it rates highest."""

from __future__ import annotations

import math
import os
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple, cast
from uuid import UUID

import numpy as np

from alphalattice.capabilities.alpha_modeling.contracts import AlphaEstimatorContent
from alphalattice.capabilities.domain_contracts.waits import CEILING
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    listed_companies,
)
from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.portfolio_result_context import (
    installed_authority,
)
from alphalattice.control.product_host.composition.strategy_calibration import RESULT_CATEGORY
from alphalattice.control.product_host.composition.strategy_scorecards import kept_line
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.model_file import MODEL
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_file_results import JudgedTry, judged
from alphalattice.foundation.data_layer.history_file_tries import counted
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.strategy_page import model_name, strategy_name
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.alpha_research.evaluation import metrics as _metrics
from alphalattice.investment.alpha_research.evaluation import record as _record_rules
from alphalattice.investment.alpha_research.evaluation.metrics import HELD_NAMES
from alphalattice.investment.alpha_research.evaluation.record import (
    ScoredSessions,
    first_names,
    model_record,
    model_standing,
    months_after,
    sessions_missing,
)
from alphalattice.investment.alpha_research.experiments.authoring import ALPHA_EXPERIMENT_KIND
from alphalattice.investment.alpha_research.experiments.development_artifacts import (
    AlphaDevelopmentArtifactStore,
)
from alphalattice.investment.alpha_research.publication.artifacts import AlphaCurrentArtifactStore
from alphalattice.investment.alpha_research.scores.model_renewal import (
    AlphaPreparedRefit,
    AlphaRenewedChild,
    AlphaTrainingObservations,
    read_lifecycle_admission,
)
from alphalattice.investment.portfolio_strategy_lab.application.calibration import (
    PreparedPortfolioComponentInput,
    load_observations,
)
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import LANES
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioResearchArtifactStore,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.model_scorecard import read_model
from alphalattice.kernel.execution import execution_port
from alphalattice.kernel.identity import blake3_from_filename

if TYPE_CHECKING:
    import numpy.typing as npt

    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.composition.research_experiments import (
        ResearchExperimentApplication,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceManifest,
    )
    from alphalattice.interface.local_application.person_report import Language
    from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
        LifecyclePortfolioAuthority,
    )

_MEASURED: Final = {
    "ic": "ic_mean",
    "ic_t": "ic_t",
    "excess": "held_excess",
    "excess_t": "held_excess_t",
}
"""A figure of the page, and the measure a study's own run recorded it as."""
_CHILDREN: Final = "lifecycle-model-children"
"""Where a store keeps each fit of a model."""
_LAST_UPDATES: Final = 3
"""How many of a strategy's last updates are looked through for its newest day and the one before:
a copied workspace may keep them out of order."""
_DERIVED: Final = "ALPHA_DEVELOPMENT_CANDIDATE"
"""The columns a model's own preparation makes: `group::name`, where another is
`view::factor::when`."""
_VIEWED: Final = 3
_UNTOLD: Final = {"holds": "untold"}
"""Where a trained model stands whose ranking holds: it was read on the past days of today's list,
and there nobody can tell whether it does."""
type _Stores = Sequence[tuple[AlphaDevelopmentArtifactStore, str | None, Sequence[str]]]
"""Where a model's trainings are kept, whose they are there (None for a store of its own) and the
name of each."""


def read_workbench_models(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """The Models page's one read of what was trained here, those in use first.

    Args:
        operations: The Host's operations: its studies, its workspace and what runs forward.
        query: The request's query, which names the language of the names.

    Returns:
        Each trained model, and the newest judged version of each one written as a file: its study
        or its try, what it is, the days it was scored on, the running strategies it serves, its
        figures and where it stands by them. One in use is read from the strategy's own record,
        month by month and to its last settled day; one from a file from its scorecard; another has
        what its study measured, each figure None where it recorded none. One read on too few days
        for a word says how many more it needs (`sessions_missing`). `trainings`, the newest
        first, are a trained one's months with what each learned from and how the months after it
        came out; `rule` how often it is trained again and how its last trainings are weighed;
        `candidates` what a study over folds compared, each with its folds; `leans` the factors
        its newest training leaned on, each with its share, the largest first; and `first` the ten
        companies one in use rates highest on its last day. A trained model's figures never
        change, so they are worked out once and kept on disk, and again when one is trained or put
        to work, or a strategy's update adds a day.

        One bad record never takes the page: a model whose records cannot be read says why
        (`unread`), and a study or a file's scorecard that cannot be read at all is
        named beside the rest (`lost`).
    """
    if set(query) - {"language"}:
        raise LocalWebError("workbench.query_field_unknown")
    asked = _optional(query, "language")
    if asked not in {None, "en", "zh"}:
        raise LocalWebError("local_web.query_parameter_invalid:language")
    language: Language = "zh" if asked == "zh" else "en"
    registry = operations.workspace_session.task_control_registry
    listing = operations.experiments.listing()
    every = cast("list[dict[str, Any]]", listing["experiments"])
    ended = (ALPHA_EXPERIMENT_KIND, TaskLifecycle.SUCCEEDED)
    rows = {str(row["task_id"]): row for row in every if (row["kind"], row["lifecycle"]) == ended}
    used = {task: use for task, use in _used(operations).items() if task in rows}
    # the log's own process answers this one, a second at first, while the rest is read here
    aside = execution_port().held_threads("study-measures", workers=1)
    unused = tuple(task for task in rows if task not in used)
    measures = aside.submit(_measured, operations, unused)
    read = {task: _read(operations, task, used.get(task)) for task in rows}
    companies = _companies(operations, language) if any(o["updates"] for o in read.values()) else {}
    measured = measures.result(timeout=CEILING)
    models = []
    for task, row in rows.items():
        use, own = used.get(task), read[task]
        told = own["record"] or _told({} if own["unread"] else measured.get(task, {}))
        stands = {"standing": _UNTOLD.get(told["standing"], told["standing"])}
        models.append(
            {
                "task_id": task,
                "name": model_name(str(row.get("component_recipe_id")), language),
                "method": row.get("model_adapter_id"),
                "features": len(row.get("factor_ids") or ()),
                "made": registry.task(UUID(task)).admitted_at.isoformat(),
                "start": row["sessions"]["start"],
                "end": row["sessions"]["end"],
                "serves": [strategy_name(one, language) for one in use.serves] if use else [],
                "record": own["record"] and own["record"] | stands,
                "first": _first(own["updates"], companies) if own["updates"] else None,
                **stands,
                **{name: told[name] for name in (*_MEASURED, "sessions_missing")},
                "leans": own["leans"],
                "trainings": own["trainings"],
                "rule": own["rule"],
                "candidates": own["candidates"],
                "unread": own["unread"],
            }
        )
    own_files, damaged = _judged(operations.workspace_session.workspace)
    models += own_files
    models.sort(key=lambda m: (bool(m["serves"]), m["made"]), reverse=True)
    lost = [*listing.get("refusals", ()), *damaged]  # said only where one is refused
    return {"status": "MODELS", "names": HELD_NAMES, "models": models, "lost": lost}


class _Use(NamedTuple):
    """What a model does for the strategies that run on it: their packages, its component in the
    last one's authority, with the store that holds it, and the hashes that strategy's updates ran
    under."""

    serves: tuple[str, ...]
    component: Any
    authority: LifecyclePortfolioAuthority
    store: PortfolioResearchArtifactStore
    hashes: set[str]


def _read(operations: _PortfolioOperationsCore, task: str, use: _Use | None) -> dict[str, Any]:
    """What a model's own records say of it, and what its strategy's last `updates` prepared of
    it; where one of them cannot be read, `unread` says why, and it is asked for again."""
    workspace = operations.workspace_session.workspace
    try:
        kept = PortfolioResearchArtifactStore(workspace / "artifacts")  # where the updates write
        updates = (
            _latest_inputs(kept, use.hashes, use.component.component_recipe_hash) if use else []
        )
        return _sealed(operations, task, use, updates) | {"updates": updates, "unread": None}
    except (ValueError, LookupError, OSError) as error:
        code = public_failure(error, "research_experiment.refused")
        blank: dict[str, Any] = {"record": None, "leans": [], "trainings": [], "updates": []}
        blank |= {"rule": None, "candidates": []}
        return blank | {"unread": refused(code) | {"task_id": task}}


def _sealed(
    operations: _PortfolioOperationsCore,
    task: str,
    use: _Use | None,
    updates: Sequence[PreparedPortfolioComponentInput],
) -> dict[str, Any]:
    """What the sealed records say of a model: its `record` where a strategy uses it, its
    `trainings`, what the newest of them `leans` on, and how its study made it (`_taught`). The key
    names every record read, so a new one is another key; under it a Host holds the answer, and the
    studies' ledger keeps it over a restart."""
    stores, latest = _stores(operations, task, use), updates[0] if updates else None
    own = use and (use.authority.authority_hash, use.component.receipt_hash)
    records = (task, own, latest and latest.content_hash, tuple(one[-1] for one in stores))
    key = ("model", records)
    if (held := operations.todays.get(key)) is None:
        held = operations.todays[key] = operations.readbacks.read(
            key,
            lambda: operations.experiments.model_reading(
                UUID(task),
                (_code(), records),
                lambda: (
                    _learned(stores, use and _record(operations, use, latest))
                    | _taught(operations.experiments, UUID(task))
                ),
            ),
        )
    return held


def _taught(experiments: ResearchExperimentApplication, task: UUID) -> dict[str, Any]:
    """How a study made its model, by its recorded summary and its sealed reports. One trained again
    by the calendar has its `rule`: how many `months` apart, the sessions kept out before each score
    (`purge`) and how much each of its last trainings counts (`weights`), the newest first. One
    tested over folds has the `candidates` it compared: each one's rank IC, what its top tenth
    earned above its bottom one before costs (`spread`), the share of names it scored (`coverage`)
    and its `folds`, each with the days it learned from (`start`, `end`) and was tested on (`from`,
    `to`) and its rank IC. One that weighs the candidates of other studies has neither."""
    study = experiments.summary(task)
    if (rule := study["document"]["alpha"].get("lifecycle")) is not None:
        weights = list(rule["vintage_weights"])
        told = {"months": rule["month_interval"], "purge": rule["purge_sessions"]}
        return {"rule": told | {"weights": weights}, "candidates": []}
    if "qualification_family" in study:
        return {"rule": None, "candidates": []}
    days = {
        fold["fold_index"]: {
            "start": fold["train_start"],
            "end": fold["train_end"],
            "from": fold["validation_start"],
            "to": fold["validation_end"],
        }
        for fold in study["execution_preview"].get("folds", ())
    }

    def folds(candidate: str) -> list[dict[str, Any]]:
        program = study["program"]["program_hash"]
        metrics = experiments.candidate_report(task, candidate, program).metrics
        return [
            {"fold": fold.fold_index, "ic": fold.rank_ic.value} | days.get(fold.fold_index, {})
            for fold in (metrics.fold_metrics if metrics else ())  # one that failed has none
        ]

    candidates = [
        {
            "ic": one["mean_rank_ic"],
            "spread": one["mean_gross_decile_spread"],
            "coverage": one["fold_coverage_mean"],
            "folds": folds(one["candidate_id"]),
        }
        for one in study["result"]["candidates"]
    ]
    return {"rule": None, "candidates": candidates}


def _judged(workspace: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Each model written as a file, by the scorecard its newest judged version has; one whose
    scorecard this folder does not hold is not there, and one whose scorecard is damaged is named
    beside them. A scorecard is opened once for its name and its figures; the files tried until
    today are counted once, and only where a model is shown."""
    if (opened := opened_log()) is None:
        return [], []
    log, held = opened
    newest: dict[str, tuple[JudgedTry, dict[str, Any]]] = {}
    lost = []
    for one in judged(log, held, MODEL.noun):
        try:
            line = kept_line(workspace, one.scorecard)
        except (ValueError, LookupError, OSError) as error:
            code = public_failure(error, "strategy_judge.scorecard_unreadable")
            if not code.startswith("content_store.artifact_missing"):
                lost.append({"trial": one.trial, "failure_code": code})
            continue
        newest.setdefault(line["name"], (one, line))
    files_now = counted(log).files if newest else 0
    return [
        {
            "task_id": None,
            "trial": one.trial,
            "goal": one.goal,
            "method": None,
            "features": None,
            "made": datetime.fromtimestamp(one.ended_us / 1e6, UTC).isoformat(),
            "serves": [],
            "first": None,
            "leans": [],
            "trainings": [],
            "rule": None,
            "candidates": [],
            "unread": None,
            **read_model(line, files_now=one.files_from_backup or files_now),
        }
        for one, line in newest.values()
    ], lost


def _code() -> tuple[str, ...]:
    """The code a model's figures are worked out by, so that one kept by another is not read."""
    files = (__file__, _record_rules.__file__, _metrics.__file__)
    return tuple(verified_file_digest(Path(one)) for one in files)


def _measured(
    operations: _PortfolioOperationsCore, studies: tuple[str, ...]
) -> dict[str, dict[str, float | None]]:
    """What each of these studies measured of itself, by its Task: kept once every one has said it,
    since what a study recorded first stands."""
    if not studies:
        return {}
    key = ("study_measures", studies)
    found: dict[str, dict[str, float | None]] | None = operations.todays.get(key)
    if found is None:
        found = history.read_study_measures((*_MEASURED.values(), "n_obs"))
        if found.keys() >= {*studies}:
            operations.todays[key] = found
    return found


def _told(measured: Mapping[str, float | None]) -> dict[str, Any]:
    """A model's figures as its study measured them, each None where it recorded none, where it
    stands by them, and how many more sessions it needs where they are too few for a word."""
    own = {name: measured.get(metric) for name, metric in _MEASURED.items()}
    counted, together = measured.get("n_obs.counted"), measured.get("sessions_together")
    # a study that does not say how many it kept together is older, and stands by its own t
    read = None if counted is None or together is None else (int(counted), int(together))
    return {
        **own,
        "standing": None if own["ic"] is None else model_standing(own["ic_t"], read),
        "sessions_missing": 0 if own["ic"] is None or read is None else sessions_missing(*read),
    }


def _used(operations: _PortfolioOperationsCore) -> dict[str, _Use]:
    """What each model a running strategy was built from does for it, by the model's study."""
    manifest = operations.workspace_manifest
    if operations.activations is None:
        return {}
    own = {v.strategy_id: v.artifact for v in manifest.research_strategies or ()}
    workspace = operations.workspace_session.workspace
    found: dict[str, _Use] = {}
    for package in operations.activations.running():
        hashes = {
            v.strategy_package_hash
            for v in manifest.decision_updates or ()
            if v.strategy_package_id == package
        }
        for artifact in (own[package],) if package in own else manifest.strategy_artifacts:
            expected = blake3_from_filename(Path(artifact.relative_path).stem)
            opened = installed_authority(workspace, manifest, expected)
            if opened is None:
                continue
            store, authority = PortfolioResearchArtifactStore(opened[0]), opened[1]
            for component in authority.components:
                task = str(component.task_id)
                serves = (*(found[task].serves if task in found else ()), package)
                found[task] = _Use(serves, component, authority, store, hashes)
    return found


def _record(
    operations: _PortfolioOperationsCore,
    use: _Use,
    latest: PreparedPortfolioComponentInput | None,
) -> dict[str, Any]:
    """How the model ranked what followed, on its strategy's record and the days its updates
    added."""
    workspace = operations.workspace_session.workspace
    joined = _joined(
        use.store,
        PortfolioResearchArtifactStore(workspace / "artifacts"),
        use.authority,
        use.component,
        latest,
    )
    trained = _trained(workspace, operations.workspace_manifest, use.component.component_id)
    return model_record(joined, *trained)


def _first(
    updates: Sequence[PreparedPortfolioComponentInput], companies: Mapping[str, tuple[str, str]]
) -> dict[str, Any]:
    """The companies the last update rated highest, each by its name, beside its rank in the
    update before."""
    before = _rated(updates[1]) if len(updates) > 1 else {}
    rows = [
        {**row, "ticker": companies[row["name"]][0], "name": companies[row["name"]][1]}
        for row in first_names(_rated(updates[0]), before)
        if row["name"] in companies
    ]
    return {"day": updates[0].formation_session.isoformat(), "rows": rows}


def _stores(operations: _PortfolioOperationsCore, task: str, use: _Use | None) -> _Stores:
    """Where a model's trainings are kept: its study's own store, and for one in use the
    workspace's, where it is trained again beside others and told from them by its recipe."""
    folder = operations.experiments.folder_of(UUID(task))
    stores: list[tuple[AlphaDevelopmentArtifactStore, str | None]] = [
        (AlphaDevelopmentArtifactStore(folder / "alpha-lifecycle"), None)
    ]
    if use is not None:
        workspace = operations.workspace_session.workspace
        recipe = use.component.component_recipe_hash
        stores.append((AlphaCurrentArtifactStore(workspace / "artifacts"), recipe))
    return [(*one, one[0].development_category_identities(_CHILDREN)) for one in stores]


def _learned(stores: _Stores, record: dict[str, Any] | None) -> dict[str, Any]:
    """A model's `record`, what it learned from at each training and how the months after it came
    out, the newest first, and what the newest leans on."""
    read = _trainings(stores)
    own = read["trainings"]
    after = months_after(record["months"], [one["month"] for one in own]) if record else []
    trainings = [
        one | {"ic": came} for one, came in zip(own, after or [None] * len(own), strict=True)
    ]
    return {"record": record, "leans": read["leans"], "trainings": trainings[::-1]}


def _trainings(stores: _Stores) -> dict[str, Any]:
    """The trainings the stores keep of one model, in order, and what the last leans on. One that
    holds several models' keeps each under its component's recipe, which is named beside it."""
    made: dict[str, dict[str, Any]] = {}
    fits: dict[str, dict[int, tuple[AlphaDevelopmentArtifactStore, str]]] = {}
    for store, recipe, identities in stores:
        for identity in identities:
            child = store._load(_CHILDREN, identity, "content_hash", AlphaRenewedChild)
            prepared = store._load(
                "lifecycle-prepared-refits", child.prepared_hash, "content_hash", AlphaPreparedRefit
            )
            if recipe is not None and prepared.plan.component_recipe_hash != recipe:
                continue
            days = prepared.plan.training_sessions
            made[child.vintage] = {
                "month": child.vintage,
                "start": days[0].isoformat(),
                "end": days[-1].isoformat(),
                "rows": prepared.row_count,
            }
            fits.setdefault(child.vintage, {})[child.seed] = (store, child.estimator_hash)
    newest = fits[max(fits)].values() if fits else ()
    return {"trainings": [made[month] for month in sorted(made)], "leans": _leans(newest)}


def _leans(
    fits: Iterable[tuple[AlphaDevelopmentArtifactStore, str]],
) -> list[dict[str, Any]]:
    """How much each factor brought to a training, as its share of all its trees gained by, the
    largest first; none for a method that keeps no gain."""
    gained: Counter[str] = Counter()
    for store, identity in fits:
        content = store._load(
            "model-estimator-content", identity, "content_hash", AlphaEstimatorContent
        )
        gains = [float.fromhex(value) for value in content.payload.get("feature_gain_hex") or ()]
        whole = math.fsum(gains)
        for feature, gain in zip(content.ordered_feature_ids, gains, strict=bool(gains)):
            gained[_factor(feature)] += gain / whole if whole else 0.0
    every = math.fsum(gained.values()) or 1.0
    return [{"factor": name, "share": gain / every} for name, gain in gained.most_common()]


def _factor(feature: str) -> str:
    """The factor a model's column is made from, without the view it is taken in."""
    parts = feature.split("::")
    return parts[-1] if len(parts) < _VIEWED or parts[0] == _DERIVED else parts[1]


def _companies(operations: _PortfolioOperationsCore, language: Language) -> dict[str, Any]:
    """Each company of the workspace's list by its listing: its ticker and its name."""
    issues, review = operations.data_issues, operations.review
    names = company_names(
        operations.workspace_session.workspace, None if review is None else review.registry
    )
    return listed_companies(issues.market, review, names, language)


def _joined(
    store: PortfolioResearchArtifactStore,
    updates: PortfolioResearchArtifactStore,
    authority: LifecyclePortfolioAuthority,
    component: Any,
    later: PreparedPortfolioComponentInput | None,
) -> ScoredSessions:
    """The installed strategy's record of a model, and after it each day its updates added."""
    names = authority.ordered_listing_ids
    ends = dict(zip(authority.formation_sessions, authority.holding_end_sessions, strict=True))

    def lane(identity: str, rows: int) -> npt.NDArray[np.float64]:
        packed = store.load_packed_bytes(category=LANES, content_hash=identity)
        return np.frombuffer(packed, dtype="<f8").reshape(rows, len(names))

    where = {day: row for row, day in enumerate(authority.formation_sessions)}
    kept = [(row, day) for row, day in enumerate(component.formation_sessions) if day in where]
    scored = [day for _, day in kept]  # the last scores wait for a return the record has not
    returns = lane(authority.returns_hash, len(where))[[where[day] for day in scored]]
    scores = lane(component.scores_hash, len(component.formation_sessions))
    first = ScoredSessions(
        tuple((day, ends[day]) for day in scored), scores[[row for row, _ in kept]], returns
    )
    if later is None or later.observation_hash is None:
        return first
    seen, latest, came, eligible = load_observations(updates, later.observation_hash)
    new = [i for i, day in enumerate(seen.formation_sessions) if day > scored[-1]]
    axis = {name: i for i, name in enumerate(dict.fromkeys((*names, *seen.ordered_listing_ids)))}

    def widened(values: npt.NDArray[np.float64], held: Sequence[str]) -> npt.NDArray[np.float64]:
        wide = np.full((len(values), len(axis)), np.nan)
        wide[:, [axis[name] for name in held]] = values
        return wide

    added = np.where(eligible, latest, np.nan)[new]
    days = [(seen.formation_sessions[i], seen.holding_end_sessions[i]) for i in new]
    return ScoredSessions(
        (*first.sessions, *days),
        np.vstack([widened(first.scores, names), widened(added, seen.ordered_listing_ids)]),
        np.vstack([widened(returns, names), widened(came[new], seen.ordered_listing_ids)]),
    )


def _latest_inputs(
    store: PortfolioResearchArtifactStore, packages: set[str], recipe_hash: str
) -> list[PreparedPortfolioComponentInput]:
    """What the strategy's last updates prepared of a model, the last day first; none before its
    first."""
    prepared = store.root / RESULT_CATEGORY
    if not prepared.is_dir():
        return []
    with os.scandir(prepared) as entries:
        files = [one for one in entries if one.name.endswith(".json")]
    found: dict[date, PreparedPortfolioComponentInput] = {}
    for one in sorted(files, key=lambda one: -one.stat().st_mtime_ns):
        value = store.load(
            category=RESULT_CATEGORY,
            content_hash=blake3_from_filename(Path(one.name).stem) or "",
            model=PreparedPortfolioComponentInput,
            identity_field="content_hash",
        )
        if value.strategy_package_hash in packages and value.component_recipe_hash == recipe_hash:
            found.setdefault(value.formation_session, value)
        if len(found) == _LAST_UPDATES:
            break
    return [found[day] for day in sorted(found, reverse=True)]


def _rated(update: PreparedPortfolioComponentInput) -> dict[str, float]:
    """The score of each company the strategy could choose from, as its rule ranks them."""
    return {
        listing: score
        for listing, score, eligible in zip(
            update.ordered_listing_ids, update.scores, update.decision_eligible, strict=True
        )
        if eligible and score is not None
    }


def _trained(
    workspace: Path, manifest: ResearchWorkspaceManifest, component_id: str
) -> tuple[int, tuple[str, ...], bool]:
    """How many sessions ahead a model predicts, the months it is trained again in, and whether it
    ranks only the candidates chosen for it: from the admission its own labels were made under."""
    binding = next(v for v in manifest.score_inputs or () if v.component_id == component_id)
    admission = read_lifecycle_admission(
        workspace / binding.authority_relative_path, expected_hash=binding.authority_hash
    )
    store = AlphaCurrentArtifactStore(workspace / "artifacts")
    observed = store._load(
        "lifecycle-training-observations",
        admission.observations_hash,
        "content_hash",
        AlphaTrainingObservations,
    )
    sessions = store.load_frozen_observation_snapshot(observed.observation_hash).formation_sessions
    formed, known = next(
        (i, day) for i, day in enumerate(observed.label_available_sessions) if day is not None
    )
    # A return runs from the open after its session, and is known the session it ends.
    chosen = admission.component.candidate_semantics != "ALL_ELIGIBLE_FULL_UNIVERSE"
    return sessions.index(known) - formed - 1, admission.fit_vintages, chosen
