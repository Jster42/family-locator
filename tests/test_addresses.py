"""Which house: neighbourhood maps kept at home (addresses.py). The map files here are made up, built byte by byte."""

from __future__ import annotations

import gzip
import json
import math

import pytest

from custom_components.family_locator import addresses as ad

from .test_end_drive import _setup

LAT, LON = 40.0, -80.0
M = 1 / 111_320
KM = M / math.cos(math.radians(LAT))


def vi(n: int) -> bytes:
    out = b""
    while True:
        out += bytes([n & 127 | (128 if n > 127 else 0)])
        n >>= 7
        if not n:
            return out


def pb(num: int, v: int | bytes) -> bytes:
    return vi(num << 3) + vi(v) if isinstance(v, int) else vi(num << 3 | 2) + vi(len(v)) + v


def tile(x: int, y: int, layers: dict[str, list]) -> bytes:
    """A vector tile: {layer: [(properties, [(lat, lon), ...])]}; one point, or a line."""
    out = b""
    for name, feats in layers.items():
        keys, vals, body = [], [], b""
        for props, pts in feats:
            tags = b""
            for k, v in props.items():
                if k not in keys:
                    keys.append(k)
                vals.append(v)
                tags += vi(keys.index(k)) + vi(len(vals) - 1)
            px = [(round((fx - x) * 4096), round((fy - y) * 4096)) for fx, fy in (ad.tile_of(*p) for p in pts)]
            zz = lambda n: vi(n * 2 if n >= 0 else -n * 2 - 1)  # noqa: E731
            geo = vi(1 << 3 | 1) + zz(px[0][0]) + zz(px[0][1])
            if len(px) > 1:
                geo += vi((len(px) - 1) << 3 | 2) + b"".join(zz(b[0] - a[0]) + zz(b[1] - a[1]) for a, b in zip(px, px[1:]))
            body += pb(2, pb(2, tags) + pb(3, 1 if len(px) == 1 else 2) + pb(4, geo))
        body += b"".join(pb(3, k.encode()) for k in keys) + b"".join(pb(4, pb(1, v.encode())) for v in vals) + pb(5, 4096)
        out += pb(3, pb(1, name.encode()) + body)
    return out


def pmtiles(tiles: dict[tuple[int, int], bytes]) -> bytes:
    """A PMTiles v3 file with a root that points to one leaf directory, like the real one."""
    rows, data = [], b""
    for tid, t in sorted((ad.tile_id(14, *k), gzip.compress(v)) for k, v in tiles.items()):
        rows.append((tid, 1, len(data), len(t)))
        data += t

    def directory(rs):
        ids = [r[0] for r in rs]
        return gzip.compress(vi(len(rs)) + b"".join(vi(b - a) for a, b in zip([0, *ids], ids)) + b"".join(vi(r[1]) for r in rs)
                             + b"".join(vi(r[3]) for r in rs) + b"".join(vi(0 if i and r[2] == rs[i - 1][2] + rs[i - 1][3] else r[2] + 1) for i, r in enumerate(rs)))
    leaf = directory(rows)
    root = directory([(rows[0][0], 0, 0, len(leaf))])
    q = [127, len(root), 0, 0, 127 + len(root), len(leaf), 127 + len(root) + len(leaf), len(data)]
    head = b"PMTiles\x03" + b"".join(n.to_bytes(8, "little") for n in q) + bytes(24) + bytes([1, 2, 2, 1, 0, 14])
    return head.ljust(127, b"\0") + root + leaf + data


def at(north=0.0, east=0.0):
    return (LAT + north * M, LON + east * KM)


def house(number, street, spot, country="US", **kw):
    return ({"number": number, "street": street, "country": country, **kw}, [spot])


XY = tuple(math.floor(v) for v in ad.tile_of(LAT, LON))
STREET = {"transportation_name": [({"name": "Oak Street", "class": "minor"}, [at(-300, 20), at(300, 20)]),
                                  ({"name": "Creek Trail", "class": "path"}, [at(-300, 2), at(300, 2)])],
          "place": [({"name": "Demo Town", "class": "town"}, [at(400, 0)])]}


class Web:
    """The two public map servers, and a list of everything they were asked."""

    def __init__(self, houses=(), streets=STREET, tiles=None):
        self.file = pmtiles(tiles or {XY: tile(*XY, {"address": list(houses)})})
        self.streets, self.asked, self.down = streets, [], False

    async def __call__(self, url, start, length):
        self.asked.append((url, start, length))
        if self.down:
            raise OSError("no internet")
        if url == ad.OVERTURE_CATALOG:
            return b'{"latest": "2026-12-16.0"}'
        if url == ad.STREETS_INDEX:
            return b'{"tiles": ["https://tiles.openfreemap.org/planet/x/{z}/{x}/{y}.pbf"]}'
        if url.endswith(".pbf"):
            return tile(*XY, self.streets)
        assert url.startswith("https://tiles.overturemaps.org/2026-12-16.0/")
        return self.file[start:start + length]


def book(tmp_path, web):
    return ad.AddressBook(str(tmp_path / "m" / "addresses.db"), web)


ROW = [house(str(n), "OAK Street", at((n - 10) * 5, 0), postal_city="DEMO TOWN") for n in (2, 6, 10, 14, 18)]


async def test_the_right_house_not_the_neighbours(tmp_path):
    b = book(tmp_path, Web(ROW))
    for n in (6, 10, 14):
        for off in (-8, 0, 8):   # houses are 20 m apart, GPS is a bit off, and the phone is 25 m back from the street
            got = await b.find(*at((n - 10) * 5 + off, -25))
            assert got == {"name": "", "addr": f"{n} Oak Street, Demo Town", "road": "Oak Street", "short": f"{n} Oak Street"}


async def test_no_number_is_better_than_a_guess(tmp_path):
    """Only number 2 is known. Further up the street it's just the street."""
    b = book(tmp_path, Web(ROW[:1]))
    assert (await b.find(*at(60, 0)))["addr"] == "Oak Street, Demo Town"


async def test_where_there_are_no_official_addresses(tmp_path):
    """House numbers from the street map, with the street they're on (never a footpath), and the town."""
    streets = {**STREET, "housenumber": [({"housenumber": "12"}, [at(0, 5)])]}
    b = book(tmp_path, Web([house("1", "Far Road", at(500, 500))], streets))
    assert (await b.find(*at(0, -5), "GB"))["addr"] == "12 Oak Street, Demo Town"
    assert (await b.find(*at(0, -5), "SE"))["addr"] == "Oak Street 12, Demo Town"


async def test_the_number_goes_where_that_country_puts_it(tmp_path):
    b = book(tmp_path, Web([house("57", "Immermannstr.", at(), "DE")]))
    assert (await b.find(*at(), "US"))["short"] == "Immermannstr. 57"   # by where the house is, not where Home Assistant is


async def test_a_business_is_named_but_not_next_door(tmp_path):
    streets = {**STREET, "poi": [({"name": "Demo Market", "class": "shop"}, [at(0, -20)]), ({"name": "Stop 4", "class": "bus"}, [at(0, -19)])]}
    b = book(tmp_path, Web(ROW, streets))
    assert (await b.find(*at(0, -18)))["name"] == "Demo Market"
    assert (await b.find(*at(0, 0)))["name"] == ""      # at number 10 itself
    assert (await b.find(*at(20, -18)))["name"] == ""


async def test_only_the_neighbourhood_is_asked_for_and_only_once(tmp_path):
    web = Web(ROW)
    b = book(tmp_path, web)
    await b.find(*at())
    asked = " ".join(str(u) for u, *_ in web.asked)
    assert "40.0" not in asked and "80.0" not in asked     # no coordinates go out
    n = len(web.asked)
    for i in range(20):
        await b.find(*at(i * 3, i))
    assert len(web.asked) == n
    b.close()
    web.down = True                                        # restart, no internet: still knows
    assert (await book(tmp_path, web).find(*at()))["short"] == "10 Oak Street"
    assert len(web.asked) == n


async def test_private_mode_downloads_nothing(tmp_path):
    web = Web(ROW)
    with pytest.raises(ad.NotReachable):
        await book(tmp_path, web).find(*at(), download=False)
    assert web.asked == []
    b = book(tmp_path, web)
    await b.find(*at())
    assert (await b.find(*at(), download=False))["short"] == "10 Oak Street"


async def test_no_internet_is_not_no_address(tmp_path, monkeypatch):
    web = Web(ROW)
    web.down = True
    b = book(tmp_path, web)
    with pytest.raises(ad.NotReachable):
        await b.find(*at())
    n = len(web.asked)
    web.down = False
    with pytest.raises(ad.NotReachable):
        await b.find(*at())                                # not hammering it
    assert len(web.asked) == n
    monkeypatch.setattr(ad, "RETRY_S", -1)
    assert (await b.find(*at()))["short"] == "10 Oak Street"


async def test_a_house_just_over_the_edge(tmp_path):
    n = 2**14
    edge_lon = (XY[0] + 1) / n * 360 - 180
    here, there = (LAT, edge_lon - 10 * KM), (LAT, edge_lon + 8 * KM)
    other = (XY[0] + 1, XY[1])
    web = Web(tiles={XY: tile(*XY, {"address": [house("1", "Far Road", at(0, -400))]}), other: tile(*other, {"address": [house("7", "Elm Street", there)]})}, streets={})
    assert (await book(tmp_path, web).find(*here))["short"] == "7 Elm Street"


@pytest.mark.parametrize("bad", [b"", b"<html>", b"PMTiles\x03" + bytes(300)])
async def test_a_broken_file_doesnt_break_anything(tmp_path, bad):
    web = Web(ROW)
    web.file = bad
    got = await book(tmp_path, web).find(*at())
    assert got["addr"] == "Oak Street, Demo Town"          # the street map still answers


def test_tidy():
    for a, b in (("KENYON Avenue", "Kenyon Avenue"), ("3823 7Th Street", "3823 7th Street"), ("W STATE ST", "W State St"), ("Á Stongum", "Á Stongum"), ("葵一丁目", "葵一丁目")):
        assert ad._tidy(a) == b
    assert ad._town({"address_levels": json.dumps([{"value": "FO"}, {"value": "Sørvágur"}])}) == "Sørvágur"
    assert ad.tile_id(0, 0, 0) == 0 and [ad.tile_id(1, *p) for p in ((0, 0), (0, 1), (1, 1), (1, 0))] == [1, 2, 3, 4]


async def test_the_map_asks_home_assistant(hass, hass_ws_client):
    fl = await _setup(hass)
    web = Web(ROW)
    fl.addresses._fetch = web
    fl.addresses._path = hass.config.path("family_locator", "addresses-test.db")
    ws = await hass_ws_client(hass)
    hass.config_entries.async_update_entry(fl.entry, options={"private_mode": True})
    await hass.async_block_till_done()
    fl = hass.data["family_locator"]
    fl.addresses._fetch, fl.addresses._path = web, hass.config.path("family_locator", "addresses-test.db")
    await ws.send_json_auto_id({"type": "family_locator/geocode", "lat": LAT, "lon": LON})
    assert (await ws.receive_json())["error"]["code"] == "not_here" and web.asked == []
    hass.config_entries.async_update_entry(fl.entry, options={})
    await hass.async_block_till_done()
    fl = hass.data["family_locator"]
    fl.addresses._fetch, fl.addresses._path = web, hass.config.path("family_locator", "addresses-test.db")
    await ws.send_json_auto_id({"type": "family_locator/geocode", "lat": LAT, "lon": LON})
    assert (await ws.receive_json())["result"]["address"]["short"] == "10 Oak Street"
    fl.addresses.close()
    import os
    os.remove(fl.addresses._path)
