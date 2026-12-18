# Use your own address lookup server

Clan Radar turns locations into street names with OpenStreetMap's free public service, Nominatim. If you run your
own Nominatim or Photon server, you can use that instead. Most families don't need this: the public one works without any setup.

## What you need

A server that answers like Nominatim, with `/reverse` (a spot to an address) and `/search` (an address to a spot).
Alternatively, use [Photon](https://github.com/komoot/photon), usually on port 2322, with /reverse and /api.
Your Home Assistant must be able to reach it. Your phones don't need to.

## Turn it on

1. In Home Assistant go to **Settings → Devices & services → Clan Radar → Configure → Tracking settings**.
2. Type your server's address in **Your own address lookup server**, for example `http://192.168.1.10:8080`.
   An address ending in `/reverse` works too.
3. Select Nominatim or Photon.
4. Save, then refresh any Clan Radar map that's open.

To go back to the public one, empty the box and save.

## Good to know

- **Nothing falls back to the public service.** If your server is off, street names are missing until it's back.
  Once it hasn't answered its `/status` for about two minutes, Home Assistant administrators get a push, **Your address
  server isn't answering**, and a note at the top of the map and
  in **⋮ → Troubleshooting** while that's happening. Another push says when it's back.
- Your Home Assistant asks your server, so it works away from home and with plain `http` addresses.
- Street names a phone or browser already looked up are kept there and aren't asked for again.
- If your server has no `/search`, finding a place by typing its address won't work. Move the map to the spot instead.
- **This covers addresses only.** Trip lines and drive times use public services unless you configure [Valhalla](valhalla.md) or enable [Private mode](private-mode.md). Map pictures still use the public services listed in
  [SECURITY.md](../SECURITY.md#outside-services-the-map-uses).

## It doesn't work

Open this from the computer running Home Assistant, with your own address in it. It should show an address:

`http://192.168.1.10:8080/reverse?format=jsonv2&lat=41.25&lon=-82.61`

For Photon: `http://192.168.1.10:2322/reverse?lat=41.25&lon=-82.61`

If your server uses `https`, it needs a certificate Home Assistant trusts.
