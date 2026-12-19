"""HA zones reach already-configured OwnTracks iPhones without a new setup link."""

from __future__ import annotations

import json
import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN
from custom_components.family_locator.crypto import decrypt_payload, encrypt_payload, new_key
from custom_components.family_locator.zone_sync import (
    CHECK_INTERVAL, RESPONSE_TIMEOUT, ZoneSync, android_zone_plan, zone_plan,
)


def zone(name="Home", radius=100, **extra):
    return dict(_type="waypoint", desc=name, lat=50, lon=10, rad=radius, tst=1700000001, **extra)


# ---------- planner ----------

def test_create_update_remove_and_verify():
    ledger = {}
    desired = {"1700000001": zone()}
    created, = zone_plan([], desired, ledger)
    assert zone_plan([created], desired, ledger) == []
    updated, = zone_plan([created], {"1700000001": zone("Renamed", 200)}, ledger)
    assert updated["rid"] == created["rid"] and updated["rad"] == 200
    removed, = zone_plan([updated], {}, ledger)
    assert removed["rid"] == created["rid"] and removed["lat"] == 91
    assert zone_plan([], {}, ledger) == [] and not ledger


def test_setup_import_is_adopted_and_private_regions_are_left_alone():
    imported = zone(rid="imported")
    ledger = {}
    assert zone_plan([imported], {}, ledger) == [] and not ledger      # never remove what we don't own
    assert zone_plan([imported], {"1700000001": zone()}, ledger) == []
    assert ledger == {"1700000001": "imported"}
    ledger = {}
    # Same timestamp but different radius: not provably ours, not touched.
    assert zone_plan([zone(radius=20, rid="x")], {"1700000001": zone()}, ledger) == [] and not ledger
    # A private region with the zone's name is not duplicated.
    private = dict(zone(rid="mine"), tst=1600000000)
    assert zone_plan([private], {"1700000001": zone()}, ledger) == [] and not ledger


def android(name="Home", radius=100, tst=1700000001):
    return dict(_type="waypoint", desc=name, lat=50, lon=10, rad=radius, tst=tst)


def test_android_adds_and_updates_by_tst_but_never_removes():
    ledger = {}
    desired = {"1700000001": android()}
    created, = android_zone_plan([], desired, ledger)
    assert created["tst"] == 1700000001 and "rid" not in created
    assert android_zone_plan([created], desired, ledger) == []
    updated, = android_zone_plan([created], {"1700000001": android("Renamed", 200)}, ledger)
    assert updated["tst"] == 1700000001 and updated["rad"] == 200      # same tst replaces it
    assert android_zone_plan([updated], {}, ledger) == []               # cannot delete one region
    assert android_zone_plan([], {}, ledger) == [] and not ledger       # removed by hand: forgotten


def test_android_leaves_unowned_and_private_regions_alone():
    ledger = {}
    assert android_zone_plan([android(radius=20)], {"1700000001": android()}, ledger) == [] and not ledger
    private = android(tst=1600000000)
    assert android_zone_plan([private], {"1700000001": android()}, ledger) == [] and not ledger
    assert android_zone_plan([android(), android()], {}, ledger) is None


def test_follow_region_and_unsafe_inventories():
    follow = dict(zone("+follow", rid="f"), tst=1700000002)
    assert zone_plan([follow], {}, {"1700000002": "f"}) == []
    assert zone_plan([{"desc": "invalid"}], {}, {}) is None
    assert zone_plan([zone(rid="a"), zone(rid="a")], {}, {}) is None
    assert zone_plan("nope", {}, {}) is None


# ---------- request / verify cycle ----------

def test_sync_verifies_changes_and_backs_off():
    s = ZoneSync()
    assert s.request(0) == {"_type": "cmd", "action": "waypoints"}
    assert s.request(1) is None                                     # one request at a time
    ledger = {}
    cmd = s.receive([], {"1700000001": zone()}, ledger, 2)
    assert cmd["action"] == "setWaypoints" and s.state == "verifying"
    sent = cmd["waypoints"]["waypoints"]
    assert s.request(3) is None and s.request(40)                   # re-read after the change
    assert s.receive(sent, {"1700000001": zone()}, ledger, 41) is None
    assert s.state == "confirmed" and s.request(100) is None
    s.zones_changed("new")
    assert s.request(101)                                           # a zone edit checks right away
    assert s.receive([], None, ledger, 102 + RESPONSE_TIMEOUT) is None   # late answer ignored


def test_sync_gives_up_after_three_unconfirmed_changes():
    s, ledger = ZoneSync(), {}
    now = 0
    for _ in range(3):
        s.request(now)
        assert s.receive([], {"1700000001": zone()}, ledger, now + 1)
        now += 60
    s.request(now)
    assert s.receive([], {"1700000001": zone()}, ledger, now + 1) is None
    assert s.state == "unconfirmed" and s.next_check == now + 1 + CHECK_INTERVAL


# ---------- end to end through the webhook ----------

class _Req:
    headers = {"User-Agent": "OwnTracks/1 CFNetwork Darwin"}

    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


async def _setup(hass: HomeAssistant, **options):
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "zone", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    await hass.async_add_executor_job(fl.db.delete_member, "zoneann")
    return fl


async def _post(fl, hass, m, key, msgs):
    body = [{"_type": "encrypted", "data": encrypt_payload(key, json.dumps(msgs))}]
    resp = await fl._handle_location_hook(hass, m["webhook_id"], _Req(body))
    reply = json.loads(resp.text)
    return reply if isinstance(reply, list) else json.loads(decrypt_payload(key, reply["data"]))


def _cmds(reply, action):
    return [c for c in reply if c.get("_type") == "cmd" and c.get("action") == action]


async def test_new_zone_reaches_an_encrypted_iphone(hass):
    fl = await _setup(hass)
    ann = await fl.async_add_member("ZoneAnn")
    m = fl.members[ann["id"]]
    m["enc_key"] = key = new_key()
    m["platform"] = "ios"
    now = int(time.time())
    imported = [dict(w, rid=f"r{i}") for i, w in enumerate(fl._waypoints())]   # what the setup link put there

    reply = await _post(fl, hass, m, key, [{"_type": "location", "lat": 50.0, "lon": 10.0, "tst": now}])
    assert _cmds(reply, "waypoints")
    reply = await _post(fl, hass, m, key, [{"_type": "waypoints", "waypoints": imported}])
    assert not _cmds(reply, "setWaypoints")                         # nothing to change, imports adopted
    assert len(m["zone_ledger"]) == len(imported) - 1                # everything except +follow

    hass.states.async_set("zone.school", "0", {"latitude": 50.1, "longitude": 10.1, "radius": 150,
                                                "friendly_name": "School"})
    reply = await _post(fl, hass, m, key, [{"_type": "location", "lat": 50.0, "lon": 10.0, "tst": now + 1}])
    assert _cmds(reply, "waypoints")                                 # zone edit triggers a fresh check
    reply = await _post(fl, hass, m, key, [{"_type": "waypoints", "waypoints": imported}])
    sent, = _cmds(reply, "setWaypoints")
    names = [w["desc"] for w in sent["waypoints"]["waypoints"]]
    assert names == ["School"]


async def test_encrypted_android_phone_gets_new_places(hass):
    fl = await _setup(hass)
    ann = await fl.async_add_member("ZoneAnn")
    m = fl.members[ann["id"]]
    m["platform"] = "android"
    m["enc_key"] = key = new_key()
    reply = await _post(fl, hass, m, key, [{"_type": "location", "lat": 50.0, "lon": 10.0, "tst": int(time.time())}])
    assert _cmds(reply, "waypoints")
    reply = await _post(fl, hass, m, key, [{"_type": "waypoints", "waypoints": []}])   # Android: no rid
    sent, = _cmds(reply, "setWaypoints")
    assert all("rid" not in w for w in sent["waypoints"]["waypoints"])


async def _plain(fl, hass, m, msgs):
    resp = await fl._handle_location_hook(hass, m["webhook_id"], _Req(msgs))
    return json.loads(resp.text)


async def test_unencrypted_phone_needs_the_option(hass):
    fl = await _setup(hass)
    ann = await fl.async_add_member("ZoneAnn")
    m = fl.members[ann["id"]]
    m["platform"] = "ios"
    reply = await _plain(fl, hass, m, [{"_type": "location", "lat": 50.0, "lon": 10.0, "tst": int(time.time())}])
    assert not _cmds(reply, "waypoints")


async def test_unencrypted_iphone_is_updated_when_enabled(hass):
    fl = await _setup(hass, zone_sync_unencrypted=True)
    ann = await fl.async_add_member("ZoneAnn")
    m = fl.members[ann["id"]]
    m["platform"] = "ios"
    reply = await _plain(fl, hass, m, [{"_type": "location", "lat": 50.0, "lon": 10.0, "tst": int(time.time())}])
    assert _cmds(reply, "waypoints")
    reply = await _plain(fl, hass, m, [{"_type": "waypoints", "waypoints": []}])
    sent, = _cmds(reply, "setWaypoints")
    assert [w["desc"] for w in sent["waypoints"]["waypoints"]] == [hass.states.get("zone.home").name]


def test_fractional_ids_are_not_rounded_into_managed_regions():
    for planner in (zone_plan, android_zone_plan):
        old = zone(rid="managed")
        old["tst"] += 0.5
        ledger = {"1700000001": "managed"}
        assert planner([old], {"1700000001": zone("Renamed")}, ledger) is None


def test_reserved_follow_names_are_not_sent_as_places():
    for planner in (zone_plan, android_zone_plan):
        assert planner([], {"1700000001": zone("+3follow")}, {}) == []


async def test_partial_zone_snapshot_does_not_trigger_removals(hass):
    fl = await _setup(hass)
    assert fl._desired_zones()
    hass.states.async_set("zone.school", "unavailable", {})
    assert fl._desired_zones() is None
    hass.states.async_set("zone.school", "0", {"latitude": 51})
    assert fl._desired_zones() is None


async def test_hosted_phone_gets_its_first_places_before_sync_starts(hass):
    """Through the hosted connection the setup link holds no places; they're sent once the phone encrypts (places_due)."""
    fl = await _setup(hass)
    ann = await fl.async_add_member("ZoneAnn")
    m = fl.members[ann["id"]]
    m["enc_key"] = key = new_key()
    m["platform"], m["places_due"] = "ios", 1
    now = int(time.time())
    reply = await _post(fl, hass, m, key, [{"_type": "location", "lat": 50.0, "lon": 10.0, "tst": now}])
    assert len(_cmds(reply, "setWaypoints")) == 1 and not _cmds(reply, "waypoints")
    reply = await _post(fl, hass, m, key, [{"_type": "location", "lat": 50.0, "lon": 10.0, "tst": now + 1}])
    assert _cmds(reply, "waypoints")
