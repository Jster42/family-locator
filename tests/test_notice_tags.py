"""Every notification about a person can reach an iPhone, however long their name is (#142).

Apple refuses one whose tag is longer than 64 bytes, so a crash alert would never arrive.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.setup import async_setup_component

from custom_components.clan_radar.const import DOMAIN, notice_tag
from custom_components.clan_radar.safety import ACTION_ACK, ACTION_HELP, ACTION_OK

COMPONENT = Path(__file__).parents[1] / "custom_components/clan_radar"
LONG = "Maximilian Alexander Constantin von Hohenberg-Lichtenstein"
KINDS = ("cr_crash", "cr_crash_alert", "cr_crash_ack", "cr_ot", "cr_fm")


@pytest.mark.parametrize("kind", KINDS)
def test_tags_fit_and_never_mix_people_up(kind):
    assert notice_tag(kind, "sam") == f"{kind}_sam"  # as before, so one already on a phone is still cleared
    edge = "a" * (63 - len(kind))
    assert notice_tag(kind, edge) == f"{kind}_{edge}" and len(notice_tag(kind, edge)) == 64
    ids = [edge + "a", "b" * 300, "b" * 300 + "_2", "b" * 300 + "_3"]
    tags = [notice_tag(kind, i) for i in ids]
    assert all(len(t) <= 64 for t in tags) and len(set(tags)) == len(ids)


def test_no_notification_builds_its_own_tag_from_a_person():
    for path in COMPONENT.glob("*.py"):
        assert not re.search(r"""["']tag["']:\s*f["'][^"']*\{(mid|oid|person|m\[)""", path.read_text(encoding="utf-8")), path.name


@pytest.mark.parametrize("name", ["Sam", LONG])
async def test_the_whole_crash_check(hass, name):
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "persistent_notification", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    who, mom = await fl.async_add_member(name), await fl.async_add_member("Mom")
    mid = who["id"]
    phones = {svc: async_mock_service(hass, "notify", svc) for svc in ("mobile_app_driver", "mobile_app_mom")}
    fl._companion = lambda m: ("mobile_app_mom" if m.get("id") == mom["id"] else "mobile_app_driver", None, None, None)

    def got(svc, clear=False):
        return [c.data["data"]["tag"] for c in phones[svc]
                if "tag" in c.data.get("data", {}) and (c.data["message"] == "clear_notification") is clear]

    async def tap(action):
        hass.bus.async_fire("mobile_app_notification_action", {"action": action + mid})
        await hass.async_block_till_done()

    case = {"stage": "watch", "t": 0, "lat": 1, "lon": 2, "from_mph": 50, "g": 2, "test": False}
    fl.safety.cases[mid] = dict(case)
    fl.safety._ask(mid, fl.safety.cases[mid], 0)
    await hass.async_block_till_done()
    asked = got("mobile_app_driver")
    assert len(asked) == 1
    await tap(ACTION_OK)
    assert got("mobile_app_driver", clear=True) == asked  # "I'm OK" takes the question away again
    assert got("mobile_app_mom") == []

    fl.safety.cases[mid] = dict(case)
    fl.safety._ask(mid, fl.safety.cases[mid], 0)
    await tap(ACTION_HELP)
    alerted = got("mobile_app_mom")
    assert len(alerted) == 1  # the rest of the family hears about it
    await tap(ACTION_ACK)
    assert alerted[0] in got("mobile_app_mom", clear=True)  # and "Got it" clears it everywhere
    every = [t for svc in phones for c in (True, False) for t in got(svc, c)]
    assert every and max(len(t.encode()) for t in every) <= 64
