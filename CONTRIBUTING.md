# Contributing to AlphaLattice
Date: 2026-10-17

Contributions are open. Pull requests to `main` need the public checks to pass and
the maintainer's review; your first pull request asks you to sign the
[Contributor License Agreement](CLA.md) through CLA Assistant. See
[governance](GOVERNANCE.md) for final authority, contribution credit and maintainer
permissions. Issues labelled `good first issue` are a good place to start.

## Propose a change

Open an issue before starting nontrivial work so the maintainer can confirm its
scope. Describe the problem and proposed change with synthetic or redacted
examples. Report security vulnerabilities privately through [SECURITY.md](SECURITY.md).

On your first pull request, sign the [Contributor License Agreement](CLA.md)
through CLA Assistant. Link the agreed issue, describe the change and include
the check results. The maintainer reviews and decides whether to accept it.

## Verification

Install the locked environment and build Local Web before public verification:

```powershell
uv sync --locked --all-extras
uv sync --locked --project third_party/semgrep
npm ci --prefix scripts/test-shape-tools --ignore-scripts --no-audit --no-fund
uv run python scripts/build_local_web_ui.py --product
uv run python scripts/check_playpen.py --all-python --fast
uv run python scripts/build_local_web_ui.py --product --check
```

The source scanner uses the separate Semgrep lock and runs offline. The clone
check verifies its installed npm packages against the locked archives
in npm's cache. If the installation or cache is missing or changed, rerun the
`npm ci` command above before running the check.

The last two commands are the public checks. The build's `--check` compares
the generated output with its sources and checks JavaScript syntax. Tests do
this at session start and build once when output is missing or stale, including
parallel runs; a build failure fails the run with its error. Node.js must be on
PATH for the syntax check. Test temporary directories must be outside the
checkout, for example:

```powershell
$env:ALPHALATTICE_NETWORK_DISABLED = '1'
uv run python -m pytest tests/integration/product_host/test_local_web_service.py tests/integration/local_application/test_local_web_client.py tests/integration/product_host/test_research_flow_answers.py -n auto -m github --basetemp "$env:TEMP/alphalattice-public-tests"
```

The optional Git pre-commit hook also scans staged changes with gitleaks. Install
the official gitleaks 8.30.1 release for your platform and put `gitleaks` on PATH
before using that hook. The hook verifies the executable against the release;
the same exact-value allowances are used by the public CI secret scan. The hook
also checks declared dependencies with deptry and refuses dependency findings.

Full and real-evidence gates require the maintainer's private checkout and
refuse when its inputs are absent.

## How accepted changes ship

The maintainer imports accepted public pull requests into private development
while retaining the contributor's Git authorship. After the required verification,
the maintainer exports each shipped change to this repository and publishes
releases. The public pull request remains the record of the contribution.
