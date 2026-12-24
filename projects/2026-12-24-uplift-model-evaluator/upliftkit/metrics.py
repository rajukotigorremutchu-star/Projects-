"""Evaluate uplift scores on a held-out randomized log.

There is no ground truth per unit (nobody is both treated and not), so
uplift is judged on groups: rank units by predicted uplift, then compare
treated and control conversions among the top-ranked fraction.

Curves are evaluated after each *group of tied scores*, so a model that
gives everyone the same score gets the random line, not an order-dependent
accident.

* Qini curve:   Q(k) = Yt(k) - Yc(k) * Nt(k) / Nc(k)   (0 while Nc(k) = 0)
* Uplift curve: U(k) = (Yt(k)/Nt(k) - Yc(k)/Nc(k)) * k  (0 while an arm is empty)

Here k is the number of units targeted, Yt/Yc treated/control conversions
and Nt/Nc treated/control counts among them. Both are incremental
conversions if the top k were treated. Areas use the trapezoid rule on
the fraction-targeted axis, so they are in "incremental conversions".
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Curve:
    fractions: list[float]
    values: list[float]

    def area(self) -> float:
        a = 0.0
        for i in range(1, len(self.fractions)):
            dx = self.fractions[i] - self.fractions[i - 1]
            a += dx * (self.values[i] + self.values[i - 1]) / 2
        return a

    def value_at(self, fraction: float) -> float:
        """Linear interpolation between evaluated points."""
        if not 0.0 <= fraction <= 1.0:
            raise ValueError("fraction must be in [0, 1]")
        for i in range(1, len(self.fractions)):
            f0, f1 = self.fractions[i - 1], self.fractions[i]
            if fraction <= f1:
                if f1 == f0:
                    return self.values[i]
                w = (fraction - f0) / (f1 - f0)
                return self.values[i - 1] + w * (self.values[i] - self.values[i - 1])
        return self.values[-1]


def _check(scores, t, y):
    if not (len(scores) == len(t) == len(y)) or not scores:
        raise ValueError("scores, t and y must be non-empty and the same length")


def _cumulative(scores, t, y):
    """Yield (k, Nt, Nc, Yt, Yc) after each tie group, best scores first."""
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    nt = nc = yt = yc = 0
    out = [(0, 0, 0, 0, 0)]
    for pos, i in enumerate(order):
        if t[i]:
            nt += 1
            yt += y[i]
        else:
            nc += 1
            yc += y[i]
        last = pos == len(order) - 1
        if last or scores[order[pos + 1]] != scores[i]:
            out.append((pos + 1, nt, nc, yt, yc))
    return out


def qini_curve(scores, t, y) -> Curve:
    _check(scores, t, y)
    n = len(scores)
    fr, vals = [], []
    for k, nt, nc, yt, yc in _cumulative(scores, t, y):
        fr.append(k / n)
        vals.append(yt - yc * nt / nc if nc else 0.0)
    return Curve(fr, vals)


def uplift_curve(scores, t, y) -> Curve:
    _check(scores, t, y)
    n = len(scores)
    fr, vals = [], []
    for k, nt, nc, yt, yc in _cumulative(scores, t, y):
        fr.append(k / n)
        vals.append((yt / nt - yc / nc) * k if nt and nc else 0.0)
    return Curve(fr, vals)


def _random_area(curve: Curve) -> float:
    # Straight line from (0, 0) to (1, Q(N)).
    return curve.values[-1] / 2


def perfect_scores(t, y) -> list[float]:
    """Oracle ranking for the observed outcomes: treated converters first,
    control converters last (they would have converted anyway, or treatment
    hurt them), everyone else in between."""
    return [2.0 if (ti and yi) else 0.0 if (not ti and yi) else 1.0 for ti, yi in zip(t, y)]


def qini_coefficient(scores, t, y) -> float:
    """Area between the Qini curve and the random line."""
    curve = qini_curve(scores, t, y)
    return curve.area() - _random_area(curve)


def normalized_qini(scores, t, y) -> float:
    """Qini coefficient divided by the perfect ranking's; 1.0 is the oracle,
    0.0 is random, negative is worse than random."""
    best = qini_coefficient(perfect_scores(t, y), t, y)
    if best <= 0:
        return 0.0
    return qini_coefficient(scores, t, y) / best


def auuc(scores, t, y) -> float:
    """Area under the uplift curve."""
    return uplift_curve(scores, t, y).area()


@dataclass
class Bin:
    index: int
    n: int
    treated: int
    control: int
    rate_treated: float | None
    rate_control: float | None
    observed_uplift: float | None
    mean_predicted: float


def uplift_by_bin(scores, t, y, bins: int = 10) -> list[Bin]:
    """Split units into ``bins`` equal-size groups by predicted uplift (bin 1
    is the highest) and report observed uplift in each. A well-ordered model
    shows observed uplift falling from bin 1 to the last bin. Rates are None
    when a bin has no treated or no control units."""
    _check(scores, t, y)
    if bins < 1:
        raise ValueError("bins must be >= 1")
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    n = len(order)
    out = []
    for b in range(bins):
        idx = order[b * n // bins:(b + 1) * n // bins]
        if not idx:
            continue
        tr = [i for i in idx if t[i]]
        co = [i for i in idx if not t[i]]
        rt = sum(y[i] for i in tr) / len(tr) if tr else None
        rc = sum(y[i] for i in co) / len(co) if co else None
        out.append(Bin(
            index=b + 1,
            n=len(idx),
            treated=len(tr),
            control=len(co),
            rate_treated=rt,
            rate_control=rc,
            observed_uplift=rt - rc if rt is not None and rc is not None else None,
            mean_predicted=sum(scores[i] for i in idx) / len(idx),
        ))
    return out


def policy_gain(scores, t, y, fraction: float) -> dict:
    """Estimated incremental conversions from treating only the top
    ``fraction`` versus treating everyone and versus treating nobody."""
    curve = uplift_curve(scores, t, y)
    top = curve.value_at(fraction)
    everyone = curve.values[-1]
    return {
        "fraction": fraction,
        "incremental_top": top,
        "incremental_all": everyone,
        "share_of_all_gain": top / everyone if everyone else None,
    }


def evaluate(scores, t, y, bins: int = 10, fractions=(0.1, 0.2, 0.3, 0.5)) -> dict:
    return {
        "qini_coefficient": qini_coefficient(scores, t, y),
        "normalized_qini": normalized_qini(scores, t, y),
        "auuc": auuc(scores, t, y),
        "policy": [policy_gain(scores, t, y, f) for f in fractions],
        "bins": [b.__dict__ for b in uplift_by_bin(scores, t, y, bins)],
    }
