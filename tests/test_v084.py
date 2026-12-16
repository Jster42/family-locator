"""0.8.4: an iPhone that says location is turned off shows "Location off", until a newer position arrives."""

from __future__ import annotations

import json
import time

import pytest

from custom_components.family_locator.const import STATUS_LOCATION_OFF
from custom_components.family_locator.crypto import encrypt_payload, new_key
from tests.test_encrypted_reply import _Req, _setup


async def _send(hass, fl, m, *msgs):
    """Deliver messages the way an encrypting iPhone does."""
    body = {"_type": "encrypted", "data": encrypt_payload(m["enc_key"], json.dumps(list(msgs)))}
    await fl._handle_location_hook(hass, m["webhook_id"], _Req(body))


async def _member(hass, fl):
    m = await fl.async_add_member("EncAnn")
    m["enc_key"] = new_key()
    return m


def _status(value):
    return {"_type": "status", "iOS": {"locationManagerAuthorizationStatus": value}}


def _loc(tst):
    return {"_type": "location", "lat": 41.0, "lon": -82.0, "tst": tst}


@pytest.mark.parametrize("value", ["kCLAuthorizationStatusDenied", "kCLAuthorizationStatusRestricted", 1, 2])
async def test_location_off_shows_and_clears(hass, value):
    fl = await _setup(hass)
    m = await _member(hass, fl)
    now = int(time.time())
    await _send(hass, fl, m, _loc(now - 60))
    await _send(hass, fl, m, _status(value))
    assert fl.status(m["id"])["status"] == STATUS_LOCATION_OFF
    await _send(hass, fl, m, _loc(now - 30))  # saved up from before it was turned off: still off
    assert fl.status(m["id"])["status"] == STATUS_LOCATION_OFF
    await _send(hass, fl, m, _loc(now + 5))   # located again
    assert fl.status(m["id"])["status"] != STATUS_LOCATION_OFF


@pytest.mark.parametrize("value", ["kCLAuthorizationStatusAuthorizedAlways", "kCLAuthorizationStatusAuthorizedWhenInUse", 3, 4, None])
async def test_allowed_location_is_not_off(hass, value):
    fl = await _setup(hass)
    m = await _member(hass, fl)
    await _send(hass, fl, m, _loc(int(time.time()) - 60), _status(value))
    assert fl.status(m["id"])["status"] != STATUS_LOCATION_OFF
