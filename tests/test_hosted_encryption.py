"""Hosted phone encryption is required before enrollment; browser APIs are separate."""
import base64
import json
import time
from unittest.mock import AsyncMock

from custom_components.family_locator.crypto import decrypt_payload, encrypt_payload, new_key
from custom_components.family_locator.trailvyu_relay import RelayClient, RelayPhoneRequest, encrypted_phone_body
from .test_encrypted_reply import _setup, _Req


def test_hosted_body_requires_only_encrypted_envelopes():
    encrypted = {"_type": "encrypted", "data": "ciphertext"}
    assert encrypted_phone_body(encrypted)
    assert encrypted_phone_body([encrypted, encrypted])
    for payload in (None, [], {}, {"_type": "encrypted"}, [encrypted, {"_type": "location"}]):
        assert not encrypted_phone_body(payload)


async def test_hosted_only_rejects_plaintext_and_bad_cipher_before_enrollment(hass):
    fl = await _setup(hass)
    ann = await fl.async_add_member("EncAnn")
    mid = ann["id"]
    m = fl.members[mid]
    m["enc_key"] = new_key()
    body = {"_type": "location", "lat": 41.1, "lon": -82.1, "tst": int(time.time())}
    for payload in (body, {"_type": "encrypted", "data": "invalid"}):
        response = await fl._handle_location_hook(hass, ann["webhook_id"], RelayPhoneRequest(json.dumps(payload).encode(), {}))
        assert response.status == 403
        assert not m.get("connected")
        assert not m.get("enc_on")
        assert mid not in fl.last
    # Legacy direct access remains compatible.
    response = await fl._handle_location_hook(hass, ann["webhook_id"], _Req(body))
    assert response.status == 200
    assert m.get("connected")


async def test_hosted_setup_omits_waypoints_and_sends_them_encrypted(hass, monkeypatch):
    fl = await _setup(hass)
    ann = await fl.async_add_member("EncAnn")
    m = fl.members[ann["id"]]
    m["enc_key"] = key = new_key()
    token = "fictional-test-invite"
    fl.data["invites"][token] = {"member": ann["id"], "expires": time.time() + 3600, "used": False}
    monkeypatch.setattr(fl, "async_public_url", AsyncMock(return_value="https://example.invalid/api/webhook/test"))
    response = await fl._handle_invite_hook(hass, "fljoin_" + token, RelayPhoneRequest(b"", {}))
    assert '"waypoints"' not in response.text
    assert key not in response.text
    assert m["places_due"] == 3
    body = {"_type": "encrypted", "data": encrypt_payload(key, json.dumps({"_type": "location", "lat": 41.1, "lon": -82.1, "tst": int(time.time())}))}
    response = await fl._handle_location_hook(hass, ann["webhook_id"], RelayPhoneRequest(json.dumps(body).encode(), {}))
    assert response.status == 200
    outer = json.loads(response.text)
    assert outer["_type"] == "encrypted"
    decoded = json.loads(decrypt_payload(key, outer["data"]))
    assert any(x.get("action") == "setWaypoints" for x in decoded)
    assert m["places_due"] == 2


async def test_connector_rejects_plaintext_before_forwarding(hass, monkeypatch):
    fl = await _setup(hass)
    ann = await fl.async_add_member("EncAnn")
    relay = RelayClient(fl, {})
    handler = AsyncMock()
    monkeypatch.setattr(fl, "_handle_location_hook", handler)
    ws = AsyncMock()
    await relay.forward(None, ws, {"id": "test", "hook": ann["webhook_id"], "method": "POST",
                                  "body": base64.b64encode(b'{"_type":"location"}').decode()})
    handler.assert_not_called()
    assert ws.send_json.call_args.args[0]["status"] == 403
