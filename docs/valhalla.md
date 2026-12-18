# Use your own road server (Valhalla)

Clan Radar draws trips along the roads and works out the drive home with free public road services. They see the trip's
locations. If you run your own [Valhalla](https://github.com/valhalla/valhalla) server at home, it does this instead and
those routing requests go to the server you configured, not public road services.

Most families don't need this. It takes a computer that's always on, and some comfort with Docker. If you only want to stop
the public lookups, turn on [Private mode](private-mode.md).

## Good to know first

- **Nothing falls back to the public road services.** Once your server is set, they're never asked. If your server is off or
  has no map of the area, trips are drawn as the phone recorded them and there's no drive time home.
- **Admins are told when it's off.** Once it hasn't answered its `/status` for about two minutes, Home Assistant
  administrators get a push, **Your road server isn't answering**, and
  a yellow note at the top of the map and in **⋮ → Troubleshooting** until it's back. Another push says when it's
  answering again.
- **Private mode works with it.** You keep trip lines and the drive home.
- **It only knows the map you give it.** A trip to another state needs that state's map too.
- Your phones never talk to it. Home Assistant does, so it works away from home too.
- Map pictures and street names are separate. For street names, see [your own address server](address-server.md).

## 1. Run Valhalla

With Docker Compose:

```yaml
services:
  valhalla:
    image: ghcr.io/valhalla/valhalla-scripted:latest
    container_name: valhalla
    restart: unless-stopped
    ports:
      - "8002:8002"
    volumes:
      - ./valhalla:/custom_files
    environment:
      tile_urls: "https://download.geofabrik.de/north-america/us/ohio-latest.osm.pbf"
      build_elevation: "False"
```

- Put your own state or country in `tile_urls`. Find it at [Geofabrik](https://download.geofabrik.de/). For more than one,
  put a space between the addresses.
- The first start downloads the map and builds it. That can take an hour or more and several GB of memory. Later starts are
  quick.
- Don't open this port on your router.

Check it: open `http://192.168.1.10:8002/status` in a browser, with your own address in it. It should answer with a version.

## 2. Tell Clan Radar

1. In Home Assistant go to **Settings → Devices & services → Clan Radar → Configure → Tracking settings**.
2. Type your server's address in **Your own road server**, for example `http://192.168.1.10:8002`. If you have two, put a
   comma between them: the second is asked when the first can't help.
3. Save, then refresh any Clan Radar map that's open.

It has to be an address inside your home: a local IP address or a name like `valhalla.local`. Addresses on the internet are
refused on purpose, so a typing mistake can't send your family's locations to somebody else's server.

To go back to the public ones, empty the box and save.

## It doesn't work

- **Trips are straight lines between points.** Check `/status` as above **from the computer running Home Assistant**, and that
  the map you downloaded covers that trip. Clan Radar tries again after about 5 minutes.
- **Only some of a trip follows the road.** The rest was off-road, or outside your map. That's drawn as recorded.
- **Older trips look the same as before.** Lines a phone or browser already worked out are kept on that device.
