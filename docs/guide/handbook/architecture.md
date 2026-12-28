# AlphaLattice architecture
Last checked: 2026-12-28 against 0.3.3 at develop `92931ecdad2b8684efcf76f305608dbb3f691273`

The Local Web and the CLI go through the same owners for calculation, permissions, Tasks and publication. External Claude Code or Codex agents interpret evidence and propose choices; a role card adds no authority. The [agent guide](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md) owns the research steps and [choices that need you](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md#what-only-a-person-decides).

## Research owners

Preparation publishes its inputs, each under its own identity. Alpha, Risk and Portfolio are separate research owners: Portfolio reads the inputs it declares, and the committee reviews the selected book. Reports are research evidence, never orders.

Feature definitions are catalog data. The formula kernel parses bounded expressions, canonicalizes them and checks support and scale. Preprocessing owns the cross-sectional transforms. After an eligible daily definition is activated, the next data update builds the daily catalog. Sector-return leaves remain research-only until daily inputs are admitted. See [formula factors](formula-factors.md).

## History and records

Panels keep membership and Sector history; a refresh changes only the sessions from its effective date. [Temporal statements](temporal-statements.md) say which windows a result evaluates, which history it reads and how unknown cases are treated.

Each declaration is checked against its typed schema before a plan is made or run. Each installed owner supplies its methods and the options it supports. Task Control owns admission, progress, cancellation and recovery. Goals link attributed Tasks to exact product reads. Agents run in their native hosts.

Raw data and Features stay in local stores; immutable arrays are stored as content-addressed artifacts. After a data cutover, a cleanup step makes Panel availability agree with the files on disk. A missing data set, pack, permit or artifact produces a refusal.
