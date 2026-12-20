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
    at = CARD.index("  const ANY_PLACE = ")
    consts = CARD[at:CARD.index("\n  };\n", CARD.index("  const noticeTag = ")) + 5]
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

async def test_tags_fit_on_an_iphone_however_long_the_names(hass):
    """Apple refuses a notification whose tag is over 64 bytes, so a long person id is cut short in the tag, with a
    fingerprint of all of it so two alike ids still get their own (#142)."""
    sam, jo = "person.the_" + "very_" * 12 + "long_sam", "person.the_" + "very_" * 12 + "long_jo"  # alike for 70 letters
    sent = async_mock_service(hass, "notify", "mobile_app_mom")
    hass.states.async_set("zone.school", "0", {"friendly_name": "School", "latitude": 1, "longitude": 1, "radius": 100})
    for p in (sam, jo):
        hass.states.async_set(p, "home", {"friendly_name": "Sam Smith" if p == sam else "Jo Jones"})
    assert await async_setup_component(hass, "automation", {"automation": [_automation("arrive_leave", [sam, jo])]})
    await hass.async_block_till_done()
    hass.states.async_set(sam, "School", {"friendly_name": "Sam Smith"})
    hass.states.async_set(jo, "not_home", {"friendly_name": "Jo Jones"})
    await hass.async_block_till_done()
    tags = [c.data["data"]["tag"] for c in sent]
    assert len(tags) == 2 and len(set(tags)) == 2 and all(len(t.encode()) <= 64 for t in tags), tags


def _as_before(cfg: dict) -> dict:
    """An Any place alert as 0.9.8 to 0.9.8.2 wrote it, with the person's id in its tag."""
    cfg = json.loads(json.dumps(cfg))
    for a in cfg["actions"]:
        a["data"]["data"]["tag"] = "cr_1_{{ trigger.get('entity_id') or '' }}"
    return cfg


def _upgraded(rules: dict) -> list[str]:
    """Which saved alerts the card rebuilds when its owner opens it."""
    js = """
const saved = [];
class Card { async _saveRule(entity, rule) { saved.push(entity); }
""" + _method("async _upgradeRules(rules) {") + """
}
const c = new Card(); c._hass = {user: {id: 'u'}}; c._rules = """ + json.dumps(rules) + """;
c._upgradeRules(c._rules).then(() => console.log(JSON.stringify(saved)));"""
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def test_any_place_alerts_saved_with_the_long_tag_are_rebuilt():
    now = _automation("arrive_leave", [SAM, JO])
    before = _as_before(now)
    theirs = json.loads(json.dumps(before))
    theirs["variables"]["cr_rule"]["owner"] = "someone else"  # rebuilt when they open the map, in their language
    rules = {"automation.before": {"id": "cr_b", "cfg": before}, "automation.now": {"id": "cr_n", "cfg": now},
             "automation.theirs": {"id": "cr_t", "cfg": theirs}, "automation.one": {"id": "cr_o", "cfg": _automation("arrive", [SAM])},
             "automation.school": {"id": "cr_s", "cfg": _automation("arrive", [SAM, JO], "zone.school")}}
    assert _upgraded(rules) == ["automation.before"]


def test_a_persons_tag_stays_theirs_when_the_alert_changes():
    """A newer notification about someone replaces the older one about them, and never one about somebody else."""
    def tags(people):
        t = _automation("arrive_leave", people)["actions"][0]["data"]["data"]["tag"]
        return json.loads(re.search(r"\{\{ (\{.*\})\.get\(", t)[1])
    long = "person." + "x" * 70
    before, after = tags([SAM, JO, long]), tags([JO, long, "person.mia"])
    assert before[JO] == after[JO] and before[long] == after[long] and before[SAM] not in after.values()


@pytest.mark.parametrize("order", ["saved before the list is read", "saved after the list is read", "Save changes"])
def test_an_alert_saved_while_the_list_loads_keeps_its_new_settings(order):
    """The list reads each alert once and keeps it. An alert saved while that was still going was put back as it had been
    when the list finished, so the list and Edit showed the old settings until a reload (#142)."""
    at = CARD.index("          const cfg = this._ruleAutomation(id, rule);\n          await h.callApi(")
    form = CARD[at:CARD.index("this._keepRule(id, cfg);", at) + len("this._keepRule(id, cfg);")]  # Save changes in the form
    js = """
const gate = () => { let open; const p = new Promise((ok) => { open = ok; }); return [p, open]; };
const [reading, readDone] = gate(), [saving, saveDone] = gate();
class Card {
  _isAdmin() { return true; } _ruleSigNow() { return 's'; } _upgradeRules() {} _update() {}
  _ruleAutomation(id, rule) { return {v: rule.v}; }
""" + _method("async _loadRules() {") + _method("async _saveRule(entity, rule) {") + _method("_keepRule(id, cfg) {") + """
  async formSave(id, rule) { const h = this._hass; """ + form + """ }
}
const c = new Card();
c._rules = {'automation.walk': {id: 'cr_1', entity: 'automation.walk', cfg: {v: 'old'}}};
c._hass = {states: {'automation.walk': {attributes: {id: 'cr_1'}}, 'automation.new': {attributes: {id: 'cr_2'}}},
  callApi: async (m, url) => { if (m === 'POST') { await saving; return {}; } await reading; return {v: 'read ' + url.split('/').pop()}; }};
(async () => {
  const loading = c._loadRules();  // still reading cr_2
  const save = """ + json.dumps(order) + """ === 'Save changes' ? c.formSave('cr_1', {v: 'saved'}) : c._saveRule('automation.walk', {v: 'saved'});
  if (""" + json.dumps(order != "saved after the list is read") + """) { saveDone(); await save; readDone(); await loading; }
  else { readDone(); await loading; saveDone(); await save; }
  console.log(JSON.stringify(Object.fromEntries(Object.entries(c._rules).map(([e, r]) => [e, r.cfg.v]))));
})();"""
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == {"automation.walk": "saved", "automation.new": "read cr_2"}


def test_an_alert_that_couldnt_be_read_or_saved_is_still_rebuilt_later():
    old = _as_before(_automation("arrive_leave", [SAM, JO]))
    js = """
const saved = []; let fail = false;
class Card { async _saveRule(entity, rule) { if (fail) { fail = false; throw new Error('offline'); } saved.push(entity); }
""" + _method("async _upgradeRules(rules) {") + """
}
const c = new Card(); c._hass = {user: {id: 'u'}};
const one = {"automation.a": {id: "cr_a", cfg: """ + json.dumps(old) + """}};
(async () => {
  c._rules = {}; await c._upgradeRules(c._rules);  // the first read failed
  c._rules = one; fail = true; await c._upgradeRules(one);  // read the next time, but the save failed
  await c._upgradeRules(one);  // tried again
  await c._upgradeRules(one);  // and only once
  const d = new Card(); d._hass = c._hass; d._rules = one; d._form = {kind: 'alert', editId: 'cr_a'};
  await d._upgradeRules(one);  // being edited: Save changes writes it, and a rebuild must not undo that
  saved.push('closed'); d._form = null; await d._upgradeRules(one);  // closed without saving: rebuilt then
  console.log(JSON.stringify(saved));
})();"""
    assert json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout) == ["automation.a", "closed", "automation.a"]


def test_a_rebuild_never_undoes_a_save_made_while_it_runs():
    """Old alerts are rebuilt one after another. One saved in the meantime keeps what was saved (#142)."""
    old = _as_before(_automation("arrive_leave", [SAM, JO]))
    js = """
const saved = []; let release; const slow = new Promise((ok) => { release = ok; });
class Card { async _saveRule(entity, rule) { saved.push(entity); if (entity === 'automation.a') await slow; }
""" + _method("async _upgradeRules(rules) {") + _method("_keepRule(id, cfg) {") + """
}
const c = new Card(); c._hass = {user: {id: 'u'}};
c._rules = {'automation.a': {id: 'cr_a', cfg: """ + json.dumps(old) + """}, 'automation.b': {id: 'cr_b', cfg: """ + json.dumps(old) + """}};
(async () => {
  const run = c._upgradeRules(c._rules);  // rebuilding a, b is next
  c._rules = JSON.parse(JSON.stringify(c._rules));  // the list was read again
  c._keepRule('cr_b', """ + json.dumps(_automation("arrive_leave", [SAM])) + """);  // Save changes on b finished meanwhile
  release(); await run;
  console.log(JSON.stringify(saved));
})();"""
    assert json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout) == ["automation.a"]

