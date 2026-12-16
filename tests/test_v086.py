"""0.8.6: a person follows their newest position (#85, #86), and nothing else about the tracker changes."""

from __future__ import annotations

import time

import pytest
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.family_locator.const import DOMAIN, SIGNAL_MEMBER_UPDATED

HOME, AWAY = (41.0, -81.0), (41.05, -81.08)
APP = "device_tracker.phone_app"
PERSON = "person.tess"


def _app(hass, where, state):
    hass.states.async_set(APP, state, {"source_type": "gps", "latitude": where[0], "longitude": where[1], "gps_accuracy": 15}, force_update=True)


async def _refresh(hass, mid):
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))  # what the 30-second refresh sends
    await hass.async_block_till_done()


async def _point(hass, fl, mid, where, tst):
    assert await fl._add_point(mid, {"lat": where[0], "lon": where[1], "acc": 10, "tst": int(tst), "batt": 80})
    await _refresh(hass, mid)


@pytest.fixture
async def family(hass):
    await hass.config.async_update(latitude=HOME[0], longitude=HOME[1])
    for c in ("http", "zone"):
        assert await async_setup_component(hass, c, {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    fl = hass.data[DOMAIN]
    m = await fl.async_add_member("Newest Tess")
    mid = m["id"]
    await hass.async_add_executor_job(fl.db.delete_member, mid)
    await hass.async_block_till_done()
    trk = f"device_tracker.{DOMAIN}_{mid}"
    _app(hass, HOME, "home")
    assert await async_setup_component(hass, "person", {})
    await hass.data["person"][1].async_create_item({"name": "Tess", "device_trackers": [trk, APP]})
    await hass.async_block_till_done()
    await _point(hass, fl, mid, HOME, time.time() - 1800)
    assert hass.states.get(PERSON).state == "home"
    return fl, mid, trk


async def test_leaving_isnt_undone_by_the_refresh(hass, family):
    fl, mid, trk = family
    _app(hass, AWAY, "not_home")
    await hass.async_block_till_done()
    for _ in range(3):
        await _refresh(hass, mid)
        assert hass.states.get(PERSON).state == "not_home"
    assert fl.member_info(mid)["held"] is True
    await _point(hass, fl, mid, AWAY, time.time() + 1)  # OwnTracks is back
    assert fl.member_info(mid)["held"] is False
    assert hass.states.get(trk).state == "not_home"


async def test_late_points_dont_undo_it_either(hass, family):
    fl, mid, _ = family
    _app(hass, AWAY, "not_home")
    await hass.async_block_till_done()
    for i in range(5):
        await _point(hass, fl, mid, HOME, time.time() - 1200 + i * 60)
        assert hass.states.get(PERSON).state == "not_home"


async def test_everything_else_is_written_as_before(hass, family):
    """Same attributes on the tracker, and still a write every refresh, while the two trackers agree."""
    fl, mid, trk = family
    _app(hass, (HOME[0] + 0.0005, HOME[1]), "home")  # about 55 m away: the usual wobble
    await _refresh(hass, mid)
    before = hass.states.get(trk)
    fl.watch_until[mid] = time.time() + 600
    await _refresh(hass, mid)
    after = hass.states.get(trk)
    assert after.attributes["watching"] is True and after.last_updated > before.last_updated
    for k in ("member_id", "status", "mode", "connected", "motion", "platform", "last_seen", "charging"):
        assert k in after.attributes


async def test_a_restored_position_isnt_a_new_one(hass, family):
    """An app tracker that was last somewhere else, written again by a reload, doesn't hold the tracker back."""
    fl, mid, trk = family
    _app(hass, AWAY, "not_home")
    await _refresh(hass, mid)
    await _point(hass, fl, mid, HOME, time.time() + 1)  # really home
    # Ten minutes later: the app's move was 15 minutes ago, the real position 10.
    fl.last[mid]["tst"] = int(time.time()) - 600
    fl.other_seen[APP] = (*fl.other_seen[APP][:2], time.time() - 900)
    _app(hass, AWAY, "not_home")  # the same old spot, with a new time
    await hass.async_block_till_done()
    await _refresh(hass, mid)
    assert fl.member_info(mid)["held"] is False and hass.states.get(PERSON).state == "home"


async def test_one_tracker_is_never_held(hass, family):
    fl, mid, trk = family
    hass.states.async_remove(APP)
    await _point(hass, fl, mid, AWAY, time.time() - 900)  # a late point still moves the only tracker, as before
    assert hass.states.get(trk).state == "not_home" and fl.member_info(mid)["held"] is False
