"""A parked phone's pin stays on the house: a rough reading as the phone wakes up doesn't put them next door.

Reported Dec 20, 2026: a child at home showed at a neighbour's house. Her phone (battery-saver, Android) had sent a
sure reading at the house, then woke up and sent two rough ones (47 m and 59 m sure, 94 m and 44 m away), and the pin
went to the last one. Only the address used the steady spot (0.9.0); now the pin and Home Assistant's zone do too.
"""

from __future__ import annotations

import time

from custom_components.clan_radar import spots
from homeassistant.helpers.dispatcher import async_dispatcher_send

from custom_components.clan_radar.const import SIGNAL_MEMBER_UPDATED

from .test_end_drive import _setup

LAT, LON = 40.0, -80.0
M = 1 / 111_320          # one metre of latitude, in degrees


def pt(north_m=0.0, acc=10, vel=0, tst=1000):
    return {"tst": tst, "lat": LAT + north_m * M, "lon": LON, "acc": acc, "vel": vel}


def at_home(start=1000, step=600):
    """A night at home: sure readings scattered around the house, like a real phone's."""
    return [pt(d, acc=a, tst=start + i * step) for i, (d, a) in enumerate(
        [(-9, 12), (6, 10), (-4, 15), (11, 9), (-12, 14), (3, 10), (8, 11), (-6, 10)])]


def off_by(spot):
    return abs(spot["lat"] - LAT) / M


def test_the_mornings_rough_readings_dont_move_the_pin():
    home = at_home()
    t = home[-1]["tst"]
    waking = [pt(94, acc=47, tst=t + 1900), pt(44, acc=59, tst=t + 2015)]   # what the phone sent
    pts = home + waking
    spot = spots.parked_spot(pts, pts[-1], 0)
    assert spot is not None and off_by(spot) < 5
    # The first rough one alone, while it's the newest, doesn't either.
    spot = spots.parked_spot(home + waking[:1], waking[0], 0)
    assert off_by(spot) < 5


def test_a_rough_reading_that_cant_be_here_is_shown():
    home = at_home()
    far = pt(400, acc=80, tst=home[-1]["tst"] + 60)
    assert spots.parked_spot(home + [far], far, 0) is None   # the caller then shows that reading


def test_two_sure_readings_somewhere_else_move_it():
    home = at_home()
    t = home[-1]["tst"]
    yard = [pt(100, acc=8, tst=t + 60), pt(103, acc=8, tst=t + 120), pt(98, acc=9, tst=t + 180)]
    pts = home + yard
    spot = spots.parked_spot(pts, pts[-1], 0)
    assert abs(off_by(spot) - 100) < 5


def test_nothing_sure_to_go_by():
    rough = [pt(30, acc=200), pt(-20, acc=None, tst=1100)]
    assert spots.parked_spot(rough, rough[-1], 0) is None
    assert spots.parked_spot([], pt(acc=10), 0)["acc"] == 10   # one sure reading is a spot of its own
    assert spots.parked_spot(at_home(), pt(tst=99_999), 100_000) is None   # all before they arrived


async def _pin(hass):
    st = hass.states.get("device_tracker.clan_radar_sam")
    return st, (st.attributes["latitude"] - LAT) / M


async def test_the_pin_and_the_zone_stay_home_through_a_restart(hass):
    fl = await _setup(hass)
    hass.states.async_set("zone.home", "0", {"latitude": LAT, "longitude": LON, "radius": 30, "passive": False})
    now = int(time.time())
    for p in at_home(now - 280, step=30):   # sent live, as the phone did
        await fl._add_point("sam", p)
    for p in (pt(94, acc=47, tst=now - 20), pt(44, acc=59, tst=now - 5)):
        await fl._add_point("sam", p)
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format("sam"))
    await hass.async_block_till_done()
    st, off = await _pin(hass)
    assert abs(off) < 5 and st.state == "home"
    assert st.attributes["gps_accuracy"] <= 15
    assert fl.last["sam"]["acc"] == 59   # the reading itself is kept as it came: trips and status use it

    assert await hass.config_entries.async_reload(fl.entry.entry_id)
    await hass.async_block_till_done()
    st, off = await _pin(hass)
    assert abs(off) < 5 and st.state == "home"


async def test_a_moving_phone_shows_its_newest_reading(hass):
    fl = await _setup(hass)
    now = int(time.time())
    for p in at_home(now - 280, step=30):
        await fl._add_point("sam", p)
    await fl._add_point("sam", {**pt(300, acc=10, tst=now), "vel": 50})
    assert fl.pin("sam")["lat"] == fl.last["sam"]["lat"]


def test_the_clanradar_net_view_shows_the_same_pin():
    from custom_components.clan_radar.trailvyu_relay import shown_point

    class Fl:
        last = {"sam": {**pt(44, acc=59, tst=5000), "batt": 80}}

        def pin(self, mid):
            return {"lat": LAT, "lon": LON, "acc": 10.0}

    p = shown_point(Fl(), "sam")
    assert p["lat"] == LAT and p["acc"] == 10.0 and p["batt"] == 80 and p["tst"] == 5000
    assert shown_point(Fl(), "nobody") == {}
