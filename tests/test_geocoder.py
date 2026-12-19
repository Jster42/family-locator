"""Your own address lookup server (#78): lookups go through Home Assistant to it, and nowhere else."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from aiohttp import web
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import (
    CONF_GEOCODER_BACKEND,
    CONF_GEOCODER_URL,
    DOMAIN,
    GEOCODER_BACKEND_PHOTON,
)
from custom_components.family_locator.geocoder import (
    GeocoderError,
    _photon_feature_to_nominatim,
    clean_geocoder_backend,
    clean_geocoder_url,
    reverse,
    search,
)

CARD = Path(__file__).parents[1] / "custom_components/family_locator/frontend/family-locator.js"
ADDRESS = {"address": {"house_number": "12", "road": "Maple Street", "city": "Exampleville"}}


@pytest.mark.parametrize(("typed", "kept"), [
    ("http://local-geocoder:8080/reverse", "http://local-geocoder:8080"),
    ("http://local-geocoder:8080/", "http://local-geocoder:8080"),
    ("192.168.1.10:8080", "http://192.168.1.10:8080"),
    ("https://geo.example.com/nominatim/search", "https://geo.example.com/nominatim"),
    ("https://geo.example.com/v1/reverse?key=abc", "https://geo.example.com/v1?key=abc"),
    ("http://[fd00::1]:8080/reverse", "http://[fd00::1]:8080"),
    ("http://192.168.1.10:2322/api", "http://192.168.1.10:2322"),
    ("ftp://geo.example.com", None),
    ("http://", None),
    ("http://geo:99999999", None),
    ("", None),
])
def test_address_is_tidied(typed, kept):
    assert clean_geocoder_url(typed) == kept


@pytest.mark.parametrize(("typed", "kept"), [
    ("photon", "photon"),
    ("PHOTON", "photon"),
    ("nominatim", "nominatim"),
    ("", "nominatim"),
    ("nope", "nominatim"),
])
def test_backend_is_tidied(typed, kept):
    assert clean_geocoder_backend(typed) == kept


def test_photon_feature_maps_like_nominatim():
    feat = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-82.65432, 41.12345]},
        "properties": {
            "name": "Maple Diner",
            "street": "Maple Street",
            "housenumber": "12",
            "city": "Exampleville",
            "state": "OH",
            "postcode": "44000",
            "country": "United States",
            "countrycode": "US",
            "osm_key": "amenity",
            "osm_value": "restaurant",
        },
    }
    j = _photon_feature_to_nominatim(feat)
    assert j["lat"] == 41.12345 and j["lon"] == -82.65432
    assert j["address"]["house_number"] == "12" and j["address"]["road"] == "Maple Street"
    assert j["address"]["city"] == "Exampleville" and j["address"]["country_code"] == "us"
    assert j["name"] == "Maple Diner" and j["category"] == "amenity"
    assert "Maple Street" in j["display_name"]


@pytest.fixture
async def server(aiohttp_server, socket_enabled):
    """A stand-in Nominatim that remembers what it was asked."""
    asked: list[web.Request] = []

    async def _reverse(request):
        asked.append(request)
        return web.json_response(ADDRESS)

    async def _search(request):
        asked.append(request)
        return web.json_response([{"display_name": "Maple Street", "lat": "41.1", "lon": "-82.1"}] * 9)

    async def _moved(request):
        raise web.HTTPFound("/reverse")

    async def _text(request):
        return web.Response(text="not json")

    async def _photon_reverse(request):
        asked.append(request)
        return web.json_response({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-82.1, 41.1]},
                "properties": {
                    "street": "Maple Street",
                    "housenumber": "12",
                    "city": "Exampleville",
                    "countrycode": "US",
                },
            }],
        })

    async def _photon_api(request):
        asked.append(request)
        return web.json_response({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-82.1, 41.1]},
                "properties": {"name": "Maple Street", "city": "Exampleville"},
            }] * 9,
        })

    app = web.Application()
    app.router.add_get("/reverse", _reverse)
    app.router.add_get("/search", _search)
    app.router.add_get("/moved/reverse", _moved)
    app.router.add_get("/text/reverse", _text)
    app.router.add_get("/photon/reverse", _photon_reverse)
    app.router.add_get("/photon/api", _photon_api)
    s = await aiohttp_server(app)
    s.asked = asked
    return s


async def test_reverse_and_search(hass: HomeAssistant, server):
    base = str(server.make_url("/")).rstrip("/")
    assert await reverse(hass, base + "?key=abc", 41.123456, -82.654321) == ADDRESS
    q = server.asked[-1].query
    assert q["lat"] == "41.12346" and q["lon"] == "-82.65432" and q["format"] == "jsonv2" and q["key"] == "abc"
    assert len(await search(hass, base, "Maple & 1st", "US")) == 5
    q = server.asked[-1].query
    assert q["q"] == "Maple & 1st" and q["countrycodes"] == "us"


async def test_photon_reverse_and_search(hass: HomeAssistant, server):
    base = str(server.make_url("/photon")).rstrip("/")
    j = await reverse(hass, base, 41.123456, -82.654321, backend=GEOCODER_BACKEND_PHOTON)
    assert j["address"]["road"] == "Maple Street" and j["address"]["house_number"] == "12"
    assert "format" not in server.asked[-1].query
    found = await search(hass, base, "Maple", backend=GEOCODER_BACKEND_PHOTON)
    assert len(found) == 5 and found[0]["name"] == "Maple Street"
    assert server.asked[-1].path.endswith("/api")


@pytest.mark.parametrize("path", ["/moved", "/text", "/missing"])
async def test_bad_answers_dont_leak_the_address(hass, server, path):
    base = str(server.make_url(path)) + "?key=secret"
    with pytest.raises(GeocoderError) as err:
        await reverse(hass, base, 41.0, -82.0)
    assert "secret" not in str(err.value) and "41" not in str(err.value)
    assert not server.asked  # a redirect isn't followed


async def _entry(hass, options):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_the_card_asks_home_assistant(hass, hass_ws_client, server):
    base = str(server.make_url("/")).rstrip("/")
    await _entry(hass, {CONF_GEOCODER_URL: base + "?key=secret"})
    ws = await hass_ws_client(hass)

    async def ask(**msg):
        await ws.send_json_auto_id(msg)
        return await ws.receive_json()

    r = await ask(type="family_locator/members")
    assert r["result"]["own_geocoder"] is True and "secret" not in str(r)  # the card never gets the address
    assert (await ask(type="family_locator/geocode", lat=41.0, lon=-82.0))["result"]["result"] == ADDRESS
    assert len((await ask(type="family_locator/geocode", q="Maple"))["result"]["result"]) == 5
    assert (await ask(type="family_locator/geocode", lat=41.0))["success"] is False
    assert (await ask(type="family_locator/geocode", lat=941.0, lon=0))["success"] is False


async def test_off_by_default(hass, hass_ws_client):
    await _entry(hass, {})
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "family_locator/members"})
    assert (await ws.receive_json())["result"]["own_geocoder"] is False
    await ws.send_json_auto_id({"type": "family_locator/geocode", "q": "Main St"})
    assert (await ws.receive_json())["error"]["code"] == "not_set"


async def test_options_form(hass):
    entry = await _entry(hass, {})
    base = {"retention_days": 30, "move_speed_mph": 15, "crash_check": True, "speeding_mph": 80}
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] == "menu"
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "settings"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {**base, CONF_GEOCODER_URL: "ftp://nope"})
    assert r["errors"] == {CONF_GEOCODER_URL: "bad_geocoder"}
    r = await hass.config_entries.options.async_configure(r["flow_id"], {**base, CONF_GEOCODER_URL: "http://geo:8080/reverse", CONF_GEOCODER_BACKEND: "photon"})
    assert r["type"] == "create_entry" and r["data"][CONF_GEOCODER_URL] == "http://geo:8080"
    assert r["data"][CONF_GEOCODER_BACKEND] == "photon"
    await hass.async_block_till_done()


async def test_the_card_asks_home_assistant_via_photon(hass, hass_ws_client, server):
    base = str(server.make_url("/photon")).rstrip("/")
    await _entry(hass, {CONF_GEOCODER_URL: base, CONF_GEOCODER_BACKEND: GEOCODER_BACKEND_PHOTON})
    ws = await hass_ws_client(hass)

    async def ask(**msg):
        await ws.send_json_auto_id(msg)
        return await ws.receive_json()

    r = await ask(type="family_locator/geocode", lat=41.0, lon=-82.0)
    assert r["result"]["result"]["address"]["road"] == "Maple Street"
    r = await ask(type="family_locator/geocode", q="Maple")
    assert len(r["result"]["result"]) == 5


def test_the_card_waits_before_using_the_public_service():
    """Where someone is goes to Home Assistant only. The typed search waits for geoReady and the own server comes first."""
    src = CARD.read_text(encoding="utf-8")
    rev = src[src.index("function reverseGeo") : src.index("/* ---------- alert rules")]
    assert re.search(r"geoReady\.then.*?if \(geoOwn\).*?geoWS\(ask\)", rev, re.S) and "fetch(" not in rev
    find = src[src.index("async _placeSearch()") : src.index("async _act(act, el)")]
    assert re.search(r"await geoReady;\s*if \(geoOwn\) .*?else if \(privateMode\).*?else \{\s*const r = await fetch\('https://nominatim", find, re.S)
    assert src.count("nominatim.openstreetmap.org") == 1
