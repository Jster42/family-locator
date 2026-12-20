"""Websocket commands used by the Clan Radar map card."""

from __future__ import annotations

import time
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from . import access, checkin, spots, geocoder, valhalla
from .addresses import NotReachable
from .const import (
    CONF_PRIVATE_MODE, CONF_SPEEDING_MPH, DOMAIN, INVITE_HOURS, SIGNAL_MEMBER_UPDATED, SOURCE_FINDMY, SOURCE_OWNTRACKS,
    TRAVEL_MAX_HOURS, WATCH_DEFAULT_MINUTES,
)


def _fl(hass: HomeAssistant):
    return hass.data.get(DOMAIN)


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    for cmd in (
        ws_members, ws_track, ws_driving, ws_add, ws_update, ws_remove, ws_invite, ws_revoke, ws_watch,
        ws_access_list, ws_access_set, ws_hidden_set, ws_color_set, ws_things_set, ws_sources, ws_set_source, ws_set_app_backup, ws_findmy_link, ws_findmy_stop,
        ws_settings_set, ws_places_set, ws_address_set, ws_geocode, ws_roads_match, ws_roads_home,
        ws_home_set, ws_travel_set, ws_travel_end, ws_checkin, ws_checkins, ws_checkin_subs, ws_clans,
    ):
        websocket_api.async_register_command(hass, cmd)


def _not_ready(connection, msg) -> None:
    connection.send_error(msg["id"], "not_ready", "Clan Radar is not set up")


def _not_allowed(connection, msg) -> None:
    connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Your login isn't allowed to do that")


def _fixes_for(fl, user, see) -> list[dict[str, Any]]:
    """Corrected addresses. Where they are says where someone has been, so a login that can't see everyone only gets
    the ones next to a person it can see."""
    fixes = fl.data.get("address_fixes", [])
    if (user and user.is_admin) or see == "all":
        return fixes
    here = [p for mid, p in fl.last.items() if mid in fl.members and access.can_see(fl, user, mid)]
    return [f for f in fixes if any(spots.nearest([f], p["lat"], p["lon"], spots.NEAR_M) for p in here)]


def _colors_for(fl, user, see) -> dict[str, str]:
    """Picked colors, only for the people and things this login can see: an entity id gives away a name."""
    things = {t.get("entity_id") for t in fl.data.get("things", [])}

    def shown(eid: str) -> bool:
        if (user and user.is_admin) or see == "all" or eid in see or eid in things:
            return True
        st = fl.hass.states.get(eid)
        return bool(user and st and st.attributes.get("user_id") == user.id)

    return {e: c for e, c in fl.data.get("colors", {}).items() if shown(e)}


@websocket_api.websocket_command({vol.Required("type"): "clan_radar/members", vol.Optional("page"): str})
@callback
def ws_members(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    user = connection.user
    if msg.get("page") and user and user.is_admin:
        # Where the card is, so a tapped notification (crash alert, Find My, OwnTracks stopped) opens it.
        hass.async_create_task(fl.async_set_card_page(msg["page"]))
    from . import CARD_VERSION  # noqa: PLC0415 - this module is loaded by the package itself

    perms = access.perms_for(fl, user)
    see = perms["see"]
    connection.send_result(msg["id"], {
        "card": CARD_VERSION,  # the card refreshes itself when the page it's on is older
        "members": [fl.member_info(mid) for mid in fl.members if access.can_see(fl, user, mid)],
        "now": int(time.time()),
        "admin": bool(user and user.is_admin),
        "me": perms,
        "hidden": sorted(fl.data.get("hidden", [])),
        "things": fl.data.get("things", []),
        "colors": _colors_for(fl, user, see),
        "places": fl.data.get("places", {}),
        "address_fixes": _fixes_for(fl, user, see),
        "settings": {"speeding_mph": round(fl.speeding_mph)},
        "private_mode": fl.private_mode,
        "own_roads": bool(fl.valhalla_urls),
        "own_geocoder": bool(fl.geocoder_url),  # the address itself stays here: it can hold a key
        "down": fl.down_now() if user and user.is_admin else [],
        "person_homes": {p: fl.home_info(p) for p in fl.data.get("person_homes", {}) if (st := fl.hass.states.get(p)) and user and (user.is_admin or user.id == st.attributes.get("user_id") or see == "all" or p in see)},
        "my_phones": fl.notify_services_for(connection.user.id if connection.user else None),
        # Whose phones an admin can send an alert to, besides their own (#140).
        "family_phones": checkin.family_phones(fl, user.id) if user and user.is_admin else [],
        **_checkin_info(fl, user),
        **(fl.clans.card_info(user) if fl.clans else {"clans": [], "clan_pick": [], "clan_states": []}),
    })


def _checkin_info(fl, user) -> dict[str, Any]:
    """What the card needs for check-ins: who this login can check in, its "Get check-ins" choice and
    phones, and the newest check-in of each person whose history it may see (to know when to refresh)."""
    uid = user.id if user else None
    return {
        "checkin_members": checkin.owned_members(fl, user),
        "checkin_sub": fl.data.get("checkin_subs", {}).get(uid) if uid else None,
        "checkin_phones": checkin.owned_phones(fl, uid),
        "checkin_last": {
            mid: cid for mid, cid in fl.checkin_last.items()
            if mid in fl.members and access.can_history(fl, user, mid)
        },
    }


def _refused(connection, msg, err: checkin.Refused) -> None:
    connection.send_error(msg["id"], err.code, str(err))


def _active(connection) -> bool:
    return connection.user is not None and connection.user.is_active


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/checkin",
    vol.Optional("member"): str,
    vol.Optional("place"): vol.Any(None, str),
})
@websocket_api.async_response
async def ws_checkin(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if not _active(connection):
        return _not_allowed(connection, msg)
    try:
        result = await checkin.async_check_in(fl, connection.user, msg.get("member"), msg.get("place"))
    except checkin.Refused as err:
        return _refused(connection, msg, err)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/checkins",
    vol.Required("member"): str,
    vol.Required("start"): vol.Coerce(int),
    vol.Optional("end"): vol.Coerce(int),
    vol.Optional("after"): vol.All([vol.Coerce(int)], vol.Length(min=2, max=2)),
})
@websocket_api.async_response
async def ws_checkins(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """A person's check-ins, oldest first, a page at a time (same permission as their trips)."""
    fl = _fl(hass)
    if fl is None or msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    if not _active(connection) or not access.can_history(fl, connection.user, msg["member"]):
        return _not_allowed(connection, msg)
    end = msg.get("end") or int(time.time()) + 60
    after = tuple(msg["after"]) if msg.get("after") else None
    rows = await hass.async_add_executor_job(
        fl.db.checkins_page, msg["member"], msg["start"], end, after, checkin.PAGE + 1
    )
    more = len(rows) > checkin.PAGE
    rows = rows[:checkin.PAGE]
    connection.send_result(msg["id"], {
        "items": rows,
        "next": [rows[-1]["tst"], rows[-1]["id"]] if more else None,
    })


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/checkin_subs",
    vol.Required("phones"): [str],
    vol.Optional("page", default=""): str,
})
@websocket_api.async_response
async def ws_checkin_subs(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Turn "Get check-ins" on for some of this login's phones, or off with an empty list."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if not _active(connection):
        return _not_allowed(connection, msg)
    try:
        sub = await checkin.async_set_subscription(fl, connection.user, msg["phones"], msg["page"])
    except checkin.Refused as err:
        return _refused(connection, msg, err)
    connection.send_result(msg["id"], sub)


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/track",
    vol.Required("member"): str,
    vol.Required("start"): vol.Coerce(int),
    vol.Optional("end"): vol.Coerce(int),
})
@websocket_api.async_response
async def ws_track(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if not _history_ok(fl, connection, msg):
        return
    end = msg.get("end") or int(time.time()) + 60
    rows = await hass.async_add_executor_job(fl.db.track, msg["member"], msg["start"], end, TRACK_PAGE + 1)
    more = len(rows) > TRACK_PAGE
    rows = rows[:TRACK_PAGE]
    connection.send_result(msg["id"], {
        "fields": ["tst", "lat", "lon", "acc", "vel", "alt", "cog", "batt", "bs", "conn", "trig", "received", "backfilled"],
        "points": rows,
        # A long range comes in pages, oldest first: ask again from next_start for the rest (#68).
        "more": more,
        "next_start": int(rows[-1][0]) + 1 if more else None,
    })


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/geocode",
    vol.Optional("lat"): vol.All(vol.Coerce(float), vol.Range(-90, 90)),
    vol.Optional("lon"): vol.All(vol.Coerce(float), vol.Range(-180, 180)),
    vol.Optional("q"): vol.All(str, vol.Length(min=1, max=200)),
})
@websocket_api.async_response
async def ws_geocode(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The address at a spot: from the family's own server when an admin set one (geocoder.py), otherwise from the
    neighbourhood maps kept at home (addresses.py)."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if not (base := fl.geocoder_url):
        if "lat" not in msg or "lon" not in msg:
            return connection.send_error(msg["id"], "not_set", "No address server is set")
        try:
            found = await fl.addresses.find(msg["lat"], msg["lon"], hass.config.country, download=not fl.private_mode)
        except NotReachable:
            return connection.send_error(msg["id"], "not_here", "That neighbourhood isn't downloaded yet")
        return connection.send_result(msg["id"], {"address": found})
    if "q" not in msg and not ("lat" in msg and "lon" in msg):
        return connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Send lat and lon, or q")
    try:
        if "q" in msg:
            result: Any = await geocoder.search(hass, base, msg["q"], hass.config.country, fl.geocoder_backend)
        else:
            result = await geocoder.reverse(hass, base, msg["lat"], msg["lon"], fl.geocoder_backend)
    except geocoder.GeocoderDown as err:
        fl.note_down("geocoder")
        return connection.send_error(msg["id"], "geocoder_down", str(err))
    except geocoder.GeocoderError as err:
        fl.note_up("geocoder")
        return connection.send_error(msg["id"], "geocoder", str(err))
    fl.note_up("geocoder")
    connection.send_result(msg["id"], {"result": result})


_LAT, _LON = vol.All(vol.Coerce(float), vol.Range(-90, 90)), vol.All(vol.Coerce(float), vol.Range(-180, 180))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/roads/match",
    vol.Required("points"): vol.All([vol.ExactSequence([_LAT, _LON])], vol.Length(min=2, max=20000)),
    vol.Optional("foot", default=False): bool,
})
@websocket_api.async_response
async def ws_roads_match(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Draw a trip along the roads with the family's own road server. Never asks a public one."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if not (urls := fl.valhalla_urls):
        return connection.send_error(msg["id"], "not_set", "No road server is set")
    try:
        got = await valhalla.match(hass, urls, [(a, b) for a, b in msg["points"]], msg["foot"])
    except valhalla.ValhallaDown:
        fl.note_down("roads")
        return connection.send_error(msg["id"], "roads", "The road server couldn't be reached")
    fl.note_up("roads")
    connection.send_result(msg["id"], got)


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/roads/home", vol.Required("lat"): _LAT, vol.Required("lon"): _LON,
    vol.Optional("zone"): str,  # their own Home (#116), else zone.home
})
@websocket_api.async_response
async def ws_roads_home(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The drive home from a spot, for someone located by another tracker. Own road server only."""
    fl = _fl(hass)
    zone = msg.get("zone") or "zone.home"
    home = hass.states.get(zone) if zone.startswith("zone.") else None
    if fl is None:
        return _not_ready(connection, msg)
    if not fl.valhalla_urls or home is None or home.attributes.get("latitude") is None:
        return connection.send_error(msg["id"], "not_set", "No road server or home is set")
    end = (home.attributes["latitude"], home.attributes["longitude"])
    try:
        got = await valhalla.drive(hass, fl.valhalla_urls, (msg["lat"], msg["lon"]), end)
    except valhalla.ValhallaDown:
        fl.note_down("roads")
        return connection.send_error(msg["id"], "roads", "The road server couldn't be reached")
    fl.note_up("roads")
    connection.send_result(msg["id"], got)


TRACK_PAGE = 20000  # points per page of clan_radar/track


def _history_ok(fl, connection, msg) -> bool:
    """Someone of this home the login may see the trips of, or someone from another home in a clan with them."""
    mid = msg["member"]
    if fl is not None and fl.clans and fl.clans.is_remote(mid):
        if fl.clans.can_history(connection.user, mid):
            return True
        _not_allowed(connection, msg)
        return False
    if fl is None or mid not in fl.members:
        connection.send_error(msg["id"], "not_found", "Unknown member")
        return False
    if not access.can_history(fl, connection.user, mid):
        _not_allowed(connection, msg)
        return False
    return True


CLAN_ACTIONS = ("create", "rename", "add", "approve", "remove", "remove_remote", "end_link", "delete", "invite",
                "cancel_invites", "join")
_ID = vol.All(str, vol.Length(min=1, max=80))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/clans",
    vol.Required("action"): vol.In(CLAN_ACTIONS),
    vol.Optional("clan"): _ID,
    vol.Optional("member"): vol.Any(_ID, None),
    vol.Optional("person"): _ID,
    vol.Optional("link"): vol.All(str, vol.Length(min=1, max=1000)),
    vol.Optional("name"): vol.All(str, vol.Length(min=1, max=200)),
})
@websocket_api.async_response
async def ws_clans(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Everything the card changes about clans (clans.py checks who may do what)."""
    from .clans import Refused  # noqa: PLC0415

    fl = _fl(hass)
    if fl is None or not fl.clans:
        return _not_ready(connection, msg)
    if not _active(connection):
        return _not_allowed(connection, msg)
    c, user, act = fl.clans, connection.user, msg["action"]

    def need(key: str) -> Any:
        if not msg.get(key):
            raise Refused("missing")
        return msg[key]

    try:
        result: Any = None
        if act == "create":
            # No member: whoever makes it. member None: an admin starting it with nobody yet.
            result = {"clan": await c.async_create(user, need("name"), msg.get("member"), nobody="member" in msg and msg["member"] is None)}
        elif act == "rename":
            await c.async_rename(user, need("clan"), need("name"))
        elif act in ("add", "approve", "remove"):
            await getattr(c, f"async_{act}")(user, need("clan"), need("member"))
        elif act == "remove_remote":
            await c.async_remove_remote(user, need("person"))
        elif act == "end_link":
            await c.async_end_link(user, need("clan"), need("link"))
        elif act == "delete":
            await c.async_delete(user, need("clan"))
        elif act == "invite":
            result = await c.async_invite(user, need("clan"))
        elif act == "cancel_invites":
            await c.async_cancel_invites(user, need("clan"))
        elif act == "join":
            result = {"clan": await c.async_join(user, need("link"), msg.get("member"))}
    except Refused as err:
        return connection.send_error(msg["id"], err.code, err.code)
    connection.send_result(msg["id"], {"ok": True, **(result or {}), **c.card_info(user)})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/driving_report",
    vol.Required("member"): str,
    vol.Optional("weeks", default=4): vol.All(vol.Coerce(int), vol.Range(1, 12)),
})
@websocket_api.async_response
async def ws_driving(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Weekly driving report: totals, drives and events per week (see driving.py).

    Built from location history, so it follows the same permission as the trip history.
    """
    fl = _fl(hass)
    if not _history_ok(fl, connection, msg):
        return
    connection.send_result(msg["id"], await fl.async_driving_report(msg["member"], msg["weeks"]))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/add",
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=60)),
    vol.Optional("kid", default=False): bool,
    vol.Optional("person"): vol.Any(str, None),
    vol.Optional("hours", default=INVITE_HOURS): vol.All(vol.Coerce(int), vol.Range(1, 168)),
    vol.Optional("source", default=SOURCE_OWNTRACKS): str,
    vol.Optional("findmy_backup", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_add(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    src = msg["source"]
    m = await fl.async_add_member(msg["name"], msg["kid"], msg.get("person"))
    if src == SOURCE_OWNTRACKS:
        inv = await fl.async_create_invite(m["id"], msg["hours"], findmy_backup=msg["findmy_backup"])
        return connection.send_result(msg["id"], {"member": fl.member_info(m["id"]), "invite": inv})
    if src == SOURCE_FINDMY:
        # Find My only: their setup link is just the Apple sign-in, done by them.
        link = await fl.findmy.async_create_link(m["id"], "only", msg["hours"])
        await fl.async_set_source(m["id"], SOURCE_FINDMY)
        return connection.send_result(msg["id"], {"member": fl.member_info(m["id"]), "invite": link})
    # Located by a tracker Home Assistant already has: no OwnTracks setup link.
    cand = {c["id"]: c for c in fl.source_candidates(m["id"])}
    if src not in cand or cand[src].get("in_use_by"):
        await fl.async_remove_member(m["id"])
        return connection.send_error(
            msg["id"], "bad_source",
            "That tracker isn't one of this person's, or it already locates someone else",
        )
    await fl.async_set_source(m["id"], src)
    connection.send_result(msg["id"], {"member": fl.member_info(m["id"]), "invite": None})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/update",
    vol.Required("member"): str,
    vol.Optional("name"): str,
    vol.Optional("kid"): bool,
    vol.Optional("person"): vol.Any(str, None),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None or msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    await fl.async_update_member(msg["member"], name=msg.get("name"), kid=msg.get("kid"), person=msg.get("person"))
    connection.send_result(msg["id"], fl.member_info(msg["member"]))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/remove",
    vol.Required("member"): str,
    vol.Optional("delete_history", default=True): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_remove(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None or msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    await fl.async_remove_member(msg["member"], msg["delete_history"], hide_person=True)
    connection.send_result(msg["id"], {"removed": msg["member"], "hidden": fl.data.get("hidden", [])})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/invite",
    vol.Required("member"): str,
    vol.Optional("hours", default=INVITE_HOURS): vol.All(vol.Coerce(int), vol.Range(1, 168)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_invite(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None or msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    connection.send_result(msg["id"], await fl.async_create_invite(msg["member"], msg["hours"]))


@websocket_api.websocket_command({vol.Required("type"): "clan_radar/revoke", vol.Required("member"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_revoke(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None or msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    await fl.async_revoke_invites(msg["member"])
    connection.send_result(msg["id"], {"revoked": msg["member"]})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/watch",
    vol.Required("member"): str,
    vol.Optional("minutes", default=WATCH_DEFAULT_MINUTES): vol.All(vol.Coerce(int), vol.Range(1, 240)),
})
@callback
def ws_watch(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None or msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    if not access.can_watch(fl, connection.user, msg["member"]):
        return _not_allowed(connection, msg)
    fl.watch(msg["member"], msg["minutes"])
    connection.send_result(msg["id"], fl.member_info(msg["member"]))


@websocket_api.websocket_command({vol.Required("type"): "clan_radar/access/list"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_access_list(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    connection.send_result(msg["id"], {"logins": await access.async_list_logins(fl)})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/access/set",
    vol.Required("user_id"): str,
    vol.Required("see"): vol.Any("all", [str]),
    vol.Required("history"): vol.In(access.HISTORY_CHOICES),
    vol.Required("live"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_access_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    user = await hass.auth.async_get_user(msg["user_id"])
    if user is None or user.system_generated:
        return connection.send_error(msg["id"], "not_found", "Unknown login")
    perms = access.clean({"see": msg["see"], "history": msg["history"], "live": msg["live"]})
    fl.data.setdefault("access", {})[user.id] = perms
    await fl.async_save()
    connection.send_result(msg["id"], {"user_id": user.id, "perms": perms})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/hidden/set",
    vol.Required("entity_id"): vol.Match(r"^(person|device_tracker)\.[a-z0-9_]+$"),
    vol.Required("hidden"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_hidden_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Hide someone from the map for everyone (service logins like mqtt, old people)."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    hidden = set(fl.data.get("hidden", []))
    if msg["hidden"]:
        hidden.add(msg["entity_id"])
    else:
        hidden.discard(msg["entity_id"])
    fl.data["hidden"] = sorted(hidden)
    await fl.async_save()
    connection.send_result(msg["id"], {"hidden": fl.data["hidden"]})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/color/set",
    vol.Required("entity_id"): vol.Match(r"^(person|device_tracker)\.[a-z0-9_]+$"),
    vol.Required("color"): vol.Any(None, vol.Match(r"^#[0-9a-fA-F]{6}$")),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_color_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Pick a person's color on the map for everyone, or None to go back to the automatic one."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    colors = dict(fl.data.get("colors", {}))
    if msg["color"]:
        colors[msg["entity_id"]] = msg["color"].lower()
    else:
        colors.pop(msg["entity_id"], None)
    fl.data["colors"] = colors
    await fl.async_save()
    connection.send_result(msg["id"], {"colors": colors})


THING_KINDS = ("car", "keys", "bag", "pet", "bike", "tag")


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/things/set",
    vol.Required("things"): [vol.Schema({
        vol.Required("entity_id"): vol.Match(r"^device_tracker\.[a-z0-9_]+$"),
        vol.Required("name"): vol.All(str, vol.Length(min=1, max=40)),
        vol.Optional("kind", default="tag"): vol.In(THING_KINDS),
    })],
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_things_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Tags and trackers on the family map: a Tile on the keys, an AirTag in a bag, the car (#15, #25)."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    seen, out = set(), []
    for t in msg["things"]:
        if t["entity_id"] in seen:
            continue
        seen.add(t["entity_id"])
        out.append({"entity_id": t["entity_id"], "name": t["name"].strip(), "kind": t.get("kind", "tag")})
    fl.data["things"] = out
    await fl.async_save()
    connection.send_result(msg["id"], {"things": out})


# Per-person location source. Idea from Family Map by woody4165 (github.com/VicB3C/family-map).
@websocket_api.websocket_command({vol.Required("type"): "clan_radar/sources", vol.Required("member"): str})
@websocket_api.require_admin
@callback
def ws_sources(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    m = fl.members[msg["member"]]
    connection.send_result(msg["id"], {
        "current": fl.source_of(m), "person": m.get("person"), "sources": fl.source_candidates(msg["member"]),
        "app_backup": m.get("app_backup"), "app_backup_active": msg["member"] in fl._app_active,
    })


# The Home Assistant app on their phone as OwnTracks' backup: fills in, and switches its GPS on, when OwnTracks goes quiet.
@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/set_app_backup",
    vol.Required("member"): str,
    vol.Optional("tracker"): vol.Any(None, str),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_app_backup(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    mid, trk = msg["member"], msg.get("tracker")
    if mid not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    if trk:
        if not fl.is_owntracks(fl.members[mid]):
            return connection.send_error(msg["id"], "not_owntracks", "A backup is only for people located by OwnTracks")
        if trk not in {c["id"] for c in fl.app_backup_candidates(mid)}:
            return connection.send_error(msg["id"], "bad_tracker", "That isn't this person's Home Assistant app")
    await fl.async_set_app_backup(mid, trk)
    connection.send_result(msg["id"], fl.member_info(mid))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/set_source",
    vol.Required("member"): str,
    vol.Required("source"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_source(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    mid, src = msg["member"], msg["source"]
    if mid not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    if src == SOURCE_FINDMY:
        if not (fl.members[mid].get("findmy") or {}).get("state") == "ok":
            return connection.send_error(msg["id"], "findmy_not_set_up", "Send them a Find My setup link first")
    elif src != SOURCE_OWNTRACKS:
        cand = {c["id"]: c for c in fl.source_candidates(mid)}
        if src not in cand:
            return connection.send_error(msg["id"], "bad_source", "That tracker isn't one of this person's trackers")
        if cand[src].get("in_use_by"):
            return connection.send_error(msg["id"], "source_in_use", "That tracker already locates someone else")
    await fl.async_set_source(mid, src)
    connection.send_result(msg["id"], fl.member_info(mid))


# Find My for iPhones: the person signs in to Apple themselves, on their own setup link.
@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/findmy_link",
    vol.Required("member"): str,
    vol.Optional("mode", default="backup"): vol.In(["backup", "only"]),
    vol.Optional("hours", default=INVITE_HOURS): vol.All(vol.Coerce(int), vol.Range(1, 168)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_findmy_link(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    connection.send_result(msg["id"], await fl.findmy.async_create_link(msg["member"], msg["mode"], msg["hours"]))


@websocket_api.websocket_command({vol.Required("type"): "clan_radar/findmy_stop", vol.Required("member"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_findmy_stop(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if msg["member"] not in fl.members:
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    await fl.findmy.async_stop(msg["member"])
    connection.send_result(msg["id"], fl.member_info(msg["member"]))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/settings/set",
    vol.Optional("speeding_mph"): vol.All(vol.Coerce(int), vol.Range(min=30, max=120)),
    vol.Optional("private_mode"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_settings_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Family-wide settings an admin can change from the card. The speeding speed is read live by the
    driving report and the driving alerts, and private mode before every lookup, so they take effect without
    restarting the integration."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    opts = {**fl.entry.options, **{k: msg[k] for k in (CONF_SPEEDING_MPH, CONF_PRIVATE_MODE) if k in msg}}
    if opts != dict(fl.entry.options):
        fl.skip_reload = True
        hass.config_entries.async_update_entry(fl.entry, options=opts)
    if fl.private_mode and not fl.valhalla_urls and fl.drive:
        gone = list(fl.drive)
        fl.drive.clear()  # the drive home came from a public service: don't keep showing an old one
        for mid in gone:
            async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format(mid))
    connection.send_result(msg["id"], {"speeding_mph": round(fl.speeding_mph), "private_mode": fl.private_mode})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/places/set",
    vol.Required("zone"): vol.Match(r"^zone\.[a-z0-9_]+$"),
    vol.Optional("address", default=""): vol.All(str, vol.Length(max=200)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_places_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """A saved place's own street address, shown instead of the looked-up one while someone is there (#65).
    An empty address goes back to the looked-up one."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    places = dict(fl.data.get("places", {}))
    addr = " ".join(msg["address"].split())
    if addr:
        places[msg["zone"]] = {**places.get(msg["zone"], {}), "address": addr}
    else:
        places.pop(msg["zone"], None)
    fl.data["places"] = places
    await fl.async_save()
    connection.send_result(msg["id"], {"places": places})


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/address/set",
    vol.Required("lat"): vol.All(vol.Coerce(float), vol.Range(min=-90, max=90)),
    vol.Required("lon"): vol.All(vol.Coerce(float), vol.Range(min=-180, max=180)),
    vol.Required("address"): vol.All(str, vol.Length(max=200)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_address_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Correct the address of a spot that isn't a saved place, for everyone and for good. Empty: the looked-up one."""
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    fixes = spots.corrected(fl.data.get("address_fixes", []), msg["lat"], msg["lon"], " ".join(msg["address"].split()))
    fl.data["address_fixes"] = fixes
    await fl.async_save()
    connection.send_result(msg["id"], {"address_fixes": fixes})


# ---------- each person's own Home, and travel mode (#116) ----------
def _may_change_home(fl, user, who: str) -> bool:
    """Admins for anyone; everyone else only for themselves, and kids not at all."""
    if user is None:
        return False
    if user.is_admin:
        return True
    if who in fl.members:
        own = access.is_own(fl, user, who)
    else:
        st = fl.hass.states.get(who)
        own = bool(st and st.attributes.get("user_id") == user.id)
    return own and not fl.is_kid(who)


async def _home_change(hass: HomeAssistant, connection, msg: dict[str, Any], change) -> None:
    fl = _fl(hass)
    if fl is None:
        return _not_ready(connection, msg)
    if not fl.can_have_home(msg["member"]):
        return connection.send_error(msg["id"], "not_found", "Unknown member")
    if not _may_change_home(fl, connection.user, msg["member"]):
        return _not_allowed(connection, msg)
    try:
        await change(fl)
    except ValueError as err:
        return connection.send_error(msg["id"], "invalid", str(err))
    connection.send_result(msg["id"], fl.home_info(msg["member"]))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/home/set",
    vol.Required("member"): str,  # a member, or the person entity of someone Clan Radar doesn't track
    vol.Required("zone"): vol.Any(None, str),  # None: back to the family's Home (zone.home)
})
@websocket_api.async_response
async def ws_home_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    await _home_change(hass, connection, msg, lambda fl: fl.async_set_home(msg["member"], msg["zone"]))


@websocket_api.websocket_command({
    vol.Required("type"): "clan_radar/travel/set",
    vol.Required("member"): str,
    vol.Required("zone"): str,
    vol.Exclusive("hours", "end"): vol.All(vol.Coerce(int), vol.Range(1, TRAVEL_MAX_HOURS)),
    vol.Exclusive("until", "end"): vol.Coerce(int),  # unix time
})
@websocket_api.async_response
async def ws_travel_set(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    until = msg.get("until") or time.time() + msg.get("hours", 72) * 3600
    await _home_change(hass, connection, msg, lambda fl: fl.async_set_travel(msg["member"], msg["zone"], until))


@websocket_api.websocket_command({vol.Required("type"): "clan_radar/travel/end", vol.Required("member"): str})
@websocket_api.async_response
async def ws_travel_end(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    await _home_change(hass, connection, msg, lambda fl: fl.async_end_travel(msg["member"]))
