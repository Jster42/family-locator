"""Address lookups through the family's own server (#78).

Normally the card asks OpenStreetMap's public Nominatim straight from the browser. When an admin sets their own
Nominatim-compatible server in the options, every lookup goes card -> Home Assistant -> that server instead: the
browser couldn't reach a plain http address from an https page, and it doesn't work away from home. Nothing falls
back to the public service, so coordinates looked up for an address never leave the family's own network.
"""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
from yarl import URL

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

TIMEOUT = 10  # seconds
MAX_BYTES = 512 * 1024
_BUSY = asyncio.Semaphore(2)  # be gentle with a small home server


class GeocoderError(Exception):
    """The address server didn't give a usable answer."""


def clean_geocoder_url(value: str) -> str | None:
    """The server's address without /reverse or /search at the end, or None if it isn't a web address."""
    v = (value or "").strip()
    if v and "://" not in v:
        v = "http://" + v
    try:
        u = URL(v)
        if u.scheme not in ("http", "https") or not u.host or u.fragment:
            return None
        u.port  # noqa: B018  (raises for a bad port)
    except ValueError:
        return None
    path = u.path.rstrip("/")
    for end in ("/reverse", "/search"):
        path = path.removesuffix(end)
    return str(u.with_path(path or "/").with_query(u.query)).rstrip("/")


def _endpoint(base: str, what: str, params: dict[str, str]) -> URL:
    u = URL(base)
    # Anything already after the ? (like an API key) is kept.
    return u.with_path(u.path.rstrip("/") + "/" + what).with_query({**u.query, **params})


async def _ask(hass: HomeAssistant, url: URL) -> Any:
    try:
        async with _BUSY, async_get_clientsession(hass).get(
            # No redirects: they could send coordinates to a different server.
            url, timeout=aiohttp.ClientTimeout(total=TIMEOUT), allow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "FamilyLocator (Home Assistant)"},
        ) as resp:
            if resp.status != 200:
                raise GeocoderError(f"the address server answered {resp.status}")
            if (resp.content_length or 0) > MAX_BYTES:
                raise GeocoderError("the address server's answer was too long")
            return await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        # Not str(err): it can hold the address, which can hold an API key or the coordinates.
        raise GeocoderError(f"the address server couldn't be reached ({type(err).__name__})") from err


async def reverse(hass: HomeAssistant, base: str, lat: float, lon: float) -> dict[str, Any]:
    """The address at a spot, as Nominatim's jsonv2."""
    j = await _ask(hass, _endpoint(base, "reverse", {
        "format": "jsonv2", "addressdetails": "1", "zoom": "18", "lat": f"{lat:.5f}", "lon": f"{lon:.5f}",
    }))
    if not isinstance(j, dict):
        raise GeocoderError("the address server's answer wasn't in Nominatim's format")
    return j


async def search(hass: HomeAssistant, base: str, text: str, country: str | None = None) -> list[dict[str, Any]]:
    """Places matching what someone typed."""
    params = {"format": "jsonv2", "limit": "5", "q": text}
    if country and len(country) == 2 and country.isalpha():
        params["countrycodes"] = country.lower()
    j = await _ask(hass, _endpoint(base, "search", params))
    if not isinstance(j, list):
        raise GeocoderError("the address server's answer wasn't in Nominatim's format")
    return [x for x in j if isinstance(x, dict)][:5]
