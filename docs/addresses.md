# How Clan Radar finds an address

Your Home Assistant finds the house itself. Nobody is asked where your family is.

## How it works

1. The first time someone is in a neighbourhood, Home Assistant downloads a small map of it, about 1-2 km across.
2. It keeps that map, for up to 600 neighbourhoods, and looks for new house numbers every four months.
3. Every address after that is found at home, even without internet.

The services the maps come from see which neighbourhood was downloaded and your internet address. They don't see a
spot, a person, or when someone was there.

## Where the house numbers come from

- **Official addresses** from governments in 41 countries, collected by [Overture Maps](https://overturemaps.org). Good coverage in
  most of the United States, Canada, Mexico, Brazil, Australia, New Zealand, Japan and much of Europe.
- **OpenStreetMap**, through [OpenFreeMap](https://openfreemap.org), everywhere else, and for street, town and business names.

Both are free and need no account. Some countries and some US counties have no official list you can use freely. There
you get the house numbers people have added to OpenStreetMap, and otherwise just the street.

**A missing number means nobody has put that house on the map.** Clan Radar shows the street instead of guessing.

## Wrong or missing number?

Tap the person, then **Wrong address?**, and type the right one. It's kept for everyone and always wins. For a saved
place, set it under **Edit → Address to show**. To fix it for the whole world, add the house on
[openstreetmap.org](https://www.openstreetmap.org).
