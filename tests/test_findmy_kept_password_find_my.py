"""Find My refusing a saved token that Apple still accepts: "Keep me signed in" signs back in with the kept password.

Apple's sign-in check can accept the saved token while Find My answers 450 ("sign in again"). pyicloud then wants
one full sign-in, which needs the password. Before, Family Locator only used the kept password when the token itself
was refused, so a person who had ticked "Keep me signed in" was still asked to sign in again within hours.
"""

from __future__ import annotations

import time

import pytest

from custom_components.family_locator import findmy as fm
from tests.test_findmy import APPLE_PW, _setup, apple  # noqa: F401
from tests.test_findmy_renew import Exc, Session, _connected


def _service():
    """Apple as pyicloud sees it: the saved token validates, but only a full sign-in (password) satisfies Find My."""

    class Service:
        calls: list[str] = []

        def __init__(self, apple_id, password, folder, **kw):
            self.session = Session("t")
            self.requires_2fa = False
            self._password_raw = password

        def authenticate(self, force_refresh=False):
            if not force_refresh:
                Service.calls.append("token")  # the saved token still validates
                return
            if self._password_raw is None:
                raise Exc.PyiCloudFailedLoginException("No password set")
            Service.calls.append("password")

    return Service


def test_sign_in_with_kept_password_really_uses_it(monkeypatch, tmp_path):
    svc = _service()
    monkeypatch.setattr(fm, "_lib", lambda: (svc, Exc))
    folder = tmp_path / "sarah"
    folder.mkdir()
    fm.keep_password(str(tmp_path), str(folder), APPLE_PW)
    api = fm.sign_in_with_kept_password("a@b.c", str(folder), str(tmp_path))
    assert svc.calls == ["password"]       # a full sign-in, not just the token again
    assert api._password_raw is None       # and the password isn't left in memory


def test_nothing_kept_still_needs_sign_in(monkeypatch, tmp_path):
    svc = _service()
    monkeypatch.setattr(fm, "_lib", lambda: (svc, Exc))
    folder = tmp_path / "sarah"
    folder.mkdir()
    with pytest.raises(fm.SignInNeeded):
        fm.sign_in_with_kept_password("a@b.c", str(folder), str(tmp_path))
    assert svc.calls == []


class FindMyRefusesToken:
    """resume() succeeds (the token validates) but Find My refuses that session; a password sign-in works."""

    def __init__(self, kept: bool):
        self.kept = kept
        self.signed_in_with_password = 0

    def resume(self, apple_id, folder, base=None):
        return "token-session"

    def sign_in_with_kept_password(self, apple_id, folder, base):
        if not self.kept:
            raise fm.SignInNeeded
        self.signed_in_with_password += 1
        return "password-session"

    def locate(self, point):
        def _locate(api, device_id, fresh):
            if api != "password-session":
                raise fm.SessionStale
            return dict(point)
        return _locate


@pytest.mark.parametrize(("kept", "state"), [(True, "ok"), (False, "reauth")])
async def test_find_my_refusing_the_token_uses_the_kept_password(hass, apple, monkeypatch, kept, state):  # noqa: F811
    fl = await _setup(hass)
    f = await _connected(fl)
    fl.findmy._api["alexa"] = "token-session"
    side = FindMyRefusesToken(kept)
    monkeypatch.setattr(fm, "resume", side.resume)
    monkeypatch.setattr(fm, "sign_in_with_kept_password", side.sign_in_with_kept_password)
    monkeypatch.setattr(fm, "locate", side.locate(apple.point))
    await fl.findmy._check("alexa", True)
    assert f["state"] == state
    assert side.signed_in_with_password == (1 if kept else 0)


async def test_retry_only_says_working_again_when_find_my_answers(hass, apple, monkeypatch):  # noqa: F811
    fl = await _setup(hass)
    f = await _connected(fl)
    f["state"] = "reauth"
    fl.findmy._api.pop("alexa", None)
    side = FindMyRefusesToken(kept=False)
    monkeypatch.setattr(fm, "resume", side.resume)
    monkeypatch.setattr(fm, "sign_in_with_kept_password", side.sign_in_with_kept_password)
    monkeypatch.setattr(fm, "locate", side.locate(apple.point))
    fl.findmy._next["alexa"] = 0
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert f["state"] == "reauth"   # the token validated, but Find My still refuses it: not working again
    side.kept = True
    fl.findmy._next["alexa"] = 0
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert f["state"] == "ok"
