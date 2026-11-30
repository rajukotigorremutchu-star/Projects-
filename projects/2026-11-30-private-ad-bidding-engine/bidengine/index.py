"""In-memory vector index over the ad catalog with targeting masks.

Exact search: one (n_ads x dim) float32 matrix-vector product per request, then
argpartition for the top-k. For a few thousand to ~100k ads this is fast enough on a
CPU and avoids approximate-search recall loss; beyond that, swap in an ANN index
behind the same `search` signature.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .catalog import Ad
from .embeddings import Embedder


@dataclass(frozen=True)
class Candidate:
    row: int
    ad: Ad
    relevance: float


class AdIndex:
    def __init__(self, ads: list[Ad], embedder: Embedder):
        if not ads:
            raise ValueError("catalog is empty")
        self.ads = ads
        self.embedder = embedder
        self.matrix = np.ascontiguousarray(embedder.embed([a.embed_text for a in ads]), dtype=np.float32)
        n = len(ads)
        self._all = np.ones(n, dtype=bool)
        # Targeting masks: an ad with no country list is eligible everywhere.
        untargeted = np.array([not a.countries for a in ads])
        countries = {c for a in ads for c in a.countries}
        self._country = {c: untargeted | np.array([c in a.countries for a in ads]) for c in countries}
        self._country_default = untargeted
        any_device = np.array([not a.device_types for a in ads])
        devices = {d for a in ads for d in a.device_types}
        self._device = {d: any_device | np.array([d in a.device_types for a in ads]) for d in devices}
        self._device_default = any_device
        self._mask_cache: dict[tuple[str, str], np.ndarray] = {}

    def __len__(self) -> int:
        return len(self.ads)

    def eligible(self, country: str, device_type: str) -> np.ndarray:
        key = (country, device_type)
        m = self._mask_cache.get(key)
        if m is None:
            m = self._country.get(country, self._country_default) & self._device.get(device_type, self._device_default)
            self._mask_cache[key] = m
        return m

    def search(self, vec: np.ndarray, k: int, country: str, device_type: str,
               min_relevance: float = 0.0, exclude_campaigns: frozenset[str] = frozenset()) -> list[Candidate]:
        scores = self.matrix @ vec
        mask = self.eligible(country, device_type)
        scores = np.where(mask, scores, -np.inf)
        k_eff = min(k + len(exclude_campaigns) * 4, len(self.ads))
        top = np.argpartition(-scores, k_eff - 1)[:k_eff]
        top = top[np.argsort(-scores[top])]
        out: list[Candidate] = []
        for r in top:
            s = float(scores[r])
            if s < min_relevance or not np.isfinite(s):
                break
            ad = self.ads[r]
            if ad.campaign_id in exclude_campaigns:
                continue
            out.append(Candidate(int(r), ad, s))
            if len(out) >= k:
                break
        return out
