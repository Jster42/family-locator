"""Core logic: members, setup links, OwnTracks webhooks, live status."""

from __future__ import annotations

import asyncio
import base64
import html
import json
import logging
import math
import re
import secrets
import time
import zlib
from collections import deque
from datetime import timedelta
from typing import Any
from urllib.parse import quote

import aiohttp
from aiohttp import web

from homeassistant.components import webhook
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfLength
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util, slugify

from . import access, driving, import_otr, movement, valhalla
from .access import async_grandfather
from .const import (
    APP_MOVED_M,
    APP_PING,
    APP_PING_HOME,
    APP_QUIET,
    BACKFILL_SECONDS,
    CONF_CRASH_CHECK,
    CONF_GEOCODER_URL,
    CONF_PRIVATE_MODE,
    CONF_PUBLIC_URL,
    CONF_GEOCODER_BACKEND,
    CONF_RECORDER_URL,
    CONF_VALHALLA_URLS,
    CONF_ZONE_SYNC_UNENCRYPTED,
    CONF_MOVE_SPEED_MPH,
    CONF_RETENTION_DAYS,
    CONF_SPEEDING_MPH,
    DB_DIR,
    DB_FILE,
    DEFAULT_CRASH_CHECK,
    DEFAULT_MOVE_SPEED_MPH,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_SPEEDING_MPH,
    DOMAIN,
    DOWN_CONFIRM_SECONDS,
    DOWN_PROBE_SECONDS,
    DRIVING_MPH,
    EVENT_DRIVING,
    HOME_ZONE,
    STATS_EVERY_SECONDS,
    TRAVEL_MAX_HOURS,
    INVITE_HOURS,
    MODE_MOVE,
    MODE_SIGNIFICANT,
    SIGNAL_MEMBER_ADDED,
    SIGNAL_MEMBER_UPDATED,
    STALE_MINUTES,
    STAY_DAYS,
    STATUS_LIVE,
    STATUS_LOCATION_OFF,
    STATUS_NO_SIGNAL,
    STATUS_ONLINE,
    STATUS_PHONE_DEAD,
    STATUS_STATIONARY,
    STATUS_WAITING,
    SILENT_SECONDS,
    SOURCE_FINDMY,
    SOURCE_OWNTRACKS,
    ANSWER_SECONDS,
    RECHECK_SECONDS,
    STOP_MINUTES,
    STORAGE_KEY,
    STORAGE_VERSION,
    WATCH_DEFAULT_MINUTES,
)
from .crypto import decrypt_payload, encrypt_payload, new_key
from .db import PointDB
from .clans import Clans
from .findmy_service import FindMyService
from .geocoder import clean_geocoder_backend, status_url
from .i18n import from_accept_language, tr
from .page import render_page
from .addresses import AddressBook
from .spots import GOOD_ACC_M, LOOKBACK_S, STILL_MPH, parked_spot
from .stay import StayTracker, Zone, replay
from .zone_sync import ZoneSync, android_zone_plan, zone_plan

_LOGGER = logging.getLogger(__name__)

KMH_TO_MPH = 0.621371

SIGNIFICANT_CFG = {
    "monitoring": MODE_SIGNIFICANT,
    "locatorInterval": 120,       # Android: fix every 2 min (balanced power)
    "locatorDisplacement": 50,
}
# iPhone only gives OwnTracks a "move" fix every few minutes while you drive, because
# iOS wakes the app only on a significant change. A region named "+follow" is moved by
# OwnTracks to wherever the phone is, so leaving it keeps waking the app: on a real
# drive this took the gap between points from 4-6 minutes to about 35 seconds. The radius
# matters: with none (or a tiny one) it never fires. ~100 m is the smallest iOS honours reliably.
FOLLOW_REGION = "+follow"
FOLLOW_RADIUS_M = 100

MOVE_CFG = {
    "monitoring": MODE_MOVE,
    "moveModeLocatorInterval": 2,   # Android: GPS fix every 2 s (fine enough to tell a crash from braking)
    # iPhone: a fix every 2 s too. The iPhone app sends one point per request and looks at its queue only about
    # once a second, so anything near a point a second piles up and the map falls minutes behind (#123).
    "locatorInterval": 2,
    # iPhone: it also sends after this many metres. Keep it above what a car covers in locatorInterval,
    # or the extra points bring the queue back. Android doesn't use it in move mode.
    "locatorDisplacement": 100,
}
# iPhone, live, and more than BACKFILL_SECONDS behind: record a lot less until it has caught up. It still sends one
# point a second, so the pile shrinks quickly; MOVE_CFG comes back by itself when it's nearly live again.
CATCH_UP_CFG = {**MOVE_CFG, "locatorInterval": 15, "locatorDisplacement": 500}
CFG_AGAIN_SECONDS = 600  # a phone that clearly didn't take its settings gets them again, at most this often


MAP_PIECE_MAX = 24 * 1024 * 1024
HELD_MAX = 50  # sure readings of the current stay kept for the parked pin
RECENT_MAX = 700  # over 20 minutes of live-mode points: enough to tell a traffic jam from a walk


class ClanRadar:
    """The running Clan Radar service."""

    # Every member-keyed cache must be cleared before an id can be reused.
    PER_MEMBER = (
        "last", "_recent", "_pending", "_behind", "_cfg_at", "watch_until", "_rechecked",
        "_unreachable", "drive", "_driving_q",
        "_ot_seen", "held", "_app_active", "_app_pinged", "_ev_last", "week_stats", "_stats_at", "_stats_dirty",
        "_stays", "_stays_dirty", "_zone_sync", "checkin_last", "_held_spots",
    )

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.db = PointDB(hass.config.path(DB_DIR, DB_FILE))
        self.addresses = AddressBook(hass.config.path(DB_DIR, "addresses.db"), self._fetch_map)  # house numbers, kept at home
        self._store: Store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.data: dict[str, Any] = {"members": {}, "invites": {}, "access": {}, "hidden": [], "checkin_subs": {}}
        self.checkin_last: dict[str, int] = {}  # newest check-in id per member (see checkin.py)
        self.last: dict[str, dict[str, Any]] = {}
        self._recent: dict[str, deque] = {}
        self._held_spots: dict[str, list[dict[str, Any]]] = {}   # sure readings of the current stay (spot)
        self._pending: dict[str, list[dict[str, Any]]] = {}
        self._behind: dict[str, tuple[bool, bool, int]] = {}  # sending late points? recorded in live mode? newest point
        self._cfg_at: dict[str, float] = {}
        self.watch_until: dict[str, float] = {}
        self._zone_sync: dict[str, ZoneSync] = {}  # HA zones -> OwnTracks regions
        self._rechecked: dict[str, float] = {}   # when we last woke the phone's Home Assistant app
        self._unreachable: dict[str, float] = {}  # phone didn't answer a check since this time
        self.drive: dict[str, dict[str, Any]] = {}  # drive home by road, per member
        self._driving_q: set[str] = set()
        self._down: dict[str, float] = {}  # "roads" / "geocoder": the family's own server is down (since when)
        self._failing: dict[str, float] = {}  # a request to it failed at this time; its /status is being checked
        self._told: set[str] = set()  # ...and admins' phones were told about it
        self._tell_try: dict[str, float] = {}  # last try at telling them
        self._point_locks: dict[str, asyncio.Lock] = {}
        self._removing: set[str] = set()  # members whose removal is still running (their ids aren't free yet)
        self._started = time.time()  # app readings restored at startup aren't real check-ins
        self.safety = None
        self.findmy: FindMyService | None = None
        self.clans: Clans | None = None  # clans.py
        self._src_unsub = None
        self._sources: dict[str, str] = {}  # tracker entity -> member, for people not located by OwnTracks
        self._backups: dict[str, str] = {}  # Home Assistant app tracker -> member it backs up OwnTracks for
        self._ot_seen: dict[str, dict[str, Any]] = {}  # member -> their last OwnTracks report
        # Members whose tracker is waiting because the person's other tracker moved more recently (device_tracker.py),
        # and where those other trackers were last seen. Kept in hass.data so a reload doesn't forget them.
        self.held: set[str] = set()
        self.other_seen: dict[str, tuple[float, float, float]] = hass.data.setdefault(f"{DOMAIN}_other_seen", {})
        self._app_active: dict[str, float] = {}  # member -> when the app backup switched on
        self._app_pinged: dict[str, float] = {}
        # Driving reports: end time of the last event fired per member and kind (no repeats),
        # this week's totals for the sensors, and who has new points since those were worked out.
        self._ev_last: dict[str, dict[str, int]] = {}
        self.week_stats: dict[str, dict[str, Any]] = {}
        self._stats_at: dict[str, float] = {}
        self._stats_dirty: set[str] = set(self.data["members"])
        # Where everyone is staying and since when (stay.py), and who has to be worked out again.
        self._stays: dict[str, StayTracker] = {}
        self._stays_dirty: set[str] = set()
        self._stay_zones: list[Zone] = []

    # ---------- settings ----------
    @property
    def retention_days(self) -> int:
        return int(self.entry.options.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS))

    @property
    def move_mph(self) -> float:
        return float(self.entry.options.get(CONF_MOVE_SPEED_MPH, DEFAULT_MOVE_SPEED_MPH))

    @property
    def speeding_mph(self) -> float:
        return float(self.entry.options.get(CONF_SPEEDING_MPH, DEFAULT_SPEEDING_MPH))

    @property
    def geocoder_url(self) -> str:
        """The family's own address lookup server, or empty for the public one."""
        return str(self.entry.options.get(CONF_GEOCODER_URL) or "")

    @property
    def geocoder_backend(self) -> str:
        return clean_geocoder_backend(self.entry.options.get(CONF_GEOCODER_BACKEND))

    @property
    def valhalla_urls(self) -> tuple[str, ...]:
        """The family's own road servers. With one set, the public road services are never asked, whatever happens."""
        return valhalla.split_urls(self.entry.options.get(CONF_VALHALLA_URLS))

    def note_down(self, what: str) -> None:
        """A request to the family's own road ("roads") or address ("geocoder") server failed. One miss isn't an
        outage (a slow answer, a network blip, an odd query): its /status is checked until it answers, and only after
        DOWN_CONFIRM_SECONDS without an answer is it down, logged and sent to admins."""
        if what in self._failing or what in self._down:
            return  # already being checked
        self._failing[what] = time.time()
        self.entry.async_create_background_task(self.hass, self._check_down(what), f"clan_radar check {what}")

    def note_up(self, what: str) -> None:
        self._failing.pop(what, None)
        self._back(what)

    def _back(self, what: str) -> None:
        if self._down.pop(what, None) is not None:
            _LOGGER.info("Clan Radar: your own %s server is answering again", "road" if what == "roads" else "address")
        self._tell_try.pop(what, None)
        if what in self._told:
            self._told.discard(what)
            self.hass.async_create_task(self._tell_admins_down(what, False))

    async def _check_down(self, what: str) -> None:
        while what in self._failing or what in self._down:
            await asyncio.sleep(DOWN_PROBE_SECONDS)
            if what not in self._failing and what not in self._down:
                return
            if await self._answers(what):
                self._failing.pop(what, None)
                self._back(what)
                return
            now = time.time()
            if what not in self._down:
                if now - self._failing.get(what, now) < DOWN_CONFIRM_SECONDS:
                    continue
                self._failing.pop(what, None)
                self._down[what] = now
                _LOGGER.warning(
                    "Clan Radar: your own %s server isn't answering. Nothing is sent to a public service instead.",
                    "road" if what == "roads" else "address",
                )
            # Told only once a phone got it: right after a restart the app's notify service may not be there yet.
            if what not in self._told and now - self._tell_try.get(what, 0) > 60:
                self._tell_try[what] = now
                await self._tell_admins_down(what, True)

    async def _answers(self, what: str) -> bool:
        """Whether the server answers /status at all. No server set: nothing to wait for."""
        if what == "roads":
            urls = [f"{base}/status" for base in self.valhalla_urls]
        else:
            urls = [status_url(self.geocoder_url)] if self.geocoder_url else []
        return not urls or await valhalla.answers(self.hass, urls)

    async def _tell_admins_down(self, what: str, down: bool) -> None:
        """A push to every Home Assistant administrator's phone (kids left out). The back-up one replaces it."""
        kids = {
            st.attributes.get("user_id") for m in self.members.values()
            if self.is_kid(m["id"]) and m.get("person") and (st := self.hass.states.get(m["person"])) is not None
        }
        if what == "roads":
            title = tr("Your road server isn't answering") if down else tr("Your road server is answering again")
            body = tr("Trips are drawn as recorded, with no drive home, until it's back. Nothing is sent to the public road services instead.")
        else:
            title = tr("Your address server isn't answering") if down else tr("Your address server is answering again")
            body = tr("Street names are missing until it's back. Nothing is sent to the public lookup instead.")
        if not down:
            body = tr("Clan Radar is using it again.")
        data = {"tag": f"cr_down_{what}", "channel": "Clan Radar notices", **self.open_card()}
        told: list[str] = []
        for user in await self.hass.auth.async_get_users():
            if not user.is_admin or not user.is_active or user.system_generated or user.id in kids:
                continue
            for svc in self.notify_services_for(user.id):
                await self.hass.services.async_call(
                    "notify", svc["svc"], {"title": title, "message": body, "data": data}, blocking=False,
                )
                told.append(svc["svc"])
        if told and down:
            self._told.add(what)
        if told:
            _LOGGER.info("Clan Radar: told admins (%s) that the %s server %s", ", ".join(told), what, "is down" if down else "is back")
        else:
            _LOGGER.warning("Clan Radar: no administrator has the Home Assistant app to be told the %s server %s", what, "is down" if down else "is back")

    def down_now(self) -> list[str]:
        """Which of the family's own servers are down, for the card's warning."""
        return sorted(self._down)

    @property
    def private_mode(self) -> bool:
        """Never ask a public service about a location: roads and addresses only from the family's own server."""
        return bool(self.entry.options.get(CONF_PRIVATE_MODE, False))

    @property
    def crash_check(self) -> bool:
        return bool(self.entry.options.get(CONF_CRASH_CHECK, DEFAULT_CRASH_CHECK))

    @property
    def members(self) -> dict[str, dict[str, Any]]:
        return self.data["members"]

    # ---------- lifecycle ----------
    async def async_load(self) -> None:
        from .safety import CrashWatch  # noqa: PLC0415

        self.safety = CrashWatch(self)
        stored = await self._store.async_load()
        if stored:
            # Keep everything that was saved. Listing the keys here once lost the places' own addresses and the
            # Find My links on every restart, because they were added to the file but not to the list.
            # hidden: people an admin hid from the map (e.g. an mqtt login). things: tags and trackers shown on the
            # map: Tile, AirTag, a car (#15, #25). card_page: the dashboard page the card is on, for notifications.
            # places: a saved place's own address (#65). fm_links: Find My setup links.
            # colors: the color an admin picked for a person (#80). address_fixes: addresses an admin corrected.
            self.data = {**self.data, "things": [], "card_page": None, **stored}
            if "access" not in stored:
                # Upgrading from a version without permissions: nobody loses anything they could do before.
                await async_grandfather(self)
        for mid, m in self.members.items():
            self._register_member_hook(mid, m)
            latest = await self.hass.async_add_executor_job(self.db.latest, mid)
            if latest:
                self.last[mid] = latest
            pts = await self.hass.async_add_executor_job(self.db.recent, mid, 900)
            self._recent[mid] = deque(pts, maxlen=RECENT_MAX)
            ot = [q for q in pts if q.get("trig") not in ("findmy", "tracker")]
            if ot:
                self._ot_seen[mid] = ot[-1]
            elif latest and latest.get("trig") not in ("findmy", "tracker"):
                self._ot_seen[mid] = latest
        await self._refresh_stays()
        self.checkin_last = self._checkin_ids_of_members(await self.hass.async_add_executor_job(self.db.latest_checkin_ids))
        now = time.time()
        self._stats_dirty = set(self.members)  # sensors get this week's totals on the first tick
        for token, inv in list(self.data["invites"].items()):
            if inv["expires"] > now and not inv.get("used"):
                self._register_invite_hook(token)
            else:
                self.data["invites"].pop(token)
        self.findmy = FindMyService(self)
        self.findmy.load()
        self._listen_sources()
        self.clans = Clans(self)
        await self.clans.async_load()
        await self._save()

    async def async_unload(self) -> None:
        if self.clans:
            await self.clans.async_unload()
        if self.findmy:
            self.findmy.unload()
        if self._src_unsub:
            self._src_unsub()
        if self.safety:
            self.safety.unload()
        for m in self.members.values():
            webhook.async_unregister(self.hass, m["webhook_id"])
        for token in self.data["invites"]:
            webhook.async_unregister(self.hass, _invite_hook_id(token))
        await self.hass.async_add_executor_job(self.db.close)
        await self.hass.async_add_executor_job(self.addresses.close)

    async def _fetch_map(self, url: str, start: int | None, length: int | None) -> bytes:
        """A piece of a public map file (addresses.py). Says nothing about who, where exactly or when."""
        headers = {"User-Agent": "ClanRadar (github.com/hurrell87/Clan-Radar)"}
        if start is not None:
            headers["Range"] = f"bytes={start}-{start + length - 1}"
        most = length if start is not None else MAP_PIECE_MAX
        if most > MAP_PIECE_MAX:
            raise ValueError("piece too big")
        async with async_get_clientsession(self.hass).get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as r:
            if start is None and r.status in (204, 404):
                return b""   # nothing on the map there, like the middle of the sea
            if r.status != (200 if start is None else 206):
                raise OSError(f"map answered {r.status}")
            out = bytearray()
            async for chunk in r.content.iter_chunked(65536):
                out += chunk
                if len(out) > most:
                    raise ValueError("more than asked for")
            return bytes(out)

    async def _save(self) -> None:
        await self._store.async_save(self.data)

    # ---------- where a tapped notification opens ----------
    @property
    def card_page(self) -> str | None:
        """The dashboard page an admin last opened the card on, like /clan-radar/0."""
        return self.data.get("card_page")

    async def async_set_card_page(self, path: str) -> None:
        if valid_card_page(path) and path != self.data.get("card_page"):
            self.data["card_page"] = path
            await self._save()

    def open_card(self) -> dict[str, str]:
        """Notification data that opens the Clan Radar card when tapped (nothing if it's not known yet)."""
        page = self.card_page
        return {"clickAction": page, "url": page} if page else {}

    async def async_save(self) -> None:
        await self._save()

    # ---------- units: follow Home Assistant's unit system ----------
    @property
    def metric(self) -> bool:
        return self.hass.config.units.length_unit == UnitOfLength.KILOMETERS

    def speed_text(self, mph: float) -> str:
        return f"{round(mph * 1.609344)} km/h" if self.metric else f"{round(mph)} mph"

    def clock(self, ts: float) -> str:
        return time.strftime("%H:%M" if self.metric else "%-I:%M %p", time.localtime(ts))

    async def async_housekeeping(self) -> None:
        """Expire invites, prune old points, end finished live-watch sessions."""
        now = time.time()
        changed = False
        for token, inv in list(self.data["invites"].items()):
            if inv["expires"] <= now or inv.get("used"):
                await self._drop_invite(token)
                changed = True
        for mid, m in [*self.members.items(), *list(self.data.get("person_homes", {}).items())]:
            if m.get("travel") and (m["travel"].get("until", 0) <= now or not self._zone_ok(m["travel"].get("zone"))):
                m.pop("travel")
                self._home_changed(mid)
                changed = True
        if changed:
            await self._save()
        for mid, until in list(self.watch_until.items()):
            if until <= now:
                self.watch_until.pop(mid)
                if not self._is_moving(mid):
                    self._set_mode(mid, MODE_SIGNIFICANT)
        await self._refresh_stays()
        if self.safety:
            self.safety.tick(now)
        if self.findmy:
            self.findmy.tick(now)
        for mid, m in self.members.items():
            self._maybe_end_drive(mid, m, now)
            self._maybe_recheck(mid, m, now)
            self._maybe_app_backup(mid, m, now)
            self._maybe_drive_home(mid, now)
            async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
        await self._maybe_week_stats(now)

    @callback
    def _maybe_end_drive(self, mid: str, m: dict[str, Any], now: float) -> None:
        """Live mode, and the phone went quiet after slowing down: they've arrived. Back to battery-saver.

        A parked phone in live mode can go quiet (GPS lost in a garage, the app put to sleep)
        before _auto_mode sees the few minutes of "stopped" points it waits for. Without this
        the member stayed in live mode, showed "No signal" two minutes after parking, and stayed
        that way until the phone moved again.
        """
        if m.get("mode") != MODE_MOVE or self.watch_until.get(mid, 0) > now:
            return
        p = self.last.get(mid)
        if not p or now - self._heard_at(m, p) < STOP_MINUTES * 60:
            return  # also while it's still catching up: a late point from a red light isn't the end of the drive
        if self._mph(p) >= self.move_mph:
            return  # last heard at speed: really lost on the road, so keep showing "No signal"
        if self.in_jam(mid, now):
            return  # sitting in traffic: keep live tracking for when the queue moves (movement.py ends it)
        self._set_mode(mid, MODE_SIGNIFICANT)

    # ---------- the Home Assistant app on the same phone ----------
    def _companion_tracker(self, m: dict[str, Any]) -> tuple[str, er.RegistryEntry] | None:
        """Select the same registered Companion tracker for status and push commands.

        First the Home Assistant app tracker on the person. Many families put only Clan Radar's own
        tracker on the person, so otherwise use the app signed in with that person's login (#44).
        """
        st = self.hass.states.get(m.get("person") or "")
        if st is None:
            return None
        ent_reg = er.async_get(self.hass)
        for trk in st.attributes.get("device_trackers", []):
            e = ent_reg.async_get(trk)
            if e and e.platform == "mobile_app" and e.device_id:
                return trk, e
        uid = st.attributes.get("user_id")
        for entry in self.companion_entries(uid):
            for e in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
                if e.domain == "device_tracker" and e.device_id and not e.disabled_by:
                    return e.entity_id, e
        return None

    def companion_entries(self, user_id: str | None) -> list[Any]:
        """The Home Assistant app installs signed in with this login."""
        if not user_id:
            return []
        return [e for e in self.hass.config_entries.async_entries("mobile_app")
                if e.data.get("user_id") == user_id and not e.disabled_by]

    def notify_services_for(self, user_id: str | None) -> list[dict[str, str]]:
        """Notify services of the Home Assistant apps signed in with this login (for the card's alerts)."""
        dev_reg = dr.async_get(self.hass)
        out: list[dict[str, str]] = []
        for entry in self.companion_entries(user_id):
            names = [entry.data.get("device_name") or entry.title or ""]
            for dev in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
                names += [dev.name_by_user or "", dev.name or ""]
            for n in names:
                svc = f"mobile_app_{slugify(n)}" if n else ""
                if svc and self.hass.services.has_service("notify", svc):
                    if all(o["svc"] != svc for o in out):
                        out.append({"svc": svc, "name": entry.data.get("device_name") or entry.title or svc})
                    break
        return out

    def _companion_recheck_command(self, m: dict[str, Any]) -> str | None:
        """Use the Companion registration, not the OwnTracks platform or device name."""
        selected = self._companion_tracker(m)
        if selected is None:
            return None
        _trk, entity = selected
        entry = self.hass.config_entries.async_get_entry(entity.config_entry_id) if entity.config_entry_id else None
        if entry is None or entry.domain != "mobile_app":
            return None
        os_name = str(entry.data.get("os_name") or "").strip().casefold()
        if os_name == "android":
            return "command_update_sensors"
        if os_name in ("ios", "ipados", "iphone os"):
            return "request_location_update"
        # Unsupported commands can appear as ordinary push notifications.
        return None

    def _companion(self, m: dict[str, Any]) -> tuple[str | None, float | None, int | None, float | None]:
        """The member's Companion app: notify service, last report and battery data."""
        selected = self._companion_tracker(m)
        if selected is None:
            return None, None, None, None
        trk, e = selected
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        alive = batt = batt_t = None
        for ent in er.async_entries_for_device(ent_reg, e.device_id):
            if ent.domain != "sensor" or not ent.entity_id.endswith(
                ("_battery_level", "_battery_state", "_wifi_connection", "_last_update_trigger")
            ):
                continue
            s = self.hass.states.get(ent.entity_id)
            if s is None or s.state == "unavailable":
                continue
            t = s.last_reported.timestamp()
            if t <= self._started + 120:
                continue  # restored at startup, not a real report
            alive = max(alive or 0.0, t)
            if ent.entity_id.endswith("_battery_level"):
                try:
                    batt, batt_t = int(float(s.state)), s.last_updated.timestamp()
                except ValueError:
                    pass
        svc = None
        dev = dev_reg.async_get(e.device_id)
        for cand in (trk.split(".", 1)[1], slugify(dev.name_by_user or dev.name or "") if dev else ""):
            if cand and self.hass.services.has_service("notify", f"mobile_app_{cand}"):
                svc = f"mobile_app_{cand}"
                break
        return svc, alive, batt, batt_t

    def _heard_at(self, m: dict[str, Any], p: dict[str, Any]) -> float:
        """When the phone last sent something. Later than the point's own time when its points arrive late:
        that phone is behind, not out of signal. Other trackers are polled, so only OwnTracks counts."""
        return max(p["tst"], p.get("received") or 0) if self.is_owntracks(m) else p["tst"]

    def _checked_at(self, mid: str) -> float | None:
        """Latest sign of life from this phone: an OwnTracks report or the Home Assistant app."""
        p = self.last.get(mid)
        _svc, alive, _b, _bt = self._companion(self.members[mid])
        times = [t for t in ((p or {}).get("tst"), alive) if t]
        return max(times) if times else None

    def battery(self, mid: str) -> tuple[int | None, bool]:
        """Newest battery reading from either app, and whether it's charging."""
        p = self.last.get(mid) or {}
        _svc, _alive, cb, cbt = self._companion(self.members[mid])
        charging = p.get("bs") in (2, 3)
        if cb is not None and (p.get("batt") is None or (cbt or 0) > p.get("tst", 0)):
            return cb, charging
        return p.get("batt"), charging

    @callback
    def _maybe_recheck(self, mid: str, m: dict[str, Any], now: float) -> None:
        """Parked and quiet? Wake the Home Assistant app on that phone and see if it answers."""
        p = self.last.get(mid)
        if not p or self._is_moving(mid) or m.get("mode") == MODE_MOVE:
            return
        if now < self._started + 180:
            return  # let Home Assistant finish starting; readings restored at startup don't count
        checked = self._checked_at(mid) or 0
        sent = self._rechecked.get(mid, 0)
        if sent and checked >= sent:
            self._rechecked.pop(mid, None)      # it answered
            self._unreachable.pop(mid, None)
            sent = 0
        if sent and now - sent >= ANSWER_SECONDS:
            self._unreachable.setdefault(mid, sent)  # asked and heard nothing back
        if now - checked < RECHECK_SECONDS or (sent and now - sent < RECHECK_SECONDS):
            return
        svc, _alive, _b, _bt = self._companion(m)
        command = self._companion_recheck_command(m)
        if not svc or not command:
            return
        self._rechecked[mid] = now
        _LOGGER.debug("Rechecking %s through %s", mid, svc)
        self.hass.async_create_task(
            self.hass.services.async_call("notify", svc, {"message": command}, blocking=False)
        )

    # ---------- drive home by road ----------
    ROUTERS = (
        "https://router.project-osrm.org/route/v1/driving/",
        "https://routing.openstreetmap.de/routed-car/route/v1/driving/",
    )

    @callback
    def _maybe_drive_home(self, mid: str, now: float) -> None:
        """Keep a by-road distance and time home for anyone who isn't home."""
        if mid in self._removing:
            return
        if self.private_mode and not self.valhalla_urls:
            return  # the other road services are public: they would get this position and the home address
        p = self.last.get(mid)
        home = self.hass.states.get(self.home_of(mid))
        if not p or home is None or mid in self._driving_q:
            return
        hlat, hlon = home.attributes.get("latitude"), home.attributes.get("longitude")
        if hlat is None or hlon is None:
            return
        if _meters(p, {"lat": hlat, "lon": hlon}) <= float(home.attributes.get("radius", 100)) + 50:
            self.drive.pop(mid, None)
            return
        cur = self.drive.get(mid)
        if cur and (cur.get("home_lat"), cur.get("home_lon")) != (hlat, hlon):
            self.drive.pop(mid, None)
            cur = None
        if cur:
            moved = _meters(p, cur)
            if moved < 300 and now - cur["at"] < 3600:
                return  # same spot, still good
            if now - cur["at"] < 60:
                return  # on the move: at most once a minute
        self._driving_q.add(mid)
        self.hass.async_create_task(self._drive_home(mid, dict(p), hlat, hlon))

    async def _drive_home(self, mid: str, p: dict[str, Any], hlat: float, hlon: float) -> None:
        who = self.members.get(mid)  # an answer that arrives after they were removed isn't for the next "Sam"
        if who is None or mid in self._removing:
            return
        try:
            if urls := self.valhalla_urls:
                try:
                    got = await valhalla.drive(self.hass, urls, (p["lat"], p["lon"]), (hlat, hlon))
                    if self.valhalla_urls == urls:
                        self.note_up("roads")
                except valhalla.ValhallaDown:
                    if self.valhalla_urls == urls:
                        self.note_down("roads")
                    got = None
                if self.members.get(mid) is not who or mid in self._removing or self.valhalla_urls != urls or self._home_moved(mid, hlat, hlon):
                    return
                if got:
                    self.drive[mid] = {
                        "lat": p["lat"], "lon": p["lon"], "at": time.time(),
                        "home_lat": hlat, "home_lon": hlon,
                        "miles": round(got["miles"], 1), "minutes": round(got["minutes"]),
                    }
                elif self.drive.pop(mid, None) is None:
                    return
                async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
                return
            session = async_get_clientsession(self.hass)
            for base in self.ROUTERS:
                if self.private_mode or self.valhalla_urls:
                    return  # turned on since this lookup was planned
                url = f"{base}{p['lon']:.5f},{p['lat']:.5f};{hlon:.5f},{hlat:.5f}?overview=false"
                try:
                    async with session.get(
                        url, timeout=aiohttp.ClientTimeout(total=12),
                        headers={"User-Agent": "ClanRadar (Home Assistant custom integration)"},
                    ) as r:
                        if r.status != 200:
                            continue
                        j = await r.json(content_type=None)
                except (aiohttp.ClientError, TimeoutError, ValueError):
                    continue
                if self.members.get(mid) is not who or mid in self._removing or self.private_mode or self.valhalla_urls or self._home_moved(mid, hlat, hlon):
                    return
                if j.get("code") == "Ok" and j.get("routes"):
                    rt = j["routes"][0]
                    self.drive[mid] = {
                        "lat": p["lat"], "lon": p["lon"], "at": time.time(),
                        "home_lat": hlat, "home_lon": hlon,
                        "miles": round(rt["distance"] / 1609.34, 1), "minutes": round(rt["duration"] / 60),
                    }
                    async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
                    return
            _LOGGER.debug("No road route home for %s right now", mid)
        finally:
            if self.members.get(mid) is who:  # the next "Sam" may have a lookup of their own running
                self._driving_q.discard(mid)
                if mid not in self._removing and self._home_moved(mid, hlat, hlon):  # they changed Home while this ran: go to the new one
                    self._maybe_drive_home(mid, time.time())

    def _home_moved(self, mid: str, hlat: float, hlon: float) -> bool:
        home = self.hass.states.get(self.home_of(mid))
        return home is None or (home.attributes.get("latitude"), home.attributes.get("longitude")) != (hlat, hlon)

    async def async_import_owntracks(self, mid: str, days: int | None = None, user: str | None = None) -> dict[str, int]:
        """Copy someone's older locations from the family's OwnTracks Recorder. Running it again adds nothing twice."""
        base = valhalla.clean_home_url(str(self.entry.options.get(CONF_RECORDER_URL) or ""))
        if not base:
            raise import_otr.RecorderError("No OwnTracks Recorder is set. Add its address in Clan Radar's options first.")
        m = self.members[mid]
        days = min(days or self.retention_days, self.retention_days)  # anything older would be deleted tonight
        rows = await import_otr.fetch_points(self.hass, base, user or (m.get("person") or mid).split(".", 1)[-1], days)
        if self.members.get(mid) is not m or mid in self._removing:
            raise import_otr.RecorderError("They were removed from Clan Radar while this was running.")
        async with self._point_locks.setdefault(mid, asyncio.Lock()):
            if self.members.get(mid) is not m or mid in self._removing:
                raise import_otr.RecorderError("They were removed from Clan Radar while this was running.")
            job = self.hass.async_add_executor_job(self.db.add_many, mid, rows)
            try:
                added = await asyncio.shield(job)
            except asyncio.CancelledError:
                # The executor cannot be interrupted. Do not release the member lock
                # until the write is finished, or removal could leave history behind.
                await job
                raise
            if self.members.get(mid) is m and mid not in self._removing:
                self._stats_dirty.add(mid)
        return {"found": len(rows), "added": added}

    def _checkin_ids_of_members(self, latest: dict[str, int]) -> dict[str, int]:
        """Only people on the map: not someone removed with their history kept, or being removed right now."""
        return {mid: cid for mid, cid in latest.items() if mid in self.members and mid not in self._removing}

    async def async_prune(self) -> None:
        before = dict(self.checkin_last)
        removed = await self.hass.async_add_executor_job(self.db.prune, self.retention_days)
        latest = await self.hass.async_add_executor_job(self.db.latest_checkin_ids)
        # A check-in made while that ran isn't lost: it's newer than anything read before it was saved.
        for mid, cid in self.checkin_last.items():
            if before.get(mid) != cid:
                latest[mid] = max(cid, latest.get(mid, 0))
        self.checkin_last = self._checkin_ids_of_members(latest)
        if removed:
            _LOGGER.debug("Pruned %s old points", removed)

    # ---------- URLs ----------
    async def async_public_url(self, webhook_id: str) -> str:
        """Public URL for a webhook: the address set in Clan Radar's options first (#59), then a
        Nabu Casa cloudhook, then Home Assistant's external URL."""
        if webhook_id.startswith("flfm_"):
            return await self.async_findmy_url(webhook_id)
        if self.public_url:
            return f"{self.public_url}{webhook.async_generate_path(webhook_id)}"
        try:
            from homeassistant.components import cloud  # noqa: PLC0415

            if "cloud" in self.hass.config.components and cloud.async_active_subscription(self.hass):
                return await cloud.async_get_or_create_cloudhook(self.hass, webhook_id)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Cloudhook not available, using external URL", exc_info=True)
        base = get_url(self.hass, allow_internal=False, allow_ip=False, prefer_external=True)
        return f"{base}{webhook.async_generate_path(webhook_id)}"

    async def async_findmy_url(self, webhook_id: str) -> str:
        """Never expose Apple enrollment through TrailVyu. Prefer direct HTTPS, otherwise local HA."""
        from .trailvyu_relay import RELAY_ORIGIN
        from homeassistant.exceptions import HomeAssistantError
        from urllib.parse import urlsplit
        settings = {**self.entry.data, **self.entry.options}
        path = webhook.async_generate_path(webhook_id)
        def direct(base):
            if not base:
                return False
            parsed = urlsplit(base)
            return parsed.scheme == "https" and parsed.hostname not in (None, "trailvyu.com", "www.trailvyu.com", "clanradar.net", "www.clanradar.net")
        configured = settings.get(CONF_PUBLIC_URL)
        if direct(configured):
            return configured.rstrip("/") + path
        # A direct HA URL may be external or LAN-only, but Apple credentials require HTTPS.
        for external in (True, False):
            try:
                base = get_url(self.hass, allow_internal=not external, allow_external=external,
                               allow_cloud=False, require_ssl=True, prefer_external=external)
            except NoURLAvailableError:
                continue
            if direct(base):
                return base.rstrip("/") + path
        raise HomeAssistantError("Find My needs a direct HTTPS Home Assistant address, reachable by the phone (local Wi-Fi or your own remote access). Configure one in Home Assistant or Clan Radar. Apple sign-in requires a direct connection to your Home Assistant.")

    @property
    def public_url(self) -> str | None:
        """The address phones use, if it was typed in at setup or in the options (Cloudflare and the like)."""
        from .trailvyu_relay import CONF_RELAY_ENABLED, RELAY_ORIGIN
        o, d = self.entry.options, self.entry.data
        if o.get(CONF_RELAY_ENABLED, d.get(CONF_RELAY_ENABLED, False)):
            return RELAY_ORIGIN
        url = o[CONF_PUBLIC_URL] if CONF_PUBLIC_URL in o else d.get(CONF_PUBLIC_URL)
        return url or None

    async def _delete_cloudhook(self, webhook_id: str) -> None:
        try:
            from homeassistant.components import cloud  # noqa: PLC0415

            if "cloud" in self.hass.config.components and cloud.async_is_logged_in(self.hass):
                await cloud.async_delete_cloudhook(self.hass, webhook_id)
        except Exception:  # noqa: BLE001
            pass

    # ---------- where each person's location comes from ----------
    # Idea and approach from Family Map by woody4165 (github.com/VicB3C/family-map), a project derived
    # from Clan Radar: instead of OwnTracks, a person can be located by a tracker Home Assistant
    # already has, such as the Home Assistant app or Google Maps location sharing.
    @staticmethod
    def source_of(m: dict[str, Any]) -> str:
        return m.get("source") or SOURCE_OWNTRACKS

    def is_owntracks(self, m: dict[str, Any]) -> bool:
        return self.source_of(m) == SOURCE_OWNTRACKS

    def source_kind(self, tracker: str) -> str:
        """google, app or other, from the integration that made the tracker."""
        e = er.async_get(self.hass).async_get(tracker)
        plat = e.platform if e else (tracker.split(".", 1)[1].split("_", 2)[0] if "." in tracker else "")
        if plat == "google_maps" or tracker.startswith("device_tracker.google_maps_"):
            return "google"
        if plat == "mobile_app":
            return "app"
        return "other"

    def source_candidates(self, mid: str) -> list[dict[str, Any]]:
        """What could locate this person: their OwnTracks phone, and the GPS trackers on their Home Assistant person."""
        m = self.members[mid]
        out = [{
            "id": SOURCE_OWNTRACKS, "kind": "owntracks", "name": "OwnTracks",
            "ready": bool(m.get("connected")), "encrypted": True,
            "last": (self.last.get(mid) or {}).get("tst") if self.is_owntracks(m) else None,
        }]
        f = m.get("findmy")
        if f or m.get("platform") != "android":  # Find My only locates iPhones
            out.append({
                "id": SOURCE_FINDMY, "kind": "findmy", "name": (f or {}).get("device_name") or "iPhone",
                "ready": bool(f) and f.get("state") == "ok", "encrypted": False, "setup": bool(f),
                "last": (self.last.get(mid) or {}).get("tst") if self.source_of(m) == SOURCE_FINDMY else None,
            })
        st = self.hass.states.get(m.get("person") or "")
        used = {self.source_of(o): oid for oid, o in self.members.items() if oid != mid}
        for trk in (st.attributes.get("device_trackers", []) if st else []):
            if trk.startswith(f"device_tracker.{DOMAIN}_"):
                continue
            ts = self.hass.states.get(trk)
            if ts is None or ts.attributes.get("source_type") not in (None, "gps"):
                continue
            seen = _seen(ts)
            out.append({
                "id": trk, "kind": self.source_kind(trk),
                "name": ts.attributes.get("friendly_name") or trk,
                "ready": ts.state != "unavailable" and ts.attributes.get("latitude") is not None,
                "encrypted": False, "last": int(seen) if seen else None,
                "in_use_by": used.get(trk),
            })
        return out

    async def async_set_source(self, mid: str, source: str) -> None:
        """Locate this person from now on with OwnTracks or one of their Home Assistant trackers.

        Their trips so far stay where they are, whichever source recorded them.
        """
        m = self.members[mid]
        if source != SOURCE_OWNTRACKS:
            self._set_mode(mid, MODE_SIGNIFICANT)  # don't leave their OwnTracks phone in live mode
        self.watch_until.pop(mid, None)
        self._zone_sync.pop(mid, None)
        self._rechecked.pop(mid, None)
        self._unreachable.pop(mid, None)
        m["source"] = source
        m["source_kind"] = "owntracks" if source == SOURCE_OWNTRACKS else "findmy" if source == SOURCE_FINDMY else self.source_kind(source)
        await self._save()
        self._listen_sources()
        if source.startswith("device_tracker.") and (st := self.hass.states.get(source)):
            await self._tracker_point(mid, st)  # show where it last saw them right away
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    @callback
    def _listen_sources(self) -> None:
        self._sources = {self.source_of(m): mid for mid, m in self.members.items() if self.source_of(m).startswith("device_tracker.")}
        self._backups = {m["app_backup"]: mid for mid, m in self.members.items()
                         if m.get("app_backup") and self.is_owntracks(m) and m["app_backup"] not in self._sources}
        if self._src_unsub:
            self._src_unsub()
            self._src_unsub = None
        watch = list(self._sources) + list(self._backups)
        if watch:
            self._src_unsub = async_track_state_change_event(self.hass, watch, self._on_source_state)

    @callback
    def _on_source_state(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        # Coming back from unavailable is an old position restored at startup, not a new fix.
        if not (new and old and old.state != "unavailable"):
            return
        mid = self._sources.get(event.data["entity_id"])
        if mid:
            self.hass.async_create_task(self._tracker_point(mid, new))
            return
        mid = self._backups.get(event.data["entity_id"])
        if mid:
            self._backup_state(mid, new)

    # ---------- the Home Assistant app as OwnTracks' backup ----------
    # OwnTracks stays the main source. When it goes quiet, the person's Home Assistant app fills in, and once
    # it shows them somewhere OwnTracks didn't (or OwnTracks stops answering) the app is told to switch its
    # GPS on and is asked for fresh locations until OwnTracks reports again.
    def _ot_quiet(self, mid: str, now: float) -> bool:
        ot = self._ot_seen.get(mid)
        return not ot or now - ot["tst"] >= APP_QUIET

    @callback
    def _backup_state(self, mid: str, st: State) -> None:
        m = self.members.get(mid)
        if not m or not self.is_owntracks(m):
            return
        now = time.time()
        if not self._ot_quiet(mid, now):
            return
        a = st.attributes
        lat, lon = _num(a.get("latitude")), _num(a.get("longitude"))
        if lat is None or lon is None:
            return
        seen = _seen(st) or now
        if seen > (self.last.get(mid) or {}).get("tst", 0):
            self.hass.async_create_task(self._tracker_point(mid, st, kind="app"))
        ot = self._ot_seen.get(mid)
        if mid not in self._app_active and ot and _meters(ot, {"lat": lat, "lon": lon}) >= APP_MOVED_M:
            self._app_start(mid)

    @callback
    def _maybe_app_backup(self, mid: str, m: dict[str, Any], now: float) -> None:
        if not m.get("app_backup") or not self.is_owntracks(m):
            if mid in self._app_active:
                self._app_stop(mid)
            return
        if not self._ot_quiet(mid, now):
            return
        if mid not in self._app_active:
            if mid in self._unreachable:   # OwnTracks was woken and didn't answer
                self._app_start(mid)
            return
        st = self.hass.states.get(m["app_backup"])
        at_place = bool(st and st.state not in ("not_home", "unknown", "unavailable"))
        if now - self._app_pinged.get(mid, 0) >= (APP_PING_HOME if at_place else APP_PING):
            self._app_send(mid, ("request_location_update", None))

    def _app_target(self, tracker: str) -> tuple[str | None, str]:
        """The notify service and OS of the Home Assistant app that owns this tracker."""
        ent_reg, dev_reg = er.async_get(self.hass), dr.async_get(self.hass)
        e = ent_reg.async_get(tracker)
        if not e or e.platform != "mobile_app":
            return None, ""
        entry = self.hass.config_entries.async_get_entry(e.config_entry_id) if e.config_entry_id else None
        os_name = str((entry.data if entry else {}).get("os_name") or "").strip().casefold()
        dev = dev_reg.async_get(e.device_id) if e.device_id else None
        names = [tracker.split(".", 1)[1], (entry.data if entry else {}).get("device_name") or ""]
        if dev:
            names += [dev.name_by_user or "", dev.name or ""]
        for n in names:
            svc = f"mobile_app_{slugify(n)}" if n else ""
            if svc and self.hass.services.has_service("notify", svc):
                return svc, os_name
        return None, os_name

    @callback
    def _app_send(self, mid: str, *commands: tuple[str, dict[str, Any] | None]) -> None:
        """Send commands to the backup app, one after the other (GPS on before asking where they are)."""
        tracker = self.members[mid].get("app_backup")
        svc, _os = self._app_target(tracker) if tracker else (None, "")
        if not svc:
            return
        if any(c[0] == "request_location_update" for c in commands):
            self._app_pinged[mid] = time.time()

        async def _go() -> None:
            for message, data in commands:
                payload: dict[str, Any] = {"message": message}
                if data:
                    payload["data"] = data
                _LOGGER.debug("Home Assistant app backup for %s: %s", mid, message)
                try:
                    await self.hass.services.async_call("notify", svc, payload, blocking=True)
                except Exception as err:  # noqa: BLE001 - the app may be signed out; try again next time
                    _LOGGER.debug("Couldn't reach the Home Assistant app for %s: %s", mid, err)
                    return

        self.hass.async_create_task(_go())

    @callback
    def _app_start(self, mid: str) -> None:
        """OwnTracks went quiet while they were on the move: switch the app's GPS on and ask it where they are."""
        self._app_active[mid] = time.time()
        _svc, os_name = self._app_target(self.members[mid].get("app_backup") or "")
        cmds: list[tuple[str, dict[str, Any] | None]] = []
        if os_name == "android":
            # High accuracy GPS (the app's own setting), on until OwnTracks is back.
            cmds.append(("command_high_accuracy_mode", {"command": "turn_on"}))
        cmds.append(("request_location_update", None))
        self._app_send(mid, *cmds)
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    @callback
    def _app_stop(self, mid: str) -> None:
        if self._app_active.pop(mid, None) is None:
            return
        self._app_pinged.pop(mid, None)
        _svc, os_name = self._app_target(self.members.get(mid, {}).get("app_backup") or "")
        if os_name == "android":
            self._app_send(mid, ("command_high_accuracy_mode", {"command": "turn_off"}))
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    def app_backup_candidates(self, mid: str) -> list[dict[str, Any]]:
        return [c for c in self.source_candidates(mid) if c["kind"] == "app"]

    async def async_set_app_backup(self, mid: str, tracker: str | None) -> None:
        m = self.members[mid]
        if not tracker:
            self._app_stop(mid)
        m["app_backup"] = tracker or None
        await self._save()
        self._listen_sources()
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    async def _tracker_point(self, mid: str, st: State, kind: str | None = None) -> None:
        a = st.attributes
        if a.get("latitude") is None or a.get("longitude") is None:
            return
        seen = _seen(st)
        tst = int(seen or time.time())
        lat, lon = _num(a.get("latitude")), _num(a.get("longitude"))
        vel = None
        m = self.members[mid]
        if (kind or m.get("source_kind") or self.source_kind(self.source_of(m))) == "app":
            speed = _num(a.get("speed"))  # m/s from the Home Assistant app; Google Maps has none
            vel = speed * 3.6 if speed is not None else None
        else:
            # Other trackers (Traccar, car integrations...) report speed in their own units
            # (km/h, mph or knots), so a "speed" attribute can't be trusted. Work it out from
            # how far they moved since the last fix instead.
            vel = _kmh_between(self._recent.get(mid), tst, lat, lon)
        ok = await self._add_point(mid, {
            "tst": tst, "lat": a.get("latitude"), "lon": a.get("longitude"),
            "acc": a.get("gps_accuracy"), "vel": vel,
            "alt": a.get("altitude"), "cog": a.get("course"), "batt": a.get("battery_level"),
            "bs": 2 if a.get("battery_charging") else None, "t": "tracker",
        })
        if ok:
            async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    # ---------- members & invites ----------
    async def async_add_member(self, name: str, kid: bool = False, person: str | None = None) -> dict[str, Any]:
        # An id that still has history (someone removed with their history kept) or is still being removed
        # isn't free: a new person with the same name would get the old one's trips.
        base = slugify(name) or "member"
        stored = await self.hass.async_add_executor_job(self.db.member_ids, base)
        mid, n = base, 2
        while mid in self.members or mid in stored or mid in self._removing:
            mid, n = f"{base}_{n}", n + 1
        m = {
            "id": mid,
            "name": name.strip(),
            "tid": _initials(name),
            "kid": bool(kid),
            "person": person,
            "webhook_id": secrets.token_hex(24),
            "created": int(time.time()),
            "mode": MODE_SIGNIFICANT,
            "platform": None,
            "connected": False,
            "device_status": None,
        }
        # Older releases could leave a deleted member in the hosted allowlist.
        # A new member must not inherit a stale individual selection.
        self._revoke_web_member(mid)
        self.members[mid] = m
        if person:
            self.data["hidden"] = [p for p in self.data.get("hidden", []) if p != person]
        self._recent[mid] = deque(maxlen=RECENT_MAX)
        self._register_member_hook(mid, m)
        await self._save()
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_ADDED, mid)
        return m

    async def async_update_member(self, mid: str, **changes: Any) -> dict[str, Any]:
        m = self.members[mid]
        for key in ("name", "kid", "person"):
            if key in changes and changes[key] is not None:
                m[key] = changes[key]
        if "name" in changes and changes["name"]:
            m["tid"] = _initials(changes["name"])
        await self._save()
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
        return m

    def _revoke_web_member(self, mid: str) -> None:
        """Remove only this member's explicit selection from both config layers."""
        changes = {}
        for key in ("data", "options"):
            settings = getattr(self.entry, key)
            selected = settings.get("web_view_members")
            if isinstance(selected, list) and mid in selected:
                changes[key] = {**settings, "web_view_members": [other for other in selected if other != mid]}
        if changes:
            # The relay checks entry settings on every request; no restart or tunnel disconnect is needed.
            self.skip_reload = True
            self.hass.config_entries.async_update_entry(self.entry, **changes)

    # ---------- each person's own Home, and travel mode (#116) ----------
    def _zone_ok(self, zone: str | None) -> bool:
        return bool(zone) and str(zone).startswith("zone.") and self.hass.states.get(zone) is not None

    def _home_rec(self, who: str) -> dict[str, Any]:
        """Where someone's Home and travel mode are kept: on their member, or (for a person Clan Radar doesn't track,
        say with the Home Assistant app) under their person entity."""
        if who in self.members:
            return self.members[who]
        return self.data.setdefault("person_homes", {}).get(who) or {}

    def can_have_home(self, who: str) -> bool:
        return who in self.members or (who.startswith("person.") and self.hass.states.get(who) is not None)

    def travel_of(self, mid: str) -> dict[str, Any] | None:
        """Their travel mode while it's on and its place still exists."""
        t = self._home_rec(mid).get("travel")
        if t and t.get("until", 0) > time.time() and self._zone_ok(t.get("zone")):
            return {"zone": t["zone"], "until": int(t["until"])}
        return None

    def home_of(self, mid: str) -> str:
        """The place that counts as Home for them: travel mode's place, else the Home they picked, else zone.home."""
        if t := self.travel_of(mid):
            return t["zone"]
        home = self._home_rec(mid).get("home")
        return home if self._zone_ok(home) else HOME_ZONE

    def home_info(self, who: str) -> dict[str, Any]:
        home = self._home_rec(who).get("home")
        return {"home": home if self._zone_ok(home) else None, "home_zone": self.home_of(who), "travel": self.travel_of(who)}

    def is_kid(self, mid: str) -> bool:
        """Marked as a kid here, or their Home Assistant person carries the Kid label (what the card's button sets)."""
        if (self.members.get(mid) or {}).get("kid"):
            return True
        ent_reg = er.async_get(self.hass)
        kid_labels = {"kid"} | {l.label_id for l in lr.async_get(self.hass).async_list_labels() if l.name.lower() == "kid"}
        for key in access.member_keys(self, mid) if mid in self.members else {mid}:
            ent = ent_reg.async_get(key)
            if key.startswith("person.") and ent and ent.labels & kid_labels:
                return True
        return False

    def _rec_for_change(self, who: str) -> dict[str, Any]:
        if who in self.members:
            return self.members[who]
        return self.data.setdefault("person_homes", {}).setdefault(who, {})

    def _home_changed(self, mid: str) -> None:
        homes = self.data.get("person_homes", {})
        if mid in homes and not homes[mid]:
            homes.pop(mid)
        if mid not in self.members:
            return  # the card works out the drive home for people Clan Radar doesn't track
        self.drive.pop(mid, None)  # it was the drive to the old Home
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
        self._maybe_drive_home(mid, time.time())

    async def async_set_home(self, mid: str, zone: str | None) -> None:
        if zone is not None and not self._zone_ok(zone):
            raise ValueError("not a saved place")
        m = self._rec_for_change(mid)
        if zone in (None, HOME_ZONE):
            m.pop("home", None)
        else:
            m["home"] = zone
        await self._save()
        self._home_changed(mid)

    async def async_set_travel(self, mid: str, zone: str, until: float) -> None:
        now = time.time()
        if not self._zone_ok(zone):
            raise ValueError("not a saved place")
        if not now < until <= now + TRAVEL_MAX_HOURS * 3600 + 60:
            raise ValueError("travel mode lasts from now up to 14 days")
        self._rec_for_change(mid)["travel"] = {"zone": zone, "until": int(until)}
        await self._save()
        self._home_changed(mid)

    async def async_end_travel(self, mid: str) -> None:
        if self._home_rec(mid).pop("travel", None) is not None:
            await self._save()
            self._home_changed(mid)

    async def async_remove_member(self, mid: str, delete_history: bool = True, hide_person: bool = False) -> None:
        if mid in self._removing or mid not in self.members:
            return
        self._removing.add(mid)
        try:
            # Finish any already-started write before deleting the history.
            async with self._point_locks.setdefault(mid, asyncio.Lock()):
                await self._async_remove_member(mid, delete_history, hide_person)
        finally:
            if mid not in self.members:
                self._point_locks.pop(mid, None)
            self._removing.discard(mid)

    def _forget(self, mid: str) -> None:
        """Clear member-specific runtime state, including Find My and crash checks."""
        for part in (self, self.safety, self.findmy):
            for name in getattr(part, "PER_MEMBER", ()):
                seen = getattr(part, name)
                if isinstance(seen, set):
                    seen.discard(mid)
                else:
                    seen.pop(mid, None)

    async def _async_remove_member(self, mid: str, delete_history: bool, hide_person: bool) -> None:
        # A HA person can still have another GPS source after its FL phone is deleted.
        # Keep the HA account and its other trackers intact; only hide it on the FL map.
        if hide_person:
            member = self.members[mid]
            tracker_ids = {f"device_tracker.{DOMAIN}_{mid}"}
            tracker_ids.update(
                st.entity_id for st in self.hass.states.async_all("device_tracker")
                if st.attributes.get("member_id") == mid
                and st.entity_id.startswith(f"device_tracker.{DOMAIN}_")
            )
            people = {
                st.entity_id for st in self.hass.states.async_all("person")
                if tracker_ids.intersection(st.attributes.get("device_trackers") or [])
            }
            if member.get("person"):
                people.add(member["person"])
            # Do not hide a profile still explicitly used by another active member.
            people.difference_update(m.get("person") for key, m in self.members.items() if key != mid)
            self.data["hidden"] = sorted(set(self.data.get("hidden", [])) | people)
        if self.findmy and self.members.get(mid, {}).get("findmy"):
            await self.findmy.async_stop(mid)
        gone = access.member_keys(self, mid) | {f"device_tracker.{DOMAIN}_{mid}"}
        self._app_stop(mid)
        self._zone_sync.pop(mid, None)
        m = self.members.pop(mid)
        gone -= {k for other in self.members for k in access.member_keys(self, other)}
        for perms in self.data.get("access", {}).values():
            if isinstance(perms.get("see"), list):
                perms["see"] = [x for x in perms["see"] if x not in gone]
        self._revoke_web_member(mid)
        webhook.async_unregister(self.hass, m["webhook_id"])
        await self._delete_cloudhook(m["webhook_id"])
        if self.findmy:
            await self.findmy.async_drop_links(mid)
        for token, inv in list(self.data["invites"].items()):
            if inv["member"] == mid:
                await self._drop_invite(token)
        if delete_history:
            await self.hass.async_add_executor_job(self.db.delete_member, mid)
        if self.clans:
            await self.clans.async_member_removed(mid)
        self._forget(mid)
        await self._save()
        self._listen_sources()
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
        reg = dr.async_get(self.hass)
        if dev := reg.async_get_device(identifiers={(DOMAIN, mid)}):
            reg.async_remove_device(dev.id)

    async def async_create_invite(self, mid: str, hours: int = INVITE_HOURS, findmy_backup: bool = False) -> dict[str, Any]:
        """New one-time setup link. Re-inviting also rotates the phone's secret."""
        if getattr(self, "relay_client", None) and not self.relay_client.connected:
            from homeassistant.exceptions import HomeAssistantError
            raise HomeAssistantError("Clan Radar connection is temporarily unavailable. Please try again.")
        m = self.members[mid]
        fm_link = None
        if findmy_backup and self.findmy:
            # Check direct enrollment before rotating an existing OwnTracks key.
            fm_link = await self.findmy.async_create_link(mid, "backup", hours)
        for token, inv in list(self.data["invites"].items()):
            if inv["member"] == mid:
                await self._drop_invite(token)
        if m.get("connected"):
            # New phone / reinstall: issue a fresh secret so the old one stops working.
            webhook.async_unregister(self.hass, m["webhook_id"])
            await self._delete_cloudhook(m["webhook_id"])
            m["webhook_id"] = secrets.token_hex(24)
            m["connected"] = False
            self._register_member_hook(mid, m)
        # A fresh end-to-end key with every link. It travels only in the link's #fragment, which
        # browsers never send to a server, so no relay (Nabu Casa, Cloudflare) ever sees it.
        m["enc_key"] = new_key()
        m.pop("cfg_sent", None)  # the next phone hasn't been sent anything yet
        m["cfg_ver"] = 2  # 0.7.0 setup links (iPhone +follow region); the card suggests a new link for older ones
        m["enc_on"] = False
        # Hosted setup omits saved places; deliver them only after authenticated encryption.
        m["places_due"] = 3 if self.public_url in ("https://clanradar.net", "https://trailvyu.com") else 0
        # The new link imports the current zones; a new phone has different region ids.
        m.pop("zone_ledger", None)
        self._zone_sync.pop(mid, None)
        token = secrets.token_urlsafe(18)
        inv = {"member": mid, "created": int(time.time()), "expires": int(time.time() + hours * 3600), "used": False}
        if fm_link:
            inv["fm"] = fm_link["token"]
        self.data["invites"][token] = inv
        self._register_invite_hook(token)
        await self._save()
        if getattr(self, "relay_client", None):
            await self.relay_client.wait_for_hook(_invite_hook_id(token))
            await self.relay_client.wait_for_hook(m["webhook_id"])
        url = await self.async_public_url(_invite_hook_id(token))
        return {"token": token, "url": f"{url}#k={m['enc_key']}", "expires": inv["expires"], "member": mid, "findmy_url": fm_link["url"] if fm_link else None}

    async def async_revoke_invites(self, mid: str) -> None:
        for token, inv in list(self.data["invites"].items()):
            if inv["member"] == mid:
                await self._drop_invite(token)
        await self._save()

    async def _drop_invite(self, token: str) -> None:
        self.data["invites"].pop(token, None)
        hook = _invite_hook_id(token)
        webhook.async_unregister(self.hass, hook)
        await self._delete_cloudhook(hook)

    @callback
    def _register_member_hook(self, mid: str, m: dict[str, Any]) -> None:
        webhook.async_register(
            self.hass, DOMAIN, f"Clan Radar: {m['name']}", m["webhook_id"],
            self._handle_location_hook, local_only=False, allowed_methods=("POST", "PUT"),
        )

    @callback
    def _register_invite_hook(self, token: str) -> None:
        webhook.async_register(
            self.hass, DOMAIN, "Clan Radar setup link", _invite_hook_id(token),
            self._handle_invite_hook, local_only=False, allowed_methods=("GET", "HEAD"),
        )

    # ---------- setup page ----------
    async def _handle_invite_hook(self, hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
        token = webhook_id.removeprefix("fljoin_")
        inv = self.data["invites"].get(token)
        ua = request.headers.get("User-Agent", "")
        lang = from_accept_language(request.headers.get("Accept-Language"))
        if not inv or inv["expires"] <= time.time() or inv.get("used") or inv["member"] not in self.members:
            return web.Response(text=render_page(None, None, ua, lang=lang), content_type="text/html")
        m = self.members[inv["member"]]
        url = await self.async_public_url(m["webhook_id"])
        cfg = self.owntracks_config(m, url)
        from .trailvyu_relay import via_relay
        if via_relay(request) or self.public_url in ("https://clanradar.net", "https://trailvyu.com"):
            cfg.pop("waypoints", None)
            if not m.get("places_due"):
                m["places_due"] = 3
                await self._save()
        raw = json.dumps(cfg, separators=(",", ":")).encode()
        # OwnTracks wants standard, padded Base64, URL-encoded (+ / = must survive the query string).
        # The page adds the encryption key from the link's #fragment before building its own link.
        link = "owntracks:///config?inline=" + quote(base64.b64encode(raw).decode(), safe="")
        fm_url = None
        # Do not send even the Apple enrollment capability link to the relay.
        if not via_relay(request) and self.public_url not in ("https://trailvyu.com", "https://clanradar.net") and inv.get("fm") and self.findmy and inv["fm"] in self.findmy.links:
            fm_url = await self.findmy.async_link_url(inv["fm"])
        return web.Response(text=render_page(m, link, ua, cfg, lang, fm_url), content_type="text/html")

    def _waypoints(self) -> list[dict[str, Any]]:
        out = []
        for st in self.hass.states.async_all("zone"):
            lat, lon = st.attributes.get("latitude"), st.attributes.get("longitude")
            if lat is None or lon is None or st.attributes.get("passive"):
                continue
            out.append({
                "_type": "waypoint",
                "desc": st.attributes.get("friendly_name", st.entity_id),
                "lat": lat, "lon": lon,
                "rad": int(st.attributes.get("radius", 100)),
                "tst": 1_700_000_000 + (zlib.crc32(st.entity_id.encode()) % 10_000_000),
            })
        # The follow region is placed at home to begin with; OwnTracks re-centres it on the phone.
        out.append({
            "_type": "waypoint",
            "desc": FOLLOW_REGION,
            "lat": self.hass.config.latitude, "lon": self.hass.config.longitude,
            "rad": FOLLOW_RADIUS_M,
            "tst": 1_700_000_000 + (zlib.crc32(FOLLOW_REGION.encode()) % 10_000_000),
        })
        return out

    def _sync_zones(self, m: dict[str, Any]) -> bool:
        """Zone updates go to OwnTracks phones. Encrypted replies are authenticated; phones
        without encryption are included only when the option allows it."""
        if m.get("platform") not in ("ios", "android") or not self.is_owntracks(m):
            return False
        return bool(m.get("enc_on")) or bool(self.entry.options.get(CONF_ZONE_SYNC_UNENCRYPTED, False))

    def _desired_zones(self) -> dict[str, dict[str, Any]] | None:
        """HA zones keyed by their stable waypoint timestamp, or None if two collide."""
        # A partial HA inventory during startup must not be interpreted as deletions.
        states = self.hass.states.async_all("zone")
        if not states or not any(st.entity_id == "zone.home" for st in states):
            return None
        for st in states:
            if st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                return None
            if not st.attributes.get("passive") and any(
                st.attributes.get(k) is None for k in ("latitude", "longitude")
            ):
                return None
        zones: dict[str, dict[str, Any]] = {}
        for w in self._waypoints():
            if w["desc"] == FOLLOW_REGION or w["rad"] <= 0:
                continue
            stamp = str(w["tst"])
            if stamp in zones:
                return None
            zones[stamp] = w
        return zones

    def owntracks_config(self, m: dict[str, Any], url: str) -> dict[str, Any]:
        cfg = {
            "_type": "configuration",
            "mode": 3,                      # HTTP
            "url": url,
            "deviceId": "phone",
            "username": m["id"],
            "tid": m["tid"],
            "auth": False,
            "cmd": True,
            "remoteConfiguration": True,
            "allowRemoteLocation": True,
            "pubExtendedData": True,
            "extendedData": True,
            "ping": 15,
            "autostartOnBoot": True,
            "ignoreStaleLocations": 0,
            "ignoreInaccurateLocations": 0,
            "downgrade": 0,
            "waypoints": self._waypoints(),
            **SIGNIFICANT_CFG,
        }
        return cfg

    # ---------- incoming locations ----------
    async def _handle_location_hook(self, hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
        mid = next((k for k, m in self.members.items() if m["webhook_id"] == webhook_id), None)
        if mid is None:
            return web.json_response([])
        m = self.members[mid]
        try:
            body = await request.json()
        except ValueError:
            return web.json_response([])
        def active():
            return self.members.get(mid) is m and mid not in self._removing and m["webhook_id"] == webhook_id

        if not active():
            return web.json_response([])
        from .trailvyu_relay import encrypted_phone_body, via_relay
        hosted = via_relay(request)
        if hosted and not encrypted_phone_body(body):
            return web.json_response([], status=403)
        msgs = body if isinstance(body, list) else [body]
        key = m.get("enc_key")
        clear: list[Any] = []
        for msg in msgs:
            if not active():
                return web.json_response([])
            if isinstance(msg, dict) and msg.get("_type") == "encrypted":
                if not key:
                    continue
                try:
                    inner = json.loads(decrypt_payload(key, msg.get("data", "")))
                except Exception:  # noqa: BLE001 - wrong key or tampered message
                    _LOGGER.warning("Clan Radar: couldn't decrypt a message for %s (wrong key?)", mid)
                    continue
                if not m.get("enc_on"):
                    m["enc_on"] = True
                    await self._save()
                clear.extend(inner if isinstance(inner, list) else [inner])
            elif m.get("enc_on"):
                # This phone encrypts. Refuse anything unencrypted in its name.
                _LOGGER.warning("Clan Radar: ignored an unencrypted message for %s", mid)
            else:
                clear.append(msg)
        if not active():
            return web.json_response([])
        if hosted and not any(isinstance(msg, dict) for msg in clear):
            return web.json_response([], status=403)
        msgs = clear
        ua = request.headers.get("User-Agent", "")
        if not m.get("platform"):
            m["platform"] = "ios" if ("iOS" in ua or "Darwin" in ua or "CFNetwork" in ua) else ("android" if "ndroid" in ua else None)

        changed = False
        fresh_location = False
        zone_commands: list[dict[str, Any]] = []
        for msg in msgs:
            if not active():
                return web.json_response([])
            if not isinstance(msg, dict):
                continue
            t = msg.get("_type")
            if t == "location" and isinstance(msg.get("tst"), (int, float)) and abs(time.time() - msg["tst"]) < BACKFILL_SECONDS:
                fresh_location = True
            if t in ("location", "transition") and "lat" in msg and "lon" in msg:
                if not self.is_owntracks(m):
                    continue  # someone switched this person to another tracker; the OwnTracks phone is ignored
                if await self._add_point(mid, msg):
                    changed = True
                if not active():
                    return web.json_response([])
                if t == "transition" and msg.get("event") == "leave" and int(time.time()) - int(msg.get("tst") or 0) < BACKFILL_SECONDS:
                    # Leaving a place usually means a trip is starting: go live right away.
                    # The command rides back on this same reply, so iPhones switch instantly.
                    self._set_mode(mid, MODE_MOVE)
            elif t == "waypoints" and self._sync_zones(m) and mid in self._zone_sync:
                ledger = dict(m.get("zone_ledger") or {})
                planner = android_zone_plan if m.get("platform") == "android" else zone_plan
                command = self._zone_sync[mid].receive(msg.get("waypoints"), self._desired_zones(), ledger,
                                                       time.time(), planner)
                if ledger != (m.get("zone_ledger") or {}):
                    m["zone_ledger"] = ledger
                    changed = True
                if command:
                    zone_commands.append(command)
            elif t == "status":
                m["device_status"] = msg
                m["device_status_at"] = int(time.time())
                if not m.get("platform"):
                    m["platform"] = "ios" if "iOS" in msg else ("android" if "android" in msg else None)
                changed = True
        if not active():
            return web.json_response([])
        if not m.get("connected"):
            m["connected"] = True
            for token, inv in list(self.data["invites"].items()):
                if inv["member"] == mid:
                    inv["used"] = True
                    await self._drop_invite(token)
            changed = True
        if changed:
            await self._save()
            async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
        if not active():
            return web.json_response([])
        self._note_behind(mid, msgs)
        self._keep_settings(mid)
        out = self._reply(mid)
        sent = next((c["configuration"] for c in out if c.get("action") == "setConfiguration"), None)
        if sent:
            m["cfg_sent"] = self._cfg_sig(sent)
            self._cfg_at[mid] = time.time()
            await self._save()
            if not active():
                return web.json_response([])
        if key and m.get("enc_on") and m.get("places_due", 0) > 0:
            m["places_due"] -= 1
            out.append({"_type": "cmd", "action": "setWaypoints",
                        "waypoints": {"_type": "waypoints", "waypoints": self._waypoints()}})
            await self._save()
            if not active():
                return web.json_response([])
        elif self._sync_zones(m):
            desired = self._desired_zones()
            if fresh_location and desired is not None and not zone_commands and (desired or m.get("zone_ledger")):
                sync = self._zone_sync.setdefault(mid, ZoneSync())
                sync.zones_changed(json.dumps(desired, sort_keys=True))
                command = sync.request(time.time())
                if command:
                    zone_commands.append(command)
            out.extend(zone_commands)
        # An iPhone looks for that object even when there's nothing to say, and logs an error for a plain [] (#123).
        if key and m.get("enc_on") and (out or m.get("platform") == "ios"):
            # OwnTracks (iOS and the Recorder) expect ONE {"_type":"encrypted"} object here, not a list holding it.
            return web.json_response({"_type": "encrypted", "data": encrypt_payload(key, json.dumps(out, separators=(",", ":")))})
        return web.json_response([] if hosted else out)

    async def _add_point(self, mid: str, msg: dict[str, Any]) -> bool:
        who = self.members.get(mid)
        if who is None or mid in self._removing:
            return False
        async with self._point_locks.setdefault(mid, asyncio.Lock()):
            if self.members.get(mid) is not who or mid in self._removing:
                return False
            return await self._add_point_locked(mid, msg)

    async def _add_point_locked(self, mid: str, msg: dict[str, Any]) -> bool:
        now = int(time.time())
        try:
            tst = int(msg.get("tst") or now)
            p = {
                "tst": tst,
                "lat": float(msg["lat"]), "lon": float(msg["lon"]),
                "acc": _num(msg.get("acc")), "vel": _num(msg.get("vel")),
                "alt": _num(msg.get("alt")), "cog": _num(msg.get("cog")),
                "batt": _int(msg.get("batt")), "bs": _int(msg.get("bs")),
                "conn": msg.get("conn"),
                "trig": msg.get("t") or msg.get("event"),
                "received": now,
                "backfilled": 1 if now - tst > BACKFILL_SECONDS else 0,
            }
        except (TypeError, ValueError):
            return False
        if not await self.hass.async_add_executor_job(self.db.add, mid, p):
            return False
        if mid in self._removing:
            return False
        if p["trig"] not in ("findmy", "tracker"):
            if self.findmy:
                self.findmy.on_owntracks_point(mid, p)
            if not p["backfilled"] or p["tst"] >= (self._ot_seen.get(mid) or {}).get("tst", 0):
                self._ot_seen[mid] = p
            if mid in self._app_active:
                self._app_stop(mid)   # OwnTracks is back: the app can rest again
        prev = self.last.get(mid)
        if prev is None or p["tst"] >= prev["tst"]:
            self.last[mid] = p
            self._stays.setdefault(mid, StayTracker()).add(p, self._stay_zones)
        else:
            self._stays_dirty.add(mid)   # sent late: it may change when they arrived (and its sure readings, spot)
        self._unreachable.pop(mid, None)   # we just heard from it
        self._rechecked.pop(mid, None)
        if not p["backfilled"]:
            recent = self._recent.setdefault(mid, deque(maxlen=RECENT_MAX))
            prev = recent[-1] if recent and recent[-1]["tst"] < p["tst"] else None
            recent.append(p)
            # Crash check needs OwnTracks' frequent reports; other trackers report too seldom for it.
            if self.safety and self.crash_check and self.is_owntracks(self.members[mid]):
                self.safety.on_point(mid, prev, p)
            self._auto_mode(mid, p)
            self._check_driving(mid, p)
        elif p["acc"] is not None and p["acc"] <= GOOD_ACC_M and (p["vel"] or 0) * KMH_TO_MPH < STILL_MPH:
            # Delivered late (no signal for a while): _recent never gets it, but it can still say where they're parked.
            held = self._held_spots.setdefault(mid, [])
            held.append(p)
            held.sort(key=lambda q: q["tst"])
            del held[:-HELD_MAX]
        self._stats_dirty.add(mid)
        return True

    # ---------- driving: live events, sensors, weekly report ----------
    def _check_driving(self, mid: str, p: dict[str, Any]) -> None:
        """Fire clan_radar_driving_event for new speeding / hard braking / rapid acceleration.

        Runs the same detection the weekly report uses (driving.py) over the last ten minutes, so an
        alert and the report always agree. Only live points that just arrived can fire: a batch the
        phone delivers late (after a tunnel, say) still shows up in the report, without a burst of
        stale alerts.
        """
        if time.time() - p["tst"] > 60:
            return
        window = [q for q in self._recent.get(mid, ()) if q["tst"] >= p["tst"] - 600]
        if max((driving.mph(q) or 0 for q in window), default=0) < driving.ACCEL_TO_MPH:
            return  # parked or walking: nothing to score
        last = self._ev_last.setdefault(mid, {})
        m = self.members[mid]
        for e in driving.detect_events(window, self.speeding_mph):
            done = last.get(e["kind"], 0)
            if e["kind"] == "speeding":
                # One alert per episode: an episode that keeps going extends the same one.
                if e["tst"] <= done + driving.SPEEDING_JOIN_S:
                    last["speeding"] = max(done, e["end"])
                    continue
            elif e["end"] <= done:
                continue
            last[e["kind"]] = e["end"]
            self.hass.bus.async_fire(EVENT_DRIVING, {
                "member": mid, "name": m["name"], "person": m.get("person"), **e,
                "threshold_mph": round(self.speeding_mph),
            })
            _LOGGER.info("Driving event for %s: %s", mid, e)

    def speed_mph(self, mid: str) -> float:
        p = self.last.get(mid)
        if not p or time.time() - p["tst"] > 180:
            return 0.0
        return round(self._mph(p), 1)

    def is_driving(self, mid: str) -> bool:
        """Moving at driving speed within the last few minutes (Life360's `driving`)."""
        cutoff = time.time() - STOP_MINUTES * 60
        return any(self._mph(q) >= DRIVING_MPH for q in self._recent.get(mid, ()) if q["tst"] >= cutoff)

    def _weeks(self, count: int) -> list[tuple[int, int]]:
        """(start, end) of the last `count` weeks, Monday 00:00 local, oldest first."""
        today = dt_util.start_of_local_day()
        monday = today - timedelta(days=today.weekday())
        out = []
        for k in range(count - 1, -1, -1):
            s = monday - timedelta(weeks=k)
            out.append((int(s.timestamp()), int((s + timedelta(weeks=1)).timestamp())))
        return out

    def _place(self, pt: dict[str, Any]) -> str | None:
        """Name of the zone a point is in, if any (the card looks up street names itself)."""
        best = None
        for st in self.hass.states.async_all("zone"):
            lat, lon = st.attributes.get("latitude"), st.attributes.get("longitude")
            if lat is None or lon is None:
                continue
            d = _meters(pt, {"lat": lat, "lon": lon})
            if d <= float(st.attributes.get("radius", 100)) and (best is None or d < best[0]):
                best = (d, st.attributes.get("friendly_name", st.entity_id))
        return best[1] if best else None

    async def async_driving_report(self, mid: str, weeks: int = 4) -> dict[str, Any]:
        bounds = self._weeks(weeks)
        now = time.time()
        # A day of lead-in so a drive that started before Monday still has its stop.
        pts = await self.hass.async_add_executor_job(
            self.db.driving_points, mid, bounds[0][0] - 86400, int(now) + 60
        )
        rep = await self.hass.async_add_executor_job(driving.week_report, pts, bounds, now, self.speeding_mph)
        for w in rep:
            for d in w["drives"]:
                d["from_place"] = self._place(d["from"])
                d["to_place"] = self._place(d["to"])
        return {"member": mid, "speeding_mph": round(self.speeding_mph), "weeks": rep, "now": int(now)}

    async def _maybe_week_stats(self, now: float) -> None:
        for mid in list(self._stats_dirty):
            who = self.members.get(mid)
            if who is None or mid in self._removing:
                self._stats_dirty.discard(mid)
                continue
            if now - self._stats_at.get(mid, 0) < STATS_EVERY_SECONDS and mid in self.week_stats:
                continue
            self._stats_dirty.discard(mid)
            self._stats_at[mid] = now
            try:
                rep = await self.async_driving_report(mid, weeks=1)
            except Exception:  # noqa: BLE001 - never let reporting break housekeeping
                _LOGGER.exception("Clan Radar: couldn't work out driving totals for %s", mid)
                continue
            if self.members.get(mid) is not who or mid in self._removing:
                continue
            self.week_stats[mid] = {**rep["weeks"][-1]["totals"], "week_start": rep["weeks"][-1]["start"]}
            async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    # ---------- Move / battery-saver switching ----------
    def _mph(self, p: dict[str, Any] | None) -> float:
        if not p or p.get("vel") is None:
            return 0.0
        return max(0.0, float(p["vel"])) * KMH_TO_MPH

    def _is_moving(self, mid: str) -> bool:
        cutoff = time.time() - STOP_MINUTES * 60
        return any(self._mph(p) >= 5 for p in self._recent.get(mid, ()) if p["tst"] >= cutoff)

    def _auto_mode(self, mid: str, p: dict[str, Any]) -> None:
        m = self.members[mid]
        if self._mph(p) >= self.move_mph:
            self._set_mode(mid, MODE_MOVE)
            return
        if m.get("mode") == MODE_MOVE and self.watch_until.get(mid, 0) < time.time() and not self.in_jam(mid, p["tst"]):
            pts = [q for q in self._recent.get(mid, ()) if q["tst"] >= p["tst"] - STOP_MINUTES * 60]
            # Stopped = barely moved for a few minutes (walking still counts as moving).
            if pts and p["tst"] - pts[0]["tst"] >= (STOP_MINUTES - 1) * 60 and max(
                _meters(pts[0], q) for q in pts
            ) < 75 and all(self._mph(q) < 3 for q in pts):
                self._set_mode(mid, MODE_SIGNIFICANT)

    def _set_mode(self, mid: str, mode: int) -> None:
        m = self.members.get(mid)
        if m is None or m.get("mode") == mode:
            return
        if not self.is_owntracks(m) and mode == MODE_MOVE:
            return  # live mode is an OwnTracks setting; other trackers report at their own pace
        m["mode"] = mode
        self._queue_settings(mid, MOVE_CFG if mode == MODE_MOVE else SIGNIFICANT_CFG)
        self.hass.async_create_task(self._save())

    def _queue_settings(self, mid: str, cfg: dict[str, Any]) -> None:
        q = [c for c in self._pending.get(mid, []) if c.get("action") != "setConfiguration"]
        q.append({"_type": "cmd", "action": "setConfiguration", "configuration": {"_type": "configuration", **cfg}})
        self._pending[mid] = q

    @staticmethod
    def _cfg_sig(cfg: dict[str, Any]) -> str:
        return ",".join(f"{k}={v}" for k, v in sorted(cfg.items()) if k != "_type")

    def _note_behind(self, mid: str, msgs: list[Any]) -> None:
        """Is this phone sending points from a while ago, and were they recorded in live mode (seconds apart)?"""
        stamps = sorted(int(x["tst"]) for x in msgs if isinstance(x, dict) and x.get("_type") == "location"
                        and isinstance(x.get("tst"), (int, float)))
        if not stamps:
            return
        before = self._behind.get(mid, (False, False, 0))[2]
        self._behind[mid] = (time.time() - stamps[-1] > BACKFILL_SECONDS, 0 <= stamps[-1] - before <= 10, stamps[-1])

    def _keep_settings(self, mid: str) -> None:
        """Make sure the phone has the settings it should have now, not only when its mode changes.

        _auto_mode doesn't look at late points, so an iPhone far enough behind never got new settings, kept recording
        too much and stayed behind (#123). This also brings settings changed by an update to every phone.
        """
        m = self.members[mid]
        if not self.is_owntracks(m):
            return
        late, live_points, _tst = self._behind.get(mid, (False, False, 0))
        late = late and m.get("platform") == "ios"
        live = m.get("mode") == MODE_MOVE
        cfg = (CATCH_UP_CFG if late else MOVE_CFG) if live else SIGNIFICANT_CFG
        ignored = late and live_points and time.time() - self._cfg_at.get(mid, 0) > CFG_AGAIN_SECONDS
        if m.get("cfg_sent") != self._cfg_sig(cfg) or ignored:
            self._queue_settings(mid, cfg)

    def watch(self, mid: str, minutes: int = WATCH_DEFAULT_MINUTES) -> None:
        """Someone is watching this person live: high accuracy for a while."""
        self.watch_until[mid] = time.time() + minutes * 60
        self._set_mode(mid, MODE_MOVE)
        q = self._pending.setdefault(mid, [])
        if not any(c.get("action") == "reportLocation" for c in q):
            q.append({"_type": "cmd", "action": "reportLocation"})

    def _reply(self, mid: str) -> list[dict[str, Any]]:
        out = self._pending.pop(mid, [])
        # Share everyone else's latest position so the OwnTracks map shows the family too.
        for other, om in self.members.items():
            if other == mid or other in self._removing or other not in self.last:
                continue
            lp = self.last[other]
            topic = f"owntracks/{other}/phone"
            out.append({"_type": "card", "name": om["name"], "tid": om["tid"], "topic": topic})
            out.append({
                "_type": "location", "topic": topic, "tid": om["tid"],
                "lat": lp["lat"], "lon": lp["lon"], "tst": lp["tst"],
                **({"acc": int(lp["acc"])} if lp.get("acc") is not None else {}),
                **({"vel": int(lp["vel"])} if lp.get("vel") is not None else {}),
                **({"batt": lp["batt"]} if lp.get("batt") is not None else {}),
            })
        return out

    # ---------- where they're staying, and since when (stay.py) ----------
    def _zones(self) -> list[Zone]:
        out = []
        for st in self.hass.states.async_all("zone"):
            a = st.attributes
            if a.get("latitude") is None or a.get("longitude") is None or a.get("passive") or st.state == "unavailable":
                continue
            out.append(Zone(st.entity_id, float(a["latitude"]), float(a["longitude"]), float(a.get("radius", 100))))
        return sorted(out, key=lambda z: z.id)

    async def _refresh_stays(self) -> None:
        """Work stays out again from the saved points where needed: at startup, after late points, when a place changes."""
        zones = self._zones()
        if zones != self._stay_zones:
            self._stay_zones = zones
            self._stays_dirty.update(self.members)
        self._stays_dirty.update(mid for mid in self.last if mid not in self._stays)
        for mid in list(self._stays_dirty):
            self._stays_dirty.discard(mid)
            who = self.members.get(mid)
            if who is None or mid in self._removing:
                self._stays.pop(mid, None)
                continue
            now = int(time.time())

            def _work(mid: str = mid) -> tuple[StayTracker, list[dict[str, Any]]]:
                pts = self.db.driving_points(mid, now - STAY_DAYS * 86400, now + 60)
                tracker = replay(pts, zones)
                # The sure readings of this stay, for the steady parked pin (spot). _recent only has the last
                # 15 minutes after a restart and never has late ones, so a pin could fall back to one rough reading.
                since = tracker.now.since - LOOKBACK_S if tracker.now else None
                held = [q for q in pts if since is not None and q["tst"] >= since and q.get("acc") is not None
                        and q["acc"] <= GOOD_ACC_M and (q.get("vel") or 0) * KMH_TO_MPH < STILL_MPH]
                return tracker, held[-HELD_MAX:]

            tracker, held = await self.hass.async_add_executor_job(_work)
            if self.members.get(mid) is not who or mid in self._removing:
                continue
            self._held_spots[mid] = held
            last = self.last.get(mid)
            if last and (tracker.now is None or last["tst"] > tracker.now.last):
                tracker.add(last, zones)  # came in while we were reading
            self._stays[mid] = tracker

    def stay_since(self, mid: str) -> int | None:
        """When they arrived where they are now."""
        t, p = self._stays.get(mid), self.last.get(mid)
        return t.now.since if t and t.now and p and t.now.last == p["tst"] else None

    def _settled(self, mid: str, p: dict[str, Any]) -> bool:
        """Last heard from staying somewhere, not on the way. A phone that isn't moving has nothing to report, so
        however long it's quiet, they're still there as far as anyone knows."""
        mph = self._mph(p)
        if self.in_zone(p):
            return mph < DRIVING_MPH
        since = self.stay_since(mid)
        return mph < 2 or (mph < 5 and since is not None and p["tst"] - since >= STOP_MINUTES * 60)

    # ---------- status ----------
    def status(self, mid: str) -> dict[str, Any]:
        m = self.members[mid]
        p = self.last.get(mid)
        now = time.time()
        if not p:
            return {"status": STATUS_WAITING, "age": None, "quiet": None, "since": None}
        age = now - p["tst"]
        # Late points still coming in mean it's behind, not lost. Past STALE_MINUTES the position is too old for that.
        silent = now - self._heard_at(m, p) if age <= STALE_MINUTES * 60 else age
        mph = self._mph(p)
        # How long a silence is normal right now. In live mode the phone reports every few seconds,
        # so a couple of missed minutes means it lost signal. While moving in battery-saver mode,
        # iPhones report at most every 5 min and Android every ~2 min.
        live_now = m.get("mode") == MODE_MOVE and not any(
            c.get("action") == "setConfiguration" for c in self._pending.get(mid, [])
        )
        if live_now:
            # Slow or stopped in live mode is normal quiet (the phone only reports after moving), and
            # _maybe_end_drive switches it back to battery-saver after STOP_MINUTES.
            quiet_ok = 120 if mph >= self.move_mph else STOP_MINUTES * 60 + 60
            if mph < self.move_mph and self.in_jam(mid):
                quiet_ok = movement.HOLD_ROAD_S + 60  # standing in traffic: the phone only reports when it moves
        elif mph >= 5:
            quiet_ok = 7 * 60 if m.get("platform") == "ios" else 5 * 60
        else:
            quiet_ok = STALE_MINUTES * 60
        batt, _charging = self.battery(mid)
        lost = STATUS_PHONE_DEAD if batt is not None and batt <= 5 else STATUS_NO_SIGNAL
        has_app = self._companion(m)[0] is not None
        if _location_off(m, p):
            st = STATUS_LOCATION_OFF
        elif (live_now or mph >= 5) and silent > quiet_ok:
            st = lost
        elif mid in self._unreachable:
            st = lost                  # we checked on the phone and it didn't answer
        elif age <= STALE_MINUTES * 60:
            if live_now or (mph >= 2 and age < 120):
                st = STATUS_LIVE if live_now else STATUS_ONLINE
            elif mph < 2 and age > 600:
                st = STATUS_STATIONARY
            else:
                st = STATUS_ONLINE
        elif mph >= 5 or p.get("conn") == "o":
            st = lost
        elif not has_app and age > SILENT_SECONDS:
            st = lost                  # no Home Assistant app to check with: fall back to a long silence
        else:
            st = STATUS_STATIONARY
        # Quiet while staying somewhere: their status stays that place until they're heard moving again.
        # What's up with the phone is still told, as "quiet".
        quiet = None
        if st == lost and self._settled(mid, p):
            quiet, st = lost, STATUS_STATIONARY
        checked = self._checked_at(mid)
        return {"status": st, "age": int(age), "mph": round(mph, 1), "checked": int(checked) if checked else None,
                "quiet": quiet, "since": self.stay_since(mid)}

    def motion(self, mid: str, now: float | None = None) -> str | None:
        """drive, drive_stopped, walk or stop right now, with stop-and-go traffic kept as a drive (movement.py)."""
        now = time.time() if now is None else now
        pts = [q for q in self._recent.get(mid, ()) if q["tst"] >= now - 20 * 60]
        last = self.last.get(mid)
        if last and last["tst"] >= now - 20 * 60 and (not pts or last["tst"] > pts[-1]["tst"]):
            pts.append(last)
        return movement.current(pts, now)

    def in_jam(self, mid: str, now: float | None = None) -> bool:
        """In the car and not moving (traffic, a long light), away from any saved place."""
        p = self.last.get(mid)
        return bool(p) and self.motion(mid, now) == "drive_stopped" and not self.in_zone(p)

    def in_zone(self, p: dict[str, Any]) -> bool:
        try:
            from homeassistant.components.zone import async_active_zone  # noqa: PLC0415

            return async_active_zone(self.hass, p["lat"], p["lon"], p.get("acc") or 0) is not None
        except Exception:  # noqa: BLE001 - zones not loaded yet
            return False

    def spot(self, mid: str) -> dict[str, float] | None:
        """Where they're parked, steadier than the last reading (spots.py). The pin, the address and Home Assistant's
        zone all go by it, so a rough reading near the house never puts them next door."""
        p, since = self.last.get(mid), self.stay_since(mid)
        if not p or since is None or self._mph(p) >= 3:
            return None
        recent = [*self._held_spots.get(mid, ()), *self._recent.get(mid, ())]
        # A rough reading just past a place's edge counts as arriving somewhere new, with nothing sure since. Then
        # the spot from just before still counts, as long as that rough reading could still be there.
        return parked_spot(recent, p, since) or parked_spot(recent, p, since - LOOKBACK_S)

    def pin(self, mid: str) -> dict[str, Any] | None:
        """Where to show them: the parked spot while they're staying somewhere, otherwise the newest reading."""
        p = self.last.get(mid)
        if not p:
            return None
        s = self.spot(mid)
        return s if s else {"lat": p["lat"], "lon": p["lon"], "acc": p.get("acc")}

    def member_info(self, mid: str) -> dict[str, Any]:
        m = self.members[mid]
        p = self.last.get(mid)
        info = {
            "id": mid, "name": m["name"], "tid": m["tid"], "kid": m.get("kid", False),
            "person": m.get("person"), "platform": m.get("platform"),
            "connected": m.get("connected", False), "mode": "move" if m.get("mode") == MODE_MOVE else "battery_saver",
            "watching": self.watch_until.get(mid, 0) > time.time(),
            "invite_pending": any(i["member"] == mid for i in self.data["invites"].values()),
            "encrypted": bool(m.get("enc_on")) and self.is_owntracks(m),
            "source": self.source_of(m),
            "source_kind": m.get("source_kind") or "owntracks",
            "app_backup": m.get("app_backup"),
            "app_backup_active": mid in self._app_active,
            "held": mid in self.held,
            "findmy": self.findmy.info(mid) if self.findmy else None,
            "cfg_ver": m.get("cfg_ver", 1),
            **self.home_info(mid),  # the Home they picked, what counts as Home now (travel mode included), travel
            **self.status(mid),
            "motion": self.motion(mid),
        }
        if p:
            info["last"] = {k: p.get(k) for k in ("tst", "lat", "lon", "acc", "vel", "batt", "bs", "conn", "backfilled")}
            info["spot"] = self.spot(mid)
        return info


def member_device_info(m: dict[str, Any]) -> DeviceInfo:
    """One device per family member's phone, holding its location and battery."""
    return DeviceInfo(
        identifiers={(DOMAIN, m["id"])},
        name=m["name"],
        manufacturer="OwnTracks",
        model="Clan Radar member",
        entry_type=dr.DeviceEntryType.SERVICE,
    )


def valid_card_page(path: Any) -> bool:
    """A path on this Home Assistant (never another site), as the card reports location.pathname."""
    return (
        isinstance(path, str) and 1 < len(path) <= 200 and path.startswith("/") and not path.startswith("//")
        and re.fullmatch(r"/[A-Za-z0-9_\-./%]*", path) is not None and not path.startswith(("/api/", "/auth/"))
    )


# iPhone's location permission when it's off. OwnTracks sends the name; Apple's numbers are accepted too.
_LOCATION_OFF = (1, 2, "kCLAuthorizationStatusRestricted", "kCLAuthorizationStatusDenied")


def _location_off(m: dict[str, Any], p: dict[str, Any]) -> bool:
    """The iPhone said location is turned off, and no newer position has come in since.

    OwnTracks only sends its status when asked, so it never tells us location is back on: a position
    recorded after the status does.
    """
    ds = m.get("device_status")
    ios = ds.get("iOS") if isinstance(ds, dict) else None
    if not isinstance(ios, dict) or ios.get("locationManagerAuthorizationStatus") not in _LOCATION_OFF:
        return False
    return p["tst"] <= m.get("device_status_at", 0)


def _invite_hook_id(token: str) -> str:
    return f"fljoin_{token}"


def _initials(name: str) -> str:
    parts = [w for w in re.split(r"\s+", name.strip()) if w]
    if not parts:
        return "FL"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _meters(a: dict[str, Any], b: dict[str, Any]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))


def _seen(st: State) -> float | None:
    """When the tracker saw them there: Google Maps says so in last_seen, which can be a while ago."""
    seen = st.attributes.get("last_seen")
    if isinstance(seen, str):
        seen = dt_util.parse_datetime(seen)
    if seen is not None and getattr(seen, "tzinfo", None):
        return seen.timestamp()
    return st.last_updated.timestamp() if st.last_updated else None


def _num(v: Any) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _kmh_between(recent: Any, tst: float, lat: float | None, lon: float | None) -> float | None:
    """Speed in km/h from the previous stored fix, or None when it can't be told reliably."""
    if not recent or lat is None or lon is None:
        return None
    q = recent[-1]
    if q.get("lat") is None or q.get("lon") is None:
        return None
    dt = tst - q["tst"]
    if dt < 10 or dt > 15 * 60:
        return None  # too close together for GPS noise to average out, or too far apart to mean anything
    r = math.radians
    a = math.sin(r(lat - q["lat"]) / 2) ** 2 + math.cos(r(q["lat"])) * math.cos(r(lat)) * math.sin(r(lon - q["lon"]) / 2) ** 2
    km = 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))
    if km < 0.03:
        return 0.0
    kmh = km / (dt / 3600)
    return round(kmh, 1) if kmh < 300 else None


def _int(v: Any) -> int | None:
    try:
        return None if v is None else int(v)
    except (TypeError, ValueError):
        return None


def escape(s: str) -> str:
    return html.escape(s, quote=True)
