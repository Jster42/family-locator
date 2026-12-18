"""Hosted setup must never share locations without a new household's opt-in."""
from unittest.mock import AsyncMock

import pytest

from custom_components.family_locator import config_flow
from custom_components.family_locator.trailvyu_relay import web_members


def test_household_schema_defaults_to_private_and_preserves_explicit_choice():
    assert config_flow.household_schema({})({
        "household_name": "Test", "household_email": "test@example.com",
        "household_password": "example-password",
    })["web_view_all_members"] is False
    assert config_flow.household_schema({}, default_web=True)({
        "household_name": "Test", "household_email": "test@example.com",
        "household_password": "example-password",
    })["web_view_all_members"] is True


@pytest.mark.parametrize("step,helper", [
    ("async_step_relay_new", "register_household"),
    ("async_step_relay_existing", "exchange_pairing"),
])
@pytest.mark.parametrize("choice", [None, False, True])
async def test_new_or_paired_household_requires_explicit_opt_in(monkeypatch, step, helper, choice):
    monkeypatch.setattr(config_flow, helper, AsyncMock(return_value={}))
    flow = config_flow.FamilyLocatorConfigFlow()
    flow.hass = None
    monkeypatch.setattr(flow, "async_create_entry", lambda **kw: kw)
    data = {} if choice is None else {"web_view_all_members": choice}
    result = await getattr(flow, step)(data)
    assert result["data"]["web_view_all_members"] is (choice is True)
    assert web_members(result["data"], {"a": {}, "b": {}}) == ({"a", "b"} if choice is True else set())


async def test_pairing_form_defaults_to_private():
    flow = config_flow.FamilyLocatorConfigFlow()
    result = await flow.async_step_relay_existing()
    assert result["data_schema"]({})["web_view_all_members"] is False


def test_existing_sidebar_is_detected_on_old_home_assistant(monkeypatch):
    from types import SimpleNamespace
    from custom_components import family_locator
    from homeassistant.components import frontend

    monkeypatch.delattr(frontend, "async_panel_exists", raising=False)
    monkeypatch.setattr(frontend, "DATA_PANELS", "frontend_panels", raising=False)
    hass = SimpleNamespace(data={"frontend_panels": {"clanradar": object()}})
    assert family_locator._panel_exists(hass) is True
    hass.data["frontend_panels"].clear()
    assert family_locator._panel_exists(hass) is False
