"""The holiday looks: Christmas, New Year's and Valentine's Day, every year, and nothing the rest of the year."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

CARD = (Path(__file__).parents[1] / "custom_components/clan_radar/frontend/clan-radar.js").read_text(encoding="utf-8")
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
HOLIDAYS = CARD[CARD.index("  const HOLIDAY = "):CARD.index("  // A string of lights")]
SANTA = CARD[CARD.index("  const SLEIGH_SVG"):CARD.index("\n", CARD.index("  const HAT_SVG"))]
HOLIDAYS = HOLIDAYS if "const HAT_SVG" in HOLIDAYS else SANTA + HOLIDAYS


def _run(js: str):
    out = subprocess.run(["node", "-e", HOLIDAYS + js], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_each_holiday_is_on_its_own_days_every_year():
    r = _run("""
const t = (y, m, d, h = 12) => HOLIDAY(new Date(y, m - 1, d, h));
console.log(JSON.stringify([
  [t(2026,11,30), t(2026,12,1), t(2026,12,15), t(2026,12,26,23), t(2026,12,27), t(2026,12,30,23)],
  [t(2026,12,31,0), t(2027,1,1,23), t(2027,1,2,0), t(2030,12,31)],
  [t(2027,2,13,23), t(2027,2,14,0), t(2027,2,15,0), t(2031,2,14), t(2027,7,4)]]));""")
    assert r == [[None, "xmas", "xmas", "xmas", None, None], ["newyear", "newyear", None, "newyear"],
                 [None, "valentine", None, "valentine", None]]


def test_the_headband_shows_the_year_being_celebrated():
    r = _run("""
const y = (d) => PARTY_YEAR(d), digits = (n) => [...BAND_SVG(n).matchAll(/>(\\d)<\\/text>/g)].map((m) => m[1]).join('');
console.log(JSON.stringify([y(new Date(2026,11,31,0)), y(new Date(2027,0,1,23)), y(new Date(2027,11,31)), digits(2027)]));""")
    assert r == [2027, 2027, 2028, "2027"]


def test_what_a_pin_wears():
    r = _run("""
const p = (k, d) => { const x = holidayPin(k, d, 2027), c = (s) => (/class="(\\w+)/.exec(s || '') || [])[1] || ''; return [x.inside == null ? 'own' : c(x.inside), c(x.on)]; };
console.log(JSON.stringify([p('xmas',false), p('xmas',true), p('newyear',false), p('newyear',true), p('valentine',false), p('valentine',true), p(null,true)]));""")
    assert r == [["own", "hat"], ["sleigh", ""], ["own", "band"], ["own", "band"], ["own", "vheart"], ["", "cupidarrow"], ["own", ""]]


def test_the_settings_switch_turns_every_holiday_off():
    at = CARD.index("    _holiday() {")
    method = CARD[at:CARD.index("\n    }\n", at) + 7]
    r = _run("""
const real = HOLIDAY; let PREF = {holiday: true};
class C { constructor(h) { this._config = {holiday: h}; } """ + method + """ }
const on = ['newyear', 'valentine', 'xmas', 'always'].map((h) => new C(h)._holiday());
PREF = {holiday: false};
const off = ['newyear', 'valentine', 'xmas', 'always', undefined].map((h) => new C(h)._holiday());
PREF = {holiday: true};
console.log(JSON.stringify([on.slice(0, 3), off, new C(false)._holiday(), new C('off')._holiday()]));""")
    assert r == [["newyear", "valentine", "xmas"], [None] * 5, None, None]
    assert re.search(r"toggle\('holiday', this\._holiday\(\) === 'xmas'\)", CARD)  # the lights are Christmas only


def test_the_greeting_keeps_its_own_layout():
    """The greeting above the People list gets a class per holiday for its colours. In 0.9.8.1 Christmas's was `xmas`, which
    is also the map lights' class: `.wrap.holiday .xmas{display:block}` beat the greeting's own flex layout, and Turn off
    sat right against the text. Every class the greeting wears must only be styled together with `.xmasline`."""
    at = CARD.index("        const greet = hol ? `")
    line = CARD[at:CARD.index("\n", at)].strip()
    html = _run("""
const tr = (s) => s;
console.log(JSON.stringify(HOLIDAYS.map((hol) => { """ + line + """ return [hol, greet]; })));""")
    css = CARD[CARD.index("  const PM_CSS = `"):CARD.index("`;", CARD.index("  const PM_CSS = `"))]
    selectors = [s.strip() for rule in re.findall(r"([^{}]+)\{[^{}]*\}", css) for s in rule.split(",")]
    assert "xmas" in [hol for hol, _ in html]  # every holiday the card knows, a new one too
    for hol, h in html:
        classes = re.search(r'<div class="([^"]+)">', h).group(1).split()
        assert classes == ["xmasline", f"hol-{hol}"] and "Turn off" in h
        if hol != "xmas":  # Christmas has the greeting's own colours; the others their own
            assert any(s == f".xmasline.hol-{hol}" for s in selectors), f"no colours for {hol}"
        for c in classes[1:]:
            clash = [s for s in selectors if re.search(r"\." + re.escape(c) + r"(?![\w-])", s) and ".xmasline" not in s]
            assert not clash, f"the greeting's class {c!r} is also styled by {clash}"
