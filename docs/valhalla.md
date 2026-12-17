# Optional local Valhalla (road matching)

By default, Clan Radar draws trip lines and estimates drive time home using free public
[OSRM](https://project-osrm.org/) servers. Those requests send coordinates off your LAN. You can point
Clan Radar at your own [Valhalla](https://github.com/valhalla/valhalla) instance so trip matching and
drive-time routing stay on your network.

Phones never talk to Valhalla. The map card asks Home Assistant; Home Assistant asks Valhalla.

## What it covers

| Feature | With Valhalla set | If Valhalla misses or is down |
|---|---|---|
| Trip lines / driving-report routes | HA → Valhalla first | Public OSRM |
| Drive time home (People list) | HA → Valhalla first | Public OSRM |
| Map tiles | Unchanged (Esri / OpenFreeMap) | — |
| Street names | Unchanged (Nominatim, or your [address server](address-server.md)) | — |

Leave **Local Valhalla** empty to keep public OSRM only.

## 1. Run Valhalla

Home Assistant must reach the HTTP API (`/route` and `/trace_route`). Same LAN or Docker/Supervisor network is fine.

### Docker Compose (common home setup)

Use the maintained Valhalla image and a regional OpenStreetMap extract (planet is huge):

```yaml
services:
  valhalla:
    image: ghcr.io/nilsnolde/docker-valhalla/valhalla:latest
    container_name: valhalla
    restart: unless-stopped
    ports:
      - "8003:8002"
    volumes:
      - valhalla_data:/custom_files
    environment:
      # First build: False (downloads/builds tiles). After tiles exist: True.
      use_tiles_ignore_pbf: "False"
      tile_urls: "https://download.geofabrik.de/north-america/us/massachusetts-latest.osm.pbf"
      build_elevation: "False"
      build_admins: "False"
      build_time_zones: "False"
      serve_tiles: "True"
    # First build often needs ~6–8 GB RAM. After tiles exist, 2 GB is usually enough.
    mem_limit: 8g

volumes:
  valhalla_data:
```

Tips:

- Pick a [Geofabrik](https://download.geofabrik.de/) extract that covers where your family drives. Multiple states = larger disk and longer first build.
- After the first successful tile build, set `use_tiles_ignore_pbf: "True"` and drop `mem_limit` (for example `2g`) so restarts serve tiles instead of rebuilding.
- Publish only on your LAN if you can (`192.168.x.x:8003:8002`), not the whole internet.
- The container listens on **8002** inside; map host port **8003** (or any free port) in `ports:`.

Other options that work the same way: a Valhalla HA add-on, or any host that exposes Valhalla’s HTTP API.

### Smoke-test from the Home Assistant host

Replace the IP/port with yours. A good `/route` answer has a `trip` object (not an `error`):

```bash
curl -sS -X POST "http://192.168.1.67:8003/route" \
  -H "Content-Type: application/json" \
  -d '{"locations":[{"lat":42.1015,"lon":-72.5898},{"lat":42.2500,"lon":-72.4000}],"costing":"auto","units":"miles"}'
```

`/trace_route` is used for map-matching trip lines; Clan Radar derives that URL from `/route` automatically.

## 2. Point Clan Radar at it

1. **Settings → Devices & services → Clan Radar → Configure**
2. **Local Valhalla**: one or more `/route` URLs, comma-separated, for example:

   `http://192.168.1.67:8003/route`

   If you omit `/route`, Clan Radar adds it. `/trace_route` is derived automatically.
3. Save. Reloading the integration (or restarting Home Assistant) is only needed after you **update** the integration files; changing this option alone is enough once 0.8.12+ is installed.
4. Hard-refresh the Clan Radar dashboard (or Companion → reset frontend cache) so the card reloads.

## Check that it is working

- Open a recent **trip** in an area your Valhalla tiles cover. The line should follow roads. In developer tools → WebSocket, `family_locator/match` returns `"source": "trace"` or `"route"` (not `"none"`) when Valhalla handled it.
- Drive time home on the People list should still show a duration when Valhalla can route; if Valhalla cannot, public OSRM is used for that request.
- Trips **outside** your extract (or with a sparse GPS trace Valhalla cannot snap) fall back to OSRM. That is expected.

## It does not work

| Symptom | What to check |
|---|---|
| Always straight lines / `"source": "none"` then OSRM | Valhalla URL wrong; HA cannot reach host; tiles not built yet; trip outside extract |
| `/route` curl returns `error` / 400 | Points outside tiles, or tiles still building |
| Works on LAN curl, not from Clan Radar | URL in Configure must be what **Home Assistant** can resolve (use the HA host’s view of the IP/DNS, not only your laptop’s) |
| Option missing | Integration older than the Valhalla release — update Clan Radar |

## Privacy

Coordinates for trip matching and drive-time home stay on your LAN when Valhalla answers. Public OSRM still sees coordinates when Valhalla is empty, down, or cannot match. Map tiles and street names are separate — see [address-server.md](address-server.md) and [SECURITY.md](../SECURITY.md).
