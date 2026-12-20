"""Check-ins: a person tells the family where they are ("Jo checked in at Mom's").

Rules, in short:
  - Only the person themselves can check in, from their own Home Assistant login. An admin can't
    check in for someone else and an automation can't either, so "Jo checked in" always means Jo did.
  - The place is what they typed. With no place given (the action, or a blank one there), it's the saved place
    (zone) at their last location, however old: where the map has them, or just "checked in" away from one. The
    Check in box starts with the same and says how old it is; a box cleared in the card is just "checked in".
  - Check-ins go only to people who turned on "Get check-ins", only to their own phones, and only if
    they're still allowed to see that person. That is checked again every time one is sent.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import TYPE_CHECKING, Any

from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import ServiceValidationError

from . import access
from .const import DOMAIN
from .i18n import tr

if TYPE_CHECKING:
    from .hub import ClanRadar

_LOGGER = logging.getLogger(__name__)

EVENT = "clan_radar_check_in"
FRESH_S = 900          # a location older than 15 minutes is marked stale on the check-in
FUTURE_SLACK_S = 120   # a location "from the future" (phone clock ahead) by more than this isn't trusted
PLACE_MAX = 80
PAGE = 500             # check-ins per page of clan_radar/checkins

_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class Refused(ServiceValidationError):
    """A check-in that can't be made, with a reason the person can act on."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---------- who ----------
async def async_active_user(hass: HomeAssistant, user_id: str | None) -> User | None:
    """The login behind a request, if it exists and is switched on."""
    if not user_id:
        return None
    user = await hass.auth.async_get_user(user_id)
    return user if user is not None and user.is_active else None


def _person_of(fl: ClanRadar, mid: str) -> State | None:
    """The Home Assistant person this member is: the one they're linked to and nobody else. With no link,
    the person (with a login) who uses their Clan Radar tracker, if that's exactly one login."""
    m = fl.members.get(mid)
    if not m:
        return None
    if m.get("person"):
        return fl.hass.states.get(m["person"])
    trk = access.tracker_id(fl, mid)
    users = [
        st for st in fl.hass.states.async_all("person")
        if st.attributes.get("user_id") and trk in (st.attributes.get("device_trackers") or [])
    ]
    return users[0] if len({st.attributes["user_id"] for st in users}) == 1 else None


def owner_user_id(fl: ClanRadar, mid: str) -> str | None:
    """The one login that speaks for this member, or None."""
    st = _person_of(fl, mid)
    return st.attributes.get("user_id") if st else None


def owned_members(fl: ClanRadar, user: User | None) -> list[str]:
    if user is None:
        return []
    return [mid for mid in fl.members if owner_user_id(fl, mid) == user.id]


def member_from_action(fl: ClanRadar, value: str) -> str:
    """The member id for what an action was given: their Clan Radar tracker (as picked in the UI, even
    after it was renamed) or the member id itself."""
    value = str(value).strip()
    if value.startswith("device_tracker."):
        from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

        ent = er.async_get(fl.hass).async_get(value)
        if ent and ent.platform == DOMAIN and ent.unique_id.startswith(f"{DOMAIN}_"):
            return ent.unique_id.removeprefix(f"{DOMAIN}_")
        return value.removeprefix(f"device_tracker.{DOMAIN}_")
    return value


def resolve_member(fl: ClanRadar, user: User | None, member: str | None = None) -> str:
    if user is None:
        raise Refused("no_login", "Check-ins need a person's own login. Press Check in from your own phone.")
    mine = owned_members(fl, user)
    if member:
        if member not in fl.members:
            raise Refused("not_found", f"No Clan Radar member '{member}'.")
        if member not in mine:
            raise Refused("not_allowed", "You can only check yourself in.")
        return member
    if not mine:
        raise Refused(
            "not_linked",
            "This login isn't linked to anyone in Clan Radar. Ask an admin to pick your Home Assistant "
            "profile for your phone in Clan Radar (Phones), and to check that the profile uses your login "
            "(Home Assistant Settings → People).",
        )
    if len(mine) > 1:
        raise Refused("pick", "Pick who is checking in.")
    return mine[0]


# ---------- where ----------
def clean_place(text: Any) -> str | None:
    """Typed place text as it will be shown: one line, no control characters, at most 80 characters."""
    if text is None:
        return None
    out = " ".join(_CONTROL.sub(" ", str(text)).split())
    if len(out) > PLACE_MAX:
        raise Refused("too_long", f"Keep the place under {PLACE_MAX} characters.")
    return out or None


def zone_name_at(fl: ClanRadar, pos: dict[str, Any]) -> str | None:
    """The saved place a position is in, picked as the card picks it (_zoneIdAt in clan-radar.js):
    passive zones don't count, and the smallest place that contains the position wins."""
    from .hub import _meters  # noqa: PLC0415

    best, best_r = None, float("inf")
    for st in fl.hass.states.async_all("zone"):
        a = st.attributes
        if a.get("latitude") is None or a.get("longitude") is None or a.get("passive"):
            continue
        r = float(a.get("radius") or 100)
        if _meters(pos, {"lat": a["latitude"], "lon": a["longitude"]}) <= r and r < best_r:
            best, best_r = st, r
    if best is None:
        return None
    return tr("Home") if best.entity_id == "zone.home" else best.attributes.get("friendly_name") or best.entity_id


def is_fresh(tst: float | None, now: float) -> bool:
    return tst is not None and now - FRESH_S <= tst <= now + FUTURE_SLACK_S


# ---------- phones ----------
def _phones_by_hook(fl: ClanRadar) -> dict[str, str]:
    # The same lookup as mobile_app.util.get_notify_service: the notify service's registered targets
    # map each service name to the app's webhook id. Read directly so importing mobile_app isn't needed.
    notify = (fl.hass.data.get("mobile_app") or {}).get("notify")
    return {hook: svc for svc, hook in (getattr(notify, "registered_targets", None) or {}).items()}


def owned_phones(fl: ClanRadar, user_id: str | None, by_hook: dict[str, str] | None = None) -> list[dict[str, str]]:
    """This login's own Home Assistant apps that can get notifications, as Home Assistant itself maps them.

    Uses the notify service Home Assistant registered for each app (by its webhook), so two phones with
    the same name can't be mixed up: the one that didn't get the service name simply isn't listed.
    """
    if not user_id:
        return []
    if by_hook is None:
        by_hook = _phones_by_hook(fl)
    out: list[dict[str, str]] = []
    for entry in fl.companion_entries(user_id):
        svc = by_hook.get(entry.data.get("webhook_id"))
        if svc and fl.hass.services.has_service("notify", svc) and all(o["svc"] != svc for o in out):
            out.append({"svc": svc, "name": entry.data.get("device_name") or entry.title or svc})
    return out


def family_phones(fl: ClanRadar, me: str) -> list[dict[str, str]]:
    """Everyone else's Home Assistant apps that can get notifications, with whose they are. For admins only: they pick
    who else an alert goes to. Only logins that belong to a person, so a wall tablet's isn't mixed in."""
    by_hook = _phones_by_hook(fl)
    out: list[dict[str, str]] = []
    for st in fl.hass.states.async_all("person"):
        uid = st.attributes.get("user_id")
        if not uid or uid == me:
            continue
        for phone in owned_phones(fl, uid, by_hook):
            if all(o["svc"] != phone["svc"] for o in out):
                out.append({**phone, "user": uid, "who": st.name})
    return sorted(out, key=lambda p: (p["who"].lower(), p["name"].lower()))


# ---------- checking in ----------
async def async_check_in(
    fl: ClanRadar,
    user: User | None,
    member: str | None = None,
    place: Any = None,
) -> dict[str, Any]:
    """Record a check-in and send it to everyone who asked for them.

    The place is what they typed (empty: no place, just "checked in"). With no place given at all (the action),
    it's the saved place at their last location, however old: where the map has them. No coordinates are kept:
    only whether that location was over 15 minutes old.
    """
    mid = resolve_member(fl, user, member)
    assert user is not None
    m = fl.members[mid]
    text = clean_place(place)
    pos = fl.last.get(mid)
    if not pos or pos.get("lat") is None or pos.get("lon") is None:
        raise Refused("no_location", f"There's no location for {m['name']} yet.")
    now = time.time()
    fresh = is_fresh(pos.get("tst"), now)
    if place is None:
        text = zone_name_at(fl, pos)
    row = {
        "tst": int(now),
        "pos_tst": pos.get("tst"),
        "stale": not fresh,
        "place": text,
        "by_user": user.id,
    }
    # Under the same lock as their location points, so a removal running now either waits for this and deletes it
    # with the rest, or has already started and nothing is written for someone who's gone (hub._add_point). Who may
    # check in is decided once, above: an admin linking the person to someone else in the same moment isn't handled.
    async with fl._point_locks.setdefault(mid, asyncio.Lock()):
        if fl.members.get(mid) is not m or mid in fl._removing:
            raise Refused("not_found", f"{m['name']} was just removed.")
        job = fl.hass.async_add_executor_job(fl.db.add_checkin, mid, row)
        cancelled: asyncio.CancelledError | None = None
        try:
            row["id"] = await asyncio.shield(job)
        except asyncio.CancelledError as err:
            # The page closed meanwhile. The write can't be stopped: hold the lock until it's done, or a removal
            # could leave it behind (as hub.async_import_owntracks does). It's saved, so it's told and sent as usual.
            row["id"] = await job
            cancelled = err
        if mid in fl._removing:  # a removal began while it was written: it's about to be deleted, so not sent
            if cancelled:
                raise cancelled
            raise Refused("not_found", f"{m['name']} was just removed.")
        fl.checkin_last[mid] = row["id"]
    fl.hass.bus.async_fire(EVENT, {"id": row["id"], "member": mid, "name": m["name"], "place": text})
    fl.entry.async_create_background_task(
        fl.hass, _async_deliver(fl, mid, row, user.id), f"clan_radar check-in {row['id']}"
    )
    if cancelled:
        raise cancelled
    return {"id": row["id"], "tst": row["tst"], "place": text, "stale": row["stale"]}


def display_name(fl: ClanRadar, mid: str) -> str:
    """The name a check-in is sent under: their Home Assistant person's name ("Jo"), else the Clan Radar
    member's name (which may be short, like "JC")."""
    st = _person_of(fl, mid)
    return (st.attributes.get("friendly_name") if st else None) or fl.members[mid]["name"]


def message(name: str, place: str | None) -> str:
    who = name.split(" ")[0]
    return tr("{who} checked in at {place}", who=who, place=place) if place else tr("{who} checked in", who=who)


async def _async_deliver(fl: ClanRadar, mid: str, row: dict[str, Any], sender: str) -> None:
    hass = fl.hass
    m = fl.members.get(mid)
    if not m:
        return
    text = message(display_name(fl, mid), row.get("place"))
    by_hook = _phones_by_hook(fl)
    calls = []
    for uid, sub in list(fl.data.get("checkin_subs", {}).items()):
        if uid == sender:
            continue
        user = await async_active_user(hass, uid)
        if user is None or not access.can_see(fl, user, mid):
            continue
        owned = {p["svc"] for p in owned_phones(fl, uid, by_hook)}
        url = f"{sub.get('page') or '/'}?member={mid}"
        payload = {
            "title": "Clan Radar",
            "message": text,
            "data": {"tag": f"cr_checkin_{row['id']}", "channel": "Clan Radar check-ins",
                     "clickAction": url, "url": url},
        }
        calls += [(svc, payload) for svc in sub.get("phones", []) if svc in owned]
    # The calls are only made here, all at once, so none is left unstarted if this stops early.
    results = await asyncio.gather(
        *(hass.services.async_call("notify", svc, p, blocking=True) for svc, p in calls), return_exceptions=True
    )
    for (svc, _c), res in zip(calls, results, strict=True):
        if isinstance(res, BaseException):
            _LOGGER.warning("Couldn't send check-in %s to notify.%s: %s", row["id"], svc, res)


# ---------- getting check-ins ----------
async def async_set_subscription(
    fl: ClanRadar, user: User, phones: list[str], page: str
) -> dict[str, Any] | None:
    """Turn "Get check-ins" on (with these phones) or off (no phones)."""
    # One change per login at a time, so two browsers saving at once can't undo each other's rollback.
    lock = fl.__dict__.setdefault("_checkin_sub_locks", {}).setdefault(user.id, asyncio.Lock())
    async with lock:
        return await _async_set_subscription(fl, user, phones, page)


async def _async_set_subscription(
    fl: ClanRadar, user: User, phones: list[str], page: str
) -> dict[str, Any] | None:
    from .hub import valid_card_page  # noqa: PLC0415

    subs = fl.data.setdefault("checkin_subs", {})
    new: dict[str, Any] | None = None
    if phones:
        mine = {p["svc"] for p in owned_phones(fl, user.id)}
        if any(p not in mine for p in phones):
            raise Refused("not_your_phone", "Pick one of your own phones.")
        if not valid_card_page(page):
            raise Refused("bad_page", "That isn't a dashboard on this Home Assistant.")
        new = {"phones": sorted(set(phones)), "page": page}
    before = subs.get(user.id)
    if new is None:
        subs.pop(user.id, None)
    else:
        subs[user.id] = new
    try:
        await fl.async_save()
    except Exception:
        # Not saved: put it back, so check-ins don't keep going to (or stop going to) this phone anyway.
        # Only if it's still this change (one save per login at a time, by the lock above; this is a backstop).
        if subs.get(user.id) == new:
            if before is None:
                subs.pop(user.id, None)
            else:
                subs[user.id] = before
        raise
    return new
