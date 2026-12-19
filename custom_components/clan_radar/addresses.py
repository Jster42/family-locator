"""Which house is this? Looked up at home, anywhere in the world.

Home Assistant downloads a small neighbourhood map (about 1-2 km across) once, keeps it, and finds the house itself.
So the services it comes from see which neighbourhood was asked for, never a spot, a person or a time of visit.

Two free, open sources, no account or key:
- Overture Maps addresses: official address points from governments in 41 countries (475 million of them).
- OpenFreeMap (OpenStreetMap): street and business names, and house numbers where Overture has none.

A house number is only shown when there's a real one on the map near the spot. Nothing is guessed along the street,
which is what made numbers wrong before. Formats: PMTiles v3 and Mapbox Vector Tiles, read here without extra packages.

No Home Assistant in this file: `fetch(url, start, length)` is passed in.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import math
import os
import re
import sqlite3
import threading
import time
import zlib
from collections.abc import Awaitable, Callable
from typing import Any

OVERTURE_CATALOG = "https://stac.overturemaps.org/catalog.json"
OVERTURE_FILE = "https://tiles.overturemaps.org/{release}/addresses.pmtiles"
STREETS_INDEX = "https://tiles.openfreemap.org/planet"
Z = 14

HOUSE_M = 60          # an address point this close is the house (it can be at the street, the door or the middle of the lot)
MAPPED_M = 35         # a house number from OpenStreetMap
STREET_M = 150
EDGE_M = 70           # this close to the edge of a neighbourhood, look in the next one too
BUSINESS_M = 30
KEEP_DAYS = 120       # then it's downloaded again; the old one stays in use until that works
RETRY_S = 15 * 60
MAX_TILES = 600
MAX_UNZIPPED = 48 * 1024 * 1024

# Countries that write the number before the street. Everywhere else it comes after.
NUMBER_FIRST = set("AU BD CA FR GB GH HK IE IN JM KE LK LU MC MT MY NC NG NZ PF PH PK SG TH TT UG US ZA ZW".split())
NOT_A_STOP = {  # map markers that aren't somewhere people go
    "atm", "bicycle_parking", "bollard", "border_control", "bus", "bus_stop", "cycle_barrier", "drinking_water", "entrance", "gate",
    "information", "lift_gate", "motorcycle_parking", "parking", "picnic_site", "post", "recycling", "shelter", "stile",
    "telephone", "toilets", "toll_booth", "tram_stop", "waste_basket",
}

Fetch = Callable[[str, int | None, int | None], Awaitable[bytes]]


class NotReachable(Exception):
    """The neighbourhood isn't here yet and couldn't be downloaded."""


# ---------- reading the files ----------
def _unzip(b: bytes) -> bytes:
    if b[:2] != b"\x1f\x8b":
        return b
    d = zlib.decompressobj(31)
    out = d.decompress(b, MAX_UNZIPPED)
    if d.unconsumed_tail:
        raise ValueError("too big")
    return out


def _varint(b: bytes, p: int) -> tuple[int, int]:
    r = s = 0
    while True:
        c = b[p]
        p += 1
        r |= (c & 127) << s
        if c < 128:
            return r, p
        s += 7
        if s > 63:
            raise ValueError("bad number")


def _varints(b: bytes) -> list[int]:
    out, p = [], 0
    while p < len(b):
        v, p = _varint(b, p)
        out.append(v)
    return out


def tile_id(z: int, x: int, y: int) -> int:
    """PMTiles numbers its tiles along a Hilbert curve."""
    acc, d, s = (4**z - 1) // 3, 0, 2**z // 2
    while s:
        rx, ry = int(x & s > 0), int(y & s > 0)
        d += s * s * ((3 * rx) ^ ry)
        if not ry:
            if rx:
                x, y = s - 1 - (x & (s - 1)), s - 1 - (y & (s - 1))
            x, y = y, x
        s //= 2
    return acc + d


def _directory(b: bytes) -> list[tuple[int, int, int, int]]:
    """(first tile, how many, where, length) rows."""
    v = _varints(b)
    n = v[0]
    ids, runs, lens, offs = (v[1 + i * n:1 + (i + 1) * n] for i in range(4))
    out, tid = [], 0
    for i in range(n):
        tid += ids[i]
        off = out[-1][2] + out[-1][3] if offs[i] == 0 and i else offs[i] - 1
        out.append((tid, runs[i], off, lens[i]))
    return out


def _find(rows: list[tuple[int, int, int, int]], tid: int) -> tuple[int, int, int, int] | None:
    lo, hi = 0, len(rows)
    while lo < hi:
        mid = (lo + hi) // 2
        if rows[mid][0] <= tid:
            lo = mid + 1
        else:
            hi = mid
    return rows[lo - 1] if lo else None


def _fields(b: bytes):
    p = 0
    while p < len(b):
        k, p = _varint(b, p)
        w = k & 7
        if w == 0:
            v, p = _varint(b, p)
        elif w in (1, 5):
            n = 8 if w == 1 else 4
            v, p = b[p:p + n], p + n
        elif w == 2:
            n, p = _varint(b, p)
            v, p = b[p:p + n], p + n
        else:
            raise ValueError("bad tile")
        yield k >> 3, v


def read_tile(data: bytes, x: int, y: int, want: dict[str, tuple[str, ...]]) -> dict[str, list[tuple[dict[str, str], list[list[tuple[float, float]]]]]]:
    """{layer: [(text properties, lines of (lat, lon))]} for the layers and properties asked for."""
    n = 2**Z

    def spot(px: int, py: int, ext: int) -> tuple[float, float]:
        return (math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py / ext) / n)))), (x + px / ext) / n * 360 - 180)

    out: dict[str, list] = {}
    for num, layer in _fields(_unzip(data)):
        if num != 3:
            continue
        parts = list(_fields(layer))
        name = next((v.decode() for k, v in parts if k == 1), "")
        if name not in want:
            continue
        ext = next((v for k, v in parts if k == 5), 4096)
        keys = [v.decode() for k, v in parts if k == 3]
        vals = [v for k, v in parts if k == 4]
        wanted = {i for i, k in enumerate(keys) if k in want[name]}
        rows = out.setdefault(name, [])
        for k, feat in parts:
            if k != 2:
                continue
            props, geom = {}, b""
            for fk, fv in _fields(feat):
                if fk == 2:
                    t = _varints(fv)
                    for i in range(0, len(t) - 1, 2):
                        if t[i] in wanted:
                            text = next((vv for vk, vv in _fields(vals[t[i + 1]]) if vk == 1), None)
                            if text is not None:
                                props[keys[t[i]]] = text.decode("utf-8", "replace")
                elif fk == 4:
                    geom = fv
            g, lines, i, cx, cy = _varints(geom), [], 0, 0, 0
            while i < len(g):
                cmd, cnt = g[i] & 7, g[i] >> 3
                i += 1
                if cmd == 7:
                    continue
                for _ in range(cnt):
                    cx += (g[i] >> 1) ^ -(g[i] & 1)
                    cy += (g[i + 1] >> 1) ^ -(g[i + 1] & 1)
                    i += 2
                    if cmd == 1 or not lines:
                        lines.append([])
                    lines[-1].append(spot(cx, cy, ext))
            if props and lines:
                rows.append((props, lines))
    return out


# ---------- tidying ----------
def _tidy(s: str) -> str:
    """"KENYON Avenue" -> "Kenyon Avenue", "7Th Street" -> "7th Street". Anything not shouted is left as it is."""
    def word(w: str) -> str:
        if re.fullmatch(r"\d+(St|Nd|Rd|Th|ST|ND|RD|TH)", w):
            return w.lower()
        return w.capitalize() if len(w) > 2 and w.isupper() and w.isalpha() else w

    out = " ".join(word(w) for w in s.split())
    if s.isupper():   # all of it was shouted: short words too, apart from compass points
        out = " ".join(w if w in ("N", "S", "E", "W", "NE", "NW", "SE", "SW") else w.capitalize() if w.isalpha() else w for w in out.split())
    return out


def _town(p: dict[str, str]) -> str:
    if p.get("postal_city"):
        return _tidy(p["postal_city"])
    try:
        levels = [v.get("value") for v in json.loads(p.get("address_levels") or "[]")]
    except (ValueError, AttributeError):
        return ""
    names = [v for v in levels if isinstance(v, str) and re.search(r"[^\W\d]{3}", v)]
    return _tidy(names[-1]) if names else ""


def street_line(number: str, street: str, country: str | None) -> str:
    if not number:
        return street
    return f"{number} {street}".strip() if (country or "").upper() in NUMBER_FIRST else f"{street} {number}".strip()


def condense(addresses: bytes | None, streets: bytes | None, x: int, y: int) -> dict[str, list]:
    """Just what a lookup needs, small enough to keep."""
    out: dict[str, list] = {"a": [], "n": [], "s": [], "b": [], "t": []}
    if addresses:
        seen = set()
        for p, g in read_tile(addresses, x, y, {"address": ("number", "street", "postal_city", "address_levels", "country")}).get("address", []):
            lat, lon = g[0][0]
            row = (round(lat, 6), round(lon, 6), p.get("number", ""), p.get("street", ""), _town(p), p.get("country", ""))
            key = (row[2], row[3], round(lat, 4), round(lon, 4))  # flats in one building
            if p.get("street") and key not in seen:
                seen.add(key)
                out["a"].append(row)
    if streets:
        t = read_tile(streets, x, y, {"housenumber": ("housenumber",), "transportation_name": ("name", "class"),
                                      "poi": ("name", "class", "subclass"), "place": ("name", "class")})
        pt = lambda g: (round(g[0][0][0], 6), round(g[0][0][1], 6))  # noqa: E731
        out["n"] = [(*pt(g), p["housenumber"]) for p, g in t.get("housenumber", [])]
        out["s"] = [(p["name"], [[(round(a, 6), round(b, 6)) for a, b in line] for line in g])
                    for p, g in t.get("transportation_name", []) if p.get("name") and p.get("class") not in ("path", "track", "ferry", "rail")]
        out["b"] = [(*pt(g), p["name"]) for p, g in t.get("poi", [])
                    if p.get("name") and not {p.get("class"), p.get("subclass")} & NOT_A_STOP]
        out["t"] = [(*pt(g), p["name"]) for p, g in t.get("place", []) if p.get("name") and p.get("class") in ("city", "town", "village")]
    return out


# ---------- finding the house ----------
def _m(lat: float, lon: float, a: float, b: float) -> float:
    return math.hypot((a - lat) * 111_320, (b - lon) * 111_320 * math.cos(math.radians(lat)))


def _line_m(lat: float, lon: float, line: list) -> float:
    k = 111_320 * math.cos(math.radians(lat))
    pts = [((b - lon) * k, (a - lat) * 111_320) for a, b in line]
    best = min(math.hypot(*p) for p in pts)
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x1 + t * dx, y1 + t * dy))
    return best


def _closest(rows: list, lat: float, lon: float, within: float) -> tuple[float, Any] | None:
    best = None
    for r in rows:
        d = _m(lat, lon, r[0], r[1])
        if d <= within and (best is None or d < best[0]):
            best = (d, r)
    return best


def look(areas: list[dict[str, list]], lat: float, lon: float, country: str | None = None) -> dict[str, str] | None:
    """{name, addr, road, short}: what the card shows. None when the map has nothing here."""
    def rows(k: str) -> list:
        return [r for a in areas for r in a[k]]

    def road(la: float, lo: float) -> str:
        d, name = min(((min(_line_m(la, lo, ln) for ln in g), n) for n, g in rows("s")), default=(STREET_M + 1, ""))
        return name if d <= STREET_M else ""

    near = _closest(rows("a"), lat, lon, STREET_M)
    number = street = town = ""
    house_m = HOUSE_M
    if near and near[1][5]:
        country = near[1][5]
    if near:
        town = near[1][4]
    if near and near[0] <= HOUSE_M and near[1][2]:
        house_m, number, street = near[0], near[1][2], _tidy(near[1][3])
    elif mapped := _closest(rows("n"), lat, lon, MAPPED_M):
        house_m, number = mapped[0], mapped[1][2].split(";")[0]
        street = road(mapped[1][0], mapped[1][1])
        if not street:
            number = ""
    if not street:
        street = road(lat, lon) or (_tidy(near[1][3]) if near else "")
    if not town and (t := _closest(rows("t"), lat, lon, 5_000)):
        town = t[1][2]
    biz = _closest(rows("b"), lat, lon, BUSINESS_M)
    name = biz[1][2] if biz and biz[0] < house_m else ""
    line = street_line(number, street, country)
    addr = ", ".join(v for v in (line, town) if v)
    if not addr and not name:
        return None
    return {"name": name, "addr": addr, "road": street, "short": name or line or town}


# ---------- keeping neighbourhoods ----------
def tile_of(lat: float, lon: float) -> tuple[float, float]:
    n, s = 2**Z, math.radians(max(-85.0, min(85.0, lat)))
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(s)) / math.pi) / 2 * n


def tiles_near(lat: float, lon: float) -> list[tuple[int, int]]:
    """The neighbourhood, and the ones next door when the spot is close to the edge."""
    fx, fy = tile_of(lat, lon)
    edge, n = EDGE_M / (40_075_017 * math.cos(math.radians(lat)) / 2**Z), 2**Z
    xs = {math.floor(fx - edge) % n, math.floor(fx) % n, math.floor(fx + edge) % n}
    ys = {v for v in (math.floor(fy - edge), math.floor(fy), math.floor(fy + edge)) if 0 <= v < n}
    home = (math.floor(fx) % n, math.floor(fy))
    return [home, *sorted({(x, y) for x in xs for y in ys} - {home})]


class AddressBook:
    """Neighbourhoods on disk, downloaded when someone first goes there."""

    def __init__(self, path: str, fetch: Fetch) -> None:
        self._path, self._fetch = path, fetch
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self._mem: dict[tuple[int, int], dict[str, list]] = {}
        self._busy: dict[tuple[int, int], asyncio.Lock] = {}
        self._gate = asyncio.Semaphore(2)
        self._failed: dict[tuple[int, int], float] = {}
        self._pm: dict[str, Any] = {}
        self._streets: tuple[float, str] | None = None

    # disk (runs in a thread)
    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            c = sqlite3.connect(self._path, check_same_thread=False)
            c.execute("CREATE TABLE IF NOT EXISTS areas (x INTEGER, y INTEGER, at INTEGER, used INTEGER, data BLOB, PRIMARY KEY (x, y))")
            self._conn = c
        return self._conn

    def _load(self, t: tuple[int, int]) -> tuple[int, dict[str, list]] | None:
        with self._lock:
            row = self._db().execute("SELECT at, data FROM areas WHERE x=? AND y=?", t).fetchone()
            if not row:
                return None
            self._db().execute("UPDATE areas SET used=? WHERE x=? AND y=?", (int(time.time()), *t))
            self._db().commit()
        return row[0], json.loads(gzip.decompress(row[1]))

    def _keep(self, t: tuple[int, int], raw: tuple[bytes | None, bytes | None]) -> dict[str, list]:
        area = condense(*raw, *t)
        now = int(time.time())
        with self._lock:
            c = self._db()
            c.execute("INSERT OR REPLACE INTO areas VALUES (?,?,?,?,?)", (*t, now, now, gzip.compress(json.dumps(area).encode())))
            c.execute("DELETE FROM areas WHERE rowid NOT IN (SELECT rowid FROM areas ORDER BY used DESC LIMIT ?)", (MAX_TILES,))
            c.commit()
        return area

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # downloads
    async def _address_tile(self, x: int, y: int) -> bytes | None:
        pm, now = self._pm, time.time()
        if not pm or now - pm["at"] > 86_400:
            release = json.loads(await self._fetch(OVERTURE_CATALOG, None, None))["latest"]
            if not re.fullmatch(r"[0-9.\-]{8,20}", str(release)):
                raise ValueError("unexpected release")
            url = OVERTURE_FILE.format(release=release)
            if pm.get("url") == url:
                pm["at"] = now
            else:
                h = await self._fetch(url, 0, 127)
                if h[:8] != b"PMTiles\x03" or h[97] not in (1, 2) or h[98] not in (1, 2) or h[101] != Z:
                    raise ValueError("unexpected file")
                q = [int.from_bytes(h[8 + i * 8:16 + i * 8], "little") for i in range(8)]
                pm = self._pm = {"url": url, "at": now, "leaf": q[4], "data": q[6], "dirs": {}, "root": _directory(_unzip(await self._fetch(url, q[0], q[1])))}
        rows, tid = pm["root"], tile_id(Z, x, y)
        for _ in range(4):
            hit = _find(rows, tid)
            if hit is None:
                return None
            first, run, off, length = hit
            if run:
                return await self._fetch(pm["url"], pm["data"] + off, length) if tid < first + run else None
            if off not in pm["dirs"]:
                if len(pm["dirs"]) > 8:
                    pm["dirs"].clear()
                pm["dirs"][off] = _directory(_unzip(await self._fetch(pm["url"], pm["leaf"] + off, length)))
            rows = pm["dirs"][off]
        return None

    async def _street_tile(self, x: int, y: int) -> bytes | None:
        now = time.time()
        if not self._streets or now - self._streets[0] > 86_400:
            tpl = json.loads(await self._fetch(STREETS_INDEX, None, None))["tiles"][0]
            if not tpl.startswith("https://tiles.openfreemap.org/"):
                raise ValueError("unexpected address")
            self._streets = (now, tpl)
        return await self._fetch(self._streets[1].replace("{z}", str(Z)).replace("{x}", str(x)).replace("{y}", str(y)), None, None)

    async def _area(self, t: tuple[int, int], download: bool) -> dict[str, list] | None:
        if t in self._mem:
            return self._mem[t]
        loop = asyncio.get_running_loop()
        async with self._busy.setdefault(t, asyncio.Lock()):
            if t in self._mem:
                return self._mem[t]
            kept = await loop.run_in_executor(None, self._load, t)
            area = kept[1] if kept else None
            stale = not kept or time.time() - kept[0] > KEEP_DAYS * 86_400
            if download and stale and time.time() - self._failed.get(t, 0) > RETRY_S:
                async with self._gate:
                    got = await asyncio.gather(self._address_tile(*t), self._street_tile(*t), return_exceptions=True)
                if any(isinstance(g, asyncio.CancelledError) for g in got):
                    raise asyncio.CancelledError
                raw = tuple(None if isinstance(g, BaseException) else g for g in got)
                try:
                    if not any(isinstance(g, BaseException) for g in got):
                        area = await loop.run_in_executor(None, self._keep, t, raw)
                    else:
                        self._failed[t] = time.time()
                        if area is None and any(raw):   # half of it is better than nothing, but isn't kept
                            return await loop.run_in_executor(None, condense, *raw, *t)
                except (ValueError, IndexError, KeyError, zlib.error):
                    self._failed[t] = time.time()
            if area is not None:
                if len(self._mem) >= 12:
                    self._mem.pop(next(iter(self._mem)))
                self._mem[t] = area
            return area

    async def find(self, lat: float, lon: float, country: str | None = None, download: bool = True) -> dict[str, str] | None:
        """The address at a spot. `download` off (private mode): only neighbourhoods already kept at home."""
        tiles = tiles_near(lat, lon)
        home = await self._area(tiles[0], download)
        if home is None:
            raise NotReachable
        areas = [home, *[a for t in tiles[1:] if (a := await self._area(t, download)) is not None]]
        return await asyncio.get_running_loop().run_in_executor(None, look, areas, lat, lon, country)
