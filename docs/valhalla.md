# Optional local Valhalla (road matching)

By default, Family Locator draws trip lines and estimates the drive time home using the free public
[OSRM](https://project-osrm.org/) servers. Coordinates leave your home for that. You can instead point
Family Locator at your own [Valhalla](https://github.com/valhalla/valhalla) instance on your LAN so those
requests stay inside your network.

## What it does

- **Trip lines** and **driving-report routes** ask Home Assistant first; Home Assistant asks Valhalla.
  Phones never talk to Valhalla (they often cannot reach a LAN-only host).
- **Drive time home** on the People list uses Valhalla when it is configured, then falls back to public OSRM.
- Leave the setting empty to keep today’s public OSRM behaviour unchanged.

## Set it up

1. Run Valhalla somewhere your Home Assistant can reach (same LAN or Docker network), with the usual HTTP
   `/route` and `/trace_route` endpoints.
2. In Home Assistant: **Settings → Devices & services → Family Locator → Configure**.
3. **Local Valhalla**: paste one or more `/route` URLs, comma-separated, for example:

   `http://192.168.1.67:8003/route`

   If a URL has no `/route` suffix, Family Locator adds it. `/trace_route` is derived automatically.
4. Save. No restart is required for the option itself; reload the Family Locator integration (or restart
   Home Assistant) if the card still uses the old behaviour after a code update.
5. Hard-refresh the Family Locator dashboard (or reset the Companion app frontend cache) so the map card
   reloads.

## Notes

- Matching is limited to a regional bounding box around the north-eastern US used when this was first wired
  up; trips clearly outside that box still use public OSRM. Broadening the box (or making it configurable)
  can follow if people need it elsewhere.
- If Valhalla is down or cannot match a sparse trace, Family Locator falls back to public OSRM for that
  request.
- Map **tiles** and street **names** are unchanged (Esri / OpenFreeMap / Nominatim). This option only covers
  road matching and drive-time routing.

See also [SECURITY.md](../SECURITY.md) (what still leaves your home) and
[troubleshooting.md](troubleshooting.md) (“Trip lines look wrong”).
