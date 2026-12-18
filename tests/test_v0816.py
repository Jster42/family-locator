"""0.8.16: the map warns when the family's own road or address server is off. Nothing public stands in."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from aiohttp import web
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.setup import async_setup_component

from custom_components.family_locator import hub
from custom_components.family_locator.const import (
    CONF_GEOCODER_BACKEND,
    CONF_GEOCODER_URL,
    CONF_PRIVATE_MODE,
    CONF_VALHALLA_URLS,
    DOMAIN,
    GEOCODER_BACKEND_PHOTON,
)

CARD = (Path(__file__).parent.parent / "custom_components/family_locator/frontend/family-locator.js").read_text(encoding="utf-8")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
OFF = "http://127.0.0.1:9"  # nothing listens there


@pytest.fixture
async def own(aiohttp_server, socket_enabled):
    """A stand-in Valhalla and Photon at home. `mode` says how the road part behaves."""
    async def route(_request):
        if s.mode == "no road":
            return web.json_response({"error_code": 171}, status=400)
        return web.json_response({"trip": {"summary": {"length": 16.0934, "time": 900}}})

    async def reverse(_request):
        return web.json_response({"type": "FeatureCollection", "features": []})  # it answered: no address here

    app = web.Application()
    app.router.add_post("/route", route)
    app.router.add_get("/reverse", reverse)
    s = await aiohttp_server(app)
    s.mode = "ok"
    s.url = str(s.make_url("/")).rstrip("/")
    return s


@pytest.fixture
def public(monkeypatch):
    """What the hub asks the public road services."""
    asked = []

    class Public:
        def get(self, url, **_kw):
            asked.append(url)
            raise TimeoutError

    monkeypatch.setattr(hub, "async_get_clientsession", lambda _hass: Public())
    return asked


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """Check /status every 10 ms and call it down after 50 ms, instead of 30 s and 2 minutes."""
    monkeypatch.setattr(hub, "DOWN_PROBE_SECONDS", 0.01)
    monkeypatch.setattr(hub, "DOWN_CONFIRM_SECONDS", 0.05)


def answering(monkeypatch, fl, up=False):
    """Stand in for the /status check. Flip state["up"] to bring the server back."""
    state = {"up": up, "probes": 0}

    async def answers(_what):
        state["probes"] += 1
        return state["up"]

    monkeypatch.setattr(fl, "_answers", answers)
    return state


async def until(cond, secs=3.0):
    for _ in range(int(secs / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


async def _setup(hass, options):
    hass.config.external_url = "https://ha.example.com"
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]


@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("mode", ["off", "no road", "ok"])
async def test_down_is_noted_and_nothing_goes_public(hass, own, public, mode, private, monkeypatch):
    own.mode = mode
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF if mode == "off" else own.url, CONF_PRIVATE_MODE: private})
    answering(monkeypatch, fl, up=True)
    m = await fl.async_add_member("Sam")
    await fl._drive_home(m["id"], {"lat": 41.5, "lon": -82.5}, 41.0, -82.0)
    assert public == []
    assert ("roads" in fl._failing) is (mode == "off")  # "no road there" is an answer, not a miss
    assert fl.down_now() == []  # one miss isn't an outage yet


async def _admin_phone(hass, fl, monkeypatch):
    sent = []

    async def capture(call):
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_admin", capture)
    monkeypatch.setattr(fl, "notify_services_for", lambda uid: [{"svc": "mobile_app_admin", "name": "Admin phone"}])
    return sent


async def test_a_blip_is_not_an_outage(hass, hass_admin_user, monkeypatch, caplog):
    """A request failed, but /status answers: nobody hears about it."""
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF})
    sent = await _admin_phone(hass, fl, monkeypatch)
    state = answering(monkeypatch, fl, up=True)
    fl.note_down("roads")
    await until(lambda: not fl._failing)
    await hass.async_block_till_done()
    assert state["probes"] == 1 and sent == [] and fl.down_now() == []
    assert "isn't answering" not in caplog.text


async def test_flapping_requests_dont_flap_the_phone(hass, hass_admin_user, monkeypatch):
    """Misses with answers in between never last long enough to count."""
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF})
    sent = await _admin_phone(hass, fl, monkeypatch)
    answering(monkeypatch, fl, up=False)
    for _ in range(5):
        fl.note_down("roads")
        await asyncio.sleep(0.02)
        fl.note_up("roads")  # the next request got through
    await asyncio.sleep(0.1)
    await hass.async_block_till_done()
    assert sent == [] and fl.down_now() == [] and not fl._failing


async def test_warned_once_per_outage(hass, monkeypatch, caplog):
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF})
    monkeypatch.setattr(fl, "notify_services_for", lambda uid: [])
    state = answering(monkeypatch, fl)
    fl.note_down("roads")
    fl.note_down("roads")
    assert fl.down_now() == []
    await until(lambda: fl.down_now() == ["roads"])
    fl.note_down("roads")
    await asyncio.sleep(0.05)
    assert caplog.text.count("road server isn't answering") == 1
    assert "Nothing is sent to a public service instead" in caplog.text
    state["up"] = True
    await until(lambda: fl.down_now() == [])
    state["up"] = False
    fl.note_down("roads")
    await until(lambda: fl.down_now() == ["roads"])
    assert caplog.text.count("road server isn't answering") == 2
    fl.note_up("roads")


async def test_admins_get_one_push_per_outage(hass, hass_admin_user, hass_read_only_user, monkeypatch):
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF})
    sent, asked = [], []

    async def capture(call):
        sent.append(dict(call.data))

    def phones(user_id):
        asked.append(user_id)
        return [{"svc": "mobile_app_admin", "name": "Admin phone"}]

    hass.services.async_register("notify", "mobile_app_admin", capture)
    monkeypatch.setattr(fl, "notify_services_for", phones)
    state = answering(monkeypatch, fl)
    fl.note_down("roads")
    fl.note_down("roads")
    await until(lambda: sent)
    await asyncio.sleep(0.1)  # still down: no second push
    await hass.async_block_till_done()
    assert len(sent) == 1 and sent[0]["title"] == "Your road server isn't answering" and sent[0]["data"]["tag"] == "fl_down_roads"
    assert hass_admin_user.id in asked and hass_read_only_user.id not in asked
    state["up"] = True
    await until(lambda: len(sent) == 2)
    assert sent[1]["title"] == "Your road server is answering again" and sent[1]["data"]["tag"] == "fl_down_roads"
    fl.note_up("roads")  # already back: nothing more
    await hass.async_block_till_done()
    assert len(sent) == 2


async def test_told_once_a_phone_is_there(hass, hass_admin_user, monkeypatch):
    """Right after a restart the app's notify service may be missing: try again later instead of giving up."""
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF})
    sent, phones = [], []

    async def capture(call):
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_admin", capture)
    monkeypatch.setattr(fl, "notify_services_for", lambda uid: list(phones) if uid == hass_admin_user.id else [])
    answering(monkeypatch, fl)
    fl.note_down("roads")
    await until(lambda: "roads" in fl._tell_try)
    await hass.async_block_till_done()
    assert sent == [] and "roads" not in fl._told
    phones.append({"svc": "mobile_app_admin", "name": "Admin phone"})
    await asyncio.sleep(0.1)  # within a minute: not asked again yet
    await hass.async_block_till_done()
    assert sent == []
    fl._tell_try["roads"] = 0  # a minute later
    await until(lambda: sent)
    assert len(sent) == 1 and "roads" in fl._told
    fl.note_up("roads")


async def test_no_back_up_push_without_a_down_one(hass, monkeypatch):
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF})
    monkeypatch.setattr(fl, "notify_services_for", lambda uid: [])
    answering(monkeypatch, fl)
    fl.note_down("roads")
    await until(lambda: "roads" in fl._tell_try)
    await hass.async_block_till_done()
    tried = []
    monkeypatch.setattr(fl, "_tell_admins_down", lambda what, down: tried.append((what, down)) or asyncio.sleep(0))
    fl.note_up("roads")
    await hass.async_block_till_done()
    assert tried == [] and fl.down_now() == []


async def test_a_kid_admin_gets_no_push(hass, hass_admin_user, monkeypatch):
    fl = await _setup(hass, {CONF_GEOCODER_URL: OFF})
    hass.states.async_set("person.sam", "home", {"user_id": hass_admin_user.id})
    m = await fl.async_add_member("Sam", True)
    fl.members[m["id"]]["person"] = "person.sam"
    asked = []
    monkeypatch.setattr(fl, "notify_services_for", lambda uid: asked.append(uid) or [])
    answering(monkeypatch, fl)
    fl.note_down("geocoder")
    await until(lambda: "geocoder" in fl._tell_try)
    await hass.async_block_till_done()
    assert hass_admin_user.id not in asked
    fl.note_up("geocoder")


async def test_status_check(hass, own):
    """Any answer from /status counts (even a 404), and the address server's ?key= stays on."""
    fl = await _setup(hass, {CONF_VALHALLA_URLS: own.url, CONF_GEOCODER_URL: own.url + "/?key=abc"})
    assert await fl._answers("roads") and await fl._answers("geocoder")
    assert str(hub.status_url(own.url + "/?key=abc")).endswith("/status?key=abc")


async def test_status_check_off(hass, socket_enabled):
    fl = await _setup(hass, {CONF_VALHALLA_URLS: OFF, CONF_GEOCODER_URL: OFF})
    assert not await fl._answers("roads") and not await fl._answers("geocoder")


async def test_the_card_is_told(hass, hass_ws_client, own):
    await _setup(hass, {
        CONF_VALHALLA_URLS: OFF, CONF_GEOCODER_URL: OFF, CONF_GEOCODER_BACKEND: GEOCODER_BACKEND_PHOTON,
    })
    hass.states.async_set("zone.home", "0", {"latitude": 41.0, "longitude": -82.0})
    ws = await hass_ws_client(hass)

    async def ask(**msg):
        await ws.send_json_auto_id(msg)
        return await ws.receive_json()

    r = (await ask(type="family_locator/members"))["result"]
    assert r["down"] == []
    assert (await ask(type="family_locator/roads/match", points=[[42, -82], [42.1, -82]]))["error"]["code"] == "roads"
    assert (await ask(type="family_locator/roads/home", lat=41.5, lon=-82.5))["error"]["code"] == "roads"
    assert (await ask(type="family_locator/geocode", lat=41.0, lon=-82.0))["error"]["code"] == "geocoder_down"
    assert (await ask(type="family_locator/members"))["result"]["down"] == []  # not yet: /status gets a chance first
    for _ in range(300):
        if (down := (await ask(type="family_locator/members"))["result"]["down"]) == ["geocoder", "roads"]:
            break
        await asyncio.sleep(0.01)
    assert down == ["geocoder", "roads"]


async def test_back_up_and_no_address_isnt_down(hass, hass_ws_client, own):
    fl = await _setup(hass, {CONF_VALHALLA_URLS: own.url, CONF_GEOCODER_URL: own.url, CONF_GEOCODER_BACKEND: GEOCODER_BACKEND_PHOTON})
    hass.states.async_set("zone.home", "0", {"latitude": 41.0, "longitude": -82.0})
    fl.note_down("roads")
    fl.note_down("geocoder")
    ws = await hass_ws_client(hass)

    async def ask(**msg):
        await ws.send_json_auto_id(msg)
        return await ws.receive_json()

    assert (await ask(type="family_locator/roads/home", lat=41.5, lon=-82.5))["result"] == pytest.approx({"miles": 10, "minutes": 15})
    assert (await ask(type="family_locator/geocode", lat=41.0, lon=-82.0))["error"]["code"] == "geocoder"
    assert (await ask(type="family_locator/members"))["result"]["down"] == []
    assert fl._failing == {}


def _run_card(js_tail: str) -> dict:
    lookups = CARD[CARD.index("  /* ---------- road snapping") : CARD.index("  /* ---------- alert rules")]
    js = """
const WEB_PORTAL = false;
const asked = [], ws = [];
globalThis.fetch = async (u) => { asked.push(new URL(u).host); return { ok: true, status: 200, json: async () => ({ code: 'NoMatch' }) }; };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const mi = (a, b) => Math.hypot(a.lat - b.lat, a.lon - b.lon) * 69;
const fail = (code) => { const e = new Error('x'); e.code = code; throw e; };
""" + lookups + js_tail
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, timeout=30).stdout)


@needs_node
@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("err", ["roads", None])
@pytest.mark.parametrize("said", [[], ["roads"]])
def test_the_card_takes_clan_radars_word_and_stays_home(private, err, said):
    """Only Clan Radar says a server is down (one miss is often a blip); an answer clears it at once."""
    out = _run_card("""
setGeo(true, true, PRIVATE, async (m) => { ws.push(m.type); if (ERR) fail(ERR); return null; });
setDown(SAID);
const pts = [{ t: 1e6, lat: 41, lon: -82 }, { t: 2e6, lat: 41.1, lon: -82.1 }];
(async () => {
  await snapTrip({ t0: 1e6, t1: 2e6, pts, to: pts[1], maxMph: 40 }).catch(() => null);
  await driveHome(41.1, -82.1, 41, -82).catch(() => null);
  console.log(JSON.stringify({ asked, down: isDown('roads') }));
})();
""".replace("PRIVATE", json.dumps(private)).replace("ERR", json.dumps(err)).replace("SAID", json.dumps(said)))
    assert out["asked"] == []
    assert out["down"] is (bool(said) and err == "roads")


@needs_node
@pytest.mark.parametrize("err", ["geocoder_down", "geocoder"])
@pytest.mark.parametrize("said", [[], ["geocoder"]])
def test_the_card_and_the_address_server(err, said):
    out = _run_card("""
setGeo(true, false, false, async (m) => { ws.push(m.type); fail(ERR); });
setDown(SAID);
(async () => {
  await reverseGeo(41, -82);
  console.log(JSON.stringify({ asked, ws, down: isDown('geocoder') }));
})();
""".replace("ERR", json.dumps(err)).replace("SAID", json.dumps(said)))
    assert out["asked"] == [] and out["ws"] == ["family_locator/geocode"]
    assert out["down"] is (bool(said) and err == "geocoder_down")


def test_the_map_says_so():
    assert "this._downBanner() + this._updateBanner()" in CARD
    assert "for (const [b, s] of this._downNotes())" in CARD
    notes = CARD[CARD.index("    _downNotes() {") : CARD.index("    _downBanner() {")]
    assert "if (WEB_PORTAL || !this._isAdmin()) return out;" in notes  # admins only: they're the ones who can fix it
    assert CARD.count("setDown(r.down)") == 1
