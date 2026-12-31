"""Observe the bound workspace Host and its process tree."""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from time import monotonic, time
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

from alphalattice.capabilities.domain_contracts import spawn


def served(fresh: Path, legs: dict[str, Any]) -> dict[str, str]:
    """The data root a native runner reads its leg's Host on, where that Host keeps its endpoint:
    a seeded leg's own ``roots`` (its QA copy's data root), else the leg's fresh root. Read on
    another root, a serving Host reads as gone and the runner ends a turn its helpers still run."""
    name = "ALPHALATTICE_DATA_ROOT"
    return {name: (legs.get("roots") or {}).get(name) or str(fresh)}


def settle_host_read(read, facts, alive, liveness):
    """Keep failed Host reads through liveness retries, including the last unproved read; each
    retry pauses through ``liveness["sleep"]``, its caller's pause."""
    gaps, failures = [], []
    if str(facts.get("unavailable")).startswith("fresh_folder."):
        return facts, gaps
    for attempt in range(liveness.get("failures", 0) if alive else 0):
        if not facts.get("unavailable") or alive() is False:
            break
        gaps = ["HOST_READ_FAILED"]
        if detail := facts.get("host_read_failure"):
            failures.append(detail)
        liveness["sleep"](liveness["period"] * 2**attempt)
        facts = read()
    if gaps and facts.get("unavailable") and (detail := facts.get("host_read_failure")):
        failures.append(detail)
    unproved = facts.get("unavailable") and gaps and alive() is not False
    facts = facts | dict(unavailable=None, host_read_unresolved=True) if unproved else facts
    return (facts | dict(host_read_failures=failures) if failures else facts), gaps


def host_is_alive(workspace, connection_type, connection_error):
    """Read the Host descriptor and probe its port; uncertainty is never a proven loss."""
    if workspace is None:
        return None
    try:
        connection = connection_type.read(workspace)
        target = urlsplit(connection.url)
        socket.create_connection((target.hostname, target.port), timeout=2).close()
    except ConnectionRefusedError:
        return None
    except connection_error as error:
        return None if "service_not_running" in str(error) else "unknown"
    except Exception:
        return "unknown"
    return connection.instance


def recorded_hosts(
    tree: Path, roots: set[Path], connection_type, connection_error, errors: list[str]
) -> set[tuple[Path, Path]]:
    """Find each owned workspace's endpoint on each admitted data root."""
    hosts = set()
    for root in sorted(roots):
        try:
            if root.resolve() != root:
                raise ValueError("data root is linked")
            folder = connection_type.path(tree, root=root).parent
            if folder.resolve() != folder:
                raise ValueError("endpoint folder is linked")
            paths = sorted(path for path in folder.iterdir() if path.suffix == ".json")
        except FileNotFoundError:
            paths = []
        except (OSError, ValueError, connection_error) as error:
            errors.append(f"{root}: {type(error).__name__}: {error}")
            continue
        for path in paths:
            try:
                if path.resolve() != path:
                    raise ValueError("endpoint record is linked")
                served = Path(json.loads(path.read_bytes())["workspace"]).resolve()
                if served.is_relative_to(tree):
                    hosts.add((served, root))
            except (OSError, ValueError, TypeError, LookupError) as error:
                errors.append(f"{path}: {type(error).__name__}: {error}")
    return hosts


def listeners(processes) -> list[Any]:
    """Every listening TCP socket with its owner. A Mac tells the whole list to root alone, so there
    an account reads its own processes one by one, and a leg's Host is always its account's."""
    try:
        found = processes.net_connections(kind="tcp")
    except processes.AccessDenied:
        if sys.platform != "darwin":
            raise
        found = []
        for process in processes.process_iter():
            with suppress(processes.AccessDenied, processes.NoSuchProcess):
                rows = process.net_connections(kind="tcp")
                found += [SimpleNamespace(**row._asdict(), pid=process.pid) for row in rows]
    return [c for c in found if c.status == processes.CONN_LISTEN and c.laddr]


def listener_bindings(
    endpoints: dict[int, str], pids: set[int] | None = None, *, processes
) -> list[dict[str, Any]]:
    return [
        dict(pid=c.pid, port=c.laddr.port, instance=endpoints[c.laddr.port])
        for c in listeners(processes)
        if c.pid is not None
        and (pids is None or c.pid in pids)
        and c.laddr.ip == "127.0.0.1"
        and c.laddr.port in endpoints
    ]


def activity_snapshot(pids, processes_api, sample_memory):
    """Sample processes still accessible after discovery without losing surviving rows."""
    observed = []
    for pid in pids:
        try:
            observed.append(processes_api.Process(pid))
        except (processes_api.NoSuchProcess, processes_api.AccessDenied):
            continue
    rows = sample_memory(observed)["processes"]
    complete = all(type(row.get("private")) is int for row in rows)
    return dict(
        processes=len(rows), commit_bytes=sum(r["private"] for r in rows) if complete else None
    )


def owned_inventory(seen, processes_api):
    """Inventory owned roots; an ambiguous surviving sibling may conservatively mark a gap."""
    held, errors, vanished = {}, [], []
    for pid, birth in list(seen.items()):
        stage = "open"
        try:
            process = processes_api.Process(pid)
            stage = "birth"
            if process.create_time() != birth:
                errors.append(f"pid={pid} error=IdentityChanged stage=birth")
                continue
            held[pid] = birth
            stage = "children"
            for child in process.children(recursive=True):
                try:
                    held[child.pid] = child.create_time()
                except processes_api.Error as error:
                    if isinstance(error, processes_api.NoSuchProcess):
                        seen.pop(child.pid, None)
                        held.pop(child.pid, None)
                        vanished.append((child.pid, pid, error))
                    else:
                        errors.append(f"pid={child.pid} error={type(error).__name__} stage=birth")
        except processes_api.Error as error:
            if isinstance(error, processes_api.NoSuchProcess) and stage != "children":
                seen.pop(pid, None)
                held.pop(pid, None)
                vanished.append((pid, pid, error))
            else:
                errors.append(f"pid={pid} error={type(error).__name__} stage={stage}")
    for pid, root, error in vanished:
        # The recursive snapshot cannot prove another survivor was not reparented after this exit.
        if any(survivor != root for survivor in held):
            errors.append(f"pid={pid} error={type(error).__name__} stage=lineage")
    seen.update(held)
    return list(held), ", ".join(errors) or None


def _discover_processes(
    owned, parent, observed_roots, seen, processes_api, record, vanished, errors
):
    observed, owned_pids = [], set()
    try:
        if owned is not None:
            inventory = getattr(owned, "process_inventory", None)
            pids, error = inventory() if inventory else (owned.process_ids(), None)
            if error:
                errors.append(str(error))
            for pid in pids:
                owned_pids.add(pid)
                try:
                    observed.append(processes_api.Process(pid))
                except processes_api.Error as error:
                    if isinstance(error, processes_api.NoSuchProcess):
                        seen.pop(pid, None)
                        vanished[pid] = error
                    else:
                        record(error, pid, "open")
        elif parent is not None:
            observed.append(parent)
            try:
                observed.extend(parent.children(recursive=True))
            except processes_api.Error as error:
                record(error, parent.pid, "children")
    except (processes_api.Error, OSError, ValueError) as error:
        record(error)
    if observed_roots is not None:
        try:
            for root in observed_roots():
                observed.append(root)
                try:
                    observed.extend(root.children(recursive=True))
                except processes_api.Error as error:
                    record(error, root.pid, "children")
        except (processes_api.Error, OSError, ValueError) as error:
            record(error, stage="roots")
    return observed, owned_pids


class HostSeen(dict):
    """Separate the owned agent census from previously identity-bound Host members."""

    def __init__(self):
        super().__init__()
        self.hosts = {}
        self.unresolved = {}
        self.unresolved_roots = set()


class HostObservation(list):
    def __init__(self, processes, snapshot):
        super().__init__(processes)
        self.host_snapshot = snapshot


def _pin_roots(roots, processes_api, identities, errors):
    pinned = {}
    for root in roots:
        try:
            pinned[root.pid] = root.create_time()
            identities[root.pid] = pinned[root.pid]
        except processes_api.Error as error:
            errors.append(f"pid={root.pid} error={type(error).__name__} stage=root_birth")
    return pinned


def _parent_graph(processes_api):
    # psutil's native Windows ppid_map uses the OS process snapshot. Its portable
    # Python fallback is a series of reads and cannot establish one lineage boundary.
    snapshot = processes_api._psplatform.ppid_map
    started = time()
    parents = snapshot()
    if not isinstance(parents, dict) or any(
        type(pid) is not int or type(ppid) is not int or pid < 0 or ppid < 0
        for pid, ppid in parents.items()
    ):
        raise ValueError("process parent snapshot is not a mapping")
    return parents, started


def _host_members(parents, pinned, previous, unknown):
    members = set(pinned) | set(previous) | set(unknown)
    # A previous member stays attributable after reparenting while its birth matches.
    for pid, (_, prior_parent) in previous.items():
        if pid not in parents or parents[pid] not in members:
            parents[pid] = prior_parent
    changed = True
    while changed:
        expanded = members | {
            pid for pid, ppid in parents.items() if ppid in members and pid != ppid
        }
        changed = expanded != members
        members = expanded
    return members


def _live_members(
    members, parents, pinned, previous, unknown, processes_api, started, identities, errors
):
    live, exited = [], set()
    next_seen = dict(previous)
    for pid in members:
        try:
            process = processes_api.Process(pid)
            birth = process.create_time()
            expected = pinned.get(pid, previous.get(pid, (birth, None))[0])
            if (
                birth != expected
                or (pid in previous and birth != previous[pid][0])
                or birth > started
            ):
                errors.append(f"pid={pid} error=IdentityChanged stage=birth")
                next_seen.pop(pid, None)
                unknown.setdefault(pid, set())
                continue
            if pid not in parents:
                errors.append(f"pid={pid} error=LineageUnmeasured stage=parent_snapshot")
                unknown.setdefault(pid, set())
                continue
            next_seen[pid] = (birth, parents[pid])
            identities[pid] = birth
            live.append(process)
        except processes_api.Error as error:
            if isinstance(error, processes_api.NoSuchProcess):
                exited.add(pid)
                next_seen.pop(pid, None)
                if pid not in previous and any(
                    parents.get(child) == pid for child in members - {pid}
                ):
                    errors.append(f"pid={pid} error=IdentityUnmeasured stage=parent_snapshot")
            else:
                errors.append(f"pid={pid} error={type(error).__name__} stage=birth")
                if pid not in previous:
                    unknown.setdefault(pid, set())
    return live, exited, next_seen


def _lineage_errors(live, members, pinned, parents, identities, errors):
    for process in live:
        pid, visited = process.pid, set()
        while pid in members and pid not in pinned:
            if pid in visited:
                errors.append(f"pid={pid} error=LineageCycle stage=parent_snapshot")
                break
            visited.add(pid)
            ppid = parents.get(pid)
            if ppid in identities and pid in identities and identities[pid] < identities[ppid]:
                errors.append(f"pid={pid} error=IdentityChanged stage=lineage")
                break
            pid = ppid


def _unresolved_members(unknown, parents, processes_api, errors):
    for pid, dependents in list(unknown.items()):
        dependents.update(_host_members(dict(parents), {pid: None}, {}, {}))
        dependents.discard(pid)
        alive = set()
        for member in {pid, *dependents}:
            try:
                processes_api.Process(member)
            except processes_api.NoSuchProcess:
                dependents.discard(member)
            except processes_api.Error:
                alive.add(member)
            else:
                alive.add(member)
        if not alive:
            unknown.pop(pid)
        if pid in unknown:
            errors.append(f"pid={pid} error=PriorMembershipUnmeasured stage=parent_snapshot")


def _host_snapshot(roots, previous, unknown, processes_api):
    """Pin roots, then retain a single native parent graph and birth-checked live members."""
    errors, exited, live = [], set(), []
    identities = {pid: birth for pid, (birth, _) in previous.items()}
    pinned = _pin_roots(roots, processes_api, identities, errors)
    try:
        parents, started = _parent_graph(processes_api)
    except (AttributeError, OSError, RuntimeError, ValueError, processes_api.Error) as error:
        errors.append(f"pid=unknown error={type(error).__name__} stage=parent_snapshot")
        return live, SimpleNamespace(
            roots=set(pinned),
            parents={},
            members=set(),
            exited=exited,
            identities=identities,
            errors=errors,
        )

    members = _host_members(parents, pinned, previous, unknown)
    live, exited, next_seen = _live_members(
        members, parents, pinned, previous, unknown, processes_api, started, identities, errors
    )
    _unresolved_members(unknown, parents, processes_api, errors)
    _lineage_errors(live, members, pinned, parents, identities, errors)
    previous.clear()
    previous.update(next_seen)
    return live, SimpleNamespace(
        roots=set(pinned),
        parents=parents,
        members=members,
        exited=exited,
        identities=identities,
        errors=errors,
    )


def _ordinary_census(owned, parent, observed_roots, seen, processes_api):
    errors, vanished = [], {}

    def record(error, pid="unknown", stage="inventory"):
        detail = type(error).__name__ if isinstance(error, BaseException) else str(error)
        errors.append(f"pid={pid} error={detail} stage={stage}")

    observed, owned_pids = _discover_processes(
        owned, parent, observed_roots, seen, processes_api, record, vanished, errors
    )
    for process in {p.pid: p for p in observed}.values():
        try:
            birth = process.create_time()
            if process.pid in seen and seen[process.pid] != birth:
                seen.pop(process.pid)
                record("IdentityChanged", process.pid, "birth")
            else:
                seen[process.pid] = birth
        except processes_api.Error as error:
            if isinstance(error, processes_api.NoSuchProcess) and (
                process.pid in seen or process.pid in owned_pids
            ):
                seen.pop(process.pid, None)
                vanished[process.pid] = error
            else:
                record(error, process.pid, "birth")
    current = []
    for pid, birth in list(seen.items()):
        try:
            process = processes_api.Process(pid)
            if process.create_time() != birth:
                seen.pop(pid, None)
                record("IdentityChanged", pid, "reread")
                continue
            current.append(process)
        except processes_api.Error as error:
            if isinstance(error, processes_api.NoSuchProcess):
                seen.pop(pid, None)
                vanished[pid] = error
            else:
                record(error, pid, "reread")
    if vanished:
        for process in current:
            try:
                parent_pid = process.ppid()
                if parent_pid in vanished:
                    record(vanished[parent_pid], parent_pid, "lineage")
            except processes_api.Error as error:
                record(error, process.pid, "ppid")
    return current, ", ".join(errors) or None


def _prior_lineage(seen, host, snapshot, processes_api):
    """Do not turn a pre-snapshot identity-only observation into a lineage fact."""
    live_host = {process.pid for process in host}
    for pid, birth in list(seen.unresolved.items()):
        if pid in live_host and snapshot.identities.get(pid) == birth:
            seen.unresolved.pop(pid)
            continue
        try:
            if processes_api.Process(pid).create_time() != birth:
                snapshot.errors.append(f"pid={pid} error=IdentityChanged stage=previous_census")
                seen.unresolved.pop(pid)
        except processes_api.NoSuchProcess:
            seen.unresolved.pop(pid)
        except processes_api.Error as error:
            snapshot.errors.append(f"pid={pid} error={type(error).__name__} stage=previous_census")
    if seen.unresolved:
        for pid in sorted(seen.unresolved_roots):
            snapshot.errors.append(f"pid={pid} error=PriorLineageUnmeasured stage=previous_census")
        for pid in sorted(seen.unresolved):
            snapshot.errors.append(
                f"pid={pid} error=PriorMembershipUnmeasured stage=previous_census"
            )
    else:
        seen.unresolved_roots.clear()


def process_census(owned, parent, observed_roots, seen, processes_api):
    """Keep every observable descendant and carry any incomplete discovery to its sample."""
    if not isinstance(seen, HostSeen) or observed_roots is None:
        return _ordinary_census(owned, parent, observed_roots, seen, processes_api)
    try:
        roots = observed_roots()
        provider = getattr(observed_roots, "__self__", observed_roots)
        binding = getattr(provider, "binding", None)
        key = (
            binding
            if isinstance(binding, tuple)
            and len(binding) == 4
            and all(isinstance(value, (int, float, str)) for value in binding)
            else None
        )
        previous, unknown = seen.hosts.setdefault(key, ({}, {}))
        late = {root.pid for root in roots if root.pid in seen and root.pid not in previous}
        if late:
            seen.unresolved_roots.update(late)
            seen.unresolved.update({pid: birth for pid, birth in seen.items() if pid not in late})
        host, snapshot = _host_snapshot(roots, previous, unknown, processes_api)
        snapshot.binding = binding
        _prior_lineage(seen, host, snapshot, processes_api)
    except (processes_api.Error, OSError, ValueError) as error:
        host, snapshot = (
            [],
            SimpleNamespace(
                roots=set(),
                parents={},
                members=set(),
                exited=set(),
                identities={},
                binding=None,
                errors=[f"pid=unknown error={type(error).__name__} stage=roots"],
            ),
        )
    agent, snapshot.agent_error = _ordinary_census(owned, parent, None, seen, processes_api)
    return HostObservation({p.pid: p for p in [*agent, *host]}.values(), snapshot), None


class BoundHostMeter:
    """Find only the authenticated listener for this run's bound workspace."""

    def __init__(self, workspace, bindings_of, processes, connection, client, client_error):
        self.workspace = workspace
        self.bindings_of = bindings_of
        self.processes = processes
        self.connection = connection
        self.client = client
        self.client_error = client_error
        self.measured = []
        self.verified = set()
        self.binding = None

    def roots(self):
        self.measured.clear()
        self.binding = None
        workspace = self.workspace()
        if workspace is None:
            return []
        try:
            connection = self.connection.read(workspace)
        except self.client_error as error:
            if "service_not_running" in str(error):
                return []
            raise
        port = urlsplit(connection.url).port
        if port is None:
            raise ValueError("native_meter.host_port_unmeasured")
        listeners = self.bindings_of({port: connection.instance})
        if not listeners:
            if self.verified and all(
                not self.processes.pid_exists(pid) for _, pid, _ in self.verified
            ):
                return []
            raise ValueError("native_meter.host_listener_unmeasured")
        if len(listeners) != 1:
            raise ValueError("native_meter.host_listener_ambiguous")
        process = self.processes.Process(listeners[0]["pid"])
        identity = (connection.instance, process.pid, process.create_time())
        if identity not in self.verified:
            client = self.client(workspace, timeout=5)
            if client.connection.instance != connection.instance:
                raise ValueError("native_meter.host_instance_changed")
            client.activity(limit=1)
            self.verified.add(identity)
        self.measured.append(workspace)
        self.binding = (process.pid, port, connection.instance, identity[2])
        return [process]

    def workspaces(self):
        return list(self.measured)


def _process_parents(observed, processes_api, parent_snapshot, failures):
    parents = {}
    for process in observed:
        if parent_snapshot is not None and process.pid not in parent_snapshot:
            failures.append((process.pid, "LineageUnmeasured", "parent_snapshot"))
            continue
        try:
            parents[process.pid] = (
                parent_snapshot[process.pid] if parent_snapshot is not None else process.ppid()
            )
        except processes_api.Error as error:
            failures.append((process.pid, error, "ppid"))
    for process in observed:
        if process.pid not in parents:
            continue
        try:
            if not process.is_running():
                raise processes_api.NoSuchProcess(process.pid)
        except processes_api.Error as error:
            parents.pop(process.pid)
            failures.append((process.pid, error, "parent_snapshot"))
    return parents


def _process_row(process, parent, processes_api, workspaces, identities, failures):
    if identities is not None and process.pid not in identities:
        failures.append((process.pid, "IdentityUnmeasured", "birth"))
        return None
    stage = "memory_info"
    try:
        if identities is not None:
            stage = "birth_before"
            if processes_api.Process(process.pid).create_time() != identities[process.pid]:
                failures.append((process.pid, "IdentityChanged", stage))
                return None
        stage = "memory_info"
        memory = process.memory_info()
        stage = "cmdline"
        command = process.cmdline()
        for index, arg in enumerate(command):
            value = (
                command[index + 1]
                if arg == "--workspace" and index + 1 < len(command)
                else arg.removeprefix("--workspace=")
                if arg.startswith("--workspace=")
                else None
            )
            if value:
                path = Path(value)
                stage = "cwd"
                workspaces.add(
                    (path if path.is_absolute() else Path(process.cwd()) / path).resolve()
                )
        stage = "name"
        name = process.name()
        if identities is not None:
            stage = "birth_after"
            if processes_api.Process(process.pid).create_time() != identities[process.pid]:
                failures.append((process.pid, "IdentityChanged", stage))
                return None
        return dict(
            pid=process.pid,
            parent=parent,
            name=name,
            host=False,
            kind=(
                "python_spawn_worker"
                if "-c" in command
                and any(
                    arg.startswith("from multiprocessing.spawn import spawn_main;")
                    for arg in command
                )
                else None
            ),
            rss=memory.rss,
            private=getattr(memory, "private", None),
            peak_working_set=getattr(memory, "peak_wset", None),
        )
    except processes_api.Error as error:
        failures.append((process.pid, error, stage))
        return None


def _process_rows(
    observed, processes_api, workspaces, parent_snapshot=None, exited=None, identities=None
):
    observed = list(observed)
    processes, failures = [], []
    parents = _process_parents(observed, processes_api, parent_snapshot, failures)
    for process in observed:
        if process.pid in parents:
            row = _process_row(
                process, parents[process.pid], processes_api, workspaces, identities, failures
            )
            if row is not None:
                processes.append(row)
    surviving_parents = {parents[row["pid"]] for row in processes}
    if exited is not None:
        exited.update(
            pid for pid, error, _ in failures if isinstance(error, processes_api.NoSuchProcess)
        )
    errors = [
        f"pid={pid} error={type(error).__name__ if isinstance(error, BaseException) else error} "
        f"stage={stage}"
        for pid, error, stage in failures
        if not isinstance(error, processes_api.NoSuchProcess)
        or (
            parent_snapshot is None
            and (stage in {"ppid", "parent_snapshot"} or pid in surviving_parents)
        )
    ]
    return processes, errors


def _workspace_endpoints(workspaces, explicit, connection_type, connection_error):
    endpoints: dict[int, str] = {}
    complete = True
    required_ports: set[int] = set()
    for workspace in workspaces:
        try:
            connection = connection_type.read(workspace)
            port = urlsplit(connection.url).port
            if port is not None:
                endpoints[port] = connection.instance
                if workspace in explicit:
                    required_ports.add(port)
            elif workspace in explicit:
                complete = False
        except (connection_error, OSError):
            if workspace in explicit:
                complete = False
    return endpoints, required_ports, complete


def host_tree_members(processes, hosts):
    """The union of the named Host roots and their descendants, with each PID counted once."""
    members = set(hosts)
    changed = True
    while changed:
        expanded = members | {p["pid"] for p in processes if p["parent"] in members}
        changed = expanded != members
        members = expanded
    return members


def _host_tree(processes, hosts):
    members = host_tree_members(processes, hosts)
    private = [p["private"] for p in processes if p["pid"] in members]
    errors = [
        f"pid={p['pid']} error=PrivateCommitUnmeasured stage=memory_info"
        for p in processes
        if p["pid"] in members and (type(p["private"]) is not int or p["private"] < 0)
    ]
    return members, private, errors


def _sample_processes(observed, processes_api, workspaces, snapshot):
    if snapshot is None:
        processes, errors = _process_rows(observed, processes_api, workspaces)
        other_errors = []
    else:
        host = [p for p in observed if p.pid in snapshot.members and p.pid not in snapshot.exited]
        other = [p for p in observed if p.pid not in snapshot.members]
        processes, errors = _process_rows(
            host, processes_api, workspaces, snapshot.parents, snapshot.exited, snapshot.identities
        )
        other_rows, other_errors = _process_rows(other, processes_api, workspaces)
        processes.extend(other_rows)
        errors.extend(snapshot.errors)
    return processes, errors, other_errors


def _snapshot_details(snapshot, other_errors):
    if snapshot is None:
        return {}
    details = {
        "host_exits": [
            dict(pid=pid, birth=snapshot.identities.get(pid), parent=snapshot.parents.get(pid))
            for pid in sorted(snapshot.exited)
        ]
    }
    activity_errors = list(filter(None, [getattr(snapshot, "agent_error", None), *other_errors]))
    if activity_errors:
        details["activity_tree_error"] = "; ".join(activity_errors)
    return details


def _binding_errors(snapshot, hosts, bindings):
    if snapshot is None:
        return []
    errors = []
    if hosts != snapshot.roots:
        errors.append("pid=unknown error=HostIdentityChanged stage=listener_bindings")
    binding = getattr(snapshot, "binding", None)
    if (snapshot.roots and binding is None) or (
        binding is not None
        and (
            not isinstance(binding, tuple)
            or len(binding) != 4
            or type(binding[0]) is not int
            or type(binding[1]) is not int
            or not isinstance(binding[2], str)
            or type(binding[3]) not in (int, float)
        )
    ):
        errors.append("pid=unknown error=HostBindingUnmeasured stage=listener_bindings")
    elif binding is not None and (
        binding[0] not in snapshot.roots
        or snapshot.identities.get(binding[0]) != binding[3]
        or not any((b["pid"], b["port"], b["instance"]) == binding[:3] for b in bindings)
    ):
        errors.append("pid=unknown error=HostIdentityChanged stage=listener_bindings")
    return errors


def sample_memory(
    observed, *, workspaces=(), bindings_of, processes_api, connection_type, connection_error
) -> dict:
    """Read private commit once per process; identify Hosts by their declared listeners."""
    explicit = {Path(path).resolve() for path in workspaces}
    workspaces = set(explicit)
    snapshot = getattr(observed, "host_snapshot", None)
    processes, errors, other_errors = _sample_processes(
        observed, processes_api, workspaces, snapshot
    )
    endpoints, required_ports, endpoints_complete = _workspace_endpoints(
        workspaces, explicit, connection_type, connection_error
    )
    if not endpoints_complete:
        errors.append("pid=unknown error=WorkspaceUnmeasured stage=workspace_connection")
    try:
        pids = {p["pid"] for p in processes}
        if snapshot is not None:
            pids &= snapshot.roots
        bindings = bindings_of(endpoints, pids) if endpoints else []
    except processes_api.Error as error:
        bindings = []
        errors.append(f"pid=unknown error={type(error).__name__} stage=listener_bindings")
    if not required_ports <= {binding["port"] for binding in bindings}:
        errors.append("pid=unknown error=ListenerUnmeasured stage=listener_bindings")
    hosts = {b["pid"] for b in bindings}
    errors.extend(_binding_errors(snapshot, hosts, bindings))
    members, private, tree_errors = _host_tree(
        processes, snapshot.members if snapshot is not None else hosts
    )
    for row in processes:
        row["host"] = row["pid"] in hosts
        if row["host"]:
            row["kind"] = "host"
    errors.extend(tree_errors)
    complete = not errors
    return dict(
        processes=processes,
        host_bindings=bindings,
        host_tree_members=sorted(members),
        rss_sum=sum(p["rss"] for p in processes),
        host_private_commit_bytes=sum(private) if complete else None,
        host_tree_complete=complete,
        host_tree_observed=bool(hosts),
        **_snapshot_details(snapshot, other_errors),
        **({"host_tree_error": "; ".join(errors)} if errors else {}),
    )


_HOST_REPORT = re.compile(r"\bThis Host \(process (\d+)\) runs apart from the shell")


def pin_reported_host(result, processes):
    """Bind the reported Host at launch, before its PID can be reused."""
    if match := _HOST_REPORT.search(result.get("stdout", "")):
        try:
            process = processes.Process(int(match.group(1)))
            result["reported_host"] = dict(pid=process.pid, birth=process.create_time())
        except processes.Error as error:
            result["reported_host_error"] = f"{type(error).__name__}: {error}"


def reported_host(result, workspace, owned, processes, now):
    """Resolve the launch-bound Host identity without adopting a reused or foreign PID."""
    match = _HOST_REPORT.search(result.get("stdout", ""))
    if not match:
        return None
    identity = result.get("reported_host") or {}
    pid, birth = int(match.group(1)), identity.get("birth")
    if (
        identity.get("pid") != pid
        or not isinstance(birth, (int, float))
        or birth < float(result["birth"])
    ):
        raise ValueError("reported Host birth was not proved at launch")
    row = dict(workspace=str(workspace), pid=pid, birth=birth, process_gone=False)
    try:
        process = processes.Process(pid)
        if process.create_time() != birth:
            row.update(process_gone=True, exit_observed_at=now())
            return row, None
        words = " ".join(process.cmdline()) + " " + process.exe()
        if not owned.search(words):
            raise ValueError("reported Host identity is not owned by this launch")
        return row, process
    except processes.NoSuchProcess:
        row.update(process_gone=True, exit_observed_at=now())
        return row, None


_STACK_LINES = ("Thread ", "    ")  # py-spy's thread header and its indented frames


def owned_by(process, owned: re.Pattern[str]) -> bool:
    """Whether a live process belongs to the run tree: its command line or executable names the
    tree as a whole path, else, when its command line is unreadable, its working folder does."""
    info = spawn.process_fields(process, ("cmdline", "exe"))
    words = " ".join(info["cmdline"] or []) + " " + str(info["exe"])
    if info["cmdline"] is None and not owned.search(words):
        words = str(spawn.process_fields(process, ("cwd",))["cwd"])
    return bool(owned.search(words))


def run_from(process, folders: tuple[Path, ...]) -> bool:
    """Whether a live process's own executable lies in one of the folders, as a whole path: argv[0]
    as its starter wrote it, which a uv environment's interpreter keeps, or the file the system
    names, which is then a shared Python. An unreadable command line or executable proves nothing,
    and no other argument counts."""
    info = spawn.process_fields(process, ("cmdline", "exe"))
    if not info["cmdline"] or not info["exe"]:
        return False
    own, inside = (
        [Path(os.path.normcase(os.path.normpath(path))) for path in paths]
        for paths in ((info["cmdline"][0], info["exe"]), folders)
    )
    return any(path.is_relative_to(folder) for path in own for folder in inside)


def leg_family(host, birth: float, out: Path, processes) -> dict[int, float]:
    """A listener the leg's own uv folders in ``out`` run, birth-pinned with the launcher over it
    and the children under it that they run too, launcher first; empty for any other listener, and
    for one whose pid is another process by the time it is read."""
    folders = tuple(at / name for at in {out, out.resolve()} for name in ("uv-cache", "uv-tools"))
    pinned = {}
    with suppress(processes.Error):
        if not run_from(host, folders):
            return {}
        for process in filter(None, [host.parent(), host, *host.children(recursive=True)]):
            with suppress(processes.NoSuchProcess):
                if process == host or run_from(process, folders):
                    pinned[process.pid] = process.create_time()
    known = pinned.get(host.pid) == birth and pinned_alive(host.pid, birth, processes)
    return pinned if known else {}


def ended_unread(out: Path) -> bool:
    """Whether the leg ended on a Host it could not read: a day's recorded owner facts name the
    Host unavailable. A record that exists but cannot be read counts as unread (fail closed)."""
    return any(
        map(
            _names_unavailable,
            (out / "workspace-records.json", out / "daily/workspace-records.json"),
        )
    )


def _names_unavailable(records: Path) -> bool:
    try:
        return bool(json.loads(records.read_bytes()).get("unavailable"))
    except FileNotFoundError:  # a day that recorded no unavailability
        return False
    except (OSError, ValueError, AttributeError):
        return True


def _capture(member, out: Path) -> tuple[str, bool]:
    """One proved process's Python stacks, read from outside by py-spy, never an in-process
    sampler (one broke mapped reads): its file name, or why none counts. Kept only while the same
    process (its pid and birth, `is_running`) still runs after the dump, with thread headers and
    frames alone (no locals are read), never its command line or other output."""
    pid = member.pid
    found = shutil.which("py-spy", path=str(Path(sys.executable).parent))
    if found is None:
        return f"py-spy is not installed beside {sys.executable}", False
    try:
        done = spawn.run(
            [found, "dump", "--pid", str(pid)], capture_output=True, text=True, timeout=60
        )
        kept = [line for line in done.stdout.splitlines() if line.startswith(_STACK_LINES)]
        if not member.is_running():
            return f"process {pid} ended or its pid was reused during the capture", False
        if done.returncode != 0:
            return f"py-spy failed: exit {done.returncode}", False
        if not any(line.startswith("Thread ") for line in kept):
            return "py-spy returned no frames", False
        target = out / f"host-{pid}-stacks-evidence.txt"
        target.write_text("\n".join(kept) + "\n", encoding="utf-8")
    except OSError as error:
        return f"capture refused: {type(error).__name__}", False
    except subprocess.TimeoutExpired:
        return "py-spy timed out", False
    return target.name, True


def record_stacks(row, root, out: Path, processes) -> None:
    """Record the stacks of a proved Host (``root``, the handle its launch record proved) and of
    each descendant selected from that handle, never from a reopened pid: ``stacks`` names each
    kept file and ``stacks_missing`` each process's reason, apart from any stop receipt."""
    if not root.is_running():
        row["stacks_missing"] = {str(row["pid"]): "ended or its pid was reused before capture"}
        return
    try:
        members = [root, *root.children(recursive=True)]
    except processes.Error as error:
        row["stacks_missing"] = {str(row["pid"]): f"descendants unread: {type(error).__name__}"}
        return
    outcomes = {member.pid: _capture(member, out) for member in members}
    row["stacks"] = [name for name, kept in outcomes.values() if kept]
    row["stacks_missing"] = {str(pid): why for pid, (why, kept) in outcomes.items() if not kept}


def _waited(process, deadline, processes, monotonic) -> bool:
    """Whether a process ended by the deadline (or is already gone)."""
    try:
        process.wait(timeout=max(0, deadline - monotonic()))
    except processes.TimeoutExpired:
        return False
    except processes.NoSuchProcess:
        return True
    return True


def _force_stop(row, process, processes) -> None:
    """End a proved Host that outlived its stop through the process owner, selecting and killing
    its tree from the proved handle; a vanished or reborn root skips the stop with its reason."""
    try:
        spawn.stop_tree(row["pid"], root=process)
        row["forced_stop"] = True
    except processes.NoSuchProcess:
        row["forced_stop_skipped"] = f"process {row['pid']} ended or its pid was reused"
    except (processes.Error, RuntimeError) as error:  # RuntimeError: spawn.tree_not_stopped
        row["reason"] = f"process {row['pid']}: {type(error).__name__}"


def unserved(root: Path, lease_path, lease_held) -> str:
    """Proof that no Host serves a data root: the lock file a Host holds for its life, free when
    its owner probes it. The probe makes no file, and the lock must be the same one before and
    after it, so a lock absent, removed or replaced meanwhile proves nothing."""
    lock = lease_path(root)
    try:
        before = lock.stat()
        if lease_held(root):
            raise ValueError(f"listener process unproved: a process still holds {lock}")
        same = os.path.samestat(before, lock.stat())
    except FileNotFoundError:
        same = False
    if not same:
        raise ValueError("listener process unproved")
    return f"{lock} is free: no Host serves this data root"


def finish_stops(pinned, reported, wait, out: Path, processes, now, refused) -> None:
    """Stop each pinned (row, process, port, client) Host and confirm it and each reported (row,
    process) Host, whose pid and birth its launch record proved (`reported_host`). A leg that
    ended on a Host it could not read first records each proved live Host's stacks; then every
    pinned Host is sent HOST_STOP, all are waited by one deadline, and only a proved survivor is
    force-stopped. A pinned listener known only from its descriptor is never sampled or forced:
    if it survives it is named an unproved survivor. A failed capture never stops the teardown."""
    if ended_unread(out):
        for row, process in reported:
            record_stacks(row, process, out, processes)
    for row, _process, _port, client in pinned:
        try:
            client.request({"operation": "HOST_STOP"})
        except refused as error:
            row["reason"] = f"{type(error).__name__}: {error}"
    deadline = monotonic() + wait
    for _row, process, _port, _client in pinned:
        _waited(process, deadline, processes, monotonic)
    for row, process in reported:
        if not _waited(process, deadline, processes, monotonic):
            _force_stop(row, process, processes)
        row["process_gone"] = not process.is_running()
        if row["process_gone"]:
            row["exit_observed_at"] = now()
        else:
            row.setdefault("reason", "reported Host process still live")
    for row, process, port, _client in pinned:
        _listener_stopped(row, process, port, processes)


def settle(rows, reported, processes, now, errors: list[str]) -> None:
    """The final record from the final observations, after every stop: each pinned Host row by its
    pid and creation time and its port, each reported (row, process) by its process; an earlier
    stop's row never decides. A reason goes once its row proves stopped."""
    try:
        listening = {c.laddr.port for c in listeners(processes)}
    except (OSError, processes.Error) as error:
        errors.append(f"listener inventory after the stops: {type(error).__name__}: {error}")
        return
    for row in rows:
        gone = not pinned_alive(row.get("pid"), row.get("birth"), processes)
        closed = row.get("port") not in listening
        row.update(process_gone=gone, port_closed=closed, stopped=gone and closed)
        if row["stopped"]:
            row.pop("reason", None)
    for row, process in reported:
        row["process_gone"] = not pinned_alive(process.pid, process.create_time(), processes)
        if row["process_gone"]:
            row.setdefault("exit_observed_at", now())
            row.pop("reason", None)


def pinned_alive(pid: int | None, birth: float | None, processes) -> bool:
    """The pinned process runs: its pid lives with that creation time and is not a reaped-out
    zombie, which runs nothing. No pid was ever read for a row without one."""
    if pid is None:
        return False
    try:
        process = processes.Process(pid)
        return process.create_time() == birth and process.status() != processes.STATUS_ZOMBIE
    except processes.NoSuchProcess:
        return False


def _listener_stopped(row, process, port, processes) -> None:
    process_gone = not process.is_running()
    try:
        port_closed = all(c.laddr.port != port for c in listeners(processes))
    except (OSError, processes.Error) as error:
        port_closed = False
        row["reason"] = f"port {port}: {type(error).__name__}"
    row.update(
        process_gone=process_gone, port_closed=port_closed, stopped=process_gone and port_closed
    )
    if not process_gone:
        row.setdefault("reason", "unproved survivor: neither sampled nor stopped")
    elif not port_closed:
        row.setdefault("reason", "port still live")
