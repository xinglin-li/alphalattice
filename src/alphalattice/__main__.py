"""The `alphalattice` command, as `python -m alphalattice`."""

import sys

from alphalattice.control.product_host.composition.entry import main

if __name__ == "__main__":
    sys.exit(main())
