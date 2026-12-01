"""A replay's factor store: the surfaces it produces, admitted in groups of bounded rows."""

from __future__ import annotations

from typing import Final, Protocol

from .decomposition import FactorIdiosyncraticRiskSurface

GROUP_ROWS: Final = 1 << 18
"""The most native factor rows a replay holds for one catalog snapshot: about 73 sessions of 120
listings and 24 factors, some 50 MB of Arrow rows at their admission."""


class GroupAdmission(Protocol):
    """Read a surface by its input identity, and admit one surface, or several as one snapshot."""

    def read(self, input_digest: str) -> FactorIdiosyncraticRiskSurface | None:
        """The verified surface held under this input identity, if any."""
        ...

    def admit(self, surface: FactorIdiosyncraticRiskSurface) -> FactorIdiosyncraticRiskSurface:
        """Admit one surface as its own snapshot; the surface as admitted."""
        ...

    def admit_all(self, surfaces: list[FactorIdiosyncraticRiskSurface]) -> object:
        """Admit the surfaces together, as one catalog snapshot."""
        ...


class GroupedFactorSurfaces:
    """A replay's factor store. Each surface it produces waits in memory, and the held surfaces
    are admitted together once the next would pass the row bound, and the rest at `admit_held`; a
    surface alone past the bound is admitted at once, by itself. A replay stopped before it admits
    nothing more, so a rerun produces those surfaces again. A surface held reads from memory."""

    def __init__(self, catalog: GroupAdmission, rows: int = GROUP_ROWS) -> None:
        """Hold no surface yet; `catalog` reads and admits, each group at most `rows` rows."""
        self._catalog, self._bound = catalog, rows
        self._held: dict[str, FactorIdiosyncraticRiskSurface] = {}
        self._rows = 0

    def read(self, input_digest: str) -> FactorIdiosyncraticRiskSurface | None:
        """The surface held under this input identity, else the catalog's."""
        held = self._held.get(input_digest)
        return held if held is not None else self._catalog.read(input_digest)

    def admit(self, surface: FactorIdiosyncraticRiskSurface) -> FactorIdiosyncraticRiskSurface:
        """Hold a surface for its group's snapshot, or admit it alone when it passes the bound by
        itself; the surface as held or admitted. Admission verifies its content."""
        rows = sum(
            block.size
            for block in (
                surface.factor_covariance,
                surface.exposures,
                surface.idiosyncratic_variance,
            )
        )
        if self._held and self._rows + rows > self._bound:
            self.admit_held()
        if rows > self._bound:
            return self._catalog.admit(surface)
        self._held[surface.producer_identity] = surface
        self._rows += rows
        return surface

    def admit_held(self) -> None:
        """Admit every surface held, as one catalog snapshot."""
        if self._held:
            self._catalog.admit_all(list(self._held.values()))
        self._held.clear()
        self._rows = 0


__all__ = ["GROUP_ROWS", "GroupAdmission", "GroupedFactorSurfaces"]
