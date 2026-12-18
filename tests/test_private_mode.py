"""Private mode: no location is sent to the public road and address services."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.setup import async_setup_component

from custom_components.family_locator import hub
from custom_components.family_locator.const import CONF_PRIVATE_MODE, DOMAIN

CARD = (Path(__file__).parent.parent / "custom_components/family_locator/frontend/family-locator.js").read_text(encoding="utf-8")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


async def _setup(hass, options):
    hass.config.external_url = "https://ha.example.com"
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]


@pytest.mark.parametrize(("options", "asked"), [({}, True), ({CONF_PRIVATE_MODE: False}, True), ({CONF_PRIVATE_MODE: True}, False)])
async def test_drive_home_lookup(hass, monkeypatch, options, asked):
    calls = []

    class Offline:
        def get(self, url, **_kw):
            calls.append(url)
            raise TimeoutError

    fl = await _setup(hass, options)
    monkeypatch.setattr(hub, "async_get_clientsession", lambda _hass: Offline())
    m = await fl.async_add_member("Sam")
    hass.states.async_set("zone.home", "0", {"latitude": 41.0, "longitude": -82.0, "radius": 100})
    fl.last[m["id"]] = {"lat": 41.5, "lon": -82.5, "tst": int(time.time())}
    fl._maybe_drive_home(m["id"], time.time())
    await hass.async_block_till_done()
    assert bool(calls) is asked
    assert m["id"] not in fl.drive


@pytest.mark.parametrize("on", [False, True])
async def test_the_card_is_told(hass, hass_ws_client, on):
    await _setup(hass, {CONF_PRIVATE_MODE: on})
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "family_locator/members"})
    assert (await ws.receive_json())["result"]["private_mode"] is on


async def test_turning_it_on(hass):
    fl = await _setup(hass, {})
    assert fl.private_mode is False
    r = await hass.config_entries.options.async_init(fl.entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {
        "retention_days": 30, "move_speed_mph": 15, "crash_check": True, "speeding_mph": 80, CONF_PRIVATE_MODE: True,
    })
    assert r["type"] == "create_entry"
    await hass.async_block_till_done()
    assert hass.data[DOMAIN].private_mode is True


def _between(start: str, end: str) -> str:
    return CARD[CARD.index(start) : CARD.index(end)]


@needs_node
@pytest.mark.parametrize(("own", "private", "hosts", "ws"), [
    (False, False, {"router.project-osrm.org", "nominatim.openstreetmap.org"}, 0),
    (False, True, set(), 0),
    (True, True, set(), 2),
    (None, None, set(), 0),  # Clan Radar hasn't answered yet: ask nobody
])
def test_what_the_card_asks(own, private, hosts, ws):
    """Runs the card's real lookup code, the typed address search included, with a stand-in for the internet."""
    search = "async _placeSearch() {" + CARD.split("\n    async _placeSearch() {", 1)[1].split("\n    }\n", 1)[0] + "\n}"
    js = """
const asked = []; let ws = 0;
globalThis.fetch = async (u) => { asked.push(new URL(u).host); return { ok: true, status: 200, json: async () => ({ code: 'NoMatch' }) }; };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const tr = (s) => s;
const mi = (a, b) => Math.hypot(a.lat - b.lat, a.lon - b.lon) * 69;
""" + _between("  /* ---------- road snapping", "  /* ---------- alert rules") + """
class C { _showForm() {} """ + search + """ }
const pts = [{ t: 1e6, lat: 41, lon: -82 }, { t: 2e6, lat: 41.1, lon: -82.1 }];
const c = new C(); c._form = { q: 'Maple Street' }; c._hass = { config: { country: 'US' } };
const set = SET;
if (set[0] !== null) setGeo(set[0], set[1], async () => { ws++; return { result: [] }; });
const all = [snapTrip({ t0: 1e6, t1: 2e6, pts, to: pts[1], maxMph: 40 }), driveHome(41.1, -82.1, 41, -82), reverseGeo(41, -82), c._placeSearch()];
Promise.race([Promise.allSettled(all), new Promise((r) => setTimeout(r, 6000))]).then(() => {
  console.log(JSON.stringify({ asked: [...new Set(asked)].sort(), ws })); process.exit(0);
});
""".replace("SET", json.dumps([own, private]))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert set(out["asked"]) == hosts and out["ws"] == ws


def test_no_other_public_lookups():
    """A new public service in the card or the server must be added to private mode, the guide and this list."""
    assert CARD.count("nominatim.openstreetmap.org") == 2
    assert CARD.count("router.project-osrm.org") == 1 and CARD.count("routing.openstreetmap.de") == 1
    assert CARD.count("setGeo(r.own_geocoder, r.private_mode,") == 1
