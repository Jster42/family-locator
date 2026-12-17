"""0.8.11: the new name reaches homes that were set up under the old one, and nothing else changes."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN, NAME, OLD_NAME


@pytest.mark.parametrize(("before", "after"), [(OLD_NAME, NAME), ("Our family", "Our family")])
async def test_title_follows_the_new_name(hass, before, after):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, title=before, data={"public_url": "https://example.com"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.title == after
    assert entry.data == {"public_url": "https://example.com"}


def test_internal_id_never_changes():
    assert DOMAIN == "family_locator"
