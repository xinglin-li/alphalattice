# Upgrading AlphaLattice
Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

## Upgrade to 0.3.3.1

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

    A workspace made by 0.2.10 or later remembers its data folder. For an older one, give the same
    data folder as before with `--data-root <data-folder>`.

If you use Claude Code or Codex with the plugin, the plugin installs its own copy: open `/plugin`
and update AlphaLattice there, or in Codex run `codex plugin add alphalattice@alphalattice-tools`
again. Then open a new session in the same folder.

## Before you upgrade

1. Back up your agent project's `.alphalattice/user/` folder to a place outside the installation.
   It holds your lessons, corrections and local notes for the agent. Releases do not overwrite it.
2. Write down the full path of your research workspace and of your data folder. A short path can
   point at a different folder after you change where things live.
3. Stop AlphaLattice, as in step 2 above. AlphaLattice gives its running work 30 seconds to reach a
   safe point and keeps what it has finished. Wait until its terminal has closed or the stop command
   says it has released the workspace, and only then replace the installation.

## Continue your daily update

Start AlphaLattice again on the workspace you saved:

```powershell
alphalattice --workspace "<existing-workspace-path>" serve --no-browser --detach
```

If startup asks for a terminal of your own, run the command it offers once there and tell the agent
to continue. Open the printed Workbench link in your coding app's built-in browser. In the same agent
project, ask for your next daily update as usual, for example `Positions for <next session>, reviewed.`

The first daily update after an upgrade may need a one-time rebuild of derived work. Let it finish;
later updates reuse that work. Your earlier goals, reports and research stay in the workspace.

## If a command refuses

Read its explanation and follow its next step. If the problem remains, write a report to a new
file in your workspace:

```powershell
alphalattice problem report --output "<workspace>/output/<session>/report.json"
```

Review the whole report before you share it, then [open an issue on GitHub](https://github.com/xinglin-li/alphalattice/issues)
with the command, what you expected, the refusal and the reviewed report. Your agent asks your
permission before it sends anything; the command only writes the file. The
[reporting procedure](../../.agents/skills/alphalattice-research/references/operating.md#report-a-problem)
describes the report and its link.
