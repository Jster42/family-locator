"""0.8.5: all movement can be turned on and off from the person's page (#74)."""

from pathlib import Path

CARD = Path(__file__).parents[1] / "custom_components/family_locator/frontend/family-locator.js"


def test_all_movement_has_an_on_and_an_off_button():
    src = CARD.read_text(encoding="utf-8")
    trips = src[src.index("    _tripsHtml() {") :]
    trips = trips[: trips.index("\n    }\n")]
    assert trips.index('data-act="move-off"') < trips.index('data-act="move-on"')  # off is in the box, on replaces it
    act = src[src.index("if (act === 'move-on' || act === 'move-off')") :]
    act = act[: act.index("\n      }\n")]
    assert "this._savePrefs()" in act and "this._range = null" in act
