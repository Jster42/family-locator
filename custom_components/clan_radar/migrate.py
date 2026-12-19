"""Bring over a home that was set up before Clan Radar had its own internal name.

Up to 0.9.1 the integration's internal id was OLD_DOMAIN below. Home Assistant can't rename a domain in
place, so after updating, an admin adds Clan Radar once (Settings → Devices & services → Add integration),
agrees to bring the family over, and this moves everything across:

- settings and options, people and their phone links (no phone has to be set up again),
- location history, Find My sign-ins and the clanradar.net pairing,
- entities with their history (renamed to clan_radar_…), devices, and which person each tracker belongs to,
- the alerts made on the Clan Radar map.

The old setup is then removed. This file is the only place the old id is still written.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_COMPONENT_LOADED
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DB_DIR, DOMAIN, FINDMY_DIR, STORAGE_KEY, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)

OLD_DOMAIN = "family_locator"
OLD_ALERT_PREFIX = "fl_"
OLD_RULE_KEY = "fl_rule"
ALERT_PREFIX = "cr_"
RULE_KEY = "cr_rule"


@callback
def tell_old_cards(hass: HomeAssistant, card_version: str) -> None:
    """Pages still showing a card from before the rename ask under the old id. Answer just that one question, with the
    version that's installed now and nothing else, so cards from 0.9.1 on refresh themselves (`_freshCard`)."""

    @websocket_api.websocket_command({vol.Required("type"): f"{OLD_DOMAIN}/members", vol.Optional("page"): str})
    @callback
    def answer(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
        connection.send_result(msg["id"], {"card": card_version, "members": []})

    websocket_api.async_register_command(hass, answer)
    # The old card only asks while it sees its integration running.
    hass.config.components.add(OLD_DOMAIN)
    hass.bus.async_fire(EVENT_COMPONENT_LOADED, {"component": OLD_DOMAIN})


def old_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Setups left from before the rename."""
    return hass.config_entries.async_entries(OLD_DOMAIN)


def new_id(text: str) -> str:
    return text.replace(OLD_DOMAIN, DOMAIN)


async def _copy_saved(hass: HomeAssistant) -> None:
    """The family file and the clanradar.net pairing.

    Home Assistant lists .storage once at startup, so a file put there by hand counts as missing: the family would
    load empty and then be saved over. So write through Store, read it back, and only then go on. The old files stay
    where they are as a safety copy.
    """
    for old_key, new_key, private in (
        (f"{OLD_DOMAIN}.members", STORAGE_KEY, False),
        (f"{OLD_DOMAIN}.relay_identity", f"{DOMAIN}.relay_identity", True),
    ):
        data = await Store(hass, STORAGE_VERSION, old_key, private=private).async_load()
        store: Store = Store(hass, STORAGE_VERSION, new_key, private=private)
        if data is None or await store.async_load() is not None:
            continue
        data = json.loads(new_id(json.dumps(data)))  # the tracker names kept with each person, too
        await store.async_save(data)
        if await Store(hass, STORAGE_VERSION, new_key, private=private).async_load() != data:
            raise HomeAssistantError(f"Couldn't save {new_key}; nothing was removed")


def _move_files(config_dir: str) -> None:
    storage = os.path.join(config_dir, ".storage")
    for old, new in (
        (os.path.join(config_dir, OLD_DOMAIN), os.path.join(config_dir, DB_DIR)),
        (os.path.join(storage, f"{OLD_DOMAIN}_findmy"), os.path.join(storage, FINDMY_DIR)),
    ):
        if os.path.isdir(old) and not os.path.exists(new):
            shutil.move(old, new)


def _move_alerts(path: str) -> list[tuple[str, str]]:
    """Alerts made on the map: new ids, the driving event they listen for, and the trackers they watch."""
    from homeassistant.util.file import write_utf8_file_atomic  # noqa: PLC0415
    from homeassistant.util.yaml import dump, load_yaml  # noqa: PLC0415

    if not os.path.exists(path):
        return []
    data = load_yaml(path)
    if not isinstance(data, list):
        return []
    moved: list[tuple[str, str]] = []
    for i, a in enumerate(data):
        if not isinstance(a, dict):
            continue
        aid, variables = str(a.get("id") or ""), a.get("variables")
        if not aid.startswith(OLD_ALERT_PREFIX) or not isinstance(variables, dict) or OLD_RULE_KEY not in variables:
            continue
        nid = ALERT_PREFIX + aid[len(OLD_ALERT_PREFIX):]
        text = new_id(json.dumps(a))  # only the map's own alerts: every old id in them is one that was just renamed
        text = text.replace(f'"tag": "{aid}"', f'"tag": "{nid}"')
        b: dict[str, Any] = json.loads(text)
        b["id"] = nid
        b["variables"] = {(RULE_KEY if k == OLD_RULE_KEY else k): v for k, v in b["variables"].items()}
        data[i] = b
        moved.append((aid, nid))
    if moved:
        write_utf8_file_atomic(path, dump(data))
    return moved


def _move_registries(hass: HomeAssistant, entry: ConfigEntry, old: ConfigEntry, renamed: dict[str, str]) -> None:
    entities = er.async_get(hass)
    for e in list(er.async_entries_for_config_entry(entities, old.entry_id)):
        try:
            if hass.states.get(e.entity_id) is not None:
                hass.states.async_remove(e.entity_id)  # the "unavailable" left by the missing old setup
            entities.async_update_entity_platform(
                e.entity_id, DOMAIN, new_config_entry_id=entry.entry_id, new_unique_id=new_id(e.unique_id)
            )
            target = new_id(e.entity_id)
            if target != e.entity_id and entities.async_get(target) is None:
                entities.async_update_entity(e.entity_id, new_entity_id=target)  # history follows the rename
                renamed[e.entity_id] = target
        except ValueError as err:
            _LOGGER.warning("Couldn't bring %s over: %s", e.entity_id, err)
    # Devices after their entities: dropping the old setup from a device deletes entities still on it.
    devices = dr.async_get(hass)
    for d in dr.async_entries_for_config_entry(devices, old.entry_id):
        devices.async_update_device(
            d.id,
            add_config_entry_id=entry.entry_id,
            new_identifiers={(DOMAIN if a == OLD_DOMAIN else a, b) for a, b in d.identifiers},
        )
        devices.async_update_device(d.id, remove_config_entry_id=old.entry_id)


async def _relink_people(hass: HomeAssistant, renamed: dict[str, str]) -> None:
    """People keep their phones: Home Assistant doesn't follow a renamed tracker in a person's list."""
    persons = hass.data.get("person")
    if not renamed or not persons:
        return
    storage = getattr(persons, "storage_collection", None) or persons[1]  # a tuple before HA 2026.12
    yaml = getattr(persons, "yaml_collection", None) or persons[0]
    for p in list(storage.async_items()):
        trackers = p.get("device_trackers") or []
        if any(t in renamed for t in trackers):
            await storage.async_update_item(p["id"], {"device_trackers": [renamed.get(t, t) for t in trackers]})
    for p in yaml.async_items():  # people written in configuration.yaml can't be changed from here
        if any(t in renamed for t in p.get("device_trackers") or []):
            _LOGGER.warning("Update %s in configuration.yaml: its trackers were renamed %s", p.get("name"), renamed)


async def _bring_alerts(hass: HomeAssistant) -> list[tuple[str, str]]:
    moved = await hass.async_add_executor_job(_move_alerts, hass.config.path("automations.yaml"))
    if moved:
        entities = er.async_get(hass)
        for aid, nid in moved:
            if eid := entities.async_get_entity_id("automation", "automation", aid):
                entities.async_update_entity(eid, new_unique_id=nid)
        if hass.services.has_service("automation", "reload"):
            await hass.services.async_call("automation", "reload", blocking=True)
    return moved


NOTE_ID = f"{DOMAIN}_rename"


@callback
def _notify_own_automations(hass: HomeAssistant, renamed: dict[str, str]) -> None:
    """Point admins at any of their OWN automations, scripts or dashboards that still name the old trackers.

    The map's own alerts are moved for them; everything written by hand is left alone (it could name anything),
    so a one-time notice lists the trackers that were renamed, old name to new.
    """
    trackers = sorted((old, new) for old, new in renamed.items() if old.startswith("device_tracker."))
    if not trackers:
        return
    from homeassistant.components import persistent_notification  # noqa: PLC0415

    lines = "\n".join(f"- `{old}` → `{new}`" for old, new in trackers)
    persistent_notification.async_create(
        hass,
        (
            "Your family, their location history and the map's own alerts all moved over to Clan Radar's new "
            "names automatically — nothing to do there.\n\n"
            "If **you** wrote any automations, scripts or dashboard cards that name the old trackers, update "
            "them to the new names:\n\n"
            f"{lines}\n\n"
            "Any other entities you used follow the same pattern: `family_locator_…` becomes `clan_radar_…`."
        ),
        title="Clan Radar: update your own automations",
        notification_id=NOTE_ID,
    )


async def async_bring_over(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Move a setup from before the rename into this one. False when there is none."""
    olds = old_entries(hass)
    if not olds:
        return False
    for old in olds:
        if old.state is ConfigEntryState.LOADED:  # the old files are still installed
            await hass.config_entries.async_unload(old.entry_id)
    await _copy_saved(hass)
    await hass.async_add_executor_job(_move_files, hass.config.config_dir)
    renamed: dict[str, str] = {}
    for old in olds:
        _move_registries(hass, entry, old, renamed)
    await _relink_people(hass, renamed)
    # People come first: a mistake in someone's YAML files must never keep the family offline.
    try:
        moved = await _bring_alerts(hass)
    except Exception:  # noqa: BLE001 - logged, and everything else is already across
        moved = []
        _LOGGER.exception("The family is across, but the map's alerts couldn't all be updated. Check automations.yaml")
    for old in olds:
        await hass.config_entries.async_remove(old.entry_id)
    _notify_own_automations(hass, renamed)
    _LOGGER.info("Brought the family over from before the rename (%d alerts)", len(moved))
    return True
