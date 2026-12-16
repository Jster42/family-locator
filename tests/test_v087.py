"""0.8.7: staying somewhere keeps that status and the arrival time, however quiet the phone is."""

from __future__ import annotations

import time

import pytest
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.family_locator import stay
from custom_components.family_locator.const import (
    DOMAIN, SIGNAL_MEMBER_UPDATED, STATUS_LOCATION_OFF, STATUS_NO_SIGNAL, STATUS_STATIONARY,
)

HOME, SCHOOL, FRIEND = (41.0, -81.0), (41.05, -81.08), (41.10, -81.20)
M = 1 / 111_320  # a metre, in degrees of latitude
ZONES = [stay.Zone("zone.school", *SCHOOL, 200)]
T0 = 1_800_000_000


def pt(t, where, north=0, mph=0.0, acc=10):
    return {"tst": T0 + t, "lat": where[0] + north * M, "lon": where[1], "vel": mph / stay.KMH_TO_MPH, "acc": acc}


def since(*pts):
    return stay.replay(pts, ZONES).now.since - T0


def test_moving_around_the_property_keeps_the_arrival_time():
    assert since(pt(0, HOME, mph=40), pt(600, SCHOOL), pt(4000, SCHOOL, 150), pt(9000, SCHOOL, -180)) == 600
    assert since(pt(0, HOME, mph=40), pt(600, FRIEND), pt(4000, FRIEND, 90), pt(9000, FRIEND, -90)) == 600


def test_leaving_and_coming_back_starts_over():
    assert since(pt(0, SCHOOL), pt(3000, HOME), pt(6000, SCHOOL)) == 6000
    assert since(pt(0, FRIEND), pt(3000, FRIEND, 900), pt(6000, FRIEND)) == 6000


def test_a_quick_drive_is_really_leaving():
    assert since(pt(0, SCHOOL), pt(3000, SCHOOL, 600, mph=30), pt(3200, SCHOOL)) == 3200


def test_gps_blips_dont_start_it_over():
    assert since(pt(0, SCHOOL), pt(3000, SCHOOL, 900), pt(3030, SCHOOL, 400), pt(3100, SCHOOL)) == 0
    # Just outside a saved place, and once in a while an unsure fix that counts as inside.
    edge = [pt(t, SCHOOL, 234, acc=42 if t in (1800, 7200) else 8) for t in range(0, 10800, 60)]
    assert since(*edge) == 0


def test_arriving_counts_from_the_end_of_the_drive():
    assert since(pt(0, FRIEND, -100, mph=40), pt(10, FRIEND, mph=20), pt(60, FRIEND, 20)) == 10  # the last moment on the way in


@pytest.fixture
async def kid(hass):
    await hass.config.async_update(latitude=HOME[0], longitude=HOME[1], radius=100)
    for c in ("http", "zone"):
        assert await async_setup_component(hass, c, {})
    hass.states.async_set("zone.school", "0", {"latitude": SCHOOL[0], "longitude": SCHOOL[1], "radius": 200,
                                               "friendly_name": "School", "passive": False})
    hass.data["zone_entity_ids"] = ["zone.home", "zone.school"]
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    fl = hass.data[DOMAIN]
    fl._maybe_drive_home = lambda mid, now: None  # no road lookups over the internet
    mid = (await fl.async_add_member("Stay Kid"))["id"]
    await hass.async_add_executor_job(fl.db.delete_member, mid)
    await hass.async_block_till_done()
    return fl, mid, entry


async def _point(hass, fl, mid, where, ago, mph=0.0, **kw):
    tst = int(time.time() - ago)
    assert await fl._add_point(mid, {"lat": where[0], "lon": where[1], "acc": 10, "tst": tst, "batt": 60,
                                     "vel": mph / stay.KMH_TO_MPH, "conn": "o", **kw})
    await _refresh(hass, mid)
    return tst


async def _refresh(hass, mid):
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))
    await hass.async_block_till_done()


def _sensor(hass, mid):
    return hass.states.get(f"sensor.{DOMAIN}_{mid}_status")


async def test_hours_of_silence_at_school(hass, kid):
    """The phone reported at 8:00, 8:20 and then nothing: still "At School since 8:00"."""
    fl, mid, _ = kid
    await _point(hass, fl, mid, HOME, 6 * 3600, mph=30)
    at = await _point(hass, fl, mid, SCHOOL, 5 * 3600)
    await _point(hass, fl, mid, (SCHOOL[0] + 100 * M, SCHOOL[1]), 4.6 * 3600)
    for unreachable in (False, True):
        if unreachable:
            fl._unreachable[mid] = time.time()  # asked the phone, no answer
        await _refresh(hass, mid)
        info = fl.status(mid)
        assert (info["status"], info["quiet"], info["since"]) == (STATUS_STATIONARY, STATUS_NO_SIGNAL, at)
        s = _sensor(hass, mid)
        assert s.state.startswith("At School since ") and fl.clock(at) in s.state
        trk = hass.states.get(f"device_tracker.{DOMAIN}_{mid}")
        assert trk.attributes["status"] == STATUS_STATIONARY and trk.attributes["quiet"] == STATUS_NO_SIGNAL
    await _point(hass, fl, mid, SCHOOL, 5)  # heard again, still there
    assert fl.status(mid)["since"] == at and fl.clock(at) in _sensor(hass, mid).state


async def test_a_place_that_isnt_saved(hass, kid):
    fl, mid, _ = kid
    await _point(hass, fl, mid, HOME, 6 * 3600, mph=30)
    at = await _point(hass, fl, mid, FRIEND, 5 * 3600)
    assert fl.status(mid)["status"] == STATUS_STATIONARY
    assert _sensor(hass, mid).state.startswith("Away since ") and fl.clock(at) in _sensor(hass, mid).state
    await _point(hass, fl, mid, HOME, 1)
    assert _sensor(hass, mid).state.startswith("Home since ")


async def test_lost_on_the_road_is_still_no_signal(hass, kid):
    fl, mid, _ = kid
    await _point(hass, fl, mid, FRIEND, 3600, mph=45)
    assert fl.status(mid)["status"] == STATUS_NO_SIGNAL and _sensor(hass, mid).state == "No signal"
    await _point(hass, fl, mid, SCHOOL, 3000, mph=45)  # driving past the school, not arriving
    assert fl.status(mid)["status"] == STATUS_NO_SIGNAL


async def test_location_turned_off_still_shows(hass, kid):
    fl, mid, _ = kid
    await _point(hass, fl, mid, SCHOOL, 3600)
    fl.members[mid].update(device_status={"iOS": {"locationManagerAuthorizationStatus": 2}}, device_status_at=time.time())
    assert fl.status(mid)["status"] == STATUS_LOCATION_OFF


async def test_late_points_correct_the_arrival_time(hass, kid):
    fl, mid, _ = kid
    await _point(hass, fl, mid, HOME, 6 * 3600)
    late = await _point(hass, fl, mid, SCHOOL, 3600)
    assert fl.status(mid)["since"] == late
    at = await _point(hass, fl, mid, SCHOOL, 5 * 3600)  # held back until there was signal
    await fl.async_housekeeping()
    assert fl.status(mid)["since"] == at


async def test_a_restart_keeps_it(hass, kid):
    fl, mid, entry = kid
    at = await _point(hass, fl, mid, SCHOOL, 5 * 3600)
    await _point(hass, fl, mid, SCHOOL, 60)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.data[DOMAIN].status(mid)["since"] == at and fl.clock(at) in _sensor(hass, mid).state


async def test_a_new_saved_place_counts_from_when_they_arrived(hass, kid):
    fl, mid, _ = kid
    at = await _point(hass, fl, mid, FRIEND, 5 * 3600)
    await _point(hass, fl, mid, (FRIEND[0] + 100 * M, FRIEND[1]), 60)
    hass.states.async_set("zone.friend", "0", {"latitude": FRIEND[0], "longitude": FRIEND[1], "radius": 200, "friendly_name": "Leo's"})
    hass.data["zone_entity_ids"].append("zone.friend")
    await fl.async_housekeeping()
    await hass.async_block_till_done()
    assert _sensor(hass, mid).state.startswith("At Leo's since ") and fl.status(mid)["since"] == at
