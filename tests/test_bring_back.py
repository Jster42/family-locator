"""The old setup was deleted before updating, as Home Assistant's Marketplace tells people to: the family comes back."""
from __future__ import annotations

import json
import os
import sqlite3
import time

import pytest

from homeassistant import config_entries
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.clan_radar import migrate
from custom_components.clan_radar.const import DOMAIN, STORAGE_KEY
from custom_components.clan_radar.migrate import ISSUE_ID, OLD_DOMAIN

from .test_rename import ALERT

T = int(time.time()) - 600


@pytest.fixture
async def left(hass, tmp_path, hass_storage):
    """What deleting the old setup leaves: its files, and a person whose tracker Home Assistant took away."""
    hass.config.config_dir = str(tmp_path)
    for part in ("http", "person", "persistent_notification", "repairs"):
        assert await async_setup_component(hass, part, {})
    await hass.config.async_update(external_url="https://ha.example.com")
    people = migrate._people(hass.data["person"])[0]
    sam = await people.async_create_item({"name": "Sam", "device_trackers": ["device_tracker.sams_phone"]})
    os.makedirs(tmp_path / OLD_DOMAIN)
    os.makedirs(tmp_path / ".storage" / f"{OLD_DOMAIN}_findmy")
    with sqlite3.connect(tmp_path / OLD_DOMAIN / "points.db") as db:
        db.execute("CREATE TABLE points (member TEXT NOT NULL, tst INTEGER NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL, acc REAL, "
                   "vel REAL, alt REAL, cog REAL, batt INTEGER, bs INTEGER, conn TEXT, trig TEXT, received INTEGER NOT NULL, "
                   "backfilled INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (member, tst))")
        db.execute("INSERT INTO points (member, tst, lat, lon, acc, received) VALUES ('sam', ?, 41.5, -82.5, 5, ?)", (T, T))
    (tmp_path / "automations.yaml").write_text(ALERT)
    hass_storage[f"{OLD_DOMAIN}.members"] = {"version": 1, "key": f"{OLD_DOMAIN}.members", "data": {"members": {
        "sam": {"id": "sam", "name": "Sam", "tid": "SA", "kid": False, "webhook_id": "samhook", "person": "person.sam"}},
        "invites": {}, "access": {}}}
    hass_storage[f"{OLD_DOMAIN}.relay_identity"] = {"version": 1, "key": f"{OLD_DOMAIN}.relay_identity", "data": {"uid": "u", "secret": "s"}}
    return lambda: people.data[sam["id"]]["device_trackers"]


async def _start(hass):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def _next(hass, r, data):
    return await hass.config_entries.flow.async_configure(r["flow_id"], data)


def _is_back(hass, tmp_path, trackers):
    fl = hass.data[DOMAIN]
    assert fl.members["sam"]["webhook_id"] == "samhook"  # the same phone link: nothing to do on the phone
    assert fl.last["sam"]["tst"] == T  # and where they were, from the old history
    assert not (tmp_path / OLD_DOMAIN).exists() and (tmp_path / ".storage" / "clan_radar_findmy").is_dir()
    assert trackers() == ["device_tracker.clan_radar_sam", "device_tracker.sams_phone"]
    text = (tmp_path / "automations.yaml").read_text()
    assert "cr_1700000000000" in text and "device_tracker.clan_radar_sam" in text
    assert "My own automation, about family_locator" in text
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ID) is None


async def test_it_is_offered_while_adding_clan_radar(hass, tmp_path, left, hass_storage):
    r = await _start(hass)
    assert r["step_id"] == "found" and r["description_placeholders"]["names"] == "Sam"
    r = await _next(hass, r, {"next_step_id": "bring_back"})
    r = await _next(hass, r, {"backup": False})
    assert r["errors"] == {"base": "backup_first"}
    assert STORAGE_KEY not in hass_storage and (tmp_path / OLD_DOMAIN).exists()
    r = await _next(hass, r, {"backup": True})
    assert r["step_id"] == "user"  # how phones connect is asked again: it went with the old setup
    assert hass_storage[f"{DOMAIN}.relay_identity"]["data"] == {"uid": "u", "secret": "s"}  # the same home to clanradar.net
    r = await _next(hass, r, {"next_step_id": "direct"})
    r = await _next(hass, r, {})
    assert r["type"] == "create_entry"
    await hass.async_block_till_done()
    _is_back(hass, tmp_path, left)


async def _empty_home(hass, r=None):
    """Clan Radar added new, with nobody in it."""
    r = await _next(hass, r or await _start(hass), {"next_step_id": "start_new"})
    r = await _next(hass, r, {"next_step_id": "direct"})
    r = await _next(hass, r, {})
    await hass.async_block_till_done()
    assert hass.data[DOMAIN].members == {}
    return r["result"]


async def test_starting_new_is_respected(hass, tmp_path, left):
    entry = await _empty_home(hass)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ID)
    assert issue.dismissed_version is not None  # ignored, so it doesn't nag
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ID).dismissed_version is not None
    assert hass.data[DOMAIN].members == {} and (tmp_path / OLD_DOMAIN / "points.db").exists()


async def test_an_empty_home_can_still_get_them_back(hass, tmp_path, left, hass_client):
    """Someone who reinstalled with 0.9.3 already has an empty Clan Radar: the notice under Settings fixes it."""
    await _empty_home(hass)
    ir.async_ignore_issue(hass, DOMAIN, ISSUE_ID, False)
    client = await hass_client()
    flow = await (await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": ISSUE_ID})).json()
    assert flow["step_id"] == "confirm" and flow["description_placeholders"]["names"] == "Sam"
    url = f"/api/repairs/issues/fix/{flow['flow_id']}"
    assert (await (await client.post(url, json={"backup": False})).json())["errors"] == {"base": "backup_first"}
    assert hass.data[DOMAIN].members == {}
    assert (await (await client.post(url, json={"backup": True})).json())["type"] == "create_entry"
    await hass.async_block_till_done()
    _is_back(hass, tmp_path, left)


async def test_all_or_nothing(hass, tmp_path, left, hass_storage, monkeypatch):
    """The family file can't be written: the folders go back, and it's offered again."""
    async def broken(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(migrate, "_copy_saved", broken)
    assert await migrate.async_bring_back(hass) is False
    assert (tmp_path / OLD_DOMAIN / "points.db").exists() and not (tmp_path / DOMAIN).exists()
    assert await migrate.async_found_family(hass) == ["Sam"]


async def test_nothing_offered_where_it_shouldnt_be(hass, tmp_path, left, hass_storage):
    hass_storage[STORAGE_KEY] = {"version": 1, "key": STORAGE_KEY, "data": {"members": {"mia": {"id": "mia", "name": "Mia"}}}}
    assert await migrate.async_found_family(hass) == []  # people here already: never replaced
    hass_storage[STORAGE_KEY]["data"]["members"] = {}
    assert await migrate.async_found_family(hass) == ["Sam"]
    os.rename(tmp_path / OLD_DOMAIN, tmp_path / DOMAIN)  # a home that already moved, then removed everyone on purpose
    assert await migrate.async_found_family(hass) == []


def test_the_backup_warning_is_in_every_language():
    from pathlib import Path  # noqa: PLC0415

    folder = Path(migrate.__file__).parent / "translations"
    for f in folder.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        steps = d["config"]["step"]
        for text in (steps["bring_over"], steps["bring_back"], d["issues"]["family_found"]["fix_flow"]["step"]["confirm"]):
            assert text["description"].startswith("⚠️ **") and text["data"]["backup"], f.name
        for text in (steps["found"], steps["bring_back"], d["issues"]["family_found"]["fix_flow"]["step"]["confirm"]):
            assert "{names}" in text["description"], f.name
