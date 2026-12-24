"""Map changed agent text to recorded steps and read their replay evidence."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from math import isfinite
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Any

import devtools.evaluation.codex_step as codex_step
import devtools.evaluation.step_fork as step_fork
import devtools.evaluation.stumbles as stumbles
from alphalattice.kernel.files import DURABLE_REPLACE_DELAYS, replace_with_retry
from alphalattice.kernel.identity import (
    identity_blake3,
    integrity_sha256_replay_receipt,
    tagged_blake3,
    whole_digest,
)
from devtools.evaluation.critical_path import shell_commands
from devtools.evaluation.request_replay import owned_folder, workshop_run_root

Record = dict[str, Any]
REFUSALS = "src/alphalattice/interface/local_application/refusal_words.json"
CATALOG = "config/registries/messages.json"
OPERATIONS = "src/alphalattice/interface/local_application/operations.json"
COMMANDS = "docs/public-source/commands.md"
READERS = {"cat", "get-content", "gc", "type"}
ENGINES = ("src/devtools/evaluation/text_loop.py", "src/devtools/evaluation/step_fork.py")
HOSTS = {"claude-code", "codex"}
TEXT = {".md", ".txt", ".json", ".jsonl", ".yaml", ".yml", ".py", ".toml"}
HEADING = re.compile(r"(?m)^### ([^\n]+)\n")


def _git(repo: Path, *arguments: str) -> bytes:
    from alphalattice.capabilities.domain_contracts import spawn  # lazy: receipt Git reads

    result = spawn.run(
        ["git", "-C", str(repo), *arguments], capture_output=True, timeout=30, check=False
    )
    if result.returncode:
        reason = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"replay receipt cannot read {arguments[-1]}: {reason}")
    return result.stdout


def _named_changes(old: Mapping[str, Any], new: Mapping[str, Any]) -> set[str]:
    return {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}


def _sections(text: str) -> dict[str, str]:
    headings = list(HEADING.finditer(text))
    return {
        hit[1].strip("\x60 "): text[hit.end() : following.start() if following else None]
        for hit, following in zip(headings, [*headings[1:], None], strict=False)
    }


def _changes(repo: Path, base: str, head: str) -> list[Record]:
    seen = _git(repo, "diff", "--name-only", "-z", "--no-renames", base, head, "--")
    indexes = {
        rev: set(_git(repo, "ls-tree", "-r", "--name-only", "-z", rev).decode().split("\0"))
        for rev in (base, head)
    }
    changed = []
    for name in sorted(filter(None, seen.decode().split("\0"))):
        if PurePosixPath(name).suffix not in TEXT:
            continue
        before, after = (
            _git(repo, "show", f"{rev}:{name}") if name in indexes[rev] else b""
            for rev in (base, head)
        )
        refusals: set[str] = set()
        operations: set[str] = set()
        if name == REFUSALS:
            refusals = _named_changes(json.loads(before or b"{}"), json.loads(after or b"{}"))
        elif name == CATALOG:
            old, new = (json.loads(value or b"{}").get("entries", {}) for value in (before, after))
            refusals = {key.removesuffix(".detail") for key in _named_changes(old, new)}
        elif name == OPERATIONS:
            old, new = (json.loads(value or b"{}") for value in (before, after))
            operations = _named_changes(old.get("commands", {}), new.get("commands", {}))
            purposes = _named_changes(old.get("purposes", {}), new.get("purposes", {}))
            operations |= purposes
            for catalog in (old, new):
                operations |= {
                    words
                    for words, declaration in catalog.get("commands", {}).items()
                    if any(operation in purposes for operation in declaration)
                }
        elif name == COMMANDS:
            operations = _named_changes(_sections(before.decode()), _sections(after.decode()))
        changed.append(
            {
                "path": name,
                "old_sha256": integrity_sha256_replay_receipt(before)
                if name in indexes[base]
                else None,
                "new_sha256": integrity_sha256_replay_receipt(after)
                if name in indexes[head]
                else None,
                "refusals": sorted(refusals),
                "operations": sorted(operations),
            }
        )
    return changed


def _read_paths(call: step_fork.Call) -> set[str]:
    tool = call.ask["tool"]
    given = call.ask.get("input") or {}
    if not isinstance(given, dict) or call.block is None or call.block.get("is_error"):
        return set()
    if tool in {"Read", "read_file"}:
        return {given["file_path"]} if isinstance(given.get("file_path"), str) else set()
    if tool == "Skill":
        skill = given.get("skill")
        if not isinstance(skill, str):
            return set()
        if "/" in skill or "\\" in skill:
            return {skill}
        name = skill.rsplit(":", 1)[-1]
        return {f".claude/skills/{name}/SKILL.md"}
    if tool not in {"Shell", "Bash", "PowerShell"} or not isinstance(given.get("command"), str):
        return set()
    paths = set()
    for words, _, piped in shell_commands(given["command"], powershell=tool == "PowerShell"):
        if not piped and words[0].casefold() in READERS:
            paths.update(word for word in words[1:] if not word.startswith("-"))
    return paths


def _relative(name: str) -> str:
    return name.replace("\\", "/").removeprefix("./")


def _mentions(paths: set[str], changed: str) -> bool:
    expected = _relative(changed)
    return any(
        (named := _relative(path)) == expected
        or (
            "/" in expected
            and (named.startswith("/") or re.match(r"^[A-Za-z]:/", named))
            and named.endswith("/" + expected)
        )
        for path in paths
    )


def _operation(call: step_fork.Call) -> set[str]:
    tool, arguments = call.ask["tool"], call.ask.get("input") or {}
    if not isinstance(arguments, dict):
        return set()
    if isinstance(operation := arguments.get("operation"), str):
        return {operation}
    if tool in {"Bash", "PowerShell", "Shell"} and isinstance(
        command := arguments.get("command"), str
    ):
        return {
            name
            for name, _, script in stumbles.invocations(command, tool != "PowerShell")
            if not script
        }
    return set()


def _native(row: Record, session: codex_step.Recording | None) -> tuple[str | None, str | None]:
    meta, setup = row["metadata"], row["metadata"].get("setup") or {}
    model = meta.get("model")
    cli = (meta.get("versions") or {}).get("native_cli")
    if session is None:
        return model, cli
    records = session.rows
    if session.rollout is not None:
        cli = cli or records[0]["payload"].get("cli_version")
        for record in records:
            fields = record.get("payload") or {}
            if fields.get("call_id") == setup["request"]:
                break
            if record.get("type") == "turn_context":
                model = fields.get("model") or model
    else:
        for record in records:
            cli = record.get("version") or cli
            if record.get("uuid") == setup["at"]:
                model = (record.get("message") or {}).get("model") or model
                break
    return model, cli


def _mapping(rows: list[Record], changed: list[Record]) -> list[Record]:
    sessions: dict[tuple[Path, str], codex_step.Recording | None] = {}
    mapped = []
    for row in rows:
        meta = row["metadata"]
        if (meta.get("source"), meta.get("level")) != ("recorded", "step"):
            continue
        setup = meta.get("setup") or {}
        category = meta.get("failure_category")
        code = category.get("code") if isinstance(category, dict) else category
        guide = (meta.get("versions") or {}).get("guide_source_sha256")
        session = None
        paths: set[str] = set()
        operations: set[str] = set()
        if setup.get("kind") == "fork-step":
            source = setup["transcript"]
            leaf, digest = Path(source["path"]), source["blake3"]
            if (leaf, digest) not in sessions:
                try:
                    sessions[leaf, digest] = codex_step.recording(leaf, digest=digest)
                except step_fork.StepRefused:
                    sessions[leaf, digest] = None
            session = sessions[leaf, digest]
            if session is not None:
                for call in session.calls:
                    folder = _relative(call.ask.get("cwd") or "").rstrip("/")
                    paths |= {
                        _relative(path).removeprefix(folder + "/") if folder else _relative(path)
                        for path in _read_paths(call)
                    }
                    if (call.at, call.request) == (setup["at"], setup["request"]):
                        operations = _operation(call)
                        break
        reasons = []
        for change in changed:
            path = change["path"]
            if code in change["refusals"]:
                reasons.append({"path": path, "kind": "refusal", "key": code})
            if (
                guide
                and guide == change["old_sha256"]
                and PurePosixPath(path).name in {"AGENTS.md", "CLAUDE.md", "SKILL.md"}
            ):
                reasons.append({"path": path, "kind": "guide", "key": guide})
            if _mentions(paths, path):
                reasons.append({"path": path, "kind": "read", "key": path})
            for operation in sorted(operations.intersection(change["operations"])):
                reasons.append({"path": path, "kind": "help", "key": operation})
        if reasons:
            model, cli = _native(row, session)
            mapped.append(
                {
                    "id": row["id"],
                    "host": setup.get("host", meta.get("host")),
                    "model": model,
                    "cli_version": cli,
                    "reason": reasons,
                    "split": meta["split"],
                    "replayable": session is not None and bool(model and cli),
                    "transcript": setup.get("transcript", {}).get("path"),
                    "seal": setup.get("transcript", {}).get("blake3"),
                    "key_request": row["target"].get("request")
                    if isinstance(row.get("target"), dict)
                    else None,
                    "request": setup.get("request"),
                    "at": setup.get("at"),
                }
            )
    return mapped


def _engine_seals(repo: Path) -> dict[str, str]:
    seals = {}
    for name in ENGINES:
        with (repo / name).open("rb") as handle:
            seals[name] = whole_digest(handle)
    return seals


def _index_reference(repo: Path, index: Path, out: Path) -> Record:
    run = step_fork.owning_run(out)
    for kind, root in (("product", repo.resolve()), ("run", run)):
        if index.is_relative_to(root):
            return {"kind": kind, "path": index.relative_to(root).as_posix()}
    return {"kind": "external", "path": str(index)}


def _retained_index(receipt: Path) -> Path:
    return receipt.with_name(receipt.stem + "-index-evidence.jsonl")


def _read_index(repo: Path, reference: Record, receipt: Path) -> bytes:
    if not isinstance(reference, dict) or not isinstance(reference.get("path"), str):
        raise ValueError("the replay receipt has no stable index reference")
    kind, path = reference.get("kind"), Path(reference["path"])
    if kind == "external" and path.is_absolute():
        return path.read_bytes()
    if kind not in {"run", "product"} or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"the replay receipt names an invalid index: {reference}")
    if kind == "product":
        return (repo / path).read_bytes()
    run = step_fork.owning_run(receipt.absolute())
    try:
        return (run / path).read_bytes()
    except FileNotFoundError:
        if "State: active" in (run / "README.md").read_text("utf-8"):
            raise
        return _retained_index(receipt).read_bytes()


def _snapshot(
    repo: Path, data: bytes, reference: Record, base: str, head: str, card: str
) -> Record:
    """The inputs and the mapped item set a receipt attests to."""
    base, head = (
        _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        .decode()
        .strip()
        for ref in (base, head)
    )
    rows = [json.loads(line) for line in data.splitlines() if line.strip()]
    changed = _changes(repo, base, head)
    return {
        "base": base,
        "head": head,
        "card": card,
        "index": reference,
        "index_sha256": integrity_sha256_replay_receipt(data),
        "items_scanned": len(rows),
        "changes": changed,
        "engines": _engine_seals(repo),
        "mapped": _mapping(rows, changed),
    }


def identity(inputs: Record) -> str:
    data = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()
    return tagged_blake3(identity_blake3(b"replay-receipt-v1\0" + data))


def current(repo: Path, receipt: Record, *, head: str, path: Path) -> Record:
    """Recompute receipt inputs at its current location without starting any forks."""
    reference = receipt["index"]
    data = _read_index(repo, reference, path)
    inputs = _snapshot(repo, data, reference, receipt["base"], head, receipt["card"])
    live = {}
    for change in inputs["changes"]:
        path = repo / change["path"]
        live[change["path"]] = (
            integrity_sha256_replay_receipt(path.read_bytes()) if path.is_file() else None
        )
    if (
        identity(inputs) != receipt["fingerprint"]
        or (receipt["verdict"] == "UNREAD") != (not inputs["mapped"])
        or any(live[change["path"]] != change["new_sha256"] for change in inputs["changes"])
    ):
        raise ValueError("replay receipt is stale for the current text or recorded steps")
    return inputs


def _binding(inputs: Record, receipt: Path, ids: list[str], plan: Record) -> Record:
    mapped = {row["id"]: row for row in inputs["mapped"]}
    try:
        chosen = [mapped[sample] for sample in dict.fromkeys(ids)]
    except KeyError as error:
        raise ValueError(f"replay receipt does not map {error.args[0]}") from error
    hosts = {item["host"] for item in chosen}
    if len(hosts) != 1 or not hosts <= HOSTS or not all(item["replayable"] for item in chosen):
        raise ValueError("a replay receipt plan needs replayable items from one host")
    seals = {str(Path(item["transcript"])): item["seal"] for item in chosen}
    if (
        plan["requests"] != [item["request"] for item in chosen]
        or plan.get("transcript_seals") != seals
        or plan["transcripts"] != list(seals)
        or plan.get("key_requests") != {item["at"]: item["key_request"] for item in chosen}
    ):
        raise ValueError("the replay receipt plan inputs differ from its mapped items")
    return {
        "receipt": str(receipt.resolve()),
        "ids": [item["id"] for item in chosen],
        "host": chosen[0]["host"],
        "fingerprint": identity(inputs),
    }


def plan_binding(repo: Path, receipt: Path, ids: list[str], plan: Record) -> Record:
    document = json.loads(receipt.read_bytes())
    return _binding(current(repo, document, head="HEAD", path=receipt), receipt, ids, plan)


def _changed_places(repo: Path, inputs: Record, item: Record, old: str, new: str) -> list[str]:
    locations = []
    paths = {why["path"] for why in item["reason"]}
    for change in inputs["changes"]:
        path = change["path"]
        if path not in paths or not (change["old_sha256"] and change["new_sha256"]):
            continue
        before, after = (
            _git(repo, "show", f"{inputs[rev]}:{path}").decode() for rev in ("base", "head")
        )
        if new in after and before != after and (new not in before or old not in after):
            locations.extend(
                f"{path}:{n}" for n, line in enumerate(before.splitlines(), 1) if old in line
            )
    return locations


def checked_plan(repo: Path, plan: Record) -> tuple[Record | None, dict[str, list[str]]]:
    if (binding := plan.get("receipt")) is None:
        return None, {}
    receipt = Path(binding["receipt"])
    document = json.loads(receipt.read_bytes())
    inputs = current(repo, document, head="HEAD", path=receipt)
    if binding != _binding(inputs, receipt, binding["ids"], plan):
        raise ValueError("the replay receipt plan is stale")
    items = {item["id"]: item for item in inputs["mapped"]}
    changes, places = plan.get("changes") or {}, {}
    if set(changes) - {items[sample]["at"] for sample in binding["ids"]}:
        raise ValueError("a replay receipt plan proposes text outside its mapped items")
    for sample in binding["ids"]:
        item = items[sample]
        if item["at"] not in changes:
            continue
        old, new = changes[item["at"]]
        answer = (plan.get("answers") or {}).get(item["at"])
        if answer is not None and answer["build"] != document["head"]:
            raise ValueError(f"the proposed answer is from a different build: {sample}")
        if (
            not old
            or not new
            or old == new
            or not (product_places := _changed_places(repo, inputs, item, old, new))
        ):
            raise ValueError(f"the proposed words do not match the recorded text change: {sample}")
        places[item["at"]] = product_places
    return binding, places


def _arms(result: Record) -> Record:
    counts = {}
    for side in step_fork.ARMS:
        metrics = result["arms"][side]
        readings, matches, complete = (
            metrics[name] for name in ("readings", "matches", "complete")
        )
        if not (
            type(readings) is int
            and type(matches) is int
            and 0 <= matches <= readings
            and type(complete) is bool
        ):
            raise ValueError("the fork report has invalid arm counts")
        counts[side] = {"readings": readings, "matches": matches, "complete": complete}
    return counts


def _report_rows(inputs: Record, reports: list[Record]) -> dict[str, Record]:
    mapped = {item["id"]: item for item in inputs["mapped"]}
    measured = {}
    for report in reports:
        binding = report.get("receipt") or {}
        if binding.get("fingerprint") != identity(inputs):
            raise ValueError("the fork report is stale for this replay receipt")
        named = {key: mapped[key] for key in binding["ids"]}
        steps = {
            (Path(row["friction"]["transcript"]), row["friction"]["request"]): row
            for row in report["steps"]
        }
        unavailable = {
            (Path(row["transcript"]), row["request"]) for row in report.get("skipped", [])
        }
        for key, item in named.items():
            if key in measured or item["host"] != binding["host"]:
                raise ValueError(f"the fork report does not own a unique mapped item: {key}")
            if item["at"] not in report.get("proposed", []):
                continue
            location = Path(item["transcript"]), item["request"]
            result = steps.get(location)
            if result is None and location not in unavailable:
                continue
            if (
                result is not None
                and "arms" not in result
                and not result.get("outcome", "").startswith(
                    ("refused:", "stopped:", "no product source:")
                )
            ):
                continue
            if result is None or "arms" not in result:
                measured[key] = {
                    "verdict": "UNREPLAYABLE",
                    "arms": {
                        side: {"readings": 0, "matches": 0, "complete": False}
                        for side in step_fork.ARMS
                    },
                    "cost": None,
                }
                continue
            friction = result["friction"]
            if (friction["host"], friction["at"], friction["key_request"]) != (
                item["host"],
                item["at"],
                item["key_request"],
            ):
                raise ValueError(f"the fork report used another key for mapped item {key}")
            arms = _arms(result)
            cost = {}
            for side in step_fork.ARMS:
                forks = [
                    fork.get("tokens")
                    for fork in (report.get("codex") or {}).get("forks", [])
                    if fork["arm"] == side and fork["step"] == f"step-{result['step']}"
                ]
                tokens = [
                    token.get("total_tokens") if isinstance(token, dict) else token
                    for token in forks
                ]
                metrics = result["arms"][side]
                prices = metrics["own_cost_usd"]
                if not isinstance(prices, list) or any(
                    type(price) not in {int, float} or not isfinite(price) or price < 0
                    for price in prices
                ):
                    raise ValueError("the fork report has an invalid arm cost")
                cost[side] = {
                    "usd": sum(prices)
                    if prices and len(prices) == len(metrics["actions"])
                    else None,
                    "tokens": sum(tokens)
                    if tokens and all(type(t) is int for t in tokens)
                    else None,
                }
            measured[key] = {"arms": arms, "cost": cost}
    return measured


def document(
    inputs: Record,
    reports: list[Record],
    gain: Callable[[Record], bool],
    previous: Record | None = None,
) -> Record:
    measured = (
        {}
        if previous is None
        else {
            item["id"]: {field: item[field] for field in ("arms", "cost", "verdict")}
            for item in previous["items"]
            if item["verdict"] != "INCOMPLETE"
        }
    )
    measured.update(_report_rows(inputs, reports))
    items = []
    for row in inputs["mapped"]:
        result = measured.get(row["id"])
        empty = {
            "arms": {
                side: {"readings": 0, "matches": 0, "complete": False} for side in step_fork.ARMS
            },
            "cost": None,
        }
        if not row["replayable"]:
            result = empty | {"verdict": "UNREPLAYABLE"}
        elif result is None:
            result = empty | {"verdict": "INCOMPLETE"}
        elif "verdict" not in result:
            arms = result["arms"]
            result["verdict"] = (
                ("PASS" if gain(arms) else "FAIL")
                if all(side["complete"] for side in arms.values())
                else "UNREPLAYABLE"
            )
        items.append(
            {key: row[key] for key in ("id", "host", "model", "cli_version", "reason")} | result
        )
    verdicts = {item["verdict"] for item in items}
    verdict = next(
        (v for v in ("INCOMPLETE", "UNREPLAYABLE", "FAIL", "PASS") if v in verdicts), "UNREAD"
    )
    return {key: value for key, value in inputs.items() if key != "mapped"} | {
        "fingerprint": identity(inputs),
        "verdict": verdict,
        "items": items,
    }


def _destination(path: Path) -> Path:
    path = path.absolute()
    run = step_fork.owning_run(path)
    out = owned_folder(run, path.relative_to(run).as_posix(), workshop_run_root(run))
    if out.parent.resolve() != out.parent:
        raise ValueError("the replay receipt must be inside its run's physical folder")
    return out


def _publish(path: Path, data: bytes) -> None:
    path = _destination(path)
    with NamedTemporaryFile(
        mode="wb", dir=path.parent, prefix=".replay-receipt-", delete=False
    ) as stream:
        temporary = Path(stream.name)
        stream.write(data)
    try:
        replace_with_retry(temporary, path, delays=DURABLE_REPLACE_DELAYS)
    finally:
        temporary.unlink(missing_ok=True)


def receipt(
    repo: Path,
    index: Path,
    base: str,
    head: str,
    card: str,
    out: Path,
    reports: list[Path],
    gain: Callable[[Record], bool],
) -> str:
    """Write the text replay receipt from sealed inputs and available host reports."""
    out = _destination(out)
    index = index.resolve()
    reference = _index_reference(repo, index, out)
    data = index.read_bytes()
    inputs = _snapshot(repo, data, reference, base, head, card)
    previous = json.loads(out.read_bytes()) if out.exists() else None
    if previous is not None and previous["fingerprint"] != identity(inputs):
        raise ValueError("the existing replay receipt is stale; use a new receipt path")
    answer = document(inputs, [json.loads(path.read_bytes()) for path in reports], gain, previous)
    if reference["kind"] == "run":
        kept = _retained_index(out)
        if not kept.exists():
            _publish(kept, data)
        elif kept.read_bytes() != data:
            raise ValueError("the retained index is stale for this replay receipt")
    data = (json.dumps(answer, indent=2, ensure_ascii=False) + "\n").encode()
    _publish(out, data)
    return answer["verdict"]
