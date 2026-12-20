"""Alerts for Any place (#142): the automation the card writes, run for real in Home Assistant."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.setup import async_setup_component

CARD = (Path(__file__).parents[1] / "custom_components/clan_radar/frontend/clan-radar.js").read_text(encoding="utf-8")
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
SAM, JO = "person.sam", "person.jo"


def _method(start: str) -> str:
    at = CARD.index("\n    " + start) + 1
    return CARD[at:CARD.index("\n    }\n", at) + 7]


def _automation(kind: str, people: list[str], zone: str = "any", days: int = 7) -> dict:
    rule = {"owner": "u", "person": people[0], "people": people, "type": kind, "zone": zone, "time": None,
            "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][:days], "subs": {"u": ["mobile_app_mom"]}, "open": "/map"}
    consts = re.search(r"const ANY_PLACE = .*?;", CARD)[0]
    js = consts + """
const tr = (s, v) => String(s).replace(/\\{(\\w+)\\}/g, (m, k) => (v && k in v ? v[k] : m));
const U = {metric: false}, peopleOf = (r) => r.people, subsOf = (r) => r.subs, location = {pathname: '/map'}, fmtClock = (t) => t;
class Card {
  _ruleText() { return 'x'; }
  _first(p) { return {'person.sam': 'Sam', 'person.jo': 'Jo'}[p]; }
""" + _method("_zoneName(z) {").split("\n")[0] + "\n" + _method("_ruleAutomation(id, r) {") + """
}
const c = new Card(); c._hass = {states: {'zone.school': {attributes: {friendly_name: 'School'}}}};
console.log(JSON.stringify(c._ruleAutomation('cr_1', """ + json.dumps(rule) + ")));"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


async def _home(hass, auto: dict) -> list:
    sent = async_mock_service(hass, "notify", "mobile_app_mom")
    for zone, name, passive in (("school", "School", False), ("grandma", "Grandma's", False), ("area", "Big area", True)):
        hass.states.async_set(f"zone.{zone}", "0", {"friendly_name": name, "latitude": 1, "longitude": 1, "radius": 100, "passive": passive})
    hass.states.async_set("zone.home", "0", {"friendly_name": "Our house", "latitude": 0, "longitude": 0, "radius": 100})
    for p, name in ((SAM, "Sam Smith"), (JO, "Jo Jones")):
        hass.states.async_set(p, "home", {"friendly_name": name})
    assert await async_setup_component(hass, "automation", {"automation": [auto]})
    await hass.async_block_till_done()
    return sent


async def _go(hass, who: str, *states: str) -> None:
    for s in states:
        hass.states.async_set(who, s, {"friendly_name": {SAM: "Sam Smith", JO: "Jo Jones"}[who]})
        await hass.async_block_till_done()


def _texts(sent: list) -> list[str]:
    return [c.data["message"] for c in sent]


async def test_arrives_and_leaves_anywhere(hass):
    sent = await _home(hass, _automation("arrive_leave", [SAM]))
    await _go(hass, SAM, "not_home", "School", "Grandma's", "home")
    assert _texts(sent) == ["Sam left Home", "Sam arrived at School", "Sam left School and arrived at Grandma's",
                            "Sam left Grandma's and arrived at Home"]


@pytest.mark.parametrize(("kind", "want"), [
    ("arrive", ["Sam arrived at School", "Sam arrived at Grandma's"]),
    ("leave", ["Sam left Home", "Sam left School", "Sam left Grandma's"]),
])
async def test_only_the_half_they_asked_for(hass, kind, want):
    sent = await _home(hass, _automation(kind, [SAM]))
    await _go(hass, SAM, "not_home", "School", "Grandma's", "not_home")
    assert _texts(sent) == want


async def test_a_place_added_later_counts_and_a_renamed_one_is_quiet(hass):
    sent = await _home(hass, _automation("arrive_leave", [SAM]))
    hass.states.async_set("zone.pool", "0", {"friendly_name": "Pool"})
    await _go(hass, SAM, "Pool")
    assert _texts(sent) == ["Sam left Home and arrived at Pool"]
    hass.states.async_set("zone.pool", "0", {"friendly_name": "Swimming pool"})
    await _go(hass, SAM, "Swimming pool")  # same spot, new name: nobody moved
    assert len(sent) == 1


async def test_what_isnt_a_place_sends_nothing(hass):
    sent = await _home(hass, _automation("arrive_leave", [SAM]))
    await _go(hass, SAM, "unavailable", "home", "charging", "home", "unknown", "home", "Big area", "home")
    hass.states.async_set(SAM, "home", {"friendly_name": "Sam Smith", "latitude": 3})  # only an attribute
    await hass.async_block_till_done()
    assert sent == []


async def test_two_people_moving_at_once_each_get_a_message(hass):
    sent = await _home(hass, _automation("arrive_leave", [SAM, JO]))
    hass.states.async_set(SAM, "School", {"friendly_name": "Sam Smith"})
    hass.states.async_set(JO, "not_home", {"friendly_name": "Jo Jones"})
    await hass.async_block_till_done()
    assert sorted(_texts(sent)) == ["Jo left Home", "Sam left Home and arrived at School"]
    assert {c.data["data"]["tag"] for c in sent} == {"cr_1_person.sam", "cr_1_person.jo"}  # neither replaces the other


@pytest.mark.parametrize("kind", ["arrive", "leave", "arrive_leave"])
async def test_a_manual_test_run_still_sends(hass, kind):
    sent = await _home(hass, _automation(kind, [SAM, JO]))
    entity = hass.states.async_entity_ids("automation")[0]
    await hass.services.async_call("automation", "trigger", {"entity_id": entity, "skip_condition": True}, blocking=True)
    await hass.async_block_till_done()
    assert len(sent) == 1 and _texts(sent)[0].startswith("Sam or Jo ") and "Any place" in _texts(sent)[0]


def test_alerts_for_one_place_are_written_as_before():
    a = _automation("arrive", [SAM], "zone.school")
    assert a["triggers"] == [{"trigger": "zone", "entity_id": SAM, "zone": "zone.school", "event": "enter"}]
    assert a["mode"] == "single" and list(a["variables"]) == ["cr_rule"] and a["conditions"] == []
    assert a["actions"][0]["data"]["data"]["tag"] == "cr_1"
