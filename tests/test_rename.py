"""The internal rename: a home set up under the old internal id moves into clan_radar with nothing lost."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries, data_entry_flow
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.icon import async_get_icons
from homeassistant.setup import async_setup_component

from custom_components.clan_radar.const import DOMAIN, STORAGE_KEY
from custom_components.clan_radar.migrate import OLD_DOMAIN

ALERT = """- id: fl_1700000000000
  alias: 'Family Alert: speeding'
  mode: queued
  variables:
    fl_rule:
      type: speeding
  triggers:
  - trigger: event
    event_type: family_locator_driving_event
  - trigger: state
    entity_id: device_tracker.family_locator_sam
  actions:
  - action: notify.mobile_app_mom
    data:
      message: hi
      data:
        tag: fl_1700000000000
- id: '1690000000'
  alias: My own automation, about family_locator
  triggers: []
  actions: []
"""


@dataclass
class PersonData:
    """How Home Assistant 2026.12 keeps its people: named fields instead of a tuple (#132)."""

    entity_component: Any
    storage_collection: Any
    yaml_collection: Any


def test_internal_id():
    assert DOMAIN == "clan_radar"


@pytest.mark.parametrize("person_data", ["tuple", "dataclass"])
async def test_old_home_is_brought_over(hass, tmp_path, hass_storage, person_data):
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "person", {})
    yaml_people, people, person_entities = hass.data["person"]
    if person_data == "dataclass":
        hass.data["person"] = PersonData(person_entities, people, yaml_people)
    assert await async_setup_component(hass, "persistent_notification", {})
    loaded = []
    hass.bus.async_listen("component_loaded", lambda e: loaded.append(e.data["component"]))
    cfg = hass.config.config_dir
    os.makedirs(os.path.join(cfg, ".storage", f"{OLD_DOMAIN}_findmy"), exist_ok=True)
    os.makedirs(os.path.join(cfg, OLD_DOMAIN), exist_ok=True)
    with sqlite3.connect(os.path.join(cfg, OLD_DOMAIN, "points.db")) as db:
        db.execute("CREATE TABLE kept (v TEXT)")
        db.execute("INSERT INTO kept VALUES ('history')")
    hass_storage[f"{OLD_DOMAIN}.members"] = {"version": 1, "key": f"{OLD_DOMAIN}.members", "data": {"members": {
        "sam": {"id": "sam", "name": "Sam", "tid": "SA", "webhook_id": "samhook", "tracker": f"device_tracker.{OLD_DOMAIN}_sam"}}}}
    hass_storage[f"{OLD_DOMAIN}.relay_identity"] = {"version": 1, "key": f"{OLD_DOMAIN}.relay_identity", "data": {"id": "ha-abc"}}
    with open(os.path.join(cfg, "automations.yaml"), "w") as f:
        f.write(ALERT)

    old = MockConfigEntry(domain=OLD_DOMAIN, title="Our family", data={"public_url": "https://ha.example.com"},
                          options={"retention_days": 90})
    old.add_to_hass(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    dev = devices.async_get_or_create(config_entry_id=old.entry_id, identifiers={(OLD_DOMAIN, "sam")}, name="Sam")
    ent = entities.async_get_or_create("device_tracker", OLD_DOMAIN, f"{OLD_DOMAIN}_sam", config_entry=old,
                                       device_id=dev.id, suggested_object_id=f"{OLD_DOMAIN}_sam")
    hass.states.async_set(ent.entity_id, "unavailable", {"restored": True})
    sam = await people.async_create_item({"name": "Sam", "device_trackers": [ent.entity_id, "device_tracker.sams_phone"]})
    rule = entities.async_get_or_create("automation", "automation", "fl_1700000000000",
                                        suggested_object_id="family_alert_speeding")

    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] is data_entry_flow.FlowResultType.FORM and r["step_id"] == "bring_over"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"backup": False})
    assert r["errors"] == {"base": "backup_first"} and not hass.config_entries.async_entries(DOMAIN)  # nothing moved yet
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"backup": True})
    assert r["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.title == "Our family"
    # Pages open from before the rename see their integration, so they ask; icons and translations still load (#138).
    assert OLD_DOMAIN in hass.config.components and OLD_DOMAIN in loaded
    assert OLD_DOMAIN not in hass.config.top_level_components
    await async_get_icons(hass, "entity_component")
    assert entry.data == {"public_url": "https://ha.example.com"} and entry.options == {"retention_days": 90}

    # The old setup is gone; its entities, device and files now belong to clan_radar.
    assert hass.config_entries.async_entries(OLD_DOMAIN) == []
    moved = entities.async_get("device_tracker.clan_radar_sam")
    assert moved and moved.platform == DOMAIN and moved.unique_id == "clan_radar_sam"
    assert moved.config_entry_id == entry.entry_id and moved.device_id == dev.id
    assert people.data[sam["id"]]["device_trackers"] == ["device_tracker.clan_radar_sam", "device_tracker.sams_phone"]
    d = devices.async_get(dev.id)
    assert d.identifiers == {(DOMAIN, "sam")} and d.config_entries == {entry.entry_id}
    assert hass_storage[STORAGE_KEY]["data"]["members"]["sam"]["tracker"] == "device_tracker.clan_radar_sam"
    assert hass.data[DOMAIN].members["sam"]["webhook_id"] == "samhook"  # loaded: same person, same phone link
    assert f"{OLD_DOMAIN}.members" in hass_storage  # kept as a safety copy
    assert hass_storage[f"{DOMAIN}.relay_identity"]["data"] == {"id": "ha-abc"}
    with sqlite3.connect(os.path.join(cfg, DOMAIN, "points.db")) as db:
        assert db.execute("SELECT v FROM kept").fetchall() == [("history",)]
    assert os.path.isdir(os.path.join(cfg, ".storage", "clan_radar_findmy"))

    # The map's alert follows; the family's own automation is left exactly as it was.
    from homeassistant.util.yaml import load_yaml  # noqa: PLC0415

    autos = await hass.async_add_executor_job(load_yaml, os.path.join(cfg, "automations.yaml"))
    a, own = autos
    assert a["id"] == "cr_1700000000000" and a["variables"] == {"cr_rule": {"type": "speeding"}}
    assert a["triggers"][0]["event_type"] == "clan_radar_driving_event"
    assert a["triggers"][1]["entity_id"] == "device_tracker.clan_radar_sam"
    assert a["actions"][0]["data"]["data"]["tag"] == "cr_1700000000000"
    assert own == {"id": "1690000000", "alias": "My own automation, about family_locator", "triggers": [], "actions": []}
    assert entities.async_get(rule.entity_id).unique_id == "cr_1700000000000"

    # A one-time notice lists the renamed trackers so admins can fix their own automations by hand.
    from homeassistant.components import persistent_notification as pn  # noqa: PLC0415

    note = pn._async_get_or_create_notifications(hass).get("clan_radar_rename")
    assert note is not None
    assert "`device_tracker.family_locator_sam` → `device_tracker.clan_radar_sam`" in note["message"]


async def test_new_home_skips_the_step(hass):
    assert await async_setup_component(hass, "http", {})
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["step_id"] != "bring_over"


async def test_broken_yaml_doesnt_keep_the_family_offline(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    assert await async_setup_component(hass, "http", {})
    os.makedirs(tmp_path / ".storage", exist_ok=True)
    (tmp_path / "automations.yaml").write_text("- id: 'unclosed\n  : [")
    old = MockConfigEntry(domain=OLD_DOMAIN, title="Family Locator", data={}, options={"private_mode": True})
    old.add_to_hass(hass)
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"backup": True})
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.title == "Clan Radar" and entry.options == {"private_mode": True}
    assert hass.config_entries.async_entries(OLD_DOMAIN) == []
    assert (tmp_path / "automations.yaml").read_text().startswith("- id: 'unclosed")  # left exactly as it was


REAL_STORAGE = """
import asyncio, json, os, sys
from homeassistant import core
from homeassistant.helpers import storage
sys.path.insert(0, sys.argv[1])
from custom_components.clan_radar import migrate

async def main(cfg):
    hass = core.HomeAssistant(cfg)
    await storage.get_internal_store_manager(hass).async_initialize()  # what Home Assistant does when it starts
    await migrate._copy_saved(hass)
    for key in ("members", "relay_identity"):
        print(json.dumps(await storage.Store(hass, 1, "clan_radar." + key).async_load()))
    print(os.stat(cfg + "/.storage/clan_radar.relay_identity").st_mode & 0o077)
    await hass.async_stop(force=True)

asyncio.run(main(sys.argv[2]))
"""


def test_the_family_really_loads_after_the_move(tmp_path):
    """With Home Assistant's real storage, which tests normally fake. It lists .storage once at startup, so a file
    moved there by hand counts as missing: the family loaded empty, and would then have been saved over."""
    (tmp_path / ".storage").mkdir()
    for key, data in (("members", {"members": {"sam": {"tracker": "device_tracker.family_locator_sam"}}}), ("relay_identity", {"id": "ha-abc"})):
        (tmp_path / ".storage" / f"{OLD_DOMAIN}.{key}").write_text(json.dumps({"version": 1, "key": f"{OLD_DOMAIN}.{key}", "data": data}))
    root = Path(__file__).parent.parent
    out = subprocess.run([sys.executable, "-c", REAL_STORAGE, str(root), str(tmp_path)], capture_output=True, text=True, timeout=90)
    lines = out.stdout.splitlines()
    assert len(lines) == 3, out.stderr
    assert json.loads(lines[0]) == {"members": {"sam": {"tracker": "device_tracker.clan_radar_sam"}}}
    assert json.loads(lines[1]) == {"id": "ha-abc"}
    assert lines[2] == "0"  # the pairing is a secret: only Home Assistant may read it
    assert (tmp_path / ".storage" / f"{OLD_DOMAIN}.members").exists()


async def test_a_card_from_before_the_rename_hears_about_the_new_version(hass, hass_ws_client, hass_read_only_access_token):
    """A 0.9.1 card asks under the old id, and refreshes when the version it gets back isn't its own."""
    from custom_components.clan_radar import CARD_VERSION

    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await hass.data[DOMAIN].async_add_member("Sam")
    assert OLD_DOMAIN not in hass.config.components  # nothing moved on this start: Home Assistant never hears the old name
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json_auto_id({"type": f"{OLD_DOMAIN}/members", "page": "/mobile-dashboard/home"})
    assert (await ws.receive_json())["result"] == {"card": CARD_VERSION, "members": []}  # nothing about the family
    for other in ("track", "settings/set"):
        await ws.send_json_auto_id({"type": f"{OLD_DOMAIN}/{other}"})
        assert (await ws.receive_json())["error"]["code"] == "old_page"  # no data, only "refresh this page"
