"""0.8.0: a saved place's own address (#65)."""
from __future__ import annotations

from tests.test_access import _call, _client, _setup


async def test_place_address_saved_and_cleared(hass, hass_ws_client, hass_admin_user):
    cr = await _setup(hass)
    ws = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="clan_radar/places/set", zone="zone.home", address="  12 Maple   Street ")
    assert r["success"] and r["result"]["places"] == {"zone.home": {"address": "12 Maple Street"}}
    assert cr.data["places"]["zone.home"]["address"] == "12 Maple Street"
    m = await _call(ws, type="clan_radar/members")
    assert m["result"]["places"] == {"zone.home": {"address": "12 Maple Street"}}
    r = await _call(ws, type="clan_radar/places/set", zone="zone.home", address="")
    assert r["success"] and r["result"]["places"] == {} and "zone.home" not in cr.data["places"]


async def test_place_address_needs_admin_and_a_zone(hass, hass_ws_client, hass_admin_user, hass_read_only_user):
    await _setup(hass)
    ws = await _client(hass, hass_ws_client, hass_read_only_user)
    r = await _call(ws, type="clan_radar/places/set", zone="zone.home", address="x")
    assert not r["success"]
    ws2 = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws2, type="clan_radar/places/set", zone="person.kid", address="x")
    assert not r["success"]
