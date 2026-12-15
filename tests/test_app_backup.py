"""0.9.0: the Home Assistant app as OwnTracks' backup."""

from __future__ import annotations

import time

import pytest

from homeassistant.helpers import entity_registry as er

from tests.test_sources import _call, _setup, _ws

APP = "device_tracker.the_goat"


async def _jake(hass, os_name="ios"):
    fl = await _setup(hass)
    await hass.async_add_executor_job(fl.db.delete_member, "jake")
    er.async_get(hass).async_get_or_create("device_tracker", "mobile_app", "jake_iphone", suggested_object_id="the_goat")
    hass.states.async_set(APP, "not_home", {"source_type": "gps", "latitude": 41.40, "longitude": -82.20, "gps_accuracy": 8})
    hass.states.async_set("person.jake", "not_home", {"device_trackers": ["device_tracker.family_locator_jake", APP], "friendly_name": "Jake"})
    await fl.async_add_member("Jake", person="person.jake")
    sent = []
    hass.services.async_register("notify", "mobile_app_the_goat", lambda call: sent.append(dict(call.data)))
    fl._app_target = lambda trk: ("mobile_app_the_goat", os_name)
    return fl, sent


async def _ot(fl, ago, lat=41.40, lon=-82.20):
    await fl._add_point("jake", {"_type": "location", "tst": int(time.time() - ago), "lat": lat, "lon": lon, "t": "u"})


def _app(hass, lat, lon):
    hass.states.async_set(APP, "not_home", {"source_type": "gps", "latitude": lat, "longitude": lon, "gps_accuracy": 8, "speed": 12})


async def test_turn_on_from_the_card(hass, hass_ws_client, hass_admin_user):
    fl, _sent = await _jake(hass)
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="family_locator/set_app_backup", member="jake", tracker=APP)
    assert r["success"], r
    assert r["result"]["app_backup"] == APP
    r = await _call(ws, type="family_locator/sources", member="jake")
    assert r["result"]["app_backup"] == APP
    r = await _call(ws, type="family_locator/set_app_backup", member="jake", tracker="device_tracker.someone_else")
    assert not r["success"]
    r = await _call(ws, type="family_locator/set_app_backup", member="jake", tracker=None)
    assert r["success"] and r["result"]["app_backup"] is None


async def test_fills_in_and_switches_gps_on_when_owntracks_is_quiet(hass):
    fl, sent = await _jake(hass)
    await fl.async_set_app_backup("jake", APP)
    await _ot(fl, 20 * 60)                 # OwnTracks last heard 20 minutes ago, at home
    _app(hass, 41.43, -82.20)              # the app puts him ~3 km away
    await hass.async_block_till_done()
    assert fl.last["jake"]["lat"] == 41.43 and fl.last["jake"]["trig"] == "tracker"
    assert "jake" in fl._app_active
    assert [s["message"] for s in sent] == ["request_location_update"]
    assert fl.member_info("jake")["app_backup_active"] is True


async def test_android_gets_high_accuracy_on_then_off_when_owntracks_is_back(hass):
    fl, sent = await _jake(hass, os_name="android")
    await fl.async_set_app_backup("jake", APP)
    await _ot(fl, 20 * 60)
    _app(hass, 41.43, -82.20)
    await hass.async_block_till_done()
    assert sent[0] == {"message": "command_high_accuracy_mode", "data": {"command": "turn_on"}}
    assert sent[1]["message"] == "request_location_update"
    await _ot(fl, -1, 41.431, -82.20)      # OwnTracks reports again
    await hass.async_block_till_done()
    assert "jake" not in fl._app_active
    assert sent[-1] == {"message": "command_high_accuracy_mode", "data": {"command": "turn_off"}}


async def test_ignored_while_owntracks_is_reporting(hass):
    fl, sent = await _jake(hass)
    await fl.async_set_app_backup("jake", APP)
    await _ot(fl, 60)
    _app(hass, 41.43, -82.20)
    await hass.async_block_till_done()
    assert fl.last["jake"]["trig"] != "tracker" and not sent and "jake" not in fl._app_active


async def test_no_backup_chosen_does_nothing(hass):
    fl, sent = await _jake(hass)
    await _ot(fl, 20 * 60)
    _app(hass, 41.43, -82.20)
    await hass.async_block_till_done()
    assert fl.last["jake"]["trig"] != "tracker" and not sent


async def test_owntracks_not_answering_starts_it_and_keeps_asking(hass):
    fl, sent = await _jake(hass)
    await fl.async_set_app_backup("jake", APP)
    await _ot(fl, 40 * 60)
    now = time.time()
    fl._unreachable["jake"] = now - 60      # woken and didn't answer
    fl._maybe_app_backup("jake", fl.members["jake"], now)
    await hass.async_block_till_done()
    assert "jake" in fl._app_active and len(sent) == 1
    fl._maybe_app_backup("jake", fl.members["jake"], now + 60)       # too soon to ask again
    fl._maybe_app_backup("jake", fl.members["jake"], now + 6 * 60)   # away from home: every 5 minutes
    await hass.async_block_till_done()
    assert len(sent) == 2
