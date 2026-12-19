"""The map library can't be downloaded while Home Assistant restarts: the card has to keep asking, and never show trips."""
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
