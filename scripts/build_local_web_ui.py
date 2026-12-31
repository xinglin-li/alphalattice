"""Build the Local Web workbench assets from workbench-source, served under the
Host's strict CSP. `--product` is accepted for the callers that pass it; it is
the only build since the prototype entry (the synthetic reference with
fixtures) retired.

The build writes, beside the sources (round 96):

- `workbench.html`      the host page: the prelude, the font preloads, the stylesheet
                        and the deferred app, each by its content-hashed path
- `workbench-prelude.js` the few lines that run before the first paint (the
                        appearance, the language, the dock, the text size)
- `workbench.css`       the cascade, its font URLs content-hashed; its first part is
                        `design/parameters.json` written as custom properties (law 105:
                        every design value has that one owner)
- `workbench.js`        the engines and the app -- without the dictionary
- `workbench.zh.js`     the Chinese dictionary, loaded only by a zh reader
- `workbench-manifest.json`  logical name -> hashed path, read by the host so each
                        asset is served immutably under its hashed path and
                        revalidated under its plain one
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
from alphalattice.capabilities.domain_contracts import spawn  # noqa: E402
from alphalattice.capabilities.domain_contracts.page_frame import (  # noqa: E402
    DOCTYPE,
    HTML_OPEN,
    TITLE_OPEN,
)
from alphalattice.interface.local_application.message_catalog import catalog_words, workbench_words  # noqa: E402
from alphalattice.kernel.config import AGENT_HOSTS  # noqa: E402

ASSETS = ROOT / "src/alphalattice/interface/local_application/assets"
REPLACE_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8)
"""A built asset replaces the served one, retried while a request reads it (RH, V170)."""
# The workbench sources and their built files are siblings under the
# product's own asset directory; nothing here reaches above the checkout.
SRC = ASSETS / "workbench-source"

PARAMETERS = SRC / "design/parameters.json"
# the product's names for what it installs (V451, U72): one table the CLI, the docs and the
# Workbench read
LABELS = ROOT / "src/alphalattice/interface/local_application/labels.json"
CSS_FILES = sorted(
    p.relative_to(SRC).as_posix() for p in (SRC / "css").glob("*.css")
)  # name order = cascade order, after the parameters
ENGINE_FILES = [
    "js/engines/static-mark.js",
]
APP_FILES = [
    "js/app/html.js",
    "js/app/i18n.js",
    "js/app/icons.js",
    "js/app/glyphs.js",
    "js/app/tools.js",
    "js/app/data.js",
    "js/app/status.js",
    "js/app/state.js",
    "js/app/components.js",
    "js/app/dialogs.js",
    "js/app/router.js",
    "js/app/window.js",
    "js/app/inspect.js",
    "js/app/controls.js",
    "js/app/lab-editor.js",
    "js/app/pages-portfolio.js",
    "js/app/pages-history.js",
    "js/app/pages-settings.js",
    "js/app/pages-kit.js",
    "js/app/board.js",
    "js/app/chart.js",
    "js/app/data-table.js",
    "js/app/panel.js",
    "js/app/reader.js",
    "js/app/researches.js",
    "js/app/live-tries.js",
    "js/app/live-versions.js",
    "js/app/live-beside.js",
    "js/app/live-factors.js",
    "js/app/live-today.js",
    "js/app/live-company.js",
    "js/app/live-overview.js",
    "js/app/live-strategies.js",
    "js/app/live-watch.js",
    "js/app/live-holdings.js",
    "js/app/live-verdict.js",
    "js/app/live-ranking.js",
    "js/app/live-prices.js",
    "js/app/live-history.js",
    "js/app/live-steps.js",
    "js/app/live-record.js",
    "js/app/live-evaluation.js",
    "js/app/live-learned.js",
    "js/app/live-counts.js",
    "js/app/live-members.js",
    "js/app/pictures.js",
    "js/app/live-shelf.js",
    "js/app/live-views.js",
    "js/app/live-workarea.js",
    "js/app/live-workspace.js",
    "js/app/live-research.js",
    "js/app/live-features.js",
    "js/app/live-goals.js",
    "js/app/live-plugins.js",
    "js/app/live-feature-research.js",
    "js/app/live-activation.js",
    "js/app/live-activity.js",
    "js/app/shown.js",
    "js/app/team-members.js",
    "js/app/live-committee.js",
    "js/app/live-team.js",
    "js/app/live-tasks.js",
    "js/app/review-positions.js",
    "js/app/live-review.js",
    "js/app/day-report.js",
    "js/app/live-study.js",
    "js/app/actions.js",
    "js/app/boot.js",
]
TOOLS = ROOT / "src/alphalattice/tools"


def tool_files(name: str) -> list[str]:
    """That file of every tool that has one, as this build names its sources."""
    return [
        path.relative_to(TOOLS.parent).as_posix()
        for path in sorted(folder / name for folder in TOOLS.iterdir())
        if path.is_file()
    ]


CSS_FILES += tool_files("page.css")
APP_FILES[-2:-2] = tool_files("page.js")  # before the actions and the start
ZH_FONT = "fonts/noto-sans-sc.woff2"
FIRST_FONTS = ["fonts/inter-latin.woff2", "fonts/geist-mono-latin.woff2"]
"""The fonts every page draws with, fetched before the style sheet asks; the prelude fetches the
Chinese one for a Chinese reader."""
FONT_FILES = [*FIRST_FONTS, ZH_FONT]
MANIFEST = "workbench-manifest.json"


class AssetsUnwritable(OSError):
    """The built assets could not be written beside their sources; its message is the code
    (`local_web.assets_unwritable:<error>`), and the served assets stay as they were (V539)."""


def read(rel):
    source = TOOLS.parent if rel.startswith(f"{TOOLS.name}/") else SRC
    return (source / rel).read_text(encoding="utf-8")


def concat(files, banner):
    parts = []
    for rel in files:
        parts.append(f"/* ---- {banner}: {rel} ---- */\n" + read(rel).rstrip() + "\n")
    return "\n".join(parts)


def parameters() -> dict:
    return json.loads(PARAMETERS.read_text(encoding="utf-8"))


def parameters_css(source: dict | None = None) -> str:
    """The parameter source as the first stylesheet: one block per mode, in the modes' order.
    That order is part of the cascade -- where two modes' selectors tie, the later one wins -- so
    it is the source's, never re-sorted here."""
    p = parameters() if source is None else source
    by_mode: dict[str, list[str]] = {m["name"]: [] for m in p["modes"]}
    for group in p["groups"].values():
        for name, values in group["tokens"].items():
            for mode, value in values.items():
                if mode == "about":
                    continue
                if mode not in by_mode:
                    raise SystemExit(f"parameters.json: --{name} names an unknown mode {mode!r}")
                by_mode[mode].append(f"  --{name}: {value};")
    parts = ["/* ---- css: design/parameters.json (written by the build; edit the JSON) ---- */"]
    for mode in p["modes"]:
        lines = by_mode[mode["name"]]
        if not lines:
            continue
        block = mode["selector"] + " {\n" + "\n".join(lines) + "\n}"
        if mode.get("media"):
            block = "@media " + mode["media"] + " {\n" + block + "\n}"
        parts.append(block)
    return "\n".join(parts) + "\n"


# the tones a meaning may take (role.tone's marks; `stopped` is the stop's grey dot)
TONE_NAMES = frozenset(
    {"good", "warning", "danger", "review", "accent", "neutral", "stopped", "cyan"}
)


def parameters_js(source: dict | None = None) -> str:
    """What the scripts read of the parameter source (Q2): the names by group (the workshop page,
    #page=kit, shows each one's value), the breakpoints by kind, and the values the source lists
    under `scripts` -- a length in px, as a number (a picker's edge, a chart's pads, the side's
    widths) -- under `counts`, a whole number (a lobby group's rows, a title's characters) -- and
    under `tones`, a tone's name (a meaning's colour: `danger`, `warning` ...). A listed value of
    the wrong kind is refused here."""
    p = parameters() if source is None else source
    groups = {group: list(body["tokens"]) for group, body in p["groups"].items()}
    steps = {
        kind: {
            name: v.get("width", v.get("height")) for name, v in body.items() if isinstance(v, dict)
        }
        for kind, body in p.get("breakpoints", {}).items()
        if kind != "about"
    }
    tokens = {name: v for body in p["groups"].values() for name, v in body["tokens"].items()}
    values = {}
    for name in p.get("scripts", []):
        base = tokens.get(name, {}).get("base", "")
        m = re.fullmatch(r"(-?\d+(?:\.\d+)?)px", base)
        if not m:
            raise SystemExit(
                f"parameters.json: `scripts` lists --{name}, "
                f"whose base value {base!r} is not a px length"
            )
        values[name] = float(m.group(1)) if "." in m.group(1) else int(m.group(1))
    for name in p.get("counts", []):
        base = tokens.get(name, {}).get("base", "")
        if not re.fullmatch(r"\d+", base):
            raise SystemExit(
                f"parameters.json: `counts` lists --{name}, "
                f"whose base value {base!r} is not a whole number"
            )
        values[name] = int(base)
    for name in p.get("tones", []):
        base = tokens.get(name, {}).get("base", "")
        if base not in TONE_NAMES:
            raise SystemExit(
                f"parameters.json: `tones` lists --{name}, "
                f"whose base value {base!r} is not a tone ({', '.join(sorted(TONE_NAMES))})"
            )
        values[name] = base

    def dump(v: object) -> str:
        return json.dumps(v, separators=(",", ":"))

    return (
        f"const PARAMETER_GROUPS = {dump(groups)};\n"
        f"const BREAKPOINTS = {dump(steps)};\n"
        f"const PARAMETER_VALUES = {dump(values)};\n"
    )


def labels_js() -> str:
    """The label table as the scripts read it (U72): by the id the code keeps, its kind, its
    titles and its summaries, never a copy kept by hand."""
    table = json.loads(LABELS.read_text(encoding="utf-8"))
    keep = ("kind", "title", "title_zh", "summary", "summary_zh")
    labels = {label["id"]: {k: label[k] for k in keep} for label in table["labels"]}
    return f"const LABELS = {json.dumps(labels, ensure_ascii=False, separators=(',', ':'))};\n"


def app_words() -> dict[str, dict[str, str | bool | tuple[str, ...]]]:
    """Project the app titles and the session behaviors the Workbench displays."""
    return {
        host: {
            "name": app.display_message or app.title,
            "title": app.title,
            "nativeAnswers": app.behavior.native_answers,
            "helperSessions": app.behavior.helper_sessions,
            "wake": app.supports_wake,
            "aliases": app.behavior.producer_aliases,
        }
        for host, app in AGENT_HOSTS.items()
    }


def messages_js() -> str:
    """Project the id catalog; legacy English-keyed catalogs remain immutable."""
    words = workbench_words()
    one = catalog_words("one")
    apps = json.dumps(app_words(), ensure_ascii=False)
    return (
        f"const MESSAGE_WORDS = Object.freeze({json.dumps(words, ensure_ascii=False)});\n"
        f"const MESSAGE_ONE = Object.freeze({json.dumps(one, ensure_ascii=False)});\n"
        f"const AGENT_APPS = Object.freeze(Object.assign(Object.create(null), {apps}));\n"
    )


def hashed(name: str, data: bytes) -> str:
    """`workbench.css` -> `/workbench.<10 hex of sha256>.css`: a path a browser may keep."""
    stem, _dot, ext = name.rpartition(".")
    return f"/{stem}.{hashlib.sha256(data).hexdigest()[:10]}.{ext}"


def dictionary(source: str) -> str:
    """The dictionary as a file that may load before or after the app: it fills the one
    catalog object `i18n.js` reads (`window.ALPHA_ZH`), never replaces it, and says when it
    is complete."""
    head, tail = "window.ALPHA_ZH = {", "};"
    body, marker, freeze = source.rstrip().partition("\nconst legacyKeys = ")
    declared = body.startswith(head) or ("\n" + head) in body
    if not marker or not declared or not body.endswith(tail):
        raise SystemExit("zh.js: the dictionary is not `window.ALPHA_ZH = {...};`")
    body = body.replace(head, "const owner = {", 1)
    merge = "\nObject.assign(window.ALPHA_ZH || (window.ALPHA_ZH = {}), owner);\n"
    freeze = "const legacyKeys = " + freeze.replace(
        "Object.keys(window.ALPHA_ZH)", "Object.keys(owner)"
    )
    return "if (!window.ALPHA_ZH_READY) {\n" + body + merge + freeze + "\n}\n"


BY_THE_LIST = re.compile(r"choice-|picker-choose$")
"""What a list answers itself before a press is handed on (`Choice.press`, `Picker.choose`)."""


SIGN = re.compile(r"[\"'`/()\[\]{},]")


def parts(source: str, start: int) -> list[str]:
    """What stands between the bracket at `start` and the one that closes it, parted at the commas
    of its own depth; a comma or a bracket inside a text or a remark parts nothing."""
    found, depth, begun, at = [], 0, start + 1, start
    texts: list[int] = []  # the depth at which each template's own expression began
    while sign := SIGN.search(source, at):
        at, one = sign.start(), sign[0]
        if one in "'\"":
            at = re.compile(rf"(?:[^{one}\\]|\\.)*{one}", re.DOTALL).match(source, at + 1).end() - 1
        elif source.startswith("//", at):
            at = source.index("\n", at)
        elif source.startswith("/*", at):
            at = source.index("*/", at) + 1
        elif one == "`" or (one == "}" and texts and texts[-1] == depth):
            if one == "}":
                texts.pop()
            ends = re.compile(r"(?:[^`\\$]|\\.|\$(?!\{))*(`|\$\{)", re.DOTALL).match(source, at + 1)
            if ends[1] == "${":
                texts.append(depth)
            at = ends.end() - 1
        elif one in "([{":
            depth += 1
        elif one in ")]}":
            depth -= 1
            if not depth:
                return [*found, source[begun:at]]
        elif one == "," and depth == 1:
            found.append(source[begun:at])
            begun = at + 1
        at += 1
    raise SystemExit(f"workbench.source_unclosed: {source[start : start + 60]!r}")


def unanswered(app: str) -> list[str]:
    """Each action a page draws by its name that no table of actions answers: its press would
    find nobody. A builder is any function that takes an `action`; what it is given counts where it
    is a name, or a choice between names."""
    names = re.compile(r"'([a-z][a-z0-9-]*[a-z0-9])'")
    given_a_name = re.compile(r"\s*(?:[^?`]*\? )?'[a-z0-9-]+'(?: : '[a-z0-9-]*')?\s*")
    drawn = set(re.findall(r'data-action="([a-z][a-z0-9-]*)"', app))
    builders: dict[str, set[int]] = {}
    for made in re.finditer(r"\bfunction (\w+)\(|\bconst (\w+) = \((?=[^()]*\) =>)", app):
        for place, taken in enumerate(parts(app, made.end() - 1)):
            if re.fullmatch(r"\s*(?:action|\w+Action)(?: = '')?\s*", taken):
                builders.setdefault(made[1] or made[2], set()).add(place)
    for call in re.finditer(r"\w+(?=\()", app):
        places = builders.get(call[0], ())
        given = parts(app, call.end()) if places else []
        for one in (given[place] for place in places if place < len(given)):
            if given_a_name.fullmatch(one):
                drawn.update(names.findall(one.rsplit("? ", 1)[-1]))
    for told in re.finditer(r"\b(?:action|resetAction): ((?:[^,}\n?]+\? )?'[^,}\n]+)", app):
        drawn.update(names.findall(told[1]))
    answered = set(re.findall(r"\bACTIONS\['([\w-]+)'\] = ", app))
    for table in re.finditer(
        r"(?:const (?:PRODUCT_ACTIONS|OWN) = |Object\.assign\(ACTIONS, )\{", app
    ):
        for entry in parts(app, table.end() - 1):
            bare = re.sub(r"/\*.*?\*/|//[^\n]*", "", entry, flags=re.DOTALL).strip()
            answered.update(re.findall(r"^'?([\w-]+)'?(?=\s*[:(]|$)", bare))
    return sorted(one for one in drawn - answered if not BY_THE_LIST.match(one))


def render_outputs(
    *, product: bool = True, fonts: dict[str, bytes] | None = None
) -> dict[str, bytes]:
    """Render every built asset without writing it, from the named sources.

    Source CSS order and JavaScript semantics are preserved; trusted code is
    served as local assets under the Host's strict CSP. `product` is kept for
    the callers that pass it; there is no other build since the prototype
    entry retired.
    """
    del product
    manifest: dict[str, str] = {}
    outputs: dict[str, bytes] = {}

    # the fonts: their bytes are the product's, so their paths carry their hash
    for rel in FONT_FILES:
        data = fonts[rel] if fonts is not None else (ASSETS / rel).read_bytes()
        manifest[rel] = hashed(rel, data)

    source_parameters = parameters()
    css = parameters_css(source_parameters) + "\n" + concat(CSS_FILES, "css")
    for rel in FONT_FILES:
        css = css.replace(f"url(/{rel})", f"url({manifest[rel]})")
    outputs["workbench.css"] = css.encode("utf-8")

    zh = dictionary(read("js/data/zh.js"))
    outputs["workbench.zh.js"] = zh.encode("utf-8")

    engines = concat(ENGINE_FILES, "engine")
    pages = concat(APP_FILES, "app")
    if nobody := unanswered(pages):
        raise SystemExit(f"workbench.action_unanswered: {', '.join(nobody)}")
    app = parameters_js(source_parameters) + labels_js() + messages_js() + pages
    scripts = (
        "window.ALPHA_PRODUCT=true;",
        engines,
        '(()=>{"use strict";\n' + app + "\n})();",
    )
    javascript = "\n".join(scripts).replace("{{title_open}}", TITLE_OPEN)
    outputs["workbench.js"] = javascript.encode("utf-8")

    for name, data in list(outputs.items()):
        manifest[name] = hashed(name, data)
    prelude = (
        read("js/app/prelude.js")
        .replace("{{zh_src}}", manifest["workbench.zh.js"])
        .replace("{{zh_font}}", manifest[ZH_FONT])
    )
    outputs["workbench-prelude.js"] = prelude.encode("utf-8")
    manifest["workbench-prelude.js"] = hashed(
        "workbench-prelude.js", outputs["workbench-prelude.js"]
    )

    head = "\n".join(
        [f'<script src="{manifest["workbench-prelude.js"]}"></script>']
        + [
            f'<link rel="preload" href="{manifest[rel]}" as="font" type="font/woff2" crossorigin>'
            for rel in FIRST_FONTS
        ]
        + [f'<link rel="stylesheet" href="{manifest["workbench.css"]}">']
    )
    html = (
        read("shell.html")
        .replace("{{doctype}}", DOCTYPE.replace("doctype", "DOCTYPE"))
        .replace("{{html_open}}", HTML_OPEN)
        .replace("{{title_open}}", TITLE_OPEN)
        .replace("{{head}}", head)
        .replace("{{scripts}}", f'<script src="{manifest["workbench.js"]}" defer></script>')
    )
    outputs["workbench.html"] = html.encode("utf-8")

    manifest_text = json.dumps(manifest, indent=1, sort_keys=True) + "\n"
    outputs[MANIFEST] = manifest_text.encode("utf-8")
    return {name: data.replace(b"\r\n", b"\n") for name, data in outputs.items()}


def stale_outputs(expected: dict[str, bytes]) -> list[str]:
    """Name each built output that is absent or differs from the rendered bytes."""
    return [
        name
        for name, data in expected.items()
        if not (ASSETS / name).is_file() or (ASSETS / name).read_bytes() != data
    ]


def build(*, product: bool = True):
    """Write the rendered assets whole; the manifest is published last."""
    from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry

    outputs = render_outputs(product=product)
    try:
        for name, data in outputs.items():
            # each file whole or not at all: two test workers may build at once, and a reader
            # (the served page, a test reading the bundle) must never see half a file
            partial = ASSETS / f"{name}.{os.getpid()}.partial"
            partial.write_bytes(data)
            # Windows refuses to replace a file a request holds open; the Host reads it briefly.
            replace_with_retry(partial, ASSETS / name, delays=REPLACE_DELAYS)
    except OSError as error:
        raise AssetsUnwritable(f"local_web.assets_unwritable:{type(error).__name__}") from error
    return {"workbench.html": outputs["workbench.html"].decode("utf-8")}


def check():
    """Syntax-check the assembled scripts with node, then refuse a design value written outside
    the parameter source (scripts/check_ui_parameters.py)."""
    import sys

    spawn.run([sys.executable, str(ROOT / "scripts/check_ui_parameters.py")], check=True)
    engines = concat(ENGINE_FILES, "engine")
    app = (
        '(()=>{"use strict";\n'
        + parameters_js()
        + messages_js()
        + concat(APP_FILES, "app")
        + "\n})();"
    )
    prelude = read("js/app/prelude.js").replace("{{zh_src}}", "/workbench.zh.js")
    prelude = prelude.replace("{{zh_font}}", f"/{ZH_FONT}")
    zh = dictionary(read("js/data/zh.js"))
    with TemporaryDirectory(prefix="ui-syntax-") as directory:
        for label, code in [("engines", engines), ("app", app), ("prelude", prelude), ("zh", zh)]:
            probe = Path(directory) / f"{label}.js"
            probe.write_text(code, encoding="utf-8")
            spawn.run(["node", "--check", str(probe)], check=True)


def main(argv: list[str] | None = None) -> int:
    """Build the assets, or check that every output is current without writing.

    Args:
        argv: The command line, else the process's.

    Returns:
        0 once built or current; 1 when missing or stale; 2 for a build or check failure.
    """
    from alphalattice.interface.local_application.failure_codes import setup_failure

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Read only: check every built output is current, plus syntax and design values.",
    )
    parser.add_argument("--product", action="store_true", help="Accepted; the only build.")
    arguments = parser.parse_args(argv)
    try:
        if arguments.check:
            check()
            expected = render_outputs(product=arguments.product)
            stale = stale_outputs(expected)
            if stale:
                print(
                    json.dumps(
                        {
                            "status": "STALE",
                            "failure_code": "local_web.assets_stale",
                            "detail": (
                                "The Local Web's built outputs are missing or differ from their "
                                "sources. Build them before serving or testing."
                            ),
                            "outputs": stale,
                            "next_commands": {
                                "build": [
                                    sys.executable,
                                    "scripts/build_local_web_ui.py",
                                    "--product",
                                ]
                            },
                        }
                    )
                )
                return 1
            out = {"workbench.html": expected["workbench.html"].decode("utf-8")}
        else:
            out = build(product=arguments.product)
    except AssetsUnwritable as error:
        refusal = {
            **setup_failure(error),
            "status": "REFUSED",
            "failure_code": str(error),
            "detail": (
                "The build writes the Local Web assets beside their sources in the checkout, and "
                "this process could not write there, so the served assets are as they were. Build "
                "where the checkout can be written: serving reads the built assets."
            ),
            "next_action": "BUILD_WHERE_THE_CHECKOUT_CAN_BE_WRITTEN",
            "assets": str(ASSETS),
        }
        print(json.dumps(refusal, indent=1))
        return 2
    except Exception as error:
        # A build or check failure names its help without exposing a command's payload.
        help_command = [sys.executable, "scripts/build_local_web_ui.py", "--help"]
        print(
            json.dumps(
                {
                    **setup_failure(error),
                    "assets": str(ASSETS),
                    "next_commands": {"help": help_command},
                }
            )
        )
        return 2
    for name, html in out.items():
        print(f"{name}: {len(html.encode('utf-8')):,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
