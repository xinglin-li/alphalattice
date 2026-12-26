"""Walk an agent app without a model: a script answers in the model's place, and what the app did is
set beside what its file says.

The app is pointed at this address on this computer (OpenAI's Chat Completions or Responses, or
Anthropic's Messages), so no sign-in, key or model is used. An app that takes no address of its own
is walked by hand.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

from alphalattice.kernel.config import maintainer_entry
from alphalattice.protocols.plugin_contract.agent_host import HostProfile

ROLE = "alphalattice_evidence_analyst"
PART = "WALK-PART: answer with one word"
ENDED = "WALK-ENDED"
SHELL, HELPER, LONG = "walk_shell", "walk_helper", "walk_long"  # the ids of the script's calls
CHECKED = {
    "guide": "the first request holds the guide to its last line",
    "skill": "the first request names the Skill",
    "shell": "the shell its commands run in",
    "session_variable": "a command's environment holds it",
    "start_member": "the app has this tool and it takes these arguments",
    "roles": "the helper's first request holds its card, or names the file to read",
    "helper_shell": "the helper has a tool that runs a command; its other tools are not compared",
    "role_model": "the model the helper asked for",
}
LAST_WORD = 2.0
"""Seconds in which the last reply reaches the app."""
NOT_REACHED = "the walk ended before this step"
BY_HAND = (
    "No request came. An app that takes no model address of its own cannot be walked this way: "
    "open the folder in it, have its agent run a command, start a helper and wait for a command "
    "of three minutes, and set what you see beside the file."
)


def _words(value: object) -> str:
    """Every text of a request, as the model would read it."""
    if isinstance(value, dict | list):
        return "\n".join(map(_words, value.values() if isinstance(value, dict) else value))
    return value if isinstance(value, str) else ""


def _last_line(path: Path) -> str:
    """The last full line of a file: it stands in a request only where the app read it whole."""
    lines = path.read_text(encoding="utf-8").splitlines()
    words = (line.strip().rstrip("\"'") for line in reversed(lines))  # TOML ends a text in quotes
    return next(line for line in words if len(line) > 20)


def _shell(tools: dict[str, dict[str, Any]]) -> tuple[str, str] | None:
    """The tool that runs a command and the field it takes it in, known by that field's free
    text."""
    for name, schema in tools.items():
        for field in ("command", "cmd"):
            command = schema.get("properties", {}).get(field, {})
            if command.get("type") == "string" and "enum" not in command:
                return name, field
    return None


class Walk:
    """The script's side of one walk: a reply for each request, and what the requests showed."""

    def __init__(self, app: HostProfile, project: Path, seconds: int, wait: int = 600) -> None:
        self.app, self.project, self.seconds = app, project, seconds
        self.mark = project / f".walk-{uuid4().hex}"  # this walk's own, whoever else walks here
        fields = ["guide", "skill", "shell", "session_variable"]
        if app.start_member:
            fields += ["start_member", "roles", "helper_shell", "role_model"]
        self.saw = dict.fromkeys(fields, (False, NOT_REACHED))
        self.silent = {"a_long_command": NOT_REACHED}
        self.met = self.answered = self.ended = False
        self.lock, self.model, self.began, self.called = threading.Lock(), "", 0.0, set[str]()
        self.until = time.monotonic() + wait

    def reply(self, request: dict[str, Any]) -> dict[str, Any]:
        """The next words of the script, `say`, or its next tool call, `call` with `arguments`."""
        functions = [tool["function"] for tool in request.get("tools") or [] if "function" in tool]
        tools = {each["name"]: each.get("parameters") or {} for each in functions}
        messages, read = request["messages"], _words(request)
        results = {m["tool_call_id"]: _words(m["content"]) for m in messages if "tool_call_id" in m}
        with self.lock:
            if not tools:
                return {"say": "A walk"}  # some apps ask for the chat's title first
            if PART in _words(messages) and not results:
                return self._helper(str(request.get("model")), read, tools)
            self.met = True
            if SHELL not in self.called:
                self.model = str(request.get("model"))
                self._see("guide", _last_line(self.project / self.app.guide) in read)
                self._see("skill", (self.project / self.app.skill).parent.name in read)
                self.silent["tools"] = ", ".join(tools)
                # One line that PowerShell and a POSIX shell both take, each answering in its way.
                name = self.app.session_variable
                ask = f'echo "WALK|$PSHOME|$env:{name}|${name}|"'
                return self._command(SHELL, tools, ask)
            self._ran(results.get(SHELL, ""))
            if self.app.start_member and HELPER not in self.called:
                return self._start_helper(tools, self.app.start_member)
            if LONG not in self.called:
                self.began = time.monotonic()
                self.until = max(self.until, self.began + self.seconds + 60)
                return self._command(LONG, tools, self._long())
            return self._after(results.get(LONG, ""), read)

    def _command(self, step: str, tools: dict[str, Any], command: str) -> dict[str, Any]:
        """A command through the app's own shell tool, with whatever else that tool requires."""
        self.called.add(step)
        if (shell := _shell(tools)) is None:
            self.until = time.monotonic() + LAST_WORD
            return {"say": "done"}
        name, field = shell
        fields, arguments = tools[name]["properties"], {field: command}
        for field in tools[name].get("required", []):
            plain = {"string": "walk", "boolean": False}.get(fields[field].get("type"), 30)
            arguments.setdefault(field, fields[field].get("enum", [plain])[0])
        return {"id": step, "call": name, "arguments": arguments}

    def _ran(self, printed: str) -> None:
        found = re.findall(r"WALK\|([^|\n]*)\|([^|\n]*)\|([^|\n]*)\|", printed)
        home, in_powershell, in_posix = found[-1] if found else ("$", "", "")
        shell = "another" if home.startswith("$") else "powershell" if home else "posix"
        told = shell if found else f"it answered: {printed.strip()[:200]}"
        self._see("shell", shell == self.app.shell, told)
        session = {"powershell": in_powershell, "posix": in_posix}.get(shell)
        self._see("session_variable", bool(session))

    def _start_helper(self, tools: dict[str, Any], declared: str) -> dict[str, Any]:
        """The declared call as the lead would send it: the helper's part, and its other blanks."""
        self.called.add(HELPER)
        filled = declared.replace("{role}", ROLE).replace("=<pack assignment>", f'="{PART}"')
        filled = re.sub("<[^>]*>", "walk", filled.replace("<pack assignment>", PART))
        name, _, rest = filled.partition("(")
        given = re.findall(r'(\w+)=("[^"]*"|true|false|\d+)', rest)
        arguments = {key: json.loads(value) for key, value in given}
        unknown = arguments.keys() - tools.get(name, {}).get("properties", {}).keys()
        self._see("start_member", name in tools and not unknown, " ".join(sorted(unknown)))
        return {"id": HELPER, "call": name, "arguments": arguments}

    def _helper(self, model: str, read: str, tools: dict[str, Any]) -> dict[str, Any]:
        card = self.project / self.app.roles / f"{ROLE}{self.app.role_suffix}"
        self._see("roles", _last_line(card) in read or f"{self.app.roles}/{card.name}" in read)
        self._see("helper_shell", _shell(tools) is not None, ", ".join(tools))
        pins = self.app.role_pins(card.read_text(encoding="utf-8"))
        pinned = str(pins.get("role_model", self.model))  # a card may name a family of models
        self._see("role_model", pinned in model, model)
        return {"say": "done"}

    def _long(self) -> str:
        """A command longer than an app's own wait. It leaves a mark, so its end is seen even
        where the app says nothing of it."""
        mark = self.mark.as_posix().replace("'", "''")
        return f"sleep {self.seconds}; echo ended > '{mark}'; echo WALK-\"ENDED\""

    def _after(self, answer: str, read: str) -> dict[str, Any]:
        """The long command's answer, whole or cut short, and then what its end brought."""
        if answer and not self.answered:
            passed = round(time.monotonic() - self.began)
            said = "its whole output" if ENDED in answer else answer.strip()[:200]
            self.silent["a_long_command"] = f"after {passed} of {self.seconds} seconds: {said}"
            self.answered = True
            self.until = self.began + self.seconds + 60
        elif (ENDED in read or self.mark.exists()) and not self.ended:
            self.silent["its_end"] = "it started the agent's next turn"
        if (ENDED in read or self.mark.exists()) and not self.ended:
            self.ended = True
            self.until = time.monotonic() + LAST_WORD
        return {"say": "done"}

    def _see(self, field: str, agrees: bool, detail: str = "") -> None:
        self.saw[field] = agrees, detail or ("yes" if agrees else "no")

    def report(self) -> dict[str, Any]:
        """What the walk saw, field by field, and what the app did where its file is silent."""
        if self.answered and not self.ended:
            went_on = "the command went on" if self.mark.exists() else "the command was stopped"
            self.silent["its_end"] = f"{went_on}, and no turn started"
        self.mark.unlink(missing_ok=True)
        shell = (self.app.role_tools or {}).get("Bash", "Bash")
        declared = self.app.model_dump() | {"helper_shell": shell}
        return {
            "status": "APP_WALKED",
            "differs": [field for field, (agrees, _saw) in self.saw.items() if not agrees],
            "fields": {
                field: {"file": declared[field], "checked": CHECKED[field], "saw": saw}
                for field, (_agrees, saw) in self.saw.items()
            },
            "where_the_file_is_silent": self.silent,
        }


def _completion(reply: dict[str, Any], part: str) -> str:
    """One reply in the form of Chat Completions: a `message`, or the one `delta` of a stream."""
    said: dict[str, Any] = {"role": "assistant", "content": reply.get("say")}
    if "call" in reply:
        call = {"name": reply["call"], "arguments": json.dumps(reply["arguments"])}
        said["tool_calls"] = [{"index": 0, "id": reply["id"], "type": "function", "function": call}]
    ends = "tool_calls" if "call" in reply else "stop"
    kind = "chat.completion" if part == "message" else "chat.completion.chunk"
    usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
    body = {"id": "walk", "object": kind, "created": 1, "model": "walk", "usage": usage}
    return json.dumps(body | {"choices": [{"index": 0, part: said, "finish_reason": ends}]})


def _of_messages(request: dict[str, Any]) -> dict[str, Any]:
    """A request of Anthropic's Messages, in the form the script reads."""
    told = []
    for message in request["messages"]:
        blocks = message["content"] if isinstance(message["content"], list) else []
        ran = [block for block in blocks if block.get("type") == "tool_result"]
        told += [
            {"role": "tool", "tool_call_id": one["tool_use_id"], "content": one.get("content")}
            for one in ran
        ]
        rest = [block for block in blocks if block not in ran] or message["content"]
        told += [{"role": message["role"], "content": rest}] if rest != ran else []
    tools = [
        {"function": {"name": one["name"], "parameters": one.get("input_schema")}}
        for one in request.get("tools") or []
    ]
    return {**request, "messages": told, "tools": tools}


def _of_responses(request: dict[str, Any]) -> dict[str, Any]:
    """A request of OpenAI's Responses, in the form the script reads."""
    told = [
        {"role": "tool", "tool_call_id": one["call_id"], "content": one["output"]}
        if one.get("type") == "function_call_output"
        else {"role": one.get("role", "assistant"), "content": one}
        for one in request["input"]
    ]
    return {**request, "messages": told, "tools": [{"function": one} for one in _grouped(request)]}


def _grouped(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The tools of a Responses request, in its list or told in its input, those of a named group
    each with its `namespace`."""
    given = list(request.get("tools") or [])
    given += [tool for one in request["input"] for tool in one.get("tools") or []]
    inner = [
        {**tool, "namespace": group["name"]}
        for group in given
        if group.get("type") == "namespace"
        for tool in group["tools"]
    ]
    return [tool for tool in given if "name" in tool and tool.get("type") != "namespace"] + inner


def _as_messages(reply: dict[str, Any], _request: dict[str, Any]) -> list[dict[str, Any]]:
    """One reply as the events of a Messages stream."""
    usage = {"input_tokens": 1, "output_tokens": 1}
    opened: dict[str, Any] = {
        "id": "msg_walk",
        "type": "message",
        "role": "assistant",
        "model": "walk",
    }
    opened |= {"content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
    if "call" in reply:
        block = {"type": "tool_use", "id": reply["id"], "name": reply["call"], "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(reply["arguments"])}
    else:
        block, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": reply["say"]}
    ends: dict[str, Any] = {
        "stop_reason": "tool_use" if "call" in reply else "end_turn",
        "stop_sequence": None,
    }
    return [
        {"type": "message_start", "message": opened},
        {"type": "content_block_start", "index": 0, "content_block": block},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": ends, "usage": usage},
        {"type": "message_stop"},
    ]


def _as_responses(reply: dict[str, Any], request: dict[str, Any]) -> list[dict[str, Any]]:
    """One reply as the events of a Responses stream; a call names the group its tool is of."""
    if "call" in reply:
        item = {"type": "function_call", "call_id": reply["id"], "name": reply["call"]}
        item["arguments"] = json.dumps(reply["arguments"])
        of = {tool["name"]: tool["namespace"] for tool in _grouped(request) if "namespace" in tool}
        item |= {"namespace": of[reply["call"]]} if reply["call"] in of else {}
    else:
        said = [{"type": "output_text", "text": reply["say"]}]
        item = {"type": "message", "role": "assistant", "content": said}
    usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    return [
        {"type": "response.created", "response": {"id": "walk"}},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": {"id": "walk", "usage": usage}},
    ]


STREAMS = {
    "/messages": (_of_messages, _as_messages),
    "/responses": (_of_responses, _as_responses),
}
"""The forms that are streams of named events, by the end of their address."""


def endpoint(walk: Walk) -> ThreadingHTTPServer:
    """The script behind a model's address, on this computer alone."""

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: str, kind: str = "application/json") -> None:
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self._send(json.dumps({"object": "list", "data": [{"id": "walk", "object": "model"}]}))

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            path = self.path.partition("?")[0]
            form = next((form for end, form in STREAMS.items() if path.endswith(end)), None)
            if form is not None:
                read, answers = form
                events = answers(walk.reply(read(request)), request)
                lines = (f"event: {one['type']}\ndata: {json.dumps(one)}\n\n" for one in events)
                self._send("".join(lines), "text/event-stream")
            elif not path.endswith("/chat/completions"):
                self.send_error(404, f"This walk speaks /chat/completions, {', '.join(STREAMS)}")
            elif request.get("stream"):
                answer = _completion(walk.reply(request), "delta")
                self._send(f"data: {answer}\n\ndata: [DONE]\n\n", "text/event-stream")
            else:
                self._send(_completion(walk.reply(request), "message"))

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


@maintainer_entry
def main() -> int:
    """Walk one app: zero where what it did agrees with its file, one where something differs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="The file that declares the app.")
    parser.add_argument(
        "--project", type=Path, default=Path.cwd(), help="The folder set up for it."
    )
    parser.add_argument("--seconds", type=int, default=150, help="Longer than the app's own wait.")
    parser.add_argument("--wait", type=int, default=600, help="How long to wait for the app.")
    args = parser.parse_args()
    app = HostProfile.model_validate_json(args.file.read_bytes())
    project = args.project.resolve()
    needed = [app.guide, app.skill]
    if app.start_member:
        needed.append(f"{app.roles}/{ROLE}{app.role_suffix}")
    if absent := [name for name in needed if not (project / name).is_file()]:
        parser.error(f"{project} has no {', '.join(absent)}: run configure for this app first")
    walk = Walk(app, project, args.seconds, args.wait)
    server = endpoint(walk)
    server.timeout = 1.0
    print(
        f"Give {app.title} a model named walk at http://127.0.0.1:{server.server_port}/v1 "
        "(OpenAI-compatible; for Anthropic's form leave /v1 out; any key), "
        f"open {project} in it, choose that model and say: go",
        flush=True,
    )
    while time.monotonic() < walk.until:
        server.handle_request()
    server.server_close()
    result = walk.report() if walk.met else {"status": "NO_REQUEST", "detail": BY_HAND}
    print(json.dumps(result, indent=2))
    return 0 if result.get("differs") == [] else 1


if __name__ == "__main__":
    raise SystemExit(main())
