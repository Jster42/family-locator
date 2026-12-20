"""Clans (clans.py, clan_wire.py): groups that see each other, also with people from another Home Assistant.

The other home is played here by sealing messages with the link's key and posting them to our webhooks, and by
catching what we send it. tests/two_homes.py runs two real Home Assistants against each other.
"""

from __future__ import annotations

import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.clan_radar import clan_wire
from custom_components.clan_radar.clans import Refused, remote_id
from custom_components.clan_radar.const import DOMAIN

CLIENT_ID = "https://example.com/app"
TRK = "device_tracker.clan_radar_{}"
HOOK = "a" * 48
KEY = "K" * 32


# ---------- clan_wire ----------
def test_invite_links_are_read_from_pasted_text():
    url = "https://abc.ui.nabu.casa/api/webhook/" + HOOK
    link = clan_wire.invite_link(url, KEY)
    assert clan_wire.parse_invite_link(link) == (url, KEY)
    assert clan_wire.parse_invite_link(f"Join my clan on Clan Radar: {link}.") == (url, KEY)
    assert clan_wire.parse_invite_link(f"({link})\nsee you") == (url, KEY)
    # Nabu Casa gives a cloudhook address with no /api/webhook/ in it (found when getting ready for a real home).
    cloud = "https://hooks.nabu.casa/gAAAAABnZ1x2_Abc-def0123456789xyzXYZ"
    assert clan_wire.parse_invite_link(f"Join my clan on Clan Radar: {clan_wire.invite_link(cloud, KEY)}") == (cloud, KEY)
    relay = "https://clanradar.net/api/webhook/" + HOOK
    assert clan_wire.parse_invite_link(clan_wire.invite_link(relay, KEY)) == (relay, KEY)
    for bad in ("", "hello", url, url + "#k=short", "ftp://x.example/a#k=" + KEY, "https://user:pw@x.example/a#k=" + KEY,
                "https://x.com/api/webhook/" + HOOK + "#x=" + KEY, "https:///nohost#k=" + KEY, None):
        with pytest.raises(ValueError):
            clan_wire.parse_invite_link(bad)


def test_sealed_messages_need_the_key():
    box = clan_wire.seal(KEY, {"t": "sync", "seq": 1})
    assert clan_wire.unseal(KEY, box) == {"t": "sync", "seq": 1}
    for key, text in ((("L" * 32), box), (KEY, "not base64"), (KEY, box[:-4]), (KEY, 5), (KEY, clan_wire.seal(KEY, {"a": 1})[:10])):
        with pytest.raises(ValueError):
            clan_wire.unseal(key, text)
    with pytest.raises(ValueError):
        clan_wire.seal(KEY, {"x": "y" * (clan_wire.MAX_BYTES + 1)})


def test_nothing_from_another_home_is_taken_as_it_comes():
    now = time.time()
    good = {"tst": int(now), "lat": 41.4, "lon": -82.2, "acc": 8, "vel": 40, "batt": 80, "bs": 1, "conn": "m", "trig": "p"}
    p = clan_wire.clean_point(good, now)
    assert p["lat"] == 41.4 and p["batt"] == 80 and p["backfilled"] == 0 and set(p) == set(clan_wire.POINT_FIELDS)
    assert clan_wire.clean_point({**good, "tst": True}, now) is None          # a bool isn't a time
    assert clan_wire.clean_point({**good, "tst": int(now) + 3600}, now) is None  # from the future
    assert clan_wire.clean_point({**good, "lat": 91}, now) is None
    assert clan_wire.clean_point({**good, "lat": float("nan")}, now) is None
    odd = clan_wire.clean_point({**good, "batt": 300, "conn": "x", "trig": "<b>", "acc": -1, "vel": True}, now)
    assert (odd["batt"], odd["conn"], odd["trig"], odd["acc"], odd["vel"]) == (None, None, None, None, None)
    assert clan_wire.clean_person({"rid": "clan_" + "1" * 12, "name": "  Ann\u0000\n ", "kid": "yes"}) == {
        "rid": "clan_" + "1" * 12, "name": "Ann", "kid": False}
    assert clan_wire.clean_person({"rid": "ryleigh", "name": "Ann"}) is None
    assert clan_wire.clean_person({"rid": "clan_" + "1" * 12, "name": "   "}) is None
    assert len(clan_wire.clean_person({"rid": "clan_" + "1" * 12, "name": "x" * 99})["name"]) == 60
    snap = clan_wire.clean_snap({"status": "hacked", "place": "<script>" + "x" * 99, "pin": {"lat": 1, "lon": 2, "acc": "a"}})
    assert snap["status"] is None and len(snap["place"]) == 80 and snap["pin"] == {"lat": 1, "lon": 2, "acc": None}
    assert clan_wire.clean_snap(None)["place"] == "not_home"


# ---------- one home ----------
async def _token(hass, user):
    return hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(user, CLIENT_ID))


def _person(hass, slug, user=None, kid=False):
    attrs = {"device_trackers": [TRK.format(slug)], "friendly_name": slug.title()}
    if user is not None:
        attrs["user_id"] = user.id
    hass.states.async_set(f"person.{slug}", "home", attrs)


@pytest.fixture
async def home(hass: HomeAssistant, hass_admin_user):
    """Mom is an admin. Dad and Kid have their own logins; Kid is marked as a kid. Grandpa has no login."""
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options={"public_url": "https://home-a.example"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    for name in ("Mom", "Dad", "Kid", "Grandpa"):
        await fl.async_add_member(name, kid=name == "Kid")
    dad = await hass.auth.async_create_user("Dad", group_ids=["system-users"])
    kid = await hass.auth.async_create_user("Kid", group_ids=["system-users"])
    _person(hass, "mom", hass_admin_user)
    _person(hass, "dad", dad)
    _person(hass, "kid", kid)
    await hass.async_block_till_done()
    sent: list[tuple[str, dict]] = []

    async def fake_post(link, msg, quiet=False):
        link["seq_out"] = link.get("seq_out", 0) + 1
        sent.append((link["url"], {**msg, "seq": link["seq_out"]}))
        return True

    fl.clans._post = fake_post
    fl.clans._unsub()  # the tests send themselves, one step at a time
    fl.clans._unsub = None
    return fl, hass_admin_user, dad, kid, sent


async def _ws(hass, hass_ws_client, user):
    return await hass_ws_client(hass, await _token(hass, user))


async def _call(ws, **msg):
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


async def _link_other_home(hass, hass_client_no_auth, fl, cid, user):
    """What the other home does with an invite: say hello with its own address and a new key."""
    before = set(fl.clans.clans[cid]["links"])
    inv = await fl.clans.async_invite(user, cid)
    url, secret = clan_wire.parse_invite_link(inv["link"])
    client = await hass_client_no_auth()
    path = url.split("home-a.example")[1]
    r = await client.post(path, json={"d": clan_wire.seal(secret, {"t": "hello", "url": "https://home-b.example/api/webhook/" + "b" * 48, "key": KEY})})
    assert r.status == 200
    welcome = clan_wire.unseal(secret, (await r.json())["d"])
    assert welcome["t"] == "welcome" and welcome["cid"] == cid
    # One use only.
    again = await client.post(path, json={"d": clan_wire.seal(secret, {"t": "hello", "url": "https://evil.example/x", "key": KEY})})
    assert again.status in (404, 410, 200) and "d" not in (await again.json(content_type=None) or {})
    (lid,) = set(fl.clans.clans[cid]["links"]) - before
    their_path = welcome["url"].split("home-a.example")[1]
    return client, lid, their_path


async def _sync(client, path, seq, people, name="Cousins", named_at=1):
    r = await client.post(path, json={"d": clan_wire.seal(KEY, {"t": "sync", "seq": seq, "name": name, "named_at": named_at, "people": people})})
    return r.status


ANN = "clan_" + "a1" * 6


async def test_nothing_about_clans_until_one_is_made(hass, hass_ws_client, home):
    fl, mom, dad, kid, _sent = home
    ws = await _ws(hass, hass_ws_client, dad)
    r = (await _call(ws, type="clan_radar/members"))["result"]
    assert r["clans"] == [] and r["clan_states"] == []
    assert [p["id"] for p in r["clan_pick"]] == ["dad"]  # only themselves


async def test_who_can_make_join_and_leave(hass, hass_ws_client, home):
    fl, mom, dad, kid, _sent = home
    dws, kws, mws = [await _ws(hass, hass_ws_client, u) for u in (dad, kid, mom)]
    made = await _call(dws, type="clan_radar/clans", action="create", name="  Cousins ")
    cid = made["result"]["clan"]
    c = fl.clans.clans[cid]
    assert c["name"] == "Cousins" and set(c["people"]) == {"dad"} and c["people"]["dad"]["ok"]
    # Dad can't put Grandpa in; the kid can't take Dad out; nobody can do anything with an empty name.
    assert (await _call(dws, type="clan_radar/clans", action="add", clan=cid, member="grandpa"))["error"]["code"] == "not_allowed"
    assert (await _call(kws, type="clan_radar/clans", action="remove", clan=cid, member="dad"))["error"]["code"] == "not_allowed"
    assert (await _call(dws, type="clan_radar/clans", action="rename", clan=cid, name="   "))["error"]["code"] == "name"
    # The kid joins themselves and waits for a parent; an admin adds Grandpa, already OK.
    assert (await _call(kws, type="clan_radar/clans", action="add", clan=cid, member="kid"))["success"]
    assert c["people"]["kid"]["ok"] is False
    assert (await _call(kws, type="clan_radar/clans", action="approve", clan=cid, member="kid"))["error"]["code"] == "not_allowed"
    assert (await _call(mws, type="clan_radar/clans", action="add", clan=cid, member="grandpa"))["success"]
    assert c["people"]["grandpa"]["ok"] is True
    # Mom (admin, not in it) sees it to manage; the kid sees it too, as waiting; Dad can't delete what's not... he made it.
    info = {x["id"]: x for x in fl.clans.card_info(mom)["clans"]}
    assert info[cid]["mine"] is False and info[cid]["can_delete"] is True
    kinfo = fl.clans.card_info(kid)["clans"][0]
    assert kinfo["mine"] is True and kinfo["seen"] is False and kinfo["can_delete"] is False
    assert (await _call(kws, type="clan_radar/clans", action="delete", clan=cid))["error"]["code"] == "not_allowed"
    assert (await _call(mws, type="clan_radar/clans", action="approve", clan=cid, member="kid"))["success"]
    assert c["people"]["kid"]["ok"] is True
    # Renaming, then leaving.
    assert (await _call(kws, type="clan_radar/clans", action="rename", clan=cid, name="Fam"))["success"] and c["name"] == "Fam"
    assert (await _call(kws, type="clan_radar/clans", action="remove", clan=cid, member="kid"))["success"]
    assert "kid" not in c["people"]
    assert (await _call(dws, type="clan_radar/clans", action="delete", clan=cid))["success"]
    assert cid not in fl.clans.clans


async def test_another_home_joins_and_shares(hass, hass_ws_client, hass_client_no_auth, home):
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    await fl.clans.async_add(kid, cid, "kid")   # waiting for a parent: not shared, doesn't see the other home
    client, lid, path = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    now = int(time.time())
    pts = [{"tst": now - 120 + i * 30, "lat": 41.0 + i * 0.001, "lon": -82.0, "acc": 10, "vel": 30, "batt": 77} for i in range(4)]
    snap = {"status": "online", "motion": "drive", "place": "not_home", "pin": {"lat": 41.003, "lon": -82.0, "acc": 10}}
    assert await _sync(client, path, 1, [{"rid": ANN, "name": "Ann", "kid": False, "snap": snap, "points": pts}]) == 200
    await hass.async_block_till_done()
    pid = remote_id(lid, ANN)
    assert fl.clans.people[pid]["name"] == "Ann" and fl.clans.people[pid]["last"]["tst"] == pts[-1]["tst"]
    # Seen by Dad only: not the kid still waiting, not Mom (admin, not in it). Dad may see everyone's trips at home.
    fl.data.setdefault("access", {})[dad.id] = {"see": "all", "history": "all", "live": False}
    for user, sees in ((dad, True), (kid, False), (mom, False)):
        ws = await _ws(hass, hass_ws_client, user)
        r = (await _call(ws, type="clan_radar/members"))["result"]
        states = {s["entity_id"]: s for s in r["clan_states"]}
        assert (TRK.format(pid) in states) is sees
        if sees:
            st = states[TRK.format(pid)]
            assert st["attributes"]["latitude"] == 41.003 and st["attributes"]["fl_remote"] and st["attributes"]["battery_level"] == 77
            assert st["attributes"]["member_id"] == pid and st["state"] == "not_home"
        track = await _call(ws, type="clan_radar/track", member=pid, start=now - 3600)
        assert track["success"] is sees
        if sees:
            assert len(track["result"]["points"]) == 4
            assert (await _call(ws, type="clan_radar/driving_report", member=pid))["success"]
    # A parent who limited a login's trips doesn't give them back through a clan.
    fl.data.setdefault("access", {})[dad.id] = {"see": "all", "history": "own", "live": False}
    dws = await _ws(hass, hass_ws_client, dad)
    assert not (await _call(dws, type="clan_radar/track", member=pid, start=now - 3600))["success"]
    assert not (await _call(dws, type="clan_radar/driving_report", member=pid))["success"]
    assert TRK.format(pid) in {s["entity_id"] for s in (await _call(dws, type="clan_radar/members"))["result"]["clan_states"]}
    fl.data["access"][dad.id]["history"] = "all"
    # Never an entity: every login could read it.
    assert hass.states.get(TRK.format(pid)) is None
    # What we send them: Dad, not the kid still waiting. Only points from after the link was made.
    fl.clans.clans[cid]["links"][lid]["at"] = now - 60
    fl.clans.clans[cid]["links"][lid]["sent"] = {}  # as if nothing had gone out yet
    fl.last["dad"] = {"tst": now - 30, "lat": 41.4, "lon": -82.2, "acc": 9}
    await hass.async_add_executor_job(fl.db.add_many, "dad", [
        {"tst": now - 600, "lat": 41.39, "lon": -82.2, "acc": 9, "received": now, "backfilled": 0},   # before the link: stays home
        {"tst": now - 30, "lat": 41.4, "lon": -82.2, "acc": 9, "received": now, "backfilled": 0}])
    link = fl.clans.clans[cid]["links"][lid]
    await fl.clans._send_one(cid, fl.clans.clans[cid], lid, link)
    out = [m for _u, m in sent if m["t"] == "sync"][-1]
    names = {p["name"]: p for p in out["people"]}
    assert set(names) == {"Dad"} and [q["tst"] for q in names["Dad"]["points"]] == [now - 30]
    assert names["Dad"]["rid"].startswith("clan_") and "snap" in names["Dad"]
    # Nothing new: no message until the heartbeat.
    n = len(sent)
    await fl.clans._send_one(cid, fl.clans.clans[cid], lid, link)
    assert len(sent) == n
    # An admin says OK for the kid: now shared too.
    await fl.clans.async_approve(mom, cid, "kid")
    await fl.clans._send_one(cid, fl.clans.clans[cid], lid, link)
    assert {p["name"] for p in sent[-1][1]["people"]} == {"Dad", "Kid"}


async def test_replays_and_strangers_are_ignored(hass, hass_client_no_auth, home):
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    client, lid, path = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    assert await _sync(client, path, 5, [{"rid": ANN, "name": "Ann"}]) == 200
    assert await _sync(client, path, 5, [{"rid": ANN, "name": "Renamed"}]) == 200   # same number again: ignored
    assert await _sync(client, path, 3, []) == 200                                  # older: ignored
    assert fl.clans.people[remote_id(lid, ANN)]["name"] == "Ann"
    r = await client.post(path, json={"d": clan_wire.seal("Z" * 32, {"t": "bye", "seq": 9})})
    assert r.status == 400 and fl.clans.clans[cid]["links"]
    # They can't pass off one of our own people, or slip in more than allowed.
    our = fl.clans._rid_of("dad")
    assert await _sync(client, path, 6, [{"rid": our, "name": "Fake Dad"}, *[{"rid": f"clan_{i:012x}", "name": f"P{i}"} for i in range(80)]]) == 200
    assert not any(p["name"] == "Fake Dad" for p in fl.clans.people.values())
    assert len(fl.clans.people) == 49   # 50 looked at, the fake one skipped


async def test_leaving_deletes_what_the_other_home_sent(hass, hass_client_no_auth, home):
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    client, lid, path = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    now = int(time.time())
    pt = {"tst": now - 10, "lat": 41.0, "lon": -82.0}
    bob = "clan_" + "b2" * 6
    assert await _sync(client, path, 1, [{"rid": ANN, "name": "Ann", "points": [pt]}, {"rid": bob, "name": "Bob", "points": [pt]}]) == 200
    ann, bobid = remote_id(lid, ANN), remote_id(lid, bob)
    # They take Bob out: he and his history go.
    assert await _sync(client, path, 2, [{"rid": ANN, "name": "Ann"}]) == 200
    assert bobid not in fl.clans.people and await hass.async_add_executor_job(fl.db.latest, bobid) is None
    assert await hass.async_add_executor_job(fl.db.latest, ann) is not None
    # Dad, the only one here, leaves: this home is out of the clan, the other home is told, Ann's history is gone.
    await fl.clans.async_remove(dad, cid, "dad")
    await hass.async_block_till_done()
    assert cid not in fl.clans.clans and not fl.clans.people
    assert await hass.async_add_executor_job(fl.db.latest, ann) is None
    assert sent[-1][1]["t"] == "bye"
    # Their webhook is gone too.
    r = await client.post(path, json={"d": clan_wire.seal(KEY, {"t": "sync", "seq": 3, "people": []})})
    assert r.status == 200 and not fl.clans.people   # Home Assistant answers unknown webhooks without saying so


async def test_they_say_bye(hass, hass_client_no_auth, home):
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    client, lid, path = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    assert await _sync(client, path, 1, [{"rid": ANN, "name": "Ann"}]) == 200
    r = await client.post(path, json={"d": clan_wire.seal(KEY, {"t": "bye", "seq": 2})})
    assert r.status == 200
    assert not fl.clans.clans[cid]["links"] and not fl.clans.people
    assert "dad" in fl.clans.clans[cid]["people"]   # the clan stays here


async def test_people_from_one_home_are_passed_to_the_other(hass, hass_client_no_auth, home):
    """Home A links to B and to C: B sees C's people through A, and A never sends C's people back to C."""
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    client, lid_b, path_b = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    _client2, lid_c, _path_c = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    fl.clans.clans[cid]["links"][lid_c]["url"] = "https://home-c.example/x"
    assert await _sync(client, path_b, 1, [{"rid": ANN, "name": "Ann", "snap": {"place": "home"}}]) == 200
    c = fl.clans.clans[cid]
    await fl.clans._send_one(cid, c, lid_c, c["links"][lid_c])
    to_c = sent[-1][1]["people"]
    assert {p["name"] for p in to_c} == {"Dad", "Ann"}
    c["links"][lid_b]["sigs"] = {}   # so something goes out
    await fl.clans._send_one(cid, c, lid_b, c["links"][lid_b])
    assert sent[-1][0].startswith("https://home-b.example")
    assert {p["name"] for p in sent[-1][1]["people"]} == {"Dad"}


async def test_removing_someone_from_clan_radar_takes_them_out_of_clans(hass, hass_client_no_auth, home):
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    await fl.async_remove_member("dad")
    await hass.async_block_till_done()
    assert cid not in fl.clans.clans and "dad" not in fl.data.get("clan_rids", {})
    assert sent[-1][1]["t"] == "bye"


async def test_clans_come_back_after_a_restart(hass, hass_client_no_auth, home):
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    client, lid, path = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    assert await _sync(client, path, 1, [{"rid": ANN, "name": "Ann", "points": [{"tst": int(time.time()), "lat": 41.0, "lon": -82.0}]}]) == 200
    await fl.async_save()
    entry = fl.entry
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    fl2 = hass.data[DOMAIN]
    assert fl2 is not fl and fl2.clans.clans[cid]["links"][lid]["seq_in"] == 1
    assert fl2.clans.people[remote_id(lid, ANN)]["name"] == "Ann"
    # The webhook works again after the restart.
    assert await _sync(client, path, 2, [{"rid": ANN, "name": "Ann B"}]) == 200
    assert fl2.clans.people[remote_id(lid, ANN)]["name"] == "Ann B"


async def test_relay_passes_clan_hooks(hass, hass_client_no_auth, home):
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins", None)
    inv = await fl.clans.async_invite(dad, cid)
    hook = clan_wire.parse_invite_link(inv["link"])[0].rsplit("/", 1)[1]
    assert hook in fl.clans.hooks() and fl.clans.hook_kind(hook) == "invite"
    from custom_components.clan_radar.trailvyu_relay import RelayClient

    rc = RelayClient(fl, {})
    assert hook in rc.hooks()


async def test_joining_with_a_bad_or_own_link(hass, home):
    fl, mom, dad, kid, sent = home
    with pytest.raises(Refused) as err:
        await fl.clans.async_join(dad, "hello there", None)
    assert err.value.code == "not_a_clan_link"
    cid = await fl.clans.async_create(dad, "Cousins", None)
    inv = await fl.clans.async_invite(dad, cid)
    with pytest.raises(Refused) as err:
        await fl.clans.async_join(dad, inv["link"], None)
    assert err.value.code == "own_link"
    grandpa_login = await hass.auth.async_create_user("Display", group_ids=["system-users"])
    with pytest.raises(Refused) as err:
        await fl.clans.async_join(grandpa_login, "https://x.example/api/webhook/" + HOOK + "#k=" + KEY, None)
    assert err.value.code == "no_phone"


async def test_whoever_makes_a_clan_is_in_it(hass, hass_ws_client, home):
    """Found on two real homes: an admin's new clan had nobody in it, not even them, so they never saw anyone."""
    fl, mom, dad, kid, _sent = home
    _person(hass, "mom", mom)
    mws, dws = await _ws(hass, hass_ws_client, mom), await _ws(hass, hass_ws_client, dad)
    r = await _call(mws, type="clan_radar/clans", action="create", name="Mine")
    assert set(fl.clans.clans[r["result"]["clan"]]["people"]) == {"mom"}
    r = await _call(mws, type="clan_radar/clans", action="create", name="Empty", member=None)
    assert fl.clans.clans[r["result"]["clan"]]["people"] == {}
    r = await _call(mws, type="clan_radar/clans", action="create", name="Grandpa's", member="grandpa")
    assert set(fl.clans.clans[r["result"]["clan"]]["people"]) == {"grandpa"}
    assert (await _call(dws, type="clan_radar/clans", action="create", name="X", member=None))["error"]["code"] == "not_allowed"
    assert (await _call(dws, type="clan_radar/clans", action="create", name="Y", member="grandpa"))["error"]["code"] == "not_allowed"


async def test_only_our_own_answer_counts_as_delivered(hass, home, aioclient_mock):
    """Found on two real homes: a Home Assistant that's still starting answers every webhook with an empty 200, and the
    points sent then were lost. Only Clan Radar's own answer counts."""
    from custom_components.clan_radar.clans import Clans

    fl, mom, dad, kid, _sent = home
    real = Clans._post.__get__(fl.clans)
    link = {"url": "https://home-b.example/api/webhook/" + "b" * 48, "key": KEY, "seq_out": 0}
    aioclient_mock.post(link["url"], text="")
    assert await real(link, {"t": "sync", "people": []}) is False
    aioclient_mock.clear_requests()
    aioclient_mock.post(link["url"], json={"ok": True})
    assert await real(link, {"t": "sync", "people": []}) is False
    aioclient_mock.clear_requests()
    aioclient_mock.post(link["url"], json={"ok": True, "l": "clan_radar"})
    assert await real(link, {"t": "sync", "people": []}) is True
    assert link["seq_out"] == 3


async def test_someone_new_brings_where_they_are_now(hass, home):
    """Their current spot (with the battery) goes along when they join, even if it's from before the link. Older history doesn't."""
    fl, mom, dad, kid, sent = home
    now = int(time.time())
    await hass.async_add_executor_job(fl.db.add_many, "dad", [
        {"tst": now - 900, "lat": 41.39, "lon": -82.2, "acc": 9, "batt": 50, "received": now, "backfilled": 0},
        {"tst": now - 600, "lat": 41.40, "lon": -82.2, "acc": 9, "batt": 55, "received": now, "backfilled": 0}])
    fl.last["dad"] = {"tst": now - 600, "lat": 41.40, "lon": -82.2, "acc": 9, "batt": 55}
    cid = await fl.clans.async_create(dad, "Cousins")
    c = fl.clans.clans[cid]
    c["links"]["L1"] = {"hook": "c" * 48, "url": "https://home-b.example/x", "key": KEY, "at": now, "seq_out": 0, "seq_in": 0,
                        "sent": {}, "sigs": {}, "next": 0, "fail": 0}
    await fl.clans._send_one(cid, c, "L1", c["links"]["L1"])
    pts = sent[-1][1]["people"][0]["points"]
    assert [q["tst"] for q in pts] == [now - 600] and pts[0]["batt"] == 55


async def test_a_spot_saved_just_after_the_first_message_still_goes(hass, home):
    """Seen once in three runs on two real homes: the first message went before the phone's newest point was saved, and
    that point (with the battery) was then never sent."""
    fl, mom, dad, kid, sent = home
    now = int(time.time())
    cid = await fl.clans.async_create(dad, "Cousins")
    c = fl.clans.clans[cid]
    c["links"]["L1"] = {"hook": "c" * 48, "url": "https://home-b.example/x", "key": KEY, "at": now, "seq_out": 0, "seq_in": 0,
                        "sent": {}, "sigs": {}, "next": 0, "fail": 0}
    await fl.clans._send_one(cid, c, "L1", c["links"]["L1"])
    assert "points" not in sent[-1][1]["people"][0]
    await hass.async_add_executor_job(fl.db.add, "dad", {"tst": now - 120, "lat": 41.4, "lon": -82.2, "acc": 9, "batt": 61, "received": now, "backfilled": 0})
    fl.last["dad"] = {"tst": now - 120, "lat": 41.4, "lon": -82.2, "acc": 9, "batt": 61}
    c["links"]["L1"]["ok_at"] = 0  # due again
    await fl.clans._send_one(cid, c, "L1", c["links"]["L1"])
    assert [q["batt"] for q in sent[-1][1]["people"][0]["points"]] == [61]


async def test_a_kid_cant_bring_in_or_remove_another_home(hass, hass_ws_client, hass_client_no_auth, home):
    """Another home sees everyone the clan shares: a kid can't invite one, and only an admin, the clan's maker or whoever
    brought a home in can remove it for everyone."""
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins")
    await fl.clans.async_add(kid, cid, "kid")
    kws = await _ws(hass, hass_ws_client, kid)
    assert (await _call(kws, type="clan_radar/clans", action="invite", clan=cid))["error"]["code"] == "not_allowed"
    assert fl.clans.card_info(kid)["clans"][0]["can_invite"] is False
    assert fl.clans.card_info(dad)["clans"][0]["can_invite"] is True
    client, lid, path = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    assert await _sync(client, path, 1, [{"rid": ANN, "name": "Ann"}]) == 200
    assert (await _call(kws, type="clan_radar/clans", action="end_link", clan=cid, link=lid))["error"]["code"] == "not_allowed"
    assert (await _call(kws, type="clan_radar/clans", action="remove_remote", person=remote_id(lid, ANN)))["error"]["code"] == "not_allowed"
    assert fl.clans.card_info(kid)["clans"][0]["links"][0]["can_remove"] is False
    assert fl.clans.card_info(dad)["clans"][0]["links"][0]["can_remove"] is True
    assert fl.clans.clans[cid]["links"]
    dws = await _ws(hass, hass_ws_client, dad)
    assert (await _call(dws, type="clan_radar/clans", action="remove_remote", person=remote_id(lid, ANN)))["success"]
    assert not fl.clans.clans[cid]["links"] and not fl.clans.people


async def test_newest_reading_is_there_before_the_history_is_saved(hass, hass_client_no_auth, home):
    """Seen on two real homes: the map asked while the points were being saved, and showed someone without a battery."""
    fl, mom, dad, kid, sent = home
    cid = await fl.clans.async_create(dad, "Cousins")
    client, lid, path = await _link_other_home(hass, hass_client_no_auth, fl, cid, dad)
    seen_at_write = []
    real = fl.db.add_many

    def spy(member, rows):
        seen_at_write.append((fl.clans.people.get(member) or {}).get("last", {}).get("batt"))
        return real(member, rows)

    fl.db.add_many = spy
    assert await _sync(client, path, 1, [{"rid": ANN, "name": "Ann", "snap": {"place": "home"},
                                          "points": [{"tst": int(time.time()) - 5, "lat": 41.0, "lon": -82.0, "batt": 64}]}]) == 200
    assert seen_at_write == [64]
