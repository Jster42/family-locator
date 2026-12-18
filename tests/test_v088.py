"""0.8.8: people hidden by the card's exclude setting come with directions for showing them again."""
import json
from pathlib import Path

FRONTEND = Path(__file__).parent.parent / "custom_components" / "family_locator" / "frontend"
HINT = "To show them again: edit your dashboard, tap Edit on this card, delete their names under exclude, then save."


def test_hint_is_in_the_card_and_every_language():
    assert f"tr('{HINT}')" in (FRONTEND / "family-locator.js").read_text(encoding="utf-8")
    files = list((FRONTEND / "i18n").glob("*.json"))
    assert files
    for f in files:
        text = json.loads(f.read_text(encoding="utf-8")).get(HINT)
        assert text and "exclude" in text, f.name
