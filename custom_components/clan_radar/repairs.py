"""The notice under Settings when a family from before the rename is still waiting (see migrate.py)."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant

from .migrate import BRING_BACK


class BringBackFlow(RepairsFlow):
    """Asks for a backup first, then starts Clan Radar again with the family in it."""

    def __init__(self, data: dict) -> None:
        self._data = data

    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input.get("backup"):
                self.hass.data[BRING_BACK] = True
                await self.hass.config_entries.async_reload(self._data["entry_id"])
                return self.async_create_entry(title="", data={})
            errors["base"] = "backup_first"
        return self.async_show_form(
            step_id="confirm", data_schema=vol.Schema({vol.Required("backup", default=False): bool}),
            errors=errors, description_placeholders={"names": self._data["names"]},
        )


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str, data: dict | None) -> RepairsFlow:
    return BringBackFlow(data or {})
