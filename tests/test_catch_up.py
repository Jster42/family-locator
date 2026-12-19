"""An iPhone that's minutes behind gets settings that let it catch up (#123)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import time

import pytest

from custom_components.clan_radar import hub
from custom_components.clan_radar.const import MODE_MOVE, MODE_SIGNIFICANT
from custom_components.clan_radar.crypto import decrypt_payload, encrypt_payload, new_key

from .test_encrypted_reply import _setup

IOS, ANDROID = "OwnTracks/27.1.2 CFNetwork/3900 Darwin/27.1.0", "Owntracks-Android/gms/420600000"
OLD = {"locatorInterval": 5, "locatorDisplacement": 15}  # what phones were told before 0.8.20


class _Req:
    def __init__(self, body, ua):
        self._body, self.headers = body, {"User-Agent": ua}

    async def json(self):
        return self._body


class Phone:
    """Sends one point per request, oldest first, and does what the encrypted reply says."""

    def __init__(self, hass, fl, m, ua=IOS):
        self.hass, self.fl, self.m, self.ua = hass, fl, m, ua
        self.cfg, self.queue, self.last = dict(OLD), [], 0.0
        self.got = []

    def record(self, now, mps):
        c = self.cfg
        if now - self.last >= min(c["locatorInterval"], max(1, c["locatorDisplacement"] / max(mps, 0.01))):
            self.last = now
            self.queue.append(int(now))

    async def send(self, tst=None, kmh=100):
        tst = self.queue.pop(0) if tst is None else tst
        key = self.fl.members[self.m]["enc_key"]
        loc = {"_type": "location", "lat": 41 + (tst % 86400) * 0.0002, "lon": -82.0, "tst": tst, "acc": 5, "vel": kmh}
        body = {"_type": "encrypted", "data": encrypt_payload(key, json.dumps(loc))}
        r = await self.fl._handle_location_hook(self.hass, self.fl.members[self.m]["webhook_id"], _Req(body, self.ua))
        reply = json.loads(r.text)
        msgs = json.loads(decrypt_payload(key, reply["data"])) if isinstance(reply, dict) else reply
        for c in msgs:
            if c.get("action") == "setConfiguration":
                self.got.append(c["configuration"])
                self.cfg.update({k: v for k, v in c["configuration"].items() if k != "_type"})
        return reply


@pytest.fixture
async def phone(hass, monkeypatch):
    fl = await _setup(hass)

    async def no_lookup(*_a, **_k):
        return None

    monkeypatch.setattr(fl, "_drive_home", no_lookup)  # nothing here may go online
    m = await fl.async_add_member("EncAnn")
    await hass.async_add_executor_job(fl.db.delete_member, m["id"])
    fl.members[m["id"]]["enc_key"] = new_key()  # comes with a setup link
    return Phone(hass, fl, m["id"])


async def test_a_phone_thats_far_behind_catches_up_while_driving(hass, phone, freezer):
    """25 m/s (55 mph), already over 6 minutes behind, live mode set by a version from before the fix."""
    phone.fl.members[phone.m]["mode"] = MODE_MOVE
    start = time.time()
    phone.queue = [int(start - 400 + i) for i in range(400)]
    lag = []
    for s in range(900):
        freezer.move_to(datetime.fromtimestamp(start + s, timezone.utc))
        phone.record(start + s, 25)
        if phone.queue:
            lag.append(start + s - phone.queue[0])
            await phone.send()
    assert lag[0] > 390 and lag[-1] < 10  # minutes behind, then live
    assert [c["locatorInterval"] for c in phone.got] == [15, 2]  # calmer while behind, the normal live setting after


async def test_the_old_behaviour_never_caught_up(hass, phone, freezer, monkeypatch):
    monkeypatch.setattr(phone.fl, "_keep_settings", lambda mid: None)
    phone.fl.members[phone.m]["mode"] = MODE_MOVE
    start = time.time()
    phone.queue = [int(start - 400 + i) for i in range(400)]
    for s in range(300):
        freezer.move_to(datetime.fromtimestamp(start + s, timezone.utc))
        phone.record(start + s, 25)
        await phone.send()
    assert phone.got == [] and time.time() - phone.queue[0] > 390


async def test_settings_are_sent_once_not_every_time(phone):
    now = int(time.time())
    for i in range(5):
        await phone.send(now - 20 + i, kmh=0)
    assert len(phone.got) == 1 and phone.got[0]["monitoring"] == MODE_SIGNIFICANT


async def test_android_keeps_its_normal_live_settings_when_late(phone):
    phone.ua = ANDROID
    phone.fl.members[phone.m]["mode"] = MODE_MOVE
    await phone.send(int(time.time()) - 900)
    assert phone.got[-1]["locatorInterval"] == hub.MOVE_CFG["locatorInterval"]


async def test_an_iphone_gets_an_encrypted_empty_reply(phone):
    """A plain [] made OwnTracks log "Object type is not allowed" every time, though nothing was wrong."""
    now = int(time.time())
    await phone.send(now - 10, kmh=0)
    reply = await phone.send(now - 5, kmh=0)
    assert reply["_type"] == "encrypted"
    assert json.loads(decrypt_payload(phone.fl.members[phone.m]["enc_key"], reply["data"])) == []


async def test_a_new_phone_is_sent_its_settings_again(phone):
    await phone.send(int(time.time()), kmh=0)
    assert phone.fl.members[phone.m]["cfg_sent"]
    phone.hass.config.external_url = "https://ha.example.com"
    await phone.fl.async_create_invite(phone.m)
    assert "cfg_sent" not in phone.fl.members[phone.m]
