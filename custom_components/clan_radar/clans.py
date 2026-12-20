"""Clans: groups of people who see each other on the map, also with people from another home.

Inside one home, a clan is a group of the family's people, picked from the map's clan switcher. Admin permissions
still decide what each login sees there.

A person in another home (another Home Assistant) joins with a link that someone in the clan sends them. Each pair of
homes then has a "link": one webhook on each side and a key only those two know. Every few seconds each side sends the
other the people it shares (with the clan's name), what's new in their location history and how they are right now, as
one sealed message (clan_wire.py). Nothing goes through anyone else's server. A home that hears of someone through one
link passes them on to its other links in the same clan, so everyone in a clan sees everyone.

Who can do what:
- Anyone can start a clan. They join it themselves; an admin can add anyone in the home.
- Anyone else joins a clan themselves, and leaves it themselves. An admin can add and remove anyone.
- A kid shares with another home only after an admin says OK ("ok" on their place in the clan).
- People from another home are seen only by logins whose own person is in that clan, never by the rest of the
  home, and never as Home Assistant entities (every login can read those).
- Leaving, removing someone or ending a link deletes what the other side had of them.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import aiohttp
from aiohttp import web

from homeassistant.auth.models import User
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from . import access, checkin, clan_wire
from .const import DOMAIN
from .db import FIELDS as DB_FIELDS
from .driving import KMH_TO_MPH

if TYPE_CHECKING:
    from .hub import ClanRadar

_LOGGER = logging.getLogger(__name__)

INVITE_HOURS = 24
MAX_CLANS = 20            # per home
MAX_LINKS = 20            # other homes per clan
MAX_REMOTE = 50           # people from other homes per link
POINTS_PER_SEND = 800     # keeps one message well under clan_wire.MAX_BYTES
HEARTBEAT_S = 300         # tell the other side we're here even when nobody moved
BACKOFF_MAX_S = 900
FAILING_AFTER_S = 1800
TICK_S = 5
ACK = "clan_radar"  # in our own replies, so an empty answer from Home Assistant isn't taken for one
INVITE_PAGE = ("This is an invite to a clan in Clan Radar. To join, open Clan Radar in your own Home Assistant, tap ⋮ → Clans → "
               "Join with a link, and paste this whole link there.")
INVITE_GONE = "This clan invite was already used or has run out. Ask for a new one."    # the card says a link isn't getting through after this long


class Refused(Exception):
    """Something a login may not do, or a link that didn't work. The code goes to the card, which says it in words."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def remote_id(lid: str, rid: str) -> str:
    """Our own id for someone from another home: different for every link, so another home can't take over an id."""
    return "clan_" + hashlib.sha256(f"{lid}:{rid}".encode()).hexdigest()[:12]


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


class Clans:
    def __init__(self, fl: ClanRadar) -> None:
        self.fl = fl
        self.hass: HomeAssistant = fl.hass
        self._busy: set[str] = set()       # links being sent to right now
        self._unsub = None
        self._locks: dict[str, asyncio.Lock] = {}

    # ---------- stored data ----------
    @property
    def clans(self) -> dict[str, dict[str, Any]]:
        return self.fl.data.setdefault("clans", {})

    @property
    def people(self) -> dict[str, dict[str, Any]]:
        """People from other homes, by our own id for them (remote_id)."""
        return self.fl.data.setdefault("clan_people", {})

    def _rid_of(self, mid: str) -> str:
        """The id other homes know one of our people by. Not their member id: that's made from their name."""
        rids = self.fl.data.setdefault("clan_rids", {})
        if mid not in rids:
            rids[mid] = clan_wire.new_rid()
        return rids[mid]

    def _links(self):
        for cid, c in self.clans.items():
            for lid, link in c.get("links", {}).items():
                yield cid, c, lid, link

    def is_remote(self, mid: str) -> bool:
        return mid in self.people

    # ---------- start and stop ----------
    async def async_load(self) -> None:
        now = time.time()
        for cid, c in self.clans.items():
            c.setdefault("people", {})
            c.setdefault("links", {})
            for hook, inv in list(c.setdefault("invites", {}).items()):
                if inv.get("expires", 0) > now:
                    self._register_invite(hook)
                else:
                    c["invites"].pop(hook)
            for mid in [m for m in c["people"] if m not in self.fl.members]:
                c["people"].pop(mid)  # removed while Clan Radar wasn't running
        for _cid, _c, lid, link in self._links():
            self._register_link(lid, link)
            # Say hello right away after a restart: the other home hears we're back and sends what it held back.
            link["next"], link["fail"] = 0, 0
            link.pop("roster", None)
        for pid, p in list(self.people.items()):
            c = self.clans.get(p.get("clan"))
            if not c or p.get("link") not in c["links"]:
                self.people.pop(pid)
        # Every few seconds, not a loop that never ends: Home Assistant (and its tests) can wait for every task to finish.
        self._unsub = async_track_time_interval(self.hass, self._tick, timedelta(seconds=TICK_S))

    async def async_unload(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        for c in self.clans.values():
            for hook in c.get("invites", {}):
                webhook.async_unregister(self.hass, hook)
            for link in c.get("links", {}).values():
                webhook.async_unregister(self.hass, link["hook"])

    def hooks(self) -> set[str]:
        """Our webhooks, for the clanradar.net relay to pass on (trailvyu_relay.hooks)."""
        out = set()
        for c in self.clans.values():
            out |= set(c.get("invites", {}))
            out |= {link["hook"] for link in c.get("links", {}).values()}
        return out

    def hook_kind(self, hook: str) -> str | None:
        for c in self.clans.values():
            if hook in c.get("invites", {}):
                return "invite"
            if any(link["hook"] == hook for link in c.get("links", {}).values()):
                return "link"
        return None

    async def handle(self, hook: str, request: Any) -> web.Response | None:
        """A clan webhook that came through the clanradar.net relay."""
        kind = self.hook_kind(hook)
        if kind == "invite":
            return await self._handle_invite(self.hass, hook, request)
        if kind == "link":
            return await self._handle_link(self.hass, hook, request)
        return None

    @callback
    def _register_link(self, lid: str, link: dict[str, Any]) -> None:
        webhook.async_register(self.hass, DOMAIN, "Clan Radar: clan link", link["hook"], self._handle_link,
                               local_only=False, allowed_methods=("POST",))

    @callback
    def _register_invite(self, hook: str) -> None:
        webhook.async_register(self.hass, DOMAIN, "Clan Radar: clan invite", hook, self._handle_invite,
                               local_only=False, allowed_methods=("GET", "HEAD", "POST"))

    async def _drop_hook(self, hook: str) -> None:
        webhook.async_unregister(self.hass, hook)
        await self.fl._delete_cloudhook(hook)  # noqa: SLF001 - the hub owns Nabu Casa's cloudhooks

    @callback
    def _save_later(self) -> None:
        self.fl._store.async_delay_save(lambda: self.fl.data, 30)  # noqa: SLF001

    def kick(self) -> None:
        """Something changed: send now instead of on the next round."""
        if self._unsub:
            self.hass.async_create_task(self._tick())

    # ---------- who's who ----------
    def _own(self, user: User | None) -> list[str]:
        return checkin.owned_members(self.fl, user)

    def _in(self, user: User | None, c: dict[str, Any], shared_only: bool = True) -> bool:
        """This login's own person is in the clan (and, with shared_only, not still waiting for a parent's OK)."""
        return any(mid in c["people"] and (c["people"][mid].get("ok") or not shared_only) for mid in self._own(user))

    def _shared(self, c: dict[str, Any]) -> list[str]:
        """Our people the clan's other homes may see: kids only once an admin said OK."""
        return [mid for mid, e in c["people"].items() if mid in self.fl.members and e.get("ok")]

    def can_view(self, user: User | None, pid: str) -> bool:
        """Someone from another home, seen by a login whose own person is in that clan."""
        p = self.people.get(pid)
        c = p and self.clans.get(p["clan"])
        return bool(c) and self._in(user, c)

    def can_history(self, user: User | None, pid: str) -> bool:
        """Their trips, for the same logins, as far as an admin lets that login see other people's trips. A parent who
        turned a kid's history down to "own" or "none" doesn't get it back through a clan."""
        return self.can_view(user, pid) and access.perms_for(self.fl, user)["history"] == "all"

    # ---------- what the card gets ----------
    def card_info(self, user: User | None) -> dict[str, Any]:
        admin = bool(user and user.is_admin)
        own = set(self._own(user))
        now = time.time()
        out = []
        for cid, c in self.clans.items():
            mine = self._in(user, c, shared_only=False)
            if not (mine or admin):
                continue
            seen = self._in(user, c)
            links = c["links"]
            out.append({
                "id": cid, "name": c["name"], "mine": mine, "seen": seen,
                "can_delete": admin or c.get("by") == (user.id if user else None),
                "can_invite": self._can_invite(user, c),
                "people": [{
                    "id": mid, "name": self.fl.members[mid]["name"], "ok": bool(e.get("ok")), "own": mid in own,
                    "kid": self.fl.is_kid(mid),
                } for mid, e in c["people"].items() if mid in self.fl.members],
                # Names of people from other homes, for whoever may manage the clan; where they are only for its members.
                "remote": [{"id": pid, "name": p["name"], "kid": p.get("kid", False), "link": p["link"]}
                           for pid, p in self.people.items() if p["clan"] == cid],
                "links": [{
                    "id": lid, "can_remove": self._can_unlink(user, c, lid),
                    "ok": bool(link.get("ok_at")) and now - link.get("ok_at", 0) < FAILING_AFTER_S,
                    "since": int(link.get("at", 0)), "last_ok": int(link["ok_at"]) if link.get("ok_at") else None,
                } for lid, link in links.items()],
                "invites": [{"link": inv["link"], "expires": int(inv["expires"])}
                            for inv in c.get("invites", {}).values() if inv["expires"] > now and (admin or mine)],
            })
        out.sort(key=lambda x: x["name"].lower())
        return {
            "clans": out,
            # Who this login may put in a clan: anyone for an admin, otherwise their own person.
            "clan_pick": [{"id": mid, "name": m["name"]} for mid, m in self.fl.members.items() if admin or mid in own],
            "clan_states": [self._state(pid, p) for pid, p in self.people.items() if self.can_view(user, pid)],
        }

    def _state(self, pid: str, p: dict[str, Any]) -> dict[str, Any]:
        """Someone from another home as the card sees a Clan Radar tracker. Never a real entity: those every login can read."""
        snap, last = p.get("snap") or {}, p.get("last") or {}
        pin = snap.get("pin") or ({"lat": last["lat"], "lon": last["lon"], "acc": last.get("acc")} if last else None)
        a: dict[str, Any] = {
            "friendly_name": p["name"], "source_type": "gps", "member_id": pid, "fl_clan": p["clan"], "fl_remote": True,
            "status": snap.get("status") or "waiting_for_phone", "motion": snap.get("motion"),
        }
        if pin:
            a.update(latitude=pin["lat"], longitude=pin["lon"], gps_accuracy=pin.get("acc") or 0)
        if last:
            a["last_seen"] = _iso(last["tst"])
            if last.get("batt") is not None:
                a["battery_level"] = last["batt"]
            if last.get("vel") is not None:
                a["speed_mph"] = round(max(0.0, last["vel"]) * KMH_TO_MPH, 1)
                a["speed"] = round(max(0.0, last["vel"]) / 3.6, 2)
            if last.get("cog") is not None:
                a["heading"] = last["cog"]
        for key in ("quiet", "charging", "drive_home_miles", "drive_home_minutes"):
            if snap.get(key) is not None:
                a[key] = snap[key]
        if snap.get("since"):
            a["since"] = _iso(snap["since"])
        changed = _iso(p.get("changed") or (last or {}).get("tst") or p.get("at"))
        return {
            "entity_id": f"device_tracker.{DOMAIN}_{pid}", "state": (snap.get("place") or "not_home") if pin else "unknown",
            "attributes": a, "last_changed": changed, "last_updated": _iso((last or {}).get("tst") or p.get("at")),
        }

    # ---------- changes from the card ----------
    async def async_create(self, user: User, name: str, mid: str | None = None, nobody: bool = False) -> str:
        """A new clan. Whoever makes it is in it, unless an admin picked someone else or, on purpose, nobody yet."""
        name = clan_wire.clean_name(name)
        if not name:
            raise Refused("name")
        if len(self.clans) >= MAX_CLANS:
            raise Refused("too_many")
        if nobody and not user.is_admin:
            raise Refused("not_allowed")
        if mid is None and not nobody:
            own = self._own(user)
            mid = own[0] if own else None
        cid = secrets.token_hex(8)
        self.clans[cid] = {"name": name, "by": user.id, "at": int(time.time()), "people": {}, "links": {}, "invites": {}}
        if mid is not None:
            self._check_pick(user, mid)
            self.clans[cid]["people"][mid] = self._entry(user, mid)
        await self.fl.async_save()
        return cid

    def _get(self, cid: str) -> dict[str, Any]:
        if cid not in self.clans:
            raise Refused("not_found")
        return self.clans[cid]

    def _check_pick(self, user: User, mid: str) -> None:
        if mid not in self.fl.members:
            raise Refused("not_found")
        if not user.is_admin and mid not in self._own(user):
            raise Refused("not_allowed")

    def _entry(self, user: User, mid: str) -> dict[str, Any]:
        # A kid added by an admin is already OK'd; one who joined by themselves waits for a parent.
        return {"ok": bool(user.is_admin or not self.fl.is_kid(mid)), "by": user.id, "at": int(time.time())}

    def _manage(self, user: User, c: dict[str, Any]) -> None:
        if not (user.is_admin or self._in(user, c, shared_only=False)):
            raise Refused("not_allowed")

    async def async_rename(self, user: User, cid: str, name: str) -> None:
        c = self._get(cid)
        self._manage(user, c)
        if not (name := clan_wire.clean_name(name)):
            raise Refused("name")
        c["name"] = name
        c["named_at"] = time.time()
        await self.fl.async_save()
        self.kick()

    async def async_add(self, user: User, cid: str, mid: str) -> None:
        c = self._get(cid)
        self._check_pick(user, mid)
        if not user.is_admin and not c["people"] and c.get("by") != user.id:
            raise Refused("not_allowed")  # an empty clan someone else started: only they or an admin fill it
        if mid not in c["people"]:
            c["people"][mid] = self._entry(user, mid)
        elif user.is_admin:
            c["people"][mid]["ok"] = True
        await self.fl.async_save()
        self.kick()

    async def async_approve(self, user: User, cid: str, mid: str) -> None:
        if not user.is_admin:
            raise Refused("not_allowed")
        c = self._get(cid)
        if mid not in c["people"]:
            raise Refused("not_found")
        c["people"][mid]["ok"] = True
        await self.fl.async_save()
        self.kick()

    async def async_remove(self, user: User, cid: str, mid: str) -> None:
        """Take one of our people out. Other homes drop them (and their history) on the next message."""
        c = self._get(cid)
        if not (user.is_admin or mid in self._own(user)):
            raise Refused("not_allowed")
        c["people"].pop(mid, None)
        await self._leave_if_empty(cid, c)
        await self.fl.async_save()
        self.kick()

    async def _leave_if_empty(self, cid: str, c: dict[str, Any]) -> None:
        """Nobody here is in a clan with other homes any more: this home leaves it, so they stop sending."""
        if not c["people"] and c["links"]:
            for lid in list(c["links"]):
                await self.async_end_link(None, cid, lid)
            for hook in list(c.get("invites", {})):
                c["invites"].pop(hook)
                await self._drop_hook(hook)
            self.clans.pop(cid, None)

    async def async_remove_remote(self, user: User, pid: str) -> None:
        """Stop seeing someone from another home: an admin, or anyone in that clan, can end their home's link."""
        p = self.people.get(pid)
        if not p:
            raise Refused("not_found")
        await self.async_end_link(user, p["clan"], p["link"])

    async def async_end_link(self, user: User | None, cid: str, lid: str, tell: bool = True) -> None:
        c = self._get(cid)
        if user is not None and not self._can_unlink(user, c, lid):
            raise Refused("not_allowed")
        link = c["links"].pop(lid, None)
        if not link:
            return
        await self._drop_hook(link["hook"])
        await self._drop_people(lambda p: p["link"] == lid and p["clan"] == cid)
        await self.fl.async_save()
        if tell:
            self.hass.async_create_task(self._post(link, {"t": "bye"}, quiet=True))
        self.kick()  # the other links of this clan drop the people this one brought

    async def async_delete(self, user: User, cid: str) -> None:
        c = self._get(cid)
        if not (user.is_admin or c.get("by") == user.id):
            raise Refused("not_allowed")
        for lid in list(c["links"]):
            await self.async_end_link(None, cid, lid)
        for hook in list(c.get("invites", {})):
            await self._drop_hook(hook)
        self.clans.pop(cid, None)
        await self.fl.async_save()

    async def async_member_removed(self, mid: str) -> None:
        """Someone was taken out of Clan Radar: out of every clan too."""
        changed = False
        for cid, c in list(self.clans.items()):
            if c["people"].pop(mid, None) is not None:
                changed = True
                await self._leave_if_empty(cid, c)
        self.fl.data.get("clan_rids", {}).pop(mid, None)
        if changed:
            await self.fl.async_save()
            self.kick()

    async def _drop_people(self, which) -> None:
        for pid in [pid for pid, p in self.people.items() if which(p)]:
            self.people.pop(pid)
            await self.hass.async_add_executor_job(self.fl.db.delete_member, pid)

    # ---------- inviting another home ----------
    def _can_invite(self, user: User | None, c: dict[str, Any]) -> bool:
        """Another home sees everyone the clan shares, so a kid can't bring one in: an adult in the clan or an admin can."""
        if not user:
            return False
        return user.is_admin or any(mid in c["people"] and not self.fl.is_kid(mid) for mid in self._own(user))

    def _can_unlink(self, user: User | None, c: dict[str, Any], lid: str | None = None) -> bool:
        """Removing a home removes it for everyone here: an admin, whoever made the clan here, or whoever brought that home in."""
        if not user:
            return False
        by = c["links"].get(lid, {}).get("by") if lid else None
        return user.is_admin or c.get("by") == user.id or (by is not None and by == user.id)

    async def async_invite(self, user: User, cid: str) -> dict[str, Any]:
        c = self._get(cid)
        if not self._can_invite(user, c):
            raise Refused("not_allowed")
        if len(c["links"]) >= MAX_LINKS:
            raise Refused("too_many")
        hook, secret = clan_wire.new_hook_id(), clan_wire.new_secret()
        url = await self.fl.async_public_url(hook)
        expires = int(time.time() + INVITE_HOURS * 3600)
        inv = {"secret": secret, "expires": expires, "by": user.id, "link": clan_wire.invite_link(url, secret)}
        c.setdefault("invites", {})[hook] = inv
        self._register_invite(hook)
        await self.fl.async_save()
        return {"link": inv["link"], "expires": expires}

    async def async_cancel_invites(self, user: User, cid: str) -> None:
        c = self._get(cid)
        self._manage(user, c)
        for hook in list(c.get("invites", {})):
            c["invites"].pop(hook)
            await self._drop_hook(hook)
        await self.fl.async_save()

    async def _handle_invite(self, hass: HomeAssistant, hook: str, request: web.Request) -> web.Response:
        found = next(((cid, c) for cid, c in self.clans.items() if hook in c.get("invites", {})), None)
        inv = found and found[1]["invites"][hook]
        if request.method != "POST":
            # Opened in a browser: say what to do with it. The key after # never reaches us, so nothing is used up.
            from .i18n import from_accept_language  # noqa: PLC0415

            lang = from_accept_language(request.headers.get("Accept-Language"))
            return web.Response(text=self._invite_page(bool(inv and inv["expires"] > time.time()), lang),
                                content_type="text/html", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        if not inv or inv["expires"] <= time.time():
            return web.json_response({"error": "expired"}, status=410)
        cid, c = found
        try:
            body = await request.json()
            hello = clan_wire.unseal(inv["secret"], body.get("d"))
        except Exception:  # noqa: BLE001 - not from someone with the link
            return web.json_response({"error": "bad"}, status=400)
        url, key = hello.get("url"), hello.get("key")
        if hello.get("t") != "hello" or not isinstance(url, str) or not url.startswith(("https://", "http://")) or len(url) > 500 \
                or not isinstance(key, str) or len(key) != 32 or not key.isalnum():
            return web.json_response({"error": "bad"}, status=400)
        # One use: whoever opened it first is in, and the link is gone.
        c["invites"].pop(hook)
        webhook.async_unregister(self.hass, hook)
        lid, my_hook = secrets.token_hex(8), clan_wire.new_hook_id()
        link = {"hook": my_hook, "url": url, "key": key, "at": int(time.time()), "by": inv["by"], "seq_out": 0, "seq_in": 0,
                "sent": {}, "sigs": {}, "next": 0, "fail": 0}
        c["links"][lid] = link
        self._register_link(lid, link)
        my_url = await self.fl.async_public_url(my_hook)
        await self.fl.async_save()
        self.hass.async_create_task(self.fl._delete_cloudhook(hook))  # noqa: SLF001
        self.kick()
        return web.json_response({"d": clan_wire.seal(inv["secret"], {"t": "welcome", "cid": cid, "name": c["name"], "url": my_url})})

    def _invite_page(self, valid: bool, lang: str) -> str:
        from .i18n import tr  # noqa: PLC0415

        text = html.escape(tr(INVITE_PAGE if valid else INVITE_GONE, lang))
        return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                "<title>Clan Radar</title><body style='font-family:system-ui;background:#07101d;color:#e8f1ff;max-width:520px;"
                f"margin:40px auto;padding:0 18px;line-height:1.5'><h2 style='color:#22d3ee'>Clan Radar</h2><p>{text}</p></body>")

    async def async_join(self, user: User, text: str, mid: str | None) -> str:
        """Join a clan in another home with the link someone sent. Returns the clan's id here."""
        try:
            url, secret = clan_wire.parse_invite_link(text)
        except ValueError as err:
            raise Refused("not_a_clan_link") from err
        if mid is None:
            own = self._own(user)
            if not own:
                raise Refused("no_phone")
            mid = own[0]
        self._check_pick(user, mid)
        if any(inv["link"].split("#")[0] == url for c in self.clans.values() for inv in c.get("invites", {}).values()):
            raise Refused("own_link")  # a link from this home: add people here instead
        key, my_hook = clan_wire.new_secret(), clan_wire.new_hook_id()
        my_url = await self.fl.async_public_url(my_hook)
        try:
            async with async_get_clientsession(self.hass).post(
                url, json={"d": clan_wire.seal(secret, {"t": "hello", "url": my_url, "key": key})},
                timeout=aiohttp.ClientTimeout(total=25),
            ) as r:
                if r.status == 410:
                    raise Refused("link_used")
                if r.status != 200:
                    raise Refused("link_used" if r.status in (400, 404) else "unreachable")
                try:
                    body = await r.json(content_type=None)
                except ValueError:
                    body = None
                # Home Assistant answers a webhook that's gone with an empty 200: the invite was used or cancelled.
                if not isinstance(body, dict) or "d" not in body:
                    raise Refused("link_used")
                welcome = clan_wire.unseal(secret, body["d"])
        except Refused:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, AttributeError) as err:
            _LOGGER.debug("Clan link didn't work: %s", err)
            raise Refused("unreachable") from err
        cid, name, their_url = welcome.get("cid"), clan_wire.clean_name(welcome.get("name")), welcome.get("url")
        if welcome.get("t") != "welcome" or not isinstance(cid, str) or not (len(cid) == 16 and cid.isalnum()) \
                or not name or not isinstance(their_url, str) or not their_url.startswith(("https://", "http://")):
            raise Refused("unreachable")
        c = self.clans.get(cid)
        if c is None:
            if len(self.clans) >= MAX_CLANS:
                raise Refused("too_many")
            c = self.clans[cid] = {"name": name, "by": user.id, "at": int(time.time()), "people": {}, "links": {}, "invites": {}}
        if mid not in c["people"]:
            c["people"][mid] = self._entry(user, mid)
        lid = secrets.token_hex(8)
        link = {"hook": my_hook, "url": their_url, "key": key, "at": int(time.time()), "by": user.id, "seq_out": 0, "seq_in": 0,
                "sent": {}, "sigs": {}, "next": 0, "fail": 0}
        c["links"][lid] = link
        self._register_link(lid, link)
        await self.fl.async_save()
        self.kick()
        return cid

    # ---------- messages from the other home ----------
    async def _handle_link(self, hass: HomeAssistant, hook: str, request: web.Request) -> web.Response:
        found = next(((cid, c, lid, link) for cid, c, lid, link in self._links() if link["hook"] == hook), None)
        if not found:
            return web.json_response({"error": "gone"}, status=410)
        cid, c, lid, link = found
        try:
            body = await request.json()
            msg = clan_wire.unseal(link["key"], body.get("d"))
        except Exception:  # noqa: BLE001
            return web.json_response({"error": "bad"}, status=400)
        seq = msg.get("seq")
        async with self._locks.setdefault(lid, asyncio.Lock()):
            if lid not in c["links"]:
                return web.json_response({"error": "gone"}, status=410)
            if not isinstance(seq, int) or isinstance(seq, bool) or seq <= link.get("seq_in", 0):
                return web.json_response({"ok": True, "l": ACK})  # an old or repeated message: already have it
            link["seq_in"] = seq
            link["heard_at"] = time.time()
            if link.get("fail"):
                # They're back after we couldn't reach them: send what's waiting now, not after the next wait.
                link["fail"], link["next"] = 0, 0
                self.kick()
            if msg.get("t") == "bye":
                await self.async_end_link(None, cid, lid, tell=False)
                return web.json_response({"ok": True, "l": ACK})
            if msg.get("t") == "sync":
                await self._take_sync(cid, c, lid, msg)
        return web.json_response({"ok": True, "l": ACK})

    async def _take_sync(self, cid: str, c: dict[str, Any], lid: str, msg: dict[str, Any]) -> None:
        name, named_at = clan_wire.clean_name(msg.get("name")), msg.get("named_at")
        if name and name != c["name"] and isinstance(named_at, (int, float)) and named_at > c.get("named_at", 0):
            c["name"], c["named_at"] = name, named_at
        listed = msg.get("people")
        if not isinstance(listed, list):
            return
        now = time.time()
        seen: set[str] = set()
        mine = set(self.fl.data.get("clan_rids", {}).values())   # never take back our own people passed around
        for raw in listed[:MAX_REMOTE]:
            person = clan_wire.clean_person(raw)
            if not person or person["rid"] in mine or person["rid"] in self.people:
                continue  # our own, or someone we already have through this home under our id for them
            pid = remote_id(lid, person["rid"])
            other = self.people.get(pid)
            if other and (other["link"] != lid or other["clan"] != cid):
                continue
            seen.add(pid)
            p = self.people.setdefault(pid, {"clan": cid, "link": lid, "rid": person["rid"], "at": int(now)})
            p["name"], p["kid"] = person["name"], person["kid"]
            if "snap" in raw:
                snap = clan_wire.clean_snap(raw["snap"])
                if snap.get("place") != (p.get("snap") or {}).get("place"):
                    p["changed"] = now
                p["snap"] = snap
            pts = [q for q in (clan_wire.clean_point(x, now) for x in (raw.get("points") or [])[:POINTS_PER_SEND]) if q]
            if pts:
                # Their newest reading first, then the history: the map can ask in between, and must never see them
                # without a battery or a last-seen time.
                newest = max(pts, key=lambda q: q["tst"])
                if newest["tst"] >= (p.get("last") or {}).get("tst", 0):
                    p["last"] = newest
                await self.hass.async_add_executor_job(self.fl.db.add_many, pid, [{**q, "received": int(now)} for q in pts])
        # Whoever the other home didn't list any more is out of the clan: their history goes too.
        gone = [pid for pid, p in self.people.items() if p["link"] == lid and p["clan"] == cid and pid not in seen]
        await self._drop_people(lambda p: p_id(p) in gone)
        if gone:
            await self.fl.async_save()
        else:
            self._save_later()  # where people are changes every few seconds: no need to write the file each time

    # ---------- sending ----------
    async def _tick(self, _now: Any = None) -> None:
        now = time.time()
        for cid, c, lid, link in list(self._links()):
            if lid in self._busy or link.get("next", 0) > now:
                continue
            self._busy.add(lid)
            self.hass.async_create_task(self._send_one(cid, c, lid, link), eager_start=False)

    def _outgoing(self, c: dict[str, Any], lid: str) -> list[tuple[str, str, dict[str, Any]]]:
        """(who, rid, snap) for everyone this link should see: our shared people, and people from the clan's other homes."""
        out = [(mid, self._rid_of(mid), self._snap(mid)) for mid in self._shared(c)]
        for pid, p in self.people.items():
            if p["clan"] is not None and c is self.clans.get(p["clan"]) and p["link"] != lid:
                out.append((pid, pid, p.get("snap") or {}))
        return out

    def _snap(self, mid: str) -> dict[str, Any]:
        fl = self.fl
        info = fl.member_info(mid)
        st = self.hass.states.get(access.tracker_id(fl, mid))
        place = st.state if st and st.state not in ("unknown", "unavailable") else "not_home"
        dh = fl.drive.get(mid) or {}
        return {
            "status": info.get("status"), "motion": info.get("motion"), "quiet": info.get("quiet"), "since": info.get("since"),
            "place": place, "charging": fl.battery(mid)[1] if mid in fl.last else None,
            "drive_home_miles": dh.get("miles"), "drive_home_minutes": dh.get("minutes"), "pin": fl.pin(mid),
        }

    async def _send_one(self, cid: str, c: dict[str, Any], lid: str, link: dict[str, Any]) -> None:
        try:
            now = time.time()
            people, sent_to, sigs_to = [], {}, {}
            budget = POINTS_PER_SEND
            changed = False
            for who, rid, snap in self._outgoing(c, lid):
                since = link["sent"].get(who)
                if since is None:
                    # Someone new to this link: where they are now (with their battery), then everything from here on.
                    # Their history from before stays home.
                    newest = (self.fl.last.get(who) if who in self.fl.members else (self.people.get(who) or {}).get("last")) or {}
                    since = min(link["at"], newest.get("tst", link["at"]) - 1)
                pts = []
                if budget > 0:
                    rows = await self.hass.async_add_executor_job(self.fl.db.track, who, int(since) + 1, int(now) + 60, budget)
                    pts = [dict(zip(DB_FIELDS, r)) for r in rows]
                    budget -= len(pts)
                sig = repr(sorted(snap.items())) if isinstance(snap, dict) else ""
                entry: dict[str, Any] = {"rid": rid, "name": self._name(who), "kid": self._kid(who)}
                if sig != link["sigs"].get(who):
                    entry["snap"] = snap
                    changed = True
                if pts:
                    entry["points"] = [{k: q[k] for k in clan_wire.POINT_FIELDS} for q in pts]
                    sent_to[who] = pts[-1]["tst"]
                    changed = True
                people.append(entry)
                sigs_to[who] = sig
            roster = repr(sorted((e["rid"], e["name"], e["kid"]) for e in people)) + c["name"]
            if not changed and roster == link.get("roster") and now - link.get("ok_at", 0) < HEARTBEAT_S:
                return
            # The other side drops anyone not listed, so everyone is listed each time; snaps only when they changed.
            ok = await self._post(link, {"t": "sync", "name": c["name"], "named_at": c.get("named_at", c.get("at", 0)), "people": people})
            if lid not in c["links"]:
                return
            if ok:
                # Only someone whose points went out counts as sent. Otherwise their newest point, still being saved when
                # this went, would be skipped for good.
                now_in = {who for who, _r, _s in self._outgoing(c, lid)}
                link["sent"] = {who: sent_to.get(who, link["sent"].get(who)) for who in now_in if who in sent_to or who in link["sent"]}
                link["sigs"] = sigs_to
                link["roster"] = roster
                link["fail"], link["next"], link["ok_at"] = 0, 0, now
                if budget <= 0:
                    self.kick()  # more history waiting
            else:
                link["fail"] = link.get("fail", 0) + 1
                link["next"] = now + min(BACKOFF_MAX_S, 10 * 2 ** min(link["fail"], 7))
            self._save_later()
        except Exception:  # noqa: BLE001 - one home's trouble never stops the others
            _LOGGER.exception("Clan link %s: sending failed", lid)
            link["next"] = time.time() + 60
        finally:
            self._busy.discard(lid)

    def _name(self, who: str) -> str:
        return self.fl.members[who]["name"] if who in self.fl.members else self.people[who]["name"]

    def _kid(self, who: str) -> bool:
        return self.fl.is_kid(who) if who in self.fl.members else bool(self.people[who].get("kid"))

    async def _post(self, link: dict[str, Any], msg: dict[str, Any], quiet: bool = False) -> bool:
        link["seq_out"] = link.get("seq_out", 0) + 1
        try:
            body = {"d": clan_wire.seal(link["key"], {**msg, "seq": link["seq_out"]})}
            async with async_get_clientsession(self.hass).post(link["url"], json=body, timeout=aiohttp.ClientTimeout(total=30)) as r:
                if r.status == 410 and msg.get("t") != "bye":
                    # The other home ended it (or deleted the clan): end it here too.
                    for cid, c, lid, other in list(self._links()):
                        if other is link:
                            await self.async_end_link(None, cid, lid, tell=False)
                    return False
                if r.status != 200:
                    return False
                # Only our own answer counts. A Home Assistant still starting (or one that no longer has this link)
                # answers every webhook with an empty 200, and what was sent would be lost without anyone knowing.
                try:
                    body = await r.json(content_type=None)
                except ValueError:
                    return False
                return isinstance(body, dict) and body.get("ok") is True and body.get("l") == ACK
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            if not quiet:
                _LOGGER.debug("Clan link not reached: %s", err)
            return False


def p_id(p: dict[str, Any]) -> str:
    return remote_id(p["link"], p["rid"])
