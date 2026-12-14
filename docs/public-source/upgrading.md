# Upgrading AlphaLattice
Last checked: 2026-12-08 against 0.2.13

## Upgrade from 0.2.12

0.2.13 opens a 0.2.12 or 0.2.11 data root and research workspace in place.
Use these steps for either version.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.2.13 command for your shell from
   [Install and start](install.md#start-alphalattice-0213). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.2.13. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.11

**Historical: 0.2.11 or 0.2.10 to 0.2.12.**

0.2.12 opens a 0.2.11 or 0.2.10 data root and research workspace in place.
Use these steps for either version.

1. Back up your agent project's `.alphalattice/user/` folder and write down the
   workspace's absolute path.
2. Stop the existing Host with `alphalattice host stop` and wait until it has
   released the workspace.
3. Install the wheel from the [0.2.12 release](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.12) with Python 3.14.
   Keep the same `ALPHALATTICE_DATA_ROOT` or `--data-root`, and start
   the Host on the same workspace:

   ```powershell
   alphalattice --workspace "<existing-workspace-path>" serve --no-browser --detach
   ```

## Upgrade from 0.2.10

**Historical: 0.2.10 to 0.2.11.**

0.2.11 opens a 0.2.10 data root and research workspace in place; no data moves.

1. Back up your agent project's `.alphalattice/user/` folder and write down the
   workspace's absolute path.
2. Stop the 0.2.10 Host with `alphalattice host stop` and wait until it has
   released the workspace.
3. Install the wheel from the [0.2.11 release](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.11) with Python 3.14.
   Keep the same `ALPHALATTICE_DATA_ROOT` or `--data-root`, and start
   the Host on the same workspace:

   ```powershell
   alphalattice --workspace "<existing-workspace-path>" serve --no-browser --detach
   ```

A release before 0.2.10 cannot be upgraded in place: start with fresh data as
the next section describes.

## Start with fresh data on 0.2.10

Starting with 0.2.10, AlphaLattice opens only data in its BLAKE3 format. To use
0.2.13 from a pre-0.2.10 release, keep the earlier data root, workspace and
backups together with the original release for reads and restores.

1. Back up your project's `.alphalattice/user/` and record the earlier workspace
   and data-root paths. If replacing a running installation, use its existing
   launcher and those paths to run `host stop`. Wait for the Host to release
   its workspace.
2. Choose a fresh data root and a new workspace. For a wheel, take your shell's
   pinned 0.2.13 launcher from [Install and start](install.md#start-alphalattice-0213).
   If its default pair is fresh, run it as shown. Otherwise substitute both
   fresh absolute paths in that same invocation, using the shell-specific
   substitutions above. Run the resulting command once and keep its prefix for
   follow-up commands. For a source checkout, follow the
   [checkout startup](getting-started.md#first-run-from-a-source-checkout) with
   the fresh root and new workspace.
3. Begin first use in the new workspace.

An earlier data root is refused as `data_layer.schema_mismatch`, an earlier
workspace as `research_workspace.manifest_before_blake3`, and an earlier backup
as `workspace_backup.generation_before_blake3`. Use the original release for those
stores. Use a fresh data root and workspace to start research on 0.2.10 or later.

## Upgrading within releases through 0.2.9

Use the following procedure to upgrade from 0.2.0 or later to 0.2.9. A workspace from before 0.2.8
has its data moved once, at its first start on 0.2.8 or later
([the 0.2.8 data move](#the-028-data-move)). A workspace last opened by a release before
0.2.7 still holds tables 0.2.7 retired and is refused with
`feature_storage.workspace_before_0_2_7`: open it with 0.2.7 first, then upgrade. From
0.2.8 to 0.2.9 no data moves: 0.2.9 uses a 0.2.8 data root as it is. Keep using your
existing agent project and research workspace. [Getting started](getting-started.md)
and the [operating reference](../../.agents/skills/alphalattice-research/references/operating.md)
cover installation requirements and setup repairs.

## Before you upgrade

1. Back up your agent project's `.alphalattice/user/` folder to a safe location
   outside the installation. It holds your lessons, corrections and local guide
   additions; releases do not overwrite it.
2. Write down the absolute paths of your research workspace and data root. A
   relative path can select a different folder after you change installation
   directories.
3. Stop the Host through the launcher of the release it is serving. Keep the
   saved absolute workspace path and data-root selection in the invocation.
   For an isolated wheel, keep that release's `uvx` prefix, including its wheel,
   runtime requirements and overrides. Replace `serve` and its options with `host stop`.

   The Host stops Tasks at safe points and retains completed work for resumption.
   Task status remains readable while it stops. Wait until it has released the
   workspace before replacing the installation.

## Source checkout

From your existing checkout's root, get the new source:

```powershell
git pull
```

To select a particular release instead, use `git checkout <release-tag>`, replacing
the placeholder with that release's published tag. Then install its locked
dependencies and run the doctor:

```powershell
uv sync --locked --all-extras
uv run python -m alphalattice.interface.local_application.native_setup doctor
```

Follow the doctor's missing setup items and the repair commands it returns.
This can include rebuilding the Workbench and refreshing the installed command's
locked runtime. [Getting started](getting-started.md#first-run-from-a-source-checkout)
explains those repairs and their permissions.

If the doctor calls for agent-project configuration, run it from the same root:

```powershell
uv run python -m alphalattice.interface.local_application.native_setup configure --host claude-code
```

Use `--host codex` for Codex. In a shell outside an agent session,
give the doctor the same host choice; otherwise its fallback is Codex. Read the
files named in `continue_here` to continue in the same session. Configuration
refuses to overwrite different files; follow its answer if it refuses.
Run the doctor again after repairs or configuration.

## Release wheel

Download the new release's wheel to a separate installation directory. Extract
the locked requirements and resolver overrides from that same wheel, as in the
[operating reference](../../.agents/skills/alphalattice-research/references/operating.md#setup-and-launch).
To build the wheel from a checkout, run these commands in its root:

```powershell
uv run python scripts/build_local_web_ui.py --product
uv build --wheel
```

The installation commands below apply to that wheel or a release that declares
Python 3.14. Replace `<version>` with the wheel's version in both commands.
For the published 0.2.9 wheel, use its declared Python series, `--python 3.12`.
The wheel must contain both runtime files:

```powershell
python -c "from zipfile import ZipFile; from pathlib import Path; wheel = ZipFile('alphalattice-<version>-py3-none-any.whl'); Path('alphalattice-runtime-requirements.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-requirements.txt')); Path('alphalattice-runtime-overrides.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-overrides.txt'))"
uv tool install --force --compile-bytecode --python 3.14 ./alphalattice-<version>-py3-none-any.whl --with-requirements alphalattice-runtime-requirements.txt --constraints alphalattice-runtime-requirements.txt --overrides alphalattice-runtime-overrides.txt
```

`--force` replaces the previous tool installation. To switch between the wheel
and source-checkout installation methods, first run `uv tool uninstall alphalattice`,
as the operating reference describes.

Run the new tool's doctor against your existing agent project. Replace
`<agent-project>` with that folder's path:

```powershell
$toolDir = uv tool dir
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project "<agent-project>" doctor --host claude-code
```

If the doctor calls for configuration, use the same interpreter and project:

```powershell
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project "<agent-project>" configure --host claude-code
```

Use `--host codex` for Codex. On macOS and Linux the interpreter is
`bin/python` rather than `Scripts/python.exe`; see [Getting started](getting-started.md#release-wheel)
for platform requirements. Follow any setup repairs, read `continue_here` after
configuration and run the doctor again.

## Continue your daily update

Start the Host on the workspace path you saved:

```powershell
alphalattice --workspace "<existing-workspace-path>" serve --no-browser --detach
```

If startup asks for a person-owned terminal, run its offered command once there
and tell the agent to continue. This is separate from the standing network
permission in your existing workspace.

Open its printed Workbench link in your coding app's built-in browser. In the
same agent project, ask for your next daily update as usual, for example
`Positions for <next session>, reviewed.`

The first daily update after an upgrade may need a one-time rebuild of derived
work. Allow it to finish; later updates can reuse that work. Keep your earlier
sealed goals, reports and research history in the existing workspace.

## The 0.2.8 data move

The 0.2.8 Host startup has an ordered upgrade runner. Before moving a family of
stored data, it requires verified backups of the machine data root and every
workspace being upgraded. Each family compares its old and new reads before
switching to the new store. Its old data is retained.

Backup verification reads the saved machine log's chain, the catalog's complete
file set and its sealed file bytes. It also checks each workspace generation and
its retained objects. A manifest's presence alone does not admit an upgrade.
Before the first family starts, the machine backup must match the current log
head and each workspace generation must match its current held state. A valid
older backup is refused; create fresh backups before that first start.

The start record retains those exact backup generations. Resume verifies their
seals and reuses that pre-upgrade authority even after a family has changed the
stores. It does not substitute a newer backup or require the partially migrated
stores to still equal their pre-upgrade copies. Keep the recorded generations
available until the upgrade finishes.

An interrupted start resumes the first unfinished family. A failed comparison
names that family and leaves its reader on the old store; the Host does not
serve a partial upgrade. Repair the named problem before starting again. A
completed family does not migrate again on the next start.

The runner moves these families, in this order: market data, execution
outcomes, Strategy Lab lanes, Alpha arrays, protected validation, risk covariance,
sector results, the portfolio benchmark, portfolio results, panel closures,
research inputs and the machine backup's copies of research inputs.

## If a command refuses

Read its explanation and follow its offered next step. If the problem remains,
generate a report, choosing a new output folder in your workspace:

```powershell
alphalattice problem report --output "<workspace>/output/<session>/report.json"
```

Review the whole report before sharing it. Then [open a GitHub issue](https://github.com/xinglin-li/alphalattice/issues)
with the command, what you expected, the refusal and the reviewed report. An
agent asks your permission before sending it. The [reporting procedure](../../.agents/skills/alphalattice-research/references/operating.md#report-a-problem)
describes the report and its issue link.
