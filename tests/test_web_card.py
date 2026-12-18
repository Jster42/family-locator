"""Tests for household web API permission gates, independent of browser."""
import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from custom_components.family_locator.trailvyu_relay import RelayClient

@pytest.mark.asyncio
async def test_web_card_default_denies_and_history_is_separate():
    entry = SimpleNamespace(data={}, options={})
    fl = SimpleNamespace(entry=entry, members={"a": {"name": "A"}}, speeding_mph=70)
    client = RelayClient(fl, {})
    ws = SimpleNamespace(send_json=AsyncMock())
    async def call(kind, **kw):
        await client.web_card(ws, {"id": "a"*32, "type":kind, **kw})
        response = ws.send_json.call_args.args[0]
        return response["status"], json.loads(base64.b64decode(response["body"]))
    assert await call("web_card") == (200, {"enabled":False,"history":False,"members":[],"speeding_mph":70,"private_mode":False})
    assert (await call("web_track", member="a"))[0] == 403
    entry.options = {"private_mode":True}
    assert (await call("web_card"))[1]["private_mode"] is True
    entry.options = {"web_view_members":["a"],"web_view_history":False,"private_mode":True}
    assert (await call("web_driving",member="a"))[0] == 403
    entry.options["web_view_history"] = True
    assert (await call("web_track",member="b"))[0] == 403
    assert (await call("web_track",member="a",start=0,end=9999999999))[0] == 400

@pytest.mark.asyncio
async def test_web_card_arrival_and_quiet_only_for_shared_members():
    entry = SimpleNamespace(data={}, options={"web_view_members": ["a"]})
    info = {"name": "A", "tid": "AA", "status": "stationary",
            "quiet": "no_signal", "since": 1700000000,
            "mode": "battery_saver", "connected": True}
    fl = SimpleNamespace(entry=entry, members={"a": {}, "b": {}}, speeding_mph=70,
                         last={}, member_info=lambda mid: info,
                         battery=lambda mid: (50, False))
    ws = SimpleNamespace(send_json=AsyncMock())
    await RelayClient(fl, {}).web_card(ws, {"id": "a"*32, "type": "web_card"})
    response = ws.send_json.call_args.args[0]
    assert response["status"] == 200
    result = json.loads(base64.b64decode(response["body"]))
    assert [m["id"] for m in result["members"]] == ["a"]
    assert result["members"][0]["since"] == 1700000000
    assert result["members"][0]["quiet"] == "no_signal"
    assert result["history"] is False


@pytest.mark.asyncio
async def test_web_card_does_not_share_removing_or_replaced_member():
    entry = SimpleNamespace(data={}, options={"web_view_all_members": True, "web_view_history": True})
    fl = SimpleNamespace(entry=entry, members={"a": {"name": "A"}}, speeding_mph=70,
                         _removing={"a"})
    client = RelayClient(fl, {})
    ws = SimpleNamespace(send_json=AsyncMock())
    await client.web_card(ws, {"id": "a"*32, "type": "web_card"})
    response = ws.send_json.call_args.args[0]
    assert json.loads(base64.b64decode(response["body"]))["members"] == []
    await client.web_snapshot(ws, {"id": "a"*32})
    response = ws.send_json.call_args.args[0]
    assert json.loads(base64.b64decode(response["body"]))["members"] == []

    fl._removing.clear()

    async def replace(mid, weeks):
        fl.members[mid] = {"name": "New A"}
        return {"old_private_report": True}

    fl.async_driving_report = replace
    await client.web_card(ws, {"id": "a"*32, "type": "web_driving", "member": "a"})
    response = ws.send_json.call_args.args[0]
    assert response["status"] == 403
    assert "old_private_report" not in json.loads(base64.b64decode(response["body"]))
