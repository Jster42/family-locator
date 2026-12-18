# Bring in older history from an OwnTracks Recorder

If you already kept locations in an [OwnTracks Recorder](https://github.com/owntracks/recorder), you can copy them into
Clan Radar, so trips and driving reports go back further. The import goes directly from your Recorder to Home Assistant; it does not use the hosted relay.

## Copy someone's history

1. In Home Assistant go to **Settings → Devices & services → Clan Radar → Configure → Tracking settings**.
2. Type the Recorder's address in **Your own OwnTracks Recorder**, for example `http://192.168.1.10:8083`, and save. It has
   to be an address inside your home.
3. Go to **Developer tools → Actions** and choose **Clan Radar: Import from OwnTracks Recorder**.
4. Pick the person under **Member**. If their name in the Recorder is different from their Home Assistant person, type it
   under **Recorder user**.
5. Tap **Perform action**. It says how many locations it found and how many were new. A long history takes a while.

Do this once for each person. Only an admin can.

## Good to know

- **Running it again is safe.** Locations already there are skipped.
- **It goes back as far as Clan Radar keeps history** (90 days unless you changed it). For more, raise **Keep location
  history for** first.
- Very inexact locations (over 100 m) are left out.
- Nothing is changed or deleted in the Recorder. When you're done, you can empty the box.
