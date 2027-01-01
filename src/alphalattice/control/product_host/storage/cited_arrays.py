"""What the arrays kept before a write named its use are for, by the records that cite them.

The log tells a part by its layout and a kept file by its name (`history.unnamed_arrays`). The
rest are asked of the owners of the records that cite them, once, in the Host's idle time: the
Alpha lifecycle's, and the prepared studies' of the Strategy Lab.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

from alphalattice.foundation.data_layer.array_uses import PORTFOLIO_STUDY, UNKNOWN
from alphalattice.kernel.files import path_spelling, resolved_path


def cited_uses(workspace: Path, digests: Collection[str]) -> dict[str, str]:
    """The use of each of `digests` that a record of the workspace cites. One that none cites is
    `UNKNOWN`, once every record could be read; until then it is left for another time."""
    if not digests:
        return {}
    from ....investment.alpha_research.experiments.lifecycle_authoring import (  # lazy: once
        lifecycle_array_uses,
    )
    from ....investment.portfolio_strategy_lab.policies.lifecycle_research import (  # lazy: once
        study_lanes,
    )

    try:
        uses, whole = lifecycle_array_uses(workspace)
        studies = workspace.resolve() / "artifacts" / "research-strategy-inputs"
        for study in sorted(studies.iterdir()) if studies.is_dir() else ():
            if resolved_path(study) == path_spelling(study):
                lanes, read = study_lanes(study)
                uses.update(dict.fromkeys(lanes, PORTFOLIO_STUDY))
                whole = whole and read
    except OSError:  # a folder that cannot be listed now
        return {}
    rest = dict.fromkeys(digests, UNKNOWN) if whole else {}
    return rest | {digest: use for digest, use in uses.items() if digest in digests}


__all__ = ["cited_uses"]
