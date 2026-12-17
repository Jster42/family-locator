"""Pull location history from a local OwnTracks Recorder into Family Locator's points.db."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

MAX_ACC_M = 100.0
TIMEOUT = 60


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def point_from_recorder(item: dict[str, Any], now: int) -> dict[str, Any] | None:
    """Map one ot-recorder JSON row to a PointDB row."""
    lat, lon, tst = item.get("lat"), item.get("lon"), item.get("tst")
    if lat is None or lon is None or tst is None:
        return None
    try:
        lat_f, lon_f, tst_i = float(lat), float(lon), int(float(tst))
    except (TypeError, ValueError):
        return None
    acc = item.get("acc")
    if isinstance(acc, (int, float)) and float(acc) > MAX_ACC_M:
        return None
    created = item.get("created_at")
    try:
        received = int(float(created)) if created is not None else now
    except (TypeError, ValueError):
        received = now
    row: dict[str, Any] = {
        "tst": tst_i,
        "lat": lat_f,
        "lon": lon_f,
        "acc": float(acc) if isinstance(acc, (int, float)) else None,
        "vel": None,
        "alt": float(item["alt"]) if isinstance(item.get("alt"), (int, float)) else None,
        "cog": float(item["cog"]) if isinstance(item.get("cog"), (int, float)) else None,
        "batt": int(item["batt"]) if isinstance(item.get("batt"), (int, float)) else None,
        "bs": int(item["bs"]) if isinstance(item.get("bs"), (int, float)) else None,
        "conn": item.get("conn") if isinstance(item.get("conn"), str) else None,
        "trig": item.get("t") or item.get("event"),
        "received": received,
        "backfilled": 1,
    }
    vel = item.get("vel")
    if isinstance(vel, (int, float)) and float(vel) >= 0:
        row["vel"] = float(vel)
    return row


async def fetch_user_points(
    hass: HomeAssistant,
    user: str,
    start_ts: float,
    end_ts: float,
    recorder_url: str,
) -> list[dict[str, Any]]:
    """All recorder devices for ``user`` between start/end (unix seconds)."""
    user = (user or "").strip().lower()
    base = (recorder_url or "").strip().rstrip("/")
    if not user or not base:
        return []
    session = async_get_clientsession(hass)
    try:
        async with session.get(
            f"{base}/api/0/list?{urlencode({'user': user})}",
            timeout=aiohttp.ClientTimeout(total=TIMEOUT),
        ) as resp:
            if resp.status != 200:
                return []
            listing = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return []

    devices = [
        str(d).strip()
        for d in (listing.get("results") or [])
        if isinstance(d, str) and d.strip()
    ]
    if not devices:
        return []

    # Chunk by week so a long range still finishes under the HTTP timeout.
    chunks: list[tuple[float, float]] = []
    cursor = start_ts
    while cursor < end_ts:
        nxt = min(cursor + 7 * 86400, end_ts)
        chunks.append((cursor, nxt))
        cursor = nxt

    now = int(time.time())
    by_tst: dict[int, dict[str, Any]] = {}
    for device in devices:
        for a, b in chunks:
            query = urlencode(
                {
                    "user": user,
                    "device": device,
                    "from": _iso(a),
                    "to": _iso(b),
                    "format": "json",
                }
            )
            try:
                async with session.get(
                    f"{base}/api/0/locations?{query}",
                    timeout=aiohttp.ClientTimeout(total=TIMEOUT),
                ) as resp:
                    if resp.status != 200:
                        continue
                    payload = await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError, ValueError):
                continue
            for item in payload.get("data") or []:
                if not isinstance(item, dict):
                    continue
                row = point_from_recorder(item, now)
                if row is None:
                    continue
                if row["tst"] < start_ts or row["tst"] > end_ts + 1:
                    continue
                by_tst[row["tst"]] = row
    return [by_tst[k] for k in sorted(by_tst)]


def default_range(days: int) -> tuple[float, float]:
    end = time.time()
    return end - max(1, days) * 86400, end
