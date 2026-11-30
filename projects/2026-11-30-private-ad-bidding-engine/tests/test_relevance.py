import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from bidengine.auction import CampaignStats, ctr_estimate, run_auction
from bidengine.embeddings import HashingEmbedder, HttpEmbedder, context_key, make_embedder
from bidengine.index import AdIndex, Candidate
from conftest import make_ad

EMB = HashingEmbedder(dim=256)


def test_hashing_embedder_is_deterministic_and_normalised():
    a = EMB.embed(["Running shoes for a marathon", "running shoes for a MARATHON!"])
    assert np.allclose(a[0], a[1])
    assert abs(np.linalg.norm(a[0]) - 1) < 1e-5
    assert np.allclose(EMB.embed_one("x y z"), HashingEmbedder(dim=256).embed_one("x y z"))
    assert not EMB.embed_one("the and of").any()  # stopwords only -> zero vector


def test_related_text_scores_higher_than_unrelated():
    q = EMB.embed_one("marathon training and running shoes")
    near = EMB.embed_one("cushioned running shoes for your next marathon")
    far = EMB.embed_one("low mortgage interest rates for savers")
    assert q @ near > 0.3 > q @ far


def test_context_key_depends_on_embedder_and_content():
    k = context_key("hashing-256", "a.com/x", "Hello  World")
    assert k == context_key("hashing-256", "a.com/x", "hello world")
    assert k != context_key("http:model", "a.com/x", "hello world")
    assert k != context_key("hashing-256", "a.com/y", "hello world")


def test_http_embedder_against_fake_openai_compatible_server():
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen["auth"] = self.headers.get("Authorization")
            seen["model"] = body["model"]
            data = [{"index": i, "embedding": [float(len(t)), 1.0, 0.0]} for i, t in enumerate(body["input"])]
            data.reverse()  # server may return out of order
            out = json.dumps({"data": data}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        e = HttpEmbedder(f"http://127.0.0.1:{srv.server_port}/v1", "emb-small", api_key="sk-test", batch_size=2)
        v = e.embed(["a", "abc", "abcdefg"])
        assert v.shape == (3, 3) and e.dim == 3
        assert np.allclose(np.linalg.norm(v, axis=1), 1)
        assert v[2][0] > v[0][0]  # order preserved despite reversed response
        assert seen == {"auth": "Bearer sk-test", "model": "emb-small"}
    finally:
        srv.shutdown()


def test_make_embedder_validates():
    assert make_embedder("hashing", dim="64").dim == 64
    with pytest.raises(ValueError):
        make_embedder("http")
    with pytest.raises(ValueError):
        make_embedder("word2vec")


def test_index_applies_targeting_and_exclusions(small_catalog):
    idx = AdIndex(small_catalog, EMB)
    q = EMB.embed_one("savings mortgage interest")
    assert "a4" not in [c.ad.ad_id for c in idx.search(q, 5, "US", "mobile")]
    assert idx.search(q, 1, "GB", "mobile")[0].ad.ad_id == "a4"
    g = EMB.embed_one("console gameplay")
    assert "a5" not in [c.ad.ad_id for c in idx.search(g, 5, "US", "mobile")]
    assert idx.search(g, 1, "US", "desktop")[0].ad.ad_id == "a5"
    r = EMB.embed_one("running shoes marathon")
    assert idx.search(r, 1, "US", "mobile")[0].ad.ad_id == "a1"
    assert idx.search(r, 1, "US", "mobile", exclude_campaigns=frozenset({"c-run"}))[0].ad.ad_id == "a2"
    assert idx.search(r, 5, "US", "mobile", min_relevance=0.99) == []


def _cand(ad_id, camp, bid, rel, **kw):
    return Candidate(0, make_ad(ad_id, camp, "t", bid=bid, **kw), rel)


def test_second_price_with_quality():
    cands = [_cand("a", "A", 4.0, 0.5), _cand("b", "B", 3.0, 0.5)]
    res = run_auction(cands, floor_cpm=0.5, stats={})
    assert res.winner.candidate.ad.ad_id == "a"
    # runner-up score 3.0*0.5 = 1.5; winner quality 0.5 -> pays 3.00 + 0.01
    assert res.price_cpm == pytest.approx(3.01)


def test_relevance_can_beat_a_higher_bid():
    res = run_auction([_cand("a", "A", 4.0, 0.2), _cand("b", "B", 2.0, 0.6)], 0.1, {})
    assert res.winner.candidate.ad.ad_id == "b"
    assert res.price_cpm == pytest.approx(4.0 * 0.2 / 0.6 + 0.01, abs=1e-3)
    assert res.price_cpm <= 2.0


def test_single_bidder_pays_floor_and_floor_filters():
    assert run_auction([_cand("a", "A", 4.0, 0.5)], 1.25, {}).price_cpm == 1.25
    res = run_auction([_cand("a", "A", 1.0, 0.5)], 1.25, {})
    assert res.winner is None and res.reason == "below_floor"
    assert run_auction([], 0, {}).reason == "no_relevant_ads"


def test_campaign_cannot_set_its_own_price():
    cands = [_cand("a1", "A", 5.0, 0.6), _cand("a2", "A", 4.9, 0.59), _cand("b", "B", 1.0, 0.5)]
    res = run_auction(cands, 0.1, {})
    assert res.winner.candidate.ad.ad_id == "a1"
    assert res.price_cpm == pytest.approx(1.0 * 0.5 / 0.6 + 0.01, abs=1e-3)
    assert len(res.ranked) == 2


def test_frequency_cap_and_ctr_prior():
    cands = [_cand("a", "A", 4.0, 0.5, freq_cap=2), _cand("b", "B", 3.0, 0.5)]
    assert run_auction(cands, 0.1, {}, {"A": 2}).winner.candidate.ad.ad_id == "b"
    assert run_auction(cands[:1], 0.1, {}, {"A": 2}).reason == "frequency_capped"
    assert ctr_estimate(None) == 0.01
    assert ctr_estimate(CampaignStats(0, 0)) == pytest.approx(0.01)
    assert ctr_estimate(CampaignStats(100_000, 5_000)) == pytest.approx(0.05, abs=1e-3)
    assert ctr_estimate(CampaignStats(10, 50)) <= 1.0  # clicks clipped to impressions
    # A campaign with proven CTR outranks a higher bidder at the prior.
    res = run_auction([_cand("a", "A", 4.0, 0.5), _cand("b", "B", 3.0, 0.5)], 0.1,
                      {"B": CampaignStats(50_000, 1_000)})
    assert res.winner.candidate.ad.ad_id == "b"
