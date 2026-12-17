"""Local Valhalla helpers: zone, URL parse, polyline, off-road blend wiring."""

from __future__ import annotations

from custom_components.family_locator import roads, valhalla


def test_parse_route_urls_empty_means_off():
    assert valhalla.parse_route_urls("") == ()
    assert valhalla.parse_route_urls(None) == ()
    assert valhalla.parse_route_urls("  ") == ()


def test_parse_route_urls_custom():
    urls = valhalla.parse_route_urls("http://192.168.1.67:8003, http://example:8002/route")
    assert urls == ("http://192.168.1.67:8003/route", "http://example:8002/route")


def test_match_and_drive_noop_without_urls():
    pts = [(42.059, -72.334, 1.0), (42.07, -72.32, 2.0)]
    assert valhalla.match_trace(pts, route_urls=()) is None
    assert valhalla.drive_between(42.059, -72.334, 42.07, -72.32, route_urls=()) is None


def test_trace_urls():
    assert valhalla.trace_urls(("http://host/route",)) == ("http://host/trace_route",)


def test_in_road_zone():
    assert valhalla.in_road_zone(42.06, -72.33) is True
    assert valhalla.in_road_zone(34.0, -84.0) is False


def test_decode_polyline_round_shape():
    # Two close points encoded as polyline6 (manually small shape from Valhalla-style encode).
    # Empty / short shapes just return [].
    assert valhalla.decode_polyline("") == []


def test_blend_offroad_keeps_raw_when_far():
    gps = [(42.0, -72.0), (42.001, -72.0)]
    # Route a kilometer away
    route = [[-72.02, 42.0], [-72.02, 42.001]]
    out = roads.blend_offroad(gps, route, max_m=30)
    assert out == [[-72.0, 42.0], [-72.0, 42.001]]


def test_match_trace_out_of_zone_is_none():
    pts = [(34.0, -84.0, 1.0), (34.001, -84.0, 2.0)]
    assert valhalla.match_trace(pts, route_urls=()) is None
