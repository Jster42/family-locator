# How Clan Radar keeps your family's locations private

Clan Radar keeps the location database in Home Assistant. This development version also offers optional hosted connectivity and browser sharing; those have a different privacy boundary from direct access.
This page explains exactly where location data goes, who could see it, and what you can change.

## The short version

- **Your location database is stored in Home Assistant.** Direct mode needs no ClanRadar account. Optional hosted connectivity uses clanradar.net (with trailvyu.com as a fallback). Optional browser sharing sends authorized location data to that service.
- **OwnTracks reports configured with encryption** are encrypted on the phone and sent over HTTPS. A relay cannot decrypt the encrypted report without the phone key. The browser API and non-OwnTracks sources do not have that end-to-end protection.
- **Each phone has its own secret address.** Nobody can send fake locations or read anyone's location without it.
- **Setup links work once and expire**, and you can cut off any phone instantly.

## Where a location goes, step by step

1. **The phone records a location** with the free, open-source OwnTracks app. OwnTracks has no ads and no tracking of its own.
2. **The phone sends it over HTTPS** to your Home Assistant's remote address, either:
   - **ClanRadar hosted connection (optional):** Home Assistant opens an outbound authenticated WebSocket to clanradar.net (fallback trailvyu.com); registered phone and setup requests are forwarded to Home Assistant.
   - **Home Assistant Cloud (Nabu Casa):** the location travels encrypted to Nabu Casa's relay, which passes it
     straight to your Home Assistant through the encrypted connection your Home Assistant keeps open.
     The path uses encrypted transport.
   - **Cloudflare Tunnel or your own domain:** works the same way through Cloudflare or your own server.
   Your router never needs a port opened.
3. **Your Home Assistant stores it** in a small database file in your Home Assistant configuration folder
   (`clan_radar/points.db`). Points older than your chosen retention period (90 days by default, adjustable in
   the integration's options) are deleted automatically.

**What a relay can see:** Encrypted OwnTracks report contents are protected by the phone’s key. The hosted relay sees connection and webhook metadata. The Home Assistant connection client rejects unencrypted phone reports; a misconfigured phone may still send plaintext to the hosted edge before that rejection. This integration cannot independently verify hosted-edge filtering or logging. It terminates the transport connection; this is not a general end-to-end guarantee.

## Optional hosted connection and household web access

- Direct Home Assistant remote access works without registering a ClanRadar household. Hosted mode sends the household name, email, password and generated installation identity to the registration service over HTTPS. Home Assistant does not save the household password; it retains installation credentials for reconnecting.
- Hosted phone requests must be encrypted even before the phone has ever connected. Hosted setup omits saved-place coordinates, sending them in encrypted replies after successful enrollment. Direct phone connections retain their existing behaviour. Household browser sharing is a separate authorised API.
- Hosted mode uses only registered phone/setup webhook routes, not a general Home Assistant reverse proxy. Apple Find My enrollment uses a separate direct HTTPS Home Assistant link; Apple credentials and enrollment links are not sent through the hosted relay.
- New households do not share any member locations with the household portal by default. Existing saved choices are unchanged by an upgrade. In **Settings → Devices & services → ClanRadar → Configure → Tracking settings**, choose consenting members, or explicitly enable all current and future members. History and driving reports require a separate permission (off by default). Sharing with all members should only be used with their permission, including future additions.
- Anyone signed in to that household account can see the shared members. There are no separate per-viewer household permissions. The integration checks the member allowlist and history permission before returning data and rechecks history permission after database reads. Deselect members, switch off all-member sharing and history, or switch to direct access to stop future web access. Previously viewed or downloaded data cannot be recalled.
- Removing a member immediately excludes them from new hosted requests and clears their explicit sharing selection. A new member with the same name must be selected again unless all current and future members were explicitly enabled. Retained history reserves the former member ID and is not assigned to a replacement. Previously downloaded data cannot be recalled.
- The hosted service can read the authorized browser response (including name, coordinates, timestamps, battery, speed and permitted trip/driving data). HTTPS/WSS protects it during transport, but it is not end-to-end encrypted against the service. Coordinates are fetched on demand from Home Assistant; this repository cannot independently verify hosted-service logs, caching, retention, backups or deletion. Keep the household account and Home Assistant backups private.
- The browser card avoids public precise route matching, drive-home lookup and address lookup regardless of the Private mode setting; map providers still receive the viewed map area.
- **Private mode** (off by default) is an administrator-controlled setting that disables public road and address lookups in Home Assistant. It does not disable configured private geocoders or Valhalla routing, optional hosted connectivity or consented browser sharing. See [Private mode](docs/private-mode.md). Open cards refresh policy periodically; already sent requests and cached results cannot be recalled.

## Who can see a family member's location

- People you allow in Home Assistant who open the Clan Radar map (you decide who has a Home Assistant login).
- Other members of the family, in the OwnTracks app's own map, because Clan Radar shares the family's latest
  positions back to each connected phone.
- Kids can be marked as kids: they can't create alerts or manage anything, and they never receive the parents'
  safety alerts. This is a ClanRadar setting only: it never changes their Home Assistant login. A kid whose login is an
  administrator can still see and change everything; the map warns you. Change administrator settings in **Settings → People**.

### Permissions for each login

Admins always see everything. For every other Home Assistant login, an admin can tap that person on the map and open
**Permissions** (or use **Permissions for other logins** under Phones, for a wall tablet or guest account) to choose:

- **Who they can see on the map:** everyone, or only the people you pick. A login always sees itself.
- **Trip history:** trips of everyone they can see, only their own trips, or none.
- **Follow live:** whether they can follow someone live, which switches that person's phone to high-accuracy
  tracking for 15 minutes.

Clan Radar checks these rules inside Home Assistant for every request, so hiding a button isn't the only thing
standing in the way. The `clan_radar.watch` and `clan_radar.test_crash_alert` actions are admin-only when
a person runs them (automations and scripts can still use them).

The `clan_radar.check_in` action can be run by anyone, but only for themselves: a login can check in only the
person it's linked to, an admin can't check in someone else, and an automation with no login behind it can't check
anyone in. A check-in goes only to logins that turned on **Get check-ins**, only to their own phones, and only if
they're allowed to see that person, checked again each time one is sent. The place typed in a check-in is kept with
the location history and also passes through the `clan_radar_check_in` event and the push notification (see
[docs/check-ins.md](docs/check-ins.md#where-a-check-ins-place-goes)).

Logins that already existed when you updated to 0.3.0 keep everything they could do before. A family member's
login added after that (one whose person has a phone) starts with "see everyone, only their own trips, no live"
until an admin changes it. A login without a phone, such as a wall display or kitchen tablet, is treated as a family
screen and sees everything by default (it still can't change settings). If you give a guest a login without a
phone, limit it under **Phones → Permissions for wall displays and other logins**.

**What this can't do:** Home Assistant shows every login the current state of every device tracker, and it keeps a
short location history of its own (10 days by default) that any login can open on its Map and History pages. Home
Assistant has no way to hide one person's entities from another non-admin login. So these permissions block Family
Locator's 90-day trip history and live tracking, and tidy up what the map shows, but someone who goes looking in
Home Assistant's own pages can still find where a person is right now. Only give Home Assistant logins to people
you trust with that.

## Setup links and phone secrets

- Every person gets a **unique, random secret address** (48 hex characters) that their phone uses to send locations.
  Without it, nothing can be sent in their name.
- **Setup links are one-time and expire after 24 hours.** Once the phone connects, the link stops working.
- **"New phone"** makes a fresh link and immediately disconnects the old phone's secret address.
  **"Remove"** deletes the person, their secret address, their device in Home Assistant and (by default) their history.

## Outside services the map uses

Some features use free public services. They receive no names or account details, but they do see what they are
asked for:

| Feature | Service | What it receives |
|---|---|---|
| Satellite and street map tiles | Esri, OpenFreeMap | The map area being viewed |
| Street addresses and place names | Overture Maps and OpenFreeMap | Which neighbourhood (1-2 km across) Home Assistant downloads, once. Never a spot. The house is found at home |
| Typing an address to add a place | OpenStreetMap Nominatim | What you typed |
| Trip lines that follow the roads, and the drive time home | OSRM (project-osrm.org, routing.openstreetmap.de) | The trip's points / the start and home coordinates |
| "Are you OK?" and alert notifications | The Home Assistant app's push service (Google Firebase on Android, Apple on iPhone) | The notification text |

You can use your own Nominatim or Photon server for street addresses, with no fallback to the public one: see
[docs/address-server.md](docs/address-server.md). Using your own OSRM is on the wish list for a future version.

The map library itself (MapLibre GL, BSD-3 licence) ships inside the integration and is served by your own Home
Assistant, so no code is downloaded from a CDN when the map opens.

## End-to-end encryption (on by default)

Compatible OwnTracks phones set up with encryption enabled **encrypt location reports on the phone** before sending it, using a
secret key that only your Home Assistant and that phone have (libsodium "secretbox": XSalsa20-Poly1305, the same
encryption OwnTracks uses everywhere). A relay cannot decrypt those encrypted report contents without the phone key, and anything your Home Assistant sends back to the phone (the family's latest
positions, live-tracking switches) is encrypted the same way.

- **The key never touches a server on the way.** It is placed after the `#` in the setup link. Browsers never send
  that part of a link to any server, so the setup page adds the key to OwnTracks right on the phone.
  Whoever you send the link to (by text, email, ...) is the only one who receives it, so send it privately.
- **A new key with every setup link.** "New phone" makes a new key and the old one stops working.
- **No downgrade.** Once a phone has sent encrypted data, Clan Radar refuses any unencrypted message in its name.
  Messages with the wrong key are dropped.
- The setup page shows a lock when encryption is on, and the Phones list on the map marks each encrypted phone.

## Reporting a security problem

Clan Radar handles family locations, so security reports are very welcome. **Please report security or privacy
problems privately**, not in a public issue: the **Security** tab of this repository → **Report a vulnerability**.

Include what you found, how to reproduce it, and which version you're on (⋮ → What's new in the card). You'll get an
answer within a few days, and credit in the release notes if you'd like it.

In scope: the integration (`custom_components/clan_radar`) and its card, the setup and Find My pages it serves,
the webhooks phones send locations to, and the hosted connection client and browser access API. Problems in OwnTracks, the Home Assistant apps, Home Assistant itself or
Apple's Find My belong with those projects, but tell us too if Clan Radar makes them worse.

## People located without OwnTracks

An admin can choose to locate someone with Google Maps location sharing, the Home Assistant app or another tracker
instead of OwnTracks (see [docs/google-maps.md](docs/google-maps.md)). Their locations are **not** end-to-end
encrypted by Clan Radar: with Google Maps, Google has them first, and Home Assistant keeps a Google sign-in file
(use a Google account made just for this). Clan Radar shows this warning before anyone is switched, and the
Phones list shows each person's source. Everyone on OwnTracks is unaffected.

## Find My (iPhones)

People can sign in to their own Apple Account on their setup link so Clan Radar can locate their iPhone through
Find My ([docs/find-my.md](docs/find-my.md)). Apple enrollment must use a direct HTTPS Home Assistant address, not the hosted relay. The Apple password is never logged or shown. It's used once and thrown
away, unless the person ticks **Keep me signed in**: then it's stored encrypted (Fernet) in
`.storage/clan_radar_findmy/<person>/keep.bin`, with the key in `.storage/clan_radar_findmy/.key` (both mode
600), and used only to sign back in when Apple ends the session. The key is on the same machine, so anyone with full
access to the Home Assistant files or backups could decrypt it. **Stop Find My** deletes it, and so does a sign-in
Apple rejects for a wrong password. An unfinished sign-in leaves nothing behind.
Home Assistant keeps Apple's session in `.storage/clan_radar_findmy/<person>`; anyone with full access to the
Home Assistant files could misuse it while it's valid. Each setup link allows 5 wrong passwords or codes, then stops
working. **Stop Find My** deletes the session. Find My locations are not end-to-end encrypted by Clan Radar.


Configured [Valhalla](docs/valhalla.md) routing never falls back to public road services. [OwnTracks Recorder](docs/import-owntracks.md) imports are administrator-only and intended for local-network servers.
