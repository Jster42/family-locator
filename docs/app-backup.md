# The Home Assistant app as a backup

OwnTracks is the best way to locate someone: it's end-to-end encrypted and reports often enough for trips, live
follow and the crash check. But phones sometimes stop it: an iPhone update, low power mode, or the app being swiped
away. If that person also has the **Home Assistant app** on their phone, Family Locator can use it as a backup.

## What it does

- OwnTracks stays the main source. Nothing changes while it's reporting.
- If OwnTracks goes quiet for **15 minutes**, the Home Assistant app's location fills in on the map and in trips.
- As soon as the app shows them **somewhere else** (more than about 200 m from where OwnTracks last put them), or
  OwnTracks doesn't answer when Family Locator wakes the phone, the backup switches on:
  - **Android:** the app's **high accuracy GPS** is turned on.
  - **Both:** the app is asked for a fresh location every **5 minutes** (every 30 minutes while they're at a saved
    place).
- When OwnTracks reports again, the backup stands down (and high accuracy is turned off again on Android).
- In **Phones**, their row says *Backup: Home Assistant app*, or *Home Assistant app is filling in* while it's on.

While the app fills in, their location isn't end-to-end encrypted (it still travels over your Home Assistant's
secure connection), points are less frequent, and there's no crash check.

## Turn it on

1. The Home Assistant app must be on their phone, signed in with **their** Home Assistant login, and their app
   tracker must be on their person (**Settings → People → them → Track devices**).
2. In the map card: **⋮ → Phones**, tap them, **Change source**.
3. Under **Backup when OwnTracks goes quiet**, tap their **Home Assistant app**. Tap it again to turn it off.

## Phone settings the app needs

**iPhone** (Home Assistant app → Settings → Companion App):
- Location permission: **Always**, with **Precise Location** on (iPhone Settings → Home Assistant → Location).
- Under **Location → Update Sources**, turn on **Push Notification Request** (that's how Family Locator asks for a
  fresh location), plus **Significant Location Change** and **Background Fetch**.
- In the server's settings, **Privacy → Location Sent** must be the exact location, not *Zone only*.
- Notifications allowed for Home Assistant (iPhone Settings → Notifications), or push requests can't reach the app.
- iPhone Settings → General → **Background App Refresh** on for Home Assistant.
- An iPhone app can't be switched into a constant-GPS mode remotely, so on iPhone the backup works by asking for a
  fresh location every few minutes. Apple may delay some of those requests, especially in Low Power Mode.

**Android** (Home Assistant app → Settings → Companion app → Manage sensors → Background location):
- Location permission: **Allow all the time**, precise.
- Battery: set the Home Assistant app to **Unrestricted** so it can run in the background.
- High accuracy mode is switched on and off by Family Locator; the app may show a notification while it's on.
