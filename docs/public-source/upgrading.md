# Upgrading AlphaLattice
Last checked: 2027-01-01 against 0.3.4.1 at develop `94651f763dab908aa0530a8dc03ec117baafec1c`

## Upgrade to 0.3.4.1

0.3.4.1 opens the data and the workspace of 0.2.13 or any later release. We upgraded real
workspaces of 0.2.15, 0.3.1 and 0.3.3.1, and every past figure we compared stayed the same. Earlier
releases are in [Upgrading from earlier releases](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md). An existing workspace
keeps the method it was made with, and its next daily update runs as before. The first daily update
after an upgrade may need a one-time rebuild of derived work.

1. [Back up](#before-you-upgrade) your agent project's `.alphalattice/user/` folder, and write down
   the full path of your workspace and of your data folder.
2. Stop the running AlphaLattice: press Ctrl+C in the terminal where `alphalattice serve` runs, or
   run `alphalattice --workspace "<workspace>" host stop`. Wait until it has stopped.
3. Install 0.3.4.1 with the line for your system from the [install page](install.md#in-a-terminal).
   It replaces the older tool. Your folders are not touched.
4. Start your workspace again, from the folder that holds it. Keep the data folder you used before:

    ```text
    alphalattice --workspace "<workspace>" serve
    ```

    A workspace made by 0.2.10 or later remembers its data folder. For an older one, give the same
    data folder as before with `--data-root <data-folder>`.

5. Say yes to the data upgrade. A workspace from before 0.3.4 moves its lists, prices and records into
   the data folder, once, and you are asked first. In an app, your agent tells you in the conversation
   and waits for your answer; the Workbench shows the same on its data upgrade page: what moves, the
   backup it makes before that, and the time and the disk space it takes. Nothing changes until you
   agree, or press **Start data upgrade**, and you may leave it for later. After the upgrade, an earlier release does not open this data. The backup
   made before it is marked to stay on this computer; where the mark fails, the upgrade's answer and
   its page say so. The workspace does nothing else until the upgrade has
   finished.

6. If your agent project was set up with `configure`, renew what it wrote there. The guides, the
   specialists' cards and, on Codex, the line that starts AlphaLattice for your agent stay with the
   version that wrote them until you do. Tell your agent:

    ```text
    Renew AlphaLattice's texts in this project.
    ```

    It renews every file you have not changed. A file you changed stays as it is: the answer names
    it, and puts the current text in `.alphalattice/shipped/` for you to take from. Then open a new
    session in the same folder.

From 0.3.4 on, the first answer of a session says when its project still has the texts of an earlier
version, with the command that renews them. It also says when the line that starts AlphaLattice for
your agent names an earlier version and was changed by you: setup leaves that line alone, so the
answer names the file and what to write there. The Plugins page of the Workbench says the same
beside your app.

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

```text
alphalattice --workspace "<workspace>" serve --no-browser --detach
```

If startup asks for a terminal of your own, run the command it offers once there and tell the agent
to continue. Open the printed Workbench link in your coding app's built-in browser. In the same agent
project, ask for your next daily update as usual, for example `Positions for <next session>, reviewed.`

The first daily update after an upgrade may need a one-time rebuild of derived work. Let it finish;
later updates reuse that work. Your earlier goals, reports and research stay in the workspace.

## If a command refuses

Read its explanation and follow its next step. If the problem remains, write a report to a new
file in your workspace:

```text
alphalattice --workspace "<workspace>" problem report --output "<workspace>/output/report.json"
```

Review the whole report before you share it, then [open an issue on GitHub](https://github.com/xinglin-li/alphalattice/issues)
with the command, what you expected, the refusal and the reviewed report. Your agent asks your
permission before it sends anything; the command only writes the file. The
[reporting procedure](../../.agents/skills/alphalattice-research/references/operating.md#report-a-problem)
describes the report and its link.
