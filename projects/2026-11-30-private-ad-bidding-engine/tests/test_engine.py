import json

import pytest
from fastapi.testclient import TestClient

from bidengine.api import create_app
from bidengine.engine import BidEngine, EngineConfig
from bidengine.events import MemorySink, PrivacyViolation, check_event, make_event
from bidengine.store import InMemoryStore
from conftest import bid_request, make_ad, run

SECRET = b"test-secret-0123456789abcdef0123"
PII = ("198.51.100.23", "jane.doe@example.com", "leak@example.com", "u-1", "415 555", "Mozilla", "51.5")


def engine(ads, **cfg):
    return BidEngine(ads, InMemoryStore(), MemorySink(), SECRET, config=EngineConfig(**cfg))


def test_bid_fills_with_the_relevant_ad_and_publishes_no_pii(small_catalog):
    e = engine(small_catalog)
    resp = run(e.bid(bid_request()))
    assert resp["fill"] and resp["ad"]["ad_id"] == "a1"
    assert 0 < resp["price_cpm"] <= 3.0
    assert len(e.sink.events) == 1
    ev = e.sink.events[0]
    assert ev["type"] == "win" and ev["campaign_id"] == "c-run" and len(ev["user_key"]) == 32
    blob = json.dumps(e.sink.events) + json.dumps(resp)
    for leaked in PII:
        assert leaked not in blob


def test_unrelated_page_gets_no_fill(small_catalog):
    resp = run(engine(small_catalog).bid(bid_request(text="quantum chromodynamics lecture notes")))
    assert resp == {"request_id": "req-1", "fill": False, "reason": "no_relevant_ads"}


def test_invalid_request_is_reported(small_catalog):
    e = engine(small_catalog)
    assert "error" in run(e.bid({"request_id": "x"}))
    assert e.counters["invalid"] == 1


def test_context_embedding_is_computed_once_per_page(small_catalog):
    e = engine(small_catalog)

    async def go():
        for i in range(5):
            r = bid_request(i=i)
            r["page"]["url"] = "https://blog.example.com/run?session=" + str(i)  # query is dropped
            await e.bid(r)
        await e.drain()
    run(go())
    assert e.counters["embed_calls"] == 1
    assert e.lru.hits == 4 and len(e.store.vectors) == 1


def test_frequency_cap_is_per_pseudonymous_user(small_catalog):
    small_catalog[0].freq_cap = 2
    e = engine(small_catalog)

    async def go(user, consent=True, n=3):
        out = []
        for i in range(n):
            out.append((await e.bid(bid_request(i=i, user=user, consent=consent)))["ad"]["campaign_id"])
            await e.drain()
        return out
    assert run(go("alice")) == ["c-run", "c-run", "c-run2"]
    assert run(go("bob")) == ["c-run", "c-run", "c-run2"]
    # Without consent there is no user key, so no cross-request capping is possible.
    assert run(go("carol", consent=False)) == ["c-run", "c-run", "c-run"]


def test_budget_exhaustion_stops_a_campaign(small_catalog):
    small_catalog[0].daily_budget = 0.005  # ~2 wins at ~2-3 CPM
    e = engine(small_catalog)

    async def go():
        camps = []
        for i in range(6):
            camps.append((await e.bid(bid_request(i=i, user=f"u{i}")))["ad"]["campaign_id"])
        await e.drain()
        return camps
    camps = run(go())
    assert camps[0] == "c-run" and camps[-1] == "c-run2"
    assert e.spend["c-run"] >= 0.005 and "c-run" in e.exhausted
    assert sum(e.store.spend[next(iter(e.store.spend))].values()) == pytest.approx(sum(e.spend.values()))


def test_refresh_pulls_flink_stats_into_ctr(small_catalog):
    e = engine(small_catalog)

    async def go():
        await e.store.add_campaign_stats([{"campaign_id": "c-run2", "impressions": 40_000, "clicks": 2_000}])
        await e.refresh()
        return await e.bid(bid_request())
    resp = run(go())
    assert resp["ad"]["campaign_id"] == "c-run2"  # proven 5% CTR beats the higher bid at prior CTR
    assert resp["pctr"] == pytest.approx(0.0498, abs=1e-3)


def test_tracking_tokens_are_signed(small_catalog):
    e = engine(small_catalog)
    tok = run(e.bid(bid_request()))["token"]
    assert e.track("impression", tok) and e.track("click", tok)
    assert [ev["type"] for ev in e.sink.events] == ["win", "impression", "click"]
    body, mac = tok.split(".")
    assert not e.track("click", body[:-2] + "AA." + mac)
    assert not e.track("click", "garbage")
    assert not e.track("win", tok)
    other = BidEngine(small_catalog, InMemoryStore(), MemorySink(), b"another-secret-0123456789abcdef")
    assert not other.track("click", tok)


def test_event_allow_list():
    ev = make_event("win", request_id="r", campaign_id="c", ad_id="a", user_key=None, segment="US|mobile|unknown")
    check_event(ev)
    with pytest.raises(PrivacyViolation):
        check_event({**ev, "ip": "1.2.3.4"})
    with pytest.raises(PrivacyViolation):
        check_event({**ev, "user_key": "user-42"})
    with pytest.raises(PrivacyViolation):
        check_event({**ev, "type": "bid"})


def test_http_api(small_catalog):
    e = engine(small_catalog)
    with TestClient(create_app(e)) as c:
        r = c.post("/bid", content=json.dumps(bid_request()))
        assert r.status_code == 200 and r.json()["fill"]
        assert c.post("/events/impression", json={"token": r.json()["token"]}).status_code == 202
        assert c.post("/events/click", json={"token": "nope"}).status_code == 400
        assert c.post("/bid", content=b"{not json").status_code == 400
        assert c.post("/bid", json={"page": {}}).status_code == 400
        m = c.get("/metrics").json()
        assert m["counters"]["fills"] == 1 and m["latency"]["count"] == 1
        assert c.get("/healthz").json() == {"ok": True}


def test_synthetic_catalog_engine_smoke():
    import random

    from bidengine.catalog import generate_bid_request, generate_catalog
    e = BidEngine(generate_catalog(300), InMemoryStore(), MemorySink(), SECRET)
    rng = random.Random(0)

    async def go():
        hits = n = 0
        for i in range(200):
            cat, req = generate_bid_request(rng, i)
            resp = await e.bid(req)
            if resp.get("fill"):
                n += 1
                hits += e.index.ads[[a.ad_id for a in e.index.ads].index(resp["ad"]["ad_id"])].category == cat
        await e.drain()
        return hits, n
    hits, n = run(go())
    assert n > 150 and hits / n > 0.9
    blob = json.dumps(e.sink.events)
    assert "@" not in blob and "203.0.113" not in blob
