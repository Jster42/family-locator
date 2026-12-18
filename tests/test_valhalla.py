"""The family's own road server (#100, #106): trips and the drive home come from it, and never from a public one."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from aiohttp import web
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.setup import async_setup_component

from custom_components.family_locator import hub, valhalla, import_otr
from custom_components.family_locator.const import CONF_PRIVATE_MODE, CONF_RECORDER_URL, CONF_VALHALLA_URLS, DOMAIN

CARD = (Path(__file__).parent.parent / "custom_components/family_locator/frontend/family-locator.js").read_text(encoding="utf-8")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

# A made-up drive with one corner, and what a real Valhalla 3.9 answered for it.
TRIP = [(41.40005, -82.2), (41.40005, -82.19), (41.40005, -82.176), (41.4045, -82.17605), (41.411, -82.17595)]
ANSWER = json.loads(r"""{"units": "kilometers", "shape": "_kz}mA~zax{C?_mV?_mVoqP?_|B?", "edges": [{"end_shape_index": 1, "begin_shape_index": 0}, {"end_shape_index": 2, "begin_shape_index": 1}, {"end_shape_index": 3, "begin_shape_index": 2}, {"end_shape_index": 4, "begin_shape_index": 3}], "matched_points": [{"lon": -82.2, "lat": 41.4, "type": "matched", "edge_index": 0, "distance_from_trace_point": 5.52835}, {"lon": -82.19, "lat": 41.4, "type": "matched", "edge_index": 0, "distance_from_trace_point": 5.52835}, {"lon": -82.176, "lat": 41.40005, "type": "matched", "edge_index": 2, "distance_from_trace_point": 0.0}, {"lon": -82.176, "lat": 41.4045, "type": "matched", "edge_index": 2, "distance_from_trace_point": 4.146589}, {"lon": -82.176, "lat": 41.411, "type": "matched", "edge_index": 3, "distance_from_trace_point": 4.146174}]}""")


@pytest.mark.parametrize(("typed", "kept"), [
    ("192.168.1.10:8002", "http://192.168.1.10:8002"),
    ("http://192.168.1.10:8002/route, http://valhalla.local:8002/", "http://192.168.1.10:8002, http://valhalla.local:8002"),
    ("http://ce284df8-valhalla:8002/trace_route", "http://ce284df8-valhalla:8002"),
    ("http://[fd00::1]:8002", "http://[fd00::1]:8002"),
    ("http://100.100.1.2:8002", "http://100.100.1.2:8002"),  # Tailscale
    ("", ""),
    ("https://valhalla1.openstreetmap.de", None),
    ("http://8.8.8.8:8002", None),
    ("http://134744072", None),  # 8.8.8.8 written as one number
    ("http://0x08080808", None),
    ("http://192.168.1.10.example.com", None),
    ("http://192.168.1.10@example.com", None),
    ("http://192.168.1.10:8002, https://example.com", None),
    ("ftp://192.168.1.10", None),
])
def test_only_addresses_at_home(typed, kept):
    assert valhalla.clean_urls(typed) == kept


def test_the_line_follows_the_road():
    line, total, off = valhalla.follow_roads(TRIP, ANSWER)
    assert off == 0 and 3000 < total < 3400
    assert any(abs(a - 41.4) < 1e-5 and abs(b + 82.176) < 1e-5 for a, b in line)  # it goes round the corner


def test_off_road_stays_as_recorded():
    field = [(41.4045, -82.1755), (41.4055, -82.1745)]
    pts = [*TRIP[:3], *field]
    answer = {**ANSWER, "matched_points": [*ANSWER["matched_points"][:3], {"type": "unmatched"}, {"type": "unmatched"}]}
    line, _total, off = valhalla.follow_roads(pts, answer)
    assert line[-2:] == field and off == pytest.approx(sum(valhalla.meters(a, b) for a, b in zip(pts[2:], pts[3:])))


def test_a_far_road_or_a_gap_isnt_used():
    far = [{**m, "distance_from_trace_point": 35} for m in ANSWER["matched_points"]]
    assert valhalla.follow_roads(TRIP, {**ANSWER, "matched_points": far})[0] == TRIP
    gap = [{**m, "begin_route_discontinuity": True} for m in ANSWER["matched_points"]]
    assert valhalla.follow_roads(TRIP, {**ANSWER, "matched_points": gap})[0] == TRIP
    assert valhalla.follow_roads(TRIP, None)[0] == TRIP


def test_long_trips_go_in_parts():
    pts = [(41.0 + i * 0.01, -82.0) for i in range(450)]
    parts = valhalla._chunks(pts)
    assert all(a[-1] == b[0] for a, b in zip(parts, parts[1:])) and [p for c in parts for p in c[:-1]] + [pts[-1]] == pts
    assert all(sum(valhalla.meters(a, b) for a, b in zip(c, c[1:])) <= valhalla.CHUNK_METERS for c in parts)


@pytest.fixture
async def server(aiohttp_server, socket_enabled):
    """A stand-in Valhalla and OwnTracks Recorder. `mode` says how it behaves."""
    async def answer(request):
        body = await request.json()
        s.asked.append((request.path, body))
        if s.mode == "moved":
            raise web.HTTPTemporaryRedirect("/elsewhere")
        if s.mode == "no road":
            return web.json_response({"error_code": 171}, status=400)
        if s.mode == "broken":
            return web.Response(text="<html>")
        if s.mode == "slow":  # a big answer arrives in pieces (#119)
            text = json.dumps(ANSWER).encode()
            r = web.StreamResponse(headers={"Content-Type": "application/json"})
            await r.prepare(request)
            await r.write(text[:40])
            await asyncio.sleep(0.05)
            await r.write(text[40:])
            await r.write_eof()
            return r
        if request.path == "/route":
            return web.json_response({"trip": {"summary": {"length": 16.0934, "time": 900}}})
        return web.json_response(ANSWER if len(body["shape"]) == len(TRIP) else {})

    async def elsewhere(request):
        s.leaked.append(request.path)
        return web.json_response({})

    async def devices(request):
        return web.json_response({"results": ["phone"] if request.query["user"] == "sam" else []})

    now = int(time.time())  # Recorder history stays fixed across repeat imports

    async def locations(_request):
        rows = [{"tst": now - 86400 * d, "lat": 41.0, "lon": -82.0, "acc": 10, "vel": 5, "t": "u"} for d in (1, 2, 50)]
        rows += [{"tst": now - 5, "lat": 41.0, "lon": -82.0, "acc": 900}, {"tst": now - 6, "lat": "x", "lon": 1}, "junk"]
        return web.json_response({"data": rows})

    app = web.Application()
    for path in ("/trace_attributes", "/route"):
        app.router.add_post(path, answer)
    app.router.add_post("/elsewhere", elsewhere)
    app.router.add_get("/api/0/list", devices)
    app.router.add_get("/api/0/locations", locations)
    s = await aiohttp_server(app)
    s.mode, s.asked, s.leaked = "ok", [], []
    s.url = str(s.make_url("/")).rstrip("/")
    return s


async def _setup(hass, options):
    hass.config.external_url = "https://ha.example.com"
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]


@pytest.fixture
def public(monkeypatch):
    """Anything the hub itself asks on the internet. It must stay empty once a road server is set."""
    asked = []

    class Public:
        def get(self, url, **_kw):
            asked.append(url)
            raise TimeoutError

    monkeypatch.setattr(hub, "async_get_clientsession", lambda _hass: Public())
    return asked


@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("mode", ["ok", "no road", "broken", "moved", "off"])
async def test_drive_home_never_goes_public(hass, server, public, mode, private):
    server.mode = mode
    fl = await _setup(hass, {CONF_VALHALLA_URLS: "http://127.0.0.1:9" if mode == "off" else server.url, CONF_PRIVATE_MODE: private})
    m = await fl.async_add_member("Sam")
    hass.states.async_set("zone.home", "0", {"latitude": 41.0, "longitude": -82.0, "radius": 100})
    fl.last[m["id"]] = {"lat": 41.5, "lon": -82.5, "tst": int(time.time())}
    fl.drive[m["id"]] = {"lat": 40.0, "lon": -80.0, "at": 0, "miles": 1, "minutes": 1}  # from somewhere else
    fl._maybe_drive_home(m["id"], time.time())
    await hass.async_block_till_done()
    assert not public and not server.leaked
    got = fl.drive.get(m["id"])
    assert (got and (got["miles"], got["minutes"])) == ((10.0, 15) if mode == "ok" else None)


async def test_the_public_one_is_still_the_default(hass, public):
    fl = await _setup(hass, {})
    m = await fl.async_add_member("Sam")
    await fl._drive_home(m["id"], {"lat": 41.5, "lon": -82.5}, 41.0, -82.0)
    assert len(public) == 2


async def test_the_card_asks_home_assistant(hass, hass_ws_client, server, public):
    await _setup(hass, {CONF_VALHALLA_URLS: f"http://127.0.0.1:9, {server.url}"})  # the second one answers
    hass.states.async_set("zone.home", "0", {"latitude": 41.0, "longitude": -82.0})
    ws = await hass_ws_client(hass)

    async def ask(**msg):
        await ws.send_json_auto_id(msg)
        return await ws.receive_json()

    r = await ask(type="family_locator/members")
    assert r["result"]["own_roads"] is True and server.url not in str(r)
    r = (await ask(type="family_locator/roads/match", points=[list(p) for p in TRIP], foot=True))["result"]
    assert r["offroad_miles"] == 0 and r["miles"] > 1.8 and r["coordinates"][0] == pytest.approx([-82.2, 41.4], abs=1e-4)
    assert server.asked[-1][1]["costing"] == "pedestrian"
    assert (await ask(type="family_locator/roads/home", lat=41.5, lon=-82.5))["result"] == pytest.approx({"miles": 10, "minutes": 15})
    server.mode = "no road"
    assert (await ask(type="family_locator/roads/match", points=[[42, -82], [42.1, -82]]))["result"] is None
    server.mode = "moved"
    assert (await ask(type="family_locator/roads/match", points=[[42, -82], [42.1, -82]]))["error"]["code"] == "roads"
    assert (await ask(type="family_locator/roads/match", points=[[142, -82], [42.1, -82]]))["success"] is False
    assert not public and not server.leaked


async def test_an_answer_in_pieces_is_read_whole(hass, server):
    fl = await _setup(hass, {CONF_VALHALLA_URLS: server.url})
    server.mode = "slow"
    got = await valhalla.match(hass, fl.valhalla_urls, TRIP)
    assert got and got["offroad_miles"] == 0 and got["miles"] > 1.8


async def test_configure_refuses_the_internet(hass):
    fl = await _setup(hass, {})
    base = {"retention_days": 30, "move_speed_mph": 15, "crash_check": True, "speeding_mph": 80}
    r = await hass.config_entries.options.async_init(fl.entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "settings"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {
        **base, CONF_VALHALLA_URLS: "https://valhalla1.openstreetmap.de", CONF_RECORDER_URL: "https://example.com",
    })
    assert r["errors"] == {CONF_VALHALLA_URLS: "not_home", CONF_RECORDER_URL: "not_home"}
    r = await hass.config_entries.options.async_configure(r["flow_id"], {
        **base, CONF_VALHALLA_URLS: "192.168.1.10:8002/route", CONF_RECORDER_URL: "192.168.1.10:8083/",
    })
    assert r["data"][CONF_VALHALLA_URLS] == "http://192.168.1.10:8002" and r["data"][CONF_RECORDER_URL] == "http://192.168.1.10:8083"
    await hass.async_block_till_done()


async def test_import_from_the_recorder(hass, server, hass_read_only_user):
    from homeassistant.core import Context

    fl = await _setup(hass, {CONF_RECORDER_URL: server.url, "retention_days": 30})
    m = await fl.async_add_member("Sam")

    async def run(context=None, **data):
        return await hass.services.async_call(
            DOMAIN, "import_owntracks", {"member": m["id"], **data}, blocking=True, return_response=True, context=context,
        )

    assert await run() == {"found": 2, "added": 2}  # the 50-day-old one is past how long history is kept
    assert await run(days=3650) == {"found": 2, "added": 0}
    with pytest.raises(HomeAssistantError, match="nothing for the user"):
        await run(user="nobody")
    with pytest.raises(Unauthorized):
        await run(context=Context(user_id=hass_read_only_user.id))
    hass.config_entries.async_update_entry(fl.entry, options={})
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError, match="No OwnTracks Recorder"):
        await run()


@needs_node
@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("portal", [False, True])
@pytest.mark.parametrize("server_answer", ["{ coordinates: [[-82, 41], [-82.1, 41.1]], miles: 9, offroad_miles: 0, minutes: 12 }", "null", "undefined", "FAIL"])
def test_the_card_never_goes_public(server_answer, private, portal):
    """The card's real lookup code with a road server set, whatever that server does."""
    lookups = CARD[CARD.index("  /* ---------- road snapping") : CARD.index("  /* ---------- alert rules")]
    js = ("""
const WEB_PORTAL = IS_BROWSER;
const asked = [], ws = [];
globalThis.fetch = async (u) => { asked.push(u); throw new Error('x'); };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const mi = (a, b) => Math.hypot(a.lat - b.lat, a.lon - b.lon) * 69;
""" + lookups + """
setGeo(true, true, PRIVATE, async (m) => { ws.push(m.type); if ('ANSWER' === 'FAIL') throw new Error('off'); return ANSWER; });
const pts = [{ t: 1e6, lat: 41, lon: -82 }, { t: 2e6, lat: 41.1, lon: -82.1 }];
(async () => {
  const trip = await snapTrip({ t0: 1e6, t1: 2e6, pts, to: pts[1], maxMph: 40 });
  const home = await driveHome(41.1, -82.1, 41, -82).catch(() => null);
  await snapQueued(() => fetch('late')).catch(() => {});
  console.log(JSON.stringify({ asked, ws, trip: trip && trip.miles, home: home && home.min }));
})();
""").replace("IS_BROWSER", json.dumps(portal)).replace("PRIVATE", json.dumps(private)).replace("'ANSWER'", "'FAIL'" if server_answer == "FAIL" else "''").replace("ANSWER", "0" if server_answer == "FAIL" else server_answer)
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert out["asked"] == []
    if portal:
        assert out["ws"] == [] and out["trip"] is None and out["home"] is None
        return
    assert out["ws"] == ["family_locator/roads/match", "family_locator/roads/home"]
    assert (out["trip"], out["home"]) == ((9, 12) if "miles" in server_answer else (None, None))


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_recorder_bad_numbers(bad):
    assert import_otr.point_from_recorder({"lat": 41, "lon": -82, "tst": bad}, 100) is None
    row = import_otr.point_from_recorder({"lat": 41, "lon": -82, "tst": 99, "batt": bad}, 100)
    assert row["batt"] is None


async def test_import_rejects_member_removed_during_fetch(hass, server, monkeypatch):
    fl = await _setup(hass, {CONF_RECORDER_URL: server.url})
    m = await fl.async_add_member("Sam")
    mid = m["id"]

    async def delayed(*args):
        await fl.async_remove_member(mid)
        return []

    monkeypatch.setattr(import_otr, "fetch_points", delayed)
    with pytest.raises(import_otr.RecorderError, match="removed"):
        await fl.async_import_owntracks(mid)
