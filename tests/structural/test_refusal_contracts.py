"""Source contracts and whole owner refusal sentences."""

import ast
import json
import re
from http import HTTPStatus
from pathlib import Path

import pytest

from tests.structural.refusal_support import door_words, refusal_codes

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/run_alphalattice.py"


def test_every_refusal_the_client_raises_has_its_own_words() -> None:
    """Every refusal the client raises has its own words, and a trial's names its next step."""

    from alphalattice.interface.local_application import cli_contract

    codes = refusal_codes()["client"]
    generic = cli_contract.client_refusal("no_owner.unworded")
    assert "local_client.answer_names_two_books" in codes
    assert not sorted(c for c in codes if cli_contract.client_refusal(c) == generic)
    trial = [code for code in refusal_codes()["registered"] if code.startswith("tryout.")]
    assert "tryout.ranking_not_ready" in trial
    for code in trial:
        words = cli_contract.refusal_words(code)
        assert words.get("detail") not in (None, "", code) and words.get("next_action"), code

    for suffix in (
        "checkpoint_binding_mismatch",
        "workspace_manifest_changed",
        "package_or_model_epoch_mismatch",
        "checkpoint_lineage_mismatch",
        "universe_not_admitted",
    ):
        code = f"portfolio_update.{suffix}"
        details = []
        for lang in ("en", "zh"):
            token = cli_contract.ANSWER_LANGUAGE.set(lang)
            try:
                words = cli_contract.refusal_words(code)
                assert words.get("detail") and words["detail"] != code, (code, lang)
                assert words.get("next_action"), (code, lang)
                details.append(words["detail"])
            finally:
                cli_contract.ANSWER_LANGUAGE.reset(token)
        assert details[0] != details[1], code


@pytest.mark.proves("local_application.no_exit_gives_a_bare_code")
def test_no_exit_gives_a_code_without_words() -> None:
    """A code no owner words is told by its category wherever it leaves: what holds, what to do
    and the line that keeps a report, in the reader's language."""

    from alphalattice.control.product_host.composition.plain_refusals import explain
    from alphalattice.interface.local_application import cli_contract, mcp_stdio
    from alphalattice.interface.local_application.web import LocalWebApplication

    registry = cli_contract.runtime_json("config/registries/refusals.json")
    of_each = {row.get("category"): code for code, row in registry["entries"].items()}
    said: dict[str, list[str]] = {category: [] for category in registry["categories"]}
    for lang in ("en", "zh"):
        token = cli_contract.ANSWER_LANGUAGE.set(lang)
        try:
            for category, details in said.items():
                told = cli_contract.told_by_category(of_each[category])
                assert told["next_action"] and told["next_requests"], category
                assert "problem report" in told["next_commands"]["report"]
                details.append(told["detail"])
        finally:
            cli_contract.ANSWER_LANGUAGE.reset(token)
    assert len({words for details in said.values() for words in details}) == 2 * len(said)

    bare = "experience.recall_models_missing"
    assert not cli_contract.refusal_words(bare)
    told = cli_contract.refusal_told(bare)
    host = cli_contract.worded_refusal({"status": "REFUSED", "failure_code": bare})
    tool = mcp_stdio._tool_result(mcp_stdio._OwnerReply({"failure_code": bare}), None)
    for answer in (host, tool.structured_content):
        assert (answer["detail"], answer["next_action"]) == (told["detail"], told["next_action"])

    web = LocalWebApplication()
    for code in registry["entries"]:
        words = cli_contract.refusal_words(code)
        owner = explain(code)
        if owner.get("detail"):
            assert words.get("detail"), code
        if not words.get("detail"):
            continue
        refused = {"status": "REFUSED", "failure_code": code}
        surfaces = {
            "command": cli_contract.envelope(
                operation=None, outcome="REFUSED", body=refused, elapsed_seconds=0
            ),
            "tool": mcp_stdio._tool_result(mcp_stdio._OwnerReply(refused), None).structured_content,
            "HTTP": json.loads(web._refuse(HTTPStatus.BAD_REQUEST, code).body),
            "pages": cli_contract.refusal_told(code),
        }
        assert all(answer["detail"] == words["detail"] for answer in surfaces.values()), (
            code,
            {route: answer.get("detail") for route, answer in surfaces.items()},
        )


def _open_values(value: object, offered: bool = False) -> list[str]:
    """The strings that leave a value open, `<so>`, in the requests `value` offers."""
    if isinstance(value, str):
        return [value] if offered and re.search(r"<[^<>]+>", value) else []
    if isinstance(value, dict):
        parts = [(one, offered or key == "next_requests") for key, one in value.items()]
    else:
        parts = [(one, offered) for one in value] if isinstance(value, list) else []
    return [found for one, asked in parts for found in _open_values(one, asked)]


@pytest.mark.proves("local_application.an_offered_request_runs_as_it_is_printed")
def test_an_offered_request_leaves_no_value_open() -> None:
    """A value that is the reader's to give is told in words, with the form's command: a request
    offered with the place left open would be refused as it stands."""

    from alphalattice.control.product_host.composition.plain_refusals import explain

    assert _open_values({"next_requests": {"plan": {"table_names": "<tickers>"}}}) == ["<tickers>"]
    application = SCRIPT.parents[1] / "src/alphalattice/interface/local_application"
    for name in ("refusal_words", "answers", "command-examples", "command-document-examples"):
        table = json.loads((application / f"{name}.json").read_text(encoding="utf-8"))
        assert not _open_values(table, "examples" in name), name
    told = 0
    for code in refusal_codes()["all"]:
        try:
            words = explain(code)
        except (KeyError, TypeError, ValueError):  # it is told with its subject alone
            continue
        told += "next_requests" in words
        assert not _open_values(words), code
    assert told


def test_every_task_stop_sentence_fits_its_bound_and_reads_whole() -> None:
    """Every task stop sentence fits its bound and reads whole."""

    from alphalattice.control.guanyin.data.workspace_maintenance import (
        maintenance_failure_detail,
    )
    from alphalattice.control.product_host.composition.plain_refusals import (
        STOP_WORDS_BOUND,
        explain,
    )
    from alphalattice.control.product_host.composition.task_recovery import stop_detail

    registered = {"entries": refusal_codes()["all"]}
    worded = {}
    for code in registered["entries"]:
        try:
            words = explain(code).get("detail")
        except (KeyError, TypeError, ValueError):
            continue
        if words:
            worded[code] = words
    assert len(worded) > 50
    read_whole = refusal_codes()["read_whole"]
    for code in read_whole:
        worded[code] = explain(code)["detail"]
        assert stop_detail("research_experiment", code, "TASK_CONTROL") == worded[code], code
    long = {code: len(words) for code, words in worded.items() if len(words) > STOP_WORDS_BOUND}
    assert long == {}, long
    code = "portfolio_update.revised_split_basis_requires_review:" + "x" * 140
    assert stop_detail("research_experiment", code, "TASK_CONTROL") == explain(code)["detail"]
    data = refusal_codes()["maintenance_dict_keys"]
    assert data and all(len(maintenance_failure_detail(code)) <= STOP_WORDS_BOUND for code in data)
    # One lookup whatever the Task kind: a code any owner words reads worded for every kind.
    kinds = (
        "workspace_data_update",
        "portfolio_public_watermark_advancement",
        "research_experiment",
    )
    generic = {stop_detail(kind, "no_owner.unworded", "TASK_CONTROL") for kind in kinds}
    split = sorted(
        code
        for code in {*worded, *data}
        if any(stop_detail(kind, code, "TASK_CONTROL") in generic for kind in kinds)
    )
    assert split == [], (len(split), split[:12])
    # The most actionable words win: a code the Host words reads its words for every kind.
    door = door_words()
    lost = sorted(
        code
        for code in {*worded, *data}
        if not code.startswith(("data.", "feature.")) or code not in door
        if (words := explain(code).get("detail"))
        and any(
            stop_detail(kind, code, "TASK_CONTROL") != words[:STOP_WORDS_BOUND] for kind in kinds
        )
    )
    assert lost == [], (len(lost), lost[:12])


@pytest.mark.proves("local_application.one_place_writes_a_command_for_a_shell")
def test_one_place_writes_a_command_for_a_shell() -> None:
    """A second quoting is a line some terminal refuses: `request_offers.join` writes each one."""
    kept = {
        "interface/local_application/request_offers.py": "the owner",
        "control/product_host/composition/evidence_authority_setup.py": (
            "the source setup's own words, which its owner splits again and no shell reads"
        ),
        "control/product_host/composition/evidence_source_ways.py": "the same setup's words",
        "control/product_host/composition/portfolio_operations_dispatch.py": (
            "the same setup's words"
        ),
        "interface/local_application/native_setup.py": "an app's settings, which the app splits",
        "kernel/execution/spawn.py": "a process's own arguments, started with no shell",
    }
    source = SCRIPT.parents[1] / "src" / "alphalattice"
    quotes = re.compile(r"\bshlex\.(?:quote|join)\b|\blist2cmdline\b|\bfrom shlex import\b")
    found = {
        path.relative_to(source).as_posix()
        for path in source.rglob("*.py")
        if quotes.search(path.read_text(encoding="utf-8"))
    }
    assert found == kept.keys(), sorted(found ^ kept.keys())


@pytest.mark.proves("local_application.one_place_writes_a_command_for_a_shell")
def test_a_command_in_our_words_reads_the_same_in_every_shell() -> None:
    """A line to type that stands in a guide, a message, a page or an installer, once its reader has
    filled it in: cmd reads no single quote, PowerShell takes a bare `@` for a variable of its own,
    each breaks a path at its space, and Windows PowerShell drops the quotes inside an argument."""
    root = SCRIPT.parents[1]
    words = root / "src/alphalattice/interface/local_application"
    texts = [
        *(root / "docs").rglob("*.md"),
        *root.glob("README*.md"),
        *(root / "scripts/install").glob("install.*"),
        root / "config/registries/messages.json",
        *(words / one for one in ("requests.json", "refusal_words.json")),
    ]
    typed = re.compile(r"(?m)(?:`|^ *|\\n *)(alphalattice (?!-- )[^`\n]+)")
    quoted = re.compile(r'"[^"`]*"')  # what stands in double quotes, every shell reads
    odd = re.compile(r"'|\s@|\\$|<(?:[\w ]*[ _])?(?:file|folder|dir|directory|workspace)\b")
    kept = re.compile(r"--(?:person-said|asked|said|sentence|reason)[= ]\"?<")  # `$` in them goes
    found = []
    for path in texts:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".sh":  # where a string of the script ends, and the script's line goes on
            text = text.replace('" \\\n', "\n")
        if path.suffix in {".json", ".sh"}:
            text = text.replace('\\"', '"')
        found += [(path.name, one[:90]) for one in re.findall(r"(?m)^ *alphalattice .* `$", text)]
        found += [
            (path.name, line[:90])
            for line in typed.findall(text)
            if kept.search(line)
            or line.count("%") > 1  # cmd fills in what stands between two
            or odd.search(quoted.sub("", line.rstrip("'")))
        ]
    assert found == [], (len(found), found[:12])


def test_every_product_text_naming_the_workspace_flag_is_a_kept_full_form() -> None:
    """Every product text naming the workspace flag is a kept full form."""

    from alphalattice.interface.local_application.cli_contract import refusal_words

    kept = {
        (
            "control/product_host/serving.py",
            "serve_profile",
        ): "the launcher's own option",
        ("control/product_host/composition/entry.py", "serve_defaults"): (
            "bare `serve` in an empty folder names the workspace it makes there"
        ),
        ("control/product_host/composition/entry.py", "return_root"): (
            "the start a person makes by hand of a Host the return stopped and could not start"
        ),
        ("control/product_host/composition/entry.py", "meant_workspace"): (
            "a folder named that is no workspace means the one that stands in it"
        ),
        ("control/product_host/serving.py", "person_step"): (
            "the question a person's own start gives for a second terminal, whose folder it "
            "cannot know"
        ),
        ("control/product_host/composition/evidence_authority_setup.py", "<module>"): (
            "its words: the launcher receives only --workspace"
        ),
        ("control/product_host/composition/evidence_authority_setup.py", "_parser"): (
            "the source setup script's own option"
        ),
        ("control/product_host/composition/evidence_authority_setup.py", "setup_arguments"): (
            "the running Host binds the setup script to its own workspace"
        ),
        ("control/product_host/composition/evidence_authority_setup.py", "within_delegation"): (
            "the setup script's defaults are read for the same bound workspace"
        ),
        ("control/product_host/composition/evidence_authority_setup.py", "_typed"): (
            "the source setup's way on, through the running Host's evidence install or the script "
            "with none: an acquisition's or a recorded import's check, offered again"
        ),
        ("control/product_host/composition/evidence_source_ways.py", "evidence_setup"): (
            "the source setup's script commands"
        ),
        ("control/product_host/composition/evidence_source_ways.py", "source_ways"): (
            "the official consent way: the person's own command, in their shell"
        ),
        ("control/product_host/composition/goals.py", "goal_prompt.command"): (
            "a /goal prompt opens another session's initial phase"
        ),
        ("control/product_host/serving.py", "<module>"): ("the Local Web launcher script's usage"),
        ("control/product_host/serving.py", "main"): ("the Local Web launcher script's own option"),
        ("control/product_host/plugins/authoring.py", "<module>"): (
            "a scaffolded plugin's own test verifies it in the workspace it sits in"
        ),
        ("evidence/alternative_evidence/runtime/policy.py", "<module>"): (
            "the source setup script's command template"
        ),
        ("interface/local_application/cli.py", "_command"): "serve's arguments to its launcher",
        ("control/product_host/serving.py", "_detach"): (
            "a detached Host's arguments to its own launcher"
        ),
        ("control/product_host/serving.py", "stop_command"): (
            "the stop line: the person's own launch and this workspace's host stop"
        ),
        ("interface/local_application/cli.py", "_global_options"): "the option and its help",
        ("interface/local_application/mcp_stdio.py", "run"): "the stdio launcher's own option",
        ("interface/local_application/cli.py", "_repair"): (
            "a malformed --workspace's repair, the unexpected case"
        ),
        ("interface/local_application/cli_contract.py", "<module>"): (
            "the unbound refusals' way on and the binding's words"
        ),
        ("interface/local_application/cli_contract.py", "host_checked"): (
            "a no-Host answer's command that serves the workspace it checked"
        ),
        ("interface/local_application/cli_contract.py", "_terminal_prefix"): (
            "the shared configure and Host-refusal serve command names its workspace"
        ),
        ("interface/local_application/cli_contract.py", "entry"): (
            "the full form, for every workspace but the bound one"
        ),
        ("interface/local_application/web.py", "LocalWebApplication._refuse"): (
            "an idle-closing Host offers a detached restart bound to its own workspace"
        ),
        ("interface/local_application/thin_cli.py", "<module>"): (
            "the console selector uses one spelling for the caller workspace option"
        ),
        ("interface/local_application/thin_cli.py", "start_host"): (
            "the resident Host's detached start for the caller's workspace"
        ),
        ("interface/local_application/thin_cli.py", "serve_held"): (
            "the MCP server's held start for the workspace its tool names"
        ),
        ("interface/local_application/client.py", "_write_bundle"): (
            "where an entry's workspace ends, never printed"
        ),
        ("interface/local_application/native_bridge.py", "declaration_setup"): (
            "a missing declaration's serve and bind, the steps after its configure"
        ),
        ("interface/local_application/cli_profile.py", "<module>"): "`session bind`'s help",
        ("interface/local_application/native_setup.py", "main"): "the bridge setup's bind option",
        (
            "interface/local_application/portfolio_research.py",
            "LocalPortfolioResearchService._manifest",
        ): "an export's sealed reproduction command",
        ("investment/portfolio_strategy_lab/application/contracts.py", "export_command"): (
            "an export's sealed reproduction command"
        ),
    }
    source = SCRIPT.parents[1] / "src" / "alphalattice"
    found: set[tuple[str, str]] = set()

    def visit(node: ast.AST, owner: str, relative: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = owner
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                name = child.name if owner == "<module>" else f"{owner}.{child.name}"
            if isinstance(child, ast.Constant) and isinstance(child.value, str):
                if re.search(r"--workspace(?![-\w])", child.value):
                    found.add((relative, name))
                continue
            visit(child, name, relative)

    for path in sorted(source.rglob("*.py")):
        relative = path.relative_to(source).as_posix()
        visit(ast.parse(path.read_text(encoding="utf-8")), "<module>", relative)
    assert found == set(kept), (sorted(found - set(kept)), sorted(set(kept) - found))
    # backup restore's --workspace-id is a distinct option, not the global workspace flag.
    naming = {
        code
        for code in door_words()
        if re.search(r"--workspace(?![-\w])", refusal_words(code)["detail"])
    }
    # The unexpected case's way on: a folder that holds no workspace names the right one.
    full_form_refusals = {
        "research_workspace.manifest_unreadable": "the folder cannot identify its workspace",
        "native_bridge.not_bound": "the initial session bind must explicitly name its workspace",
        "native_usage.read_limit_exceeded": (
            "unbind removes the implicit workspace; changing optional usage requires a fresh "
            "bind with that exact workspace, not a clean command against an absent binding"
        ),
        "native_bridge.existing_configuration_differs": (
            "changing this Session's scope first removes its implicit workspace"
        ),
        "native_bridge.binding_ambiguous": (
            "an unnamed Session cannot select another Session's implicit workspace"
        ),
        "native_bridge.binding_invalid": "an invalid record supplies no implicit workspace",
        "native_bridge.binding_limit_exceeded": (
            "an unbound Session can continue with an explicit workspace without replacing records"
        ),
        "native_bridge.binding_path_invalid": (
            "an unsafe record path supplies no implicit workspace"
        ),
        "native_bridge.binding_unreadable": "an unreadable record supplies no implicit workspace",
        "native_bridge.workspace_mismatch": (
            "another workspace cannot borrow this Session's binding; rebinding names its new scope"
        ),
        "native_bridge.session_not_bound": "an unbound Session has no implicit workspace",
    }
    assert naming == set(full_form_refusals)


def test_every_research_strategy_refusal_has_its_owner_words():
    """Control: Every research strategy refusal has its owner words."""
    from alphalattice.interface.local_application.cli_contract import refusal_words

    source = (
        Path(__file__).resolve().parents[2]
        / "src/alphalattice/control/product_host/data_preparation/research_strategy.py"
    ).read_text(encoding="utf-8")
    internal = {
        "research_strategy.evidence_binding_mismatch",
        "research_strategy.evidence_invalid",
        "research_strategy.materialized_inputs",
        "research_strategy.plan_invalid",
        "research_strategy.retry_requested",
        "research_strategy.stage_unknown",
        "research_strategy.task_contract_invalid",
    }
    reachable = set(re.findall('"(research_strategy\\.[a-z_]+)', source)) - internal
    assert reachable
    risk_study_required = "portfolio_research.risk_study_required"
    reachable.add(risk_study_required)
    assert not [code for code in sorted(reachable) if not refusal_words(code)]
    assert "`risk_task_id`" in refusal_words(risk_study_required)["detail"]
