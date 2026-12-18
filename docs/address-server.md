# Use your own address lookup server

Clan Radar turns locations into street names with OpenStreetMap's free public service, Nominatim. If you run your
own Nominatim or Photon server, you can use that instead. Most families don't need this: the public one works without any setup.

## What you need

Either of these:

- **Nominatim**, or a server that answers like it, with `/reverse` (a spot to an address) and `/search` (an address to a
  spot). Usually on port 8080.
- **[Photon](https://github.com/komoot/photon)**, for example the one that comes with Dawarich. Usually on port 2322.

Your Home Assistant must be able to reach it. Your phones don't need to.

## Turn it on

1. In Home Assistant go to **Settings → Devices & services → Clan Radar → Configure**.
2. Type your server's address in **Your own address lookup server**, for example `http://192.168.1.10:8080`.
   An address ending in `/reverse` works too.
3. Pick **Nominatim** or **Photon** under it.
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
- **This covers addresses only.** Trip lines and drive times still use public services, unless you also use
  [your own road server](valhalla.md) or turn on [Private mode](private-mode.md). Map pictures always do. They're listed in
  [SECURITY.md](../SECURITY.md#outside-services-the-map-uses).

## It doesn't work

Open this from the computer running Home Assistant, with your own address in it. It should show an address:

- Nominatim: `http://192.168.1.10:8080/reverse?format=jsonv2&lat=41.25&lon=-82.61`
- Photon: `http://192.168.1.10:2322/reverse?lat=41.25&lon=-82.61`

If your server uses `https`, it needs a certificate Home Assistant trusts.
