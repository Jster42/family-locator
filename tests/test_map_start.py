"""The map library can't be downloaded while Home Assistant restarts: the card has to keep asking, and never show trips."""
import json
from pathlib import Path

FRONTEND = Path(__file__).parent.parent / "custom_components" / "clan_radar" / "frontend"
CARD = (FRONTEND / "clan-radar.js").read_text(encoding="utf-8")


def test_a_missed_download_is_tried_again():
    assert "if (e && e.again) this._waitForMap();" in CARD
    assert "if (this.isConnected) this._initMap();" in CARD.split("    _waitForMap() {", 1)[1].split("\n    }\n", 1)[0]


def test_the_basic_map_never_shows_trips():
    basic = CARD.split("    async _basicMap() {", 1)[1].split("\n    }\n", 1)[0]
    assert "hours_to_show: 0" in basic


def test_a_map_server_thats_down_doesnt_hide_everyone():
    assert "map.on('load'" not in CARD and "map.once('style.load'" in CARD


def test_defaults():
    assert "speedGradient: false" in CARD  # speed colors are a choice
    assert "on_person_tap:'follow'" in (FRONTEND / "clanradar-panel.js").read_text(encoding="utf-8")


def test_the_full_map_is_a_choice_and_only_on_wide_screens():
    assert "fullMap: false" in CARD and 'data-pref="fullMap"' in CARD
    assert ".mobile .fullbtn,.maponly .fullbtn,.lite .fullbtn{display:none}" in CARD
    opens = CARD.split("    _openPanel(p) {", 1)[1][:200]
    assert "this._setFull(false)" in opens  # Settings and Troubleshooting open in the list, so it comes back


def test_the_full_map_texts_are_translated():
    for f in (FRONTEND / "i18n").glob("*.json"):
        words = json.loads(f.read_text(encoding="utf-8"))
        for text in ("Full map", "Show list", "Open with the full map"):
            assert words.get(text), (f.name, text)
