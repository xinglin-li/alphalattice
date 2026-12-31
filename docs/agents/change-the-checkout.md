# Change the checkout

## Where a change goes

Author strategy and model files in the workspace. Use a source checkout for runtime or
Feature-kernel changes.

In a checkout, find the place in `docs/public-source/where-a-change-goes.md`, change it and run its
check.

For a custom factor through the installed plugin interface, follow the [`references/research-contract.md`](../../.agents/skills/alphalattice-research/references/research-contract.md).

After checkout sync (`uv sync --locked --all-extras`), run `uv run python -m
alphalattice.interface.local_application.native_setup doctor`.
