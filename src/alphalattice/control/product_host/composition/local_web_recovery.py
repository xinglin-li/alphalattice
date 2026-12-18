"""Name the command that recovers each owed Task kind for the local Web session.

Only the owed kind's command is constructed, and only its module imported, on first use.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import TYPE_CHECKING

from alphalattice.control.product_host.composition.task_kinds import (
    FEATURE_BUILD_TASK_KIND,
    MODEL_TRAINING_INPUT_TASK_KIND,
    RESEARCH_STRATEGY_TASK_KIND,
    WORKSPACE_DATA_UPDATE_TASK_KIND,
    WORKSPACE_PREPARATION_TASK_KIND,
)
from alphalattice.interface.local_application.dispatcher import (
    LocalApplicationCommand,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )


class _RecoveryCommands(Mapping[str, LocalApplicationCommand]):
    """Restore ownership by kind without constructing a command for settled Tasks."""

    def __init__(
        self,
        factories: dict[str, Callable[[], LocalApplicationCommand]],
        verified: dict[str, LocalApplicationCommand],
    ) -> None:
        self._factories = factories
        self._issued = verified
        self._kinds = dict.fromkeys((*factories, *verified))

    def __contains__(self, kind: object) -> bool:
        return kind in self._kinds

    def __iter__(self) -> Iterator[str]:
        return iter(self._kinds)

    def __len__(self) -> int:
        return len(self._kinds)

    def __getitem__(self, kind: str) -> LocalApplicationCommand:
        try:
            return self._issued[kind]
        except KeyError:
            command = self._factories[kind]()
            self._issued[kind] = command
            return command


def _recovery_command[Owner](
    constructor: Callable[[Owner], LocalApplicationCommand], owner: Owner | None
) -> LocalApplicationCommand:
    assert owner is not None
    return constructor(owner)


def _host_command_recovery(
    operations: PortfolioResearchOperations, kind: str
) -> LocalApplicationCommand:
    """The Host's own command for an owed Task of `kind`; only that kind's module is imported,
    and the command it builds must own that kind."""
    command: LocalApplicationCommand
    if kind == WORKSPACE_PREPARATION_TASK_KIND:
        from ..data_preparation.application import (  # lazy: this kind's recovery
            WorkspacePreparationCommand,
        )

        command = WorkspacePreparationCommand(operations.preparation)
    elif kind == FEATURE_BUILD_TASK_KIND:
        from ..data_preparation.feature_research import (  # lazy: this kind's recovery
            ResearchFeatureBuildCommand,
        )

        command = ResearchFeatureBuildCommand(operations.feature_builds)
    elif kind == MODEL_TRAINING_INPUT_TASK_KIND:
        from ..data_preparation.model_training import (  # lazy: this kind's recovery
            ModelTrainingInputCommand,
        )

        command = ModelTrainingInputCommand(operations.model_training_inputs)
    elif kind == RESEARCH_STRATEGY_TASK_KIND:
        from ..data_preparation.research_strategy import (  # lazy: this kind's recovery
            ResearchStrategyCommand,
        )

        command = ResearchStrategyCommand(operations.research_strategies)
    elif kind == WORKSPACE_DATA_UPDATE_TASK_KIND:
        from ..maintenance.data_update import (  # lazy: this kind's recovery
            WorkspaceDataUpdateCommand,
        )

        command = _recovery_command(WorkspaceDataUpdateCommand, operations.data_update)
    else:
        from ..data_preparation.input_capture import (  # lazy: this kind's recovery
            ResearchInputCaptureCommand,
        )

        command = ResearchInputCaptureCommand(operations.input_capture)
    assert command.command_kind == kind  # task_kinds names the kind its command owns
    return command


def _portfolio_recovery(
    operations: PortfolioResearchOperations, kind: str
) -> LocalApplicationCommand:

    from . import (  # lazy: only owed Portfolio work opens the family's recovery commands.
        portfolio_operations,
    )

    return portfolio_operations.recovery_command(operations, kind)


def _experiment_recovery(operations: PortfolioResearchOperations) -> LocalApplicationCommand:

    # Only this recovery command needs its owner's adapter.
    from .research_experiments import (  # lazy: on use
        ResearchExperimentCommand,
    )

    return ResearchExperimentCommand(operations.experiments)


def _sweep_recovery(operations: PortfolioResearchOperations) -> LocalApplicationCommand:

    from .verification_sweep import (  # lazy: only this recovery command needs its owner's adapter.
        StudyVerificationSweepCommand,
    )

    return StudyVerificationSweepCommand(operations.sweep)


def _evidence_install_recovery(operations: PortfolioResearchOperations) -> LocalApplicationCommand:

    # Only this recovery command needs its owner's adapter.
    from .evidence_authority_setup import (  # lazy: on use
        EvidenceInstallCommand,
    )

    return EvidenceInstallCommand(operations.evidence_install)
