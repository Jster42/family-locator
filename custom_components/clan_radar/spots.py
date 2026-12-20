"""Which house? The middle of where a parked phone has been, and addresses an admin corrected.

Pure Python: no Home Assistant here.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .stay import KMH_TO_MPH, meters

NEAR_M = 60        # a parked phone's readings land within this of each other
GOOD_ACC_M = 50    # readings less sure than this don't help
STILL_MPH = 3
FIX_M = 25         # a corrected address counts this far from where it was corrected (82 ft)
SAME_M = 8         # correcting it again this close replaces it; the house next door keeps its own
MAX_FIXES = 500


def middle(points: Iterable[dict[str, Any]], last: dict[str, Any], since: int) -> dict[str, float] | None:
    """The middle of the readings since they arrived, surer ones counting more. One reading can be a house or two
    off; the average of many isn't. None when there's only the last one to go by."""
    total = lat = lon = 0.0
    n = 0
    for p in points:
        acc = p.get("acc")
        if p["tst"] < since or acc is None or acc > GOOD_ACC_M or (p.get("vel") or 0) * KMH_TO_MPH >= STILL_MPH:
            continue
        if meters(p["lat"], p["lon"], last["lat"], last["lon"]) > NEAR_M:
            continue
        w = 1 / max(acc, 5) ** 2
        total, lat, lon, n = total + w, lat + w * p["lat"], lon + w * p["lon"], n + 1
    return {"lat": round(lat / total, 6), "lon": round(lon / total, 6)} if n > 1 else None


RECENT_GOOD = 8     # the parked pin goes by this many of the newest sure readings
LOOKBACK_S = 2 * 3600  # nothing sure since a rough reading "arrived" somewhere: the spot from before still counts
SHARP_M = 25        # two readings this sure, in one spot, are where they are now (a move within a stay)


def parked_spot(points: Iterable[dict[str, Any]], last: dict[str, Any], since: int) -> dict[str, float] | None:
    """Where a parked phone really is: the place its newest sure readings agree on, surer ones counting more.

    One reading can be a house or two off, and a phone that wakes up often sends a rough one first. So the pin stays
    where most of the last few sure readings are, a rough reading near it never moves it, and it moves as soon as the
    two newest readings are sharp and agree they're somewhere else (a Wi-Fi guess can repeat the same wrong spot, so
    readings that are only fairly sure don't move it on their own). None when there's nothing sure to go by, or a newer rough reading
    is clearly somewhere else (then the caller shows that reading).
    """
    seen: set[int] = set()
    good: list[dict[str, Any]] = []
    for p in [*points, last]:
        if p is None or p.get("tst") is None or p["tst"] in seen:
            continue
        seen.add(p["tst"])
        acc = p.get("acc")
        if p["tst"] < since or acc is None or acc > GOOD_ACC_M or (p.get("vel") or 0) * KMH_TO_MPH >= STILL_MPH:
            continue
        good.append(p)
    if not good:
        return None
    good.sort(key=lambda p: p["tst"])
    recent = good[-RECENT_GOOD:]

    def weight(p: dict[str, Any]) -> float:
        return 1 / max(p["acc"], 5) ** 2

    def near(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return meters(a["lat"], a["lon"], b["lat"], b["lon"]) <= NEAR_M

    a, b = recent[-2:] if len(recent) > 1 else (None, recent[-1])
    if a is not None and a["acc"] <= SHARP_M and b["acc"] <= SHARP_M and near(a, b):
        anchor = b   # where the newest sharp readings agree they are
    else:
        # The reading with the most (and surest) others around it; the newest one wins a tie.
        anchor = max(enumerate(recent), key=lambda ip: (sum(weight(q) for q in recent if near(ip[1], q)), ip[0]))[1]
    cluster = [q for q in recent if near(anchor, q)]
    total = sum(weight(q) for q in cluster)
    spot = {
        "lat": round(sum(weight(q) * q["lat"] for q in cluster) / total, 6),
        "lon": round(sum(weight(q) * q["lon"] for q in cluster) / total, 6),
        "acc": max(5.0, min(float(q["acc"]) for q in cluster)),
    }
    if last["tst"] > good[-1]["tst"]:
        # A newer reading too rough to count: it only moves the pin when it can't still be here.
        if meters(last["lat"], last["lon"], spot["lat"], spot["lon"]) > float(last.get("acc") or 0) + NEAR_M:
            return None
    return spot


def nearest(fixes: Iterable[dict[str, Any]], lat: float, lon: float, within: float = FIX_M) -> dict[str, Any] | None:
    best = min(fixes, key=lambda f: meters(f["lat"], f["lon"], lat, lon), default=None)
    return best if best and meters(best["lat"], best["lon"], lat, lon) <= within else None


def corrected(fixes: list[dict[str, Any]], lat: float, lon: float, address: str) -> list[dict[str, Any]]:
    """The list with this spot's address set, or with the one in use here taken out when it's empty."""
    old = nearest(fixes, lat, lon, SAME_M if address else FIX_M)
    out = [f for f in fixes if f is not old]
    if address:
        out.append({"lat": round(lat, 6), "lon": round(lon, 6), "address": address})
    return out[-MAX_FIXES:]
