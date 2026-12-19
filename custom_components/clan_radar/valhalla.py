"""Trip lines and the drive time home from the family's own Valhalla server (#100).

The card asks Home Assistant, and Home Assistant asks Valhalla at home. When a server is set, nothing here or in the
card ever falls back to a public road service: if Valhalla is off or doesn't know the area, the trip is drawn as the
phone recorded it and there's no drive time home. First version by Jster42 (#106).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import math
from typing import Any

import aiohttp
from yarl import URL

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

TIMEOUT = 15  # seconds
MAX_BYTES = 8 * 1024 * 1024
OFFROAD_M = 30.0  # a road farther than this from the phone isn't the one they were on (same as the card)
CHUNK_POINTS = 200
CHUNK_METERS = 120_000  # Valhalla refuses traces over 200 km
_BUSY = asyncio.Semaphore(2)  # be gentle with a small home server

Point = tuple[float, float]  # lat, lon


class ValhallaDown(Exception):
    """No Valhalla server answered."""


class ValhallaNoRoute(Exception):
    """A server answered, but has no road there (outside its map, or off-road)."""


# ---------- addresses ----------
LOCAL_NAMES = (".local", ".lan", ".home", ".internal", ".home.arpa", ".localdomain")
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def is_home_host(host: str | None) -> bool:
    """An address inside the home: a private IP, or a name only a home network knows."""
    host = (host or "").lower().rstrip(".")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # A name of only digits, dots and hex is another way to write an IP address: don't guess.
        if not host or host.startswith("0x") or host.replace(".", "").isdigit():
            return False
        return "." not in host or host.endswith(LOCAL_NAMES)
    return ip.is_private or ip.is_loopback or ip.is_link_local or (ip.version == 4 and ip in TAILSCALE)


def clean_home_url(value: str, endings: tuple[str, ...] = ()) -> str | None:
    """A server's address without the given endings, or None if it isn't a web address inside the home."""
    v = (value or "").strip()
    if v and "://" not in v:
        v = "http://" + v
    try:
        u = URL(v)
        if u.scheme not in ("http", "https") or not is_home_host(u.host) or u.fragment or u.query or u.user:
            return None
        u.port  # noqa: B018  (raises for a bad port)
    except ValueError:
        return None
    path = u.path.rstrip("/")
    for end in endings:
        path = path.removesuffix(end)
    return str(u.with_path(path or "/")).rstrip("/")


def clean_urls(value: str) -> str | None:
    """Comma-separated Valhalla addresses, tidied. None if one isn't an address inside the home."""
    out = [clean_home_url(p, ("/route", "/trace_route", "/trace_attributes", "/status"))
           for p in (value or "").replace("\n", ",").split(",") if p.strip()]
    return None if None in out else ", ".join(dict.fromkeys(out))  # type: ignore[arg-type]


def split_urls(value: str | None) -> tuple[str, ...]:
    return tuple(p.strip() for p in (value or "").split(",") if p.strip())


# ---------- asking ----------
async def _ask(hass: HomeAssistant, urls: tuple[str, ...], what: str, payload: dict[str, Any]) -> dict[str, Any]:
    answered = False
    for base in urls:
        try:
            async with _BUSY, async_get_clientsession(hass).post(
                # No redirects: they could send coordinates to a different server.
                f"{base}/{what}", json=payload, timeout=aiohttp.ClientTimeout(total=TIMEOUT), allow_redirects=False,
            ) as r:
                body = b""
                async for chunk in r.content.iter_chunked(64 * 1024):  # read() alone stops at what has arrived (#119)
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                if r.status == 400:  # "no road there", in Valhalla's words. The next server may have that area.
                    answered = True
                    continue
                if r.status != 200 or len(body) > MAX_BYTES:
                    continue
                data = json.loads(body)
                if isinstance(data, dict):
                    return data
        except (aiohttp.ClientError, TimeoutError, ValueError):
            continue
    if answered:
        raise ValhallaNoRoute
    raise ValhallaDown


async def answers(hass: HomeAssistant, urls: list[Any]) -> bool:
    """Whether one of the family's own servers answers at all (any reply below 500), e.g. to /status."""
    for url in urls:
        try:
            async with async_get_clientsession(hass).get(
                url, timeout=aiohttp.ClientTimeout(total=5), allow_redirects=False,
            ) as r:
                if r.status < 500:
                    return True
        except (aiohttp.ClientError, TimeoutError):
            continue
    return False


# ---------- shapes ----------
def decode_polyline(encoded: str) -> list[Point]:
    """Valhalla's polyline6 as (lat, lon) points."""
    out: list[Point] = []
    i = lat = lon = 0
    while i < len(encoded):
        for axis in (0, 1):
            shift = result = 0
            while True:
                bite = ord(encoded[i]) - 63
                i += 1
                result |= (bite & 0x1F) << shift
                shift += 5
                if bite < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if axis == 0:
                lat += delta
            else:
                lon += delta
        out.append((lat / 1e6, lon / 1e6))
    return out


def meters(a: Point, b: Point) -> float:
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((b[0] - a[0]) * 111320, (b[1] - a[1]) * 111320 * k)


def _along(p: Point, a: Point, b: Point) -> tuple[float, float]:
    """How far along a-b (0 to 1) is closest to p, and how far off that is in meters."""
    k = math.cos(math.radians(p[0]))
    ax, ay, bx, by = (a[1] - p[1]) * k, a[0] - p[0], (b[1] - p[1]) * k, b[0] - p[0]
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
    return t, math.hypot(ax + t * dx, ay + t * dy) * 111320


def _positions(shape: list[Point], edges: list[dict[str, Any]], matched: list[dict[str, Any]]) -> list[tuple[int, float] | None]:
    """Where on the shape each recorded point was placed: (segment, how far along it). None: not on a road."""
    out: list[tuple[int, float] | None] = []
    for m in matched:
        e = m.get("edge_index")
        if (m.get("type") not in ("matched", "interpolated") or not isinstance(e, int) or not 0 <= e < len(edges)
                or float(m.get("distance_from_trace_point", 1e9)) > OFFROAD_M):
            out.append(None)
            continue
        spot = (float(m["lat"]), float(m["lon"]))
        first, last = int(edges[e]["begin_shape_index"]), int(edges[e]["end_shape_index"])
        best: tuple[float, int, float] | None = None
        for s in range(max(0, first), min(last, len(shape) - 1)):
            t, off = _along(spot, shape[s], shape[s + 1])
            if best is None or off < best[0] - 0.01:
                best = (off, s, t)
        out.append((best[1], best[2]) if best else None)
    return out


def _between(shape: list[Point], a: tuple[int, float], b: tuple[int, float]) -> list[Point]:
    def at(pos: tuple[int, float]) -> Point:
        (la, lo), (lb, lp) = shape[pos[0]], shape[pos[0] + 1]
        return la + (lb - la) * pos[1], lo + (lp - lo) * pos[1]

    return [at(a), *shape[a[0] + 1 : b[0] + 1], at(b)]


def follow_roads(points: list[Point], answer: dict[str, Any] | None) -> tuple[list[Point], float, float]:
    """The line to draw, its length, and how much of that was off the roads, in meters.

    Between two points it follows the road only when both were on one and the road isn't a big detour. Everything else
    stays exactly as recorded, like the card does with the public road service.
    """
    pos: list[tuple[int, float] | None] = [None] * len(points)
    shape: list[Point] = []
    matched: list[dict[str, Any]] = []
    if answer:
        shape = decode_polyline(str(answer.get("shape") or ""))
        matched = answer.get("matched_points") or []
        if len(matched) == len(points) and len(shape) > 1:
            pos = _positions(shape, answer.get("edges") or [], matched)
    line, total, off = [points[0]], 0.0, 0.0
    for i, (p, q) in enumerate(zip(points, points[1:])):
        straight = meters(p, q)
        a, b = pos[i], pos[i + 1]
        road: list[Point] = []
        if a and b and b >= a and not matched[i].get("begin_route_discontinuity") and not matched[i + 1].get("end_route_discontinuity"):
            road = _between(shape, a, b)
        length = sum(meters(x, y) for x, y in zip(road, road[1:]))
        if road and length <= straight * 2.5 + 150:
            line += road
            total += length
        else:
            line.append(q)
            total += straight
            off += straight
    return line, total, off


# ---------- what the rest of Clan Radar uses ----------
def _chunks(points: list[Point]) -> list[list[Point]]:
    out, cur, size = [], [points[0]], 0.0
    for p in points[1:]:
        step = meters(cur[-1], p)
        if len(cur) > 1 and (len(cur) >= CHUNK_POINTS or size + step > CHUNK_METERS):
            out.append(cur)
            cur, size = [cur[-1]], 0.0  # the next part starts where this one ended
        cur.append(p)
        size += step
    return [*out, cur]


async def match(hass: HomeAssistant, urls: tuple[str, ...], points: list[Point], foot: bool = False) -> dict[str, Any] | None:
    """A trip drawn along the roads. None when no part of it was on a road the server knows.

    Raises ValhallaDown when no server answers.
    """
    line: list[Point] = []
    total = off = 0.0
    for part in _chunks(points):
        try:
            answer = await _ask(hass, urls, "trace_attributes", {
                "shape": [{"lat": round(a, 6), "lon": round(b, 6)} for a, b in part],
                "costing": "pedestrian" if foot else "auto",
                "shape_match": "map_snap",
                "trace_options": {"search_radius": 40, "gps_accuracy": 10, "breakage_distance": 10000},
                "filters": {"action": "include", "attributes": [
                    "shape", "edge.begin_shape_index", "edge.end_shape_index", "matched.point", "matched.type", "matched.edge_index",
                    "matched.distance_from_trace_point", "matched.begin_route_discontinuity", "matched.end_route_discontinuity",
                ]},
            })
        except ValhallaNoRoute:
            answer = None
        try:
            got, length, offroad = follow_roads(part, answer)
        except (KeyError, IndexError, TypeError, ValueError):  # an answer that makes no sense
            got, length, offroad = follow_roads(part, None)
        line += got
        total += length
        off += offroad
    if off >= total:
        return None
    coords: list[list[float]] = []
    for lat, lon in line:
        c = [round(lon, 6), round(lat, 6)]
        if not coords or coords[-1] != c:
            coords.append(c)
    return {"coordinates": coords, "miles": total / 1609.34, "offroad_miles": off / 1609.34}


async def drive(hass: HomeAssistant, urls: tuple[str, ...], start: Point, end: Point) -> dict[str, float] | None:
    """Miles and minutes by road, or None when the server has no road there.

    Raises ValhallaDown when no server answers.
    """
    try:
        j = await _ask(hass, urls, "route", {
            "locations": [{"lat": round(a, 5), "lon": round(b, 5)} for a, b in (start, end)],
            "costing": "auto", "units": "kilometers", "directions_type": "none",
        })
        s = j["trip"]["summary"]
        return {"miles": float(s["length"]) / 1.60934, "minutes": float(s["time"]) / 60}
    except (ValhallaNoRoute, KeyError, TypeError, ValueError):
        return None
