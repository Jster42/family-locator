"""0.8.10: what Family Locator saves survives a restart, and drives from the Home Assistant app aren't dropped."""
from __future__ import annotations

from pathlib import Path

from custom_components.family_locator import driving
from custom_components.family_locator.const import DOMAIN
from tests.test_access import _call, _client, _setup

CARD = Path(__file__).parent.parent / "custom_components" / "family_locator" / "frontend" / "family-locator.js"


async def _restart(hass):
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]


async def test_place_address_survives_a_restart(hass, hass_ws_client, hass_admin_user):
    old = await _setup(hass)
    ws = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="family_locator/places/set", zone="zone.home", address="12 Maple Street")
    assert r["success"]
    for _ in range(2):  # the first restart also saved, which used to erase it for good
        fl = await _restart(hass)
        assert fl is not old
        assert fl.data["places"] == {"zone.home": {"address": "12 Maple Street"}}
        old = fl
    m = await _call(ws, type="family_locator/members")
    assert m["result"]["places"] == {"zone.home": {"address": "12 Maple Street"}}


async def test_everything_saved_is_loaded_again(hass):
    await hass.config.async_update(external_url="https://family.example.com")
    fl = await _setup(hass)
    mid = next(iter(fl.members))
    link = await fl.findmy.async_create_link(mid, "backup")
    fl.data["something_new"] = {"a": 1}  # a setting added later must not need a second place to be remembered
    await fl.async_save()
    before = {k: fl.data[k] for k in ("members", "access", "hidden", "something_new")}
    fl = await _restart(hass)
    assert {k: fl.data[k] for k in before} == before
    assert link["token"] in fl.findmy.links


def test_following_someone_shows_the_places_own_address():
    js = CARD.read_text(encoding="utf-8")
    assert "const own = zone ? this._placeAddress(this._zoneIdAt(lat, lon)) : null;" in js


def _trip(moves, park=1200):
    """Parked, then (seconds, miles north, reported mph) fixes, then parked again."""
    pts = [{"tst": t, "lat": 41.0, "lon": -82.0, "acc": 15, "vel": 0} for t in range(0, park + 1, 300)]
    for sec, mi, mph in moves:
        pts.append({"tst": park + sec, "lat": 41 + mi / 69, "lon": -82.0, "acc": 15,
                    "vel": None if mph is None else mph / driving.KMH_TO_MPH})
    end = pts[-1]
    return pts + [{**end, "tst": end["tst"] + s, "vel": 0} for s in (300, 600, 900)]


def _drives(moves):
    pts = _trip(moves)
    return driving.detect_drives(pts, pts[-1]["tst"] + 60)


def test_a_drive_only_caught_at_slow_moments_still_counts():
    drives = _drives([(300, 3.75, 2), (600, 7.5, 3), (900, 11.25, 2), (1200, 15, 3)])
    assert len(drives) == 1 and round(drives[0]["miles"]) == 15 and 40 <= drives[0]["top_mph"] <= 50
    assert len(_drives([(1200, 15, 3)])) == 1  # only heard again on arrival


def test_reported_speed_still_wins_when_it_caught_the_drive():
    assert _drives([(m * 60, m * 0.75, 52) for m in range(1, 21)])[0]["top_mph"] == 52


def test_walks_are_still_not_drives():
    walk = [(m * 60, m * 0.05, 3) for m in range(1, 21)]
    assert _drives(walk) == []
    jump = [(s, 1.5 if s == 600 else mi, v) for s, mi, v in walk]  # one bad fix a mile away, and back
    assert _drives(jump) == []
