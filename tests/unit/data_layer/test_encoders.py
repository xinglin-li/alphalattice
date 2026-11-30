"""The retrieval store's model files, read without a model runtime."""

from __future__ import annotations

import json
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import encoders
from alphalattice.foundation.data_layer.encoders import head, safetensors

TEST_SOURCE = "src/alphalattice/foundation/data_layer/encoders.py"


def _file(path, tensors: dict[str, tuple[str, list[int], bytes]]) -> None:
    header, body = {"__metadata__": {"format": "pt"}}, b""
    for name, (dtype, shape, data) in tensors.items():
        header[name] = {
            "dtype": dtype,
            "shape": shape,
            "data_offsets": [len(body), len(body) + len(data)],
        }
        body += data
    encoded = json.dumps(header).encode()
    path.write_bytes(struct.pack("<Q", len(encoded)) + encoded + body)


@pytest.mark.proves("data_layer.model_head_tensors_read_as_float32")
def test_a_head_file_reads_its_float32_tensors_by_name_and_refuses_another_dtype(tmp_path) -> None:
    """Each named tensor comes back with its shape from its byte range, the metadata entry is not
    a tensor, and a tensor of another dtype is refused by name."""
    weight = np.arange(6, dtype="<f4").reshape(2, 3)
    bias = np.asarray([0.5], dtype="<f4")
    head = tmp_path / "head.safetensors"
    _file(
        head,
        {
            "linear.bias": ("F32", [1], bias.tobytes()),
            "linear.weight": ("F32", [2, 3], weight.tobytes()),
        },
    )
    read = safetensors(head)
    assert set(read) == {"linear.bias", "linear.weight"}
    assert np.array_equal(read["linear.weight"], weight) and np.array_equal(
        read["linear.bias"], bias
    )
    half = tmp_path / "half.safetensors"
    _file(half, {"w": ("F16", [2], np.zeros(2, dtype="<f2").tobytes())})
    with pytest.raises(DataError) as refused:
        safetensors(half)
    assert refused.value.failure.code == "data_layer.knowledge_model_unavailable"


@pytest.mark.proves("data_layer.reranker_head_scores_the_first_token")
def test_the_head_scores_each_row_by_its_first_token_through_gelu_and_layer_norm() -> None:
    """Only each row's first token reaches the score: Dense, exact GELU, LayerNorm, then the
    final Dense with its bias; the second row's other tokens change nothing."""
    hidden = np.asarray([[[1.0, -1.0], [9.0, 9.0]], [[1.0, -1.0], [-7.0, 3.0]]], dtype=np.float32)
    identity, ones, zeros = (
        np.eye(2, dtype=np.float32),
        np.ones(2, np.float32),
        np.zeros(2, np.float32),
    )
    last, bias = np.asarray([[1.0], [-1.0]], dtype=np.float32), np.asarray([0.5], np.float32)
    scores = head(hidden, identity, ones, zeros, last, bias)
    # GELU(1) = 0.8413 and GELU(-1) = -0.1587 sit 0.5 either side of their mean, so LayerNorm
    # makes them +1 and -1 (less epsilon's share), and the final Dense gives 1 - (-1) + 0.5.
    expected = 2 * 0.5 / np.sqrt(0.25 + 1e-5) + 0.5
    assert scores.shape == (2,) and np.allclose(scores, expected, atol=1e-5)


@pytest.mark.proves("data_layer.static_encoder_bounds_inference_memory")
def test_encoder_preserves_order_and_padding_across_memory_bounded_batches(monkeypatch, tmp_path):
    """A large passage request slices the padded inputs and releases unused CPU arena memory."""
    calls = []

    class RunOptions:
        def __init__(self):
            self.entries = {}

        def add_run_config_entry(self, name, value):
            self.entries[name] = value

    def run(_outputs, inputs, options=None):
        ids = inputs["input_ids"]
        calls.append((ids.shape, options.entries if options is not None else None))
        rows = np.zeros((len(ids), encoders.DIMENSION), dtype=np.float32)
        rows[np.arange(len(ids)), ids[:, 0]] = 1
        return (rows,)

    def tokenize(texts, *, add_special_tokens):
        assert not add_special_tokens
        return [SimpleNamespace(ids=[int(text)] * (1 + int(text) % 2)) for text in texts]

    def cpu_session(_graph, *, sess_options, providers):
        assert sess_options.intra_op_num_threads == encoders.THREADS
        return SimpleNamespace(get_providers=lambda: providers, run=run)

    tokenizer = SimpleNamespace(no_padding=lambda: None, encode_batch=tokenize)
    modules = {
        "tokenizers": SimpleNamespace(Tokenizer=SimpleNamespace(from_file=lambda _: tokenizer)),
        "onnxruntime": SimpleNamespace(
            RunOptions=RunOptions,
            SessionOptions=lambda: SimpleNamespace(add_session_config_entry=lambda *_: None),
            InferenceSession=cpu_session,
            ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL="sequential"),
            GraphOptimizationLevel=SimpleNamespace(ORT_ENABLE_ALL="all"),
        ),
    }
    monkeypatch.setattr(encoders, "importlib", SimpleNamespace(import_module=modules.__getitem__))

    encoder = encoders.StaticEncoder(tmp_path)
    vectors = encoder.embed_passages([str(index) for index in range(129)])

    shrink = {"memory.enable_memory_arena_shrinkage": "cpu:0"}
    assert calls == [((128, 2), shrink), ((1, 2), shrink)]
    np.testing.assert_array_equal(vectors, np.eye(encoders.DIMENSION, dtype=np.float32)[:129])
