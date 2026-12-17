# Use your own address lookup server

Clan Radar turns coordinates into street names with OpenStreetMap’s free public
[Nominatim](https://nominatim.org/) service. Most families can leave that as-is.

If you already run a geocoder at home (or want street-name lookups to stay on your LAN), point Clan Radar
at it under **Configure**. Home Assistant does the lookups; phones never call your geocoder.

## Backends

| **Address server type** | Speaks | Typical URL |
|---|---|---|
| **nominatim** (default) | Nominatim `/reverse` + `/search` (`format=jsonv2`) | `http://192.168.1.10:8080` |
| **photon** | Photon `/reverse` + `/api` (GeoJSON) | `http://192.168.1.10:2322` |

Photon is common on home NAS boxes ([photon-docker](https://github.com/rtuszik/photon-docker), Dawarich, etc.).
Clan Radar maps Photon’s GeoJSON into the same shape the map already expects.

**Important:** when a URL is set, Clan Radar does **not** fall back to public Nominatim. If your server is down,
street names stay blank until it is back.

This option is **addresses only**. Trip lines and drive time home are separate — optional local Valhalla is
[valhalla.md](valhalla.md).

---

## Photon (recommended for many home labs)

### 1. Run Photon

Example with [photon-docker](https://github.com/rtuszik/photon-docker). Pick a `REGION` that covers your family
(smaller = less disk and faster first download):

```yaml
services:
  photon:
    image: rtuszik/photon-docker:latest
    container_name: photon
    restart: unless-stopped
    ports:
      - "2322:2322"
    environment:
      # Examples: us, north-america, europe, or a country code Photon supports
      REGION: us
      UPDATE_STRATEGY: PARALLEL
      UPDATE_INTERVAL: 720h
    volumes:
      - photon_data:/photon/data

volumes:
  photon_data:
```

Notes:

- First start downloads a large index. Give the volume enough disk (region-dependent; US is many GB).
- Home Assistant must reach `http://<host>:2322`. Same LAN or Docker network is fine; phones do not need access.
- Prefer binding to a LAN address if your host firewall allows (`192.168.x.x:2322:2322`).

### 2. Smoke-test from the Home Assistant host

```bash
curl -sS "http://192.168.1.67:2322/reverse?lat=42.1015&lon=-72.5898"
```

You should get a GeoJSON `FeatureCollection` with at least one feature. Typed search:

```bash
curl -sS "http://192.168.1.67:2322/api?q=Boston%20Common&limit=5"
```

### 3. Point Clan Radar at it

1. **Settings → Devices & services → Clan Radar → Configure**
2. **Your own address lookup server:** `http://192.168.1.67:2322`  
   (A trailing `/reverse` or `/api` is stripped automatically.)
3. **Address server type:** **photon**
4. Save, then hard-refresh the Clan Radar map (or reset the Companion frontend cache).

---

## Nominatim-compatible server

Any server that answers like public Nominatim works:

- `GET /reverse?format=jsonv2&lat=…&lon=…`
- `GET /search?format=jsonv2&q=…` (needed for “type an address” on the map)

Self-hosted options include the official Nominatim Docker images / mediagis stacks. Point **Address server type**
to **nominatim** and set the base URL (for example `http://192.168.1.10:8080`).

Smoke-test:

```bash
curl -sS "http://192.168.1.10:8080/reverse?format=jsonv2&lat=42.1015&lon=-72.5898"
```

---

## Turn it off

Empty **Your own address lookup server** and save. The map goes back to public Nominatim from the browser.

## Good to know

- Lookups go **card → Home Assistant → your server**, so plain `http://` on the LAN works even when the UI is `https`.
- The card caches recent labels in the browser; a bad answer can linger until you move far enough or clear site data.
- If Photon has no `/api` (or Nominatim has no `/search`), typed place search will fail; you can still reverse-geocode
  by moving the map / following people.
- `https` geocoders need a certificate Home Assistant trusts.

## It does not work

| Symptom | What to check |
|---|---|
| Blank addresses everywhere | URL empty? Server down? Wrong **Address server type** (photon vs nominatim)? |
| Curl works, Clan Radar does not | Use the URL **Home Assistant** can resolve (HA container DNS vs your laptop) |
| Reverse works, typed search does not | Photon needs `/api`; Nominatim needs `/search` |
| Option / backend missing | Update Clan Radar to a release that includes the Photon backend |

See also [SECURITY.md](../SECURITY.md) and [valhalla.md](valhalla.md) for the rest of the map’s outside services.
