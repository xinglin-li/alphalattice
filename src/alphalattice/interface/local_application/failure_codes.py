"""What a failure may say to its caller: a typed product code, never exception text.

Owners raise codes -- dotted names (`research_experiment.input_not_admitted`) or enum names
(`TASK_EXECUTION_INTERRUPTED`) -- optionally suffixed after `:` with identifiers and bounds
(`:10<100`, `:2 of 1`). Anything else -- an exception message, a path, a quoted key, a
document -- is not served or persisted: its name has a space, or it has a quote or a path
separator, which a code never has. The Web handler, the Agent bridge, the activity ledger and the
recovery view say a typed code instead, and the Host's log keeps the detail under an
incident that code carries: a caller learns that something failed
and where to look, never the Host's internals.
"""

from __future__ import annotations

import logging  # only a withheld failure is logged; a call's imports are its cost (W12)
import os
import re
import subprocess
import sys
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from alphalattice.capabilities.domain_contracts.project_layout import command_prefix
from alphalattice.interface.local_application import cli_invocation
from alphalattice.interface.local_application.cli_contract import schema_request
from alphalattice.interface.local_application.thin_cli import HostContact, host_contact_failure
from alphalattice.kernel.config import backup_root, cache_root, data_root
from alphalattice.kernel.files import resolved_path
from alphalattice.kernel.identity import identity_blake3, is_blake3

from .cli_contract import (
    LocalResearchClientError as LocalResearchClientError,
)
from .cli_contract import (
    OccupiedHost as OccupiedHost,
)
from .cli_contract import (
    WorkspaceAbsence as WorkspaceAbsence,
)
from .cli_contract import (
    command_table,
    entry,
    error_projection,
    join,
    refusal_words,
    schema_error_path,
    shell,
    worded,
)

if TYPE_CHECKING:
    from pydantic import ValidationError

FAILURE_DETAIL_WITHHELD = "activity.failure_detail_withheld"
"""Served or persisted in place of any failure text that is not a typed product code."""

DOCUMENT_REFUSALS: Final = frozenset(
    {
        "local_client.document_empty",
        "local_client.document_not_mapping",
        "local_client.document_unreadable",
        "local_client.request_invalid",
    }
)

_FAILURE_CODE = re.compile(
    r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*(?::[A-Za-z0-9_.,:<>=+\- ]{1,160})?$"
)
_FIELD = re.compile(r"^[A-Za-z0-9_]{1,64}$")
_FAILURE_FIELDS = frozenset({"failure_code", "refused", "latest_failure_code"})


def host_contact_error(contact: HostContact) -> LocalResearchClientError:
    """Keep only the authenticated holder's workspace and its stop; its descriptor keeps the
    address."""
    error = LocalResearchClientError(host_contact_failure(contact))
    if contact.status == "OCCUPIED" and contact.record is not None:
        workspace = contact.record["workspace"]
        stop = join([*entry(workspace, ("host", "stop"), full=True)], shell())
        error.occupied_host = {"workspace": workspace, "stop_command": stop}
        if contact.other_build:
            error.occupied_host["serve_command"] = join(
                [*entry(workspace, ("serve",), full=True)], shell()
            )
            version = contact.record.get("build_version")
            if isinstance(version, str) and re.fullmatch(r"[0-9][0-9A-Za-z.!+-]{0,63}", version):
                error.occupied_host["build_version"] = version
            code = contact.record.get("build_code")
            if isinstance(code, str) and is_blake3(code):
                error.occupied_host["build_code"] = code
    return error


def host_contact_detail(holder: OccupiedHost, default: str) -> str:
    # The existing serve command names the targeted workspace.
    if "serve_command" not in holder:
        return str(worded(default))
    build = " / ".join(
        item for item in (holder.get("build_version"), holder.get("build_code")) if item
    )
    if build:
        return str(worded("host.contact.other_build", slots={"build": build}))
    return str(worded("host.contact.other_build_unknown"))


def client_recovery_fields(error: LocalResearchClientError) -> dict[str, Any]:
    """Carry the bounded recovery fields the client made available to its caller."""
    return {
        **(error.occupied_host or {}),
        **{
            name: value
            for name in ("document_location", "document_size", "short_reference")
            if (value := getattr(error, name)) is not None
        },
    }


def safe_failure_code(value: object) -> str | None:
    """The value itself when it is a typed product failure code, else nothing."""
    if isinstance(value, str) and len(value) <= 200 and _FAILURE_CODE.match(value):
        return value
    return None


def owner_failure_code(error: BaseException) -> str | None:
    """Read an owner's code independently of its exception's inheritance.

    Args:
        error: A raised refusal or an unexpected failure.

    Returns:
        A bounded explicit code (``failure_code``, ``failure.code`` or ``code``), or
        the dotted/enum code a string-code owner raises. Prose, paths, HTTP integers
        and unrelated exception arguments are never treated as a refusal.
    """

    def admitted(value: object) -> str | None:
        code = safe_failure_code(value)
        if code is not None:
            return code
        # Some owners append diagnostic prose to a named refusal. Keep its dotted
        # identity, withholding an inadmissible suffix rather than serving that prose.
        if isinstance(value, str):
            head, separator, _detail = value.partition(":")
            if separator and "." in head:
                return safe_failure_code(head)
        return None

    failure = getattr(error, "failure", None)
    for value in (
        getattr(error, "failure_code", None),
        getattr(failure, "code", None),
        getattr(error, "code", None),
    ):
        code = admitted(value)
        if code is not None:
            return code
    # A code raised as text is one argument, not a formatted multi-argument failure.
    if len(error.args) == 1:
        code = admitted(error.args[0])
        if code is not None:
            name = code.partition(":")[0]
            if "." in name or name.isupper():
                return code
    return None


def setup_failure(error: Exception) -> dict[str, object]:
    """Word a setup failure without serving exception messages, URLs or headers.

    Args:
        error: The failed setup's exception, including a bounded chain of causes.

    Returns:
        The owner's code when present, otherwise a typed, sanitized cause and door words.
        The setup entry supplies its own input context and lawful continuation.
    """
    causes: list[dict[str, object]] = []
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        code = owner_failure_code(current)
        if code is not None:
            cause: dict[str, object] = {"kind": "PRODUCT", "code": code}
        else:
            name = type(current).__name__
            response = getattr(current, "response", None)
            status = getattr(response, "status_code", None)
            status = status if type(status) is int else getattr(current, "code", None)
            if type(status) is int and 100 <= status <= 599:
                code = f"setup.http_failed:{status}"
                cause = {"kind": "HTTP", "status": status}
            elif isinstance(current, subprocess.CalledProcessError):
                code = f"setup.command_failed:{current.returncode}"
                cause = {"kind": "COMMAND", "exit_code": current.returncode}
            elif isinstance(current, (ConnectionError, TimeoutError)) or any(
                cls.__name__ in {"RequestError", "URLError"} for cls in type(current).__mro__
            ):
                code = f"setup.network_failed:{name}"
                cause = {"kind": "NETWORK", "exception": name}
            elif isinstance(current, OSError):
                code = f"setup.file_unavailable:{name}"
                cause = {"kind": "OS", "exception": name}
                if current.errno is not None:
                    cause.update(errno=current.errno, message=os.strerror(current.errno))
                if sys.platform == "win32" and current.winerror is not None:
                    cause["winerror"] = current.winerror
            elif isinstance(current, (ValueError, KeyError, TypeError)):
                code = f"setup.input_invalid:{name}"
                cause = {"kind": "INPUT", "exception": name}
            else:
                code = f"setup.unexpected_failure:{name}"
                cause = {"kind": "UNEXPECTED", "exception": name}
        causes.append({**cause, "failure_code": code})
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    code = str(causes[0]["failure_code"])
    words = refusal_words(code) or refusal_words(f"setup.owner_refused:{code}")
    return {"status": "REFUSED", "failure_code": code, **words, "causes": causes}


def public_failure(error: BaseException, fallback: str, *, traceback: bool = False) -> str:
    """The code a caller may see for `error`, the same for the same failure at every entry.

    The owner's own code when it raised one. A request that fails validation names each
    field and the owner's code for it (`fallback:top_k=TOP_K_OUTSIDE_ADMITTED_RANGE`), never
    the value. Anything else is `fallback:<exception class>:<incident>`, the incident a digest
    of the failure, with the detail and any requested traceback logged under it.
    """
    code = owner_failure_code(error)
    if code is not None:
        return code
    # The Alpha readback owner predates typed refusals; preserve its implementation identity.
    if (
        type(error).__name__ == "AlphaDevelopmentArtifactReadbackError"
        and type(error).__module__
        == "alphalattice.investment.alpha_research.experiments.development_artifacts"
        and error.args == ("Alpha JSON requested identity is invalid",)
    ):
        return "alpha_research.development_artifact_identity_invalid"
    if isinstance(error, ValueError):
        code = safe_failure_code(str(error))
        if code is not None:
            return code
    from pydantic import ValidationError  # lazy: only uncoded failures need model inspection.

    if isinstance(error, ValidationError):
        fields = []
        schema = error.__dict__.get("request_location_schema")
        prefix = error.__dict__.get("request_location_prefix", ())
        for item in error.errors(include_input=False, include_url=False):
            path = (*prefix, *item["loc"])
            location = ".".join(
                map(str, schema_error_path(path, schema)[0] if schema is not None else path)
            )
            cause = (item.get("ctx") or {}).get("error")
            reason = (
                owner_failure_code(cause)
                if isinstance(cause, BaseException)
                else safe_failure_code(str(cause))
                if cause is not None
                else None
            )
            fields.append(
                f"{location if all(_FIELD.match(p) for p in location.split('.')) else 'field'}"
                f"={reason or item.get('type', 'invalid')}"
            )
        # As many fields as the code holds, the rest counted: a document broken in many places
        # still refuses by its fields, never as a fingerprint.
        for count in range(len(fields), 0, -1):
            rest = len(fields) - count
            shown = ",".join(fields[:count]) + (f",+{rest}" if rest else "")
            code = safe_failure_code(f"{fallback}:{shown}")
            if code is not None:
                return code
    name = type(error).__name__
    return _withheld(
        f"{name}: {error}", prefix=f"{fallback}:{name}", exception=error if traceback else None
    )


def unforeseen_refusal(error: Exception) -> dict[str, Any]:
    """The answer to a failure that no owner of the call had foreseen, at a door's outermost catch.

    Args:
        error: What reached the door.

    Returns:
        The owner's code, or the kind of the error and the digest under which the local log keeps
        its text. Of a system's error also the standard word of its number and, inside a folder
        that the answers name anyway, the path.
    """
    of_system = isinstance(error, OSError)
    kind = "local_client.system_refused" if of_system else "local_client.unforeseen_failure"
    code = public_failure(error, kind, traceback=True)
    words = refusal_words(code)
    if isinstance(error, OSError) and "detail" in words:
        told = type(error).__name__ if error.errno is None else os.strerror(error.errno)
        if (at := _own_path(error.filename)) is not None:
            told = f"{told}: {at}"
        words["detail"] = str(words["detail"]).replace("{told}", told)
    return {"status": "REFUSED", "failure_code": code, **words}


def _own_path(name: object) -> Path | None:
    """The path a system's error names, where it lies in a folder of AlphaLattice's own or in the
    one that is worked in; any other may be private, and only the local log has it."""
    if not isinstance(name, str):
        return None
    try:
        at = resolved_path(name)
        own = (data_root(), cache_root(), backup_root(), cli_invocation.cwd())
        return at if any(at.is_relative_to(resolved_path(one)) for one in own) else None
    except (OSError, ValueError, RuntimeError):
        return None


_UNTYPED: Final = re.compile(r"^[a-z0-9_.]+:[A-Z][A-Za-z0-9_]*:[0-9a-f]{8}$")
"""A code `public_failure` gives an exception without a product code: `fallback:Type:digest`."""


def untyped_failure(code: str) -> bool:
    """Whether a code is an exception that reached an answer without a product code.

    A crash, or an owner's failure that names no rule, which a caller cannot act on.

    Args:
        code: A failure code as answered.

    Returns:
        True for `fallback:<exception class>:<digest>`.
    """
    return bool(_UNTYPED.match(code))


def _request_schema(request: Mapping[str, object]) -> dict[str, Any]:
    from .portfolio_research import request_document_schema  # lazy: invalid requests only

    operation = request.get("operation")
    contract = command_table()["fields"].get(operation, {}) if isinstance(operation, str) else {}
    return request_document_schema(frozenset(contract.get("allowed", ())))


def bind_request_failure(
    error: ValidationError, request: Mapping[str, object], *, wrapper: str | None = None
) -> None:
    """Keep the failing operation's schema and wrapper with its original validation error."""
    schema = _request_schema(request)
    if wrapper is not None:
        schema = {"properties": {wrapper: schema}, "$defs": schema.get("$defs", {})}
        error.__dict__["request_location_prefix"] = (wrapper,)
    error.__dict__["request_location_schema"] = schema
    error.__dict__["request_location_operation"] = request.get("operation")


def bound_failure_details(error: BaseException, code: str) -> dict[str, object]:
    """Project a bound validation failure without altering its transport refusal code."""
    if "request_location_schema" not in error.__dict__:
        return {}
    return located_failure(error, code)


def located_failure(
    error: BaseException,
    fallback: str,
    *,
    request: Mapping[str, object] | None = None,
    schema: Mapping[str, Any] | None = None,
) -> dict[str, object]:
    """The code an answer gives for `error`, and each field a contract refused.

    One shape at every operation: a document that fails its contract answers the owner's code
    (`fallback`), its fields by location (`fields`, each a path), the reason for each by its
    dotted path (`reasons`: the owner's code where its validator raised one, else the
    contract's error type) and the contract's words (`message`), never a value. Any other
    failure answers the code `public_failure` gives.
    """
    from pydantic import ValidationError  # lazy: only document refusals need model inspection.

    if not isinstance(error, ValidationError):
        failure = {"failure_code": public_failure(error, fallback)}
        return {**failure, **error_projection(failure)}

    bound_schema = error.__dict__.get("request_location_schema")
    if schema is None:
        schema = bound_schema
    if schema is None and fallback == "local_client.request_invalid" and request is not None:
        schema = _request_schema(request)

    fields: list[list[str]] = []
    paths: list[tuple[Any, ...]] = []
    reasons: dict[str, str] = {}
    allowed: dict[str, list[str]] = {}
    words: list[str] = []
    operation = (
        request.get("operation")
        if request is not None
        else error.__dict__.get("request_location_operation")
    )
    judge = operation == "STRATEGY_JUDGE"
    lengths: dict[str, dict[str, int]] = {}
    items = error.errors(include_input=judge, include_url=False)
    prefix = error.__dict__.get("request_location_prefix", ())
    locations = [(*prefix, *item["loc"]) for item in items]
    located = [tuple(map(str, path)) for path in locations]
    for item, path, place in zip(items, locations, located, strict=True):
        kind = str(item.get("type", "invalid"))
        # A list whose item failed counts only the items that passed: its "too short" is that
        # failure again, never a reason of its own.
        if kind == "too_short" and any(
            len(other) > len(place) and other[: len(place)] == place for other in located
        ):
            continue
        cause = (item.get("ctx") or {}).get("error")
        if not item["loc"] and (field := getattr(cause, "request_field", None)) is not None:
            path = (*path, field)
            place = tuple(map(str, path))
        location = (
            [str(part) for part in schema_error_path(path, schema)[0]]
            if schema is not None
            else list(place)
        )
        code = (
            owner_failure_code(cause)
            if isinstance(cause, BaseException)
            else safe_failure_code(str(cause))
            if cause is not None
            else None
        )
        # A validator's own text is the owner's code or withheld: it may carry the value.
        reason = code or kind
        named = re.fullmatch(
            r"portfolio_research\.operation_field_(required|not_allowed):(.+)", reason
        )
        if named:
            paths.extend((*path, name) for name in named[2].split(","))
            words.append(_contract_fields(named, location, cause, (fields, reasons, allowed)))
            continue
        paths.append(path)
        fields.append(location)
        reasons[".".join(location)] = reason
        # A bound validator's diagnostic can also include supplied text for built-in kinds.
        said = (
            reason
            if bound_schema is not None or kind == "value_error"
            else str(item.get("msg", kind))
        )
        field = ".".join(location)
        maximum = (item.get("ctx") or {}).get("max_length")
        value = item.get("input")
        if (
            judge
            and kind == "string_too_long"
            and isinstance(maximum, int)
            and isinstance(value, str)
        ):
            over = len(value) - maximum
            lengths[field] = {"max_length": maximum, "over_by": over}
            said = str(
                worded("strategy_judge.field_too_long", slots={"maximum": maximum, "over": over})
            )
        # An owner's code says what its rule expects, in its own words.
        expected = refusal_words(code).get("detail") if code is not None else None
        words.append(f"{field}: {said}" + (f" ({expected})" if expected else ""))
    answer: dict[str, object] = {
        "failure_code": fallback,
        "fields": fields,
        "reasons": reasons,
        "message": "; ".join(words)[:600],
        **({"allowed_fields": allowed} if allowed else {}),
        **({"lengths": lengths} if lengths else {}),
    }
    if reasons == {"experience_known_at": "experience.known_at_invalid"}:
        code = reasons["experience_known_at"]
        answer["message_id"] = code
        answer.update(refusal_words(code))
    if request is not None and not judge:
        answer["next_action"] = "READ_CAPABILITIES_SCHEMA"
        answer.update(_way_back(fields, reasons, request, fallback))
    return {
        **answer,
        **error_projection(answer, locations=paths, schema=schema),
    }


def _contract_fields(
    named: re.Match[str],
    location: list[str],
    cause: object,
    into: tuple[list[list[str]], dict[str, str], dict[str, list[str]]],
) -> str:
    """A request's field contract: each field it refused where it sits, and the fields its
    operation takes, written `into` the refusal's fields, reasons and allowed fields."""
    fields, reasons, allowed = into
    paths = [[*location, name] for name in named[2].split(",")]
    fields.extend(paths)
    reasons.update({".".join(path): named[0] for path in paths})
    takes = getattr(cause, "allowed", None)
    if takes is not None:
        allowed[".".join(location)] = list(takes)
    said = ", ".join(".".join(path) for path in paths) + ": " + named[1].replace("_", " ")
    return said + (f"; it takes {', '.join(takes)}" if takes else "")


def _way_back(
    fields: list[list[str]], reasons: Mapping[str, str], request: Mapping[str, object], code: str
) -> dict[str, object]:
    """A refused request's way back: the same request corrected where only a field sent empty
    broke it, else a read of the named field's valid values; none where neither stands."""

    wait_field = set(reasons) == {"wait_seconds"} or reasons == {
        "": "local_application.wait_seconds_invalid"
    }
    if request.get("operation") == "STATUS" and wait_field:
        try:
            task = str(UUID(str(request.get("task_id"))))
        except ValueError:
            return {}
        return {
            **refusal_words("local_application.wait_seconds_invalid"),
            "next_requests": {"wait": {"operation": "STATUS", "task_id": task}},
        }
    corrected = _without_empty(fields, request) or _named_operation(reasons, request)
    read = {} if corrected is not None else _request_read(reasons, request)
    if corrected is None and not read:
        return {}
    return {
        "detail": refusal_words(code)["detail"],
        "next_action": "READ_VALID_VALUES_AND_CORRECT_THE_NAMED_FIELD"
        if corrected is None
        else "SEND_THE_CORRECTED_REQUEST",
        "next_requests": {
            **({"valid_values": read} if corrected is None else {"corrected": corrected}),
            "schema": schema_request(str((corrected or request)["operation"])),
        },
        "schema_command": [
            *command_prefix(),
            "schema",
            "show",
            (corrected or request)["operation"],
        ],
    }


_PLAN_HASHES = ("update_plan_hash", "plan_hash")
"""The fields a caller names a saved research update plan by."""


def _named_operation(
    reasons: Mapping[str, str], request: Mapping[str, object]
) -> dict[str, object] | None:
    """A request whose fields are another operation's, sent again as that one: a goal's
    completion without its operation as GOAL_SUBMIT, and a strategy's RUN naming only a saved
    research update plan as that plan's run (RESEARCH_UPDATE_RUN); offered only where the
    request contract then admits it, so it is sent again, never rebuilt."""
    from alphalattice.interface.local_application.portfolio_research import (  # lazy: cycle
        PortfolioResearchRequestDocument,
    )

    planned = [request[key] for key in _PLAN_HASHES if key in request]
    if reasons == {"operation": "missing"} and "goal_submission" in request:
        corrected = {**request, "operation": "GOAL_SUBMIT"}
    elif request.get("operation") == "RUN" and len(planned) == len(request) - 1 == 1:
        corrected = {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": planned[0]}
    else:
        return None
    try:
        PortfolioResearchRequestDocument.model_validate(corrected)
    except ValueError:
        return None
    return corrected


def _without_empty(
    fields: list[list[str]], request: Mapping[str, object]
) -> dict[str, object] | None:
    """An optional field sent empty ("", [] or {}) means none: the same request with it null,
    else without it, offered only where the request contract then admits it."""
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchRequestDocument,
    )

    for null in (True, False) if fields and all(fields) else ():
        corrected: dict[str, object] = deepcopy(dict(request))
        for *parents, name in fields:
            holder: object = corrected
            for part in parents:
                holder = holder.get(part) if isinstance(holder, dict) else None
            if not isinstance(holder, dict) or holder.get(name, 0) not in ("", [], {}):
                return None
            holder[name] = None
            if not null:
                del holder[name]
        try:
            PortfolioResearchRequestDocument.model_validate(corrected)
        except ValueError:
            continue
        return corrected
    return None


def _request_read(reasons: Mapping[str, str], request: Mapping[str, object]) -> dict[str, object]:
    """Read valid values without choosing work or assuming a refused member's credentials."""

    if "operation" in reasons:
        return {}
    if "evidence_setup" in reasons:
        return {**schema_request(str(request["operation"]))}
    # A completed Task can offer an unbound replan with no recovery context.
    if "strategy_package_id" in reasons:
        return {"operation": "WORKSPACE_SHOW"}
    if "update_plan_hash" in reasons:
        return {"operation": "ACTIVITY_LIST", "limit": 200}
    if "update_task_id" in reasons:
        return {"operation": "TASKS"}
    if "task_id" in reasons and request.get("operation") == "DATA_UPDATE_READBACK":
        return {"operation": "TASKS"}
    if set(reasons) == {"input_binding_hash"} and request.get("operation") == "EXPERIMENT_PLAN":
        return {"operation": "RESEARCH_INPUTS"}
    if set(reasons) == {"input_binding_hash"} and request.get("operation") == "EXPERIMENT_CONTROLS":
        return {
            "operation": "EXPERIMENT_CONTROLS",
            **{
                key: request[key]
                for key in ("research_input_id", "experiment_kind")
                if key in request
            },
        }
    if (
        request.get("operation") in {"TASK_RECOVERY", "RECOVER"}
        or request.get("recovery_task_id")
        or request.get("recovery_task_hash")
    ):
        field = "recovery_task_id" if request.get("recovery_task_id") else "task_id"
        if field in reasons:
            return {"operation": "TASKS"}
        try:
            task = str(UUID(str(request.get(field))))
        except ValueError:
            return {"operation": "TASKS"}
        return {"operation": "TASK_RECOVERY", "task_id": task}
    if any(name.startswith("committee_message") for name in reasons) and {
        "committee_role",
        "committee_key",
    }.isdisjoint(reasons):
        try:
            read: dict[str, object] = {
                "operation": "COMMITTEE_READ",
                "update_task_id": str(UUID(str(request.get("update_task_id")))),
            }
        except ValueError:
            return {"operation": "TASKS"}
        read.update({k: request[k] for k in ("committee_role", "committee_key") if k in request})
        return read
    if request.get("operation") == "COMMITTEE_SUBMIT":
        return {**schema_request("COMMITTEE_SUBMIT")}
    return {}


def typed_failures(body: dict[str, object]) -> dict[str, object]:
    """The answer with every failure field a typed code, at any depth.

    A field that should hold a code (`failure_code`, `refused`, `latest_failure_code`) and
    holds anything else -- an exception message, a path -- is `FAILURE_DETAIL_WITHHELD`, as
    the activity ledger persists it, and the text goes to the Host's log. One scrub at the
    operation boundary, so no site that answers with `str(error)` can hand its text to the
    Web, the CLI or an Agent.
    Unchanged parts are returned as they were, not copied.
    """

    def walk(value: object) -> object:
        if isinstance(value, dict):
            changed: dict[object, object] | None = None
            for key, item in value.items():
                new: object
                if key in _FAILURE_FIELDS and isinstance(item, str) and item:
                    new = item if safe_failure_code(item) else _withheld(item, incident=False)
                else:
                    new = walk(item)
                if new is not item:
                    changed = dict(value) if changed is None else changed
                    changed[key] = new
            return value if changed is None else changed
        if isinstance(value, list):
            items = [walk(item) for item in value]
            return value if all(a is b for a, b in zip(items, value, strict=True)) else items
        return value

    result = walk(body)
    assert isinstance(result, dict)
    return result


def _withheld(
    text: str,
    *,
    prefix: str = FAILURE_DETAIL_WITHHELD,
    incident: bool = True,
    exception: BaseException | None = None,
) -> str:
    """`prefix:<incident>`, the incident a digest of the text, which the Host's log keeps."""

    digest = identity_blake3(text.encode("utf-8", "replace")).hexdigest()[:8]
    logging.getLogger("alphalattice.local_web").error(
        "%s:%s %s", prefix, digest, text[:2000], exc_info=exception
    )
    return f"{prefix}:{digest}" if incident else prefix


__all__ = [
    "FAILURE_DETAIL_WITHHELD",
    "located_failure",
    "public_failure",
    "safe_failure_code",
    "setup_failure",
    "typed_failures",
    "untyped_failure",
]
