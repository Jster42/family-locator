"""Locating someone with a tracker Home Assistant already has (Google Maps, the Home Assistant app).

The idea comes from Family Map by woody4165 (github.com/VicB3C/family-map).
"""

from __future__ import annotations

import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.clan_radar.const import DOMAIN, SOURCE_OWNTRACKS

CLIENT_ID = "https://example.com/app"
GOOGLE = "device_tracker.google_maps_1234567890"
GOOGLE2 = "device_tracker.google_maps_999"


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    cr = hass.data[DOMAIN]
    for mid in ("nana", "pop"):  # the tests share one points file
        await hass.async_add_executor_job(cr.db.delete_member, mid)
    return cr


def _google(hass, entity, lat, lon, seen=None, **extra):
    attrs = {"source_type": "gps", "latitude": lat, "longitude": lon, "gps_accuracy": 20,
             "battery_level": 64, "friendly_name": "Nana's phone (Google Maps)", **extra}
    if seen:
        attrs["last_seen"] = seen
    hass.states.async_set(entity, "not_home", attrs)


async def _ws(hass, hass_ws_client, user):
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def _call(ws, **msg):
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


async def test_switch_to_google_maps_and_back(hass, hass_ws_client, hass_admin_user):
    cr = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20, seen=time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 600)))
    hass.states.async_set("person.nana", "not_home", {
        "device_trackers": ["device_tracker.clan_radar_nana", GOOGLE], "friendly_name": "Nana",
    })
    await cr.async_add_member("Nana", person="person.nana")
    ws = await _ws(hass, hass_ws_client, hass_admin_user)

    r = await _call(ws, type="clan_radar/sources", member="nana")
    assert r["success"]
    kinds = {c["id"]: c["kind"] for c in r["result"]["sources"]}
    assert kinds == {SOURCE_OWNTRACKS: "owntracks", "findmy": "findmy", GOOGLE: "google"}
    assert r["result"]["current"] == SOURCE_OWNTRACKS

    r = await _call(ws, type="clan_radar/set_source", member="nana", source=GOOGLE)
    assert r["success"], r
    info = r["result"]
    assert info["source"] == GOOGLE and info["source_kind"] == "google"
    assert info["encrypted"] is False
    assert info["last"]["lat"] == 41.40  # seeded from where Google last saw her

    # A new Google Maps report becomes a point in her trips, timed by when Google saw her there.
    seen = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 120))
    _google(hass, GOOGLE, 41.42, -82.22, seen=seen)
    await hass.async_block_till_done()
    assert cr.last["nana"]["lat"] == 41.42
    assert abs(cr.last["nana"]["tst"] - (time.time() - 120)) < 5
    assert cr.last["nana"]["batt"] == 64
    st = hass.states.get("device_tracker.clan_radar_nana")
    assert st.attributes["latitude"] == 41.42

    # Switching back to OwnTracks stops listening to Google Maps; her history stays.
    r = await _call(ws, type="clan_radar/set_source", member="nana", source=SOURCE_OWNTRACKS)
    assert r["success"]
    _google(hass, GOOGLE, 41.50, -82.30)
    await hass.async_block_till_done()
    assert cr.last["nana"]["lat"] == 41.42
    rows = await hass.async_add_executor_job(cr.db.track, "nana", 0, int(time.time()) + 60)
    assert len(rows) == 2


async def test_only_their_own_unused_trackers(hass, hass_ws_client, hass_admin_user):
    cr = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    _google(hass, GOOGLE2, 41.30, -82.10)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    hass.states.async_set("person.pop", "not_home", {"device_trackers": [GOOGLE]})
    await cr.async_add_member("Nana", person="person.nana")
    await cr.async_add_member("Pop", person="person.pop")
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    # Not one of her trackers.
    r = await _call(ws, type="clan_radar/set_source", member="nana", source=GOOGLE2)
    assert not r["success"] and r["error"]["code"] == "bad_source"
    assert (await _call(ws, type="clan_radar/set_source", member="nana", source=GOOGLE))["success"]
    # Already locating Nana, so it can't locate Pop too.
    r = await _call(ws, type="clan_radar/set_source", member="pop", source=GOOGLE)
    assert not r["success"] and r["error"]["code"] == "source_in_use"


async def test_only_admins_change_sources(hass, hass_ws_client):
    cr = await _setup(hass)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    await cr.async_add_member("Nana", person="person.nana")
    user = await hass.auth.async_create_user("Kid", group_ids=["system-users"])
    ws = await _ws(hass, hass_ws_client, user)
    r = await _call(ws, type="clan_radar/set_source", member="nana", source=GOOGLE)
    assert not r["success"] and r["error"]["code"] == "unauthorized"


async def test_owntracks_reports_ignored_while_on_another_source(hass):
    cr = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    m = await cr.async_add_member("Nana", person="person.nana")
    await cr.async_set_source("nana", GOOGLE)
    class Req:
        headers = {"User-Agent": "Owntracks-Android"}

        async def json(self):
            return [{"_type": "location", "lat": 10.0, "lon": 10.0, "tst": int(time.time())}]

    await cr._handle_location_hook(hass, m["webhook_id"], Req())
    assert cr.last["nana"]["lat"] == 41.40


async def test_crash_check_only_for_owntracks(hass):
    cr = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    await cr.async_add_member("Nana", person="person.nana")
    await cr.async_set_source("nana", GOOGLE)
    seen = []
    cr.safety.on_point = lambda *a: seen.append(a)
    _google(hass, GOOGLE, 41.41, -82.21, speed=30)
    await hass.async_block_till_done()
    assert seen == []
    assert cr.members["nana"]["mode"] != 2  # never put in OwnTracks live mode


async def test_add_person_with_google_maps_needs_no_link(hass, hass_ws_client, hass_admin_user):
    cr = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="clan_radar/add", name="Nana", person="person.nana", source=GOOGLE)
    assert r["success"], r
    assert r["result"]["invite"] is None
    assert r["result"]["member"]["source_kind"] == "google"
    assert not cr.data["invites"]
    # A tracker that isn't hers is refused, and nobody half-added is left behind.
    r = await _call(ws, type="clan_radar/add", name="Pop", person="person.nana", source=GOOGLE2)
    assert not r["success"]
    assert set(cr.members) == {"nana"}
