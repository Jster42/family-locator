"""How far someone drove this week, in the home's own units (#124)."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

from custom_components.family_locator.const import DOMAIN, SIGNAL_MEMBER_UPDATED

SENSOR = "sensor.family_locator_sam_miles_this_week"


@pytest.mark.parametrize(("units", "before", "picked", "unit", "value"), [
    (METRIC_SYSTEM, None, None, "km", 160.9),  # a new home
    (METRIC_SYSTEM, "mi", None, "km", 160.9),  # made by 0.8.18 or older, when it was always in miles
    (METRIC_SYSTEM, "mi", "mi", "mi", 100.0),  # they picked miles themselves
    (US_CUSTOMARY_SYSTEM, None, None, "mi", 100.0),
    (US_CUSTOMARY_SYSTEM, "mi", None, "mi", 100.0),
])
async def test_week_distance(hass, units, before, picked, unit, value):
    hass.config.units = units
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    if before:
        reg.async_get_or_create(
            "sensor", DOMAIN, f"{DOMAIN}_sam_miles_this_week", suggested_object_id="family_locator_sam_miles_this_week",
            config_entry=entry, original_name="Miles driven this week", unit_of_measurement=before,
        )
    if picked:
        reg.async_update_entity_options(SENSOR, "sensor", {"unit_of_measurement": picked})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    await fl.async_add_member("Sam")
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR).state == "unknown"
    fl.week_stats["sam"] = {"week_start": 1797206400, "miles": 100.0, "drives": 4, "speeding": 0}
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format("sam"))
    await hass.async_block_till_done()
    st = hass.states.get(SENSOR)
    assert (round(float(st.state), 1), st.attributes["unit_of_measurement"]) == (value, unit)
    assert st.attributes["friendly_name"].endswith("Distance driven this week")
    drives = hass.states.get("sensor.family_locator_sam_drives_this_week")
    assert drives.state == "4" and "unit_of_measurement" not in drives.attributes
    if not picked:  # still right after a restart
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(SENSOR).attributes["unit_of_measurement"] == unit
