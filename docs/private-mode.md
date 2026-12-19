# Private mode

ClanRadar keeps your family's history on your own Home Assistant. To draw trips along the roads, work out the drive
time home, it asks free public map services about coordinates. They never get a name, but they
do see the coordinates.

Private mode stops those lookups.

## Turn it on

It's off until an admin turns it on.

1. On the ClanRadar map tap **⋮ → Settings**.
2. Tick **Private mode**. It shows what will change.
3. Tap **OK** to turn it on, or **Cancel** to leave it off.

It's for the whole family, and only an admin can change it. To turn it off, untick it. A map that's already open on
another phone or tablet can take a moment to follow (the map polls approximately every 30 seconds). Refresh it to be sure; requests already sent cannot be recalled.

## What changes

- **Trips** are drawn exactly as the phone recorded them, so corners can look cut off, unless you configure [your own Valhalla road server](valhalla.md).
- **Drive time and miles home by road** aren't shown without your own Valhalla server.
- **Street names** come only from neighbourhood maps your Home Assistant already has ([how that works](addresses.md)).
  New ones aren't downloaded, so somewhere new shows no address. [Your own address lookup server](address-server.md) works too.
- **Typing an address** to add a place is off, unless you have your own address server. Move the map to the spot instead.

Previously cached street names and trip lines may remain on your device. Refresh the map to apply the current routing policy.

## Hosted relay and browser access

Private mode does not disable optional hosted connectivity or change your household sharing selections. The read-only household browser card skips public address and road lookups regardless of this setting. If you enable household web sharing, the hosted service can still read the authorized location data and separately permitted history; sharing is not end-to-end encrypted. To stop sharing those locations, disable web sharing in Tracking settings.

## What still leaves your home

- **Map pictures.** The street, satellite and 3D maps come from Esri and OpenFreeMap. They see which area of the map is
  being viewed, and your internet address, but not who is there or that anyone is.
- **Notifications** go through Google (Android) or Apple (iPhone), like any app's. A crash alert includes the spot, so
  the family can open it in Maps. Tapping **Open in Maps** opens it in Google Maps.
- **How phones connect**, and services you chose yourself, such as Find My or Google Maps location sharing, work as
  before.

All of it is listed in [SECURITY.md](../SECURITY.md#outside-services-the-map-uses).
