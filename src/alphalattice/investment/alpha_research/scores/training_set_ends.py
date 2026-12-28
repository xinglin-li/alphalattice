"""Which training sets of a workspace no work needs any more, and the fits that stand for them.

A set is made for one fit. It is needed until that fit is sealed with all its children, by the
work that prepared it until that work has ended with its score, and for good where it is the
newest of its recipe. The model lifecycle the strategies run on names every set it was admitted
with, so one of its own is needed until its fit is sealed; a study that ended in a stop needs
none. A proof finds the sealed fit of a set that was let go in the store it proves
(`model_renewal.sets_proved_by_their_fit`), so each store that names the set keeps the fits'
receipts before the reference ends.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from pathlib import Path

from alphalattice.capabilities.alpha_modeling.contracts import AlphaFitProvenanceReceipt
from alphalattice.investment.alpha_research.experiments.development_artifacts import (
    AlphaDevelopmentArtifactStore,
)
from alphalattice.kernel.identity import blake3_from_filename

from .model_renewal import AlphaPreparedRefit, AlphaRenewedChild

REASON = "its fit is sealed, or the study it was made for has ended"
"""Why such a reference ended, as the log's event says it."""


def training_sets_to_end(
    workspace: Path, held: Collection[str], *, working: Collection[Path]
) -> tuple[frozenset[str], bool]:
    """The training sets of those `held` that no work needs, each store that names one having
    its fit's receipts.

    It reads the stores' records, so it runs before the log is held for the state that ends the
    work. A set let go earlier costs nothing, and a call finds what an earlier one left.

    Args:
        workspace: The workspace's folder.
        held: The training sets the workspace holds, by digest.
        working: The folders of the work that will not have ended: a study's own, or the
            strategies'.

    Returns:
        The sets whose reference ends, and whether each other one is the newest of its recipe, so
        that none waits for its work.
    """
    stores = _stores(workspace)
    named: dict[str, list[tuple[AlphaDevelopmentArtifactStore, AlphaPreparedRefit]]]
    named = defaultdict(list)
    for store in stores:
        for prepared in _naming(store, "lifecycle-prepared-refits", AlphaPreparedRefit, held):
            named[prepared.array_file_hash].append((store, prepared))
    newest = newest_of_each_recipe(p for rows in named.values() for _, p in rows)
    rest = {
        digest: records
        for digest, records in named.items()
        if digest not in newest
        and not any(store.root.is_relative_to(at) for store, _ in records for at in working)
    }
    fits = _sealed_fits(stores, [p for rows in rest.values() for _, p in rows])
    ended = []
    for digest, records in rest.items():
        sealed = {p.content_hash: fits.get(p.content_hash, []) for _, p in records}
        if any(store is stores[0] and not sealed[p.content_hash] for store, p in records):
            continue  # the strategies' own lifecycle may still fit it
        for store, prepared in records:
            for receipt in sealed[prepared.content_hash]:
                store._publish("model-fit-provenance", receipt, "provenance_hash")
        ended.append(digest)
    return frozenset(ended), len(newest) + len(ended) == len(held)


def newest_of_each_recipe(prepared: Iterable[AlphaPreparedRefit]) -> set[str]:
    """The set of each recipe a next fit would start from: the latest vintage's, and of one
    vintage the one trained through the latest session."""
    newest: dict[str, AlphaPreparedRefit] = {}
    for one in sorted(
        prepared, key=lambda p: (p.plan.vintage, p.plan.training_sessions[-1], p.array_file_hash)
    ):
        newest[one.plan.component_recipe_hash] = one
    return {one.array_file_hash for one in newest.values()}


def _stores(workspace: Path) -> list[AlphaDevelopmentArtifactStore]:
    """The strategies' own store, then each study's."""
    roots = AlphaDevelopmentArtifactStore._workspace_alpha_roots(workspace.resolve())
    return [AlphaDevelopmentArtifactStore(root.parent) for root in roots]


def _naming[T: (AlphaPreparedRefit, AlphaRenewedChild)](
    store: AlphaDevelopmentArtifactStore, category: str, model: type[T], names: Collection[str]
) -> Iterator[T]:
    """The store's records of a category that name one of `names`, each proved by its identity."""
    folder = store.development_category_dir(category)
    for path in sorted(folder.iterdir()) if names and folder.is_dir() else ():
        identity = blake3_from_filename(path.stem)
        if identity is not None and any(name in path.read_text("utf-8") for name in names):
            yield store._load(category, identity, "content_hash", model)


def _sealed_fits(
    stores: list[AlphaDevelopmentArtifactStore], prepared: list[AlphaPreparedRefit]
) -> dict[str, list[AlphaFitProvenanceReceipt]]:
    """The receipts of each prepared refit whose every child is sealed, by its identity."""
    wanted = {p.content_hash: p for p in prepared}
    receipts: dict[str, dict[int, AlphaFitProvenanceReceipt]] = defaultdict(dict)
    for store in stores:
        for child in _naming(store, "lifecycle-model-children", AlphaRenewedChild, wanted):
            receipt = store._load(
                "model-fit-provenance",
                child.provenance_hash,
                "provenance_hash",
                AlphaFitProvenanceReceipt,
            )
            if receipt.training_binding_hash == wanted[child.prepared_hash].training_binding_hash:
                receipts[child.prepared_hash][child.seed] = receipt
    return {
        identity: list(found.values())
        for identity, found in receipts.items()
        if found.keys() >= set(wanted[identity].plan.lifecycle.seeds)
    }


__all__ = ["REASON", "newest_of_each_recipe", "training_sets_to_end"]
