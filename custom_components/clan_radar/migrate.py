"""Bring over a home that was set up before Clan Radar had its own internal name.

Up to 0.8.13 the integration's internal id was OLD_DOMAIN below. Home Assistant can't rename a domain in
place, so after updating, an admin adds Clan Radar once (Settings → Devices & services → Add integration),
agrees to bring the family over, and this moves everything across:

- settings and options, people and their phone links (no phone has to be set up again),
- location history and Find My sign-ins,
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

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DB_DIR, DOMAIN, FINDMY_DIR, STORAGE_KEY

_LOGGER = logging.getLogger(__name__)

OLD_DOMAIN = "family_locator"
OLD_ALERT_PREFIX = "fl_"
OLD_RULE_KEY = "fl_rule"
ALERT_PREFIX = "cr_"
RULE_KEY = "cr_rule"


def old_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Setups left from before the rename."""
    return hass.config_entries.async_entries(OLD_DOMAIN)


def new_id(text: str) -> str:
    return text.replace(OLD_DOMAIN, DOMAIN)


def _move_files(config_dir: str) -> None:
    storage = os.path.join(config_dir, ".storage")
    old_store, new_store = os.path.join(storage, f"{OLD_DOMAIN}.members"), os.path.join(storage, STORAGE_KEY)
    if os.path.exists(old_store) and not os.path.exists(new_store):
        with open(old_store, encoding="utf-8") as f:
            text = new_id(f.read())  # its key, and the tracker names kept with each person
        with open(new_store + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(new_store + ".tmp", new_store)
        os.remove(old_store)
    for old, new in (
        (os.path.join(config_dir, OLD_DOMAIN), os.path.join(config_dir, DB_DIR)),
        (os.path.join(storage, f"{OLD_DOMAIN}_findmy"), os.path.join(storage, FINDMY_DIR)),
    ):
        if os.path.isdir(old) and not os.path.exists(new):
            shutil.move(old, new)


def _move_alerts(path: str) -> list[tuple[str, str]]:
    """Alerts made on the map: new ids, and the new name of the driving event they listen for."""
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
        text = json.dumps(a).replace(f'"{OLD_DOMAIN}_driving_event"', f'"{DOMAIN}_driving_event"')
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
    storage = persons[1]
    for p in list(storage.async_items()):
        trackers = p.get("device_trackers") or []
        if any(t in renamed for t in trackers):
            await storage.async_update_item(p["id"], {"device_trackers": [renamed.get(t, t) for t in trackers]})
    for p in persons[0].async_items():  # people written in configuration.yaml can't be changed from here
        if any(t in renamed for t in p.get("device_trackers") or []):
            _LOGGER.warning("Update %s in configuration.yaml: its trackers were renamed %s", p.get("name"), renamed)


async def async_bring_over(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Move a setup from before the rename into this one. False when there is none."""
    olds = old_entries(hass)
    if not olds:
        return False
    for old in olds:
        if old.state is ConfigEntryState.LOADED:  # the old files are still installed
            await hass.config_entries.async_unload(old.entry_id)
    await hass.async_add_executor_job(_move_files, hass.config.config_dir)
    renamed: dict[str, str] = {}
    for old in olds:
        _move_registries(hass, entry, old, renamed)
    await _relink_people(hass, renamed)
    moved = await hass.async_add_executor_job(_move_alerts, hass.config.path("automations.yaml"))
    if moved:
        entities = er.async_get(hass)
        for aid, nid in moved:
            if eid := entities.async_get_entity_id("automation", "automation", aid):
                entities.async_update_entity(eid, new_unique_id=nid)
        if hass.services.has_service("automation", "reload"):
            await hass.services.async_call("automation", "reload", blocking=True)
    for old in olds:
        await hass.config_entries.async_remove(old.entry_id)
    _LOGGER.info("Brought the family over from before the rename (%d alerts)", len(moved))
    return True
