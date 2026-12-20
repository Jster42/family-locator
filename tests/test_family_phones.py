"""An admin can send an alert to other people's phones (#140)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser, async_mock_service

from homeassistant.setup import async_setup_component

from custom_components.clan_radar.const import DOMAIN

CARD = (Path(__file__).parents[1] / "custom_components/clan_radar/frontend/clan-radar.js").read_text(encoding="utf-8")


async def test_only_an_admin_is_told_about_other_phones(hass, hass_ws_client, hass_admin_user, hass_read_only_access_token):
    assert await async_setup_component(hass, "http", {})
    kid, tablet = MockUser(id="kid").add_to_hass(hass), MockUser(id="tablet").add_to_hass(hass)
    targets = {}
    for user, name in ((hass_admin_user, "Mom phone"), (kid, "Leo phone"), (tablet, "Kitchen tablet")):
        svc = "mobile_app_" + name.lower().replace(" ", "_")
        MockConfigEntry(domain="mobile_app", data={"user_id": user.id, "webhook_id": "h_" + svc, "device_name": name}).add_to_hass(hass)
        async_mock_service(hass, "notify", svc)
        targets[svc] = "h_" + svc
    hass.states.async_set("person.mom", "home", {"friendly_name": "Mom Reed", "user_id": hass_admin_user.id})
    hass.states.async_set("person.leo", "home", {"friendly_name": "Leo Reed", "user_id": kid.id})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.data["mobile_app"] = {"notify": SimpleNamespace(registered_targets=targets)}

    async def phones(*token):
        ws = await hass_ws_client(hass, *token)
        await ws.send_json_auto_id({"type": "clan_radar/members"})
        return (await ws.receive_json())["result"]["family_phones"]

    # Not their own, and not the tablet's: nobody on the map uses that login.
    assert await phones() == [{"svc": "mobile_app_leo_phone", "name": "Leo phone", "user": "kid", "who": "Leo Reed"}]
    assert await phones(hass_read_only_access_token) == []


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_each_phone_is_kept_under_its_own_login():
    def method(start):
        at = CARD.index("\n    " + start) + 1
        return CARD[at:CARD.index("\n    }\n", at) + 7]

    js = "class C {" + method("_familyPhones() {") + method("_alertSubs(notify, before) {") + """
  _myPhones() { return [{svc: 'mom'}]; } }
const c = new C(); c._hass = {user: {id: 'u1'}}; c._famPhones = [{svc: 'leo', user: 'u2'}, {svc: 'dad', user: 'u3'}, {svc: 'mom', user: 'u9'}];
console.log(JSON.stringify([c._alertSubs(['mom', 'leo'], undefined), c._alertSubs(['dad'], {u1: ['mom'], u3: ['dad']}),
  c._alertSubs(['mom', 'gone'], {u1: ['mom'], u3: ['gone']})]));"""
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [{"u1": ["mom"], "u2": ["leo"]}, {"u3": ["dad"]}, {"u1": ["mom"], "u3": ["gone"]}]
