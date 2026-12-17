"""0.8.12: 24h / 3d / 7d are on the person's page and go back to 24 hours whenever someone is opened."""
from __future__ import annotations

from pathlib import Path

CARD = (Path(__file__).parent.parent / "custom_components" / "family_locator" / "frontend" / "family-locator.js").read_text(encoding="utf-8")


def _method(name: str) -> str:
    return CARD.split(f"\n    {name}(", 1)[1].split("\n    }\n", 1)[0]


def test_buttons_are_on_the_persons_page_not_in_the_header():
    assert 'data-act="hours"' in _method("_tripsHtml")
    header = CARD.split("<header>", 1)[1].split("</header>", 1)[0]
    assert "hours" not in header


def test_opening_someone_starts_at_24_hours():
    assert "this._hours = this._baseHours();" in _method("_openPerson")
    assert "|| 24" in CARD.split("_baseHours() {", 1)[1].split("}", 1)[0]
