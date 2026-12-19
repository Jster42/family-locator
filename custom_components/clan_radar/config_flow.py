"""Setup wizard for Clan Radar."""

from __future__ import annotations

from typing import Any
import re
import secrets
import asyncio
from homeassistant.helpers.storage import Store
import aiohttp
from homeassistant.helpers.aiohttp_client import async_get_clientsession

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType, SelectSelector, SelectSelectorConfig
from .trailvyu_relay import CONF_RELAY_ENABLED, CONF_RELAY_ID, CONF_RELAY_TOKEN
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import (
    CONF_CRASH_CHECK,
    CONF_GEOCODER_URL,
    CONF_GEOCODER_BACKEND,
    CONF_RECORDER_URL,
    CONF_VALHALLA_URLS,
    GEOCODER_BACKEND_NOMINATIM,
    GEOCODER_BACKEND_PHOTON,
    CONF_PUBLIC_URL,
    CONF_ZONE_SYNC_UNENCRYPTED,
    CONF_MOVE_SPEED_MPH,
    CONF_RETENTION_DAYS,
    CONF_SPEEDING_MPH,
    DEFAULT_CRASH_CHECK,
    DEFAULT_MOVE_SPEED_MPH,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_SPEEDING_MPH,
    DOMAIN,
    NAME,
    OLD_NAME,
)
from .migrate import BRING_BACK, async_bring_back_identity, async_found_family, old_entries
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


CONF_PAIRING_CODE = "relay_pairing_code"

async def setup_identity(hass):
    """Private stable identity, independent of the config entry lifecycle."""
    lock = hass.data.setdefault("clan_radar_pairing_lock", asyncio.Lock())
    async with lock:
        store = Store(hass, 1, "clan_radar.relay_identity", private=True)
        identity = await store.async_load()
        if not identity:
            identity = {"uid": secrets.token_hex(16), "secret": secrets.token_hex(32)}
            await store.async_save(identity)
        return identity

async def exchange_pairing(hass, code):
    if code and not re.fullmatch(r"[a-f0-9]{24}", code):
        raise ValueError("Invalid pairing code")
    identity = await setup_identity(hass)
    session = async_get_clientsession(hass)
    async with session.post(
        "https://clanradar.net/relay/v1/pair",
        json={"code": code, **identity}, timeout=aiohttp.ClientTimeout(total=15),
        allow_redirects=False,
    ) as response:
        if response.status not in (200, 201):
            raise ValueError("Pairing rejected")
        data = await response.json()
    installation = data.get("installation_id", "")
    token = data.get("tunnel_token", "")
    if not re.fullmatch(r"ha-[a-f0-9]{24}", installation) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid pairing response")
    return {CONF_RELAY_ENABLED: True, CONF_RELAY_ID: installation, CONF_RELAY_TOKEN: token}

async def register_household(hass, data):
    identity = await setup_identity(hass)
    session = async_get_clientsession(hass)
    async with session.post(
        "https://clanradar.net/relay/v1/households",
        json={
            "name": data["household_name"].strip(),
            "email": data["household_email"].strip(),
            "password": data["household_password"],
            **identity,
        },
        timeout=aiohttp.ClientTimeout(total=20),
        allow_redirects=False,
    ) as response:
        if response.status not in (200, 201):
            raise ValueError("Household registration rejected")
        result = await response.json()
    installation = result.get("installation_id", "")
    token = result.get("tunnel_token", "")
    if not re.fullmatch(r"ha-[a-f0-9]{24}", installation) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid registration response")
    return {CONF_RELAY_ENABLED: True, CONF_RELAY_ID: installation, CONF_RELAY_TOKEN: token}


def household_schema(user_input=None, default_web=False):
    values = user_input or {}
    return vol.Schema({
        vol.Required("household_name", description={"suggested_value": values.get("household_name", "")}): vol.All(str, vol.Length(min=1, max=80)),
        vol.Required("household_email", description={"suggested_value": values.get("household_email", "")}): TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL)),
        vol.Required("household_password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        vol.Optional("web_view_all_members", default=values.get("web_view_all_members", default_web)): bool,
    })


EXAMPLE_URL = "https://ha.example.com"
REMOTE_ACCESS_GUIDE = "https://github.com/hurrell87/Clan-Radar/blob/main/docs/remote-access.md"


BACKUP_FIRST = vol.Schema({vol.Required("backup", default=False): bool})


class ClanRadarConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    _bring_back: bool | None = None  # what they chose, when a family from before the rename is still here
    _names = ""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if old_entries(self.hass):
            return await self.async_step_bring_over()
        if names := await async_found_family(self.hass):
            self._names = ", ".join(names)
            return await self.async_step_found()
        return self._connect()

    async def async_step_found(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="found", menu_options=["bring_back", "start_new"], description_placeholders={"names": self._names},
        )

    def _connect(self) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["relay_new", "relay_existing", "direct"])

    async def async_step_bring_back(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The old setup was deleted (the Marketplace asks for that), its family was not."""
        errors = {}
        if user_input is not None:
            if user_input.get("backup"):
                self._bring_back = True
                await async_bring_back_identity(self.hass)
                return self._connect()
            errors["base"] = "backup_first"
        return self.async_show_form(
            step_id="bring_back", data_schema=BACKUP_FIRST, errors=errors, description_placeholders={"names": self._names},
        )

    async def async_step_start_new(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self._bring_back = False
        return self._connect()

    @callback
    def async_create_entry(self, **kwargs: Any) -> ConfigFlowResult:
        if self._bring_back is not None:
            self.hass.data[BRING_BACK] = self._bring_back  # read by the setup that starts right after this
        return super().async_create_entry(**kwargs)

    async def async_step_bring_over(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Set up before the internal rename: keep everything (see migrate.py)."""
        errors = {}
        if user_input is not None and not user_input.get("backup"):
            errors["base"] = "backup_first"
        elif user_input is not None:
            old = old_entries(self.hass)[0]
            title = old.title if old.title and old.title != OLD_NAME else NAME
            return self.async_create_entry(title=title, data=dict(old.data), options=dict(old.options))
        return self.async_show_form(step_id="bring_over", data_schema=BACKUP_FIRST, errors=errors)

    async def async_step_relay_new(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                settings = await register_household(self.hass, user_input)
            except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, OSError):
                errors["base"] = "bad_registration"
            else:
                return self.async_create_entry(title=NAME, data={**settings, "web_view_all_members": user_input.get("web_view_all_members", False)})
        return self.async_show_form(step_id="relay_new", data_schema=household_schema(user_input), errors=errors)

    async def async_step_relay_existing(self, user_input=None):
        return await self._relay_form("relay_existing", user_input)

    async def _relay_form(self, step_id, user_input):
        errors = {}
        if user_input is not None:
            code = str(user_input.get(CONF_PAIRING_CODE, "") or "").strip().lower()
            try:
                settings = await exchange_pairing(self.hass, code)
            except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, OSError):
                errors["base"] = "bad_pairing"
            else:
                return self.async_create_entry(title=NAME, data={**settings, "web_view_all_members": user_input.get("web_view_all_members", False)})
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({
                vol.Optional(CONF_PAIRING_CODE): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional("web_view_all_members", default=False): bool,
            }),
            errors=errors,
            description_placeholders={"portal": "https://clanradar.net/account"},
        )

    async def async_step_direct(self, user_input=None):
        via = remote_access(self.hass)
        if via is None:
            return await self.async_step_public_url()
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(step_id="direct", description_placeholders={"via": via})

    async def async_step_public_url(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = clean_public_url(user_input.get(CONF_PUBLIC_URL, ""))
            if url is None:
                errors[CONF_PUBLIC_URL] = "bad_url"
            else:
                return self.async_create_entry(title=NAME, data={CONF_PUBLIC_URL: url})
        return self.async_show_form(
            step_id="public_url",
            data_schema=vol.Schema({vol.Required(CONF_PUBLIC_URL, default=(user_input or {}).get(CONF_PUBLIC_URL, "")): str}),
            errors=errors,
            description_placeholders={"guide_url": REMOTE_ACCESS_GUIDE, "example": EXAMPLE_URL},
        )

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return ClanRadarOptions()


class ClanRadarOptions(OptionsFlow):
    async def async_step_init(self, user_input=None):
        return self.async_show_menu(
            step_id="init", menu_options=["relay_setup", "relay_recover", "direct_access", "settings"],
        )

    async def async_step_direct_access(self, user_input=None):
        current = {**self.config_entry.data, **self.config_entry.options}
        errors = {}
        if user_input is not None:
            raw = str(user_input.get(CONF_PUBLIC_URL) or "").strip()
            url = clean_public_url(raw) if raw else None
            if raw and (not url or url in ("https://trailvyu.com", "https://www.trailvyu.com", "https://clanradar.net", "https://www.clanradar.net")):
                errors[CONF_PUBLIC_URL] = "bad_url"
            elif not remote_access(self.hass, url):
                errors["base"] = "no_connection"
            else:
                return self.async_create_entry(data={**current, CONF_RELAY_ENABLED: False, CONF_PUBLIC_URL: url or ""})
        saved = current.get(CONF_PUBLIC_URL, "")
        return self.async_show_form(
            step_id="direct_access",
            data_schema=vol.Schema({vol.Optional(CONF_PUBLIC_URL, description={"suggested_value": saved if saved not in ("https://trailvyu.com", "https://www.trailvyu.com", "https://clanradar.net", "https://www.clanradar.net") else ""}): str}),
            errors=errors,
            description_placeholders={"example": EXAMPLE_URL},
        )

    async def async_step_relay_setup(self, user_input=None):
        current = {**self.config_entry.data, **self.config_entry.options}
        if current.get(CONF_RELAY_ID) and current.get(CONF_RELAY_TOKEN):
            return await self.async_step_relay_recover()
        errors = {}
        if user_input is not None:
            try:
                settings = await register_household(self.hass, user_input)
            except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, OSError):
                errors["base"] = "bad_registration"
            else:
                return self.async_create_entry(data={**current, **settings, "web_view_all_members": user_input.get("web_view_all_members", current.get("web_view_all_members", False))})
        return self.async_show_form(step_id="relay_setup", data_schema=household_schema(user_input, default_web=current.get("web_view_all_members", False)), errors=errors)

    async def async_step_relay_recover(self, user_input=None):
        return await self._relay_options("relay_recover", user_input)

    async def _relay_options(self, step_id, user_input):
        current = {**self.config_entry.data, **self.config_entry.options}
        errors = {}
        if user_input is not None:
            code = str(user_input.get(CONF_PAIRING_CODE) or "").strip().lower()
            try:
                if not code and current.get(CONF_RELAY_ID) and current.get(CONF_RELAY_TOKEN):
                    # Preserve an existing manual installation rather than allocate another one.
                    settings = {CONF_RELAY_ENABLED: True}
                elif code and current.get(CONF_RELAY_ID) and current.get(CONF_RELAY_TOKEN):
                    errors["base"] = "already_linked"
                    settings = {}
                else:
                    settings = await exchange_pairing(self.hass, code)
            except (aiohttp.ClientError, TimeoutError, ValueError, TypeError, OSError):
                errors["base"] = "bad_pairing"
            if not errors:
                return self.async_create_entry(data={**current, **settings, "web_view_all_members": user_input.get("web_view_all_members", current.get("web_view_all_members", False))})
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({
                vol.Optional(CONF_PAIRING_CODE): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional("web_view_all_members", default=current.get("web_view_all_members", False)): bool,
            }),
            errors=errors,
            description_placeholders={"portal": "https://clanradar.net/account"},
        )

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
            previous = {**self.config_entry.data, **self.config_entry.options}
            for key, clean in ((CONF_VALHALLA_URLS, clean_urls), (CONF_RECORDER_URL, clean_home_url)):
                raw = str(user_input.get(key) or "")
                if not raw.strip():
                    user_input[key] = ""
                elif (url := clean(raw)) is None:
                    errors[key] = "not_home"
                else:
                    user_input[key] = url
            fl = self.hass.data.get(DOMAIN)
            selected = user_input.get("web_view_members", [])
            user_input["web_view_members"] = [mid for mid in selected if fl and mid in fl.members]
            if not errors:
                return self.async_create_entry(data={**previous, **user_input})  # retain private mode and relay settings
        o = {**self.config_entry.data, **self.config_entry.options}
        fl = self.hass.data.get(DOMAIN)
        members = fl.members if fl else {}
        choices = [{"value": mid, "label": m["name"]} for mid, m in members.items()]
        selected = [mid for mid in o.get("web_view_members", []) if mid in members]
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema({
                vol.Optional("web_view_all_members", default=o.get("web_view_all_members", False)): bool,
                vol.Optional("web_view_members", default=selected): SelectSelector(SelectSelectorConfig(options=choices, multiple=True)),
                vol.Optional("web_view_history", default=o.get("web_view_history", False)): bool,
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
                vol.Required(CONF_ZONE_SYNC_UNENCRYPTED, default=o.get(CONF_ZONE_SYNC_UNENCRYPTED, False)): bool,
            }),
            errors=errors,
            description_placeholders={"example": EXAMPLE_URL},
        )
