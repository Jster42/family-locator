"""After an update the page refreshes itself, because Home Assistant shows the copy saved on the device first."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.family_locator import CARD_VERSION

from .test_end_drive import _setup

CARD = (Path(__file__).parent.parent / "custom_components/family_locator/frontend/family-locator.js").read_text(encoding="utf-8")


async def test_the_card_is_told_which_version_is_installed(hass, hass_ws_client):
    await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "family_locator/members"})
    assert (await ws.receive_json())["result"]["card"] == CARD_VERSION
    assert f"const CARD_VER = '{CARD_VERSION}';" in CARD


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_it_refreshes_once_and_never_while_typing():
    fn = "async _freshCard(want) {" + CARD.split("\n    async _freshCard(want) {", 1)[1].split("\n    }\n", 1)[0] + "\n}"
    js = """
const WEB_PORTAL = false, CARD_VER = '1'; let reloads = 0, broken = false; const kept = {}, dropped = [];
globalThis.localStorage = { getItem: (k) => kept[k] ?? null, setItem(k, v) { if (broken) throw new Error('full'); kept[k] = v; } };
globalThis.location = { pathname: '/mobile-dashboard/home', reload() { reloads++; } };
const urls = ['/', '/?x=1', '/mobile-dashboard/home', '/family_locator_static/family-locator.js?v=0', '/static/icons/a.png', '/family_locator_static_other/a.js'];
globalThis.caches = { keys: async () => ['a'], open: async () => ({ keys: async () => urls.map((u) => ({ url: 'https://ha' + u })), delete: async (q) => dropped.push(q.url.slice(10)) }) };
class C { FN }
(async () => {
  const out = []; const go = async (want, form, c = new C()) => { c._form = form; await c._freshCard(want); out.push(reloads); };
  await go('1'); await go(undefined); await go('2', { kind: 'place' }); await go('2'); await go('2'); await go('3'); broken = true; await go('4');
  console.log(JSON.stringify({ out, dropped: [...new Set(dropped)] }));
})();
""".replace("FN", fn)
    r = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, timeout=30).stdout)
    #                  same  old server  typing  updated  again  next update  can't remember
    assert r["out"] == [0, 0, 0, 1, 1, 2, 2]
    assert r["dropped"] == ["/", "/?x=1", "/mobile-dashboard/home", "/family_locator_static/family-locator.js?v=0"]
