"""0.8.10: a saved place's own address, and everything else Family Locator saves, survives a restart."""
from __future__ import annotations

from pathlib import Path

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
