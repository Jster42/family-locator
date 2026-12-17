"""Road-match helpers: keep raw GPS when the phone was clearly off the road.

Same rules as Family Places / the card: farther than 30 m from the matched road means
off-road / trail, so that stretch stays on the phone's path.
"""

from __future__ import annotations

import math

OFFROAD_M = 30.0


def meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    mean_lat = math.radians((lat1 + lat2) / 2)
    dlat = (lat2 - lat1) * 111320
    dlon = (lon2 - lon1) * 111320 * math.cos(mean_lat)
    return math.hypot(dlat, dlon)


def point_to_segment_m(
    lat: float, lon: float, a_lon: float, a_lat: float, b_lon: float, b_lat: float
) -> float:
    """Shortest distance from a GPS point to one polyline segment (meters)."""
    mean_lat = math.radians((lat + a_lat + b_lat) / 3)
    scale_x = 111320 * math.cos(mean_lat)
    ax = (a_lon - lon) * scale_x
    ay = (a_lat - lat) * 111320
    bx = (b_lon - lon) * scale_x
    by = (b_lat - lat) * 111320
    dx = bx - ax
    dy = by - ay
    if dx == 0 and dy == 0:
        return math.hypot(ax, ay)
    t = max(0.0, min(1.0, (-ax * dx - ay * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + t * dx, ay + t * dy)


def nearest_on_route(lat: float, lon: float, route: list[list[float]]) -> tuple[float, int]:
    """Meters to the nearest point on ``route`` ([[lon, lat], ...]) and the nearest vertex index."""
    if not route:
        return float("inf"), 0
    best = float("inf")
    best_i = 0
    for index, pair in enumerate(route):
        dist = meters(lat, lon, pair[1], pair[0])
        if dist < best:
            best = dist
            best_i = index
    for index in range(len(route) - 1):
        a_lon, a_lat = route[index]
        b_lon, b_lat = route[index + 1]
        dist = point_to_segment_m(lat, lon, a_lon, a_lat, b_lon, b_lat)
        if dist < best:
            best = dist
            best_i = index if meters(lat, lon, a_lat, a_lon) <= meters(lat, lon, b_lat, b_lon) else index + 1
    return best, best_i


def blend_offroad(
    gps: list[tuple[float, float]],
    route: list[list[float]],
    max_m: float = OFFROAD_M,
) -> list[list[float]]:
    """Mix road geometry with raw GPS.

    A GPS fix counts as on-road only when the matcher put a road within ``max_m``.
    On-road hops follow the matched polyline; off-road hops keep the phone's path.
    """
    if len(gps) < 2 or len(route) < 2:
        return route
    nearest = [nearest_on_route(lat, lon, route) for lat, lon in gps]
    on_road = [dist <= max_m for dist, _index in nearest]
    if all(on_road):
        return route
    if not any(on_road):
        return [[lon, lat] for lat, lon in gps]

    out: list[list[float]] = []

    def add(lon: float, lat: float) -> None:
        if out and abs(out[-1][0] - lon) < 1e-7 and abs(out[-1][1] - lat) < 1e-7:
            return
        out.append([lon, lat])

    add(gps[0][1], gps[0][0])
    for index in range(len(gps) - 1):
        next_lat, next_lon = gps[index + 1]
        if on_road[index] and on_road[index + 1]:
            a = nearest[index][1]
            b = nearest[index + 1][1]
            lo, hi = (a, b) if a <= b else (b, a)
            for pair in route[lo : hi + 1]:
                add(pair[0], pair[1])
            add(next_lon, next_lat)
        else:
            add(next_lon, next_lat)
    return out if len(out) >= 2 else route


def straight_meters(points: list[tuple[float, float]]) -> float:
    total = 0.0
    for (lat1, lon1), (lat2, lon2) in zip(points, points[1:]):
        total += meters(lat1, lon1, lat2, lon2)
    return total
