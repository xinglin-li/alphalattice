import json
import os

import numpy as np
import pytest

from alphalattice.foundation.data_layer import history
from alphalattice.investment.portfolio_strategy_lab.publication.advancement_ledger import (
    AdvancementLedgerStore,
    AdvancementLedgerStoreError,
)
from alphalattice.investment.portfolio_strategy_lab.publication.portfolio_ledger import (
    ObservationPart,
    PortfolioLedgerStore,
)
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/publication/advancement_ledger.py"


@pytest.mark.proves("portfolio_strategy_lab.advancement_refuses_an_index_for_another_program")
def test_a_program_receipt_index_cannot_claim_another_program(tmp_path):
    store = AdvancementLedgerStore(tmp_path)
    requested = fixture_digest("a")
    assert store.find_receipt_for(requested) is None
    index = store.root / "index" / "by-program" / f"{blake3_filename(requested)}.json"
    index.parent.mkdir(parents=True)
    index.write_text(
        json.dumps({"program_hash": fixture_digest("b"), "receipt_hash": fixture_digest("c")}),
        encoding="utf-8",
    )
    with pytest.raises(
        AdvancementLedgerStoreError, match=r"portfolio_advancement\.receipt_index_tampered"
    ):
        store.find_receipt_for(requested)


SHARED = {  # each public category whose models the advancement root publishes too, by its own
    "decision-observation-parts": "decision-observation-parts",
    "decision-observation-heads": "decision-observation-heads",
    "decision-updates": "decision-candidates",
}


@pytest.mark.proves("portfolio_strategy_lab.ledger_stores_an_equal_file_once")
@pytest.mark.parametrize(
    "form", ["public first", "advancement first", "no links", "lane kept", "lane not kept"]
)
def test_the_ledger_names_an_equal_file_again_instead_of_writing_it(tmp_path, monkeypatch, form):
    """A file both ledger roots publish, or an input lane the array door keeps, is stored once."""
    public = PortfolioLedgerStore(tmp_path)
    if form.startswith("lane"):
        values = np.linspace(-0.02, 0.03, 12) + (0.0 if form == "lane kept" else 7.0)
        # The data root on the ledger's volume, where a link reaches (a runner's temp folders
        # may be on two volumes).
        with history.own_root(tmp_path / "data-root"):
            if form == "lane kept":
                history.keep_array({"value": values})
            digest = public.publish_lane(category="realized-returns", values=values)
            lane = public.content.artifact_path(
                category="lanes/realized-returns", content_hash=digest, extension="parquet"
            )
            read = public.load_lane(category="realized-returns", content_hash=digest)
            assert np.array_equal(np.frombuffer(read), values)
            assert (history.array_profile(digest) is not None) is (form == "lane kept")
            kept = form == "lane kept"
            assert not kept or os.path.samefile(lane, history.array_body_path(digest))
        return
    advancement = AdvancementLedgerStore(tmp_path)
    if form == "no links":
        monkeypatch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(OSError("no links here")))
    part = ObservationPart.model_construct(payload_json="[1]", content_hash=fixture_digest("p"))
    for mine, its in SHARED.items():
        places = ((public, mine), (advancement, its))
        for store, category in places if form != "advancement first" else reversed(places):
            store.content.publish_model(
                category=category, value=part, identity_field="content_hash"
            )
        paths = [
            store.content.artifact_path(category=c, content_hash=part.content_hash)
            for store, c in places
        ]
        assert os.path.samefile(*paths) is (form != "no links")
        assert paths[0].read_bytes() == paths[1].read_bytes()
