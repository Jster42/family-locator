"""Clan Radar: private family location sharing with OwnTracks."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service

from . import i18n
from .const import DOMAIN, WATCH_DEFAULT_MINUTES
from .migrate import async_bring_over
from .hub import ClanRadar
from .websocket_api import async_register_websocket

PLATFORMS = [Platform.BINARY_SENSOR, Platform.DEVICE_TRACKER, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# The map card ships inside the integration and loads on every dashboard by itself:
# no manual dashboard resource needed. Bump CARD_VERSION when the card changes so browsers reload it.
CARD_URL = "/clan_radar_static/clan-radar.js"
CARD_VERSION = "2.25.0"
# The map library (MapLibre GL 4.7.1, BSD-3 licence) ships with the integration instead of coming from a CDN.
# The card asks for it with its version in the URL, so browsers may cache these files for a long time.
FRONTEND = Path(__file__).parent / "frontend"


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    async_register_websocket(hass)
    await hass.http.async_register_static_paths([
        StaticPathConfig(CARD_URL, str(FRONTEND / "clan-radar.js"), False),
        StaticPathConfig("/clan_radar_static/maplibre-gl.js", str(FRONTEND / "maplibre-gl.js"), True),
        StaticPathConfig("/clan_radar_static/maplibre-gl.css", str(FRONTEND / "maplibre-gl.css"), True),
        # Card translations, asked for with the card version in the URL.
        StaticPathConfig("/clan_radar_static/i18n", str(FRONTEND / "i18n"), True),
    ])
    await hass.async_add_executor_job(i18n.load_all)
    i18n.set_default(hass.config.language)
    add_extra_js_url(hass, f"{CARD_URL}?v={CARD_VERSION}")

    def _member(call: ServiceCall) -> tuple[ClanRadar, str]:
        """The member an action is for: their Clan Radar tracker (as picked in the UI) or their member id."""
        cr: ClanRadar | None = hass.data.get(DOMAIN)
        if not cr:
            raise ServiceValidationError("Clan Radar isn't set up yet.")
        value = str(call.data["member"]).strip()
        mid = value.removeprefix(f"device_tracker.{DOMAIN}_")
        if mid not in cr.members:
            known = ", ".join(f"{m.get('name', k)} ({k})" for k, m in cr.members.items()) or "none yet"
            raise ServiceValidationError(
                f"No Clan Radar member '{value}'. Pick the person's Clan Radar tracker, "
                f"or use one of these member ids: {known}."
            )
        return cr, mid

    async def _watch(call: ServiceCall) -> None:
        cr, mid = _member(call)
        cr.watch(mid, call.data.get("minutes", WATCH_DEFAULT_MINUTES))

    async def _test_crash(call: ServiceCall) -> None:
        cr, mid = _member(call)
        if not cr.safety:
            raise ServiceValidationError("The crash check isn't running.")
        cr.safety.test(mid)

    # Admin-only when a person calls them (automations and scripts still can).
    async_register_admin_service(
        hass, DOMAIN, "test_crash_alert", _test_crash, schema=vol.Schema({vol.Required("member"): cv.string})
    )
    async_register_admin_service(
        hass, DOMAIN, "watch", _watch,
        schema=vol.Schema({vol.Required("member"): cv.string, vol.Optional("minutes"): vol.All(int, vol.Range(1, 240))}),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    # A home set up before the internal rename: its people, history, entities and alerts move into this one.
    await async_bring_over(hass, entry)
    cr = ClanRadar(hass, entry)
    await cr.async_load()
    hass.data[DOMAIN] = cr
    entry.runtime_data = cr

    async def _minute(_now) -> None:
        await cr.async_housekeeping()

    async def _daily(_now) -> None:
        await cr.async_prune()

    entry.async_on_unload(async_track_time_interval(hass, _minute, timedelta(seconds=30)))
    entry.async_on_unload(async_track_time_interval(hass, _daily, timedelta(hours=24)))
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hass.async_create_task(cr.async_prune())
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    # Settings the hub reads live (the speeding speed, changed from the card) need no restart.
    cr = hass.data.get(DOMAIN)
    if cr is not None and getattr(cr, "skip_reload", False):
        cr.skip_reload = False
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        cr: ClanRadar = hass.data.pop(DOMAIN)
        await cr.async_unload()
    return ok
