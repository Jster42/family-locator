"""Copy someone's older locations from the family's own OwnTracks Recorder. First version by Jster42 (#106)."""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

MAX_ACC_M = 100.0
TIMEOUT = 60
WEEK = 7 * 86400


class RecorderError(Exception):
    """The Recorder couldn't be read. Its text is shown to the admin, so it never has the address in it."""


def _num(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except OverflowError:
        return None
    return n if math.isfinite(n) else None


def point_from_recorder(item: Any, now: int) -> dict[str, Any] | None:
    """One Recorder row as a stored point, or None if it isn't a usable location."""
    if not isinstance(item, dict):
        return None
    lat, lon, tst, acc = (_num(item.get(k)) for k in ("lat", "lon", "tst", "acc"))
    if lat is None or lon is None or tst is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    if acc is not None and acc > MAX_ACC_M:
        return None
    vel, batt, bs = _num(item.get("vel")), _num(item.get("batt")), _num(item.get("bs"))
    trig = item.get("t")
    return {
        "tst": int(tst), "lat": lat, "lon": lon, "acc": acc,
        "vel": vel if vel is not None and vel >= 0 else None,
        "alt": _num(item.get("alt")), "cog": _num(item.get("cog")),
        "batt": int(batt) if batt is not None else None, "bs": int(bs) if bs is not None else None,
        "conn": item.get("conn") if isinstance(item.get("conn"), str) else None,
        "trig": trig if isinstance(trig, str) else None,
        "received": now, "backfilled": 1,
    }


async def _get(hass: HomeAssistant, url: str, params: dict[str, str]) -> Any:
    try:
        async with async_get_clientsession(hass).get(
            # No redirects: they could lead to a different server.
            url, params=params, timeout=aiohttp.ClientTimeout(total=TIMEOUT), allow_redirects=False,
        ) as r:
            if r.status != 200:
                raise RecorderError(f"The OwnTracks Recorder answered {r.status}.")
            return await r.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise RecorderError(f"The OwnTracks Recorder couldn't be read ({type(err).__name__}).") from None


async def fetch_points(hass: HomeAssistant, base: str, user: str, days: int) -> list[dict[str, Any]]:
    """Every usable location the Recorder has for this user, all their devices, oldest first."""
    listing = await _get(hass, f"{base}/api/0/list", {"user": user})
    devices = [d for d in (listing.get("results") if isinstance(listing, dict) else None) or [] if isinstance(d, str) and d]
    if not devices:
        raise RecorderError(f"The OwnTracks Recorder has nothing for the user '{user}'.")
    now = int(time.time())
    start = now - days * 86400
    found: dict[int, dict[str, Any]] = {}
    for device in devices:
        for a in range(start, now, WEEK):  # a week at a time, so a long history doesn't time out
            b = min(a + WEEK, now)
            body = await _get(hass, f"{base}/api/0/locations", {
                "user": user, "device": device, "format": "json",
                **{k: datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") for k, t in (("from", a), ("to", b))},
            })
            for item in (body.get("data") if isinstance(body, dict) else None) or []:
                row = point_from_recorder(item, now)
                if row and start <= row["tst"] <= now:
                    found[row["tst"]] = row
    return [found[t] for t in sorted(found)]
