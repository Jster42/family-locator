"""Setup wizard for Clan Radar."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import (
    CONF_CRASH_CHECK,
    CONF_GEOCODER_URL,
    CONF_PRIVATE_MODE,
    CONF_PUBLIC_URL,
    CONF_GEOCODER_BACKEND,
    CONF_RECORDER_URL,
    CONF_VALHALLA_URLS,
    CONF_MOVE_SPEED_MPH,
    CONF_RETENTION_DAYS,
    CONF_SPEEDING_MPH,
    DEFAULT_CRASH_CHECK,
    DEFAULT_MOVE_SPEED_MPH,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_SPEEDING_MPH,
    DOMAIN,
    GEOCODER_BACKEND_NOMINATIM,
    GEOCODER_BACKEND_PHOTON,
)
from .geocoder import clean_geocoder_backend, clean_geocoder_url
from .valhalla import clean_home_url, clean_urls


def clean_public_url(value: str) -> str | None:
    """A public https address like https://ha.example.com, or None if it isn't one phones can use."""
    from urllib.parse import urlparse  # noqa: PLC0415
    import ipaddress  # noqa: PLC0415

    v = (value or "").strip().rstrip("/")
    if v and "://" not in v:
        v = "https://" + v
    u = urlparse(v)
    if u.scheme != "https" or not u.hostname or u.path not in ("", "/") or u.query or u.fragment:
        return None
    try:
        ipaddress.ip_address(u.hostname)
        return None  # a bare IP address has no certificate phones will accept
    except ValueError:
        pass
    if "." not in u.hostname or u.hostname.endswith((".local", ".lan", ".home", ".internal")):
        return None
    return f"https://{u.netloc}"


def remote_access(hass: HomeAssistant, public_url: str | None = None) -> str | None:
    """How phones will reach this Home Assistant, or None if they can't."""
    if public_url:
        return public_url
    try:
        from homeassistant.components import cloud  # noqa: PLC0415

        if "cloud" in hass.config.components and cloud.async_active_subscription(hass):
            return "Home Assistant Cloud (Nabu Casa)"
    except Exception:  # noqa: BLE001
        pass
    try:
        url = get_url(hass, allow_internal=False, allow_ip=False, require_ssl=True, prefer_external=True)
    except NoURLAvailableError:
        return None
    return url


EXAMPLE_URL = "https://ha.example.com"
REMOTE_ACCESS_GUIDE = "https://github.com/hurrell87/clan-radar/blob/main/docs/remote-access.md"


class FamilyLocatorConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        via = remote_access(self.hass)
        if via is None:
            # Home Assistant doesn't know a public address (common with a Cloudflare Tunnel or a reverse
            # proxy: it works, but Home Assistant's "Internet" URL was never filled in). Ask for it (#43).
            return await self.async_step_public_url()
        if user_input is not None:
            return self.async_create_entry(title="Clan Radar", data={})
        return self.async_show_form(step_id="user", description_placeholders={"via": via})

    async def async_step_public_url(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = clean_public_url(user_input.get(CONF_PUBLIC_URL, ""))
            if url is None:
                errors[CONF_PUBLIC_URL] = "bad_url"
            else:
                return self.async_create_entry(title="Clan Radar", data={CONF_PUBLIC_URL: url})
        return self.async_show_form(
            step_id="public_url",
            data_schema=vol.Schema({vol.Required(CONF_PUBLIC_URL, default=(user_input or {}).get(CONF_PUBLIC_URL, "")): str}),
            errors=errors,
            description_placeholders={"guide_url": REMOTE_ACCESS_GUIDE, "example": EXAMPLE_URL},
        )

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return FamilyLocatorOptions()


class FamilyLocatorOptions(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            raw = str(user_input.get(CONF_PUBLIC_URL) or "").strip()
            if raw:
                url = clean_public_url(raw)
                if url is None:
                    errors[CONF_PUBLIC_URL] = "bad_url"
                else:
                    user_input = {**user_input, CONF_PUBLIC_URL: url}
            else:
                user_input = {**user_input, CONF_PUBLIC_URL: ""}  # empty: use Home Assistant's own address
            geo = str(user_input.get(CONF_GEOCODER_URL) or "").strip()
            if geo:
                url = clean_geocoder_url(geo)
                if url is None:
                    errors[CONF_GEOCODER_URL] = "bad_geocoder"
                else:
                    user_input = {**user_input, CONF_GEOCODER_URL: url}
            else:
                user_input = {**user_input, CONF_GEOCODER_URL: ""}  # empty: the public OpenStreetMap lookup
            for key, clean in ((CONF_VALHALLA_URLS, clean_urls), (CONF_RECORDER_URL, clean_home_url)):
                if not str(user_input.get(key) or "").strip():
                    user_input = {**user_input, key: ""}
                elif (url := clean(user_input[key])) is None:
                    errors[key] = "not_home"
                else:
                    user_input = {**user_input, key: url}
            if not errors:
                # Private mode is changed on the map, where it is explained: saving this form must never turn it off.
                private = self.config_entry.options.get(CONF_PRIVATE_MODE, False)
                return self.async_create_entry(data={**user_input, CONF_PRIVATE_MODE: private})
        o = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_RETENTION_DAYS, default=o.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS)):
                    vol.All(vol.Coerce(int), vol.Range(min=1, max=3650)),
                vol.Required(CONF_MOVE_SPEED_MPH, default=o.get(CONF_MOVE_SPEED_MPH, DEFAULT_MOVE_SPEED_MPH)):
                    vol.All(vol.Coerce(int), vol.Range(min=3, max=60)),
                vol.Required(CONF_CRASH_CHECK, default=o.get(CONF_CRASH_CHECK, DEFAULT_CRASH_CHECK)): bool,
                vol.Required(CONF_SPEEDING_MPH, default=o.get(CONF_SPEEDING_MPH, DEFAULT_SPEEDING_MPH)):
                    vol.All(vol.Coerce(int), vol.Range(min=30, max=120)),
                vol.Optional(CONF_PUBLIC_URL, description={"suggested_value": o.get(CONF_PUBLIC_URL, self.config_entry.data.get(CONF_PUBLIC_URL, ""))}): str,
                vol.Optional(CONF_GEOCODER_URL, description={"suggested_value": (user_input or o).get(CONF_GEOCODER_URL, "")}): str,
                vol.Required(CONF_GEOCODER_BACKEND, default=clean_geocoder_backend((user_input or o).get(CONF_GEOCODER_BACKEND))):
                    vol.In({GEOCODER_BACKEND_NOMINATIM: "Nominatim", GEOCODER_BACKEND_PHOTON: "Photon"}),
                vol.Optional(CONF_VALHALLA_URLS, description={"suggested_value": (user_input or o).get(CONF_VALHALLA_URLS, "")}): str,
                vol.Optional(CONF_RECORDER_URL, description={"suggested_value": (user_input or o).get(CONF_RECORDER_URL, "")}): str,
            }),
            errors=errors,
            description_placeholders={"example": EXAMPLE_URL},
        )
