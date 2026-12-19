"""An iPhone whose points arrive late is behind, not out of signal (#123)."""

from __future__ import annotations

import time

import pytest

from custom_components.family_locator.const import MODE_MOVE, MODE_SIGNIFICANT, STATUS_LIVE, STATUS_NO_SIGNAL, STATUS_ONLINE, STOP_MINUTES
from custom_components.family_locator.hub import MOVE_CFG

from .test_end_drive import _setup


def _late(fl, behind_s: float, kmh: float, heard_s: float = 1, mode: int = MODE_MOVE) -> float:
    """The newest point is `behind_s` old and reached us `heard_s` ago."""
    now = time.time()
    fl.members["sam"]["mode"] = mode
    fl._pending.pop("sam", None)
    fl.last["sam"] = {"tst": int(now - behind_s), "received": int(now - heard_s), "lat": 41.4, "lon": -82.2, "vel": kmh}
    return now


def test_iphone_is_never_asked_for_more_than_it_can_send():
    """OwnTracks for iPhone sends at most about one point every 1.1 s. Up to 100 mph, only the timer may trigger a
    point: the distance rule must not add any."""
    assert MOVE_CFG["locatorInterval"] >= 2
    assert MOVE_CFG["locatorDisplacement"] > 100 * 0.44704 * MOVE_CFG["locatorInterval"]


@pytest.mark.parametrize("minutes", [3, 7, 30])
async def test_behind_but_still_sending_is_not_no_signal(hass, minutes):
    fl = await _setup(hass)
    _late(fl, minutes * 60, kmh=100)
    st = fl.status("sam")
    assert st["status"] == STATUS_LIVE
    assert st["age"] >= minutes * 60  # the map still says how old the position is


async def test_behind_in_battery_saver_is_not_no_signal(hass):
    fl = await _setup(hass)
    _late(fl, 20 * 60, kmh=100, mode=MODE_SIGNIFICANT)
    assert fl.status("sam")["status"] == STATUS_ONLINE


async def test_very_old_position_is_still_no_signal(hass):
    """Back in range after an hour away: until it catches up, where they are now isn't known."""
    fl = await _setup(hass)
    _late(fl, 60 * 60, kmh=100)
    assert fl.status("sam")["status"] == STATUS_NO_SIGNAL


async def test_behind_and_then_silent_is_no_signal(hass):
    fl = await _setup(hass)
    _late(fl, 7 * 60, kmh=100, heard_s=3 * 60)
    assert fl.status("sam")["status"] == STATUS_NO_SIGNAL


async def test_late_point_from_a_red_light_doesnt_end_the_drive(hass):
    fl = await _setup(hass)
    now = _late(fl, STOP_MINUTES * 60 + 60, kmh=0)
    fl._maybe_end_drive("sam", fl.members["sam"], now)
    assert fl.members["sam"]["mode"] == MODE_MOVE


async def test_other_trackers_still_go_by_the_positions_own_time(hass):
    fl = await _setup(hass)
    _late(fl, 7 * 60, kmh=100, mode=MODE_SIGNIFICANT)
    fl.is_owntracks = lambda m: False
    assert fl.status("sam")["status"] == STATUS_NO_SIGNAL
