"""A page still open from before the rename is told to refresh, in plain words."""
from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.helpers.icon import async_get_icons
from homeassistant.setup import async_setup_component

from custom_components.clan_radar import i18n
from custom_components.clan_radar.const import DOMAIN
from custom_components.clan_radar.migrate import OLD_COMMANDS, REFRESH


async def test_an_old_page_is_told_to_refresh(hass, hass_ws_client):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)

    async def ask(**msg):
        await ws.send_json_auto_id(msg)
        return await ws.receive_json()

    # Exactly what the old "Add a person" button sends.
    r = await ask(type="family_locator/add", name="Leo", kid=False, person=None, findmy_backup=False)
    assert not r["success"] and r["error"]["message"] == REFRESH
    assert hass.data[DOMAIN].members == {}
    for command in OLD_COMMANDS:
        r = await ask(type=f"family_locator/{command}", member="x")
        assert r["error"]["code"] == "old_page", command
    r = await ask(type="family_locator/members")  # still answered: pages from 0.9.1 refresh themselves
    assert r["success"] and r["result"]["members"] == []


async def test_its_translated(hass):
    await hass.async_add_executor_job(i18n.load_all)
    for lang in i18n.LANGS:
        assert i18n.tr(REFRESH, lang) != REFRESH, lang


async def test_the_old_name_never_breaks_icons(hass, caplog):
    """#138 and #143: listing the old id as loaded left every default icon in Home Assistant empty."""
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await async_get_icons(hass, "entity_component")  # raised IntegrationNotFound
    assert "family_locator" not in hass.config.components
    assert not [r for r in caplog.records if r.levelname in ("ERROR", "WARNING") and "family_locator" in r.getMessage()]
