"""Setup, Configure and action texts in every language (#145)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from homeassistant.helpers.translation import async_get_translations

COMPONENT = Path(__file__).parents[1] / "custom_components/clan_radar"
LANGUAGES = sorted(p.stem for p in (COMPONENT / "translations").glob("*.json"))


def _flat(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in data.items():
        out.update(_flat(value, f"{prefix}{key}.") if isinstance(value, dict) else {prefix + key: value})
    return out


def _load(path: Path) -> dict[str, str]:
    return _flat(json.loads(path.read_text(encoding="utf-8")))


ENGLISH = _load(COMPONENT / "strings.json")


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_text_is_there_with_the_same_placeholders(language):
    texts = _load(COMPONENT / "translations" / f"{language}.json")
    assert set(ENGLISH) - set(texts) == set(), "missing"
    assert set(texts) - set(ENGLISH) == set(), "left over"
    for key, english in ENGLISH.items():
        assert texts[key].strip(), key
        for pattern in (r"\{\w+\}", r"\]\([^)]*\)", r"\*\*"):  # blanks, links, bold
            assert sorted(re.findall(pattern, texts[key])) == sorted(re.findall(pattern, english)), key


@pytest.mark.parametrize("language", LANGUAGES)
def test_buttons_named_in_a_text_are_called_what_the_button_says(language):
    texts = _load(COMPONENT / "translations" / f"{language}.json")
    menu = "config.step.user.menu_options."
    for button in ("direct", "relay_existing"):
        assert f"**{texts[menu + button]}**" in texts["config.step.bring_back.description"], button


@pytest.mark.parametrize("language", LANGUAGES)
async def test_home_assistant_accepts_them(hass, caplog, language):
    for category in ("config", "options", "services"):
        await async_get_translations(hass, language, category, ["clan_radar"])
    assert "Validation of translation placeholders" not in caplog.text
