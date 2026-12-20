"""Clan Radar: private family location sharing with OwnTracks."""

from __future__ import annotations

from datetime import timedelta
import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.components import frontend, panel_custom
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service

from . import checkin, i18n
from .const import DOMAIN, NAME, OLD_NAME, WATCH_DEFAULT_MINUTES
from .hub import ClanRadar
from .migrate import (
    BRING_BACK, async_after_bring_back, async_bring_back, async_bring_over, async_offer, tell_old_cards,
)
from .import_otr import RecorderError
from .trailvyu_relay import start_relay
from .websocket_api import async_register_websocket

PLATFORMS = [Platform.BINARY_SENSOR, Platform.DEVICE_TRACKER, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# The map card ships inside the integration and loads on every dashboard by itself:
# no manual dashboard resource needed. Bump CARD_VERSION when the card changes so browsers reload it.
CARD_URL = "/clan_radar_static/clan-radar.js"
CARD_VERSION = "2.29.11"
# The map library (MapLibre GL 4.7.1, BSD-3 licence) ships with the integration instead of coming from a CDN.
# The card asks for it with its version in the URL, so browsers may cache these files for a long time.
FRONTEND = Path(__file__).parent / "frontend"
_LOGGER = logging.getLogger(__name__)
PANEL_PATH = "clanradar"


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    async_register_websocket(hass)
    await hass.http.async_register_static_paths([
        StaticPathConfig(CARD_URL, str(FRONTEND / "clan-radar.js"), False),
        StaticPathConfig("/clan_radar_static/clanradar-panel.js", str(FRONTEND / "clanradar-panel.js"), False),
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
        fl: ClanRadar | None = hass.data.get(DOMAIN)
        if not fl:
            raise ServiceValidationError("Clan Radar isn't set up yet.")
        value = str(call.data["member"]).strip()
        mid = value.removeprefix(f"device_tracker.{DOMAIN}_")
        if mid not in fl.members:
            known = ", ".join(f"{m.get('name', k)} ({k})" for k, m in fl.members.items()) or "none yet"
            raise ServiceValidationError(
                f"No Clan Radar member '{value}'. Pick the person's Clan Radar tracker, "
                f"or use one of these member ids: {known}."
            )
        return fl, mid

    async def _watch(call: ServiceCall) -> None:
        fl, mid = _member(call)
        fl.watch(mid, call.data.get("minutes", WATCH_DEFAULT_MINUTES))

    async def _test_crash(call: ServiceCall) -> None:
        fl, mid = _member(call)
        if not fl.safety:
            raise ServiceValidationError("The crash check isn't running.")
        fl.safety.test(mid)

    async def _import(call: ServiceCall) -> dict[str, int]:
        # HA 2025.1's admin service helper cannot return responses. Apply the same
        # authorization here and register a response-capable service directly.
        if call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None:
                raise UnknownUser(context=call.context)
            if not user.is_admin:
                raise Unauthorized(context=call.context)
        fl, mid = _member(call)
        try:
            return await fl.async_import_owntracks(mid, call.data.get("days"), call.data.get("user"))
        except RecorderError as err:
            raise HomeAssistantError(str(err)) from err

    async def _check_in(call: ServiceCall) -> None:
        """Check in whoever pressed the button (their own login decides who that is)."""
        fl: ClanRadar | None = hass.data.get(DOMAIN)
        if not fl:
            raise ServiceValidationError("Clan Radar isn't set up yet.")
        user = await checkin.async_active_user(hass, call.context.user_id)
        member = call.data.get("member")
        place = checkin.clean_place(call.data.get("place"))  # blank or spaces: "where the map has me", as described
        await checkin.async_check_in(fl, user, checkin.member_from_action(fl, member) if member else None, place)

    # Anyone can call it, but only for themselves (see checkin.py).
    hass.services.async_register(
        DOMAIN, "check_in", _check_in,
        schema=vol.Schema({vol.Optional("member"): cv.string, vol.Optional("place"): cv.string}),
    )
    # Admin-only when a person calls them (automations and scripts still can).
    hass.services.async_register(
        DOMAIN, "import_owntracks", _import, supports_response=SupportsResponse.OPTIONAL,
        schema=vol.Schema({
            vol.Required("member"): cv.string, vol.Optional("user"): vol.All(cv.string, vol.Length(min=1, max=100)),
            vol.Optional("days"): vol.All(vol.Coerce(int), vol.Range(1, 3650)),
        }),
    )
    async_register_admin_service(
        hass, DOMAIN, "test_crash_alert", _test_crash, schema=vol.Schema({vol.Required("member"): cv.string})
    )
    async_register_admin_service(
        hass, DOMAIN, "watch", _watch,
        schema=vol.Schema({vol.Required("member"): cv.string, vol.Optional("minutes"): vol.All(int, vol.Range(1, 240))}),
    )
    return True


def _panel_exists(hass: HomeAssistant) -> bool:
    """Use the public helper where available and the HA 2025.1 registry otherwise."""
    panel_exists = getattr(frontend, "async_panel_exists", None)
    if panel_exists is not None:
        return panel_exists(hass, PANEL_PATH)
    return PANEL_PATH in hass.data.get(frontend.DATA_PANELS, {})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.title == OLD_NAME:
        hass.config_entries.async_update_entry(entry, title=NAME)
    # A home set up before the internal rename: its people, history, entities and alerts move into this one.
    moved = await async_bring_over(hass, entry)
    # Or one whose setup was deleted first, as the Marketplace asks. Only when an admin chose to.
    choice = hass.data.pop(BRING_BACK, None)
    brought_back = bool(choice) and await async_bring_back(hass)
    fl = ClanRadar(hass, entry)
    await fl.async_load()
    hass.data[DOMAIN] = fl
    entry.runtime_data = fl
    tell_old_cards(hass, CARD_VERSION, just_moved=moved or brought_back)

    async def _minute(_now) -> None:
        await fl.async_housekeeping()

    async def _daily(_now) -> None:
        await fl.async_prune()

    entry.async_on_unload(async_track_time_interval(hass, _minute, timedelta(seconds=30)))
    entry.async_on_unload(async_track_time_interval(hass, _daily, timedelta(hours=24)))
    entry.async_on_unload(entry.add_update_listener(_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if brought_back:
        await async_after_bring_back(hass, fl.members)
    await async_offer(hass, entry, declined=choice is False)
    hass.async_create_task(fl.async_prune())
    fl.relay_client = start_relay(fl)
    try:
        # HA 2025.1 has the panel registry but not async_panel_exists.
        # Keep the optional sidebar from blocking the tracking integration.
        if not _panel_exists(hass):
            await panel_custom.async_register_panel(
                hass, frontend_url_path=PANEL_PATH, webcomponent_name="clanradar-panel",
                sidebar_title="Clan Radar", sidebar_icon="mdi:radar",
                module_url="/clan_radar_static/clanradar-panel.js?v=3",
                require_admin=False, embed_iframe=False,
            )
            hass.data["clan_radar_owns_panel"] = True
    except Exception:
        _LOGGER.exception("Could not register Clan Radar sidebar; manual cards still work")
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    # Settings the hub reads live (the speeding speed, changed from the card) need no restart.
    fl = hass.data.get(DOMAIN)
    if fl is not None and getattr(fl, "skip_reload", False):
        fl.skip_reload = False
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        if hass.data.pop("clan_radar_owns_panel", False):
            frontend.async_remove_panel(hass, PANEL_PATH)
        fl: ClanRadar = hass.data.pop(DOMAIN)
        if getattr(fl, 'relay_client', None):
            await fl.relay_client.stop()
        await fl.async_unload()
    return ok
