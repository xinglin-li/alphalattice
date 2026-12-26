"""Composition root for the standalone native setup command."""

from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS
from alphalattice.interface.local_application import native_setup
from alphalattice.interface.local_application.native_usage import native_host_scope
from alphalattice.interface.local_application.thin_cli import name_the_folders_session


def main() -> int:
    """Run native setup with the verified descriptor from the installed registry."""
    name_the_folders_session()
    with native_host_scope(BUILTIN_NATIVE_HOSTS):
        return native_setup.main()


if __name__ == "__main__":
    raise SystemExit(main())
