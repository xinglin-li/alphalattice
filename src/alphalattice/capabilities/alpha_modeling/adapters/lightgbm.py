"""Development-only deterministic LightGBM capability for Alpha Research."""

from __future__ import annotations

import json
import re
from contextvars import ContextVar
from dataclasses import dataclass
from importlib import import_module
from os import getpid
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo

if TYPE_CHECKING:
    from ..contracts import AlphaEstimatorContent

type FloatArray = npt.NDArray[np.float64]

LIGHTGBM_ADAPTER_ID = "lightgbm"
LIGHTGBM_RECIPE_SCHEMA_ID = "alpha-model.lightgbm"
LIGHTGBM_SEARCH_DOMAIN_SCHEMA_ID = "alpha-model.lightgbm.search-domain"
LIGHTGBM_CONTENT_FORMAT_ID = "alpha-model.lightgbm.model-text"
LIGHTGBM_STATE_SCHEMA_ID = "alpha-model.lightgbm.development-state"


def _load_lightgbm() -> Any:
    return import_module("lightgbm")  # lazy: optional.


@dataclass(slots=True)
class _FittedModel:
    estimator: AlphaEstimatorContent
    text: str
    booster: Any = None


type BoosterMemo = BoundedMemo[tuple[object, ...], Any]
_BOOSTERS: ContextVar[tuple[int, BoosterMemo] | None] = ContextVar(
    "chronological_lightgbm_booster_cache", default=None
)


def _current_boosters() -> BoosterMemo | None:
    scope = _BOOSTERS.get()
    return scope[1] if scope is not None and scope[0] == getpid() else None


def remember_fitted_lightgbm_model(estimator: AlphaEstimatorContent, model_text: str) -> None:
    """Record text from this scope's native fit, identified by its sealed estimator."""
    if (memo := _current_boosters()) is not None:
        memo["fitted", estimator.content_hash, id(estimator)] = _FittedModel(estimator, model_text)


class LightGBMModelTextInvalid(RuntimeError):
    """Refuse unreadable model text before passing it to the native runtime."""

    code = "alpha_modeling.model_text_invalid"

    def __init__(self, content_hash: str, fault: str) -> None:
        """Keep a model reference and a reader diagnostic in the refusal."""
        self.content_hash = content_hash
        self.fault = fault
        super().__init__(f"{self.code}: {content_hash}: {fault}")


class _InvalidModelStructure(ValueError):
    """An allowlisted diagnostic from the text reader."""


_HEADER_FIELDS = frozenset(
    b"version num_class num_tree_per_iteration label_index max_feature_idx objective "
    b"feature_names feature_infos tree_sizes".split()
)
_INTERNAL_INTS = b"split_feature decision_type left_child right_child internal_count".split()
_INTERNAL_FLOATS = b"split_gain threshold internal_value internal_weight".split()
_TREE_FIELDS = frozenset(
    _INTERNAL_INTS
    + _INTERNAL_FLOATS
    + b"num_leaves num_cat leaf_value leaf_weight leaf_count is_linear shrinkage".split()
)
_CATEGORICAL_FIELDS = frozenset({b"cat_boundaries", b"cat_threshold"})
_UNSIGNED = re.compile(rb"[0-9]{1,19}")
_INTS = re.compile(rb"(?:-?[0-9]{1,19}(?: +-?[0-9]{1,19})*)?")
_FLOAT = rb"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
_FLOATS = re.compile(rb"(?:" + _FLOAT + rb"(?: +" + _FLOAT + rb")*)?")
_SIGNED_INT_MAX = np.iinfo(np.int32).max
_MAX_CATEGORY_WORD = np.iinfo(np.uint32).max
_MAX_DECISION_TYPE = np.iinfo(np.int8).max


def _fields(lines: list[bytes], expected: frozenset[bytes]) -> dict[bytes, bytes]:
    pairs = [line.partition(b"=") for line in lines]
    fields = {key: value for key, _, value in pairs}
    if (
        any(not separator for _, separator, _ in pairs)
        or len(fields) != len(pairs)
        or fields.keys() != expected
    ):
        raise _InvalidModelStructure("missing, duplicate or unknown field")
    return fields


def _count(value: bytes, field: bytes) -> int:
    if not _UNSIGNED.fullmatch(value) or (result := int(value)) > _SIGNED_INT_MAX:
        raise _InvalidModelStructure(f"{field.decode()} is not a readable count")
    return result


def _numbers(
    value: bytes, field: bytes, size: int | None, *, floating: bool = False
) -> npt.NDArray[Any]:
    shape = _FLOATS if floating else _INTS
    if not shape.fullmatch(value):
        raise _InvalidModelStructure(f"{field.decode()} contains an unreadable number")
    try:
        numbers: npt.NDArray[Any] = np.fromstring(
            value, dtype=np.float64 if floating else np.int64, sep=" "
        )
    except ValueError:
        raise _InvalidModelStructure(f"{field.decode()} contains an unreadable number") from None
    if size is not None and numbers.size != size:
        raise _InvalidModelStructure(f"{field.decode()} length does not match the tree")
    if floating and not np.isfinite(numbers).all():
        raise _InvalidModelStructure(f"{field.decode()} contains a non-finite number")
    return numbers


@dataclass(frozen=True, slots=True)
class _TreeSplits:
    features: npt.NDArray[Any]
    left: npt.NDArray[Any]
    right: npt.NDArray[Any]


def _check_topology(trees: list[_TreeSplits], feature_count: int) -> None:
    if not trees:
        return
    features = np.concatenate([tree.features for tree in trees])
    if ((features < 0) | (features >= feature_count)).any():
        raise _InvalidModelStructure("split feature is outside the estimator axis")
    sizes = np.array([tree.left.size for tree in trees], dtype=np.intp)
    ends: npt.NDArray[np.intp] = np.cumsum(sizes)
    starts = ends - sizes
    tree_index: npt.NDArray[np.intp] = np.repeat(np.arange(len(trees), dtype=np.intp), sizes)
    parent_tree = np.concatenate((tree_index, tree_index))
    children = np.concatenate([tree.left for tree in trees] + [tree.right for tree in trees])
    is_leaf = children < 0
    leaf_tree, internal_tree = parent_tree[is_leaf], parent_tree[~is_leaf]
    local_leaf, local_internal = ~children[is_leaf], children[~is_leaf]
    if (local_leaf > sizes[leaf_tree]).any() or (
        (local_internal == 0) | (local_internal >= sizes[internal_tree])
    ).any():
        raise _InvalidModelStructure("child reference is out of range")
    leaf_ids = local_leaf + (starts + np.arange(len(trees), dtype=np.intp))[leaf_tree]
    internal_ids = local_internal + starts[internal_tree]
    internal_count = int(ends[-1])
    leaf_count = internal_count + len(trees)
    leaf_parents = np.bincount(leaf_ids, minlength=leaf_count)
    internal_parents = np.bincount(internal_ids, minlength=internal_count)
    internal_parents[starts] = 1  # Each tree's root is the one node that has no parent.
    counts = np.concatenate((leaf_parents, internal_parents))
    # The edge count equals the number of non-root nodes, so this also rules out absent parents.
    if (counts > 1).any():
        raise _InvalidModelStructure("a node has more than one parent")
    parents: npt.NDArray[np.intp] = np.arange(internal_count, dtype=np.intp)
    parents[internal_ids] = np.concatenate((parents, parents))[~is_leaf]
    # Doubling the path length proves reachability without recursing through model text.
    for _ in range(int(sizes.max()).bit_length()):
        parents = parents[parents]
    if (parents != starts[tree_index]).any():
        raise _InvalidModelStructure("internal nodes are cyclic or unreachable from the root")


def _check_categories(
    fields: dict[bytes, bytes],
    decisions: npt.NDArray[Any],
    thresholds: npt.NDArray[Any],
    categories: int,
) -> None:
    indices = thresholds[decisions & 1 != 0]
    if (
        len(indices) != categories
        or (indices < 0).any()
        or (indices >= categories).any()
        or (indices != np.floor(indices)).any()
    ):
        raise _InvalidModelStructure("categorical split has an invalid index")
    if categories:
        boundaries = _numbers(fields[b"cat_boundaries"], b"cat_boundaries", categories + 1)
        words = _numbers(fields[b"cat_threshold"], b"cat_threshold", None)
        if (
            boundaries[0] != 0
            or boundaries[-1] != len(words)
            or (boundaries[1:] <= boundaries[:-1]).any()
        ):
            raise _InvalidModelStructure("categorical boundaries do not cover the threshold array")
        if ((words < 0) | (words > _MAX_CATEGORY_WORD)).any():
            raise _InvalidModelStructure("categorical threshold word is out of range")


def _check_tree(block: bytes, ordinal: int) -> _TreeSplits:
    heading, *lines = block.rstrip(b"\n").split(b"\n")
    if heading != f"Tree={ordinal}".encode():
        raise _InvalidModelStructure("tree count, order or byte lengths disagree")
    keys = {line.partition(b"=")[0] for line in lines}
    expected = _TREE_FIELDS | _CATEGORICAL_FIELDS if keys & _CATEGORICAL_FIELDS else _TREE_FIELDS
    fields = _fields(lines, expected)
    leaves = _count(fields[b"num_leaves"], b"num_leaves")
    if not leaves or fields[b"is_linear"] != b"0":
        raise _InvalidModelStructure("linear trees and trees without leaves are not admitted")
    categories = _count(fields[b"num_cat"], b"num_cat")
    if bool(categories) != (fields.keys() >= _CATEGORICAL_FIELDS):
        raise _InvalidModelStructure("categorical arrays do not match the tree declaration")
    size = leaves - 1
    integers = {key: _numbers(fields[key], key, size) for key in _INTERNAL_INTS}
    floats = {key: _numbers(fields[key], key, size, floating=True) for key in _INTERNAL_FLOATS}
    leaf_counts = _numbers(fields[b"leaf_count"], b"leaf_count", leaves)
    for counts in (leaf_counts, integers[b"internal_count"]):
        if ((counts < 0) | (counts > _SIGNED_INT_MAX)).any():
            raise _InvalidModelStructure("node sample count is unreadable")
    _numbers(fields[b"leaf_value"], b"leaf_value", leaves, floating=True)
    _numbers(fields[b"leaf_weight"], b"leaf_weight", leaves if leaves > 1 else 0, floating=True)
    _numbers(fields[b"shrinkage"], b"shrinkage", 1, floating=True)
    decisions = integers[b"decision_type"]
    if ((decisions < 0) | (decisions > _MAX_DECISION_TYPE)).any():
        raise _InvalidModelStructure("split decision is unreadable")
    _check_categories(fields, decisions, floats[b"threshold"], categories)
    return _TreeSplits(
        integers[b"split_feature"], integers[b"left_child"], integers[b"right_child"]
    )


def _check_footer(footer: bytes, features: frozenset[bytes]) -> None:
    ending, *sections = footer.strip(b"\n").split(b"\n\n")
    if ending != b"end of trees":
        raise _InvalidModelStructure("tree byte lengths do not end at the footer")
    if sections and sections[0].startswith(b"feature_importances:"):
        heading, *records = sections.pop(0).strip(b"\n").split(b"\n")
        if heading != b"feature_importances:" or any(
            feature not in features or not separator or not _UNSIGNED.fullmatch(value)
            for feature, separator, value in (record.rpartition(b"=") for record in records)
        ):
            raise _InvalidModelStructure("feature importance section is unreadable")
    tail = b"\n\n".join(sections).strip(b"\n")
    if tail.startswith(b"parameters:\n"):
        parameters, end, tail = tail.partition(b"\nend of parameters\n")
        if not end or any(
            not (line.startswith(b"[") and line.endswith(b"]") and b": " in line)
            for line in parameters.splitlines()[1:]
        ):
            raise _InvalidModelStructure("parameter section is unreadable")
        tail = tail.strip(b"\n")
    name, separator, encoded = tail.partition(b":")
    if name != b"pandas_categorical" or not separator or b"\n" in encoded:
        raise _InvalidModelStructure("model footer has a missing or unknown section")
    categories = json.loads(encoded)
    if categories is not None and (
        not isinstance(categories, list) or not all(isinstance(row, list) for row in categories)
    ):
        raise _InvalidModelStructure("categorical metadata is unreadable")


def _check_model_text(text: str, feature_count: int) -> None:
    raw = text.encode("utf-8")
    if b"\0" in raw or b"\r" in raw:
        raise _InvalidModelStructure("model text contains an unexpected control character")
    header, separator, _ = raw.partition(b"\n\n")
    name, *lines = header.split(b"\n")
    if name != b"tree" or not separator:
        raise _InvalidModelStructure("missing tree-model header")
    fields = _fields(lines, _HEADER_FIELDS)
    features = fields[b"feature_names"].split()
    if (
        feature_count <= 0
        or _count(fields[b"max_feature_idx"], b"max_feature_idx") + 1 != feature_count
        or len(features) != feature_count
        or len(fields[b"feature_infos"].split()) != feature_count
    ):
        raise _InvalidModelStructure("header does not match the estimator feature count")
    if (
        not re.fullmatch(rb"v[0-9]+", fields[b"version"])
        or not fields[b"objective"]
        or not _count(fields[b"num_class"], b"num_class")
        or not _count(fields[b"num_tree_per_iteration"], b"num_tree_per_iteration")
    ):
        raise _InvalidModelStructure("model header is unreadable")
    _count(fields[b"label_index"], b"label_index")
    sizes = _numbers(fields[b"tree_sizes"], b"tree_sizes", None)
    if not sizes.size or (sizes <= 0).any():
        raise _InvalidModelStructure("missing or invalid tree byte lengths")
    offset = len(header) + len(separator)
    trees = []
    for ordinal, size in enumerate(sizes):
        end = offset + int(size)
        if end > len(raw):
            raise _InvalidModelStructure("tree byte lengths exceed the model")
        splits = _check_tree(raw[offset:end], ordinal)
        if splits.features.size:
            trees.append(splits)
        offset = end
    _check_topology(trees, feature_count)
    _check_footer(raw[offset:], frozenset(features))


def load_lightgbm_model(estimator: AlphaEstimatorContent) -> Any:
    """Load an estimator through its local fit receipt or the model-text check."""
    model_text = estimator.payload.get("model_text")
    content_hash = estimator.content_hash
    if not isinstance(model_text, str):
        raise LightGBMModelTextInvalid(content_hash, "expected model text")
    feature_count = len(estimator.ordered_feature_ids)
    memo = _current_boosters()
    fitted = memo.get(("fitted", content_hash, id(estimator))) if memo is not None else None
    # A store can reproduce the digest and bytes, but it cannot return this fit's object.
    if fitted is not None and (fitted.estimator is not estimator or fitted.text is not model_text):
        fitted = None
    key = ("checked", model_text, feature_count)
    booster = fitted.booster if fitted is not None else None
    if fitted is None and memo is not None:
        booster = memo.get(key)
    if booster is not None:
        return booster
    if fitted is None:
        _admit_model_text(model_text, feature_count, content_hash)
    booster = _load_lightgbm().Booster(model_str=model_text)
    if fitted is not None:
        fitted.booster = booster
    elif memo is not None:
        memo[key] = booster
    return booster


def _admit_model_text(model_text: str, feature_count: int, content_hash: str) -> None:
    try:
        _check_model_text(model_text, feature_count)
    except _InvalidModelStructure as error:
        raise LightGBMModelTextInvalid(content_hash, str(error)) from None
    except (UnicodeError, json.JSONDecodeError):
        raise LightGBMModelTextInvalid(content_hash, "unreadable model text or metadata") from None


__all__ = [
    "LIGHTGBM_ADAPTER_ID",
    "LIGHTGBM_CONTENT_FORMAT_ID",
    "LIGHTGBM_RECIPE_SCHEMA_ID",
    "LIGHTGBM_SEARCH_DOMAIN_SCHEMA_ID",
    "LIGHTGBM_STATE_SCHEMA_ID",
    "LightGBMModelTextInvalid",
    "load_lightgbm_model",
]
