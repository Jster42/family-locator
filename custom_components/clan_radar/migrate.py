"""Bring over a home that was set up before Clan Radar had its own internal name.

Up to 0.9.1 the integration's internal id was OLD_DOMAIN below. Home Assistant can't rename a domain in
place, so after updating, an admin adds Clan Radar once (Settings → Devices & services → Add integration),
agrees to bring the family over, and this moves everything across:

- settings and options, people and their phone links (no phone has to be set up again),
- location history, Find My sign-ins and the clanradar.net pairing,
- entities with their history (renamed to clan_radar_…), devices, and which person each tracker belongs to,
- the alerts made on the Clan Radar map.

The old setup is then removed. This file is the only place the old id is still written.

Home Assistant's Marketplace (2026.11 on) won't update across the new id: it tells people to uninstall and install again.
That deletes the old setup, but not the files it kept, so `async_found_family` looks for them and `async_bring_back` puts
them in place. Only what Home Assistant itself kept with the old setup is gone: its settings and the entities' own history.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_COMPONENT_LOADED
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store

from .const import DB_DIR, DB_FILE, DOMAIN, FINDMY_DIR, STORAGE_KEY, STORAGE_VERSION
from .i18n import tr

_LOGGER = logging.getLogger(__name__)

OLD_DOMAIN = "family_locator"
OLD_ALERT_PREFIX = "fl_"
OLD_RULE_KEY = "fl_rule"
ALERT_PREFIX = "cr_"
RULE_KEY = "cr_rule"


# Everything else a page from before the rename can ask for.
OLD_COMMANDS = (
    "access/list", "access/set", "add", "address/set", "color/set", "driving_report", "findmy_link", "findmy_stop", "geocode",
    "hidden/set", "home/set", "invite", "places/set", "remove", "roads/home", "roads/match", "set_app_backup", "set_source",
    "settings/set", "sources", "things/set", "track", "travel/end", "travel/set", "watch",
)
REFRESH = "Clan Radar was updated. Refresh this page (Ctrl + Shift + R), or close the app and open it again"


@callback
def tell_old_cards(hass: HomeAssistant, card_version: str, just_moved: bool = False) -> None:
    """Pages still showing a card from before the rename ask under the old id. Answer just one question, with the
    version that's installed now and nothing else, so cards from 0.9.1 on refresh themselves (`_freshCard`). Older ones
    can't: whatever they try says to refresh the page, instead of "Unknown command"."""

    @websocket_api.websocket_command({vol.Required("type"): f"{OLD_DOMAIN}/members", vol.Optional("page"): str})
    @callback
    def answer(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
        connection.send_result(msg["id"], {"card": card_version, "members": []})

    websocket_api.async_register_command(hass, answer)

    @callback
    def refresh(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
        connection.send_error(msg["id"], "old_page", tr(REFRESH))

    any_fields = vol.Schema({vol.Required("id"): int, vol.Required("type"): str}, extra=vol.ALLOW_EXTRA)
    for command in OLD_COMMANDS:
        websocket_api.async_register_command(hass, f"{OLD_DOMAIN}/{command}", refresh, any_fields)
    # The old card only asks while it sees its integration running. Only on the start that brings the family over, when
    # such pages are open. It must not stay in top_level_components: Home Assistant loads icons and translations for
    # everything in there, and one integration it can't find leaves every default icon empty (#138, #143).
    top_level = getattr(hass.config, "top_level_components", None)
    if just_moved and top_level is not None:
        hass.config.components.add(OLD_DOMAIN)
        top_level.discard(OLD_DOMAIN)
        hass.bus.async_fire(EVENT_COMPONENT_LOADED, {"component": OLD_DOMAIN})


def old_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Setups left from before the rename."""
    return hass.config_entries.async_entries(OLD_DOMAIN)


def new_id(text: str) -> str:
    return text.replace(OLD_DOMAIN, DOMAIN)


MEMBERS = (f"{OLD_DOMAIN}.members", STORAGE_KEY, False)
IDENTITY = (f"{OLD_DOMAIN}.relay_identity", f"{DOMAIN}.relay_identity", True)


async def _copy_saved(hass: HomeAssistant, files=(MEMBERS, IDENTITY), empty_is_missing: bool = False) -> None:
    """The family file and the clanradar.net pairing.

    Home Assistant lists .storage once at startup, so a file put there by hand counts as missing: the family would
    load empty and then be saved over. So write through Store, read it back, and only then go on. The old files stay
    where they are as a safety copy.
    """
    for old_key, new_key, private in files:
        data = await Store(hass, STORAGE_VERSION, old_key, private=private).async_load()
        store: Store = Store(hass, STORAGE_VERSION, new_key, private=private)
        kept = None if data is None else await store.async_load()
        if data is None or (kept is not None and not (empty_is_missing and not kept.get("members"))):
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


def _people(persons) -> tuple[Any, Any]:
    """Home Assistant's own list of people, and the ones written in configuration.yaml."""
    storage = getattr(persons, "storage_collection", None) or persons[1]  # a tuple before HA 2026.12
    return storage, getattr(persons, "yaml_collection", None) or persons[0]


async def _relink_people(hass: HomeAssistant, renamed: dict[str, str]) -> None:
    """People keep their phones: Home Assistant doesn't follow a renamed tracker in a person's list."""
    persons = hass.data.get("person")
    if not renamed or not persons:
        return
    storage, yaml = _people(persons)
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


# ---- the old setup was deleted, its files were not ----

BRING_BACK = f"{DOMAIN}_bring_back"  # hass.data: what the admin chose, until the setup that follows reads it
ISSUE_ID = "family_found"


async def async_found_family(hass: HomeAssistant) -> list[str]:
    """Names of the people a deleted setup left behind; empty when there's nothing to bring back.

    Homes that already moved keep the old family file as a safety copy, but their history folder was moved away. So the
    history still being in its old place is what tells a left-behind family from one that's already here.
    """
    if old_entries(hass):
        return []
    history = hass.config.path(OLD_DOMAIN, DB_FILE)
    if not await hass.async_add_executor_job(os.path.isfile, history):
        return []
    here = await Store(hass, STORAGE_VERSION, STORAGE_KEY).async_load()
    if here and here.get("members"):
        return []
    left = await Store(hass, STORAGE_VERSION, MEMBERS[0]).async_load()
    return sorted(str(m.get("name") or mid) for mid, m in ((left or {}).get("members") or {}).items())


async def async_bring_back_identity(hass: HomeAssistant) -> None:
    """Before connecting to clanradar.net again, so it's recognised as the same home."""
    await _copy_saved(hass, (IDENTITY,))


def _swap_folders(config_dir: str) -> list[tuple[str, str]]:
    """Old history and Find My sign-ins into place. What an empty new home made there is set aside, not deleted."""
    storage = os.path.join(config_dir, ".storage")
    done: list[tuple[str, str]] = []
    try:
        for old, new in (
            (os.path.join(config_dir, OLD_DOMAIN), os.path.join(config_dir, DB_DIR)),
            (os.path.join(storage, f"{OLD_DOMAIN}_findmy"), os.path.join(storage, FINDMY_DIR)),
        ):
            if not os.path.isdir(old):
                continue
            if os.path.exists(new):
                aside = f"{new}_empty_{int(time.time())}"
                os.rename(new, aside)
                done.append((new, aside))
            os.rename(old, new)
            done.append((old, new))
    except OSError:
        _swap_back(done)
        raise
    return done


def _swap_back(done: list[tuple[str, str]]) -> None:
    for was, now in reversed(done):
        os.rename(now, was)


async def async_bring_back(hass: HomeAssistant) -> bool:
    """Put a left-behind family in place, before the hub loads. All of it or nothing."""
    if not await async_found_family(hass):
        return False
    try:
        swapped = await hass.async_add_executor_job(_swap_folders, hass.config.config_dir)
        try:
            await _copy_saved(hass, (MEMBERS,), empty_is_missing=True)
        except Exception:
            await hass.async_add_executor_job(_swap_back, swapped)
            raise
    except Exception:  # noqa: BLE001 - logged; Clan Radar still starts, and offers it again
        _LOGGER.exception("Couldn't bring the family back. Nothing was lost; it's offered again under Settings")
        return False
    await _copy_saved(hass, (IDENTITY,))
    _LOGGER.info("Brought back a family from before the rename")
    return True


async def async_after_bring_back(hass: HomeAssistant, members: dict[str, dict[str, Any]]) -> None:
    """Once the trackers exist: the map's alerts, and each person's tracker, which Home Assistant took off them when
    the old setup was deleted."""
    entities = er.async_get(hass)
    persons = hass.data.get("person")
    renamed: dict[str, str] = {}
    for mid, m in members.items():
        tracker = entities.async_get_entity_id("device_tracker", DOMAIN, f"{DOMAIN}_{mid}")
        if not tracker:
            continue
        renamed[f"device_tracker.{OLD_DOMAIN}_{mid}"] = tracker
        person = entities.async_get(m.get("person") or "")
        if not persons or not person:
            continue
        storage, _yaml = _people(persons)
        item = next((p for p in storage.async_items() if p["id"] == person.unique_id), None)
        if item and tracker not in (have := item.get("device_trackers") or []):
            try:
                await storage.async_update_item(item["id"], {"device_trackers": [tracker, *have]})
            except Exception:  # noqa: BLE001 - one person's link must not stop the others
                _LOGGER.exception("Couldn't link %s to their phone again. Pick it under Settings → People", m.get("name"))
    try:
        await _bring_alerts(hass)
    except Exception:  # noqa: BLE001 - logged, and everything else is already here
        _LOGGER.exception("The family is back, but the map's alerts couldn't all be updated. Check automations.yaml")
    _notify_own_automations(hass, renamed)


async def async_offer(hass: HomeAssistant, entry: ConfigEntry, declined: bool) -> None:
    """Clan Radar is empty while a family is waiting: say so under Settings, with a button to bring it back."""
    names = await async_found_family(hass)
    if not names:
        ir.async_delete_issue(hass, DOMAIN, ISSUE_ID)
        return
    ir.async_create_issue(
        hass, DOMAIN, ISSUE_ID, is_fixable=True, is_persistent=False, severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_ID, translation_placeholders={"names": ", ".join(names)},
        data={"entry_id": entry.entry_id, "names": ", ".join(names)},
    )
    if declined:  # they chose to start new: kept under "ignored" in case they change their mind
        ir.async_ignore_issue(hass, DOMAIN, ISSUE_ID, True)
