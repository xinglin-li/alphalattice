"""An agent Session's goal: opening, binding, naming and the first use's delegation."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import (
    Any,
)
from uuid import UUID

from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _PortfolioOperationsCore,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.publication.goals import (
    session_work_declaration,
)
from alphalattice.control.workspace_runtime.mutation_gate import (
    GateBusy,
)
from alphalattice.control.workspace_runtime.network_access import (
    network_access,
    set_network_access,
)
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    REVOKED,
    EvidenceSourceConsent,
    evidence_source_consent,
    record_evidence_source_consent,
)
from alphalattice.interface.local_application.cli_contract import (
    BINDING_NOTICE,
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.goals import (
    DAILY_NETWORK_ASKS,
    GOAL_DELEGATIONS,
    Goal,
    by_goal_delegation,
    goal_delegation,
)
from alphalattice.interface.local_application.native_bridge import (
    HOSTS,
    NativeBridgeError,
    NativeResearchBinding,
    autobind_root,
    file_bound_fact,
    session_project,
)
from alphalattice.interface.local_application.native_setup import (
    admitted_session_project,
    autobind_session,
    older_texts_said,
    unbound,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.kernel.execution import execution_port
from alphalattice.kernel.files import resolved_path


class PortfolioOperationsSessions(_PortfolioOperationsCore):
    """An agent Session's goal: opening, binding, naming and the first use's delegation."""

    __slots__ = ()

    def _open_session_goal(
        self,
        operation: str,
        provenance: RequestProvenance | None,
        sentence: str | None = None,
    ) -> Goal | None:
        """Open a goal for an identified Session's first research request when it holds none, with
        the person's `sentence` where that request brings it.

        Under the person's hands-off rule the work is recorded from the first call: the goal
        names the request that began it, and the Session holds it as `goal open` would. The
        Session may open its own goal, the person's sentence for a first use, to replace it.
        Nothing here refuses the request (AUTOBIND).
        """
        assert provenance is not None and provenance.vendor is not None
        try:
            opened = self.goals.operate(
                PortfolioResearchOperationRequest(
                    operation="GOAL_OPEN",
                    goal_declaration=session_work_declaration(operation, provenance.vendor),
                    person_sentence=sentence,
                ),
                "EXTERNAL_AUTOMATION",
                provenance,
            )
            status = opened.get("status")
            if status not in {"GOAL_SAVED", "REUSED_EXACT"}:
                return None
            goal_id = UUID(str(opened["goal_id"]))
            if status == "GOAL_SAVED":
                self.goals.store.attribute(goal_id, {"goal_origin": "SESSION_WORK"})
            return self.goals.store.head(goal_id)
        except Exception:
            return None

    def _autobind(self, provenance: RequestProvenance | None, goal: Goal | None = None) -> None:
        """Bind the Session a request names, once, when nothing binds it to this workspace.

        A Session is bound by working: its bound fact names it in Team and its Goal from the
        first call; a Codex child binds its lead. The answer of the request that bound it says how,
        and no later one repeats it (AUTOBIND).
        """
        if provenance is None or provenance.vendor not in HOSTS or not provenance.session:
            return
        key = (provenance.vendor, provenance.session)
        workspace = Path(self.workspace_session.workspace)
        if key in self.autobound:
            return
        self.autobound.add(key)
        self._bind_once(key, workspace, goal)
        if key in self.autobound:
            self._say_older_texts(key, workspace)

    def _say_older_texts(self, key: tuple[str, str], workspace: Path) -> None:
        """Say on this answer, the Session's first here, that its project's texts are of an
        earlier release, with the command that renews them. Nothing here refuses the request."""
        with suppress(Exception):
            found = self._session_binding(key, workspace)
            project = None if found is None else found[0]
            if project is None or project == autobind_root(workspace):
                project = session_project(workspace.resolve(), key[0])
            if (said := older_texts_said(project, key[0])) is not None:
                held = BINDING_NOTICE.get() or {"status": "BOUND"}
                BINDING_NOTICE.set({**held, "project_texts": said})

    def _bind_once(self, key: tuple[str, str], workspace: Path, goal: Goal | None) -> None:
        """Bind one Session that nothing binds yet (`_autobind`)."""
        try:
            if self._served(key, workspace):
                return
            above = None
            with suppress(NativeBridgeError):
                above = session_project(workspace.resolve(), key[0])
            root, lead = autobind_session(workspace, *key, project=above)
            if above is not None:
                self.native_projects.add(above)
            self.autobound.add((key[0], lead))
            binding = NativeResearchBinding.read(root, session=(key[0], lead))
            observer = self.observer
            if binding is not None and observer is not None:
                file_bound_fact(
                    root,
                    binding,
                    at=self.dispatcher.clock(),
                    publish=lambda document: self.declare_event(observer, document),
                    goal_hash=None if goal is None else goal.goal_hash,
                )
                if goal is not None:
                    self.goals_named.add((*key, str(goal.goal_id)))
        except GateBusy:  # nothing was filed: the Session's next request binds it
            self.autobound.discard(key)
            return
        except Exception as error:
            unbound(error)
            return
        if self.read_native_usage is not None:
            execution_port().process_threads("native-usage", workers=1).submit_latest(
                workspace, self.read_native_usage
            )

    def _name_goal(self, provenance: RequestProvenance | None, goal: Goal | None) -> None:
        """File, once, the goal a bound Session holds, so its Sessions row reads it.

        A goal the Host opened for the Session, or one it opened or took itself, is named by
        the same product fact as its binding; the Session never has to declare it. Any
        failure leaves the request as it is.
        """
        observer = self.observer
        if (
            observer is None
            or provenance is None
            or provenance.vendor not in HOSTS
            or not provenance.session
            or goal is None
        ):
            return
        with suppress(Exception):
            key = (provenance.vendor, provenance.session, str(goal.goal_id))
            if key in self.goals_named:
                return
            self.goals_named.add(key)
            workspace = Path(self.workspace_session.workspace)
            found = self._session_binding((provenance.vendor, provenance.session), workspace)
            if found is not None:
                try:
                    file_bound_fact(
                        *found,
                        at=self.dispatcher.clock(),
                        publish=lambda document: self.declare_event(observer, document),
                        goal_hash=goal.goal_hash,
                    )
                except GateBusy:  # nothing was filed: the next request names it
                    self.goals_named.discard(key)

    def _session_binding(
        self, session: tuple[str, str], workspace: Path
    ) -> tuple[Path, NativeResearchBinding] | None:
        """This exact Session's binding of this workspace, wherever it is kept.

        The configured project above the workspace, a project this Host admitted, or the
        workspace's own folder where the Host bound the Session itself (AUTOBIND).
        """
        projects: list[Path] = []
        with suppress(NativeBridgeError):
            above = session_project(workspace.resolve(), session[0])
            admitted_session_project(workspace, above, session[0])
            projects.append(above)
        projects.extend(sorted(self.native_projects))
        projects.append(autobind_root(workspace))
        for project in projects:
            with suppress(NativeBridgeError, OSError):
                binding = NativeResearchBinding.read(project, session=session)
                if binding is not None and resolved_path(binding.workspace) == resolved_path(
                    workspace
                ):
                    return project, binding
        return None

    def _served(self, session: tuple[str, str], workspace: Path) -> bool:
        """Whether a binding of this Session, or of its lead, already serves this workspace."""
        projects = {autobind_root(workspace), *self.native_projects}
        with suppress(NativeBridgeError):
            projects.add(session_project(workspace.resolve(), session[0]))
        return any(
            resolved_path(binding.workspace) == resolved_path(workspace) and binding.serves(session)
            for project in projects
            for binding in NativeResearchBinding.bindings(project)
        )

    @staticmethod
    def _relay(said: Any) -> dict[str, Any]:
        """Who relayed the person's yes, their words and question (OP23)."""
        provenance = REQUEST_PROVENANCE.get()
        if provenance is None or not provenance.relayed or said is None:
            return {}
        return {"relayed": (f"{provenance.vendor}:{provenance.session}", said.words, said.question)}

    def _answered_with(self, said: Any) -> dict[str, Any]:
        """The issued question a network setting answers, in the words it was asked, with who
        relayed the yes, if one did: the setting's own record then says it was answered."""
        provenance = REQUEST_PROVENANCE.get()
        answers = None if provenance is None else provenance.answers
        issued = None if answers is None else self.goals.store.decisions.issued_question(answers)
        asked = {} if issued is None else {"asked": str(issued[1]["words"])}
        if relay := self._relay(said):
            by, words, question = relay["relayed"]
            return {"relayed": (by, words, asked.get("asked", question))}
        return asked

    def _network(self) -> dict[str, Any]:
        """The workspace's network control and the Host's clock it is read on."""
        return {"workspace": self.workspace_session.workspace, "now": self.dispatcher.clock()}

    def _source_consent(self) -> EvidenceSourceConsent:
        """The workspace's SEC consent, with the person's daily yes recorded as theirs.

        The daily question asks for the network and the default SEC budget in one line, so its yes
        is both, whether or not the agent also relays the consent's own request. It leaves a
        consent the person gave as it is, and a stop said after it stands.
        """
        workspace = self.workspace_session.workspace
        current = evidence_source_consent(workspace)
        # The person's own setting, read past an offline switch that only holds the network now.
        access = network_access(**self._network(), environment={})
        said = access.set_by or {}
        if not access.allowed or said.get("asked") not in DAILY_NETWORK_ASKS:
            return current
        if current.actor == REVOKED:
            stopped = current.granted_at
            if stopped is None or datetime.fromisoformat(stopped) >= datetime.fromisoformat(
                said["at"]
            ):
                return current
        elif current.actor != "DEFAULT" and not by_goal_delegation(current.actor):
            return current
        yes = replace(DEFAULT_SOURCE_CONSENT, actor="HUMAN", granted_at=said["at"])
        return record_evidence_source_consent(workspace, yes)

    def _delegating_goal(self) -> Goal | None:
        """The goal whose delegation this request runs under, if any."""
        provenance = REQUEST_PROVENANCE.get()
        if provenance is None or provenance.delegation is None or provenance.goal_id is None:
            return None
        return self.goals.store.head(UUID(provenance.goal_id))

    def _settle_first_use(self, goal: Goal | None) -> None:
        """Close what a goal's delegation opened, once that first use or trial is over, and have
        the schedule read whether the person's yes is now its to take.

        Its end is by submission, abandonment or its hours passing.
        """
        if (
            goal is None
            or goal.declaration.kind not in GOAL_DELEGATIONS
            or self.goals.delegated_steps(goal)
        ):
            return
        self.close_delegation(goal)
        if self._automation is not None:
            self._automation.follow_soon()

    def close_delegation(self, goal: Goal) -> None:
        """Close the network a goal's delegation opened, once that goal is over.

        The goal grants nothing after its end: what its delegation opened is closed, recorded in
        its ledger, and the source consent it gave goes back to none.
        """
        delegation = goal_delegation(goal.declaration.kind, goal.goal_id)
        # The review road the Host started for it stops with it; an ended road stays as it ended.
        for entry in self.goals.store.attributed(goal.goal_id):
            if road := entry.get("review_road"):
                self.roads.cancel_when_free(str(road))
        workspace = self.workspace_session.workspace
        if evidence_source_consent(workspace).actor == delegation:
            record_evidence_source_consent(workspace, DEFAULT_SOURCE_CONSENT)
        if not self.goals.network_left_open(goal):
            return
        # Only a setting the delegation still holds is undone: a person who set the network
        # since keeps theirs.
        held = network_access(**self._network()).set_by
        if held is None or held.get("delegation") != delegation:
            return
        set_network_access(
            **self._network(),
            enabled=False,
            delegation=delegation,
            until=self.goals.delegation_ends(goal),
        )
        self.goals.store.attribute(
            goal.goal_id,
            {
                "recorded_at": self.goals.clock().isoformat(),
                "operation": "NETWORK_ACCESS_SET",
                "status": "NETWORK_ACCESS",
                "task_id": None,
                "agent_vendor": None,
                "agent_session": None,
                "delegation": delegation,
                "network_enabled": False,
            },
        )
