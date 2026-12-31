# Maintain data and the workspace
Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

Updates preserve the exact inputs bound by earlier studies. Local Web shows the proposed change, progress and receipt; reusing an exact completed update can return its receipt without another Task. Source terms belong to the [third-party data guide](third-party-and-data.md). The [CLI guide](cli.md) describes commands and continuations. The [research-agent guide](../../AGENTS.md#what-only-a-person-decides) lists choices that need you.

## Where data live

<!-- data-places:start -->
| Place | What it holds |
|---|---|
| Machine data root | The event log, DuckLake tables and files named by content |
| Workspace database | Tables the workspace still writes locally |
| Workspace folder | Local records and your strategies, models and outputs |
| Separate folders in the data root | The libraries a source of your own installed |
| Cache folder, outside the data root | Rebuildable caches |
<!-- data-places:end -->

## Updates and data issues

The Data page in Workbench says how many trading days the prices are behind, how many companies of the list each kind of data covers and to which day, and what each gap changes. A company that is not used is listed with its reason, and one that is opens on its prices, how it was held, each change and why. Beside it stands Daily data health for the latest recorded Daily or the selected update: whether its five checks passed, and by name each one that did not. The Host's update readback carries the same five results. Each result has a stable check ID, a verdict and a failure count when the catalog can be read. The five checks, by ID: `source_freshness`, companies of the list with no price for the requested market session; `not_null`, bars with a missing provider, listing or version key; `unique`, keys with more than one bar recorded under them; `accepted_values`, corporate actions of an unknown kind on that date; and `relationships`, bars whose listing is not in the catalog. Unavailable results have no count. The results are advisory and leave the Daily's published inputs and positions intact.

Adding or retiring another strategy leaves this one's schedule running. An unfinished update keeps its own plan. Where an earlier one of this strategy is still open, Overview names it: once it is finished or cancelled, the newest day that is due runs. A provider deferral keeps what was fetched and says when the update can resume and by which request. The offered continuation resumes that update; preparation has its own confirmation path. Timeouts or unreadable responses can instead leave failed listings and issues requiring review. Earlier published inputs remain available.

Issue records show evidence, permitted choices and their effects. A preview binds the exact case, evidence and choice; confirmation cannot enlarge its scope. First-use decisions follow the guide's delegation. In every data or research update, one you start yourself included, the workspace's declared rule decides the run's data cases within its limits, 10 cases and 2% of the listings unless you set others, and the record keeps each fault, the option applied and its effect. Beyond the bound the case waits for your agent, which may confirm an offered option for a company you do not hold. You are asked when the choice changes a company you hold.

A doubtful price leaves out its own company, and the day goes on for the others. It stops, and says why, only where what is left covers too little of the list or leaves a Sector with too few companies. A fault the rule settled is not shown as a problem on a page, in a report or in an answer. When a fault means a company was sold, kept without a new judgement or left out of the choice that day, one sentence names the company and what was done. A person's `issue delegate` grants a bounded automation continuation, and `issue revoke` withdraws it. The continuation must match its grant. A large price move alone does not establish source corruption.

A rule decision holds for the same anomaly while the rule's fresh choice still agrees; a changed fresh choice is recorded as a new decision. A person's later decision on that anomaly ends the rule's hold, and a released quarantine no longer holds it. Issue readbacks and the record of the goal, or of the update itself when no goal admitted it, keep the rule, its identity and whether the decision was held, changed or escalated. [Privacy](privacy.md#workspace-network-and-consent) explains continuing network permission and its per-step disclosure.

Maintenance follows exchange sessions and settlement policy; recent provider bars may still be provisional. A completed download alone does not publish a research input. New Sector observations apply from their effective sessions, preserving published values. A last session read before its source settled it is read again and replaced by the settled one. When a source changes an older price or dividend, the update reads that listing's whole history itself, records the listing in its record, and asks nobody; the price store keeps what each price was before the change. Later temporal statements do not repair an earlier study's point-in-time limitations.

Sessions generated from earlier pinned calendar rules within an admitted workspace remain reference data for historical reads. Their rule origin and version are retained. Recorded source observations keep their own times, and later calendar corrections become visible from their later knowledge time.

The Host periodically rechecks the file digests it keeps for the workspace. The dispatcher starts the check during idle time, including at Host startup. It yields after the current file when a request or Task arrives and publishes its receipt during idle time. The last completed check records how many files it checked, skipped and found different in `runtime/file-trust-scrub.json`. The period defaults to seven days. Set `ALPHALATTICE_FILE_SCRUB_DAYS` to a positive whole number of days to change it. With `ALPHALATTICE_FILE_TRUST=0`, reads hash the files they need and the idle check stays off. After an interrupted scrub or a mismatch, the next Host rechecks file bytes before trusting earlier digests.

To reverse a decision that set aside a company over a price issue, reopen that issue on
**Data**, or use [`issue reopen`](commands.md#issue-reopen). The next data decision can then
consider it again.

## Backup and restore

Restore backups created in the new format of 0.2.10 and later. An earlier generation is
refused with `workspace_backup.generation_before_blake3`, including when selected
by its full saved generation hash. Restore it with its original release.

```powershell
alphalattice backup run --keep 7
alphalattice backup list
alphalattice backup restore --dir workspaces/restored-research
```

Backups hold market revisions and history, audits, Tasks, research programs and evidence, Evidence and CRO records, manifest and Host records outside the workspace. Rebuildable projections are not full duplicates; listed inputs and authority packages carry digests for recapture or reinstall.

Larger dated market tables are stored by calendar month. Each generation names every month it needs, and unchanged months use the same stored object. Restore one of these generations with 0.2.16 or later.

Starting in AlphaLattice 0.3.1, a backup also holds the workspace's prices: daily bars, dividends and splits, exchange sessions, companies, index members and sectors, each with the day it became known and, where it was corrected, what it was before. Restored on a computer that never had them, the workspace has them back; prepare it once before you go on. From a backup made by 0.3.2 or later, a day the workspace lived through then reads as it did there, with the prices known on that day; from an earlier one, a strategy's past days are worked out from the prices as they are known now, corrections included. Prices are kept by the month they became known, so a daily update adds about 5 MB for 500 companies. Backups made before 0.3.1 hold no prices; the restore says so, the next preparation fetches them again, and what was known of them on an earlier day is lost. The first backup after the upgrade takes the prices by itself. Restore a backup that holds prices with 0.3.1 or later. From 0.3.2 on it also holds the prices of the companies you asked about and no list holds, and a workspace that has no list yet is backed up and restored as it stands.

From 0.3.1 on, a backup also holds your own strategies and models, the exact bytes each check passed, and the results they were judged with; a restore puts them back where they stood. A restore says in `own_files` whether the backup holds them: one made before 0.3.1 does not. From 0.3.2 on, a backup holds what each verdict needs to be [worked out again](extending.md#judge-it-beside-its-own-list) on a computer that never saw the workspace, with no network: the prices of the companies that have left a list, and what each factor build read; the restore says so in `past_members`. It also holds the whole research record, each part with its own day: your questions, the ideas and tries, every forecast and what it came to, the conclusions, reviews, lessons and experiences, what you answered, commented and directed, the limits you set, and the days the positions ran forward. `record` and `record_holds` say so in the restore's receipt, counted by kind, and `backup list` says in `record_holds` which generations hold it; `null` is one that does not.
A judgement that was under way stands there as one that was stopped, and is taken up as after any stop. An evidence review that was waiting does not go on there; what it came to is in the record. The first backup after the upgrade stores the prices once more, since each now says when this computer took it in; the days after add as little as before.

From 0.3.3 on, a backup also holds the tables your strategies stand on: the rows of each kept table that a judged strategy, or one at work, reads, with its steps and the day each version was made. A restore with the saved rows and required inputs can reproduce the judgment without network access. A later day can run when its inputs are available and the Host can rebuild the table from its recipe. Rows that several strategies read are stored once. `strategy_tables` says so in the restore's receipt and in `backup list`: how many tables are `held`, and those `left_out` by name with the reason: `NO_STRATEGY`, no strategy reads it; `LET_GO`, its rows were already gone; `PAST_THE_BOUND`, the tables together passed 512 MB, where those of strategies that passed or are at work go first and then the newest; `DAMAGED`, its rows were not as they were kept. The steps of a left-out table that a strategy reads are restored, so ask for the table again under its name to make it. Any other kept table stays on the computer that made it. Restore a backup that holds tables with 0.3.3 or later.

From 0.3.4 on, factor values stand in the machine data root, once for all its workspaces: two that work a value out from the same prices read one copy. A price correction or a split changes what that workspace reads and nothing another one does. A replaced value is removed after seven days, when no workspace and no research input reads it any more. Once a month an update compares fifty stored rows with what it has just worked out; a row that differs is listed under the data issues with its company, day, factor and both values, and the stored value stays in use. A backup holds the factor values the workspace reads and those its research inputs were made with, so a restored strategy reproduces its judgment to the last bit; a day adds that day's rows. The upgrade at the first start brings over the values a workspace already has, once every row has been compared with the old store. Restore a backup that holds factor values with 0.3.4 or later.

The record keeps your words, the folders you worked in and the names of your agents' sessions as they stand, so keep a backup as private as the workspace. A text you had removed from the record is not in the backups made after; those made before, and the copies an upgrade makes of the data root, still hold it until they are pruned.

From 0.3.4 on, your goals, what was said and done under them and a committee's discussion stand in the same record. The keys a committee's members speak with are kept in `machine/private.sqlite` under the data root, and no backup copies that file. In a restored workspace an open committee keeps what was said and closes at its own time; begin another review to hear its members again.

A data update makes a backup too, once it has answered and the Host is idle; no update waits for one. If the Host stops first, `backup list` shows that the backup still waits, and the Host takes it after its next start. A backup that failed is taken again by the next update, which stops and names the cause if it fails again.

On Windows, the default root is `%LOCALAPPDATA%/AlphaLattice/backups/<workspace-id>`; `ALPHALATTICE_BACKUP_ROOT` changes it. Seven generations are retained by default; `backup run --keep <count>` selects another count. Protect this root alongside the workspace. `backup list` and the Workbench's Backups panel show the bytes it holds. A generation that cannot be read, as after a power cut, is named in `backup list` with its reason; the backups after it are made and pruned as before, and while it is there every stored file is kept, since it may be the only one that names it. A backup that was made is reported as made even when an older one could not be removed; `pruning` names why.

An upgrade first backs up the data root itself into `<backup base>/machine` (on Windows, `%LOCALAPPDATA%/AlphaLattice/backups/machine`). Its newest seven generations are kept: each new one, and each `backup run`, removes the older ones, then every pooled file no kept generation names. A folder or file in the repository that links elsewhere, or a kept generation whose manifest cannot be read, stops that clean-up by name before anything is removed; one Host writes or cleans the repository at a time. `backup list` shows them under `machine_backups`, with their root and bytes.

When a workspace's folder is gone, the Host records the workspace as missing and keeps all of it, its results and its backups, however long the folder is away. Reconnect its drive, open the folder again from any place, or restore a backup, and the workspace is active with all it had. After thirty days `storage show` and Workbench's Storage page name the workspace, since when it is missing, its last folder, and the bytes its results and its backups hold; nothing else mentions it. When you clean up storage there or with `storage reclaim`, each one has a question of its own, and only your yes to that question deletes it. The Host then removes the results no other workspace holds at its next start, and the backups when it is idle, after recording how many generations and bytes they held; a removal interrupted is finished later. Releases before 0.2.16 deleted a missing workspace after thirty days without asking. A deletion that no one confirmed is withdrawn at the next collection, and the workspace stands missing while its folder is away. A backup folder for a workspace this data root does not know is never touched.

A copied workspace folder still names the original's data root, so work in it would go into the original's data. A command that would start a Host in the copy is refused with `research_workspace.copy_of_an_open_workspace` before anything is written, while the original folder is still there. The refusal names both folders and prints two commands: one opens the original, and `serve --use-this-copy` makes the copy the workspace, which only the person decides. A read that needs no Host stays allowed and says that the folder is a copy. A copy does not become a separate workspace with its own data; for that, back up the original and restore the backup into a new folder. A renamed or moved folder opens as before.

A data root that differs from the one a workspace records is refused with `research_workspace.data_root_conflict`, whether the command names it with `--data-root` or inherits it from `ALPHALATTICE_DATA_ROOT`. A recorded root that is gone is refused as `research_workspace.data_root_missing`, unless `--data-root` or `ALPHALATTICE_DATA_ROOT` names its replacement; the workspace then moves to it. A folder a restore wrote opens on its recorded root.

Restore targets a new or empty directory and can run without a Host. It builds the workspace whole in a folder beside the target, `.<name>.restoring`, syncs that folder to the disk, then gives it its name in one step. A restore that is stopped leaves the target as it was, never half filled, and the next one clears what the stopped one left. On Windows, a stop or a power cut in the moment of that last step can leave an empty target folder gone; the next restore makes it again. A target that is a volume's own root is refused; name a folder on it. The restored workspace's Tasks move onto the log when a Host first opens it. It uses the newest generation unless `--generation <hash>` selects a whole or unique hash from `backup list`. On another machine, or from another folder, name the generation by its whole hash: the newest and a shortened hash only find generations taken in the same folder. If the original manifest is lost, name its recorded identity with `--workspace-id <id>` and backup root with `--root <path>`.

Every Task of the backup is in the restored folder, so it opens beside the original, after the original is gone, and on another computer. A Task the data root holds already is kept as it stands there and counted once. A folder that 0.3.1 or earlier restored beside the original lacks the Tasks the original's data root held, so it opens only on that data root. Anywhere else it is refused with `data_layer.restored_tasks_missing`, whose `terminal_command` restores the same backup again, whole, into a new folder beside it.

A backup's record says which Feature Panels were built and when, and leaves out which one was in use, since it holds none of their rows.

The restore receipt identifies the generation and limitations, and says in `prices` whether the backup held the lists' prices, and in `asked_prices` whether it held those of the companies you asked about. They enter the data root when a Host first opens the restored workspace; a start that is stopped is finished by the next one. Then run the workspace's preparation once: it works out the Features from those prices and downloads none of them again, and the next data update fetches only the days since. A data root that already holds one of the prices with other content refuses the restore with `data_layer.carried_version_conflict` before anything is written. Where it already knew a price, what it knew stands from that day on, and the backup's prices answer for the days before. The market store is made by the product that restores it; a column of the backup that this product no longer has is left out and named in `columns_left_out`.

From 0.3.1 on, a backup also holds the installed files the workspace opens with: each one its manifest names, such as an installed strategy and the review package. The restore reads the manifest and checks each of them. Where the manifest or a file is missing or is not what it should be, its status is `RESTORED_WITH_FILES_MISSING` and `missing_files` names each file or folder to copy from the same path in the old workspace. A file that has a second name outside the workspace (a hard link), other than the product's own shared records, is not taken unless its name is its own BLAKE3 digest and its bytes match; nor is what stands behind a link that leads out of the workspace: `absent` names the file or the link, in the backup and in the restore; replace it with a copy to have it in the next one. On a computer without the retrieval models, `retrieval_models` gives the one command that installs them.

A backup lists the research inputs and never holds them. A restored workspace binds a new input when it is prepared; an earlier study's input is there only if its data root still holds it. Listed packages may need installation, and a restored workspace may still lack derived values or readable reports.

<a id="machine-data-roots-in-028"></a>

## Machine data-root backups

Machine-root backups keep the admitted data, results, Evidence bodies and index text.
They exclude raw transport, credentials, keychains and process locks. The existing
workspace backup commands remain available.

The data-layer API creates a generation in a separate backup repository and restores
it into a fresh root:

```python
from pathlib import Path

from alphalattice.foundation.data_layer.backup import backup_data_root, restore_data_root

generation = backup_data_root(Path("data-root"), Path("machine-backups"))
restored = restore_data_root(generation, Path("restored-data-root"))
```

Keep the whole backup repository: each generation contains its two SQLite snapshots (the log and the catalog),
file manifest and saved log chain head; its immutable files live in the shared `files/`
pool. Each generation adds only new files to that pool: a hard link to the data root's file where the file system allows one, and a copy when a link is unavailable (another volume, a file system without links, or a read-only file). A restore always writes independent copies.

Each file keeps its owner's recorded content digest when available; otherwise the
generation records a versioned BLAKE3 seal of its bytes. Backup verifies a pool file
before reusing it. Restore verifies the retained bytes and reconciles the file list
against the copied catalog and admitted blob owners before publishing the new root.
A changed file or an incomplete generation is refused by name. A generation whose
file list lacks a digest is refused; use a complete generation.

Online backup copies the log, then the catalog, without holding the
Host writer for the backup's duration. The catalog may contain commits newer than the
copied log. Restore first verifies the saved chain and its catalog references, then runs
the store's existing startup repair to append owed events. It relocates the restored
catalog to the new root, with the files the catalog had scheduled for deletion, so the
restored root's cleanup deletes only inside itself and never in the original's folder;
the restored root backs up like any other. An unverifiable chain, missing file or existing destination is
refused by name; choose an intact generation and a fresh destination.

## Storage

Markets have stable local identifiers. Their MICs are dated names, so changing a
market code preserves the identities of its listings and sessions.

AlphaLattice 0.3.3.1 opens data roots and research workspaces from 0.3.3, 0.3.2, 0.3.1, 0.3.0, 0.2.16, 0.2.15.2,
0.2.15.1, 0.2.15, 0.2.14 and 0.2.13 in place. Follow [Upgrading](upgrading.md#upgrade-to-0331).

A root or
workspace from before the 0.2.10 format change is refused before the Host starts.
The code is `data_layer.schema_mismatch` for an incompatible data root or
`research_workspace.manifest_before_blake3` for a pre-BLAKE3 workspace manifest.
Once this version has moved a workspace's old tables to the data root, earlier
releases refuse that root by the first code. To return to one, restore the backup
the upgrade made before it moved anything.
Keep those stores with the release that created them and start with fresh data
and a new workspace on 0.3.3.1.

Tasks are written to the log in the workspace's data root. Starting in AlphaLattice 0.2.10, a new workspace records that folder and uses it again in a new session. If you set `--data-root` or `ALPHALATTICE_DATA_ROOT`, use the recorded folder while it exists. If the folder is missing, recreate it or pass `--data-root` with the absolute path of its replacement. An older workspace with no recorded root uses your explicit setting, or the machine default when you leave it unset (`%LOCALAPPDATA%/AlphaLattice` on Windows and `$XDG_DATA_HOME/alphalattice` elsewhere). One Host holds a data root at a time. If a second Host reports `data_layer.host_running`, close the other Host or create a separate workspace on its own root. If the Host reports `data_layer.log_unavailable`, restore the data root from its last backup. A model sandbox and a saved-object readback open their copies on a data root of their own, so the copies' Tasks stay out of the machine's history.

Rebuildable caches live outside every workspace and data root, in the user's cache folder: `ALPHALATTICE_CACHE_ROOT` when set, otherwise `%LOCALAPPDATA%/AlphaLatticeCache` on Windows and `$XDG_CACHE_HOME/alphalattice` (by default `~/.cache/alphalattice`) elsewhere. Its `source-identity` folder holds the parsed form of the product's own source that its identities hash, keyed by the exact bytes. The subfolder is keyed by the interpreter's cache tag and the exact canonicaliser bytes. The product adds its own entries there and removes none. Deleting that `source-identity` folder, or any older folder in it, loses nothing; what is needed is rebuilt on the next run. When you set `ALPHALATTICE_CACHE_ROOT`, give it a folder of its own.

A process that must never use these default folders sets `ALPHALATTICE_ROOTS_EXPLICIT=1`. Then an unset `ALPHALATTICE_DATA_ROOT`, `ALPHALATTICE_CACHE_ROOT`, `ALPHALATTICE_BACKUP_ROOT` or `ALPHALATTICE_MODEL_STORE` is refused by name (`config.root_unpinned`) at its first read, instead of falling back to its default folder. A root set to a folder that is missing, a link loop or unreadable is refused the same way (`config.root_unresolvable`), naming the variable and its value; no refusal then names or offers a default folder.

A workspace's market data enters the data root's world when the Host opens it. Its prices, adjusted closes, corporate actions and provider mappings are then read from world, as of the moment of the read. A listing, provider mapping or universe member is known from the start of its valid date in UTC, or from its admission when that date is still ahead, so a first use reads the reference data it has just written; prices and corporate actions are known at their session's close. Provider mappings retain their source's lifecycle state: a delisted interval reads as active before its closing date and delisted from that date on. Universe manifests and membership also enter the data root and are read the same way. World answers only from the tables it holds; a table it does not hold yet answers empty. A research input bound in the Host fixes what its research may see, as a selection recorded in the log: its market values are read as world held them when it was bound, so a later correction does not move what a bound input reads. An input bound with no selection, outside a Host or while world did not hold the workspace's tables, reads its own copy. A Panel's sector map is worked out each time it is asked for, from what the workspace's list took and the answers world holds, and checked against the map's own identity, so a later answer does not move it. No file is written of it. A map that an earlier version saved in a file is still read from that file. A map that can be neither worked out nor found in such a file is refused as `feature_closure.sector_map_capture_failed`.

For a prepared workspace, put recorded bars in its `market-bars/` folder before starting the Host to select the local-file adapter for that workspace. Store one UTF-8 JSON file per provider symbol, such as `SPY.json`. Each file has `schema` set to `alphalattice.market-bars.v1`, `provider` set to the data source named by the workspace's market profile, and a `bars` array. Each row has a unique ISO `session_date` and numeric or null `open`, `high`, `low`, `close`, `volume`, `split_ratio`, `cash_dividend`, and `capital_gain` fields. Supply `adjusted_close` when the recorded source provided it. Use the profile's price basis. The adapter reads local files for bars, actions and adjusted closes, including both endpoints of the requested session range. A missing or invalid file is reported by the adapter. Daily reads keep the workspace's admission and knowledge-time rules.

Research inputs, the market database and Panel files a study is bound to, are kept once per machine under the data root and read through each workspace's view of them; equal files are kept once whichever workspaces bind them, and a binding's files go only after the last workspace that binds it is deleted. An input holds what a study and a training read: the market index, the lists, mappings and quality records, and the Panel; the factor values it was made with stay in the data root for as long as a workspace holds the input. Its tables carry no keys, since nothing writes to it. An input made by an earlier version is read as it was made. A 0.2.7 workspace's copies under `research-inputs/` are kept there at its first open, read back equal, and removed only after a machine backup holds them and reads them back equal; its publication records stay in the workspace. Storage clean-up neither pins nor removes research inputs; `alphalattice input list` shows them.

A workspace copy carries the catalog-backed Feature Panel parts named by its research inputs under `runtime/carried-results/`. On the receiving machine, the Host verifies those parts and reuses any matching admission before it opens the bindings.

Execution outcomes are kept in the machine's data-root catalog and read from it. At the first 0.2.8 start the upgrade copies each workspace's outcome files into the catalog and leaves the files in place; newly published outcomes have catalog bodies only. A workspace copy, a model sandbox's or a saved-object readback's, carries the workspace's execution outcomes and Portfolio results under `runtime/carried-results/`, and the Host that opens the copy admits them onto its own data root's catalog before it reads them. Each carried result is admitted only when its rows rebuild the result it names; one that does not is refused by name and stays in the copy. A workspace backup holds the Portfolio ledger's records under `runtime/artifacts/portfolio-strategy-lab/`, which a restored workspace reads its Portfolio results with.

At the first 0.2.8 start, the upgrade copies and verifies Sector development target values, forecast series and evaluation measures in the data-root catalog and leaves their workspace files in place. The retained files are no longer read, and new results are written to the catalog only. Start the workspace's Host before using `scripts/run_sector_research_development.py --publish`. The command sends publication to that Host.

Alpha development publishes its validation and score rows to the data-root catalog
and records candidate summary measures in the log. A workspace on a data root
reads admitted chunks from the catalog. A standalone workspace without a
catalog reads its own files.

The Strategy Lab's numerical lanes are kept once per machine in the data root: each lane's body under `blobs/`, its kind, shape and dtypes in the log, held by every workspace that cites it. Every read checks the body against that profile, and a backup's check proves the bodies again. A lane that differs is refused with `data_layer.array_profile_mismatch` or `data_layer.array_tampered`, and a lane whose body is gone with `data_layer.array_missing`: restore the data root from its last backup. At the first 0.2.8 start the upgrade copies each workspace's lane files into the data root and leaves the files in place as its input; until it has, a workspace reads its lanes from its own files. A lane written after the upgrade has no file.
At the first 0.2.8 start, the upgrade also copies and verifies Alpha's existing array and score bodies in the data root, leaving their workspace files in place as its input. Alpha reads the data root only; the backup is the way back.

Risk models use the catalog's factor covariance, factor loading and specific-risk tables. The upgrade moves published covariance history into exact lower-triangle coordinates.

The data root keeps a result's body (a numerical lane, an execution outcome's rows) while something holds it: each workspace that cites it, or a pin. The Host can collect an unheld body 7 days after it was made, or after its last holder let it go, by default; the results of a missing workspace you said yes to delete go at its next start. Set `ALPHALATTICE_RETENTION_DAYS` to a positive whole number before starting the Host to choose another window. The profile and measures stay in the log.

A model's training set is released once its fit is sealed and no Task still needs the set to score, or once the study it was prepared for has ended. The newest training set of each model recipe stays. By default, the Host can collect the array seven days after its last holder releases it. The set's recipe and hashes stay with the sealed model. Verification can use the sealed fit in place of a collected set and reports how many sets it verified this way (`training_sets_proved_by_their_fit`). The next fit on the same recipe makes the set again. A window of daily observations is also released when no recent update needs it. Prices, filings, frozen observations, scores, models and verdicts stay.

To use a collected body again, produce it again (`data_layer.artifact_held_collected`). Each stored array says what it is for, such as a training set, a score or a document. A command that needs one that was collected answers `data_layer.array_collected` with that use: the array is neither missing nor changed, and the work that made it makes it again. `alphalattice storage show` lists under `kept_arrays` how much disk each use takes on this computer and how much was collected. The log records each removal before the body goes, so an interrupted one only keeps a body longer, and the next start finishes it. No removal runs while a machine backup copies, and the backup holds every body it names: a hard link where one is available, so nothing is written twice and that body's next read proves it again once, and a copy when a link is unavailable.

A workspace's acquired evidence documents enter world too: when the Host opens the workspace, and when an acquisition ends. Each document is held once per machine, its body under the data root's `blobs/`, and the workspace's own copy is only read, never moved. An evidence read takes the version of a document world knew at its selection's cutoff; a document world knew only later is refused as missing for that cutoff. A document world does not hold is read from the workspace's own store. A body world holds but whose blob is gone is refused with `alternative_evidence.world_body_missing`: restore the data root from its last backup.

The data dependencies include engine-matched DuckLake and SQLite scanner binaries. The data-root catalog loads these installed packages without downloading extensions. Workspace connections refuse runtime extension installation or loading. If an installed binary cannot load, the refusal names the repair for your installation. Use `uv sync --locked --extra data` in a checkout, add `--reinstall` after `uvx` when repeating a uvx launch, or use `uv tool install --reinstall` for an installed release. If a Windows wheel reports that the extension path is too long, set `$env:UV_TOOL_DIR = "$env:LOCALAPPDATA\uvt"` in PowerShell before reinstalling the same wheel with its runtime requirements and overrides.

`storage show` describes workspace storage. `task show <task> --section storage`
reports allocated bytes by category for the whole data root, the workspace's
reclaimable bytes, and the startup cleanup of ended Tasks' scratch. Scratch
whose ownership cannot be proved is kept and reported.
`storage reclaim` shows the exact plan and asks for confirmation in a terminal.
Current and rollback Panels and explicitly pinned objects are protected. See the
[CLI reference](cli.md#inspect-and-reclaim-storage) for delegated confirmation.
Local Web and the separate `storage plan` and `storage confirm` commands also
review and apply the exact plan. A workspace whose folder has been missing for over thirty days has a plan and a
question of its own, so a yes to old files never deletes it (see
[Backup and restore](#backup-and-restore)).
