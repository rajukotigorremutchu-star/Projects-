"""Ad catalog model, loading, and a deterministic synthetic catalog/traffic generator."""
from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

# Each category has its own vocabulary; ads and page contexts are generated from it.
CATEGORIES: dict[str, list[str]] = {
    "running": "running shoes marathon trail jogging sneakers cushioning pace training race 10k "
               "half-marathon stride insoles runners".split(),
    "travel": "flights hotel vacation beach resort itinerary passport luggage airline booking "
              "weekend getaway island tour".split(),
    "personal_finance": "savings budget mortgage loan interest credit retirement investing index "
                        "fund tax refund rates".split(),
    "cooking": "recipe kitchen pasta baking oven skillet ingredients dinner sauce chef knife "
               "sourdough meal".split(),
    "gaming": "console gameplay multiplayer controller rpg shooter esports graphics fps "
              "headset speedrun patch".split(),
    "home_garden": "garden lawn soil seeds compost backyard patio furniture plants mower "
                   "raised-bed watering".split(),
    "pets": "dog puppy cat kitten veterinarian leash kibble litter grooming adoption "
            "chew toys".split(),
    "automotive": "car suv engine tires electric ev charging sedan dealership mileage hybrid "
                  "brakes".split(),
    "fitness": "gym workout strength dumbbells protein yoga mat cardio squat kettlebell "
               "membership hiit".split(),
    "tech": "laptop smartphone processor battery screen keyboard wireless earbuds tablet "
            "charger ssd monitor".split(),
    "beauty": "skincare moisturizer serum sunscreen makeup lipstick cleanser hair shampoo "
              "fragrance vitamin-c".split(),
    "education": "course online degree certificate tutoring exam study university lessons "
                 "scholarship curriculum".split(),
}
FILLER = ("article guide review today update story read tips ideas latest week people "
          "local community photos video comments share").split()
BRANDS = ["Northwind", "Contoso", "Fabrikam", "Tailspin", "Lumen", "Aster", "Kestrel",
          "Bramble", "Orbit", "Juniper", "Halcyon", "Quarry"]
COUNTRIES = ["US", "GB", "DE", "FR", "IN", "CA", "AU", "BR"]
DEVICES = ["mobile", "desktop", "tablet"]


@dataclass
class Ad:
    ad_id: str
    campaign_id: str
    advertiser: str
    category: str
    title: str
    text: str
    bid_cpm: float
    daily_budget: float
    countries: list[str] = field(default_factory=list)      # empty = all countries
    device_types: list[str] = field(default_factory=list)   # empty = all devices
    freq_cap: int = 0                                       # impressions per user-key per epoch; 0 = none

    @property
    def embed_text(self) -> str:
        return f"{self.title}. {self.text}"

    def validate(self) -> None:
        if not self.ad_id or not self.campaign_id:
            raise ValueError("ad_id and campaign_id are required")
        if self.bid_cpm <= 0 or self.daily_budget <= 0:
            raise ValueError(f"{self.ad_id}: bid_cpm and daily_budget must be positive")
        if self.freq_cap < 0:
            raise ValueError(f"{self.ad_id}: freq_cap must be >= 0")


def load_catalog(path: str | Path) -> list[Ad]:
    ads = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                ad = Ad(**json.loads(line))
            except (TypeError, json.JSONDecodeError) as e:
                raise ValueError(f"{path}:{n}: {e}") from None
            ad.validate()
            ads.append(ad)
    ids = [a.ad_id for a in ads]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: duplicate ad_id")
    return ads


def save_catalog(ads: list[Ad], path: str | Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for ad in ads:
            f.write(json.dumps(asdict(ad)) + "\n")


def generate_catalog(n_ads: int = 2000, seed: int = 7, ads_per_campaign: int = 4) -> list[Ad]:
    rng = random.Random(seed)
    cats = list(CATEGORIES)
    ads: list[Ad] = []
    for i in range(n_ads):
        camp = i // ads_per_campaign
        cat = cats[camp % len(cats)]
        rng_c = random.Random(seed * 1_000_003 + camp)  # campaign-level attributes
        vocab = CATEGORIES[cat]
        words = rng.sample(vocab, k=min(5, len(vocab)))
        brand = BRANDS[camp % len(BRANDS)]
        countries = sorted(rng_c.sample(COUNTRIES, k=rng_c.choice([2, 3, 4]))) if rng_c.random() < 0.4 else []
        devices = [rng_c.choice(DEVICES)] if rng_c.random() < 0.2 else []
        ads.append(Ad(
            ad_id=f"ad-{i:06d}",
            campaign_id=f"cmp-{camp:05d}",
            advertiser=brand,
            category=cat,
            title=f"{brand} {words[0]} {words[1]}",
            text=f"{brand} {' '.join(words)} - {cat.replace('_', ' ')} deals",
            bid_cpm=round(rng_c.uniform(0.5, 8.0) * rng.uniform(0.9, 1.1), 2),
            daily_budget=round(rng_c.uniform(50, 500), 2),
            countries=countries,
            device_types=devices,
            freq_cap=rng_c.choice([0, 0, 3, 5, 10]),
        ))
    return ads


def generate_context(rng: random.Random, category: str | None = None) -> tuple[str, dict]:
    """A synthetic page: (true category, page dict). Mostly category words plus filler."""
    category = category or rng.choice(list(CATEGORIES))
    vocab = CATEGORIES[category]
    words = rng.sample(vocab, k=4) + rng.sample(FILLER, k=4)
    rng.shuffle(words)
    slug = "-".join(words[:3])
    return category, {
        "url": f"https://news.example.com/{category.replace('_', '-')}/{slug}?utm_source=x&uid={rng.randrange(10**9)}",
        "title": " ".join(words[:4]).capitalize(),
        "text": " ".join(words),
    }


def generate_bid_request(rng: random.Random, i: int, n_users: int = 50_000,
                         n_contexts: int = 5_000, with_pii: bool = True) -> tuple[str, dict]:
    """Synthetic OpenRTB-like request. Contexts repeat (as real page views do), users repeat."""
    ctx_rng = random.Random(rng.randrange(n_contexts))
    category, page = generate_context(ctx_rng)
    uid = rng.randrange(n_users)
    req = {
        "request_id": f"req-{i}",
        "slot_id": rng.choice(["top", "sidebar", "inline"]),
        "floor_cpm": round(rng.uniform(0.1, 1.5), 2),
        "page": page,
        "geo": {"country": rng.choice(COUNTRIES)},
        "device": {"type": rng.choice(DEVICES)},
        "user": {"id": f"user-{uid}", "consent": rng.random() < 0.7, "age": rng.randint(16, 70)},
    }
    if with_pii:  # what a careless upstream might send; the engine must drop all of it
        req["user"]["email"] = f"user{uid}@mail.example"
        req["ip"] = f"203.0.113.{uid % 255}"
        req["device"]["ua"] = "Mozilla/5.0"
        req["geo"]["lat"], req["geo"]["lon"] = 40.7128, -74.006
    return category, req
