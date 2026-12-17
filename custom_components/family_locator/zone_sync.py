"""Keep Home Assistant zones on OwnTracks iPhones in sync after setup.

The setup link imports the zones once. Afterwards Family Locator asks the phone
for its region inventory (``cmd waypoints``) and sends only the differences
(``cmd setWaypoints``). OwnTracks iOS matches updates and deletions by ``rid``;
a latitude outside the valid range removes exactly that region. Only regions
recorded in the device's ledger are ever changed or removed, so regions the
user created on the phone are left alone. ``clearWaypoints`` is never used.

OwnTracks Android has no rid: a region is identified by its ``tst`` and an
imported region replaces the one with the same ``tst``. It cannot remove a
single region remotely (invalid coordinates are ignored, only clearWaypoints
exists), so on Android places are added and updated but never removed.

Encrypted phones always take part; unencrypted ones only when the
``zone_sync_unencrypted`` option is on.
"""
from __future__ import annotations

import math
import secrets
from typing import Any

FOLLOW_NAME = "+follow"
CHECK_INTERVAL = 6 * 3600   # re-check a confirmed phone this often
RETRY_INTERVAL = 300        # after an unusable or missing answer
RESPONSE_TIMEOUT = 600      # an inventory request older than this is dropped
VERIFY_DELAY = 30           # re-read the inventory after sending changes
MAX_ATTEMPTS = 3


def _number(value: Any) -> bool:
    return type(value) in (int, float) and abs(value) <= 1e15 and math.isfinite(value)


def _valid_position(point: dict[str, Any]) -> bool:
    return (_number(point.get("lat")) and _number(point.get("lon"))
            and -90 <= point["lat"] <= 90 and -180 <= point["lon"] <= 180)


def _is_follow(name: Any) -> bool:
    return isinstance(name, str) and name.startswith("+") and name.endswith("follow")


def zone_plan(inventory: Any, desired: dict[str, dict[str, Any]],
              ledger: dict[str, str]) -> list[dict[str, Any]] | None:
    """Return the waypoint changes, [] when the phone matches, or None if unsafe.

    ``desired`` maps a zone's stable timestamp (as string) to its waypoint.
    ``ledger`` maps that timestamp to the rid on this phone and is updated in place.
    """
    if not isinstance(inventory, list) or len(inventory) > 500:
        return None
    by_id: dict[str, dict[str, Any]] = {}
    by_stamp: dict[str, list[dict[str, Any]]] = {}
    for w in inventory:
        if (not isinstance(w, dict) or w.get("_type") != "waypoint"
                or not isinstance(w.get("desc"), str)
                or not isinstance(w.get("rid"), str) or not w["rid"]
                or len(w["rid"]) > 128 or w["rid"] in by_id
                or not _number(w.get("tst"))
                or int(w["tst"]) != w["tst"]):
            return None
        by_id[w["rid"]] = w
        by_stamp.setdefault(str(int(w["tst"])), []).append(w)

    def equivalent(old: dict[str, Any], new: dict[str, Any]) -> bool:
        return (_valid_position(old) and old["desc"] == new["desc"]
                and old.get("rad") == new["rad"]
                and abs(old["lat"] - new["lat"]) < 1e-6
                and abs(old["lon"] - new["lon"]) < 1e-6)

    changes: list[dict[str, Any]] = []
    used = set(by_id) | set(ledger.values())
    for stamp, new in desired.items():
        if _is_follow(new["desc"]):
            continue
        rid = ledger.get(stamp)
        old = by_id.get(rid) if rid else None
        if old is not None and (_is_follow(old["desc"]) or str(int(old["tst"])) != stamp):
            continue  # the rid now belongs to something else; leave it alone
        if old is None:
            candidates = by_stamp.get(stamp, [])
            if candidates:
                # Adopt a region imported by the setup link only on an exact match.
                if len(candidates) == 1 and equivalent(candidates[0], new):
                    ledger[stamp] = candidates[0]["rid"]
                continue
            # Never duplicate a private region with the same name.
            if any(w["desc"] == new["desc"] for w in inventory):
                continue
            if not rid:
                rid = secrets.token_hex(3)
                while rid in used:
                    rid = secrets.token_hex(3)
                ledger[stamp] = rid
                used.add(rid)
        if old is None or not equivalent(old, new):
            changes.append({**new, "rid": rid})
    for stamp in list(ledger.keys() - desired.keys()):
        old = by_id.get(ledger[stamp])
        if old is None:
            del ledger[stamp]
        elif not _is_follow(old["desc"]) and str(int(old["tst"])) == stamp:
            changes.append({"_type": "waypoint", "desc": old["desc"], "tst": old["tst"],
                            "rid": old["rid"], "lat": 91, "lon": 0, "rad": 0})
    return changes


def android_zone_plan(inventory: Any, desired: dict[str, dict[str, Any]],
                      ledger: dict[str, str]) -> list[dict[str, Any]] | None:
    """Android variant of :func:`zone_plan`: regions are keyed by ``tst``, nothing is removed."""
    if not isinstance(inventory, list) or len(inventory) > 500:
        return None
    by_stamp: dict[str, dict[str, Any]] = {}
    for w in inventory:
        if (not isinstance(w, dict) or w.get("_type") != "waypoint"
                or not isinstance(w.get("desc"), str) or not _number(w.get("tst"))
                or int(w["tst"]) != w["tst"]):
            return None
        stamp = str(int(w["tst"]))
        if stamp in by_stamp:
            return None  # Android keeps tst unique; a duplicate means we misread the list
        by_stamp[stamp] = w

    def equivalent(old: dict[str, Any], new: dict[str, Any]) -> bool:
        return (_valid_position(old) and old["desc"] == new["desc"]
                and old.get("rad") == new["rad"]
                and abs(old["lat"] - new["lat"]) < 1e-6
                and abs(old["lon"] - new["lon"]) < 1e-6)

    changes: list[dict[str, Any]] = []
    for stamp, new in desired.items():
        if _is_follow(new["desc"]):
            continue
        old = by_stamp.get(stamp)
        if old is not None:
            if equivalent(old, new):
                ledger[stamp] = stamp          # imported by the setup link or already updated
            elif stamp in ledger and not _is_follow(old["desc"]):
                changes.append(dict(new))       # same tst replaces it on the phone
            continue
        if any(w["desc"] == new["desc"] for w in inventory):
            continue                            # never duplicate a private region with the same name
        ledger[stamp] = stamp
        changes.append(dict(new))
    for stamp in list(ledger.keys() - desired.keys()):
        if stamp not in by_stamp:
            del ledger[stamp]                   # removed on the phone; forget it
    return changes


class ZoneSync:
    """One bounded inventory request at a time; verify changes before success."""

    def __init__(self) -> None:
        self.requested: float | None = None
        self.next_check = 0.0
        self.state = "pending"
        self.attempts = 0
        self.revision: str | None = None

    def zones_changed(self, revision: str) -> None:
        """HA zones differ from the last ones seen: check on the next report."""
        if self.revision != revision:
            self.revision = revision
            if self.requested is None:
                self.next_check = 0
                self.attempts = 0

    def request(self, now: float) -> dict[str, Any] | None:
        if self.requested is not None:
            if now - self.requested < RESPONSE_TIMEOUT:
                return None
            self.requested = None
            self.state = "unconfirmed"
            self.next_check = now + RETRY_INTERVAL
        if now < self.next_check:
            return None
        self.requested = now
        self.state = "checking"
        return {"_type": "cmd", "action": "waypoints"}

    def receive(self, inventory: Any, desired: dict[str, dict[str, Any]] | None,
                ledger: dict[str, str], now: float, planner=zone_plan) -> dict[str, Any] | None:
        if self.requested is None or now - self.requested >= RESPONSE_TIMEOUT:
            return None  # unsolicited or late inventory
        self.requested = None
        changes = None if desired is None else planner(inventory, desired, ledger)
        if changes is None:
            self.state = "unconfirmed"
            self.next_check = now + RETRY_INTERVAL
            return None
        if not changes:
            self.state = "confirmed"
            self.attempts = 0
            self.next_check = now + CHECK_INTERVAL
            return None
        if self.attempts >= MAX_ATTEMPTS:
            self.state = "unconfirmed"
            self.attempts = 0
            self.next_check = now + CHECK_INTERVAL
            return None
        self.attempts += 1
        self.state = "verifying"
        self.next_check = now + VERIFY_DELAY
        return {"_type": "cmd", "action": "setWaypoints",
                "waypoints": {"_type": "waypoints", "waypoints": changes}}
