"""Companion rechecks must not send Android-only notifications to iOS."""
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock

import pytest

from custom_components.clan_radar.const import MODE_SIGNIFICANT
from custom_components.clan_radar.hub import ClanRadar


@pytest.mark.parametrize(("os_name", "expected"), [
    ("Android", "command_update_sensors"),
    ("iOS", "request_location_update"),
    ("iPadOS", "request_location_update"),
    ("iPhone OS", "request_location_update"),
    (" android ", "command_update_sensors"),
    ("", None),
    ("unknown", None),
])
def test_command_uses_companion_registration(os_name, expected):
    cr = Mock()
    cr._companion_tracker.return_value = ("device_tracker.phone", SimpleNamespace(config_entry_id="mobile"))
    cr.hass.config_entries.async_get_entry.return_value = SimpleNamespace(
        domain="mobile_app", data={"os_name": os_name},
    )
    # OwnTracks can have a different platform or be unknown.
    assert ClanRadar._companion_recheck_command(cr, {"platform": "android"}) == expected


def test_no_registration_means_no_command():
    cr = Mock()
    cr._companion_tracker.return_value = None
    assert ClanRadar._companion_recheck_command(cr, {}) is None
    cr._companion_tracker.return_value = ("device_tracker.phone", SimpleNamespace(config_entry_id="mobile"))
    cr.hass.config_entries.async_get_entry.return_value = None
    assert ClanRadar._companion_recheck_command(cr, {}) is None


@pytest.mark.parametrize("command", ["request_location_update", "command_update_sensors", None])
async def test_recheck_sends_selected_command_and_only_marks_sent_when_supported(command):
    cr = Mock()
    now = 10000
    cr.last = {"dad": {"tst": now - 3600}}
    cr._started = 0
    cr._rechecked = {}
    cr._unreachable = {}
    cr._is_moving.return_value = False
    cr._checked_at.return_value = now - 3600
    cr._companion.return_value = ("mobile_app_phone", None, None, None)
    cr._companion_recheck_command.return_value = command
    cr.hass.services.async_call = AsyncMock()
    pending = []
    cr.hass.async_create_task.side_effect = pending.append
    member = {"mode": MODE_SIGNIFICANT}

    ClanRadar._maybe_recheck(cr, "dad", member, now)
    if command is None:
        assert not pending
        assert not cr._rechecked
    else:
        assert cr._rechecked == {"dad": now}
        assert len(pending) == 1
        await pending.pop()
        cr.hass.services.async_call.assert_awaited_once_with(
            "notify", "mobile_app_phone", {"message": command}, blocking=False,
        )
        ClanRadar._maybe_recheck(cr, "dad", member, now + 30)
        assert not pending
