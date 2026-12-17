"""A new person gets nothing from someone removed earlier with the same name: not their history, and not
the logins that were allowed to see them."""

from __future__ import annotations

import asyncio
import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from homeassistant.core import HomeAssistant

from custom_components.family_locator import access
from custom_components.family_locator.const import DOMAIN


async def _setup(hass: HomeAssistant):
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]


async def _point(hass: HomeAssistant, fl, mid: str, tst: int) -> None:
    await hass.async_add_executor_job(
        fl.db.add, mid, {"tst": tst, "lat": 51.5, "lon": -0.1, "received": tst, "backfilled": 0}
    )


async def test_kept_history_keeps_its_id(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    await _point(hass, fl, sam["id"], int(time.time()))
    await fl.async_remove_member(sam["id"], delete_history=False)

    new = await fl.async_add_member("Sam")

    assert new["id"] == "sam_2"
    assert await hass.async_add_executor_job(fl.db.track, new["id"], 0, 2**31) == []


async def test_numbered_ids_with_kept_history_stay_taken(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    for expected in ("sam", "sam_2"):
        m = await fl.async_add_member("Sam")
        assert m["id"] == expected
        await _point(hass, fl, m["id"], int(time.time()))
        await fl.async_remove_member(m["id"], delete_history=False)
    assert (await fl.async_add_member("Sam"))["id"] == "sam_3"
    await _point(hass, fl, "samantha", int(time.time()))  # a longer name isn't one of Sam's
    assert await hass.async_add_executor_job(fl.db.member_ids, "sam") == {"sam", "sam_2"}


async def test_deleted_history_frees_the_id(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    await _point(hass, fl, sam["id"], int(time.time()))
    await fl.async_remove_member(sam["id"], delete_history=True)

    assert (await fl.async_add_member("Sam"))["id"] == "sam"


async def test_id_is_free_again_once_its_history_is_pruned(hass: HomeAssistant) -> None:
    """Documented limit: the guarantee lasts as long as the history does."""
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    await _point(hass, fl, sam["id"], int(time.time()) - 400 * 86400)
    await fl.async_remove_member(sam["id"], delete_history=False)
    await hass.async_add_executor_job(fl.db.prune, 30)

    assert (await fl.async_add_member("Sam"))["id"] == "sam"


async def test_same_name_added_twice_at_once_gets_two_ids(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    a, b = await asyncio.gather(fl.async_add_member("Sam"), fl.async_add_member("Sam"))
    assert {a["id"], b["id"]} == {"sam", "sam_2"}


async def test_id_being_removed_is_not_reused(hass: HomeAssistant) -> None:
    """An add that runs while a removal is still cleaning up must not take that id."""
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    gate, entered = asyncio.Event(), asyncio.Event()
    real = fl._delete_cloudhook

    async def slow_cloudhook(webhook_id: str) -> None:
        entered.set()
        await gate.wait()
        await real(webhook_id)

    fl._delete_cloudhook = slow_cloudhook
    removing = hass.async_create_task(fl.async_remove_member(sam["id"]))
    await entered.wait()  # the member is popped, cleanup is paused

    new = await fl.async_add_member("Sam")
    gate.set()
    await removing

    assert new["id"] == "sam_2"
    assert "sam_2" in fl.members


async def test_removed_person_is_taken_out_of_who_logins_can_see(hass: HomeAssistant) -> None:
    """A login allowed to see Sam's tracker doesn't see a new Sam added later. Its other people stay."""
    fl = await _setup(hass)
    user = MockUser(name="Dad").add_to_hass(hass)
    sam, ann = await fl.async_add_member("Sam"), await fl.async_add_member("Ann")
    await hass.async_block_till_done()
    trackers = {m["id"]: access.tracker_id(fl, m["id"]) for m in (sam, ann)}
    fl.data["access"][user.id] = {"see": [*trackers.values(), "person.grandma"], "history": "own", "live": False}
    assert access.can_see(fl, user, "sam")

    await fl.async_remove_member("sam")
    assert (await fl.async_add_member("Sam"))["id"] == "sam"

    assert not access.can_see(fl, user, "sam")
    assert fl.data["access"][user.id]["see"] == [trackers["ann"], "person.grandma"]


async def test_login_that_sees_everyone_still_does(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    fl.data["access"]["someone"] = {"see": "all", "history": "all", "live": True}
    await fl.async_add_member("Sam")
    await fl.async_remove_member("sam")
    assert fl.data["access"]["someone"]["see"] == "all"


async def test_unused_find_my_link_stops_with_the_person(hass: HomeAssistant) -> None:
    """A Find My setup link nobody used must not sign its holder in as a new person with the same name."""
    hass.config.external_url = "https://ha.example.com"
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    ann = await fl.async_add_member("Ann")
    link = await fl.findmy.async_create_link(sam["id"], "backup")
    other = await fl.findmy.async_create_link(ann["id"], "backup")

    await fl.async_remove_member(sam["id"])
    assert (await fl.async_add_member("Sam"))["id"] == sam["id"]

    assert link["token"] not in fl.findmy.links
    assert f"flfm_{link['token']}" not in hass.data["webhook"]
    assert other["token"] in fl.findmy.links


async def test_removing_twice_at_once_keeps_the_id_taken_until_done(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    gate, entered = asyncio.Event(), asyncio.Event()

    async def slow_cloudhook(webhook_id: str) -> None:
        entered.set()
        await gate.wait()

    fl._delete_cloudhook = slow_cloudhook
    removing = hass.async_create_task(fl.async_remove_member(sam["id"]))
    await entered.wait()
    await fl.async_remove_member(sam["id"])  # the second tap changes nothing

    new = await fl.async_add_member("Sam")
    gate.set()
    await removing
    assert new["id"] == "sam_2"


async def test_new_person_starts_without_the_old_ones_figures(hass: HomeAssistant) -> None:
    """Driving totals, the drive home and a live follow belong to the person who was removed."""
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    now = int(time.time())
    here = {"tst": now, "lat": 51.5, "lon": -0.1}
    fl.last["sam"] = fl._ot_seen["sam"] = here
    fl.week_stats["sam"] = {"miles": 120.0, "week_start": now}
    fl._stats_at["sam"] = now
    fl.drive["sam"] = {"mi": 4.2, "min": 11}
    fl.watch(sam["id"])
    fl.safety.cases["sam"] = {"stage": "asked", "t": now, "asked": now, **here}

    await fl.async_remove_member("sam")
    new = await fl.async_add_member("Sam")

    assert new["id"] == "sam"
    for seen in (fl.last, fl._ot_seen, fl.week_stats, fl._stats_at, fl.drive, fl.watch_until):
        assert "sam" not in seen
    assert "sam" not in fl.safety.cases


async def test_half_done_find_my_sign_in_is_deleted_with_the_person(hass: HomeAssistant, tmp_path) -> None:
    hass.config.external_url = "https://ha.example.com"
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    link = await fl.findmy.async_create_link(sam["id"], "backup")
    folder = tmp_path / "pending_sam"
    folder.mkdir()
    (folder / "keep.bin").write_text("made up")
    fl.findmy._pending[link["token"]] = {"api": None, "folder": str(folder), "t": time.time()}

    await fl.async_remove_member(sam["id"])

    assert not folder.exists()


async def test_removal_that_failed_can_be_tried_again(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    sam = await fl.async_add_member("Sam")
    sam["findmy"] = {"state": "ok"}
    real = fl.findmy.async_stop

    async def broken(mid: str) -> None:
        raise OSError("disk full")

    fl.findmy.async_stop = broken
    with pytest.raises(OSError):
        await fl.async_remove_member(sam["id"])
    assert "sam" in fl.members

    fl.findmy.async_stop = real
    await fl.async_remove_member(sam["id"])
    assert "sam" not in fl.members
