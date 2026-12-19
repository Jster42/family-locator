"""Where someone is staying and since when, worked out from their saved points.

"At School since 8:00 AM" has to stay true until they leave: through hours of silence (a phone that isn't moving
has nothing to report), walks around the building, a GPS blip and a Home Assistant restart. So the arrival time
comes from the points themselves, never from when a status happened to change.

Pure Python: no Home Assistant here.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .const import DRIVING_MPH

KMH_TO_MPH = 0.621371
SPOT_M = 150        # away from saved places: this close to where they arrived is still the same place
ACC_MAX_M = 200     # ...plus how unsure the phone is, up to this much
BLIP_S = 5 * 60     # gone and back within this, without driving: they never left


@dataclass(frozen=True, slots=True)
class Zone:
    """A saved place."""

    id: str
    lat: float
    lon: float
    radius: float


@dataclass(slots=True)
class Stay:
    """One place someone is at. zone is None away from saved places."""

    zone: str | None
    lat: float
    lon: float
    since: int
    last: int


def meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b, c, d = map(math.radians, (lat1, lon1, lat2, lon2))
    h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))


def zone_at(p: dict[str, Any], zones: Iterable[Zone]) -> str | None:
    """The saved place a point is in, by Home Assistant's own rule (closest centre, accuracy counted in)."""
    best: tuple[float, float, str] | None = None
    for z in zones:
        d = meters(p["lat"], p["lon"], z.lat, z.lon)
        if d - z.radius < (p.get("acc") or 0) and (best is None or (d, z.radius) < best[:2]):
            best = (d, z.radius, z.id)
    return best[2] if best else None


class StayTracker:
    """Feed it one person's points, oldest first; `now` is where they are and since when."""

    def __init__(self) -> None:
        self.now: Stay | None = None
        self._before: Stay | None = None  # where they were just before, in case this turns out to be a blip
        self._left = 0                    # when they were first seen somewhere else
        self._drove = False               # they've been at driving speed since then: really left

    def add(self, p: dict[str, Any], zones: Iterable[Zone]) -> None:
        zone, tst = zone_at(p, zones), int(p["tst"])
        driving = (p.get("vel") or 0) * KMH_TO_MPH >= DRIVING_MPH
        cur, before = self.now, self._before
        if cur is not None and tst <= cur.last:
            return
        if cur is not None and self._same(cur, p, zone, driving):
            cur.last = tst
            return
        self._drove = self._drove or driving
        recent = before is not None and tst - self._left <= BLIP_S
        if recent and not self._drove and self._same(before, p, zone, driving):
            before.last = tst
            self.now, self._before = before, None
            return
        if not recent or self._drove or cur.last - cur.since > BLIP_S:
            self._before, self._left, self._drove = cur, tst, driving
        self.now = Stay(zone, p["lat"], p["lon"], tst, tst)

    @staticmethod
    def _same(s: Stay, p: dict[str, Any], zone: str | None, driving: bool) -> bool:
        if s.zone or zone:
            return s.zone == zone
        # Not at a saved place: near where they arrived. Driving past isn't staying.
        return not driving and meters(s.lat, s.lon, p["lat"], p["lon"]) <= SPOT_M + min(p.get("acc") or 0, ACC_MAX_M)


def replay(points: Iterable[dict[str, Any]], zones: Iterable[Zone]) -> StayTracker:
    """Work it out again from saved points (at startup, after late points, or when a saved place changed)."""
    zones, t = list(zones), StayTracker()
    for p in points:
        t.add(p, zones)
    return t
