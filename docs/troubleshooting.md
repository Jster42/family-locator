# Troubleshooting and setup help

**In the card:** tap **⋮ → Troubleshooting**. It checks your own family's phones first and says exactly what to tap,
then lists common problems and everything fixed in earlier versions.

Find your problem below. Each answer starts with the most likely fix. If nothing here helps, see
[Still stuck?](#still-stuck) at the bottom.

**Jump to:** [Installing](#installing) · [Setup links](#setup-links-and-connecting-a-phone) ·
[A phone stopped reporting](#a-phone-stopped-reporting) · [Wrong or jumpy locations](#wrong-or-jumpy-locations) ·
[Alerts and the crash check](#alerts-and-the-crash-check) · [iPhone Find My](#iphone-find-my) ·
[The map card](#the-map-card) · [Units and language](#units-and-language) · [People, logins and privacy](#people-logins-and-privacy)

---

## Installing

### Clan Radar isn't in the list when I add an integration
Install it first. On Home Assistant 2026.11 and newer: **Settings → Marketplace → Add from link**, enter
`hurrell87/clan-radar` (connect GitHub if it asks), install it, then **restart Home Assistant**. On 2026.10 and
older, add it to HACS as a custom repository (see the [README](../README.md#install)). After the restart, go to
**Settings → Devices & services → Add integration → Clan Radar**.

### "Clan Radar needs your Home Assistant to be reachable from outside your home"
Phones on cellular data have to reach your Home Assistant. Turn on Home Assistant Cloud (Nabu Casa) remote
access, or set up a Cloudflare Tunnel or Tailscale. See [remote-access.md](remote-access.md), then add Family
Locator again.

### The map card says "Custom element doesn't exist: people-map-card"
The card's file hasn't loaded yet. Refresh the page (on a computer: Ctrl+F5, or Cmd+Shift+R on a Mac). In the
Home Assistant phone app: **Settings → Companion app → Reset frontend cache**, then reopen the app. If it still
doesn't show, restart Home Assistant once; Clan Radar adds the card to your dashboards when it starts.

### I updated, but the card still looks like the old version
Your browser or phone app is still holding the old card. Do the refresh above.

---

## Setup links and connecting a phone

How it works: in the map card open **Phones**, tap **+ Add person**, and send them the link. They open it on their
phone, install the free **OwnTracks** app, and tap **Connect my phone**. That's all; they never need to open
OwnTracks again. See [adding-family.md](adding-family.md) for the full walk-through.

### The setup link says "This link has expired"
Links work once and last 24 hours. In **Phones**, tap the person, then **New phone** to make a fresh link.

### Android: "External configuration loading is disabled"
In OwnTracks open ☰ → **Preferences → Remote Control** and turn on **Allow external configuration**, then tap
**Connect my phone** again.

### iPhone: "URI or file configuration not allowed"
OwnTracks for iPhone (version 26.2.3 and newer) blocks setup links until you allow them. In OwnTracks tap the
**ⓘ** button on the map, then **Settings → Remote Control**, turn on **Allow external configuration** and tap
**Continue**. Go back to the setup page and tap **Connect my phone** again. You can turn the switch back off once
the phone is connected.

### iPhone: "You need to setup your own OwnTracks server"
OwnTracks shows this the first time it opens. Tap **Continue**. Your Home Assistant is the server, and
**Connect my phone** fills in the settings.

### Tapping "Connect my phone" does nothing
OwnTracks isn't installed yet, or the link was opened inside another app's browser (Facebook, Messenger, some
email apps). Install OwnTracks, then open the link in Safari or Chrome: long-press it and choose **Open in
browser**.

### The phone connected, but the person still says "Waiting for phone to connect"
The phone hasn't sent its first location. Open OwnTracks once and tap its send button (the arrow at the top) to
send one now. Also check that location permission is **Always** / **Allow all the time**.

### A phone set up with an encrypted link stopped reporting
The link was probably opened but **Import** was never tapped, so the phone still has an old key. Tap **New phone**
and set it up again. Check that "🔒 Your location will be encrypted" shows on the page, and that the import
completes.

### Someone got a new phone
Tap them in **Phones**, then **New phone**, and send them the new link. The old phone is disconnected and their
trips so far are kept.

---

## A phone stopped reporting

### Someone shows "No signal" but their phone is fine
- **Android:** set OwnTracks battery use to **Unrestricted** (Settings → Apps → OwnTracks → Battery). Samsung,
  Xiaomi, Huawei and OnePlus phones also have their own "sleeping apps" or "auto-launch" lists; take OwnTracks off
  them. [dontkillmyapp.com](https://dontkillmyapp.com) shows the steps for each brand.
- **iPhone:** don't swipe OwnTracks closed in the app switcher, keep **Background App Refresh** on, location set to
  **Always** with **Precise Location** on, and avoid Low Power Mode.
- **Staying somewhere (0.8.7 and later):** their status stays at the place they're at, with the time they arrived, until
  they move again. Only **Phones** shows that the phone is quiet, so "No signal" on the map means they were last heard
  on the move.
- **Parked for a long time:** Clan Radar asks their Home Assistant app whether the phone is on. Without that
  app on their phone, it waits 12 hours before saying "No signal" in **Phones**.
- **iPhone set up before 0.7.0:** send a new setup link once (Phones → New phone).
- **iPhone with Find My set up as a backup:** they stay on the map through Find My, and get a reminder to reopen
  OwnTracks. See [iPhone Find My](#iphone-find-my).

### Someone shows "Phone off or battery dead"
Their last report said the battery was at 5% or less, and nothing has come since. It clears by itself when the
phone is charged and back on.

### OwnTracks shows "Error" for a moment
That's normal while Home Assistant restarts. The phone keeps its points and resends them.

### Points arrive in bursts after being out of signal
That's on purpose. OwnTracks stores points while there's no signal and sends them when it's back. They're added to
the trip and marked "Filled in after no signal".

### Updates are slow while driving
- **iPhone:** location must be **Always** with **Precise** on.
- **Android:** battery use must be **Unrestricted**.
- **Both:** tap the person on the map to follow them live. Their phone reports every few seconds for 15 minutes.
- Phones switch to live tracking on their own above a set speed (15 mph by default). Change it in
  **Settings → Devices & services → Clan Radar → Configure**.

---

## Wrong or jumpy locations

### No driving history for someone on the Home Assistant app
Check these in order:

1. **They're in the Phones list.** Only people added there get a driving report. If they aren't, tap **Add person**,
   pick their profile, and choose the Home Assistant app under **How to find them**.
2. **Their VPN stays on while they drive.** With Tailscale "serve" or another VPN, the phone can only reach Home
   Assistant while the VPN is connected. OwnTracks saves locations and sends them later, but the Home Assistant app
   doesn't, so a drive with the VPN off is lost. Keep it always on, or use Tailscale "funnel", which needs no VPN on the phone.
3. **The app may use location all the time.** Allow location **Always** with **Precise** on. On Android, also set its
   battery use to **Unrestricted**.

For complete trips and speeds, use OwnTracks: Phones → the person → **Change source**. The Home Assistant app checks in
less often, so its trips are rougher.

### Status flips between Driving, Walking and Stopped in traffic
Fixed in 0.7.7. Once someone is driving, Clan Radar keeps them **Driving** (or **Driving (stopped)**) through
stop-and-go traffic: the queue moving now and then, and staying on the road the car was on, means they're still in
the car. It changes to **Walking** when they walk away from the road after parking, or walk at a steady pace for 4
minutes with nothing faster, and to their place's name when they arrive. After 15 minutes without moving on, the
drive ends.

### Someone jumps between two places on the map
They have a second location source, usually the Home Assistant app sharing its own location. On their phone open
the Home Assistant app → **Settings → Companion app → Manage sensors**, and turn off **Background location**,
**Location zone** and **Single accurate location**. Or remove that tracker from their person under
**Settings → People**.

### The location is a few blocks off
Indoors the phone may only have Wi-Fi or cell-tower location. It sharpens once they move or go outside. On
iPhone, check **Precise Location** is on for OwnTracks. People located by Google Maps, Find My or another tracker
are less exact than OwnTracks; the person's row says which source they use.

### Live view doesn't move while they drive (iPhone)
Their phone has to switch to live tracking while driving. 0.7.0 fixed two things that stopped iPhones doing that:
encrypted iPhones ignored the switch, and iPhones only reported every few minutes. Update to 0.7.0, then send each
iPhone a new setup link once: **Phones → the person → New phone**. **⋮ → Troubleshooting** lists the iPhones that still
need it.

### I want to see every place they walked, not just trips
**⋮ → Settings → Show all movement**. Then tap the person: every saved point is drawn as a line, driving and walking in
their own colours, and **From / To** picks any time to look back at.

### Trip lines look wrong
Trip lines follow roads using the free OSRM service, or your local Valhalla if you set one under Clan Radar →
**Configure** (see [valhalla.md](valhalla.md)). If the matcher is busy or down, lines are drawn as recorded and
fixed on the next load. Off-road stretches are always drawn as recorded. Trips outside your Valhalla map extract
fall back to OSRM — that is expected.

### I want trip lines to stay on my LAN
Set **Local Valhalla** under Clan Radar → **Configure** to your Valhalla `/route` URL(s). Details:
[valhalla.md](valhalla.md). Smoke-test `/route` from the Home Assistant host before blaming the card.

### Street names are blank or never update
If you set **Your own address lookup server**, Clan Radar does not fall back to public Nominatim. Check the URL and
**Address server type** (nominatim vs photon). Details: [address-server.md](address-server.md).

### I want street names to stay on my LAN
Run Nominatim or Photon on your LAN, then set the address server URL and type under Configure.
Guide: [address-server.md](address-server.md).

### I have old OwnTracks Recorder history to bring in
Set **OwnTracks Recorder URL** under Configure, then run the admin import
(`family_locator/import_owntracks`). Details: [import-owntracks.md](import-owntracks.md).

### Arrive and leave alerts go off when nobody moved
Make the place bigger: open **Saved places**, tap **Remove** on it, then add it again with **+ Add place** and a larger
**Size**. A house is "Small", a school or store "Large". Locations from Google Maps or other trackers jump more, so
give their places extra room.

### The wrong address shows under someone's name
Addresses come from OpenStreetMap and are sometimes a house or two off. Save the place in **Places** and its name
shows instead.

---

## Alerts and the crash check

### I don't get alerts or the crash check
The phone that should be notified needs the **Home Assistant app** signed in, and the alert must have that phone
ticked under **Send to**. iPhone also needs **Critical Alerts** allowed (Home Assistant app notification settings)
so the crash check can sound on silent.

### "Your account has no phone with the Home Assistant app signed in"
Sign in to the Home Assistant app on your phone with the same login you use for the dashboard. Then the phone
shows up under **Send to**.

### A "hasn't left by" alert fired on a day they weren't there
It only fires if they're actually at that place at that time, so a week at the other parent's house is skipped on
its own. If it still fired, the place may be too large and include a neighbour's house; make it smaller.

### How do I test the crash check without crashing?
Run this from **Developer tools → Actions**:

```yaml
action: family_locator.test_crash_alert
data:
  member: device_tracker.family_locator_sam
```

Their phone gets "Are you OK?" marked as a test. Answer it, or wait, to see what the family gets.

### The crash check went off by mistake
It looks for a hard, sudden stop from driving speed. Tap **I'm OK** and nobody is alerted. If it happens a lot
(a bumpy road, phone dropped while driving), you can turn it off in **Settings → Devices & services →
Clan Radar → Configure**. See [crash-detection.md](crash-detection.md).

---

## iPhone Find My

Full guide: [find-my.md](find-my.md).

### The Find My link says "That code didn't work"
Apple's code is 6 digits and only works for a few minutes. Tap **Send a new code** and use the newest one.

### "No devices with Find My on this Apple Account"
Turn on Find My on the iPhone: **Settings → your name → Find My → Find My iPhone**. Then go back to the link and
sign in again.

### "Too many tries. Ask for a new link."
After 5 wrong passwords or codes the link stops working, to keep your account safe. In **Phones**, tap the
person, then **Add Find My backup** (or **Reconnect Find My**) for a new link.

### Find My keeps signing out (every day or so)
Apple now ends a sign-in that has no password behind it within hours. Since 0.8.1 the Find My link has a **Keep me
signed in** box: in **Phones**, tap the person, **Reconnect Find My**, send the link, and have them tick it. Family
Locator then signs back in by itself; a code is only needed again about every two months. Their row shows
"stays signed in" when it's on.

### Their row says "Apple sign-in expired"
Since 0.7.4 Clan Radar renews Apple's sign-in by itself: the short web session Apple gives out runs out within
about a day, and it's renewed from the "keep me signed in" token without a password or code. It also retries every
hour, so a row that says expired can fix itself. A new sign-in is only needed when Apple really ended it:
- they changed their Apple Account password, or signed out of all browsers;
- they removed the trusted browser in **Settings → your name → Sign-In & Security** on the iPhone;
- Apple's trust ran out, which is usually after about two months.

Then tap **Reconnect Find My** and send them the new link. They sign in again themselves. Choosing **Trust** on
the iPhone when Apple asks makes the sign-in last longest.

### Find My locations are slow or rough
That's how Find My works: it's checked about once a minute while they move and every few minutes otherwise, and
it has no speed, so there's no crash check from it. Use OwnTracks with Find My as a backup for the best of both.

### The person signs in, but Apple asks for something else (a security key, Advanced Data Protection)
Some account protections need extra steps Apple decides on, and they may not work with Find My here. Use
OwnTracks for that person.

---

## The map card

### The map is squeezed next to the lists
The card puts the map on top when it's narrower than 700 px, and side by side when wider. To force one, edit the
card and add `layout: stacked` or `layout: side`.

### Someone shows up who shouldn't be on the map (an MQTT login, a wall display)
Tap them and choose **Hide from map**. Admins can show them again from the bottom of the People list. Or add them
under `exclude:` in the card's settings to hide them on that card only.

### Someone says "Hidden by this card's exclude setting"
They're listed under `exclude:` in that card's own settings, so there's no **Show** button for them. To bring them back:

1. Open the dashboard with the map and tap the pencil (**Edit**) at the top.
2. Tap **Edit** on the Clan Radar card.
3. Delete their lines under `exclude:`. To show everyone, delete the word `exclude:` too.
4. Tap **Save**, then refresh the page.

If you have the map on more than one dashboard, each card has its own list. If someone says **Hidden for everyone**
instead, tap **Show** next to their name.

### The 3D map doesn't start
Some older tablets and wall displays can't run it. The card falls back to the normal map by itself; choose **Map**
or **Satellite** instead.

### The map is blank or grey
The map tiles come from the internet. Check the device's connection. If only satellite is blank, the tile service
may be busy; switch to **Map** and back later.

---

## Units and language

### Speeds show mph and I want km/h (or the other way round)
Easiest: in the card tap **⋮ → Settings → Units** and pick **Miles and mph** or **Kilometres and km/h**. It's just for
your login, so your Home Assistant can stay metric (or US) for everything else.

By default (**Automatic**) Clan Radar follows your Home Assistant unit system. Set **Settings → System → General → Unit system** to
**Metric** for km/h and km, or **US customary** for mph and miles, and refresh the page. To change only the card,
edit it and add:

```yaml
units: metric     # or imperial
```

### The card is in the wrong language
It follows each user's Home Assistant language (**Profile → Language**). To force one language on a card, edit it
and add `language: de` (or `es`, `fr`, `it`, `nl`, `pt`, `pl`, `sv`, `da`, `nb`, `fi`, `cs`, `tr`, `en`).
The setup page your family opens uses their phone's language.

### Some text is still in English
A few new phrases may not be translated yet in your language. Corrections and new languages are welcome: copy
`custom_components/family_locator/frontend/i18n/de.json`, translate the right-hand side, and open a pull request.

---

## People, logins and privacy

### A kid can change settings or alerts
Tap them and **Mark as kid**. If their Home Assistant login is an administrator, turn that off first in
**Settings → People** (an admin can always see and do everything).

### How do I stop tracking someone?
In **Phones**, tap them and **Remove**. Their phone stops being accepted right away. To keep their history but
hide them, use **Hide from map** instead. They can also just uninstall OwnTracks.

### Where is the location history kept, and for how long?
Only on your own Home Assistant, in a small database in your config folder. It's deleted after 90 days by default;
change that in **Settings → Devices & services → Clan Radar → Configure**.

---

## Still stuck?

Open an [issue](https://github.com/hurrell87/clan-radar/issues) and include:

- your Home Assistant version and Clan Radar version (**Settings → Devices & services → Clan Radar**),
- the phone type and OwnTracks version,
- any lines from **Settings → System → Logs** that mention `family_locator`.

For more detail, turn on debug logging for a while: **Settings → Devices & services → Clan Radar → ⋮ →
Enable debug logging**, reproduce the problem, then turn it off again and the log file downloads.

**Please remove locations, addresses and setup links before posting.**

### The map didn't change after an update
Your phone or browser may still be using the copy of the map it saved before the update. In the Home Assistant app:
**Settings → Companion app → Debugging → Reset frontend cache**, then reopen the app (or swipe the app closed and open
it again). In a computer browser, press **Ctrl+Shift+R** (Cmd+Shift+R on a Mac). Wall displays: reload the page or
restart the display.
