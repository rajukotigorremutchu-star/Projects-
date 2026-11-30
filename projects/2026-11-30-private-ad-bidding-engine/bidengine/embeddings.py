"""Text embedders.

- HashingEmbedder: deterministic, offline, no model download. Signed feature hashing of
  word unigrams, bigrams and character trigrams, sublinear TF, L2-normalised. It captures
  lexical overlap, not meaning (it does not know "sneakers" ~ "trainers").
- HttpEmbedder: any OpenAI-compatible /v1/embeddings endpoint (OpenAI, vLLM, Ollama,
  LM Studio, TEI ...). This is the "LLM embeddings" path.

The ad index and the context embeddings must come from the same embedder; vectors from
different models are not comparable, so the backend is chosen once at start-up.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import urllib.request
import zlib
from typing import Protocol, Sequence

import numpy as np

_TOKEN = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    "a an and are as at be by for from has have how i in is it its of on or our that the this "
    "to was we what when where which who why will with you your new best top more".split()
)


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: Sequence[str]) -> np.ndarray: ...


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


class HashingEmbedder:
    def __init__(self, dim: int = 384, char_ngrams: bool = True):
        if dim < 16:
            raise ValueError("dim must be >= 16")
        self.dim = dim
        self.char_ngrams = char_ngrams
        self.name = f"hashing-{dim}{'-c3' if char_ngrams else ''}"

    def _features(self, text: str) -> dict[str, float]:
        toks = tokens(text)
        feats: dict[str, float] = {}
        for t in toks:
            feats["w:" + t] = feats.get("w:" + t, 0.0) + 1.0
            if self.char_ngrams and len(t) > 3:
                padded = f"<{t}>"
                for i in range(len(padded) - 2):
                    g = "c:" + padded[i:i + 3]
                    feats[g] = feats.get(g, 0.0) + 0.25
        for a, b in zip(toks, toks[1:]):
            k = f"b:{a}_{b}"
            feats[k] = feats.get(k, 0.0) + 0.5
        return feats

    def embed_one(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for f, w in self._features(text).items():
            h = zlib.crc32(f.encode())
            sign = 1.0 if (h >> 31) & 1 else -1.0
            v[h % self.dim] += sign * (1.0 + math.log(w)) if w >= 1 else sign * w
        n = float(np.linalg.norm(v))
        return v / n if n > 0 else v

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.stack([self.embed_one(t) for t in texts])


class HttpEmbedder:
    """OpenAI-compatible embeddings client (POST {base_url}/embeddings)."""

    def __init__(self, base_url: str, model: str, api_key: str | None = None,
                 timeout: float = 5.0, batch_size: int = 64):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.batch_size = batch_size
        self.name = f"http:{model}"
        self.dim = 0  # learned from the first response

    def _post(self, inputs: list[str]) -> list[list[float]]:
        body = json.dumps({"model": self.model, "input": inputs}).encode()
        req = urllib.request.Request(self.base_url + "/embeddings", data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        if self.api_key:
            req.add_header("Authorization", f"Bearer {self.api_key}")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            payload = json.loads(resp.read())
        data = sorted(payload["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            out.extend(self._post(list(texts[i:i + self.batch_size])))
        arr = np.asarray(out, dtype=np.float32)
        if arr.size == 0:
            return np.zeros((0, self.dim or 1), dtype=np.float32)
        self.dim = arr.shape[1]
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms


def make_embedder(backend: str = "hashing", **kw) -> Embedder:
    if backend == "hashing":
        return HashingEmbedder(dim=int(kw.get("dim", 384)))
    if backend == "http":
        if not kw.get("base_url") or not kw.get("model"):
            raise ValueError("http embedder needs base_url and model")
        return HttpEmbedder(kw["base_url"], kw["model"], kw.get("api_key"),
                            timeout=float(kw.get("timeout", 5.0)))
    raise ValueError(f"unknown embedder backend: {backend!r}")


def context_key(embedder_name: str, page_url: str, page_text: str) -> str:
    """Cache key for a (sanitised) page context. Built only from scrubbed fields."""
    h = hashlib.blake2b(digest_size=16)
    h.update(embedder_name.encode())
    h.update(b"\x00")
    h.update(page_url.encode())
    h.update(b"\x00")
    h.update(" ".join(page_text.lower().split()).encode())
    return h.hexdigest()
