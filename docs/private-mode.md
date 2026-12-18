# Private mode

Clan Radar keeps your family's history on your own Home Assistant. To draw trips along the roads, work out the drive
time home and show street names, it asks free public map services about coordinates. They never get a name, but they
do see the coordinates.

Private mode stops those lookups.

## Turn it on

It's off until an admin turns it on.

1. On the Clan Radar map tap **⋮ → Settings**.
2. Tick **Private mode**. It shows what will change.
3. Tap **OK** to turn it on, or **Cancel** to leave it off.

It's for the whole family, and only an admin can change it. To turn it off, untick it. A map that's already open on
another phone or tablet can take a moment to follow. Refresh it to be sure.

## What changes

- **Trips** are drawn exactly as the phone recorded them, so corners can look cut off.
- **Drive time and miles home by road** aren't shown.
- If you have [your own road server](valhalla.md), both keep working: private mode works with it.
- **Street names** aren't looked up. Your saved places still show their names. To keep street names, use
  [your own address lookup server](address-server.md): private mode works with it.
- **Typing an address** to add a place is off, unless you have your own address server. Move the map to the spot instead.

Trip lines and street names a phone or browser already looked up are kept on that device and still show.

## What still leaves your home

- **Map pictures.** The street, satellite and 3D maps come from Esri and OpenFreeMap. They see which area of the map is
  being viewed, and your internet address, but not who is there or that anyone is.
- **Notifications** go through Google (Android) or Apple (iPhone), like any app's. A crash alert includes the spot, so
  the family can open it in Maps. Tapping **Open in Maps** opens it in Google Maps.
- **How phones connect**, and services you chose yourself, such as Find My or Google Maps location sharing, work as
  before.

All of it is listed in [SECURITY.md](../SECURITY.md#outside-services-the-map-uses).
