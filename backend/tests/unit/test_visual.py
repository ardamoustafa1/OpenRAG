import sys
import types
from unittest.mock import MagicMock

import pytest

from app.rag.visual import (
    ColPaliVisualEmbedder,
    NoOpVisualEmbedder,
    VisualEmbedderError,
    get_visual_embedder,
    mean_pool,
    render_pdf_pages,
)

# ─── Fakes for the torch / colpali / PIL stack ────────────────────────────────


class _FakeTensor:
    """Minimal stand-in for a torch tensor holding nested floats."""

    def __init__(self, data):
        self._data = data

    def __iter__(self):
        return iter(_FakeTensor(row) for row in self._data)

    def to(self, *_args, **_kwargs):
        return self

    def cpu(self):
        return self

    def tolist(self):
        return self._data


class _FakeBatch(dict):
    """Processor output: dict-like (so ** works) with a .to(device)."""

    def to(self, _device):
        return self


class _NoGrad:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


@pytest.fixture
def fake_torch(monkeypatch):
    torch = types.ModuleType("torch")
    torch.no_grad = _NoGrad
    torch.float32 = "float32"
    monkeypatch.setitem(sys.modules, "torch", torch)
    return torch


@pytest.fixture
def fake_pil(monkeypatch):
    """PIL.Image.open that succeeds unless the bytes say 'corrupt'."""
    pil = types.ModuleType("PIL")
    image_mod = types.ModuleType("PIL.Image")

    class _Img:
        def __init__(self, raw):
            self.raw = raw

        def convert(self, _mode):
            return self

    def _open(buf):
        raw = buf.read()
        if b"corrupt" in raw:
            raise OSError("cannot identify image file")
        return _Img(raw)

    image_mod.open = _open
    pil.Image = image_mod
    monkeypatch.setitem(sys.modules, "PIL", pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", image_mod)
    return image_mod


def _loaded_embedder(page_embeddings) -> ColPaliVisualEmbedder:
    """A ColPali embedder with the model/processor already 'loaded'."""
    embedder = ColPaliVisualEmbedder()
    processor = MagicMock()
    processor.process_images.return_value = _FakeBatch(pixel_values=[1, 2])
    processor.process_queries.return_value = _FakeBatch(input_ids=[1, 2])
    model = MagicMock()
    model.device = "cuda:0"
    model.return_value = _FakeTensor(page_embeddings)
    embedder._processor = processor
    embedder._model = model
    return embedder


# ─── mean_pool ────────────────────────────────────────────────────────────────


def test_mean_pool_averages_patch_vectors():
    assert mean_pool([[0.0, 2.0], [2.0, 4.0]]) == [1.0, 3.0]


def test_mean_pool_empty_is_empty():
    assert mean_pool([]) == []


def test_mean_pool_rejects_ragged_vectors():
    with pytest.raises(VisualEmbedderError):
        mean_pool([[1.0, 2.0], [3.0]])


# ─── ColPali forward pass ─────────────────────────────────────────────────────


def test_embed_pages_multivector_runs_forward_pass(fake_torch, fake_pil):
    embedder = _loaded_embedder(
        [
            [[1.0, 2.0], [3.0, 4.0]],  # page 1: 2 patches
            [[5.0, 6.0], [7.0, 8.0]],  # page 2: 2 patches
        ]
    )

    out = embedder.embed_pages_multivector([b"png-one", b"png-two"])

    assert out == [[[1.0, 2.0], [3.0, 4.0]], [[5.0, 6.0], [7.0, 8.0]]]
    # Two decoded RGB images went into the processor
    images = embedder._processor.process_images.call_args[0][0]
    assert len(images) == 2
    # Forward pass ran with the processor batch unpacked as kwargs
    embedder._model.assert_called_once_with(pixel_values=[1, 2])


def test_embed_pages_pools_multivector_to_single_vector(fake_torch, fake_pil):
    embedder = _loaded_embedder([[[1.0, 2.0], [3.0, 4.0]]])
    assert embedder.embed_pages([b"png"]) == [[2.0, 3.0]]


def test_embed_pages_empty_list_skips_model(fake_torch, fake_pil):
    embedder = _loaded_embedder([])
    assert embedder.embed_pages([]) == []
    assert embedder.embed_pages_multivector([]) == []
    embedder._model.assert_not_called()


def test_embed_pages_rejects_corrupt_image_bytes(fake_torch, fake_pil):
    embedder = _loaded_embedder([])
    with pytest.raises(VisualEmbedderError, match="could not be decoded"):
        embedder.embed_pages([b"corrupt-bytes"])


def test_embed_pages_rejects_empty_image_bytes(fake_torch, fake_pil):
    embedder = _loaded_embedder([])
    with pytest.raises(VisualEmbedderError, match="empty"):
        embedder.embed_pages([b""])


def test_embed_query_uses_text_tower(fake_torch, fake_pil):
    embedder = _loaded_embedder([[[0.5, 0.5], [1.5, 1.5]]])

    out = embedder.embed_query("where is the wiring diagram?")

    assert out == [[0.5, 0.5], [1.5, 1.5]]
    embedder._processor.process_queries.assert_called_once_with(
        ["where is the wiring diagram?"]
    )
    embedder._processor.process_images.assert_not_called()


def test_embed_query_blank_returns_empty(fake_torch, fake_pil):
    embedder = _loaded_embedder([])
    assert embedder.embed_query("   ") == []
    embedder._model.assert_not_called()


def test_batch_moved_to_model_device(fake_torch, fake_pil):
    embedder = _loaded_embedder([[[1.0]]])

    class _TrackingBatch(_FakeBatch):
        moved_to = None

        def to(self, device):
            _TrackingBatch.moved_to = device
            return self

    embedder._processor.process_images.return_value = _TrackingBatch(pixel_values=[1])
    embedder.embed_pages_multivector([b"png"])
    assert _TrackingBatch.moved_to == "cuda:0"


def test_noop_embedder_is_unavailable_and_empty():
    embedder = NoOpVisualEmbedder()
    assert embedder.is_available is False
    assert embedder.embed_pages([b"fake-image"]) == []


def test_factory_returns_noop_when_disabled(monkeypatch):
    monkeypatch.setattr("app.rag.visual.settings.RAG_MULTIMODAL_ENABLED", False)
    assert isinstance(get_visual_embedder(), NoOpVisualEmbedder)


def test_factory_returns_colpali_when_enabled(monkeypatch):
    monkeypatch.setattr("app.rag.visual.settings.RAG_MULTIMODAL_ENABLED", True)
    assert isinstance(get_visual_embedder(), ColPaliVisualEmbedder)


def test_colpali_reports_unavailable_without_deps():
    # torch/colpali_engine are not in the default install, so is_available
    # must be False rather than raising at import time.
    embedder = ColPaliVisualEmbedder()
    assert embedder.is_available is False


def test_colpali_embed_raises_clear_error_without_deps():
    embedder = ColPaliVisualEmbedder()
    with pytest.raises(VisualEmbedderError):
        embedder.embed_pages([b"fake-image"])


def test_render_pdf_pages_without_pymupdf_returns_empty():
    # PyMuPDF is not a default dependency — must degrade to [] not crash.
    assert render_pdf_pages(b"%PDF-1.4 fake") == []
