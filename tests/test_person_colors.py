"""An admin can pick a person's colour on the map, the same for everyone."""

from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    fl.data["colors"] = {}
    return fl


async def test_admin_picks_and_resets_a_colour(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "family_locator/color/set", "entity_id": "person.sarah", "color": "#FF5470"})
    r = await ws.receive_json()
    assert r["success"] and r["result"]["colors"] == {"person.sarah": "#ff5470"}
    await ws.send_json({"id": 2, "type": "family_locator/members"})
    r = await ws.receive_json()
    assert r["result"]["colors"] == {"person.sarah": "#ff5470"}  # every screen gets it
    await ws.send_json({"id": 3, "type": "family_locator/color/set", "entity_id": "person.sarah", "color": None})
    r = await ws.receive_json()
    assert r["success"] and r["result"]["colors"] == {}  # back to the automatic colour
    assert fl.data["colors"] == {}


async def test_only_real_colours_are_kept(hass, hass_ws_client, hass_admin_user):
    await _setup(hass)
    ws = await hass_ws_client(hass)
    for i, bad in enumerate(["red", "#fff", "#12345g", "url(x)", "#ff5470;background:url(x)"], start=1):
        await ws.send_json({"id": i, "type": "family_locator/color/set", "entity_id": "person.sarah", "color": bad})
        assert not (await ws.receive_json())["success"], bad


async def test_non_admins_cant_change_colours(hass, hass_ws_client, hass_read_only_access_token):
    await _setup(hass)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "family_locator/color/set", "entity_id": "person.sarah", "color": "#ff5470"})
    r = await ws.receive_json()
    assert not r["success"] and r["error"]["code"] == "unauthorized"
