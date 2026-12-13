"""Driving now, for each family member. Replaces Life360's `driving` attribute in automations."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_MEMBER_ADDED, SIGNAL_MEMBER_UPDATED
from .hub import FamilyLocator, member_device_info


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    fl: FamilyLocator = entry.runtime_data
    async_add_entities(MemberDriving(fl, mid) for mid in fl.members)

    @callback
    def _added(mid: str) -> None:
        async_add_entities([MemberDriving(fl, mid)])

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_MEMBER_ADDED, _added))


class MemberDriving(BinarySensorEntity):
    """On while moving at driving speed within the last few minutes (stays on at red lights)."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = "Driving"
    _attr_device_class = BinarySensorDeviceClass.MOVING
    _attr_icon = "mdi:car"

    def __init__(self, fl: FamilyLocator, mid: str) -> None:
        self._fl = fl
        self._mid = mid
        self._attr_unique_id = f"{DOMAIN}_{mid}_driving"
        self.entity_id = f"binary_sensor.{DOMAIN}_{mid}_driving"
        self._attr_device_info = member_device_info(fl.members[mid])

    @property
    def available(self) -> bool:
        return self._mid in self._fl.members

    @property
    def is_on(self) -> bool | None:
        return self._fl.is_driving(self._mid) if self._mid in self._fl.members else None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_MEMBER_UPDATED.format(self._mid), self._update)
        )

    @callback
    def _update(self) -> None:
        if self._mid not in self._fl.members:
            self.hass.async_create_task(self.async_remove(force_remove=True))
            return
        self.async_write_ha_state()
