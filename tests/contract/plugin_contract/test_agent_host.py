"""The native provider answers typed calls across the registered guarded boundary."""

from __future__ import annotations

import json
import sys
import threading
from dataclasses import replace
from importlib import metadata

import pytest

from alphalattice.capabilities.domain_contracts.adapter_families import declared
from alphalattice.control.product_host.plugins import registry
from alphalattice.control.product_host.plugins.registry import (
    PluginRefused,
    agent_host_profile,
    run_agent_host,
)
from alphalattice.control.task_control.plugin_child import GuardedPlugin
from alphalattice.kernel.door import Decisions
from alphalattice.kernel.identity import integrity_blake3_canonical, integrity_blake3_path
from alphalattice.protocols.plugin_contract.agent_host import (
    Configure,
    Describe,
    HookSettings,
    HostReply,
    NativeOtlpName,
    Normalize,
    Probe,
    RoleTools,
    Session,
    SessionCommand,
    Wake,
    WakeProcessResult,
    WorkspaceDirectories,
)

TEST_SOURCE = "src/alphalattice/protocols/plugin_contract/agent_host.py"
SEAM = "alphalattice.agent_hosts"
IMPLEMENTATIONS = tuple(sorted(declared(SEAM)))
HOST = "claude-code"
PROVIDERS = "alphalattice.control.product_host.plugins."


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
@pytest.mark.parametrize("host", IMPLEMENTATIONS, ids=IMPLEMENTATIONS)
def test_bundled_host_answers_typed_calls_without_importing_its_entry(host: str) -> None:
    profile = agent_host_profile(host)
    session = Session(
        session_id="kept-session", role_header="---\nmodel: sonnet\neffort: medium\n---"
    )
    cases = (
        (Describe(), profile.model_dump(mode="json")),
        (Probe(declaration=True, session_bound=False), {"ready": False}),
        (
            session,
            {
                "session_id": "kept-session",
                "pins": {"role_model": "sonnet", "role_effort": "medium"},
            },
        ),
        (Configure(fields=SessionCommand()), {"argv": list(profile.continuation)}),
        (
            Configure(fields=HookSettings(matchers={"SubagentStart": (None, "^alphalattice_.*$")})),
            {"removed": {"SubagentStart": [1], "SubagentStop": []}},
        ),
        (
            Configure(
                fields=WorkspaceDirectories(admitted=("held", "new"), previously_granted=("held",))
            ),
            {"added": ["new"]},
        ),
        (
            Configure(
                fields=RoleTools(
                    installed="installed",
                    launchers=("bundled",),
                    roles={
                        "role.md": (
                            "---\ntools: Bash(installed bundle submit:*), "
                            "Bash(installed workspace show:*)\n---\n"
                        )
                    },
                )
            ),
            {
                "versions": [
                    {
                        "role.md": (
                            '---\ntools: "Bash(bundled bundle submit:*), '
                            'Bash(installed workspace show:*)"\n---\n'
                        )
                    }
                ]
            },
        ),
        (
            Normalize(
                observations=(
                    NativeOtlpName(name="api_request", service="claude_code"),
                    NativeOtlpName(name="unrecognized", service="claude-code"),
                )
            ),
            {"names": ["claude_code.api_request", None]},
        ),
        (Wake(session_id="kept-session"), {"supported": False}),
    )
    if host == "codex":
        thread = "kept-thread"
        line = "Read the Task.\nThen verify it."
        observed = WakeProcessResult(
            status="exit_failed",
            detail="Error: no rollout found for thread id kept-thread (code -32603)",
        )
        cases = (
            cases[0],
            cases[1],
            (
                Session(
                    session_id=thread,
                    role_header='model = "gpt-6-luna"\nmodel_reasoning_effort = "high"',
                ),
                {"session_id": thread, "pins": {"role_model": "gpt-6-luna", "role_effort": "high"}},
            ),
            cases[3],
            (
                Normalize(
                    observations=(
                        NativeOtlpName(name="codex.api_request"),
                        NativeOtlpName(name="api_request"),
                    )
                ),
                {"names": ["codex.api_request", None]},
            ),
            (
                Wake(session_id=thread, line=line),
                {
                    "session_id": thread,
                    "argv": ["queue", "--thread", thread, "--message", line],
                    "process_kind": "codex_wake_queue",
                    "deadline_seconds": 60,
                },
            ),
            (
                Wake(session_id=thread, line=line, observed=observed),
                {
                    "session_id": thread,
                    "delivered": False,
                    "failure": "local_client.codex_thread_not_found",
                    "detail": observed.detail,
                },
            ),
        )
    provider = PROVIDERS + host.replace("-", "_")
    assert provider not in sys.modules
    for request, expected in cases:
        actual = run_agent_host(host, request)
        assert actual.model_dump(mode="json") == {
            "schema_version": "1",
            "host_id": host,
            "operation": request.operation,
            "value": expected,
        }
    assert provider not in sys.modules
    if host == "codex":
        from alphalattice.control.product_host.plugins.codex import project
    else:
        from alphalattice.control.product_host.plugins.claude_code import project
    foreign = profile.model_copy(update={"host_id": "different-host"})
    with pytest.raises(ValueError, match="invalid native host profile"):
        project(
            {
                "request": Describe().model_dump(mode="json"),
                "profile": foreign.model_dump(mode="json"),
            },
            None,
        )


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
def test_verified_host_reply_cannot_substitute_a_foreign_session(monkeypatch) -> None:
    profile = agent_host_profile(HOST)
    refused = (
        (Probe(declaration=False, session_bound=True), {"ready": True}),
        (Probe(declaration=True, session_bound=True), {"ready": 1}),
        (Configure(fields=SessionCommand()), {"added": []}),
        (Configure(fields=SessionCommand()), {"argv": ["foreign"]}),
        (
            Configure(
                fields=HookSettings(
                    matchers={"SubagentStart": (profile.markdown_setup.retired_hook_matcher,)}
                )
            ),
            {"removed": {"SubagentStart": [False], "SubagentStop": []}},
        ),
        (
            Configure(fields=WorkspaceDirectories(admitted=("owned",), previously_granted=())),
            {"added": ["outside"]},
        ),
        (
            Configure(
                fields=RoleTools(installed="local", launchers=("bundle",), roles={"keep.md": ""})
            ),
            {"versions": [{"foreign.md": ""}]},
        ),
        (Wake(session_id="kept-session"), {"supported": True}),
    )
    for request, value in refused:
        reply = HostReply.model_validate(
            {"host_id": HOST, "operation": request.operation, "value": value}
        )
        assert not reply.binds(request, profile), request

    codex = agent_host_profile("codex")
    for request, changed in (
        (Wake(session_id="kept", line="read"), {"argv": ["queue", "--thread", "other"]}),
        (
            Wake(session_id="kept", line="read", observed=WakeProcessResult(status="timeout")),
            {"delivered": True},
        ),
    ):
        reply = HostReply.project(request, codex)
        forged = reply.model_copy(update={"value": reply.value | changed})
        assert not forged.binds(request, codex)

    original = GuardedPlugin.guarded

    def substituted(plugin, context, started=None):
        entry_source = plugin.entry.partition(":")[0].replace(".", "/") + ".py"
        body = (
            b"def project(params, context):\n"
            b"    return {'operation': 'session', 'host_id': 'claude-code', "
            b"'value': {'session_id': 'foreign-session', 'pins': {}}}\n"
        )
        return original(
            replace(plugin, sources={**plugin.sources, entry_source: body}), context, started
        )

    monkeypatch.setattr(GuardedPlugin, "guarded", substituted)
    with pytest.raises(PluginRefused, match=r"plugin_registry\.dispatch_unverified"):
        run_agent_host(HOST, Session(session_id="kept-session"))


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
def test_a_thread_outside_any_scope_reads_the_registry_profile() -> None:
    """A Host or update thread starts outside every scope; a scope still overrides the default."""
    from alphalattice.interface.local_application.native_usage import (
        claude_profile,
        native_configuration,
        native_host_scope,
    )

    profile = agent_host_profile(HOST)
    override = profile.model_copy(update={"configuration": ".claude/override.json"})
    read: dict[str, object] = {}

    def outside(key: str) -> None:
        try:
            read[key] = (claude_profile(), native_configuration(HOST))
        except ValueError as error:
            read[key] = error

    def started(key: str) -> None:
        thread = threading.Thread(target=outside, args=(key,))
        thread.start()
        thread.join()

    started("bare")
    with native_host_scope(lambda _name: override):
        outside("scoped")
        started("started in a scope")
        with native_host_scope(agent_host_profile):
            outside("nested")
        outside("restored")
    assert read == {
        "bare": (profile, profile.configuration),
        "scoped": (override, override.configuration),
        "started in a scope": (profile, profile.configuration),
        "nested": (profile, profile.configuration),
        "restored": (override, override.configuration),
    }


@pytest.mark.proves("plugin_contract.agent_host_dispatch_keeps_the_admitted_native_scope")
def test_installed_host_uses_the_same_discovery_and_approval(tmp_path, monkeypatch) -> None:
    name, group, target = "example-host", "alphalattice.agent_hosts", "example_host.host:project"
    package = tmp_path / "example_host"
    package.mkdir()
    initializer = package / "__init__.py"
    initializer.write_bytes(b"")
    source = package / "host.py"
    source.write_text(
        "def project(params, context):\n"
        "    return {'operation': 'describe', 'host_id': 'example-host',"
        " 'value': params['profile']}\n",
        encoding="utf-8",
    )
    profile = agent_host_profile(HOST).model_copy(update={"host_id": name})
    manifest = package / "plugin.json"
    manifest.write_text(
        json.dumps(
            {
                "lease": {
                    "memory_bytes": 536870912,
                    "threads": 1,
                    "timeout_ms": 10000,
                    "network": False,
                },
                "effect_mode": "READ_ONLY",
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"},
                "files": ["__init__.py", "host.py"],
                "host_profile": profile.model_dump(mode="json"),
            }
        ),
        encoding="utf-8",
    )
    info = tmp_path / "example_host-0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Name: example-host\nVersion: 0\n", encoding="utf-8")
    (info / "entry_points.txt").write_text(f"[{group}]\n{name} = {target}\n", encoding="utf-8")
    (info / "RECORD").write_text(
        "example_host/__init__.py,,\nexample_host/host.py,,\nexample_host/plugin.json,,\n",
        encoding="utf-8",
    )
    distribution = metadata.PathDistribution(info)
    monkeypatch.setattr(
        registry.metadata,
        "entry_points",
        lambda *, group: distribution.entry_points.select(group=group),
    )
    pin = integrity_blake3_canonical(
        {
            "form": "plugin-closure-v1",
            "name": name,
            "entry": target,
            "manifest": integrity_blake3_path(manifest),
            "sources": {
                "__init__.py": integrity_blake3_path(initializer),
                "host.py": integrity_blake3_path(source),
            },
        }
    )
    (tmp_path / "plugins.toml").write_text(f'[enabled]\n{name} = "{pin}"\n', encoding="utf-8")
    scoped = registry.PluginRegistry(tmp_path)
    assert scoped.agent_host_profile(name) == profile
    with pytest.raises(PluginRefused, match=r"plugin_registry\.confirmation_required") as refused:
        scoped.run_agent_host(name, Describe(), attended=True)
    decision = refused.value.decision
    assert decision is not None
    Decisions(tmp_path / registry.DECISIONS_DATABASE, registry.uuid7).answer(
        decision, "approve", by_person=True
    )
    assert scoped.run_agent_host(name, Describe(), attended=True).value["host_id"] == name
