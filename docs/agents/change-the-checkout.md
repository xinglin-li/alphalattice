# Change the checkout

## Where a change goes

Author strategy and model files in the workspace. Use a source checkout for runtime or
Feature-kernel changes.

In a checkout, find the place at
https://alphalattice.dev/docs/guide/handbook/where-a-change-goes/, change it and run its check.

For a custom factor through the installed plugin interface, run `plugin new` and follow
https://alphalattice.dev/docs/guide/handbook/plugins/#the-custom-factor-slot.

After checkout sync (`uv sync --locked --all-extras`), run `uv run python -m
alphalattice.interface.local_application.native_setup doctor`.
