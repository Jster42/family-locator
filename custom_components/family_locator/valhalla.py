"""Optional local Valhalla road matching and routing.

Off until Valhalla /route URLs are set under Family Locator → Configure. Phones never talk to
Valhalla: the card asks Home Assistant, and Home Assistant asks Valhalla on the LAN. With no URLs,
or when Valhalla misses / is out of the local zone, callers use public OSRM.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .roads import blend_offroad, straight_meters

# Western Mass / nearby — same box Family Places used so public OSRM stays for travel elsewhere.
ROAD_LAT_MIN = 40.90
ROAD_LAT_MAX = 43.45
ROAD_LON_MIN = -73.55
ROAD_LON_MAX = -69.90

# Example LAN URLs for the options field hint only — not used unless configured.
EXAMPLE_ROUTE_URLS = (
    "http://192.168.1.67:8003/route",
    "http://192.168.1.216:8002/route",
)


def trace_urls(route_urls: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(url.replace("/route", "/trace_route") for url in route_urls)


def in_road_zone(lat: float, lon: float) -> bool:
    return ROAD_LAT_MIN <= lat <= ROAD_LAT_MAX and ROAD_LON_MIN <= lon <= ROAD_LON_MAX


def parse_route_urls(raw: str | None) -> tuple[str, ...]:
    """Comma/newline-separated Valhalla /route URLs. Empty → Valhalla off (public OSRM only)."""
    text = (raw or "").strip()
    if not text:
        return ()
    out: list[str] = []
    for piece in text.replace("\n", ",").split(","):
        url = piece.strip().rstrip("/")
        if not url:
            continue
        if not url.endswith("/route"):
            url = url + "/route"
        out.append(url)
    return tuple(out)


def decode_polyline(encoded: str, precision: int = 6) -> list[list[float]]:
    """Decode a Valhalla polyline into GeoJSON [lon, lat] pairs."""
    index = 0
    lat = 0
    lon = 0
    coordinates: list[list[float]] = []
    factor = 10**precision
    length = len(encoded)
    while index < length:
        for axis in range(2):
            shift = 0
            result = 0
            while True:
                bite = ord(encoded[index]) - 63
                index += 1
                result |= (bite & 0x1F) << shift
                shift += 5
                if bite < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else (result >> 1)
            if axis == 0:
                lat += delta
            else:
                lon += delta
        coordinates.append([lon / factor, lat / factor])
    return coordinates


def http_json(url: str, payload: dict[str, Any] | None = None, timeout: int = 12) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"User-Agent": "family-locator/valhalla", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def trip_geometry(body: dict[str, Any]) -> tuple[list[list[float]], float, float] | None:
    trip = body.get("trip") or {}
    legs = trip.get("legs") or []
    coordinates: list[list[float]] = []
    for leg in legs:
        shape = leg.get("shape") or ""
        piece = decode_polyline(shape) if shape else []
        if coordinates and piece:
            piece = piece[1:]
        coordinates.extend(piece)
    summary = trip.get("summary") or {}
    length_m = float(summary.get("length") or 0) * 1000
    seconds = float(summary.get("time") or 0)
    if len(coordinates) >= 2 and length_m > 0 and seconds > 0:
        return coordinates, length_m, seconds
    return None


def local_route(
    points: list[tuple[float, float]],
    route_urls: tuple[str, ...] | list[str] = (),
) -> tuple[list[list[float]], float, float] | None:
    if not route_urls:
        return None
    payload = {
        "locations": [{"lat": lat, "lon": lon} for lat, lon in points],
        "costing": "auto",
        "units": "kilometers",
        "shape_format": "polyline6",
    }
    for url in route_urls:
        try:
            body = http_json(url, payload)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            continue
        found = trip_geometry(body)
        if found is not None:
            return found
    return None


def local_trace(
    points: list[tuple[float, float, float | None]],
    route_urls: tuple[str, ...] | list[str] = (),
) -> tuple[list[list[float]], float, float] | None:
    """Snap a GPS trace to roads. /route would invent a new path through the points."""
    if not route_urls:
        return None
    shape = []
    for lat, lon, stamp in points:
        item: dict[str, Any] = {"lat": lat, "lon": lon}
        if stamp:
            item["time"] = int(stamp)
        shape.append(item)
    payload = {
        "shape": shape,
        "costing": "auto",
        "shape_match": "map_snap",
        "units": "kilometers",
        "shape_format": "polyline6",
    }
    for url in trace_urls(route_urls):
        try:
            body = http_json(url, payload)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            continue
        found = trip_geometry(body)
        if found is not None:
            return found
    return None


def match_trace(
    points: list[tuple[float, float, float | None]],
    route_urls: tuple[str, ...] | list[str] = (),
) -> dict[str, Any] | None:
    """Map-match a trace. Returns coordinates [[lon,lat],...], meters, seconds, source — or None."""
    if len(points) < 2 or not route_urls:
        return None
    latlons = [(lat, lon) for lat, lon, _ in points]
    if not all(in_road_zone(lat, lon) for lat, lon in latlons):
        return None
    straight = straight_meters(latlons)

    def acceptable(
        found: tuple[list[list[float]], float, float] | None, source: str
    ) -> dict[str, Any] | None:
        if found is None:
            return None
        coordinates, length_m, seconds = found
        if length_m > straight * 1.8:
            return None
        blended = blend_offroad(latlons, coordinates)
        if len(blended) < 2:
            return None
        return {
            "coordinates": blended,
            "meters": length_m,
            "seconds": seconds,
            "source": source,
        }

    hit = acceptable(local_trace(points, route_urls), "trace")
    if hit is not None:
        return hit
    # /route invents a road path through the points. Don't blend against raw GPS: sparse samples
    # often sit >30 m off the graph, and blend would throw away the whole polyline.
    found = local_route(latlons, route_urls)
    if found is None:
        return None
    coordinates, length_m, seconds = found
    if length_m > straight * 1.8 or len(coordinates) < 2:
        return None
    return {
        "coordinates": coordinates,
        "meters": length_m,
        "seconds": seconds,
        "source": "route",
    }


def drive_between(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    route_urls: tuple[str, ...] | list[str] = (),
) -> dict[str, Any] | None:
    """Driving distance/time between two points via Valhalla /route."""
    if not route_urls or not (in_road_zone(lat1, lon1) and in_road_zone(lat2, lon2)):
        return None
    found = local_route([(lat1, lon1), (lat2, lon2)], route_urls)
    if found is None:
        return None
    _coords, meters, seconds = found
    return {
        "meters": meters,
        "seconds": seconds,
        "miles": meters / 1609.34,
        "minutes": seconds / 60.0,
        "source": "valhalla",
    }
