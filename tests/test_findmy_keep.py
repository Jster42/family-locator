"""0.8.1: "Keep me signed in" keeps the Apple password encrypted and signs back in by itself."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from custom_components.family_locator import findmy as fm
from tests.test_findmy import APPLE_PW, _setup, _sign_up, apple  # noqa: F401
from tests.test_findmy_renew import Exc, fake_service


def test_password_is_encrypted_and_private(tmp_path):
    base, folder = tmp_path, tmp_path / "jake"
    folder.mkdir()
    fm.keep_password(str(base), str(folder), APPLE_PW)
    raw = (folder / fm.KEEP_FILE).read_bytes()
    assert APPLE_PW.encode() not in raw
    assert os.stat(folder / fm.KEEP_FILE).st_mode & 0o777 == 0o600
    assert os.stat(base / fm.KEY_FILE).st_mode & 0o777 == 0o600
    assert fm.kept_password(str(base), str(folder)) == APPLE_PW
    (base / fm.KEY_FILE).unlink()   # key gone: treated as nothing kept, no crash
    assert fm.kept_password(str(base), str(folder)) is None


def _relogin_service(*, password_ok=True, needs_code=False, code=401):
    base_svc = fake_service(web_ok=False, token="t", token_ok=False)

    class Service(base_svc):
        passwords = []

        def __init__(self, apple_id, password, folder, **kw):
            super().__init__(apple_id, password, folder, **kw)
            self._password_raw = password
            Service.passwords.append(password)

        def authenticate(self):
            Service.calls.append("authenticate")
            if self._password_raw is None:
                raise Exc.PyiCloudFailedLoginException("No password set")
            if not password_ok:
                raise Exc.PyiCloudFailedLoginException("wrong", ) if code is None else _code_err(code)
            if needs_code:
                raise Exc.PyiCloud2FARequiredException("code")
    return Service


def _code_err(code):
    e = Exc.PyiCloudFailedLoginException("wrong")
    e.code = code
    return e


def test_token_refused_signs_back_in_with_kept_password(monkeypatch, tmp_path):
    svc = _relogin_service()
    monkeypatch.setattr(fm, "_lib", lambda: (svc, Exc))
    folder = tmp_path / "jake"; folder.mkdir()
    fm.keep_password(str(tmp_path), str(folder), APPLE_PW)
    api = fm.resume("j@icloud.com", str(folder), str(tmp_path))
    assert api is not None and svc.passwords == [None, APPLE_PW]
    assert api._password_raw is None   # dropped from memory right after


def test_no_kept_password_still_needs_sign_in(monkeypatch, tmp_path):
    svc = _relogin_service()
    monkeypatch.setattr(fm, "_lib", lambda: (svc, Exc))
    with pytest.raises(fm.SignInNeeded):
        fm.resume("j@icloud.com", str(tmp_path), str(tmp_path))
    assert svc.passwords == [None]


def test_changed_password_is_forgotten(monkeypatch, tmp_path):
    svc = _relogin_service(password_ok=False, code=401)
    monkeypatch.setattr(fm, "_lib", lambda: (svc, Exc))
    folder = tmp_path / "jake"; folder.mkdir()
    fm.keep_password(str(tmp_path), str(folder), "old password")
    with pytest.raises(fm.SignInNeeded):
        fm.resume("j@icloud.com", str(folder), str(tmp_path))
    assert not fm.keeps_password(str(folder))


def test_trust_ran_out_keeps_password_but_asks_for_code(monkeypatch, tmp_path):
    svc = _relogin_service(needs_code=True)
    monkeypatch.setattr(fm, "_lib", lambda: (svc, Exc))
    folder = tmp_path / "jake"; folder.mkdir()
    fm.keep_password(str(tmp_path), str(folder), APPLE_PW)
    with pytest.raises(fm.SignInNeeded):
        fm.resume("j@icloud.com", str(folder), str(tmp_path))
    assert fm.keeps_password(str(folder))


@pytest.mark.parametrize("keep", [True, False])
async def test_setup_page_keeps_only_when_ticked(hass, apple, keep):  # noqa: F811
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    _link, post, _page = await _sign_up(fl, "alexa")
    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW, keep=keep)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")
    f = fl.members["alexa"]["findmy"]
    assert f["state"] == "ok" and f["kept"] is keep
    folder = Path(fl.findmy.base) / "alexa"
    assert fm.keeps_password(str(folder)) is keep
    # The password never lands in Family Locator's own saved data.
    assert APPLE_PW not in json.dumps(fl.data, default=str)
    assert not list(Path(fl.findmy.base).glob("pending_*"))


async def test_wrong_password_is_never_kept(hass, apple):  # noqa: F811
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    _link, post, _page = await _sign_up(fl, "alexa")
    await post(step="signin", apple_id="alexa@icloud.com", password="typo", keep=True)
    assert not list(Path(fl.findmy.base).rglob(fm.KEEP_FILE))
