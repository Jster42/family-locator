"""Native optional hosted connection client for Clan Radar."""
import asyncio
import base64
import json
import math
import logging
import re
import time
from contextlib import suppress
from homeassistant.exceptions import HomeAssistantError
import aiohttp

_LOGGER = logging.getLogger(__name__)
MAX = 65536

class RelayClient:
    def __init__(self, fl, cfg):
        self.fl = fl
        self.cfg = cfg
        self.task = None
        self.connected = False
        self.acknowledged = set()

    async def wait_for_hook(self, hook):
        for _ in range(100):
            if self.connected and hook in self.acknowledged:
                return
            await asyncio.sleep(0.1)
        raise HomeAssistantError("Clan Radar could not prepare your setup link. Check your internet connection and try again.")

    def hooks(self):
        now = time.time()
        return {m["webhook_id"] for m in self.fl.members.values() if re.fullmatch(r"[a-f0-9]{48}", m.get("webhook_id", ""))} | {
            "fljoin_" + token for token, inv in self.fl.data["invites"].items()
            if re.fullmatch(r"[A-Za-z0-9_-]{24}", token) and inv["expires"] > now and not inv.get("used") and inv["member"] in self.fl.members
        } | (self.fl.clans.hooks() if self.fl.clans else set())

    async def stop(self):
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task

    async def run(self):
        delay = 1
        endpoints = (self.cfg['tunnel_url'], self.cfg.get('fallback_tunnel_url', self.cfg['tunnel_url']))
        endpoint_index = 0
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12), cookie_jar=aiohttp.DummyCookieJar()) as session:
            while True:
                endpoint = endpoints[endpoint_index]
                synchronized = False
                try:
                    async with session.ws_connect(endpoint, headers={"Authorization": "Bearer " + self.cfg["tunnel_token"]}, heartbeat=20, max_msg_size=MAX*4) as ws:
                        last = None
                        delay = 1
                        while not ws.closed:
                            hooks = self.hooks()
                            if hooks != last:
                                await ws.send_json({"type": "sync_hooks", "hooks": sorted(hooks)})
                                last = hooks
                            try:
                                msg = await ws.receive(timeout=1)
                            except asyncio.TimeoutError:
                                continue
                            if msg.type != aiohttp.WSMsgType.TEXT:
                                if msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                                    break
                                continue
                            req = json.loads(msg.data)
                            if not isinstance(req, dict):
                                continue  # a non-object frame must not crash the whole connection (#122)
                            if req.get("type") == "sync_ack":
                                self.connected = bool(req.get("ok"))
                                synchronized = synchronized or self.connected
                                self.acknowledged = last if self.connected else set()
                                if not self.connected:
                                    _LOGGER.warning("Clan Radar connection rejected webhook synchronization")
                                    break
                                continue
                            if req.get("type") == "web_snapshot":
                                await self.web_snapshot(ws, req)
                            elif req.get("type") in ("web_card", "web_track", "web_driving"):
                                await self.web_card(ws, req)
                            else:
                                await self.forward(session, ws, req)
                except (aiohttp.ClientError, OSError, ValueError, KeyError, asyncio.TimeoutError) as exc:
                    _LOGGER.warning("Clan Radar connection to %s failed (%s, HTTP status %s); reconnecting", "clanradar.net" if endpoint_index == 0 else "trailvyu.com", type(exc).__name__, getattr(exc, "status", None))
                finally:
                    self.connected = False
                    self.acknowledged = set()
                if not synchronized:
                    endpoint_index = (endpoint_index + 1) % len(endpoints)
                await asyncio.sleep(delay)
                delay = min(30, delay * 2)

    async def web_snapshot(self, ws, req):
        """Read-only household view; explicit HA admin allowlist, no arbitrary HA commands."""
        request_id = req.get("id")
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-f0-9]{32}", request_id):
            return
        settings = {**self.fl.entry.data, **self.fl.entry.options}
        selected = web_members(settings, self.fl.members) - getattr(self.fl, "_removing", set())
        members = []
        for mid, member in self.fl.members.items():
            if mid not in selected:
                continue
            point = shown_point(self.fl, mid)
            def number(key, low, high):
                value = point.get(key)
                return value if isinstance(value, (int, float)) and math.isfinite(value) and low <= value <= high else None
            members.append({"id": mid, "name": member["name"][:80],
                            "lat": number("lat", -90, 90), "lon": number("lon", -180, 180),
                            "timestamp": number("tst", 0, 4102444800),
                            "battery": number("batt", 0, 100), "speed_kmh": number("vel", 0, 500)})
        data = json.dumps({"enabled": bool(selected), "members": members}, allow_nan=False).encode()
        if len(data) > MAX:
            status, data = 413, b'{"error":"Too many members"}'
        else:
            status = 200
        await ws.send_json({"id": request_id, "status": status, "body": base64.b64encode(data).decode(), "content_type": "application/json"})

    async def web_card(self, ws, req):
        """Narrow read-only API. No HA authentication tokens or generic HA API forwarding."""
        rid = req.get("id")
        if not isinstance(rid, str) or not re.fullmatch(r"[a-f0-9]{32}", rid):
            return
        def permissions():
            settings = {**self.fl.entry.data, **self.fl.entry.options}
            selected = web_members(settings, self.fl.members) - getattr(self.fl, "_removing", set())
            return selected, settings.get("web_view_history") is True

        selected, history = permissions()
        status, result = 200, {}
        kind = req.get("type")
        mid = req.get("member")
        # Member ids may be reused after deletion. A late response must belong to the original person.
        who = self.fl.members.get(mid) if isinstance(mid, str) else None
        try:
            if kind == "web_card":
                members = []
                for member_id in sorted(selected):
                    info = self.fl.member_info(member_id)
                    point = shown_point(self.fl, member_id)
                    def num(key, low, high):
                        v = point.get(key)
                        return v if isinstance(v, (int, float)) and math.isfinite(v) and low <= v <= high else None
                    batt, charging = self.fl.battery(member_id)
                    since = info.get("since")
                    quiet = info.get("quiet")
                    members.append({
                        "id": member_id, "name": str(info["name"])[:80], "tid": str(info["tid"])[:8],
                        "kid": bool(info.get("kid")), "status": info["status"], "motion": info.get("motion"),
                        "since": since if type(since) is int and 0 <= since <= 4102444800 else None,
                        "quiet": quiet if quiet in ("no_signal", "phone_dead") else None,
                        "mode": info["mode"], "connected": bool(info["connected"]), "platform": info.get("platform"),
                        "source": info.get("source"), "source_kind": info.get("source_kind"),
                        "lat": num("lat", -90, 90), "lon": num("lon", -180, 180),
                        "timestamp": num("tst", 0, 4102444800), "accuracy": num("acc", 0, 100000),
                        "battery": batt if isinstance(batt, (int, float)) and math.isfinite(batt) and 0 <= batt <= 100 else None,
                        "charging": bool(charging), "speed_kmh": num("vel", 0, 500),
                        "heading": num("cog", 0, 360), "checked": info.get("checked"),
                    })
                result = {"enabled": bool(selected), "history": history, "members": members,
                          "speeding_mph": round(self.fl.speeding_mph),
                          "private_mode": bool(self.fl.entry.options.get("private_mode", False))}
            elif not history or not isinstance(mid, str) or mid not in selected:
                status, result = 403, {"error": "History is not enabled for this member"}
            elif kind == "web_track":
                from .db import FIELDS
                now = int(time.time())
                start, end = req.get("start"), req.get("end", now + 60)
                if type(start) is not int or type(end) is not int or not (0 <= start <= end <= now + 120) or end - start > 31 * 86400:
                    status, result = 400, {"error": "Choose a history range of up to 31 days"}
                else:
                    rows = await self.fl.hass.async_add_executor_job(self.fl.db.track, mid, start, end, 401)
                    result = {"fields": list(FIELDS), "points": rows[:400], "more": len(rows) > 400,
                              "next_start": int(rows[399][0]) + 1 if len(rows) > 400 else None}
            elif kind == "web_driving":
                weeks = req.get("weeks", 4)
                if type(weeks) is not int or not 1 <= weeks <= 4:
                    status, result = 400, {"error": "Choose 1–4 weeks"}
                else:
                    result = await self.fl.async_driving_report(mid, weeks)
            else:
                status, result = 400, {"error": "Unsupported request"}
            # Recheck after database awaits; do not return data after revocation.
            if kind != "web_card" and status == 200:
                allowed, enabled = permissions()
                if not enabled or mid not in allowed or self.fl.members.get(mid) is not who:
                    status, result = 403, {"error": "History access was revoked"}
            data = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
            if len(data) > MAX:
                status, data = 413, b'{"error":"Response too large; choose a shorter range"}'
        except Exception:
            status, data = 503, b'{"error":"Clan Radar could not load this view"}'
        await ws.send_json({"id": rid, "status": status, "body": base64.b64encode(data).decode(), "content_type": "application/json"})

    async def forward(self, session, ws, req):
        """Dispatch only known phone/setup hooks; browser requests use web_card separately."""
        status, body, ct = 403, b"", "text/plain"
        hook = req.get("hook", "")
        method = req.get("method")
        clans = self.fl.clans
        clan_kind = clans.hook_kind(hook) if clans and isinstance(hook, str) else None
        allowed = {"invite": ("GET", "HEAD", "POST"), "link": ("POST",)}.get(clan_kind) or (
            ("GET", "HEAD") if isinstance(hook, str) and hook.startswith("fljoin_") else ("POST", "PUT"))
        if isinstance(hook, str) and hook in self.hooks() and method in allowed:
            try:
                payload = base64.b64decode(req.get("body", ""), validate=True)
                if len(payload) > MAX:
                    raise ValueError("payload limit")
                request = RelayPhoneRequest(payload, {
                    "Content-Type": req.get("content_type") or "",
                    "User-Agent": req.get("user_agent") or "",
                    "Accept-Language": req.get("accept_language") or "",
                }, method)
                if clan_kind:
                    # A clan's own message to or from another home: sealed with that link's key, not a phone's.
                    response = await clans.handle(hook, request)
                elif hook.startswith("fljoin_"):
                    response = await self.fl._handle_invite_hook(self.fl.hass, hook, request)
                elif not encrypted_phone_body(await request.json()):
                    # Reject plaintext before it can reach the location handler or storage.
                    status, ct, body = 403, "application/json", b"[]"
                    _LOGGER.warning("Clan Radar rejected an unencrypted hosted phone report; reconnect the phone with a new setup link")
                    response = None
                else:
                    response = await self.fl._handle_location_hook(self.fl.hass, hook, request)
                if response is not None:
                    status, ct = response.status, response.content_type
                    body = response.body or b""
                    if len(body) > MAX:
                        raise ValueError("response limit")
                    if method == "HEAD":
                        body = b""
            except (ValueError, TypeError, KeyError, UnicodeError):
                status, body = 400, b""
            except Exception:  # Do not log request data or credentials.
                status, body = 502, b""
                _LOGGER.warning("Clan Radar could not answer a hosted phone")
        await ws.send_json({"id": req["id"], "status": status, "body": base64.b64encode(body).decode(), "content_type": ct})


class RelayPhoneRequest:
    """Internal-only request marker, not a header supplied by a phone."""

    def __init__(self, body, headers, method="POST"):
        self._body = body
        self.headers = headers
        self.method = method

    async def json(self):
        return json.loads(self._body)


def via_relay(request):
    return isinstance(request, RelayPhoneRequest)


def encrypted_phone_body(body):
    messages = body if isinstance(body, list) else [body]
    return bool(messages) and all(
        isinstance(message, dict) and message.get("_type") == "encrypted"
        and isinstance(message.get("data"), str) and bool(message["data"])
        for message in messages
    )


RELAY_ORIGIN = "https://clanradar.net"
CONF_RELAY_ENABLED = "relay_enabled"
CONF_RELAY_ID = "relay_installation_id"
CONF_RELAY_TOKEN = "relay_token"

def start_relay(fl):
    settings = {**fl.entry.data, **fl.entry.options}
    if not settings.get(CONF_RELAY_ENABLED):
        return None
    installation = settings.get(CONF_RELAY_ID, "")
    token = settings.get(CONF_RELAY_TOKEN, "")
    if not re.fullmatch(r"ha-[a-f0-9]{24}", installation) or not re.fullmatch(r"[a-f0-9]{64}", token):
        _LOGGER.error("Invalid relay credentials; relay disabled")
        return None
    client = RelayClient(fl, {
        "tunnel_url": "wss://clanradar.net/relay/v1/connect/" + installation,
        "fallback_tunnel_url": "wss://trailvyu.com/relay/v1/connect/" + installation,
        "tunnel_token": token,
        "ha_url": f"http://127.0.0.1:{fl.hass.config.api.port if fl.hass.config.api else 8123}",
    })
    client.task = fl.entry.async_create_background_task(fl.hass, client.run(), "clan_radar_relay")
    return client


def shown_point(fl, mid):
    """The newest reading, placed where the map shows them (the steady parked spot, hub.pin)."""
    point = fl.last.get(mid) or {}
    pin = fl.pin(mid) if point and hasattr(fl, "pin") else None
    return {**point, **pin} if pin else point


def web_members(settings, members):
    """All-member sharing is explicit; otherwise preserve the existing allowlist."""
    if settings.get('web_view_all_members') is True:
        return set(members)
    selected = settings.get('web_view_members', [])
    return set(selected) & set(members) if isinstance(selected, list) else set()
