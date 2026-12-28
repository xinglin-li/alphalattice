"""The append boundary's form checks, case by case, on in-memory events."""

from __future__ import annotations

import json

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.admit import (
    admit,
    lines_without_secrets,
    without_places,
    without_secrets,
)
from alphalattice.foundation.data_layer.chain import digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/admit.py"
OPTIONAL = {"required": [], "text": "optional"}
KEY = "sk-" + "a" * 24
CUT = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEabc\n+/def==\n"
PEM = CUT + "-----END RSA " + "PRIVATE KEY-----"


def _row(type_="note", attrs=None, text=None, **more):
    """An event of `type_` with `attrs`, naming `text`'s digest when it has one."""
    named = None if text is None else digest(text.encode())
    row = {"type": type_, "type_version": 1, "attrs": json.dumps(attrs or {})}
    return row | {"text_digest": named} | more


def _never(*_):
    """No definition is superseded."""
    return False


REFUSED = {
    "a required attribute missing": (
        _row("goal.set", {"note": "no title"}),
        None,
        {"required": ["title"]},
        "event_attrs_missing",
    ),
    "a text that is not the one its digest names": (
        _row(text="original"),
        "different",
        OPTIONAL,
        "event_text_unbound",
    ),
    "a required text absent": (_row(), None, {"text": "required"}, "event_text_missing"),
    "a live digest without its text": (_row(text="stated"), None, OPTIONAL, "event_text_missing"),
    "a text on a type that carries none": (
        _row(text="x"),
        "x",
        {"text": "none"},
        "text_unexpected",
    ),
    "a token count that is not a number": (
        _row(attrs={"gen_ai.usage.input_tokens": "unavailable"}),
        None,
        {},
        "event_attrs_form",
    ),
    "a boolean cost": (_row(attrs={"cost_usd": True}), None, {}, "event_attrs_form"),
    "an admission part without its knowledge times": (
        _row(attrs={"parts": ["2024"]}),
        None,
        {},
        "event_attrs_form",
    ),
    "an admission part whose range runs backwards": (
        _row(attrs={"parts": [{"part": "p", "min_known_asof_us": 2, "max_known_asof_us": 1}]}),
        None,
        {},
        "event_attrs_form",
    ),
    "a secret-named attribute with a value": (
        _row(attrs={"api_key": "x" * 12}),
        None,
        {},
        "event_secret",
    ),
    "a key-shaped value under any name": (
        _row(attrs={"tags": {"note": [KEY]}}),
        None,
        {},
        "event_secret",
    ),
    "a key in the text": (_row(text=f"key {KEY}"), f"key {KEY}", OPTIONAL, "event_secret"),
    "a credential setting's value": (
        _row("setting.changed", {"scope": "machine", "key": "provider_token", "value": 1}),
        None,
        {},
        "event_secret",
    ),
}


@pytest.mark.proves("data_layer.append_admits_only_a_keepable_event")
@pytest.mark.parametrize(("row", "text", "spec", "code"), REFUSED.values(), ids=REFUSED)
def test_an_event_the_log_cannot_keep_is_refused_by_name(row, text, spec, code):
    """Each form a permanent record must not take is refused with its code."""
    with pytest.raises(DataError) as refused:
        admit(row, text, spec, _never)
    assert refused.value.failure.code.endswith(code)


@pytest.mark.proves("data_layer.append_admits_only_a_keepable_event")
def test_an_inline_body_holding_a_key_is_refused():
    """An inline body that is text is kept forever, so it is scanned like a text."""
    with pytest.raises(DataError, match="body"):
        admit(_row(), None, {}, _never, body=f"key: {KEY}".encode())
    admit(_row(), None, {}, _never, body=b"\xff" + KEY.encode())  # not text: no scan


@pytest.mark.proves("data_layer.append_admits_only_a_keepable_event")
def test_a_live_write_under_a_superseded_definition_is_refused_and_replay_keeps_it():
    """New work never writes under a superseded metric; replay re-admits what was admitted once,
    a forgotten text included, and a keychain reference passes."""
    row = _row("result.recorded", {"measures": [["probe", 1, "", 1.0]]})
    superseded = {("metric", "probe", 1)}
    with pytest.raises(DataError, match="probe v1"):
        admit(row, None, {}, lambda *use: use in superseded)
    admit(row, None, {}, lambda *use: use in superseded, live=False)
    admit(_row(text="forgotten"), None, OPTIONAL, _never, live=False)
    admit(_row(attrs={"key": "api_key", "secret_ref": "alphalattice/provider"}), None, {}, _never)


@pytest.mark.proves("data_layer.a_place_on_this_machine_stays_here")
@pytest.mark.parametrize(
    ("said", "left"),
    [
        pytest.param(r"Read D:\Clients\Private Holdings, then go", "Read [path]", id="spaces"),
        pytest.param("Is it in /tmp or here?", "Is it in [path]", id="one-folder-of-the-root"),
        pytest.param("First.\n/data/x y z\nThen.", "First.\n[path]\nThen.", id="its-line-alone"),
        pytest.param(r'"D:\My Files\a b" holds it', '"[path]" holds it', id="in-quotes"),
        pytest.param(
            "\u770bD:/\u5ba2\u6237/\u8868.xlsx\uff0c\u518d\u6bd4", "\u770b[path]", id="chinese"
        ),
        pytest.param("\u653e\u5728/tmp/x\u91cc", "\u653e\u5728[path]", id="chinese-root"),
        pytest.param(r"Two: \\nas\deals\x.csv, ~/a.md", "Two: [path]", id="share"),
        pytest.param(r"Read \Clients\Private Holdings before", "Read [path]", id="drive-root"),
        pytest.param("\u770b\\\u5ba2\u6237\\a b", "\u770b[path]", id="chinese-drive-root"),
        pytest.param(r"At:\\?\C:\a b", "At:[path]", id="long-path"),
        pytest.param("In ~/a b, ../c or %TEMP%\\d", "In [path]", id="home"),
        pytest.param("path=file:///srv/a/b.pdf", "path=[path]", id="file-address"),
        pytest.param("P/E, km/h, 10/12/2025, 1 / 2", "P/E, km/h, 10/12/2025, 1 / 2", id="no-path"),
        pytest.param("\u6536\u76ca/\u98ce\u9669", "\u6536\u76ca/\u98ce\u9669", id="chinese-or"),
        pytest.param("https://www.sec.gov/a/x.htm", "https://www.sec.gov/a/x.htm", id="web"),
    ],
)
def test_a_place_on_somebodys_machine_is_taken_out_of_a_sentence(said: str, left: str) -> None:
    """A name may hold spaces, so all after a path begins goes with it, to its line's end or its
    double quotes', in each form a person writes one; what stands before it stays."""
    assert without_places(said) == left


@pytest.mark.proves("data_layer.a_key_in_a_scripts_text_is_never_kept")
def test_a_key_is_taken_out_of_a_text_and_the_rest_stays():
    """Each one whole, wherever it stands, and a private key from its first line to its last, or to
    the text's end; the same when the text comes a line at a time."""
    text = f"key = {KEY!r}\nprint('NVDA', 0.153)\n{PEM}\nafter\n{PEM!r} and {PEM!r}\n# {KEY}\n{CUT}"
    kept = (
        "key = '[redacted]'\nprint('NVDA', 0.153)\n[redacted]\nafter\n"
        "'[redacted]' and '[redacted]'\n# [redacted]\n[redacted]"
    )
    assert without_secrets(text) == kept and without_secrets(kept) == kept
    assert "".join(lines_without_secrets(text.splitlines(keepends=True))) == kept
