"""Every capped client polling owner reaches the shared deadline pause and final read."""

from __future__ import annotations

import ast
from pathlib import Path

from devtools.pipeline.facets import deadline_names


def test_every_capped_client_waiter_has_its_cap_rule_reviewed() -> None:
    """TE12: discover capped owners and polling sleeps, so a new waiter needs class review."""
    path = (
        Path(__file__).resolve().parents[2]
        / "src/alphalattice/interface/local_application/client.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    capped = set()
    sleeps = set()
    calls = {}
    for name, function in functions.items():
        names = {n.id for n in ast.walk(function) if isinstance(n, ast.Name)}
        attributes = {n.attr for n in ast.walk(function) if isinstance(n, ast.Attribute)}
        if "deadline" in names or "max_wait" in attributes:
            capped.add(name)
        calls[name] = {
            n.func.id
            for n in ast.walk(function)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        if "pause" in calls[name] or any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name)
            and n.func.value.id == "time"
            and n.func.attr == "sleep"
            for n in ast.walk(function)
        ):
            sleeps.add(name)
    # Each entry is exercised with a fake clock in test_wait_cap; a new capped owner
    # must join that evidence rather than silently inherit an assumed final read.
    assert capped == {
        "_sleep_before_read",
        "_read_through_restarts",
        "_follow",
        "_wait_for_goal",
        "_wait",
        "_chain",
        "_flow_allowance",
        "_committee_wait",
        "_decision_wait",
        "road_run",
        "_review_steps",
        "_continue_steps",
        "_authorize_bundle_answer",
        "run",
    }, capped
    assert sleeps == {"_sleep_before_read"}, sleeps
    # A Codex wake is sent by the Host from the Task's journal, never by the client. An agent
    # verb's chain (the chained verbs) takes one deadline from its cap in `_chain` and
    # waits only through `_follow`, in its `followed` method, reviewed with the deadline owners.
    # A goal's, a floor's and an asked question's waits wait at the Host (its long poll), each
    # read through restarts.
    # A road's run waits at the Host too (ROAD_RUN's wait_seconds), each read through restarts;
    # the review verbs and the Codex queue check take their one deadline and wait only through it.
    hosted = {"_wait_for_goal", "_committee_wait", "_decision_wait", "road_run"}
    bounded = {
        "_review_steps",
        "_continue_steps",
        "_authorize_bundle_answer",
    }
    # Standalone authorization spends its existing cap on one folder proposal.
    assert {"_flow_allowance", "_review_folder_request"} <= calls["_authorize_bundle_answer"]
    # The CLI's one cap covers _follow and the single storage read after it.
    # test_status_follow checks the remaining budget and the no-read outcomes.
    assert "_follow" in calls["run"]
    # This helper only reads the clock and refuses expired requests.
    assert not calls["_flow_allowance"] & {"pause", "_sleep_before_read", "_read_through_restarts"}
    for name in (
        capped - {"_sleep_before_read", "_wait", "_chain", "_flow_allowance", "run"} - bounded
    ):
        assert ("_sleep_before_read" in calls[name]) != (name in hosted), name
        if name != "_read_through_restarts":
            assert "_read_through_restarts" in calls[name], name
    assert {"_follow", "_wait_for_goal", "_read_through_restarts"} <= calls["_wait"]


def test_every_host_deadline_owner_has_its_wait_or_nonwait_reviewed() -> None:
    """Discover deadline owners in Host/transport/storage, including nested lock waits."""
    base = Path(__file__).resolve().parents[2] / "src/alphalattice"
    found = set()
    for root in (
        "interface/local_application",
        "control/product_host",
        "control/workspace_runtime",
    ):
        for path in (base / root).rglob("*.py"):
            found.update(
                (path.relative_to(base).as_posix(), name)
                for name in deadline_names(path.read_text(encoding="utf-8"))
            )
    client_path = "interface/local_application/client.py"
    reviewed = {
        (client_path, name)
        for name in (
            # Makes every waiter's one deadline (its --max-wait within the hour, or the hour); it
            # does not wait.
            "_deadline",
            # Turns that deadline into the one timeout of a request that does a whole store's work
            # (a backup, a storage clean-up), which `_exchange` spends; it does not wait.
            "_work_wait",
            "_sleep_before_read",
            "_read_through_restarts",
            "_follow",
            "_wait_for_goal",
            "_wait",
            # the chained verbs: one deadline bounds every follow of a verb's Tasks, and each
            # follow takes that deadline as it is.
            "_chain",
            "_flow_allowance",
            "_committee_wait",
            # An asked question's wait has its own two minutes and ends when the page closes.
            "_decision_wait",
            # A road's run reads the Host's ROAD_RUN in bounded waits through restarts until its
            # one deadline; the review verbs make that deadline and give it to it, and the Codex
            # queue check spends it on its one Activity read.
            "road_run",
            "_review_steps",
            # Review continue passes the chain's deadline through to its run and sends.
            # Standalone authorization spends its remainder on one folder proposal.
            "_authorize_bundle_answer",
            # The transport spends one deadline on connect, request and reply.
            "_exchange",
            # Gives its cap to _follow and spends only the remainder on a storage read.
            "run",
        )
    }
    # Status and lock acquisition both re-read after their bounded pause. Joins inspect
    # liveness after the join. Coverage's deadline is an admission expiry, not a waiter.
    reviewed.update(
        {
            # Keyed submission spends one deadline across the bundle, packet and admission turns.
            # The registry lock protects lookup; the per-key wait uses remaining time.
            ("control/product_host/composition/answer_turns.py", "bounded_answer_turn"),
            ("control/product_host/composition/answer_turns.py", "bundle_turn"),
            ("control/product_host/composition/answer_turns.py", "_taken"),
            (
                "control/product_host/composition/evidence_analysis_submit.py",
                "submit_analyst_analysis",
            ),
            ("control/product_host/composition/host_answer_submission.py", "submit_agent_answer"),
            (
                "control/product_host/composition/host_answer_submission.py",
                "submit_evidence_analysis",
            ),
            ("control/product_host/composition/portfolio_operations_plans.py", "_moved_on"),
            # Activation sets one deadline before admission. The legacy reply spends only
            # its remainder on Task status and offers the exact Task read when it expires.
            (
                "control/product_host/composition/portfolio_operations_installs.py",
                "_strategy_activation",
            ),
            (
                "control/product_host/composition/portfolio_operations_installs.py",
                "_activation_legacy_result",
            ),
            # A road call takes one deadline from its wait_seconds, at most waits.CEILING, at its
            # start: a decision waits for the road's lock only until it, and the call then holds
            # on its road's own events until it (`_awaited`); nothing else in a road waits.
            ("control/product_host/composition/roads.py", "run"),
            ("control/product_host/composition/roads.py", "_awaited"),
            # A goal's narrative and a member's floor read wait on their goal's events (and the
            # floor's next moment) within the request's wait_seconds, re-reading each wake.
            ("control/product_host/composition/goals.py", "_narrative_moved"),
            ("control/product_host/composition/committee.py", "read_addressed"),
            # An asked question's read waits on its answer's event within the request's
            # wait_seconds, only while the Workbench is open.
            ("control/product_host/composition/person_answers.py", "question_read"),
            # A detached start spends one deadline on its Host's ready byte, its exit and the
            # serving check, and stops a Host that said neither by it.
            ("control/product_host/serving.py", "_heard_from"),
            ("control/workspace_runtime/database.py", "_acquire"),
            # An access outside the engine waits for a live instance on the one deadline it sets,
            # re-reading the books at each wake, and refuses by name at its end.
            ("control/workspace_runtime/database.py", "_outside"),
            ("control/workspace_runtime/database.py", "wait"),
            # Sets and restores the request's deadline; it does not wait itself.
            ("control/workspace_runtime/mutation_gate.py", "request_deadline"),
            # A foreground hold sets its deadline. The shared acquisition uses the time
            # left for both hold and try_hold, and only background holds wait without it.
            ("control/workspace_runtime/mutation_gate.py", "hold"),
            ("control/workspace_runtime/mutation_gate.py", "_wait_for_writer"),
            ("interface/local_application/dispatcher.py", "close"),
            # The MCP server's tool handler takes one caller deadline, reserves reply time and
            # forwards the remainder through attachment and the Host's event-backed STATUS waits.
            ("interface/local_application/mcp_stdio.py", "_server"),
            ("interface/local_application/mcp_stdio.py", "call_tool"),
            ("interface/local_application/mcp_stdio.py", "_request"),
            # A command run for a server's call: its deadline and arrival are handed to the line,
            # which `within` turns into when its waits and its last request end. The client's
            # `_deadline` and `_exchange` ask what is left; none of these waits.
            ("interface/local_application/mcp_stdio.py", "_command_call"),
            ("interface/local_application/tool_lines.py", "run_line"),
            ("interface/local_application/lead_steps.py", "take"),
            ("interface/local_application/cli_invocation.py", "within"),
            # Prints a step's command for the person, with its call's seconds as its --max-wait.
            ("interface/local_application/lead_steps.py", "_command"),
            ("interface/local_application/mcp_stdio.py", "_wait_task"),
            # Checks the number of seconds a caller gives; it waits for nothing.
            ("interface/local_application/mcp_stdio.py", "_across_fields"),
            # The launcher sets one deadline, then spends its remainder on drain and teardown.
            ("control/product_host/serving.py", "begin_stop"),
            ("control/product_host/serving.py", "stopping"),
            ("control/product_host/serving.py", "_serve"),
            # A failed start uses the same deadline as the attached launcher's final teardown.
            ("control/product_host/composition/local_web_session.py", "start"),
            # Shutdown spends one allowance across its owners. A live owner keeps the lease.
            ("control/product_host/composition/local_web_session.py", "stop"),
            ("control/product_host/composition/local_web_session.py", "_teardown"),
            # A stop past its bound ends its child tree by the same deadline, its census read
            # without waiting, so its end lands within the stop's allowance.
            ("control/product_host/composition/local_web_session.py", "_end_what_still_runs"),
            # The socket constructor and HTTP factory pass along the deadline. Connecting
            # spends its remainder. Retiring an old Host also uses a single deadline.
            ("interface/local_application/thin_cli.py", "__init__"),
            ("interface/local_application/thin_cli.py", "loopback_connection"),
            ("interface/local_application/thin_cli.py", "_connect_by"),
            ("interface/local_application/thin_cli.py", "_retire"),
            # Every endpoint probe spends the shared root observation's remaining time.
            ("interface/local_application/thin_cli.py", "_root_contact"),
            # Both handovers wait on this deadline for the root lease or a named replacement.
            ("interface/local_application/thin_cli.py", "_wait_for_handover"),
            ("interface/local_application/thin_cli.py", "connect_current_host"),
            ("interface/local_application/thin_cli.py", "_after_retirement"),
            ("interface/local_application/thin_cli.py", "_after_handover"),
            # A refused body's drain reads chunks within the socket's timeout and stops, closing
            # the connection, at its own overall deadline; it reads no shared state.
            ("interface/local_application/web.py", "_discard_announced_body"),
            ("interface/local_application/web.py", "join_request_threads"),
            ("interface/local_application/web.py", "stop"),
            (
                "control/product_host/composition/evidence_review_application.py",
                "_refresh_coverage",
            ),
        }
    )
    assert found == reviewed, {
        "unreviewed": sorted(found - reviewed),
        "gone": sorted(reviewed - found),
    }
