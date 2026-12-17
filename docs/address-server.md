# Use your own address lookup server

Clan Radar turns locations into street names with OpenStreetMap's free public service, Nominatim. If you run your
own, you can use that instead. Most families don't need this: the public one works without any setup.

## What you need

A server Home Assistant can reach. Phones don't need to. Two backends are supported:

| Type in **Configure** | Speaks | Example URL |
|---|---|---|
| **nominatim** (default) | Nominatim `/reverse` and `/search` with `format=jsonv2` | `http://192.168.1.10:8080` |
| **photon** | Photon `/reverse` and `/api` (GeoJSON) | `http://192.168.1.10:2322` |

Photon is common on home NAS setups (Dawarich, [photon-docker](https://github.com/rtuszik/photon-docker), etc.). Clan Radar
asks Photon from Home Assistant and turns the answer into the same shape the map already uses.

## Turn it on

1. In Home Assistant go to **Settings → Devices & services → Clan Radar → Configure**.
2. Type your server's address in **Your own address lookup server**, for example `http://192.168.1.10:8080`.
   An address ending in `/reverse`, `/search` or `/api` works too.
3. Set **Address server type** to **nominatim** or **photon** to match what you run.
4. Save, then refresh any Clan Radar map that's open.

To go back to the public one, empty the address box and save.

## Good to know

- **Nothing falls back to the public service.** If your server is off, street names are missing until it's back.
- Your Home Assistant asks your server, so it works away from home and with plain `http` addresses.
- Street names a phone or browser already looked up are kept there and aren't asked for again.
- If Nominatim has no `/search`, or Photon has no `/api`, finding a place by typing its address won't work. Move the
  map to the spot instead.
- **This covers addresses only.** Trip lines, drive times and map pictures still use the public services listed in
  [SECURITY.md](../SECURITY.md#outside-services-the-map-uses).

## It doesn't work

**Nominatim** — open this from the computer running Home Assistant. It should show an address:

`http://192.168.1.10:8080/reverse?format=jsonv2&lat=41.25&lon=-82.61`

**Photon** — same idea:

`http://192.168.1.10:2322/reverse?lat=41.25&lon=-82.61`

If your server uses `https`, it needs a certificate Home Assistant trusts.
