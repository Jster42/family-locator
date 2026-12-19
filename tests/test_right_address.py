"""The right house: corrected addresses, and the middle of a parked phone's readings."""

from __future__ import annotations

import time

from custom_components.family_locator import spots

from .test_end_drive import _setup

LAT, LON = 40.0, -80.0
M = 1 / 111_320          # one metre of latitude, in degrees


def pt(north_m=0.0, acc=10, vel=0, tst=1000):
    return {"tst": tst, "lat": LAT + north_m * M, "lon": LON, "acc": acc, "vel": vel}


def test_the_middle_is_steadier_than_one_reading():
    pts = [pt(d) for d in (-14, 12, -9, 15, -3, 1, 14, -12)]
    mid = spots.middle(pts, pts[-1], 0)
    assert abs(mid["lat"] - LAT) / M < 2     # the last reading alone is 12 m off: the house next door


def test_sure_readings_count_more_and_bad_ones_not_at_all():
    pts = [pt(0, acc=5), pt(0, acc=5), pt(30, acc=45), pt(50, acc=200), pt(40, vel=30), pt(500), pt(55, tst=1)]
    assert abs(spots.middle(pts, pt(), 10)["lat"] - LAT) / M < 1


def test_one_reading_is_no_average():
    assert spots.middle([pt()], pt(), 0) is None and spots.middle([], pt(), 0) is None


def test_neighbours_keep_their_own_corrected_address():
    fixes = spots.corrected([], LAT, LON, "4 Oak St")
    fixes = spots.corrected(fixes, LAT + 12 * M, LON, "8 Oak St")
    assert spots.nearest(fixes, LAT + 4 * M, LON)["address"] == "4 Oak St"
    assert spots.nearest(fixes, LAT + 9 * M, LON)["address"] == "8 Oak St"
    assert spots.nearest(fixes, LAT + 60 * M, LON) is None
    fixes = spots.corrected(fixes, LAT + 2 * M, LON, "4 Oak Street")   # typed again: replaced, not doubled
    assert sorted(f["address"] for f in fixes) == ["4 Oak Street", "8 Oak St"]
    assert [f["address"] for f in spots.corrected(fixes, LAT + 3 * M, LON, "")] == ["8 Oak St"]


async def test_correcting_an_address(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    fl.data["address_fixes"] = []
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "family_locator/address/set", "lat": LAT, "lon": LON, "address": "  4  Oak St "})
    r = await ws.receive_json()
    assert r["success"] and r["result"]["address_fixes"] == [{"lat": LAT, "lon": LON, "address": "4 Oak St"}]
    await ws.send_json({"id": 2, "type": "family_locator/members"})
    assert (await ws.receive_json())["result"]["address_fixes"][0]["address"] == "4 Oak St"
    await ws.send_json({"id": 3, "type": "family_locator/address/set", "lat": 99, "lon": LON, "address": "x"})
    assert not (await ws.receive_json())["success"]


async def test_only_admins_correct_and_limited_logins_only_see_nearby(hass, hass_ws_client, hass_read_only_access_token, hass_read_only_user):
    fl = await _setup(hass)
    other = (await fl.async_add_member("Riley"))["id"]
    fl.last["sam"], fl.last[other] = pt(tst=int(time.time())), {**pt(tst=int(time.time())), "lat": 41.0}
    fl.data["address_fixes"] = [{"lat": LAT, "lon": LON, "address": "Sam is here"}, {"lat": 41.0, "lon": LON, "address": "Riley is here"}]
    hass.states.async_set("person.sam", "home", {"device_trackers": ["device_tracker.family_locator_sam"]})
    fl.data["access"][hass_read_only_user.id] = {"see": ["person.sam"], "history": "own", "live": False}
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "family_locator/members"})
    r = (await ws.receive_json())["result"]
    assert [f["address"] for f in r["address_fixes"]] == ["Sam is here"]
    await ws.send_json({"id": 2, "type": "family_locator/address/set", "lat": LAT, "lon": LON, "address": "x"})
    assert (await ws.receive_json())["error"]["code"] == "unauthorized"


async def test_a_parked_phone_gets_a_steady_spot_and_a_moving_one_doesnt(hass):
    fl = await _setup(hass)
    now = int(time.time())
    for i, d in enumerate((-12, 10, -8, 14)):
        await fl._add_point("sam", {"lat": LAT + d * M, "lon": LON, "tst": now - 100 + i * 20, "acc": 10, "vel": 0})
    info = fl.member_info("sam")
    assert abs(info["spot"]["lat"] - LAT) / M < 3
    await fl._add_point("sam", {"lat": LAT + 20 * M, "lon": LON, "tst": now, "acc": 10, "vel": 40})
    assert fl.member_info("sam")["spot"] is None


def test_saved_addresses_survive_real_restarts(tmp_path):
    """With Home Assistant's real storage. Up to 0.8.9 a place's address was gone after every restart."""
    import subprocess
    import sys
    from pathlib import Path

    code = """
import asyncio, sys, types
sys.path.insert(0, sys.argv[1])
from homeassistant import core
from homeassistant.helpers import device_registry as dr, entity_registry as er, storage
from custom_components.family_locator import hub

async def main():
    for start in range(3):
        h = core.HomeAssistant(sys.argv[2])
        await storage.get_internal_store_manager(h).async_initialize()
        await dr.async_load(h); await er.async_load(h)
        fl = hub.FamilyLocator(h, types.SimpleNamespace(options={}, data={}, entry_id="x", title="t"))
        await fl.async_load()
        if start == 0:
            fl.data["places"] = {"zone.home": {"address": "4 Oak St"}}
            fl.data["address_fixes"] = [{"lat": 1.0, "lon": 2.0, "address": "8 Oak St"}]
            await fl.async_save()
        print(fl.data["places"]["zone.home"]["address"], "|", fl.data["address_fixes"][0]["address"])
        await h.async_stop(force=True)

asyncio.run(main())
"""
    (tmp_path / ".storage").mkdir()
    out = subprocess.run([sys.executable, "-c", code, str(Path(__file__).parent.parent), str(tmp_path)], capture_output=True, text=True, timeout=90)
    assert out.stdout.splitlines() == ["4 Oak St | 8 Oak St"] * 3, out.stderr[-2000:]
