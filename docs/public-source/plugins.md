# Write and verify a plugin
Last checked: 2026-12-23 against 0.2.16 at develop `b427c08e0028fd70cdb85d9916fbdef4e600fdfc`

AlphaLattice supports workspace factor plugins and installed Evidence source
plugins. This guide uses the installed CLI to build a custom factor that
multiplies each session's dividend-adjusted close by its raw volume. Replace
`<dir>` with your workspace directory.

Evidence sources use the `alphalattice.evidence_sources` entry-point group.
The bundled `evidence.recorded` source reads the admitted library through the
Host. Factor scaffolding and fingerprint approval below apply to workspace
factors.

## Scaffold and verify

Both commands require a research workspace manifest. Without it they return
`plugin_new.workspace_absent` or `plugin_verify.workspace_absent`. To create a workspace,
start the Host in a new or empty folder, then scaffold the plugin in that
same folder. If this project has completed first use in another workspace,
add `--new-research` to `serve` only if you intend to start separate research.

```powershell
alphalattice --workspace "<dir>" serve --no-browser --detach
alphalattice --workspace "<dir>" plugin new my-factor
```

`plugin new` creates `plugins/my-factor/` with `plugin.json`, `my_factor.py`,
`sample.json` and `test_my_factor.py`. It refuses to overwrite an existing
plugin. Names start with a lowercase ASCII letter and may contain lowercase
ASCII letters, digits, hyphens, underscores and dots. Each dot separates
nonempty parts. Windows-reserved names are refused. Hyphens and dots in the
plugin name become underscores in the generated Python module name.

Keep the generated manifest and sample. Replace `my_factor.py` with this
implementation.

```python
def run(params, context):
    del context
    values = [
        [
            close * volume if close is not None and volume is not None else None
            for close, volume in zip(close_row, volume_row, strict=True)
        ]
        for close_row, volume_row in zip(params["close"], params["volume"], strict=True)
    ]
    return {"dates": list(params["dates"]), "values": values}
```

```powershell
alphalattice --workspace "<dir>" plugin verify my-factor
```

Once the workspace exists, authoring works with the Host stopped. Verify reads the named plugin
directly, so you can run it before enabling or approving the plugin. A
`PASSED` answer includes the `fingerprint` and the checks in `passed`. A
`FAILED` answer gives the first failure in `failed.check`, `failed.code`,
`failed.what` and `failed.change`. Make the change and verify again.

## The custom-factor slot

Research refers to this factor with `formula_ref` set to
`factor.plugin.my-factor`. It runs once over the build's whole session and
listing slice. The manifest must declare `READ_ONLY` and require `dates` and
`symbols` on input and `dates` and `values` on output.

| Field | Shape |
| --- | --- |
| `dates` | Input array of ISO dates in ascending session order. |
| `symbols` | Input array of listing identifiers in the slice's column order. |
| `close`, `volume` | Input arrays of rows. Each row holds a number or `null` for each listing. `close` is the close adjusted for later splits and dividends, computed from the stored prices (a workspace made by 0.2.15.2 or earlier keeps the provider's own), and `volume` is raw volume. |
| Returned `dates` | The input dates in exactly the same order. |
| Returned `values` | One row per date and one cell per listing in the input column order. Return finite numbers or `None` for undefined cells. `None` becomes JSON `null`. |

The slot supplies the fields you mark as required in `input_schema`. Besides
`close` and `volume`, it recognizes `open_raw`, `high_raw`, `low_raw`,
`close_raw`, `volume_raw`, `open_split_adjusted`, `high_split_adjusted`,
`low_split_adjusted`, `close_split_adjusted` and `provider_adjusted_close` by
their own names. To request another supported field, add its nullable
number-matrix schema and include it in `required`. Keep the output axes even
when a value is missing. Research checks the schemas and rejects an answer
whose dates or matrix dimensions differ from its input slice before it
records any values.

Research checks its own column-buffer budget before it runs the factor. The
check includes memory used to decode the slice. If research returns
`feature_research.new_column_buffer_budget_exceeded`, use a smaller slice or
request fewer source fields. The plugin lease governs the guarded child.

### The sample slice

The generated `sample.json` has 12 weekday dates and three sample symbols.
Use at least four dates and a different number of symbols for a replacement
sample. Keep the fields and row shapes declared in your manifest. The
prefix check shortens each top-level array whose length matches the date
count. Different axis lengths keep the symbols intact.

Verify runs the same sample twice for determinism and cancels a guarded run
to check it ends within one second. It then removes the last three sessions
and compares the retained values
with the same dates in the full answer. Compute each value from that session
and earlier ones. Verify runs with network disabled, even if the manifest
declares network access for future use.

## Manifest, contract and lease

The workspace manifest is `plugins/<name>/plugin.json`. Set `entry` to
`<module>:<callable>` and list the entry module and all plugin-owned source
files in `files`. Use paths relative to the manifest directory with forward
slashes. Keep those paths inside the directory and free of links. The
scaffold sets `entry` to `my_factor:run`. The callable takes `params` and
`context`, and returns a JSON-shaped answer object.

The Host constructs an `ActionSpec` from the manifest and the verified
plugin identity.

| `ActionSpec` field | Meaning |
| --- | --- |
| `capability_id`, `plugin_id` | The workspace plugin's name for both fields. |
| `code_role_hash` | The tagged BLAKE3 fingerprint of the name, entry, manifest and listed files. |
| `effect_mode` | The declaration of what the capability can change. |
| `execution_mode` | `SANDBOX_SUBPROCESS` for workspace plugins, and for Evidence sources and agent hosts, bundled or installed. Other built-in capabilities use `TRUSTED_POOL`. |
| `lease` | The resources and network permission declared for one run. |
| `input_schema`, `output_schema` | The JSON Schemas of the inputs and answer. Use schemas whose references resolve locally without fetching remote resources. |
| `inputs` | Optional catalog table names, empty by default. |
| `as_of_param` | Optional parameter name for catalog callers that supply a date. Leave it unset for workspace custom factors and use the slice's `dates`. Verify and the custom-factor slot supply no date for injection. |
| `schema_version` | The record schema version, currently `"1"` by default. |

Set `effect_mode`, `lease`, `input_schema`, `output_schema`, `entry` and
`files` in the manifest. Keep the scaffold defaults for the custom-factor
example. The Host sets the identifiers, fingerprint and execution mode.

The lease gives positive `memory_bytes`, `threads` and `timeout_ms`, with
optional `network` defaulting to `false`. The scaffold starts at 512 MiB,
one thread and 30 seconds. The guarded child applies the thread budget to
native libraries. An `ExecutionContext` carries the invocation and catalog
snapshot IDs, the read-only data root, `staging_dir`, the lease, priority and
the speculative flag. The example needs only `params`.

## Staging, commit and effects

| Effect mode | Meaning |
| --- | --- |
| `READ_ONLY` | Computes an answer without publishing an artifact or changing the ledger. The custom-factor slot uses this mode and records approved values through the research owner. |
| `STAGING_WRITE` | Prepares output for the Host to validate and commit. |
| `LEDGER_COMMIT` | Declares a data-layer write. Direct `plugin run` refuses this effect. |

Return the answer from `run`. A guarded child stages the returned JSON.
Write any scratch file only inside `context.staging_dir` and use direct
paths. For a supported staging write, the Host checks the answer and staged
files, rechecks the declared input versions and publishes the result with
its receipt. The Host owns the commit. Verify uses temporary staging and
publishes no workspace result. Workspace custom factors run through research.
Direct `plugin run` currently executes built-in capabilities.

## Enable and approve

Copy the verified fingerprint into the workspace's `plugins.toml` under
`[enabled]`. Add the key to the existing table if it already exists, and
replace the placeholder with the full `blake3:…` value that Verify returned.

```toml
[enabled]
"my-factor" = "<fingerprint-from-verify>"
```

The Host uses the explicit names and fingerprints in this table. Leaving
out the file or the entry leaves the plugin disabled. Enablement alone gives
no approval. A person confirms the plugin name and exact fingerprint for
the requested effects. Confirm `result` for a staging write or custom-factor
results, `network` for a lease that grants network, and `data_layer` for a
ledger write. A read-only invocation that records no result and has network
disabled needs no effect approval. An attended request can ask for approval.
A background request with missing approval is refused.

Edits to the manifest or any listed source file change the fingerprint. Run
Verify again, update the pin, and have the person confirm the new fingerprint
before recording results or using any other effect that needs approval.
An approval covers only the effects it names.

## Installed Evidence sources

Register an installed source under the Evidence entry-point group in its
distribution's `pyproject.toml`.

```toml
[project.entry-points."alphalattice.evidence_sources"]
"acme.archive" = "acme_archive.source:read"
```

Ship `acme_archive/plugin.json` and all declared source files with the
distribution. The entry point names the callable. The manifest supplies the
schemas, offline lease and source paths relative to `acme_archive`.

`read(params, context)` receives the review's ordered, versioned reads and
the Host's admitted material for each unit. Select within each unit's
issuer and cutoff bounds. Return one result per unit in the same order
with that unit's supplied material references. The Host checks and
publishes each unit through its Evidence owner. The installed recorded
source uses this contract for local recorded documents.

The built-in SEC EDGAR source selects filings and normalizes Companyfacts
in the guarded child. The Host enforces SEC consent and limits, fetches
the admitted resources, and commits each filing.

A user-installed entry needs a workspace fingerprint pin and the person's
approval for recorded results. The Evidence lease keeps the network off.

## Imports and runtime guards

Import from Python's standard library, the installed environment or the
plugin's files declared in the manifest. Use dependencies present in the
environment that will run the plugin. Undeclared workspace helpers and
modules found only outside that environment are outside the import boundary.
Keep all computation in `run` without starting child processes or forking.

On macOS the guards are best-effort. They use Python auditing and import
checks, POSIX CPU and open-file limits, redirected home and temporary
folders, and a supervised process group with sampled resident memory.
Use code you trust. These guards catch accidental violations and provide no
security boundary for hostile code.

## Verify failures

| `failed.code` | `failed.check` | What to change |
| --- | --- | --- |
| `plugin_verify.name_invalid` | `schema` | Choose a name that follows the scaffold naming rules. |
| `plugin_verify.manifest_invalid` | `schema` | Use the generated manifest as a model. Check the effect, lease, schemas, entry and listed files. Keep the files inside the plugin directory. |
| `plugin_verify.sample_unreadable` | `schema` | Put a readable JSON object in `sample.json` inside the plugin folder. Use a direct path. |
| `plugin_verify.sample_invalid` | `schema` | Match the sample keys and value types to `input_schema`, or correct the declaration. |
| `plugin_verify.output_invalid` | `schema` | Return a JSON object matching `output_schema`, or correct the declaration. |
| `plugin_verify.import_outside_environment` | `schema` | Use an installed module or include the helper's file in the manifest. |
| `plugin_verify.failed` | `schema` | Fix the reported exception or return a serializable answer. Rerun `plugin verify <name>` with the installed CLI to repeat the generated test's check. |
| `plugin_verify.network` | `network` | Remove network calls from the verified computation and use the supplied inputs. Verify always disables network. |
| `plugin_verify.subprocess` | `network` | Perform the work in the plugin process without spawning or forking. |
| `plugin_verify.write_outside_staging` | `write_outside_staging` | Return the answer and keep any file writes inside `context.staging_dir`, with direct paths. |
| `plugin_verify.nondeterministic` | `deterministic` | Answer from the supplied input in stable order and types. Remove clock, unseeded randomness and unordered iteration from the result. |
| `plugin_verify.memory_cap` | `memory_cap` | Compare the bytes the run held with the bytes the lease declares, which the refusal names. Reduce memory use, or raise `lease.memory_bytes` in `plugin.json`. |
| `plugin_verify.timeout` | `memory_cap` | Reduce runtime or raise `lease.timeout_ms` for the required workload. |
| `plugin_verify.cancel_unproved` | `cancel` | Rerun Verify. If it recurs, report the system where the guarded run could not be observed. |
| `plugin_verify.cancel_slow` | `cancel` | Remove threads, processes or native work that outlive `run`. |
| `plugin_verify.look_ahead` | `look_ahead` | Derive each value from that session and earlier sessions. Remove centered windows, future shifts and whole-slice normalization. |
| `plugin_verify.look_ahead_unproved` | `look_ahead` | Give the sample at least four sessions and a different number of symbols. Return the supplied dates exactly and one output row per date. |
| `task_control.plugin_guard_unavailable` | `schema` | Run under standard CPython with its audit hook available. |
| `task_control.plugin_confinement_failed` | `schema` | Rerun and report the system if the guard still cannot start. |
| `task_control.plugin_staging_unlabelable` | `schema` | On Windows, run as the account that owns the workspace folder, with the right to change its permissions. |
| `task_control.plugin_staging_label_uncleared` | `schema` | On Windows, run as the account that owns the workspace folder, with the right to read and change its permissions. |
| `task_control.plugin_staging_unentered` | `schema` | Move the workspace to a shorter folder, or enable Windows long paths. |
| `task_control.plugin_staging_unproved` | `schema` | Replace the link in the workspace's staging folder with a folder and rerun. |
| `task_control.plugin_child_unanswered` | `schema` | Rerun and report the system if the child still exits without a valid answer. |

A refusal without `failed.check` can occur before Verify answers. Use the
command's refusal code. `local_client.plugin_unavailable` means the CLI lacks
the plugin command binding. An unexpected file or value error can carry the
shared `plugin_new.refused` incident prefix even on the Verify command.

See [CLI](cli.md#installed-capabilities) for listing and running built-in
capabilities, and [Extending](extending.md) for other extension options.
