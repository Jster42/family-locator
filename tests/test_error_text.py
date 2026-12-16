"""Alert errors say what went wrong instead of "[object Object]".

hass.callApi fails with a plain object { error, status_code, body }. For a 500 the body is Home Assistant's
plain-text error page, so the old message fell through to the object itself.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

CARD = Path(__file__).parents[1] / "custom_components/family_locator/frontend/family-locator.js"
HINT = "Home Assistant answered with error 500. Check Settings → System → Logs for the reason."
FALLBACK = "Something went wrong."
PAGE_500 = "500 Internal Server Error\n\nServer got itself in trouble"

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def _helpers() -> str:
    src = CARD.read_text(encoding="utf-8")
    start = src.index("  const txt = ")
    return src[start : src.index("\n  // English for 1", start)]


def _run(fn: str, cases: list[str]) -> list[str]:
    """Run fn on each JavaScript expression in cases, with tr() as the identity."""
    js = (
        "const tr = (s, v) => (v ? s.replace(/\\{(\\w+)\\}/g, (m, k) => (v[k] != null ? v[k] : m)) : s);\n"
        + _helpers()
        + f"\nconsole.log(JSON.stringify([{', '.join(f'{fn}({c})' for c in cases)}].map(String)));"
    )
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True, timeout=30)
    return json.loads(out.stdout)


def _api(status: int, body: object, **extra: object) -> str:
    """The object hass.callApi rejects with for an HTTP error."""
    return json.dumps({"error": f"Response error: {status}", "status_code": status, "body": body, **extra})


@needs_node
def test_old_message_showed_object_object():
    js = f"const e = {_api(500, PAGE_500)};\nconsole.log(String((e && e.body && e.body.message) || (e && e.message) || e));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True, timeout=30)
    assert out.stdout.strip() == "[object Object]"


@needs_node
def test_err_text_picks_the_most_useful_words():
    cases = {
        _api(500, PAGE_500): "Response error: 500",  # the error page's text is never shown
        _api(400, {"message": "Message malformed: bad time"}): "Message malformed: bad time",
        '{code: "unauthorized", message: "Unauthorized"}': "Unauthorized",  # callWS
        'new Error("boom")': "boom",
        '"plain"': "plain",
        '"  padded  "': "padded",
        '{error: "Request error"}': "Request error",  # no network
        '{body: {message: "Invalid time"}, error: "Response error: 400"}': "Invalid time",
        '{message: "Specific", error: "Generic"}': "Specific",
        '{body: {message: ""}, message: "Fallback"}': "Fallback",
        '{body: {message: "  "}, error: "Response error: 400"}': "Response error: 400",
        '{body: {message: {}}, error: "Response error: 400"}': "Response error: 400",
        '{body: {message: "<b>x</b>"}}': "<b>x</b>",  # escaped where it's drawn, not here
    }
    for case, got in zip(cases, _run("errText", list(cases)), strict=True):
        assert got == cases[case], case


@needs_node
def test_err_text_never_turns_an_object_into_text():
    cases = ["{}", "null", "undefined", '"   "', "{body: {}}", "{message: {}}", "{error: {}}", "[]"]
    assert _run("errText", cases) == [FALLBACK] * len(cases)


@needs_node
def test_alert_err_points_at_the_log_only_for_a_bare_500():
    cases = {
        _api(500, PAGE_500): HINT,
        _api(500, {"message": "Message malformed: x"}): "Message malformed: x",
        _api(500, {"message": "Response error: 500"}): "Response error: 500",
        _api(500, {"message": "  "}): HINT,
        _api(500, {"message": {}}): HINT,
        '{status_code: 500, body: ""}': HINT,  # no .error at all
        _api(500, PAGE_500, message="Top level"): "Top level",
        _api(500, {"message": "From JSON"}, message="  "): "From JSON",
        _api(500, {"message": {}}, message="Top level"): "Top level",
        _api(502, "Bad Gateway"): "Response error: 502",  # a proxy, not Home Assistant
        _api(503, ""): "Response error: 503",
        _api(504, ""): "Response error: 504",
        _api(400, {"message": "Message malformed: x"}): "Message malformed: x",
        "null": FALLBACK,
        "undefined": FALLBACK,
    }
    for case, got in zip(cases, _run("alertErr", list(cases)), strict=True):
        assert got == cases[case], case


def _branch(src: str, start: str, end: str) -> str:
    i = src.index(start)
    return src[i : src.index(end, i)]


def _shows(key: str) -> str:
    """tr(key, { err: alertErr(e) }), whatever the spacing."""
    return r"tr\(\s*" + re.escape(json.dumps(key)) + r"\s*,\s*\{\s*err:\s*alertErr\(e\)\s*\}\s*\)"


def test_alert_handlers_show_the_message():
    src = CARD.read_text(encoding="utf-8")
    save = _branch(src, "act === 'save-alert'", "act === 'save-place'")
    assert re.search(r"f\.err\s*=\s*" + _shows("Couldn't save the alert: {err}"), save)
    join = _branch(src, "act === 'rule-join'", "act === 'kid-toggle'")
    assert re.search(r"this\._flashNow\(\s*" + _shows("Couldn't update that alert: {err}") + r"\s*\)", join)
    delete = _branch(src, "act === 'rule-del' || act === 'place-del'", "\n    }\n")
    catch = delete[delete.index("catch (e)") :]
    # Only a failed alert delete shows a message; a place that didn't delete just stays listed.
    shown = r"this\._flashNow\(\s*" + _shows("That didn't work: {err}") + r"\s*\)"
    assert re.search(r"if\s*\(\s*act\s*===\s*'rule-del'\s*\)\s*" + shown, catch)


def test_a_new_message_gets_its_own_ten_seconds():
    """Without the reset, an error shown just after another message vanishes on that message's timer."""
    src = CARD.read_text(encoding="utf-8")
    body = _branch(src, "    _flashNow(msg) {", "\n    }\n")
    assert re.search(r"clearTimeout\(\s*this\._flashT\s*\)\s*;\s*this\._flashT\s*=\s*null\s*;\s*this\._flash\s*=\s*msg", body)


def test_an_alert_error_is_scrolled_into_view_once():
    """On a phone the tapped alert can be far below the message, so it is scrolled to once, then left alone."""
    src = CARD.read_text(encoding="utf-8")
    body = _branch(src, "    _flashNow(msg) {", "\n    }\n")
    assert re.search(r"this\._flashScroll\s*=\s*true", body)
    side = _branch(src, "    _renderSide() {", "\n    }\n")
    # The request is kept until this message is actually rendered: if Settings was open when the alert failed, it
    # still scrolls when People comes back, and a Settings message (also .msg) can't take it.
    assert re.search(
        r"const msg = this\._flashScroll && side\.querySelector\('\.flashmsg'\);\s*"
        r"if \(msg\) \{\s*this\._flashScroll = false;\s*msg\.scrollIntoView\(\{ block: 'nearest' \}\);\s*\}",
        side,
    )
    assert src.count("flashmsg") == 2
    assert re.search(r"this\._flash \? `<div class=\"msg flashmsg\">\$\{esc\(this\._flash\)\}</div>`", src)
