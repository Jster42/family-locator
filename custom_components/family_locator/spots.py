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
