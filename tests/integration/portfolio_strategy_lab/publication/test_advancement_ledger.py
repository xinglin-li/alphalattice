import errno
import json
import os
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from alphalattice.foundation.data_layer import arrays, history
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
    "form",
    [
        "public first",
        "advancement first",
        "no links",
        "lane kept",
        "lane kept in an earlier Snappy body",
        "lane not kept",
        "lane on another volume",
        "lane with a different shape on another volume",
        "same weights in two categories",
    ],
)
def test_the_ledger_names_an_equal_file_again_instead_of_writing_it(tmp_path, monkeypatch, form):
    """A file both ledger roots publish, or an input lane the array door keeps, is stored once."""
    public = PortfolioLedgerStore(tmp_path)
    if form == "same weights in two categories":
        values = np.array([0.4, 0.6])
        categories = ("final-weights", "boundary-weights")
        with history.own_root(tmp_path / "data-root"):
            digests = [
                public.publish_lane(category=category, values=values) for category in categories
            ]
        assert len(set(digests)) == 1
        paths = [
            public.content.artifact_path(
                category=f"lanes/{category}", content_hash=digest, extension="parquet"
            )
            for category, digest in zip(categories, digests, strict=True)
        ]
        assert os.path.samefile(*paths)
        for category, digest in zip(categories, digests, strict=True):
            assert public.load_lane(category=category, content_hash=digest) == values.tobytes()
        return
    if form.startswith("lane"):
        kept = form != "lane not kept"
        same_shape = form != "lane with a different shape on another volume"
        cross_volume = form.endswith("another volume")
        values = np.linspace(-0.02, 0.03, 12) + (0.0 if kept else 7.0)
        # Own a local data root even when the runner's default roots span volumes.
        with history.own_root(tmp_path / "data-root"):
            if kept:
                with monkeypatch.context() as earlier:
                    if form == "lane kept in an earlier Snappy body":
                        encode = arrays.pq.write_table
                        earlier.setattr(
                            arrays.pq,
                            "write_table",
                            lambda *args, **kw: encode(*args, **{**kw, "compression": "snappy"}),
                        )
                    held = history.keep_array(
                        {"value": values if same_shape else values.reshape(3, 4)}, use="score"
                    )
                body = history.array_body_path(held)
                codec = pq.ParquetFile(body).metadata.row_group(0).column(0).compression
                assert codec == ("SNAPPY" if form.endswith("Snappy body") else "UNCOMPRESSED")
            if cross_volume:
                stat = Path.stat
                link = os.link

                def cross_volume_stat(path, *args, **kwargs):
                    result = stat(path, *args, **kwargs)
                    if path != body:
                        return result
                    fields = list(result)
                    fields[2] += 1  # st_dev
                    return os.stat_result(fields)

                def cross_volume_link(source, target):
                    if Path(source) == body:
                        raise OSError(errno.EXDEV, "another volume")
                    return link(source, target)

                monkeypatch.setattr(Path, "stat", cross_volume_stat)
                monkeypatch.setattr(os, "link", cross_volume_link)
                history.open_history("lane-owner", "Portfolio", tmp_path)
            try:
                digest = public.publish_lane(category="realized-returns", values=values)
                lane = public.content.artifact_path(
                    category="lanes/realized-returns", content_hash=digest, extension="parquet"
                )
                read = public.load_lane(category="realized-returns", content_hash=digest)
                assert np.array_equal(np.frombuffer(read), values)
                assert (history.array_profile(digest) is not None) is kept
                if cross_volume:
                    assert lane.is_file() is (not same_shape)
                    assert lane.with_suffix(".json").is_file() is same_shape
                    assert history.array_held_by(digest, "lane-owner") is same_shape
                    if not same_shape:
                        assert history.array_profile(digest)["shape"] == [3, 4]
                elif kept:
                    assert os.path.samefile(lane, body)
            finally:
                if cross_volume:
                    history.close_history()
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
