# Locate someone with Google Maps (or another tracker)

OwnTracks is the best way to use Family Locator: locations are encrypted on the phone, trips are precise, and the
crash check works. Some people won't install another app, though. For them, Family Locator can use a tracker
Home Assistant already has instead:

- **Google Maps location sharing**, through Home Assistant's built-in [Google Maps](https://www.home-assistant.io/integrations/google_maps/) integration
- **the Home Assistant app** on their phone
- any other GPS tracker on their Home Assistant person (Traccar, a car tracker and so on)

You choose the source for each person, and you can change it at any time. Their trips so far are kept.

> This option comes from **Family Map** by [woody4165](https://github.com/woody4165), a project derived from
> Family Locator that locates people with Google Maps or the Home Assistant app. Thank you!

## What you give up

Before anyone is moved off OwnTracks, Family Locator shows what changes. In short:

| | OwnTracks | Home Assistant app | Google Maps |
|---|---|---|---|
| Encrypted on the phone | yes | no (secure connection to your Home Assistant) | no, Google sees it first |
| Speed and precise trips | yes | rougher | no speed, rough trips |
| Crash check | yes | no | no |
| Follow live | yes | slower | no |
| Works without your Home Assistant being reachable from outside | no | no | yes |
| Can stop on its own | no | no | yes, when Google signs Home Assistant out |

Google Maps can also report very inaccurate positions now and then, which can set off arrive/leave alerts by mistake.

## Set up Google Maps location sharing

You need two kinds of Google accounts:

- **A Google account just for Home Assistant** (for example a new Gmail). Home Assistant keeps a sign-in file for
  it, so use an account with nothing else in it, not your own.
- **Each person's own Google account.** Nobody has to sign in to anything new.

1. **Make the Home Assistant account.** Create a new Google account, for example `ourfamily.homeassistant@gmail.com`.
2. **Share each person's location with it.** On each person's phone: Google Maps → profile picture →
   **Location sharing** → **New share** → choose the Home Assistant account → **Until you turn this off** → Share.
   They can stop sharing at any time from the same screen.
3. **Accept the shares.** Sign in to Google Maps on a computer as the Home Assistant account (use google.com, not a
   country domain) and accept each share.
4. **Export its cookies.** While signed in there, export the cookies with a browser extension:
   **Get cookies.txt LOCALLY** in Chrome, or **Export Cookies** in Firefox (untick "Prefix HttpOnly cookies").
5. **Save the file in your Home Assistant config folder** as
   `.google_maps_location_sharing.cookies.` followed by the account's email with `@` and `.` turned into `_`.
   For `ourfamily.homeassistant@gmail.com` that is
   `.google_maps_location_sharing.cookies.ourfamily_homeassistant_gmail_com`.
6. **Turn on the integration** by adding this to `configuration.yaml`, then restart Home Assistant:

   ```yaml
   device_tracker:
     - platform: google_maps
       username: ourfamily.homeassistant@gmail.com
   ```

7. **Give each tracker to its person.** Settings → People → the person → add their new
   `device_tracker.google_maps_…` tracker.

## Switch someone to it

On the map, open **Phones**, tap the person, then **Change source** and pick **Google Maps**. Read the warning and
tap **Switch to Google Maps**. To add someone new this way, tap **Add person**, pick their profile, and choose
Google Maps under **How to find them**. They don't get a setup link.

Their row in **Phones** shows where their location comes from, so it's always clear who is encrypted and who isn't.

## When it stops working

If someone on Google Maps shows **No signal** under **Phones** for hours, Google has most likely signed Home Assistant out. Repeat
steps 4 and 5 to make a fresh cookies file, then restart Home Assistant.
