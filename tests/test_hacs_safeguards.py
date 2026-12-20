"""Upstream 0.8.13 safeguards, ported to ClanRadar 0.12.5: the card only changes people, logins and zones when an admin asks, and only the ones they picked."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

CARD = (Path(__file__).parent.parent / "custom_components/clan_radar/frontend/clan-radar.js").read_text(encoding="utf-8")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def _method(head: str) -> str:
    return head + CARD.split(f"\n    {head}", 1)[1].split("\n    }\n", 1)[0] + "\n    }\n"


def test_drawing_the_map_never_changes_a_person():
    assert "person/update" not in _method("_flOwners() {")
    assert "_flLinkPerson" not in _method("_flOwners() {")
    # Only explicit add/remove actions may link a tracker.
    assert CARD.count("this._flLinkPerson(") == 2
    assert CARD.count("this._flAttach(") == 3
    # And only an admin's second tap on "Connect to ..." gives a person their login (#140).
    assert CARD.count("'person/update'") == 2
    connect = CARD[CARD.index("if (act === 'login-connect')"):CARD.index("if (act === 'hide-person'")]
    assert connect.index("if (this._confirm !== 'login:' + uid)") < connect.index("'person/update'")
    assert "if (p.user_id) throw" in connect  # someone who has a login keeps it


def test_logins_are_never_changed():
    assert "config/auth" not in CARD
    assert "clan_radar/access/list" in _method("async _loadAdmins() {")
    assert "this._kidAdminText(pid)" in CARD


@needs_node
def test_a_place_is_matched_by_its_id_only():
    assert "await this._zoneItem(f.edit)" in CARD
    assert "await this._zoneItem(id)" in CARD
    js = "class C {\n" + _method("async _zoneItem(entity) {") + """}
const zones = [{ id: 'school', name: 'School' }, { id: 'gym', name: 'Gym' }];
// zone.school comes from configuration.yaml, so the stored one became zone.school_2. zone.club was renamed from zone.gym.
const reg = { 'zone.school_2': 'school', 'zone.club': 'gym' };
const c = new C();
c._hass = {
  states: { 'zone.school': { attributes: { editable: false } }, 'zone.school_2': { attributes: { editable: true } }, 'zone.club': { attributes: { editable: true } }, 'zone.gone': { attributes: {} } },
  callWS: async (m) => {
    if (m.type === 'zone/list') return zones;
    if (reg[m.entity_id]) return { unique_id: reg[m.entity_id] };
    throw new Error('not found');
  },
};
(async () => {
  const out = {};
  for (const id of Object.keys(c._hass.states)) { const z = await c._zoneItem(id); out[id] = z && z.id; }
  console.log(JSON.stringify(out));
})();"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(out.stdout) == {"zone.school": None, "zone.school_2": "school", "zone.club": "gym", "zone.gone": None}


async def test_stored_zones_can_be_found_by_their_registry_id(hass, hass_ws_client):
    """What _zoneItem relies on: Home Assistant registers a stored zone under its storage id."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "zone", {"zone": [{"name": "School", "latitude": 1, "longitude": 2, "radius": 50}]})
    assert await async_setup_component(hass, "config", {})
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "zone/create", "name": "School", "latitude": 3, "longitude": 4})
    stored = (await ws.receive_json())["result"]["id"]
    await hass.async_block_till_done()
    ids = [s.entity_id for s in hass.states.async_all("zone") if s.name == "School"]
    assert len(ids) == 2
    found = {}
    for n, eid in enumerate(ids, 2):
        await ws.send_json({"id": n, "type": "config/entity_registry/get", "entity_id": eid})
        r = await ws.receive_json()
        found[hass.states.get(eid).attributes["editable"]] = r["result"]["unique_id"] if r["success"] else None
    assert found == {True: stored, False: None}
