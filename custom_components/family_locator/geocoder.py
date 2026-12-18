"""Address lookups through the family's own server (#78, #103).

Normally the card asks OpenStreetMap's public Nominatim straight from the browser. When an admin sets their own
server in the options, every lookup goes card -> Home Assistant -> that server instead: the browser couldn't reach a
plain http address from an https page, and it doesn't work away from home. Nothing falls back to the public service,
so coordinates looked up for an address never leave the family's own network.

Backends:
- nominatim — Nominatim-compatible `/reverse` and `/search` (default)
- photon — Photon `/reverse` and `/api`, mapped to Nominatim-shaped JSON for the card
"""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
from yarl import URL

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import GEOCODER_BACKEND_NOMINATIM, GEOCODER_BACKEND_PHOTON

TIMEOUT = 10  # seconds
MAX_BYTES = 512 * 1024
_BUSY = asyncio.Semaphore(2)  # be gentle with a small home server


class GeocoderError(Exception):
    """The address server didn't give a usable answer."""


class GeocoderDown(GeocoderError):
    """The address server couldn't be reached, or answered with an error instead of an address."""


def clean_geocoder_url(value: str) -> str | None:
    """The server's address without /reverse, /search or /api at the end, or None if it isn't a web address."""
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
    for end in ("/reverse", "/search", "/api"):
        path = path.removesuffix(end)
    return str(u.with_path(path or "/").with_query(u.query)).rstrip("/")


def clean_geocoder_backend(value: str | None) -> str:
    """nominatim or photon; anything else becomes nominatim."""
    v = (value or "").strip().lower()
    if v == GEOCODER_BACKEND_PHOTON:
        return GEOCODER_BACKEND_PHOTON
    return GEOCODER_BACKEND_NOMINATIM


def _endpoint(base: str, what: str, params: dict[str, str]) -> URL:
    u = URL(base)
    # Anything already after the ? (like an API key) is kept.
    return u.with_path(u.path.rstrip("/") + "/" + what).with_query({**u.query, **params})


def status_url(base: str) -> URL:
    """Where Photon and Nominatim say they're up."""
    return _endpoint(base, "status", {})


async def _ask(hass: HomeAssistant, url: URL) -> Any:
    try:
        async with _BUSY, async_get_clientsession(hass).get(
            # No redirects: they could send coordinates to a different server.
            url, timeout=aiohttp.ClientTimeout(total=TIMEOUT), allow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "FamilyLocator (Home Assistant)"},
        ) as resp:
            if resp.status != 200:
                raise GeocoderDown(f"the address server answered {resp.status}")
            if (resp.content_length or 0) > MAX_BYTES:
                raise GeocoderError("the address server's answer was too long")
            return await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        # Not str(err): it can hold the address, which can hold an API key or the coordinates.
        raise GeocoderDown(f"the address server couldn't be reached ({type(err).__name__})") from err


def _photon_feature_to_nominatim(feature: dict[str, Any]) -> dict[str, Any] | None:
    """Turn one Photon GeoJSON feature into Nominatim jsonv2 the card already understands."""
    props = feature.get("properties")
    if not isinstance(props, dict):
        return None
    # A street's own entry has its name in "name"; a shop without a street must not pass for one.
    road = props.get("street") or (props.get("name") if props.get("osm_key") == "highway" else None)
    house = props.get("housenumber")
    city = props.get("city") or props.get("town") or props.get("village") or props.get("locality")
    address: dict[str, Any] = {}
    if house:
        address["house_number"] = str(house)
    if road:
        address["road"] = str(road)
    if props.get("city"):
        address["city"] = str(props["city"])
    if props.get("town"):
        address["town"] = str(props["town"])
    if props.get("village"):
        address["village"] = str(props["village"])
    if props.get("hamlet"):
        address["hamlet"] = str(props["hamlet"])
    if props.get("suburb") or props.get("district"):
        address["suburb"] = str(props.get("suburb") or props.get("district"))
    if props.get("county"):
        address["county"] = str(props["county"])
    if props.get("state"):
        address["state"] = str(props["state"])
    if props.get("postcode"):
        address["postcode"] = str(props["postcode"])
    if props.get("country"):
        address["country"] = str(props["country"])
    cc = props.get("countrycode") or props.get("country_code")
    if cc:
        address["country_code"] = str(cc).lower()

    street = " ".join(p for p in (house, road) if p).strip()
    region = " ".join(p for p in (props.get("state"), props.get("postcode")) if p).strip()
    display = ", ".join(p for p in (street, city, region, props.get("country")) if p)
    if not display and props.get("name"):
        display = str(props["name"])
    if not display and not address:
        return None

    out: dict[str, Any] = {"display_name": display or "", "address": address}
    name = props.get("name")
    if name:
        out["name"] = str(name)
    osm_key = props.get("osm_key")
    if osm_key:
        out["category"] = str(osm_key)
    geom = feature.get("geometry")
    if isinstance(geom, dict):
        coords = geom.get("coordinates")
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            try:
                out["lon"] = float(coords[0])
                out["lat"] = float(coords[1])
            except (TypeError, ValueError):
                pass
    return out


def _photon_collection_to_list(body: Any) -> list[dict[str, Any]]:
    if not isinstance(body, dict):
        raise GeocoderError("the address server's answer wasn't in Photon's format")
    features = body.get("features")
    if not isinstance(features, list):
        raise GeocoderError("the address server's answer wasn't in Photon's format")
    out: list[dict[str, Any]] = []
    for feat in features:
        if not isinstance(feat, dict):
            continue
        mapped = _photon_feature_to_nominatim(feat)
        if mapped:
            out.append(mapped)
    return out


async def reverse(
    hass: HomeAssistant,
    base: str,
    lat: float,
    lon: float,
    backend: str = GEOCODER_BACKEND_NOMINATIM,
) -> dict[str, Any]:
    """The address at a spot, as Nominatim's jsonv2."""
    backend = clean_geocoder_backend(backend)
    if backend == GEOCODER_BACKEND_PHOTON:
        body = await _ask(hass, _endpoint(base, "reverse", {
            "lat": f"{lat:.5f}", "lon": f"{lon:.5f}",
        }))
        mapped = _photon_collection_to_list(body)
        if not mapped:
            raise GeocoderError("the address server found no address")
        return mapped[0]

    j = await _ask(hass, _endpoint(base, "reverse", {
        "format": "jsonv2", "addressdetails": "1", "zoom": "18", "lat": f"{lat:.5f}", "lon": f"{lon:.5f}",
    }))
    if not isinstance(j, dict):
        raise GeocoderError("the address server's answer wasn't in Nominatim's format")
    return j


async def search(
    hass: HomeAssistant,
    base: str,
    text: str,
    country: str | None = None,
    backend: str = GEOCODER_BACKEND_NOMINATIM,
) -> list[dict[str, Any]]:
    """Places matching what someone typed."""
    backend = clean_geocoder_backend(backend)
    if backend == GEOCODER_BACKEND_PHOTON:
        # Photon has no Nominatim countrycodes; typed search is global (limit 5).
        _ = country
        body = await _ask(hass, _endpoint(base, "api", {"q": text, "limit": "5"}))
        return _photon_collection_to_list(body)[:5]

    params = {"format": "jsonv2", "limit": "5", "q": text}
    if country and len(country) == 2 and country.isalpha():
        params["countrycodes"] = country.lower()
    j = await _ask(hass, _endpoint(base, "search", params))
    if not isinstance(j, list):
        raise GeocoderError("the address server's answer wasn't in Nominatim's format")
    return [x for x in j if isinstance(x, dict)][:5]
