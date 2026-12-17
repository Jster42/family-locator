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
    assert await call("web_card") == (200, {"enabled":False,"history":False,"members":[],"speeding_mph":70})
    assert (await call("web_track", member="a"))[0] == 403
    entry.options = {"web_view_members":["a"],"web_view_history":False}
    assert (await call("web_driving",member="a"))[0] == 403
    entry.options["web_view_history"] = True
    assert (await call("web_track",member="b"))[0] == 403
    assert (await call("web_track",member="a",start=0,end=9999999999))[0] == 400
