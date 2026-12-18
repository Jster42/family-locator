"""Each person's own Home, and travel mode (#116)."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.helpers import entity_registry as er, label_registry as lr
from homeassistant.setup import async_setup_component

from custom_components.family_locator import valhalla
from custom_components.family_locator.const import DOMAIN

CARD = (Path(__file__).parent.parent / "custom_components/family_locator/frontend/family-locator.js").read_text(encoding="utf-8")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
CLIENT_ID = "https://example.com/app"
TRK = "device_tracker.family_locator_{}"


def _zone(hass, slug, name, lat, lon, radius=100):
    hass.states.async_set(f"zone.{slug}", "0", {"friendly_name": name, "latitude": lat, "longitude": lon, "radius": radius})


async def _setup(hass):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    _zone(hass, "home", "Home", 41.0, -82.0)
    _zone(hass, "gma", "Gma's house", 42.0, -83.0)
    _zone(hass, "cabin", "Cabin", 44.0, -85.0)
    return hass.data[DOMAIN]


async def _client(hass, hass_ws_client, user):
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def _call(ws, **msg):
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


async def test_home_is_the_familys_until_picked(hass):
    fl = await _setup(hass)
    m = await fl.async_add_member("Gma")
    await hass.async_block_till_done()
    assert fl.home_of(m["id"]) == "zone.home" and fl.member_info(m["id"])["home"] is None
    await fl.async_set_home(m["id"], "zone.gma")
    await hass.async_block_till_done()
    info = fl.member_info(m["id"])
    assert info["home"] == "zone.gma" and info["home_zone"] == "zone.gma" and info["travel"] is None
    assert hass.states.get(TRK.format(m["id"])).attributes["home_zone"] == "zone.gma"
    with pytest.raises(ValueError):
        await fl.async_set_home(m["id"], "zone.nowhere")
    hass.states.async_remove("zone.gma")  # the place was deleted: back to the family's Home
    assert fl.home_of(m["id"]) == "zone.home" and fl.member_info(m["id"])["home"] is None
    await fl.async_set_home(m["id"], None)
    assert "home" not in fl.members[m["id"]]


async def test_travel_mode_borrows_a_home_and_ends(hass):
    fl = await _setup(hass)
    m = await fl.async_add_member("Sam")
    await fl.async_set_home(m["id"], "zone.gma")
    now = time.time()
    await fl.async_set_travel(m["id"], "zone.cabin", now + 3600)
    await hass.async_block_till_done()
    assert fl.home_of(m["id"]) == "zone.cabin"
    assert fl.travel_of(m["id"]) == {"zone": "zone.cabin", "until": int(now + 3600)}
    attrs = hass.states.get(TRK.format(m["id"])).attributes
    assert attrs["home_zone"] == "zone.cabin" and attrs["travel_zone"] == "zone.cabin" and attrs["travel_until"]
    for bad in (now - 1, now + 15 * 86400):  # in the past, or longer than 14 days
        with pytest.raises(ValueError):
            await fl.async_set_travel(m["id"], "zone.cabin", bad)
    fl.members[m["id"]]["travel"]["until"] = now - 1  # time's up
    assert fl.home_of(m["id"]) == "zone.gma"  # straight away, before the clean-up runs
    await fl.async_housekeeping()
    await hass.async_block_till_done()
    assert "travel" not in fl.members[m["id"]] and fl.member_info(m["id"])["home"] == "zone.gma"
    assert "travel_zone" not in hass.states.get(TRK.format(m["id"])).attributes
    await fl.async_set_travel(m["id"], "zone.cabin", now + 3600)
    await fl.async_end_travel(m["id"])
    assert fl.home_of(m["id"]) == "zone.gma"


async def test_the_drive_home_goes_to_their_own_home(hass, monkeypatch):
    fl = await _setup(hass)
    m = await fl.async_add_member("Gma")
    asked = []

    async def drive(mid, p, hlat, hlon):
        asked.append((hlat, hlon))
        fl._driving_q.discard(mid)

    monkeypatch.setattr(fl, "_drive_home", drive)
    fl.last[m["id"]] = {"lat": 43.0, "lon": -84.0, "tst": int(time.time())}
    fl._maybe_drive_home(m["id"], time.time())
    await hass.async_block_till_done()
    await fl.async_set_home(m["id"], "zone.gma")  # the old drive is dropped and worked out again
    await hass.async_block_till_done()
    assert asked == [(41.0, -82.0), (42.0, -83.0)]
    fl.last[m["id"]] = {"lat": 42.0, "lon": -83.0, "tst": int(time.time())}  # at their own Home: no drive home
    fl.drive[m["id"]] = {"lat": 0, "lon": 0, "at": 0, "miles": 1, "minutes": 1}
    fl._maybe_drive_home(m["id"], time.time())
    assert m["id"] not in fl.drive


async def test_who_may_change_it(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    kid = await fl.async_add_member("Kid")
    other = await fl.async_add_member("Dad")
    sam_user = await hass.auth.async_create_user("Sam", group_ids=["system-users"])
    kid_user = await hass.auth.async_create_user("Kid", group_ids=["system-users"])
    # The card's "Mark as kid" puts the Kid label on the person.
    label = lr.async_get(hass).async_create("Kid")
    ent = er.async_get(hass).async_get_or_create("person", "person", kid["id"], suggested_object_id=kid["id"])
    er.async_get(hass).async_update_entity(ent.entity_id, labels={label.label_id})
    for m, user in ((sam, sam_user), (kid, kid_user)):
        hass.states.async_set(f"person.{m['id']}", "home", {"user_id": user.id, "device_trackers": [TRK.format(m["id"])]})
    assert fl.is_kid(kid["id"]) and not fl.is_kid(sam["id"])

    ws = await _client(hass, hass_ws_client, sam_user)
    r = await _call(ws, type="family_locator/home/set", member=sam["id"], zone="zone.gma")
    assert r["success"] and r["result"]["home_zone"] == "zone.gma"
    r = await _call(ws, type="family_locator/travel/set", member=sam["id"], zone="zone.cabin", hours=48)
    assert r["success"] and r["result"]["travel"]["zone"] == "zone.cabin"
    assert abs(r["result"]["travel"]["until"] - (time.time() + 48 * 3600)) < 60
    assert (await _call(ws, type="family_locator/travel/set", member=sam["id"], zone="zone.cabin", hours=400))["success"] is False
    assert (await _call(ws, type="family_locator/home/set", member=sam["id"], zone="zone.nowhere"))["error"]["code"] == "invalid"
    assert (await _call(ws, type="family_locator/travel/end", member=sam["id"]))["result"]["travel"] is None
    assert (await _call(ws, type="family_locator/home/set", member=other["id"], zone="zone.gma"))["error"]["code"] == "unauthorized"

    kws = await _client(hass, hass_ws_client, kid_user)
    assert (await _call(kws, type="family_locator/home/set", member=kid["id"], zone="zone.gma"))["error"]["code"] == "unauthorized"
    assert (await _call(kws, type="family_locator/travel/set", member=kid["id"], zone="zone.cabin"))["error"]["code"] == "unauthorized"

    admin = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(admin, type="family_locator/home/set", member=kid["id"], zone="zone.gma")
    assert r["success"] and fl.home_of(kid["id"]) == "zone.gma"
    r = await _call(admin, type="family_locator/travel/set", member=kid["id"], zone="zone.cabin", until=int(time.time()) + 7200)
    assert r["success"] and fl.home_of(kid["id"]) == "zone.cabin"


def _status(states: dict, pid: str, person_homes: dict | None = None) -> dict:
    """Run the card's own _statusOf for one person."""
    start = CARD.index("    _statusOf(id) {")
    end = CARD.index("    _placeHere(id) {")
    zone_at = CARD[CARD.index("    _zoneIdAt(lat, lon) {") : CARD.index("    _placeAddress(zone) {")]
    js = """
const WEB_PORTAL = false;
const tr = (s, v) => s.replace(/\\{(\\w+)\\}/g, (_, k) => (v || {})[k]);
const placeName = (st) => (st === 'home' ? 'Home' : st === 'not_home' ? 'Away' : st);
const FL_STATUS = {}, speedMs = () => null, seenAt = (s) => s.last_updated, geoCached = () => null;
const miles = (a, b, c, d) => Math.hypot(a - c, (b - d) * Math.cos(a * Math.PI / 180)) * 69.05;
class T {
""" + CARD[start:end] + zone_at + """
  _zoneName(z) { return z === 'zone.home' ? 'Home' : this._hass.states[z].attributes.friendly_name; }
  _trk(id) { return 'device_tracker.family_locator_' + id.split('.')[1]; }
  _placeHere() { return null; }
  _moveNow() { return null; }
}
const t = new T(); t._hass = { states: STATES }; t._hist = {}; t._personHomes = HOMES;
const r = t._statusOf(PID);
console.log(JSON.stringify({ status: r.status, cls: r.cls, atHome: r.atHome, travel: !!r.travel }));
""".replace("STATES", json.dumps(states)).replace("PID", json.dumps(pid)).replace("HOMES", json.dumps(person_homes or {}))
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, timeout=30).stdout)


ZONES = {
    "zone.home": {"state": "0", "attributes": {"friendly_name": "Sterner house", "latitude": 41.0, "longitude": -82.0, "radius": 100}},
    "zone.gma": {"state": "0", "attributes": {"friendly_name": "Gma's house", "latitude": 42.0, "longitude": -83.0, "radius": 100}},
    "zone.cabin": {"state": "0", "attributes": {"friendly_name": "Cabin", "latitude": 44.0, "longitude": -85.0, "radius": 100}},
}


def _person(state, lat, lon, **trk):
    return {
        **ZONES,
        "person.gma": {"state": state, "attributes": {"latitude": lat, "longitude": lon}},
        "device_tracker.family_locator_gma": {"state": state, "attributes": {"member_id": "gma", **trk}},
    }


@needs_node
@pytest.mark.parametrize(("state", "lat", "lon", "trk", "want"), [
    ("home", 41.0, -82.0, {}, ("Home", "home", True, False)),  # nobody picked a Home: as before
    ("Gma's house", 42.0, -83.0, {"home_zone": "zone.gma"}, ("Home", "home", True, False)),
    ("home", 41.0, -82.0, {"home_zone": "zone.gma"}, ("Sterner house", "zone", False, False)),  # visiting the family
    ("Cabin", 44.0, -85.0, {"home_zone": "zone.cabin", "travel_zone": "zone.cabin", "travel_until": "2999-01-01T00:00:00+00:00"},
     ("Home (Cabin)", "home", True, True)),
    ("Gma's house", 42.0, -83.0, {"home_zone": "zone.cabin", "travel_zone": "zone.cabin", "travel_until": "2999-01-01T00:00:00+00:00"},
     ("Gma's house", "zone", False, True)),
])
def test_the_card_says_home_for_their_own_home(state, lat, lon, trk, want):
    r = _status(_person(state, lat, lon, **trk), "person.gma")
    assert (r["status"], r["cls"], r["atHome"], r["travel"]) == want


def test_the_card_has_the_controls():
    assert "this._homeBoxHtml(pid)" in CARD and "k === 'travel' ? this._travelFormHtml()" in CARD
    box = CARD[CARD.index("    _homeBoxHtml(pid) {") : CARD.index("    _travelFormHtml() {")]
    assert "this._realAdmin() || (this._isOwn(pid) && !this._isKidPerson(pid) && !m.kid)" in box  # kids can't
    assert "family_locator/home/set" in CARD and "family_locator/travel/set" in CARD and "family_locator/travel/end" in CARD
    assert "has && home && !atHome" in CARD  # no "from home" chip at their own Home


async def test_a_drive_to_the_old_home_isnt_kept(hass, monkeypatch, socket_enabled):
    """Home changed while the road server was still answering for the old one."""
    fl = await _setup(hass)
    m = await fl.async_add_member("Gma")
    answers, asked = {}, []

    async def drive(_hass, _urls, _start, end):
        asked.append(end)
        await answers.setdefault(end, asyncio.get_running_loop().create_future())
        return {"miles": 5.0, "minutes": 9}

    monkeypatch.setattr(valhalla, "drive", drive)
    monkeypatch.setattr(type(fl), "valhalla_urls", property(lambda _self: ("http://192.168.1.2:8002",)))
    fl.last[m["id"]] = {"lat": 43.0, "lon": -84.0, "tst": int(time.time())}
    fl._maybe_drive_home(m["id"], time.time())
    await asyncio.sleep(0)
    assert asked == [(41.0, -82.0)]
    await fl.async_set_home(m["id"], "zone.gma")
    answers[(41.0, -82.0)].set_result(None)  # the old answer comes in late
    await asyncio.sleep(0.01)
    assert m["id"] not in fl.drive and asked == [(41.0, -82.0), (42.0, -83.0)]
    answers[(42.0, -83.0)].set_result(None)
    await hass.async_block_till_done()
    assert fl.drive[m["id"]]["miles"] == 5.0


@needs_node
def test_the_card_uses_a_persons_home_without_clan_radar():
    """Someone on the Home Assistant app only: no Clan Radar tracker, their Home comes with the member list."""
    states = {**ZONES, "person.sheila": {"state": "Gma's house", "attributes": {"latitude": 42.0, "longitude": -83.0}}}
    r = _status(states, "person.sheila", {"person.sheila": {"home": "zone.gma", "home_zone": "zone.gma", "travel": None}})
    assert (r["status"], r["cls"], r["atHome"]) == ("Home", "home", True)
    r = _status(states, "person.sheila", {"person.sheila": {"home": None, "home_zone": "zone.gma", "travel": {"zone": "zone.gma", "until": 32503680000}}})
    assert (r["status"], r["atHome"], r["travel"]) == ("Home (Gma's house)", True, True)
    assert _status(states, "person.sheila")["atHome"] is False


async def test_people_clan_radar_doesnt_track_get_a_home_too(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    sheila = await hass.auth.async_create_user("Sheila", group_ids=["system-users"])
    hass.states.async_set("person.sheila", "home", {"user_id": sheila.id, "device_trackers": ["device_tracker.pixel"]})
    hass.states.async_set("person.alan", "home", {"device_trackers": ["device_tracker.alan_iphone"]})
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(admin, type="family_locator/home/set", member="person.alan", zone="zone.gma")
    assert r["success"] and r["result"] == {"home": "zone.gma", "home_zone": "zone.gma", "travel": None}
    assert (await _call(admin, type="family_locator/home/set", member="person.nobody", zone="zone.gma"))["error"]["code"] == "not_found"

    ws = await _client(hass, hass_ws_client, sheila)
    assert (await _call(ws, type="family_locator/home/set", member="person.alan", zone="zone.cabin"))["error"]["code"] == "unauthorized"
    r = await _call(ws, type="family_locator/travel/set", member="person.sheila", zone="zone.cabin", hours=2)
    assert r["success"] and fl.home_of("person.sheila") == "zone.cabin"
    homes = (await _call(admin, type="family_locator/members"))["result"]["person_homes"]
    assert homes["person.alan"]["home_zone"] == "zone.gma" and homes["person.sheila"]["travel"]["zone"] == "zone.cabin"

    fl.data["person_homes"]["person.sheila"]["travel"]["until"] = time.time() - 1
    await fl.async_housekeeping()
    assert "person.sheila" not in fl.data["person_homes"]  # nothing left to keep
    await _call(admin, type="family_locator/home/set", member="person.alan", zone=None)
    assert fl.data["person_homes"] == {}


async def test_the_drive_home_can_go_to_their_own_home(hass, hass_ws_client, hass_admin_user, monkeypatch):
    fl = await _setup(hass)
    asked = []

    async def drive(_hass, _urls, _start, end):
        asked.append(end)
        return {"miles": 5.0, "minutes": 9}

    monkeypatch.setattr(valhalla, "drive", drive)
    monkeypatch.setattr(type(fl), "valhalla_urls", property(lambda _self: ("http://192.168.1.2:8002",)))
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    assert (await _call(admin, type="family_locator/roads/home", lat=43.0, lon=-84.0))["success"]
    assert (await _call(admin, type="family_locator/roads/home", lat=43.0, lon=-84.0, zone="zone.gma"))["success"]
    assert asked == [(41.0, -82.0), (42.0, -83.0)]


async def test_unshared_person_home_and_outage_are_not_sent_to_limited_login(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    viewer = await hass.auth.async_create_user("Viewer", group_ids=["system-users"])
    hass.states.async_set("person.viewer", "home", {"user_id": viewer.id})
    hass.states.async_set("person.other", "home", {})
    await fl.async_set_home("person.viewer", "zone.gma")
    await fl.async_set_home("person.other", "zone.cabin")
    fl.data["access"][viewer.id] = {"see": [], "history": "none", "live": False}
    fl._down["roads"] = time.time()
    ws = await _client(hass, hass_ws_client, viewer)
    info = (await _call(ws, type="family_locator/members"))["result"]
    assert set(info["person_homes"]) == {"person.viewer"}
    assert info["down"] == []
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    info = (await _call(admin, type="family_locator/members"))["result"]
    assert set(info["person_homes"]) == {"person.viewer", "person.other"}
    assert info["down"] == ["roads"]


def test_hosted_browser_home_controls_remain_disabled():
    assert "if (WEB_PORTAL || !this._flOk || !pid.startsWith('person.')) return '';" in CARD
    assert "if (WEB_PORTAL) return 'zone.home';" in CARD
    assert "if (WEB_PORTAL) return null;" in CARD
    assert "this._personHomes = WEB_PORTAL ? {}" in CARD
