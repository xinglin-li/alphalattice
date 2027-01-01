"""Task Control owns a plugin run's staging folder and the Host's commit of what it staged.

A request is admitted first: the capability's effect is STAGING_WRITE, the invocation was keyed
for the capability's own code (`code_role_hash`), and its read snapshot and declared input
versions are one read of the catalog owner's. An admitted request whose key is already running
attaches to that run: it receives the same future, already running so no caller can cancel it,
which holds the first run's result or refusal, and starts nothing.

An admitted run writes only its own folder, `<workspace>/staging/plugin-runs/<invocation_id>/`,
beside the Tasks' scratch, staging its answer as `output.json` with any regular files beside it.
The folder is created and every staged entry read through the workspace's path confinement from
the workspace root, so no component from the workspace down is a link, reparse point or hard
link, and every entry is a regular file or folder. The Host then checks what it staged: the
receipt names this invocation and its key, and the answer meets the capability's output schema,
whose references resolve only inside it. It writes the run's provenance beside the answer, a name
reserved to it, and commits the folder only if every declared input's version still equals the
one in the run's key, under the workspace mutation gate, through the artifact store's one atomic
replace (`ArtifactResolver.publish_plugin_result`). The answer returned is the committed
artifact's, so every caller for a key sees one result. Every refusal is by name with its next
step, and the folder is gone after a commit or a refusal alike.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from collections.abc import Callable, Collection, Iterator, Mapping
from concurrent.futures import Future
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import UUID, uuid4

from alphalattice.capabilities.domain_contracts.domain.errors import WorkspaceSecurityError
from alphalattice.control.workspace_runtime.artifacts import ArtifactDescriptor, ArtifactResolver
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.paths import (
    make_confined_parents,
    resolve_confined,
)
from alphalattice.kernel.execution import execution_publication
from alphalattice.kernel.files import unlink_with_retry
from alphalattice.protocols.plugin_contract import (
    ActionInvocation,
    ActionReceipt,
    ActionSpec,
    CatalogRead,
    EffectMode,
    ExecutionContext,
    ExecutionMode,
    ReceiptStatus,
)

OUTPUT = "output.json"
"""The answer a plugin stages in its folder, checked against its capability's output schema."""

ARROW_OUTPUT = "output.arrow"
"""The trusted worker's transfer file, consumed before the Host publishes its result."""

PROVENANCE = "provenance.json"
"""The invocation and its receipt, written by the Host beside the answer it commits."""

Plugin = Callable[[ExecutionContext], ActionReceipt | AbstractContextManager[ActionReceipt]]
"""One run of a capability's code in the context it is given; an executor supplies it."""


class StagingRefused(ValueError):
    """A staged run the Host does not commit, by name, with the step that recovers it."""

    def __init__(
        self, code: str, message: str, refusals: tuple[Mapping[str, str], ...] = ()
    ) -> None:
        """Name the refusal and its next step.

        Args:
            code: The registered refusal code.
            message: The step that recovers it, which the caller is shown.
            refusals: A guarded child's audit-hook record: each refusal's code, event and
                detail, the first being this refusal's.
        """
        super().__init__(f"{code}: {message}")
        self.code = code
        self.next_step = message
        self.refusals = refusals


@dataclass(frozen=True)
class StagedCommit:
    """A committed run: its key, the published folder's descriptor, the answer it staged and its
    receipt."""

    idempotency_key: str
    artifact: ArtifactDescriptor
    output: object
    receipt: ActionReceipt
    """The run's receipt as its provenance records it."""


class PluginStaging:
    """Run a staging capability in its own folder and commit what it staged, once per key."""

    def __init__(
        self,
        workspace: Path,
        data_root: Path,
        resolver: ArtifactResolver,
        gate: WorkspaceMutationGate,
        catalog: Callable[[Collection[str], str | None], CatalogRead],
    ) -> None:
        """Bind the staging folders, the catalog read and the one commit path.

        Args:
            workspace: The workspace whose staging folder holds each run's folder.
            data_root: The data root a run reads, read-only.
            resolver: The artifact store a staged run is published to.
            gate: The workspace's single-writer boundary the commit holds.
            catalog: The catalog owner's read of declared inputs at a snapshot it named, or the
                latest for None (`StorePort.catalog_read`).
        """
        self._workspace = workspace
        self._data_root = data_root
        self._resolver = resolver
        self._gate = gate
        self._catalog = catalog
        self._lock = Lock()
        self._flights: dict[str, Future[StagedCommit]] = {}

    def request(
        self, spec: ActionSpec, invocation: ActionInvocation, plugin: Plugin
    ) -> Future[StagedCommit]:
        """The run of `invocation`: started here, or the running one with the same key.

        The request is admitted first, by name. The first admitted request runs the plugin and
        returns its finished future; one made while that run is in flight returns the same
        future, running and so not cancellable, and runs nothing.
        """
        self._admit(spec, invocation)
        key = invocation.idempotency_key
        with self._lock:
            running = self._flights.get(key)
            if running is not None:
                return running
            flight: Future[StagedCommit] = Future()
            flight.set_running_or_notify_cancel()  # owned by this run before any caller sees it
            self._flights[key] = flight
        try:
            flight.set_result(self._run(spec, invocation, plugin))
        except Exception as error:  # the attached requests receive the same refusal
            flight.set_exception(error)
        finally:
            with self._lock:
                del self._flights[key]
        return flight

    def _admit(self, spec: ActionSpec, invocation: ActionInvocation) -> None:
        """Refuse by name a request this owner may not run or attach."""
        if spec.effect_mode is not EffectMode.STAGING_WRITE:
            raise StagingRefused(
                "task_control.plugin_not_staging_write",
                "run a capability that stages its output through its own effect's owner",
            )
        _check_read(spec, invocation, self._catalog)

    def _run(self, spec: ActionSpec, invocation: ActionInvocation, plugin: Plugin) -> StagedCommit:
        invocation_id = uuid4()
        run = f"staging/plugin-runs/{invocation_id}"
        arrow = spec.execution_mode is ExecutionMode.TRUSTED_POOL
        answer = ARROW_OUTPUT if arrow else OUTPUT
        with staging_folder(self._workspace, run) as folder, ExitStack() as running:

            @contextmanager
            def publication() -> Iterator[None]:
                with execution_publication():
                    yield
                    running.close()

            context = ExecutionContext(
                invocation_id=invocation_id,
                catalog_snapshot_id=invocation.catalog_snapshot_id,
                readonly_data_root=self._data_root,
                staging_dir=folder,
                lease=spec.lease,
                is_speculative=invocation.is_speculative,
            )
            answer_scope = plugin(context)
            receipt = (
                answer_scope
                if isinstance(answer_scope, ActionReceipt)
                else running.enter_context(answer_scope)
            )
            staged_answer = _checked_entry(
                self._workspace, run, answer, invocation, context, receipt
            )
            output = checked_plugin_output(staged_answer, spec)
            if arrow:
                # Release the map before replacing the folder on Windows.
                unlink_with_retry(staged_answer)
                json_answer = resolve_confined(self._workspace, f"{run}/{OUTPUT}")
                with json_answer.open("x", encoding="utf-8") as sink:
                    json.dump(output, sink)
                receipt = receipt.model_copy(update={"output": output})
            provenance = resolve_confined(self._workspace, f"{run}/{PROVENANCE}")
            with provenance.open("x", encoding="utf-8") as record:
                json.dump(
                    {
                        "invocation": invocation.model_dump(mode="json"),
                        "receipt": receipt.model_dump(mode="json"),
                    },
                    record,
                    sort_keys=True,
                )
            with self._gate.hold():
                _check_current(spec, invocation, self._catalog)
                artifact = self._resolver.publish_plugin_result(
                    folder, invocation.idempotency_key, publication=publication()
                )
            # The committed folder may be an earlier run's with this key: its answer and its
            # receipt, as its provenance recorded it, are the result.
            committed = self._resolver.resolve_plugin_result(artifact)
            output = json.loads((committed / OUTPUT).read_text(encoding="utf-8"))
            recorded = json.loads((committed / PROVENANCE).read_text(encoding="utf-8"))
            receipt = ActionReceipt.model_validate_json(json.dumps(recorded["receipt"]))
            return StagedCommit(invocation.idempotency_key, artifact, output, receipt)


def read_guarded_output(
    workspace: Path,
    spec: ActionSpec,
    invocation: ActionInvocation,
    plugin: Callable[[ExecutionContext], ActionReceipt],
    *,
    catalog: Callable[[Collection[str], str | None], CatalogRead],
    invocation_id: UUID,
) -> tuple[object, ActionReceipt]:
    """Check a guarded reply for an admission owner that publishes its own results."""
    if spec.execution_mode is not ExecutionMode.SANDBOX_SUBPROCESS or spec.lease.network:
        raise StagingRefused("task_control.plugin_read_unbound", "use a confined offline action")
    _check_read(spec, invocation, catalog)
    check_plugin_input(invocation, spec)
    run = f"staging/plugin-runs/{invocation_id}"
    with staging_folder(workspace, run) as folder:
        context = ExecutionContext(
            invocation_id=invocation_id,
            catalog_snapshot_id=invocation.catalog_snapshot_id,
            readonly_data_root=folder,
            staging_dir=folder,
            lease=spec.lease,
            is_speculative=False,
        )
        receipt = plugin(context)
        answer = _checked_entry(
            workspace, run, OUTPUT, invocation, context, receipt, reply_only=True
        )
        output = checked_plugin_output(answer, spec)
        _check_current(spec, invocation, catalog)
        return output, receipt


def _check_read(
    spec: ActionSpec,
    invocation: ActionInvocation,
    catalog: Callable[[Collection[str], str | None], CatalogRead],
) -> None:
    if (invocation.capability_id, invocation.code_role_hash) != (
        spec.capability_id,
        spec.code_role_hash,
    ):
        raise StagingRefused(
            "task_control.plugin_role_hash_mismatch",
            "invoke the capability's current code again",
        )
    read = catalog(spec.inputs, invocation.catalog_snapshot_id)
    if (read.snapshot_id, read.input_versions) != (
        invocation.catalog_snapshot_id,
        invocation.input_versions,
    ):
        raise StagingRefused(
            "task_control.plugin_read_unbound",
            "invoke the capability again from one catalog read",
        )


def _check_current(
    spec: ActionSpec,
    invocation: ActionInvocation,
    catalog: Callable[[Collection[str], str | None], CatalogRead],
) -> None:
    if catalog(spec.inputs, None).input_versions != invocation.input_versions:
        raise StagingRefused(
            "task_control.plugin_inputs_changed",
            "rerun the invocation against the current catalog",
        )


@contextmanager
def staging_folder(workspace: Path, run: str) -> Iterator[Path]:
    """The invocation's own staging folder, created by it alone: one already there is another
    run's, refused by name and left as it is, so every label in the folder is this run's."""
    try:
        folder = make_confined_parents(workspace, run)
        folder.mkdir()
    except FileExistsError as error:
        raise StagingRefused(
            "task_control.plugin_staging_reused",
            "rerun the invocation; its staging folder belongs to another run",
        ) from error
    except (OSError, WorkspaceSecurityError) as error:
        raise StagingRefused(
            "task_control.plugin_staging_unproved",
            "replace the link in the workspace's staging folder with a folder and rerun",
        ) from error
    try:
        yield folder
    finally:
        if folder.exists():
            shutil.rmtree(folder)


def _checked_entry(
    workspace: Path,
    run: str,
    answer: str,
    invocation: ActionInvocation,
    context: ExecutionContext,
    receipt: ActionReceipt,
    *,
    reply_only: bool = False,
) -> Path:
    if (
        receipt.status is not ReceiptStatus.OK
        or receipt.invocation_id != context.invocation_id
        or receipt.idempotency_key != invocation.idempotency_key
    ):
        raise StagingRefused("task_control.plugin_provenance_mismatch", "rerun the invocation")
    staged = _staged_files(workspace, run)
    if (
        PROVENANCE in staged
        or answer not in staged
        or (answer == ARROW_OUTPUT and OUTPUT in staged)
        or (reply_only and staged != {answer})
    ):
        raise StagingRefused(
            "task_control.plugin_staged_entry_invalid",
            f"stage {answer} and leave the Host's output names to the Host",
        )
    return resolve_confined(workspace, f"{run}/{answer}")


def _staged_files(workspace: Path, run: str) -> set[str]:
    """Each regular file staged in the run folder `run` of `workspace`, as a path relative to it,
    each confined from the workspace root; a link, reparse point, hard-linked file or other
    entry, or a name the workspace's paths refuse, is refused by name."""
    folder = workspace / run
    found: set[str] = set()
    pending = [""]
    while pending:
        prefix = pending.pop()
        try:
            with os.scandir(folder / prefix if prefix else folder) as entries:
                names = sorted(entry.name for entry in entries)
            for name in names:
                relative = f"{prefix}{name}"
                mode = resolve_confined(workspace, f"{run}/{relative}").lstat().st_mode
                if stat.S_ISDIR(mode):
                    pending.append(f"{relative}/")
                elif stat.S_ISREG(mode):
                    found.add(relative)
                else:
                    raise WorkspaceSecurityError(f"staged entry is not a regular file: {relative}")
        except (OSError, WorkspaceSecurityError) as error:
            raise StagingRefused(
                "task_control.plugin_staged_entry_invalid",
                "stage only regular files and folders inside the run's folder",
            ) from error
    return found


def write_arrow_output(path: Path, output: Mapping[str, object]) -> None:
    """Write one capability answer as uncompressed Arrow IPC, with its fields as columns."""
    import pyarrow as pa  # lazy: the worker writes its Arrow answer

    batch = pa.RecordBatch.from_struct_array(pa.array([dict(output)]))
    with path.open("xb") as sink, pa.ipc.new_file(sink, batch.schema) as writer:
        writer.write_batch(batch)


def write_slice(path: Path, given: Mapping[str, object], fields: Mapping[str, Any]) -> None:
    """Write a slice as one Parquet row in its JSON shape: each of `given` as it is, and each
    field, a sessions-by-listings array, as one row per session of one value per listing, NaN
    written as null. It is built from the arrays, with no Python row."""
    import numpy as np  # lazy: a slice's writer
    import pyarrow as pa  # lazy: a slice's writer
    import pyarrow.parquet as pq  # lazy: a slice's writer

    def rows(values: Any) -> pa.Array:
        cells = np.ascontiguousarray(values, dtype=np.float64)
        flat = cells.reshape(-1)
        per_session = pa.FixedSizeListArray.from_arrays(
            pa.array(flat, mask=np.isnan(flat)), cells.shape[1]
        )
        return pa.ListArray.from_arrays(pa.array([0, cells.shape[0]], pa.int32()), per_session)

    columns = {name: pa.array([value]) for name, value in given.items()}
    # No dictionary pages: a field's values are mostly distinct, and decoding one would hold a
    # second copy of the field beside its column (`slice_decode_peak_bytes`).
    pq.write_table(
        pa.table({**columns, **{name: rows(v) for name, v in fields.items()}}),
        path,
        use_dictionary=False,
    )


def slice_decode_peak_bytes(sessions: int, listings: int, fields: int) -> int:
    """The most `read_slice_arrays` holds at once for a slice of `fields` sessions-by-listings
    fields: the fields decoded before the last, then the larger of the last field's two steps.

    - Its read: the Parquet reader grows its buffers by doubling, so it holds, for each cell
      rounded up to a power of two, its value, its two two-byte levels and its validity bit.
    - Its conversion: its Arrow column (its values and validity bitmap, each padded to Arrow's
      64 bytes, and its one row's offsets) beside its NaN-filled output.
    """

    def aligned(size: int) -> int:
        return -(-size // 64) * 64

    cells = sessions * listings
    capacity = 1 << max(cells - 1, 0).bit_length()
    read = capacity * (8 + 2 + 2) + capacity // 8
    conversion = aligned(8 * cells) + aligned(-(-cells // 8)) + 64 + 8 * cells
    return (fields - 1) * 8 * cells + max(read, conversion)


def read_slice_arrays(path: Path) -> dict[str, Any]:
    """A slice `write_slice` wrote, each field decoded straight into its sessions-by-listings array
    (NaN where null) and each other parameter as it is: what its child reads, with no Python rows.

    It reads one column at a time, so beside the arrays decoded so far only one field's Arrow
    column is live, converted with no copy and released before the next is read: at most
    `slice_decode_peak_bytes`.
    """
    import pyarrow as pa  # lazy: a slice's reader
    import pyarrow.parquet as pq  # lazy: a slice's reader

    def listed(kind: pa.DataType) -> bool:
        return bool(pa.types.is_list(kind) or pa.types.is_fixed_size_list(kind))

    given: dict[str, Any] = {}
    for name in pq.read_schema(path).names:
        column = read_slice_column(path, name)
        if listed(column.type) and listed(column.type.value_type):
            given[name] = slice_field_cells(column)
        else:
            given[name] = column[0].as_py()
        del column
    return given


def read_slice_column(path: Path, name: str) -> Any:
    """One column of a slice through its own reader, whose level buffers go with it on return:
    read on this thread, since a pool thread's read is released when that thread next runs."""
    import pyarrow.parquet as pq  # lazy: a slice's reader

    return pq.ParquetFile(path).read(columns=[name], use_threads=False).column(0)


def slice_field_cells(column: Any) -> Any:
    """A field's column as its sessions-by-listings array, NaN where null: its one chunk is
    converted as it is, with no concatenation copy."""
    whole = column.chunk(0) if column.num_chunks == 1 else column.combine_chunks()
    rows = whole.flatten()  # the one slice's rows, one per session
    cells = rows.flatten().to_numpy(zero_copy_only=False)
    return cells.reshape(len(rows), -1) if len(rows) else cells.reshape(0, 0)


def read_arrow_output(path: Path) -> dict[str, object]:
    """Map the IPC buffers before projecting the one answer into the JSON contract."""
    import pyarrow as pa  # lazy: the Host maps an Arrow answer

    with pa.memory_map(str(path), "r") as source:
        table = pa.ipc.open_file(source).read_all()
        if table.num_rows != 1:
            raise ValueError("a plugin IPC file must carry one answer")
        return {
            name: column[0].as_py()
            for name, column in zip(table.column_names, table.columns, strict=True)
        }


def check_plugin_input(invocation: ActionInvocation, spec: ActionSpec) -> None:
    """Check the declared schema against the invocation's JSON-shaped parameters."""
    try:
        _validate_schema(spec, "input_schema", invocation.model_dump(mode="json")["params"])
    except ValueError as error:
        raise StagingRefused(
            "task_control.plugin_input_invalid", f"correct the inputs to {spec.capability_id}"
        ) from error


def check_plugin_slice(given: Mapping[str, object], spec: ActionSpec) -> None:
    """Check the declared input schema against a slice `read_slice_arrays` decoded: each field's
    array is an array of rows of cells, and a NaN cell is the null its child is given."""
    try:
        _validate_schema(spec, "input_schema", given, arrays=True)
    except ValueError as error:
        raise StagingRefused(
            "task_control.plugin_input_invalid", f"correct the inputs to {spec.capability_id}"
        ) from error


def checked_plugin_output(path: Path, spec: ActionSpec) -> object:
    """Read the answer and validate it with a schema registry that retrieves nothing."""
    try:
        output = (
            read_arrow_output(path)
            if path.name == ARROW_OUTPUT
            else json.loads(path.read_text(encoding="utf-8"))
        )
        _validate_schema(spec, "output_schema", output)
    except (OSError, ValueError) as error:
        raise StagingRefused(
            "task_control.plugin_output_invalid", f"repair {spec.capability_id}'s output and rerun"
        ) from error
    return output


def _validate_schema(spec: ActionSpec, field: str, value: object, *, arrays: bool = False) -> None:
    """Hold a value against a declared schema; a ValueError where it does not keep to it."""
    from jsonschema import exceptions as schema_errors  # lazy: only a plugin's call has a schema
    from jsonschema import validators  # lazy: as above
    from referencing import Registry  # lazy: as above
    from referencing import exceptions as reference_errors  # lazy: as above

    schema = spec.model_dump(mode="json")[field]
    validator = validators.validator_for(schema)
    if arrays:  # a slice's arrays as the JSON its child reads: rows of cells, NaN for null
        import numpy as np  # lazy: a slice's check

        def nan(cell: object) -> bool:
            return isinstance(cell, float) and cell != cell

        types = validator.TYPE_CHECKER
        validator = validators.extend(
            validator,
            type_checker=types.redefine_many(
                {
                    "array": lambda _, cell: isinstance(cell, (list, np.ndarray)),
                    "null": lambda _, cell: cell is None or nan(cell),
                    "number": lambda _, cell: types.is_type(cell, "number") and not nan(cell),
                    "integer": lambda _, cell: types.is_type(cell, "integer") and not nan(cell),
                }
            ),
        )
    try:
        validator(schema, registry=Registry()).validate(value)
    except (schema_errors.ValidationError, reference_errors.Unresolvable) as error:
        raise ValueError(f"{spec.capability_id} does not keep to its {field}") from error
