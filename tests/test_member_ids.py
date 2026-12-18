"""A new person gets nothing from someone removed earlier with the same name: not their history, and not
the logins that were allowed to see them."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.family_locator import access, findmy, hub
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


@pytest.mark.parametrize("linked", [True, False])
async def test_removed_person_is_taken_out_by_their_home_assistant_person(hass: HomeAssistant, linked: bool) -> None:
    """The card saves a Home Assistant person in the list, not the tracker, when it shows someone that way."""
    fl = await _setup(hass)
    user = MockUser(name="Dad").add_to_hass(hass)
    sam = await fl.async_add_member("Sam", person="person.sam" if linked else None)
    await hass.async_block_till_done()
    hass.states.async_set("person.sam", "home", {"device_trackers": [] if linked else [access.tracker_id(fl, "sam")]})
    fl.data["access"][user.id] = {"see": ["person.sam", "person.grandma"], "history": "own", "live": False}
    assert access.can_see(fl, user, sam["id"])

    await fl.async_remove_member("sam")

    assert fl.data["access"][user.id]["see"] == ["person.grandma"]


async def test_permission_under_a_renamed_trackers_old_name_goes_too(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    user = MockUser(name="Dad").add_to_hass(hass)
    await fl.async_add_member("Sam")
    await hass.async_block_till_done()
    old = access.tracker_id(fl, "sam")
    fl.data["access"][user.id] = {"see": [old], "history": "own", "live": False}
    er.async_get(hass).async_update_entity(old, new_entity_id="device_tracker.sam_phone")
    await hass.async_block_till_done()
    assert access.tracker_id(fl, "sam") == "device_tracker.sam_phone"

    await fl.async_remove_member("sam")

    assert fl.data["access"][user.id]["see"] == []


async def test_person_someone_else_still_uses_stays_in_the_list(hass: HomeAssistant) -> None:
    fl = await _setup(hass)
    user = MockUser(name="Dad").add_to_hass(hass)
    await fl.async_add_member("Sam", person="person.sam")
    await fl.async_add_member("Sam's car", person="person.sam")
    fl.data["access"][user.id] = {"see": ["person.sam"], "history": "own", "live": False}

    await fl.async_remove_member("sam")

    assert fl.data["access"][user.id]["see"] == ["person.sam"]
    assert access.can_see(fl, user, "sam_s_car")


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
    assert fl._pending["sam"]  # the phone is offline, so its live-follow commands wait for its next report
    fl.safety.cases["sam"] = {"stage": "asked", "t": now, "asked": now, **here}

    await fl.async_remove_member("sam")
    new = await fl.async_add_member("Sam")

    assert new["id"] == "sam"
    for seen in (fl.last, fl._ot_seen, fl.week_stats, fl._stats_at, fl.drive, fl.watch_until, fl._pending):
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


# Dicts and sets that aren't kept per person, or are cleared some other way (links go with async_drop_links).
NOT_PER_MEMBER = {
    "hub": {"data", "_removing", "_point_locks", "_sources", "_backups", "other_seen", "_down", "_failing", "_told", "_tell_try"},
    "safety": set(),
    "findmy": {"links", "_pending"},
}


async def test_removal_forgets_everything_kept_per_person(hass: HomeAssistant) -> None:
    """Fails when a new dict or set is added without saying whether it's kept per person (PER_MEMBER)."""
    fl = await _setup(hass)
    await fl.async_add_member("Sam")
    parts = {"hub": fl, "safety": fl.safety, "findmy": fl.findmy}
    for key, part in parts.items():
        kept = {n for n, v in vars(part).items() if isinstance(v, (dict, set))}
        assert kept - NOT_PER_MEMBER[key] == set(part.PER_MEMBER), key
        for name in part.PER_MEMBER:
            seen = getattr(part, name)
            if isinstance(seen, set):
                seen.add("sam")
            else:
                seen["sam"] = {}

    await fl.async_remove_member("sam")

    for key, part in parts.items():
        for name in part.PER_MEMBER:
            assert "sam" not in getattr(part, name), f"{key}.{name}"


async def test_removed_android_phone_gets_its_gps_turned_back_down(hass: HomeAssistant) -> None:
    from tests.test_app_backup import APP, _app, _jake, _ot  # noqa: PLC0415

    fl, sent = await _jake(hass, os_name="android")
    await fl.async_set_app_backup("jake", APP)
    await _ot(fl, 20 * 60)
    _app(hass, 41.43, -82.20)
    await hass.async_block_till_done()
    assert "jake" in fl._app_active

    await fl.async_remove_member("jake")
    await hass.async_block_till_done()

    assert sent[-1] == {"message": "command_high_accuracy_mode", "data": {"command": "turn_off"}}


class _Route:
    """A road server that answers after `meanwhile` has run."""

    status = 200

    def __init__(self, meanwhile) -> None:
        self.meanwhile = meanwhile

    def get(self, url, **kw):
        return self

    async def __aenter__(self):
        await self.meanwhile()
        return self

    async def __aexit__(self, *exc) -> bool:
        return False

    async def json(self, content_type=None):
        return {"code": "Ok", "routes": [{"distance": 16093.4, "duration": 900}]}


@pytest.mark.parametrize("replaced", [False, True])
async def test_late_drive_home_answer_is_dropped(hass: HomeAssistant, monkeypatch, replaced: bool) -> None:
    fl = await _setup(hass)
    await fl.async_add_member("Sam")

    async def meanwhile() -> None:
        if replaced:
            await fl.async_remove_member("sam")
            await fl.async_add_member("Sam")
            fl._driving_q.add("sam")  # the new Sam's own lookup, still running

    monkeypatch.setattr(hub, "async_get_clientsession", lambda hass: _Route(meanwhile))
    hass.states.async_set("zone.home", "0", {"latitude": 51.6, "longitude": -0.1, "radius": 100})
    fl._driving_q.add("sam")
    await fl._drive_home("sam", {"lat": 51.5, "lon": -0.1}, 51.6, -0.1)

    assert ("sam" in fl.drive) is not replaced  # the same server answers in time for the person who asked
    assert ("sam" in fl._driving_q) is replaced  # and the old answer doesn't end the new Sam's lookup


async def test_sign_in_that_finishes_after_removal_keeps_nothing(hass: HomeAssistant, monkeypatch) -> None:
    hass.config.external_url = "https://ha.example.com"
    fl = await _setup(hass)
    await fl.async_add_member("Sam")
    token = (await fl.findmy.async_create_link("sam", "backup"))["token"]
    link = fl.findmy.links[token]
    asked, answer = threading.Event(), threading.Event()

    def slow_sign_in(apple_id, password, folder):
        asked.set()
        answer.wait(10)
        return object(), False

    monkeypatch.setattr(findmy, "sign_in", slow_sign_in)
    body = {"apple_id": "sam@example.com", "password": "made-up", "keep": True}
    step = asyncio.ensure_future(fl.findmy._step_signin(token, link, "sam", body, "en"))
    await hass.async_add_executor_job(asked.wait, 10)
    await fl.async_remove_member("sam")
    answer.set()

    assert (await step)["state"] == "error"
    assert token not in fl.findmy._pending
    assert not list(Path(fl.findmy.base).glob("pending_*"))  # nor the kept password inside


async def test_removed_member_does_not_inherit_hosted_sharing(hass: HomeAssistant) -> None:
    from custom_components.family_locator.trailvyu_relay import web_members

    fl = await _setup(hass)
    await fl.async_add_member("Sam")
    await fl.async_add_member("Ann")
    fl.skip_reload = True
    hass.config_entries.async_update_entry(
        fl.entry,
        data={**fl.entry.data, "web_view_members": ["sam", "ann"]},
        options={**fl.entry.options, "web_view_members": ["sam", "ann"], "web_view_history": True},
    )
    await hass.async_block_till_done()
    await fl.async_remove_member("sam")
    await hass.async_block_till_done()
    assert fl.entry.data["web_view_members"] == ["ann"]
    assert fl.entry.options["web_view_members"] == ["ann"]
    assert fl.entry.options["web_view_history"] is True
    assert (await fl.async_add_member("Sam"))["id"] == "sam"
    assert web_members({**fl.entry.data, **fl.entry.options}, fl.members) == {"ann"}

    fl.skip_reload = True
    hass.config_entries.async_update_entry(
        fl.entry, options={**fl.entry.options, "web_view_all_members": True}
    )
    await hass.async_block_till_done()
    await fl.async_remove_member("sam")
    await fl.async_add_member("Sam")
    assert web_members({**fl.entry.data, **fl.entry.options}, fl.members) == {"sam", "ann"}


async def test_removal_waits_for_inflight_point(hass: HomeAssistant, monkeypatch) -> None:
    fl = await _setup(hass)
    await fl.async_add_member("Sam")
    started, release = threading.Event(), threading.Event()
    add = fl.db.add

    def delayed(mid, point):
        started.set()
        release.wait(10)
        return add(mid, point)

    monkeypatch.setattr(fl.db, "add", delayed)
    old = asyncio.create_task(fl._add_point("sam", {"lat": 51.5, "lon": -0.1}))
    assert await hass.async_add_executor_job(started.wait, 5)
    removal = asyncio.create_task(fl.async_remove_member("sam"))
    await asyncio.sleep(0)
    assert "sam" in fl._removing
    assert not removal.done()
    release.set()
    assert await old is False
    await removal
    assert (await fl.async_add_member("Sam"))["id"] == "sam"
    assert await hass.async_add_executor_job(fl.db.track, "sam", 0, 2**31) == []
