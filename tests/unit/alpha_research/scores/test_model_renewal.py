"""The admitted fits of a model renewal: which attempts an interruption gives back."""

from types import SimpleNamespace

import pytest

from alphalattice.capabilities.alpha_modeling.contracts import AlphaModelFitSidecar
from alphalattice.control.task_control.child import ChildInterrupted, ChildRefused
from alphalattice.investment.alpha_research.scores import model_renewal
from alphalattice.kernel.execution.cancel import CANCELLED, ExecutionStopped
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/investment/alpha_research/scores/model_renewal.py"
ADMISSION, TRAINING, OTHER_TRAINING = map(fixture_digest, ("admission", "training", "other"))
LOST = ChildInterrupted("the worker ended", type_name="BrokenProcessPool", failure_class=None)
ENDS = {
    "stopped": ExecutionStopped(CANCELLED),
    "worker lost": LOST,
    "refused": ValueError("ALPHA_FIT_REFUSED"),
    "refused in a worker": ChildRefused("ALPHA_FIT_REFUSED", type_name="ValueError"),
}


class _Store:
    """The artifact owner's fit records on disk, without its numerical content."""

    def __init__(self, root):
        self.root = root

    def _pointer(self, operation):
        return (
            self.root / f"current/model-fit-sidecar-by-operation/{blake3_filename(operation)}.json"
        )

    def has_model_fit_sidecar(self, operation):
        return self._pointer(operation).exists()

    def publish_model_fit_sidecar(
        self, *, operation_binding_hash, estimator_content, fit_provenance
    ):
        sidecar = AlphaModelFitSidecar.create(
            operation_binding_hash=operation_binding_hash,
            estimator_content_hash=estimator_content,
            fit_provenance_hash=fit_provenance.training,
        )
        self._atomic_write(
            self._pointer(operation_binding_hash), sidecar.model_dump_json().encode()
        )

    def _read_lifecycle_json(self, _type, _category, provenance_hash, _field):
        return SimpleNamespace(value=SimpleNamespace(training_binding_hash=provenance_hash))

    @staticmethod
    def _atomic_write(target, content):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def _run(store, *fits):
    """One run of the admission: charge each fit, then take each answer as the study does."""
    budget = model_renewal.AlphaRefitBudget(
        2, store=store, admission_hash=ADMISSION, training_bindings=frozenset({TRAINING})
    )
    for name, _end in fits:
        budget.charge(fixture_digest(name))
    for name, end in fits:

        def answer(end=end):
            if end in ENDS:
                raise ENDS[end]
            return SimpleNamespace(
                provenance=SimpleNamespace(fit_call_count=1, predict_call_count=0, training=end),
                fit=SimpleNamespace(estimator_content=fixture_digest("model")),
            )

        if end == "never started":
            continue
        try:
            model_renewal._publish_refit_model(store, fixture_digest(name), answer, budget)
        except (RuntimeError, ValueError):
            assert end in ENDS
    return budget


A, B = ("a", TRAINING), ("b", TRAINING)


@pytest.mark.proves("alpha_research.an_interrupted_fit_is_not_spent")
@pytest.mark.parametrize(
    ("runs", "numbered", "room"),
    [
        ([[("a", "never started")]], 0, 2),
        ([[("a", "stopped")]], 0, 2),
        ([[("a", "worker lost"), ("b", "worker lost")]], 0, 2),
        ([[A, ("b", "stopped")]], 0, 1),
        ([[("a", "refused")]], 0, 1),
        ([[("a", "refused in a worker"), ("b", "stopped")]], 0, 1),
        ([[("a", "stopped")], [("a", "worker lost")]], 0, 2),
        ([[("a", "stopped")], [A]], 0, 1),
        ([[("a", "refused")], [A]], 0, 0),
        ([[A, B]], 0, 0),
        ([], 0, 2),
        ([], 1, 2),
        ([[A]], 2, 1),
        ([[("c", OTHER_TRAINING)]], 2, 2),
        ([[A, B]], 2, 0),
    ],
    ids=[
        "cut-before-the-fit",
        "cut-during-the-fit",
        "workers-lost",
        "cut-after-a-sidecar",
        "refused",
        "refused-in-a-worker",
        "second-cut",
        "cut-then-published",
        "refused-then-published",
        "full",
        "renewal-without-attempts",
        "old-number-none-published",
        "old-numbers-one-published",
        "old-numbers-of-another-training",
        "old-numbers-full",
    ],
)
def test_an_attempt_is_spent_only_by_a_published_or_a_refused_fit(tmp_path, runs, numbered, room):
    """requirement: an interruption costs an admission no fit, and it admits no more than it did."""
    store = _Store(tmp_path)
    for fits in runs:
        _run(store, *fits)
    folder = tmp_path / "current/lifecycle-fit-attempts" / blake3_filename(ADMISSION)
    if numbered:  # 0.2.15 and earlier kept a bare number for each fit begun
        for record in folder.glob("*.json"):
            record.unlink()
        for number in range(1, numbered + 1):
            store._atomic_write(folder / f"{number}.json", f"{number}\n".encode())
    if not runs:
        recovered = model_renewal.AlphaRefitBudget(2, store=store, admission_hash=ADMISSION)
        refusal = None
        try:
            recovered.require(room)
        except model_renewal.AlphaLifecycleError as error:
            refusal = str(error)
        assert refusal is None, refusal
        return
    _run(store).require(room)
    with pytest.raises(ValueError, match="refit_budget_insufficient"):
        _run(store).require(room + 1)
    # One run charges each fit it begins, before any of them has a result.
    begun = [(str(number), "never started") for number in range(room)]
    with pytest.raises(ValueError, match="refit_budget_exhausted"):
        _run(store, *begun, ("one more", "never started"))
    store._atomic_write(folder / "torn.json", b"{")
    with pytest.raises(ValueError, match="refit_budget_admission_invalid"):
        _run(store).require(1)
