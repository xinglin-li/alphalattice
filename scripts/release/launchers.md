# Launch lines for the release's machines

Read by `scripts/release/install_smoke.py`, `release_boot.py` and the CI workflow, not by a
person. The install page for people names `scripts/install/install.ps1` and `install.sh`
instead; these pinned lines are what the release tests run. Each fenced block keeps its
shell's name on the first line.

## Install from PyPI

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.4.1 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.4.1 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## Install from a downloaded release folder

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from ./alphalattice-0.3.4.1-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from ./alphalattice-0.3.4.1-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## Doctor

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.4.1 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.4.1 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.4.1/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## Check the first request of each measured app

From the clean checkout of the release under test, run:

```console
python -m scripts.release.agent_app_first_request --kit <kit-directory> --out <new-report-directory>
```

Include the wheel built from this checkout, its two runtime files, and the pinned
Windows OpenCode executable. When building the kit, record the wheel's source SHA
as `source_commit` in `release.json` and its checksum in `SHA256SUMS`. The command
checks the source SHA against the current checkout and verifies the wheel and
runtime files before it starts an app.

Keep the first answer requests captured for this release in the kit's
`requests` folder. The filenames are `codex.json`, `orca-codex.json`,
`claude-code.json`, `deepseek-harness.json` and `deepseek-harness-mcp.json`.
Use isolated project setups and a loopback model recorder. The check reads the
guide and product tool names these requests held, then starts the pinned
OpenCode with its own loopback recorder to measure when the tool list arrived.
The report records tool names and timing. The nightly replays the retained
first-request evidence from the repository without starting apps.
