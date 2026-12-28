# Upgrading AlphaLattice
Last checked: 2026-12-28 against 0.3.3 at develop `92931ecdad2b8684efcf76f305608dbb3f691273`

## Upgrade from 0.3.2

0.3.3 opens a 0.3.2, 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for any of them. An existing workspace keeps the method it was made with, and
its next daily update runs as before. The first daily update after an upgrade may need a one-time
rebuild of derived work.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.3.3 command for your shell from
   [Install and start](install.md#start-alphalattice-033). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.3.3. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.3.1

**Historical: 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 to 0.3.2.**

0.3.2 opens a 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for any of them. An existing workspace keeps the method it was made with, and
its next daily update runs as before. The first daily update after an upgrade may need a one-time
rebuild of derived work.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.3.2 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.3.2/docs/public-source/install.md#start-alphalattice-032). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.3.2. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.3.0

**Historical: 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 to 0.3.1.**

0.3.1 opens a 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for any of them. An existing workspace keeps the method it was made with, and
its next daily update runs as before. The first daily update after an upgrade may need a one-time
rebuild of derived work.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.3.1 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.3.1/docs/public-source/install.md#start-alphalattice-031). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.3.1. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.16

**Historical: 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 to 0.3.0.**

0.3.0 opens a 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for any of them. An existing workspace keeps the method it was made with, and
its next daily update runs as before. The first daily update after an upgrade may need a one-time
rebuild of derived work.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.3.0 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.3.0/docs/public-source/install.md#start-alphalattice-030). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.3.0. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.15.2

**Historical: 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 to 0.2.16.**

0.2.16 opens a 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for any of them. An existing workspace keeps the method it was made with, and
its next daily update runs as before. The first daily update after an upgrade may need a one-time
rebuild of derived work.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.2.16 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.2.16/docs/public-source/install.md#start-alphalattice-0216). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.2.16. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.15.1

**Historical: 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 to 0.2.15.2.**

0.2.15.2 opens a 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for any of them.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.2.15.2 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.2.15.2/docs/public-source/install.md#start-alphalattice-02152). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.2.15.2. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.15

**Historical: 0.2.15, 0.2.14 or 0.2.13 to 0.2.15.1.**

0.2.15.1 opens a 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for any of them.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.2.15.1 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.2.15.1/docs/public-source/install.md#start-alphalattice-02151). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.2.15.1. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.14

**Historical: 0.2.14 or 0.2.13 to 0.2.15.**

0.2.15 opens a 0.2.14 or 0.2.13 data root and research workspace in place.
Use these steps for either version.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.2.15 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.2.15/docs/public-source/install.md#start-alphalattice-0215). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.2.15. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.13

**Historical: 0.2.13 or 0.2.12 to 0.2.14.**

0.2.14 opens a 0.2.13 or 0.2.12 data root and research workspace in place.
Use these steps for either version.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.2.14 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.2.14/docs/public-source/install.md#start-alphalattice-0214). Keep the wheel,
   requirements and overrides from that command. In PowerShell, replace
   `Join-Path $PWD.Path 'alphalattice-data'` with the quoted absolute path of
   your data root. In Bash, replace `"$PWD/alphalattice-data"` with the quoted
   data-root path. In either shell, replace `./alphalattice-workspace` with the
   quoted absolute path of your workspace. Run the whole line with those
   substitutions and keep its launcher prefix for later commands.

   For a source checkout, follow [Source checkout](#source-checkout) to update
   to 0.2.14. Start it with the updated checkout's launcher on the same data
   root and workspace.

## Upgrade from 0.2.12

**Historical: 0.2.12 or 0.2.11 to 0.2.13.**

0.2.13 opens a 0.2.12 or 0.2.11 data root and research workspace in place.
Use these steps for either version.

1. Back up your agent project's `.alphalattice/user/` folder and record the
   absolute paths of your data root and workspace.
2. Run `host stop` through the existing release's launcher with those paths.
   For an isolated wheel, keep the old `uvx` prefix and replace `serve` and its
   options with `host stop`. Wait for the Host to release the workspace.
3. For a wheel, copy the 0.2.13 command for your shell from
   [Install and start](https://github.com/xinglin-li/alphalattice/blob/v0.2.13/docs/public-source/install.md#start-alphalattice-0213). Keep the wheel,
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
0.3.3 from a pre-0.2.10 release, keep the earlier data root, workspace and
backups together with the original release for reads and restores.

1. Back up your project's `.alphalattice/user/` and record the earlier workspace
   and data-root paths. If replacing a running installation, use its existing
   launcher and those paths to run `host stop`. Wait for the Host to release
   its workspace.
2. Choose a fresh data root and a new workspace. For a wheel, take your shell's
   pinned 0.3.3 launcher from [Install and start](install.md#start-alphalattice-033).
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
and the [operating reference](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md)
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

   The Host gives Tasks 30 seconds to reach a safe point and keeps completed work. While it stops, its
   reply lists any Tasks still settling. See [what happens when the
   shutdown window runs out](cli.md#background-host-residency) and wait until
   the Host has released the workspace before replacing the installation.

## Source checkout

From your existing checkout's root, get the new source:

```powershell
git pull
```

To select a particular release, use `git checkout <release-tag>` with its
published tag. Then follow the locked sync, doctor, and configuration steps in
[First run from a source checkout](getting-started.md#first-run-from-a-source-checkout)
through step 4. Continue with your saved workspace below.

## Release wheel

Download the replacement wheel to a separate installation directory. Replace
`<version>` with its version. Set `--python` to the series that wheel declares:
3.14 for this version. Extract the requirements and
resolver overrides from that same wheel. The replacement command uses
`--force` to replace the existing tool installation.

```powershell
python -c "from zipfile import ZipFile; from pathlib import Path; wheel = ZipFile('alphalattice-<version>-py3-none-any.whl'); Path('alphalattice-runtime-requirements.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-requirements.txt')); Path('alphalattice-runtime-overrides.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-overrides.txt'))"
uv tool install --force --compile-bytecode --python 3.14 ./alphalattice-<version>-py3-none-any.whl --with-requirements alphalattice-runtime-requirements.txt --constraints alphalattice-runtime-requirements.txt --overrides alphalattice-runtime-overrides.txt
```

To switch between the wheel and checkout methods, first run
`uv tool uninstall alphalattice`. Follow the doctor and configuration steps
under [Release wheel](getting-started.md#release-wheel) with your existing
agent project, then continue with your saved workspace below.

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
names that family; the Host does not serve a partial upgrade. Repair the named problem before starting again. A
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
with the command, what you expected, the refusal and the reviewed report. The
agent asks your permission before it sends it; the command itself only writes the file. The [reporting procedure](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md#report-a-problem)
describes the report and its issue link.
