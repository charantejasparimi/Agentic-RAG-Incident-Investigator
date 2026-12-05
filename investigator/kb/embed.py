"""Embedders. Both produce 384-d unit vectors so the database schema never changes."""
from __future__ import annotations

import hashlib
import re

import numpy as np

DIM = 384
_TOKEN = re.compile(r"[a-z0-9_.:-]+")


class HashEmbedder:
    """Feature hashing of words, word bigrams and character 3-grams. No download, deterministic."""

    name = "hash-v1"
    dim = DIM

    def _feats(self, text: str) -> list[str]:
        toks = _TOKEN.findall(text.lower())
        feats = [f"w:{t}" for t in toks]
        feats += [f"b:{a} {b}" for a, b in zip(toks, toks[1:])]
        for t in toks:
            padded = f"#{t}#"
            feats += [f"c:{padded[i:i+3]}" for i in range(len(padded) - 2)]
        return feats

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for i, text in enumerate(texts):
            for f in self._feats(text):
                h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
                w = 1.0 if f.startswith("w:") else 0.6 if f.startswith("b:") else 0.25
                out[i, h % DIM] += w if (h >> 32) & 1 else -w
            n = np.linalg.norm(out[i])
            if n:
                out[i] /= n
        return out


class FastEmbedder:
    """BAAI/bge-small-en-v1.5 via fastembed (ONNX, no torch). Downloads ~70 MB on first use."""

    name = "fastembed:BAAI/bge-small-en-v1.5"
    dim = DIM

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self.model = TextEmbedding("BAAI/bge-small-en-v1.5")

    def embed(self, texts: list[str]) -> np.ndarray:
        arr = np.array(list(self.model.embed(texts)), dtype=np.float32)
        arr /= np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9
        return arr


def build_embedder(name: str):
    return FastEmbedder() if name == "fastembed" else HashEmbedder()
