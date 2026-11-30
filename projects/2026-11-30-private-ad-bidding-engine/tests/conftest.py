import asyncio
import socket

import pytest

from bidengine.catalog import Ad


def docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pytest_collection_modifyitems(config, items):
    if docker_available():
        return
    skip = pytest.mark.skip(reason="Docker daemon not available")
    for item in items:
        if "docker" in item.keywords or "e2e" in item.keywords:
            item.add_marker(skip)


def run(coro):
    return asyncio.run(coro)


def make_ad(ad_id, campaign_id, text, bid=2.0, budget=100.0, category="x", **kw) -> Ad:
    return Ad(ad_id=ad_id, campaign_id=campaign_id, advertiser="Acme", category=category,
              title=text, text=text, bid_cpm=bid, daily_budget=budget, **kw)


@pytest.fixture
def small_catalog():
    return [
        make_ad("a1", "c-run", "running shoes marathon cushioning trainers", bid=3.0, category="running"),
        make_ad("a2", "c-run2", "trail running shoes jogging pace", bid=2.0, category="running"),
        make_ad("a3", "c-travel", "cheap flights beach resort vacation", bid=4.0, category="travel"),
        make_ad("a4", "c-bank", "savings account mortgage interest rates", bid=5.0, category="finance",
                countries=["GB"]),
        make_ad("a5", "c-game", "multiplayer console gameplay controller", bid=1.0, category="gaming",
                device_types=["desktop"]),
    ]


def bid_request(i=1, text="marathon running shoes with good cushioning", user="u-1", consent=True,
                country="US", device="mobile", floor=0.1, **extra):
    r = {
        "request_id": f"req-{i}",
        "page": {"url": f"https://blog.example.com/run/{i}?email=leak@example.com", "title": "", "text": text},
        "geo": {"country": country, "lat": 51.5, "lon": -0.12},
        "device": {"type": device, "ua": "Mozilla/5.0"},
        "user": {"id": user, "consent": consent, "age": 31, "email": "jane.doe@example.com",
                 "phone": "+1 415 555 0100"},
        "ip": "198.51.100.23",
        "floor_cpm": floor,
    }
    r.update(extra)
    return r
