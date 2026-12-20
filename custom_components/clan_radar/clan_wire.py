"""What two Home Assistants say to each other about a clan, with nothing about the network in it.

A clan can hold people from different homes. Each home sends the other the people it shares and their
locations as encrypted JSON to a webhook. This file makes the ids and links, seals and opens the messages,
and cleans everything that comes in: nothing from another home is trusted as it arrives.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import time
import unicodedata
from urllib.parse import urlsplit

from .crypto import decrypt_payload, encrypt_payload, new_key

MAX_BYTES = 262144
RID_RE = re.compile(r"clan_[a-f0-9]{12}")
POINT_FIELDS = ("tst", "lat", "lon", "acc", "vel", "alt", "cog", "batt", "bs", "conn", "trig", "backfilled")
STATUSES = {"waiting_for_phone", "live", "online", "stationary", "no_signal", "phone_dead", "location_off"}
MOTIONS = {"drive", "drive_stopped", "walk", "stop"}

_URL_RE = re.compile(r"https?://[^\s<>\"']+")
_SECRET_RE = re.compile(r"[A-Za-z0-9]{32}")
_TRIG_RE = re.compile(r"[A-Za-z0-9_]{1,16}")
_OLDEST = 946684800  # 2000-01-01


def new_hook_id() -> str:
    """48 lowercase hex, the same shape as a phone's webhook, so the clanradar.net relay can pass it on."""
    return secrets.token_hex(24)


def new_rid() -> str:
    return "clan_" + secrets.token_hex(6)


def new_secret() -> str:
    return new_key()


def invite_link(hook_url: str, secret: str) -> str:
    """The key is after #, which a browser never sends to a server."""
    return f"{hook_url}#k={secret}"


def parse_invite_link(text: str) -> tuple[str, str]:
    """(url, secret) from a pasted invite, even with other words around it. ValueError("not_a_clan_link") otherwise.

    The address is whatever reaches the other home's webhook: its own address (/api/webhook/...), a Nabu Casa cloudhook
    (https://hooks.nabu.casa/...) or the clanradar.net relay. What makes it a clan link is the key after "#k=".
    """
    for m in _URL_RE.finditer(text if isinstance(text, str) else ""):
        raw = m.group(0).rstrip(").,;:!?")
        url, sep, frag = raw.partition("#")
        parts = urlsplit(url)
        if sep and frag.startswith("k=") and _SECRET_RE.fullmatch(frag[2:]) and parts.hostname and len(url) <= 500 \
                and parts.scheme in ("https", "http") and not parts.username and not parts.password:
            return url, frag[2:]
    raise ValueError("not_a_clan_link")


def seal(key: str, obj: dict) -> str:
    data = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    if len(data.encode("utf-8")) > MAX_BYTES:
        raise ValueError("too_big")
    return encrypt_payload(key, data)


def unseal(key: str, text: str) -> dict:
    if not isinstance(text, str) or len(text) > MAX_BYTES * 2:
        raise ValueError("bad")
    try:
        obj = json.loads(decrypt_payload(key, text))
    except Exception as err:  # noqa: BLE001 - a wrong key, a cut message and bad JSON all mean the same
        raise ValueError("bad") from err
    if not isinstance(obj, dict):
        raise ValueError("bad")
    return obj


def _num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _text(v: object, most: int) -> str | None:
    if not isinstance(v, str):
        return None
    s = "".join(ch for ch in v if not unicodedata.category(ch).startswith("C")).strip()
    return s[:most].strip() or None


def clean_name(v: object) -> str | None:
    return _text(v, 60)


def clean_person(d: object) -> dict | None:
    if not isinstance(d, dict):
        return None
    rid, name = d.get("rid"), clean_name(d.get("name"))
    if not isinstance(rid, str) or not RID_RE.fullmatch(rid) or name is None:
        return None
    return {"rid": rid, "name": name, "kid": d.get("kid") is True}


def clean_point(d: object, now: float | None = None) -> dict | None:
    if not isinstance(d, dict):
        return None
    now = time.time() if now is None else now
    tst, lat, lon = d.get("tst"), d.get("lat"), d.get("lon")
    if not (_int(tst) and _OLDEST <= tst <= now + 600):
        return None
    if not (_num(lat) and -90 <= lat <= 90 and _num(lon) and -180 <= lon <= 180):
        return None

    def opt(key: str, low: float, high: float) -> float | None:
        v = d.get(key)
        return v if _num(v) and low <= v <= high else None

    batt, bs, conn, trig = d.get("batt"), d.get("bs"), d.get("conn"), d.get("trig")
    return {
        "tst": tst, "lat": lat, "lon": lon,
        "acc": opt("acc", 0, 100000), "vel": opt("vel", -1, 2000), "alt": opt("alt", -2000, 20000), "cog": opt("cog", 0, 360),
        "batt": batt if _int(batt) and 0 <= batt <= 100 else None,
        "bs": bs if _int(bs) and 0 <= bs <= 3 else None,
        "conn": conn if conn in ("w", "m", "o") else None,
        "trig": trig if isinstance(trig, str) and _TRIG_RE.fullmatch(trig) else None,
        "backfilled": 1 if d.get("backfilled") in (1, True) else 0,
    }


def clean_snap(d: object) -> dict:
    d = d if isinstance(d, dict) else {}
    now = time.time()
    since, dhm, dhn, pin = d.get("since"), d.get("drive_home_miles"), d.get("drive_home_minutes"), d.get("pin")
    place = _text(d.get("place"), 80) or "not_home"
    out_pin = None
    if isinstance(pin, dict):
        la, lo, ac = pin.get("lat"), pin.get("lon"), pin.get("acc")
        if _num(la) and -90 <= la <= 90 and _num(lo) and -180 <= lo <= 180:
            out_pin = {"lat": la, "lon": lo, "acc": ac if _num(ac) and 0 <= ac <= 100000 else None}
    return {
        "status": d.get("status") if d.get("status") in STATUSES else None,
        "motion": d.get("motion") if d.get("motion") in MOTIONS else None,
        "quiet": d.get("quiet") if d.get("quiet") in ("no_signal", "phone_dead") else None,
        "since": since if _int(since) and _OLDEST <= since <= now + 600 else None,
        "place": place,
        "charging": d.get("charging") if isinstance(d.get("charging"), bool) else None,
        "drive_home_miles": round(float(dhm), 1) if _num(dhm) and 0 <= dhm <= 5000 else None,
        "drive_home_minutes": int(round(float(dhn))) if _num(dhn) and 0 <= dhn <= 10000 else None,
        "pin": out_pin,
    }
