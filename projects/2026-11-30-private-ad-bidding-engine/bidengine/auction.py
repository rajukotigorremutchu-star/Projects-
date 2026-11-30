"""Quality-weighted second-price auction.

rank score = bid_cpm * quality,  quality = relevance * (pCTR / prior_CTR)

pCTR comes from the Flink campaign aggregates with a Beta prior, so a new campaign starts
at the prior and moves towards its observed CTR as impressions accumulate. The winner
pays the minimum CPM that would still have beaten the runner-up (plus one increment),
never less than the floor and never more than its own bid. Only the best ad per campaign
enters the auction, so a campaign cannot set its own price.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from .index import Candidate

PRICE_INCREMENT = 0.01


@dataclass(frozen=True)
class CampaignStats:
    impressions: int = 0
    clicks: int = 0


@dataclass(frozen=True)
class Bid:
    candidate: Candidate
    pctr: float
    quality: float
    score: float


@dataclass
class AuctionResult:
    winner: Bid | None
    price_cpm: float = 0.0
    reason: str = "ok"
    ranked: list[Bid] = field(default_factory=list)


def ctr_estimate(stats: CampaignStats | None, prior_ctr: float = 0.01, prior_weight: float = 200.0) -> float:
    if stats is None:
        return prior_ctr
    clicks = min(max(stats.clicks, 0), max(stats.impressions, 0))
    return (clicks + prior_ctr * prior_weight) / (max(stats.impressions, 0) + prior_weight)


def run_auction(
    candidates: list[Candidate],
    floor_cpm: float,
    stats: Mapping[str, CampaignStats],
    freq_counts: Mapping[str, int] | None = None,
    prior_ctr: float = 0.01,
) -> AuctionResult:
    if not candidates:
        return AuctionResult(None, reason="no_relevant_ads")
    freq_counts = freq_counts or {}
    best_per_campaign: dict[str, Bid] = {}
    capped = 0
    for c in candidates:
        ad = c.ad
        if ad.freq_cap and freq_counts.get(ad.campaign_id, 0) >= ad.freq_cap:
            capped += 1
            continue
        if ad.bid_cpm < floor_cpm:
            continue
        pctr = ctr_estimate(stats.get(ad.campaign_id), prior_ctr)
        quality = max(c.relevance, 0.0) * (pctr / prior_ctr)
        bid = Bid(c, pctr, quality, ad.bid_cpm * quality)
        prev = best_per_campaign.get(ad.campaign_id)
        if prev is None or bid.score > prev.score:
            best_per_campaign[ad.campaign_id] = bid
    ranked = sorted(best_per_campaign.values(), key=lambda b: (-b.score, b.candidate.ad.ad_id))
    ranked = [b for b in ranked if b.quality > 0]
    if not ranked:
        return AuctionResult(None, reason="frequency_capped" if capped else "below_floor")
    winner = ranked[0]
    if len(ranked) > 1:
        price = ranked[1].score / winner.quality + PRICE_INCREMENT
    else:
        price = floor_cpm
    price = round(min(max(price, floor_cpm), winner.candidate.ad.bid_cpm), 4)
    return AuctionResult(winner, price, "ok", ranked)
