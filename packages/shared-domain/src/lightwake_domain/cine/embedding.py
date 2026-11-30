# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local, free sentence embeddings for the cinematography corpus (ADR-030).

`intfloat/multilingual-e5-small` (MIT, 384 dimensions, Spanish and English among ~100 languages)
run with plain NumPy. Python 3.15 has no onnxruntime wheel, and torch is far too heavy for the
api/mcp/worker images, so the BERT encoder is implemented here in ~100 lines (tokenised with
SentencePiece): a 12-layer,
384-wide post-LayerNorm BERT with mean pooling and L2 normalisation, exactly what
sentence-transformers does for this model (checked against `transformers` to 1e-5, see the ADR).

The weights are memory-mapped from `model.safetensors`: the 250k x 384 word-embedding table (80 %
of the file) stays on disk and only the rows a text uses are paged in, so a process holds roughly
the 90 MB of encoder layers. Nothing here touches the network: the files are fetched once by
`python -m lightwake_worker.cine_corpus fetch-model` (or baked into the image) and checked against pinned sha256.

E5 needs a prefix: "query: " for the search text, "passage: " for the stored chunks.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import struct

import numpy as np
from numpy.typing import NDArray

MODEL_NAME = "intfloat/multilingual-e5-small"
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
DIMENSIONS = 384
MAX_TOKENS = 512
#: file -> sha256 at MODEL_REVISION. A file that does not match is refused, never half-used.
MODEL_FILES: dict[str, str] = {
    "config.json": "69137736cab8b8903a07fe8afaafdda25aac55415a12a55d1bffa9f581abf959",
    "sentencepiece.bpe.model": "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
    "model.safetensors": "1a55775f53449dac10a2bcbc312469fac40b96d53198c407081a831f81c98477",
}
DEFAULT_MODEL_DIR = Path.home() / ".cache" / "lightwake" / "models" / "multilingual-e5-small"

Vector = NDArray[np.float32]
_DTYPES = {"F32": np.float32, "F16": np.float16, "I64": np.int64}  # I64: position_ids buffer


class EmbeddingModelMissingError(RuntimeError):
    """The model files are not there (or do not match their hash): run `cine_corpus fetch-model`."""


def model_dir() -> Path:
    return Path(os.environ.get("CINE_MODEL_DIR") or DEFAULT_MODEL_DIR)


def model_present(directory: Path | None = None) -> bool:
    d = directory or model_dir()
    return all((d / name).is_file() for name in MODEL_FILES)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _mmap_safetensors(path: Path) -> dict[str, NDArray]:
    """safetensors = u64 header length + JSON header + raw little-endian tensors."""
    with path.open("rb") as f:
        (header_len,) = struct.unpack("<Q", f.read(8))
        header = json.loads(f.read(header_len))
    base = 8 + header_len
    tensors: dict[str, NDArray] = {}
    for name, meta in header.items():
        if name == "__metadata__":
            continue
        start, end = meta["data_offsets"]
        dtype = np.dtype(_DTYPES[meta["dtype"]]).newbyteorder("<")
        count = (end - start) // dtype.itemsize
        tensors[name] = np.memmap(
            path, dtype=dtype, mode="r", offset=base + start, shape=(count,)
        ).reshape(meta["shape"])
    return tensors


def _erf(x: NDArray) -> NDArray:
    """Abramowitz & Stegun 7.1.26 (max error 1.5e-7): NumPy has no vectorised erf."""
    sign = np.sign(x)
    a = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * a)
    poly = t * (
        0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429)))
    )
    return sign * (1.0 - poly * np.exp(-a * a))


def _gelu(x: NDArray) -> NDArray:
    return 0.5 * x * (1.0 + _erf(x / np.sqrt(2.0)))


def _layer_norm(x: NDArray, w: NDArray, b: NDArray, eps: float) -> NDArray:
    mean = x.mean(-1, keepdims=True)
    var = ((x - mean) ** 2).mean(-1, keepdims=True)
    return (x - mean) / np.sqrt(var + eps) * w + b


@dataclass(frozen=True)
class _Layer:
    qkv_w: NDArray  # (3h, h): q, k, v stacked for one matmul
    qkv_b: NDArray
    out_w: NDArray
    out_b: NDArray
    ln1_w: NDArray
    ln1_b: NDArray
    up_w: NDArray
    up_b: NDArray
    down_w: NDArray
    down_b: NDArray
    ln2_w: NDArray
    ln2_b: NDArray


class Embedder:
    """Thread-safe for reads (pure NumPy on immutable arrays). Build it once per process."""

    name = f"{MODEL_NAME}@{MODEL_REVISION[:12]}"

    def __init__(self, directory: Path | None = None, *, verify: bool = True) -> None:
        import sentencepiece  # C++ wheel (cp315); imported lazily for light imports

        d = directory or model_dir()
        if not model_present(d):
            raise EmbeddingModelMissingError(
                f"embedding model not found in {d}: run `python -m lightwake_worker.cine_corpus fetch-model`"
            )
        if verify:
            for name, digest in MODEL_FILES.items():
                if sha256_file(d / name) != digest:
                    raise EmbeddingModelMissingError(
                        f"{name} in {d} does not match its pinned sha256"
                    )
        cfg = json.loads((d / "config.json").read_text())
        self.heads: int = cfg["num_attention_heads"]
        self.hidden: int = cfg["hidden_size"]
        self.eps: float = cfg["layer_norm_eps"]
        self.sp = sentencepiece.SentencePieceProcessor(
            model_file=str(d / "sentencepiece.bpe.model")
        )
        t = _mmap_safetensors(d / "model.safetensors")
        p = "embeddings."
        if f"{p}word_embeddings.weight" not in t:  # some exports prefix everything with "bert."
            t = {k.removeprefix("bert."): v for k, v in t.items()}
        f32 = lambda name: np.asarray(t[name], dtype=np.float32)  # noqa: E731
        self.word = t[f"{p}word_embeddings.weight"]  # stays memory-mapped
        self.pos = f32(f"{p}position_embeddings.weight")
        self.type0 = f32(f"{p}token_type_embeddings.weight")[0]
        self.emb_ln = (f32(f"{p}LayerNorm.weight"), f32(f"{p}LayerNorm.bias"))
        self.layers: list[_Layer] = []
        for i in range(cfg["num_hidden_layers"]):
            q = f"encoder.layer.{i}."
            a = q + "attention."
            self.layers.append(
                _Layer(
                    qkv_w=np.concatenate(
                        [f32(f"{a}self.{n}.weight") for n in ("query", "key", "value")]
                    ),
                    qkv_b=np.concatenate(
                        [f32(f"{a}self.{n}.bias") for n in ("query", "key", "value")]
                    ),
                    out_w=f32(f"{a}output.dense.weight"),
                    out_b=f32(f"{a}output.dense.bias"),
                    ln1_w=f32(f"{a}output.LayerNorm.weight"),
                    ln1_b=f32(f"{a}output.LayerNorm.bias"),
                    up_w=f32(f"{q}intermediate.dense.weight"),
                    up_b=f32(f"{q}intermediate.dense.bias"),
                    down_w=f32(f"{q}output.dense.weight"),
                    down_b=f32(f"{q}output.dense.bias"),
                    ln2_w=f32(f"{q}output.LayerNorm.weight"),
                    ln2_b=f32(f"{q}output.LayerNorm.bias"),
                )
            )

    def _encode_ids(self, ids: Sequence[int]) -> Vector:
        n = len(ids)
        x = np.asarray(self.word[np.asarray(ids)], dtype=np.float32) + self.pos[:n] + self.type0
        x = _layer_norm(x, *self.emb_ln, self.eps)
        h, dh = self.heads, self.hidden // self.heads
        scale = np.float32(1.0 / np.sqrt(dh))
        for ly in self.layers:
            qkv = x @ ly.qkv_w.T + ly.qkv_b  # (n, 3h)
            q, k, v = (m.reshape(n, h, dh).transpose(1, 0, 2) for m in np.split(qkv, 3, axis=-1))
            scores = (q @ k.transpose(0, 2, 1)) * scale  # (h, n, n)
            scores -= scores.max(-1, keepdims=True)
            w = np.exp(scores)
            w /= w.sum(-1, keepdims=True)
            ctx = (w @ v).transpose(1, 0, 2).reshape(n, self.hidden)
            x = _layer_norm(ctx @ ly.out_w.T + ly.out_b + x, ly.ln1_w, ly.ln1_b, self.eps)
            up = _gelu(x @ ly.up_w.T + ly.up_b)
            x = _layer_norm(up @ ly.down_w.T + ly.down_b + x, ly.ln2_w, ly.ln2_b, self.eps)
        pooled = x.mean(0)
        return (pooled / np.linalg.norm(pooled)).astype(np.float32)

    def embed(self, texts: Sequence[str], *, kind: str) -> list[Vector]:
        """kind: "query" (search text) or "passage" (stored chunk)."""
        if kind not in ("query", "passage"):
            raise ValueError(f"kind must be query or passage, not {kind!r}")
        return [self._encode_ids(self.ids(t, kind=kind)) for t in texts]

    def ids(self, text: str, *, kind: str) -> list[int]:
        """XLM-R ids from the SentencePiece model, as `XLMRobertaTokenizer` builds them: fairseq
        order (<s>=0, <pad>=1, </s>=2, <unk>=3), so a SentencePiece id shifts by one and its
        <unk> (0) becomes 3; <s> ... </s> around at most 510 pieces. Whitespace is collapsed
        first (runs of blanks carry no meaning and a trailing one would add a lone "▁").

        Not the HF `tokenizers` library: parsing this 250k-entry tokenizer.json costs ~280 MB,
        more than the api and mcp pods have; SentencePiece holds the same vocabulary in ~20 MB.
        Ids checked identical to the HF fast tokenizer (accents, CJK, emoji, ligatures, 512 cut).
        """
        pieces = self.sp.encode(f"{kind}: {' '.join(text.split())}")
        body = [p + 1 if p else 3 for p in pieces[: MAX_TOKENS - 2]]
        return [0, *body, 2]

    def token_count(self, text: str) -> int:
        return len(self.ids(text, kind="passage"))


@lru_cache(maxsize=1)
def default_embedder() -> Embedder:
    """One per process (weights are memory-mapped and shared read-only)."""
    return Embedder()
