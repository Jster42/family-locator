"""Translations (#7) and trustworthy speeds from other trackers."""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path

from custom_components.family_locator import i18n
from custom_components.family_locator.hub import _kmh_between
from custom_components.family_locator.page import render_page

I18N_DIR = Path(__file__).parent.parent / "custom_components" / "family_locator" / "frontend" / "i18n"


def test_every_language_file_matches_the_english_keys() -> None:
    files = sorted(I18N_DIR.glob("*.json"))
    assert {f.stem for f in files} == set(i18n.LANGS)
    dicts = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in files}
    keys = set(dicts["de"])
    for code, d in dicts.items():
        assert set(d) == keys, code
        for k, v in d.items():
            assert sorted(re.findall(r"\{\w+\}", k)) == sorted(re.findall(r"\{\w+\}", v)), (code, k)
            assert sorted(re.findall(r"</?\w+[^>]*>", k)) == sorted(re.findall(r"</?\w+[^>]*>", v)), (code, k)


def test_translate_with_fallback() -> None:
    i18n.load_all()
    i18n.set_default("en")
    assert i18n.tr("Possible crash: {name}", name="Sam") == "Possible crash: Sam"
    assert i18n.tr("Possible crash: {name}", "de", name="Sam") != "Possible crash: Sam"
    assert "Sam" in i18n.tr("Possible crash: {name}", "de", name="Sam")
    assert i18n.tr("Not a known phrase", "de") == "Not a known phrase"
    assert i18n.pick("pt-BR") == "pt" and i18n.pick("no") == "nb" and i18n.pick("xx") == "en"
    assert i18n.from_accept_language("de-DE,de;q=0.9,en;q=0.8") == "de"
    assert i18n.from_accept_language("en-US,en;q=0.9") == "en"


def test_setup_page_in_the_phones_language() -> None:
    i18n.load_all()
    page = render_page({"name": "Michael Test"}, "owntracks:///config?inline=x", "Android", None, "de")
    assert "<html lang='de'>" in page
    assert "Hi Michael! Join Family Locator" not in page
    assert "OwnTracks" in page and "Michael" in page


def test_speed_from_movement_not_the_trackers_own_units() -> None:
    recent = deque([{"tst": 1000, "lat": 48.0, "lon": 11.0}])
    # 0.5 km north in 60 s = 30 km/h
    kmh = _kmh_between(recent, 1060, 48.0 + 0.5 / 111.2, 11.0)
    assert 28 < kmh < 32
    assert _kmh_between(recent, 1003, 48.01, 11.0) is None  # too close together to tell
    assert _kmh_between(recent, 1000 + 3600, 48.5, 11.0) is None  # too far apart to mean anything
    assert _kmh_between(recent, 1060, 48.0001, 11.0) == 0.0  # GPS wobble while parked
    assert _kmh_between(None, 1060, 48.0, 11.0) is None
