"""What a source of data must declare, and what it may be asked."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

from alphalattice.protocols.plugin_contract.data_source import Ask, DataSource, key_variable

TEST_SOURCE = "src/alphalattice/protocols/plugin_contract/data_source.py"
SERIES: dict[str, Any] = {
    "serves": "series",
    "names": "as given",
    "public_on": 1,
    "may_change": "never",
    "reach": ["api.example.org"],
    "pace": 50,
    "terms": {"page": "https://example.org/terms", "may_keep": True},
}
KEY = {"name": "token", "location": "query"}
TWO = ["api.example.org", "data.example.org"]
BY_LIBRARY = {
    "library": {"packages": ["made-up==1.0"], "sends_by": "python"},
    "key": {"name": "token", "location": "library", "host": TWO[0]},
}
PRICES = SERIES | {
    "serves": "prices",
    "public_on": "close",
    "market": {"calendar": "XNYS", "currency": "USD"},
    "prices_are": "raw",
    "volume_is": "shares",
    "actions": "with",
}
OWN_FILE = {k: v for k, v in PRICES.items() if k not in ("reach", "pace", "terms")} | {
    "file": "C:/Books/Mine/prices.csv",
    "answers": "text/csv",
}


@pytest.mark.proves("plugin_contract.a_source_declares_what_a_reader_must_know")
@pytest.mark.parametrize(
    ("declared", "said"),
    [
        (PRICES, None),
        (SERIES, None),
        (PRICES | {"prices_are": None}, "prices also declare prices_are"),
        (SERIES | {"actions": "with"}, "only prices declare actions"),
        (SERIES | {"reach": ["*.example.org"]}, "reach"),
        (SERIES | {"reach": ["https://api.example.org"]}, "reach"),
        (SERIES | {"reach": []}, "reach"),
        (SERIES | {"pace": 0}, "pace"),
        (SERIES | {"absent": [200]}, "absent"),
        (SERIES | {"absent": [404, 429]}, "absent may not hold"),
        (SERIES | {"absent": [401]}, "absent may not hold"),
        (PRICES | {"public_on": "field"}, "prices are public at their close"),
        (SERIES | {"reach": ["api-.example.org"]}, "reach"),
        (SERIES | {"reach": ["api.-example.org"]}, "reach"),
        (SERIES | {"key": KEY}, None),
        (SERIES | {"key": KEY | {"variable": "GITHUB_TOKEN"}}, "key.variable"),
        (SERIES | {"key": KEY | {"host": "example.net"}}, "key.host names one of reach"),
        (SERIES | {"key": KEY, "reach": TWO}, "key.host names one of reach"),
        (SERIES | {"key": KEY | {"host": TWO[1]}, "reach": TWO}, None),
        (SERIES | BY_LIBRARY, None),
        (SERIES | BY_LIBRARY | {"reach": TWO}, "that key's one host alone"),
        (SERIES | BY_LIBRARY | {"reach": TWO, "key": None}, None),
        (SERIES | {"adjusts": True}, "adjusts"),
        (PRICES | {"columns": {"close": "Adj Close", "volume": None}}, None),
        (PRICES | {"columns": {"clse": "Adj Close"}}, "not clse"),
        (PRICES | {"columns": {"close": None}}, "every row has its close"),
        (PRICES | {"unit": "percent"}, "only a series declares unit"),
        (SERIES | {"unit": "percent", "zone": "America/New_York"}, None),
        (SERIES | {"zone": "New York"}, "zone"),
        (OWN_FILE, None),
        (OWN_FILE | {"reach": TWO}, "a file is read here"),
        (OWN_FILE | {"answers": "application/json"}, "text/csv"),
        ({**SERIES, "terms": None}, "declares reach and terms"),
    ],
    ids=[
        "prices",
        "series",
        "no-basis",
        "series-with-prices",
        "pattern",
        "address",
        "no-host",
        "no-pace",
        "ok-absent",
        "rate-limit-absent",
        "wrong-key-absent",
        "prices-on-a-field",
        "label-ends-in-a-hyphen",
        "label-begins-with-one",
        "key",
        "key-names-a-variable",
        "key-for-another-host",
        "key-for-one-of-two",
        "key-for-the-second",
        "key-for-a-library",
        "key-for-a-library-of-two-hosts",
        "library-of-two-hosts-and-no-key",
        "unknown",
        "columns",
        "column-of-ours-misspelt",
        "no-close",
        "unit-of-prices",
        "unit",
        "no-zone",
        "file",
        "file-and-address",
        "file-not-csv",
        "address-without-terms",
    ],
)
def test_a_declaration_says_all_a_reader_must_know(declared: object, said: str | None) -> None:
    """Prices say which market, whether they are adjusted, what volume counts and where splits
    are; no host is a pattern; a word the contract does not have is refused."""
    text = json.dumps(declared)
    if said is None:
        assert DataSource.model_validate_json(text).looking_only is False
        return
    with pytest.raises(ValueError, match=said):
        DataSource.model_validate_json(text)


@pytest.mark.proves("plugin_contract.a_source_declares_what_a_reader_must_know")
def test_prices_with_no_splits_told_are_for_looking_only() -> None:
    """And what is asked of one is in order and names each once."""
    assert DataSource.model_validate_json(json.dumps(PRICES | {"actions": "none"})).looking_only
    for names, last in ((("A", "A"), "2024-01-03"), (("A",), "2024-01-01")):
        with pytest.raises(ValueError, match=r"twice|before"):
            Ask(names=names, first_day=date(2024, 1, 2), last_day=date.fromisoformat(last))


@pytest.mark.proves("plugin_contract.a_source_declares_what_a_reader_must_know")
def test_no_two_hosts_have_one_key_variable() -> None:
    """The variable says which host its key goes to, so none can be read for another."""
    assert key_variable("api.tiingo.com") == "ALPHALATTICE_KEY_API_TIINGO_COM"
    hosts = ["api.tiingo.com", "api-tiingo.com", "api.tiingo-com", "api--tiingo.com", "a-b-c.d"]
    assert len({key_variable(host) for host in hosts}) == len(hosts)
