# Changelog

## 0.9.9b1
> [!NOTE]
> **Test build, not released.** For trying clans on one home before they go out to everyone.

- **New: clans.** A clan is a group of people who see each other on the map. Open ⋮ → **Clans** to start one. Nothing
  about clans shows on the map until you have one: then the buttons above the list switch between **My home** and your
  clans. Your home stays as it is, and the permissions you set for each login still count.
- **Someone from another home** with their own Home Assistant joins with an invite link: tap **Invite someone from another
  home**, send the link, and they paste it in their own Clan Radar under **Join with a link**. Each home picks who of
  theirs is in the clan. The two Home Assistants then talk to each other directly, through Nabu Casa or your own web
  address, encrypted with a key only those two have. Nothing goes through anyone else's server.
- People from another home show on the map with their trips and driving report from when they joined. They're shown only
  to the logins in that clan, and never as Home Assistant entities.
- A kid is shared with another home only after an admin taps **Allow**, and kids can't invite another home.
- Leaving, removing someone or removing a home deletes what the other side had of them.

## 0.9.8.5
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **Fixed: after a restart, someone at home could still show at a neighbour's house.** 0.9.8.4 keeps a parked pin on the
  house, but after Home Assistant restarted it only remembered the last 15 minutes of readings, so someone who had been home
  for hours went back to their phone's last rough guess. It now remembers their sure readings from the whole stay, also ones a
  phone sends late after being without signal. Their pin goes back to the house as soon as Home Assistant has started.

## 0.9.8.4
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **Fixed: someone at home could show at a neighbour's house.** When a parked phone wakes up, it often sends a rough guess
  of where it is first, and the pin jumped to it. While someone is staying somewhere, their pin now stays where their phone's
  sure readings agree they are, so a rough reading nearby no longer moves it. It still moves when they really go somewhere,
  and Home Assistant's own "home" or "away" goes by the same spot.
- **Fixed: Any place alerts for several people could miss an iPhone** when someone had a very long name. Alerts you already
  saved are updated by themselves the next time their owner opens the map. Fixed by @neilbrencode. (#142, #152)
- **Fixed: an alert saved while the alert list was still loading** showed its old settings until you reloaded the page.
  Fixed by @neilbrencode. (#142, #152)

## 0.9.8.3
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **Fixed: Turn off in the Christmas greeting** sat right against the text since 0.9.8.1. It's back at the right edge. Found and
  fixed by @neilbrencode. (#149, #150)

## 0.9.8.2
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

A small safety fix. Nothing changes on your phones or your map.

- **Fixed: crash alerts for someone with a very long name** (about 50 letters or more) might not have reached an iPhone. Apple
  refuses a notification when a hidden label on it is too long, and ours was made from the person's name. It's now always short
  enough. The same goes for the Find My notices. Found thanks to a report by @neilbrencode. (#142)

## 0.9.8.1
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **New: New Year's on the map.** On December 31 and January 1, everyone wears a headband with the new year bouncing on
  springs. The year changes by itself.
- **New: Valentine's Day.** On February 14 there's a heart above everyone, and whoever is driving turns into Cupid's arrow.
- Both come back every year. Don't want them? Turn off **Holiday decorations** in **⋮ → Settings**, the same switch as Christmas.
- **Fixed: an error in the log at every start.** The first setup screen had the wrong text in every language except English.
  Thanks to @GAFrank for finding the exact cause. (#145)
- **The setup and Configure screens are now translated** into all 14 languages. Most of them were still in English. If something
  reads oddly in your language, please tell us.

## 0.9.8
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **Fixed: icons missing all over Home Assistant.** From 0.9.2 on, Clan Radar could make Home Assistant lose its default
  icons everywhere: battery sensors, area cards and more. They come back after this update. Thanks to @skurv, @GAFrank and
  @SkinnyT81 for the reports. (#138, #143)
- **New: check-ins.** Tap **Check in** to tell the family where you are: "Sam checked in at Grandma's". It's off until
  someone turns on **Get check-ins** in **⋮ → Settings**, and you can only check yourself in. Made by @neilbrencode.
  [How it works](https://github.com/hurrell87/Clan-Radar/blob/main/docs/check-ins.md) (#90, #141)
- **New: alerts for Any place.** One alert for every saved place, also ones you add later: "Sam left Grandma's and arrived at
  School". Pick **Any place** at the top of **Place**. The alerts you already have don't change. Idea by @neilbrencode. (#142)
- **Mark as kid now works for everyone.** It's on each person's page, also without a login, and it can undo the Kid box ticked
  when someone was added. (#140)
- **Other logins** now says why someone who is on the map is listed there, and can connect their login to them. (#140)
- **Admins can send alerts to other people.** Under **Send to**, tick anyone's phone that has the Home Assistant app. Nobody gets
  an alert until an admin picks their phone. (#140)
- **Fixed:** after changing an alert, the list and **Edit** showed the old one until you reloaded the page.

## 0.9.7
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **New: full map on a computer.** Tap **Full map** on the map to put the list away, and **Show list** to bring it back. To always
  open that way, turn on **⋮ → Settings → Open with the full map**. It's just for you, and phones stay as they are.
- **"Unknown command" when adding a person or phone?** Your browser is still showing the old Family Locator page. Refresh it with
  Ctrl + Shift + R, or close the Home Assistant app and open it again. The old page now tells you this itself.

**Also new since 0.9.5** (tested in the 0.9.6 pre-release)
- **Fixed: iPhones that fell minutes behind stayed behind.** Once a phone was more than 5 minutes late, Clan Radar stopped
  sending it new settings, so it kept recording more than it could send. It now records less until it has caught up, then goes
  back to normal live tracking by itself. Thanks to @FarmerJack69 for the detailed reports. (#123)
- **Settings changed by an update now reach every phone** the next time it checks in. Before, a phone only got them when it
  switched between live and battery-saving. Nothing to do on the phones.
- **No more "Object type is not allowed" in the OwnTracks log on iPhone.** It was harmless: OwnTracks writes it when there's
  nothing new to tell the phone.

## 0.9.6
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **Fixed: iPhones that fell minutes behind stayed behind.** Once a phone was more than 5 minutes late, Clan Radar stopped
  sending it new settings, so it kept recording more than it could send. It now records less until it has caught up, then goes
  back to normal live tracking by itself. Thanks to @FarmerJack69 for the detailed reports. (#123)
- **Settings changed by an update now reach every phone** the next time it checks in. Before, a phone only got them when it
  switched between live and battery-saving. Nothing to do on the phones.
- **No more "Object type is not allowed" in the OwnTracks log on iPhone.** It was harmless: OwnTracks writes it when there's
  nothing new to tell the phone.

## 0.9.5
> [!CAUTION]
> **🛑 Make a Home Assistant backup before you update:** Settings → System → Backups → Back up now. Coming from 0.9.1 or older?
> Follow the [update steps](https://github.com/hurrell87/Clan-Radar/blob/main/docs/updating.md) and don't uninstall first.

- **Fixed: the map could stay basic after an update.** If you opened it while Home Assistant was still starting, there was no
  satellite or 3D, no holiday decorations, and everyone's trips were drawn over each other. The full map now loads by itself as
  soon as it can, and until then you only see where everyone is.
- **Fixed: the map opens on everyone and keeps everyone in view**, in 3D too. If the server for 3D buildings is down, people
  still show.
- **Fixed: tapping someone zooms in and follows them**, on the Clan Radar page in the sidebar too. It drew all their trips there.
- **A trip is only on the map when you tap one** in someone's list.
- **Coloring trips by speed is now off** unless you turn it on: **⋮ → Settings → Colour routes by speed**.

## 0.9.4
> [!CAUTION]
> # 🛑 STOP: MAKE A BACKUP FIRST
> **Don't update, uninstall or delete anything until you have a fresh Home Assistant backup.**
> Go to **Settings → System → Backups → Back up now** and wait until it's finished. It's the only sure way back.

**What's new in 0.9.4**
- **Uninstalled the old version first, and now the map is empty?** Clan Radar finds the family you had and offers to bring
  them back: while you add it, or under **Settings → Repairs** if you already did.
- **Backup check:** before your family is moved, you tick that you've made a backup. Nothing is touched until then.

**Already on 0.9.2 or 0.9.3 and your family is on the map?** Back up, update and restart. That's all.

### Coming from 0.9.1 or older

The new version uses a new folder name. Home Assistant 2026.11 and newer (Marketplace) won't update across that. It says
*"changed its domain from family_locator to clan_radar, uninstall it and install it again"*. **Don't uninstall yet.** Pick one:

#### Way 1: keep everything (recommended)
1. **Make a backup** (see above).
2. With File editor, Studio Code Server or Samba, make a folder called `old_clan_radar` in `/config`. Move the
   `family_locator` folder that's **inside `custom_components`** into it. **Leave `/config/family_locator` alone: that's your location history.**
3. Restart Home Assistant. Clan Radar shows an error for now. That's expected.
4. Go to **Settings → Marketplace → Clan Radar → ⋮ → Refresh information**, then **Install**. Restart again.
5. Go to **Settings → Devices & services → Add integration → Clan Radar**. On **Bring your family over**, tick the backup
   box and tap **Submit**.

#### Way 2: if you can't move folders
1. **Make a backup** (see above).
2. In the Marketplace, open **Clan Radar → ⋮ → Uninstall** and choose **Delete and uninstall**.
3. **Before restarting**, choose **⋮ → Refresh information**, check that the version is **0.9.4 or newer**, and tap **Install**.
   Then restart.
4. Go to **Settings → Devices & services → Add integration → Clan Radar**. Choose **Bring my family back**, tick the backup box
   and tap **Submit**.
5. Choose the same way to connect as before: **Use my own remote access** for Nabu Casa, Cloudflare or Tailscale, or
   **Connect an existing household** for clanradar.net.

People, phone links, location history, Find My sign-ins and map alerts come back. Your choices under **Configure** (like private
mode) and any entities you renamed don't, so check those afterwards.

#### Home Assistant 2026.10 and older (HACS)
Make a backup, update in HACS and restart. Then do step 5 of Way 1.

**With each of these, nobody has to set up their phone again.** Until your family is over, the map shows nobody and phones aren't
tracked. Can't find Clan Radar in the Marketplace? Use **Add from link** and enter `hurrell87/clan-radar`.

## 0.9.3
- **Fixed: "Bring your family over" stopped partway on Home Assistant 2026.12** and left the family offline. It now goes all
  the way through. Thanks to @Jster42 for finding it and fixing it (#132, #133).

**Coming from 0.9.1 or older? Do this once after updating:**
1. Make a Home Assistant backup.
2. Update Clan Radar and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration**, search for **Clan Radar** and pick it. If you see it twice and
   one says it's already set up, pick the other one.
4. On **Bring your family over**, tap **Submit**. You may get an arrival alert for everyone right then. That's normal.
5. If there's still a `family_locator` folder in `custom_components`, delete it and restart Home Assistant.
6. Open the map. If a screen still shows the old one, close the app completely and open it again.

Until you do this, the map shows nobody and phones aren't tracked. Nobody has to set up their phone again. Everything that
changed with the new name is in the 0.9.2 notes.

**Did 0.9.2 stop with "Failed to set up"?** The easiest way back is to restore the backup you made before 0.9.2, then follow the
steps above. No backup? Update and restart, then:
- In **Settings → People**, open each person and pick their `clan_radar_` tracker instead of the old `family_locator_` one.
- In **Settings → Automations & scenes**, delete the map alerts that say **Unavailable**. The working copies stay.

## 0.9.2
**Clan Radar now uses its own name inside Home Assistant too.** Entities, actions and files still had the old name.
Everything now starts with `clan_radar`.

**After updating, bring your family over once (it takes a minute):**
1. Make a Home Assistant backup.
2. Update Clan Radar in HACS and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration**, search for **Clan Radar** and pick it.
4. On **Bring your family over**, tap **Submit**.
5. Open the map. **Coming from 0.9.1, phones, tablets and wall displays refresh themselves.** Coming from an older version,
   or if a screen still shows the old map, do this once on it: in the phone app go to **Settings → Companion app →
   Troubleshooting** (**Debugging** on iPhone) **→ Reset frontend cache**, then close the app completely and open it
   again. In a browser, press Ctrl+F5 (Cmd+Shift+R on a Mac).

Everything comes along: people and their phone links, location history, Find My sign-ins, the clanradar.net connection,
places, settings, permissions, and the alerts made on the map. Nobody has to set up their phone again. **Until you do
this, the map shows nobody and phones aren't tracked.**
- **Entity names now start with `clan_radar_`**, for example `device_tracker.clan_radar_sam`, and keep their history. Alerts
  made on the map are updated for you. Automations, scripts or dashboards you built yourself need the new names, and once
  your family is over, Home Assistant shows a notice listing the renamed trackers so you know what to change.
- **Actions now start with `clan_radar.`**, for example `clan_radar.watch`.
- Your old family file stays in `.storage` as a safety copy.
- If the old `family_locator` folder is still in `custom_components` afterwards, delete it and restart.

## 0.9.1
- **Fixed:** after an update, phones, tablets and wall displays could keep showing the old map, with old addresses. Home
  Assistant shows the copy saved on the device first. Clan Radar now notices and refreshes the page by itself, once per update.
- **This one time you still do it by hand:** in the phone app go to **Settings → Companion app → Troubleshooting**
  (**Debugging** on iPhone) **→ Reset frontend cache**, then close the app completely and open it again.

## 0.9.0
- **Wrong house number? Fix it for good.** As an admin, tap the person, then **Wrong address?**, and type the right one.
  Anyone who stops there shows it from then on, in trips too. At a saved place it opens that place's own address.
- **The right house number, anywhere in the world.** Addresses now come from official government lists in 41 countries, with
  OpenStreetMap for everywhere else. If a house isn't on the map you see the street, not a guessed number.
- **More private.** Your Home Assistant downloads a small neighbourhood map once and finds the house itself. Until now every
  spot was sent to OpenStreetMap to get an address. ([How it works](docs/addresses.md))
- **Better at finding the right house.** While someone is parked, the address is looked up from the middle of all their
  phone's readings there, not just the last one, which can be a house or two off.
- **Fixed:** after Home Assistant restarted, the map could show a looked-up address instead of the one you saved for a
  place, until Home Assistant had finished starting. Saved addresses now show right away.
- **Did a place's address disappear in version 0.8.9 or older?** Those versions lost it on every restart. Type it in once
  more and it stays.

## 0.8.21
- **Pick each person's color.** As an admin, tap someone and choose **Color**. Their pin, trail and trips change on every
  screen in the family. Thanks to @lewisfab (#80).
- **People glide on the map** to their new position instead of jumping, in the overview and while you follow someone.
  Phones set to reduce motion still jump. Thanks to @Xento (#98).
- **Wall tablets and shared dashboards can hide update reminders:** set `hide_update_notification: true` on the card.
  Thanks to @Xento (#99).
- **Fixed:** in other languages, some texts still said Family Locator and a few had gone back to English, like the crash alert.
- Nothing changes until you choose it, apart from the smoother movement.

## 0.8.20
- **Fixed:** iPhones could fall several minutes behind on the map while driving, then catch up after parking. Clan Radar asked
  for points faster than OwnTracks on iPhone can send them, so they queued up on the phone. It now asks for one every
  2 seconds, the same as Android. Thanks to @FarmerJack69 for the careful report (#123).
- **Fixed:** a phone that's behind but still sending no longer shows "No signal", and a late point from a red light no longer
  ends live tracking in the middle of a drive.
- **Nothing to do on the phones.** Each iPhone picks this up the next time it switches to live tracking, usually on the next drive.

## 0.8.19
- **Fixed:** the weekly driving distance sensor now shows kilometres when Home Assistant uses them. It was always in miles.
  It's now called **Distance driven this week**, and its entity id stays `sensor.family_locator_<name>_miles_this_week`, so
  dashboards and automations still find it. Thanks to @woody4165 (#124).
- **Using kilometres and have an automation with a number for this sensor?** That number was in miles, so change it to
  kilometres. Homes that use miles have nothing to change.

## 0.8.18
- **Everyone can set their own Home**, and **travel mode** borrows another saved place as Home for up to 14 days. Tap yourself on the map to set it.
- **Server outage notices.** If your own road or address server stops answering, admins get a push and a note at the top of the map. Nothing is sent to the public services instead.
- **Optional hosted connection.** Phones can reach your Home Assistant through clanradar.net, as an alternative to Nabu Casa, Cloudflare or Tailscale. It's opt-in, web sharing is off by default, and it still uses the free OwnTracks app.
- **Speed-coloured trip routes.** See recorded driving speed in colour; tap a route for its speed and time.
- **Private mode**, plus support for your own Photon address server, Valhalla road server, and OwnTracks Recorder import.
- **Fixed:** the map could come up blank on a fresh page open.
- **Fixed:** trips could fail at random on large replies from your own road server (#119).
- **Fixed:** a malformed frame from the hosted connection could stop phones from reaching home.
- Restored the project README.

## 0.8.6
- **Less scrolling.** Alerts and Saved places are now one line each under the People list, like Phones. Tap one to
  open it. Family Locator remembers what you leave open.
- **No more "Home" after leaving.** If someone had both OwnTracks and the Home Assistant app on their person, and
  OwnTracks missed a trip or sent it late, Home Assistant could keep them at home although the app had already
  reported them away. The newer position now wins. Thanks to @lewisfab for finding this and how to fix it (#85, #86).
- Nothing to change after updating: your alerts, places, automations and entities stay as they are. Only while the
  Home Assistant app has someone's newer position does their Family Locator tracker wait, with its details standing
  still. Their status sensor (`sensor.family_locator_<name>_status`) stays up to date the whole time.

## 0.8.5
- **The Home Assistant app as OwnTracks' backup.** If someone also has the Home Assistant app on their phone, it can
  fill in when OwnTracks goes quiet, so you don't lose them. OwnTracks stays the main source. After 15 minutes of
  silence the app's location shows on the map, and once it shows them on the move (or OwnTracks doesn't answer),
  Family Locator switches the app's GPS on: high accuracy mode on Android, and a fresh location every 5 minutes on
  both. When OwnTracks is back, everything goes back to normal.
- Turn it on in **⋮ → Phones → the person → Change source → Backup when OwnTracks goes quiet**. Phones shows
  "Backup: Home Assistant app", or "filling in" while it's working.
- See [docs/app-backup.md](docs/app-backup.md) for the phone settings the app needs on iPhone and Android.
- **Turn all movement on and off from the person's page.** Tap **Show all movement** to see every saved point, and
  **Trips only** to go back, without opening Settings. Thanks to @richsimpson for the idea (#74).
- **Use your own address lookup server.** If you run your own Nominatim (or anything that answers like it), street
  names and place searches can go through it instead of the public one. See
  [docs/address-server.md](docs/address-server.md). Thanks to @Shuengr for the idea (#78).
- **Dropdowns in Settings stay open** while you choose, instead of closing by themselves. Thanks to @lewisfab (#79).
- **Alerts say what went wrong** when they can't be saved or deleted, instead of "[object Object]". Thanks to
  @neilbrencode (#83, #84).

## 0.8.4
- **"Location off" works for iPhones.** When OwnTracks on an iPhone reported that location was turned off, Family
  Locator didn't understand it and never showed **Location off**. Now it does, and it clears by itself as soon as a
  new position comes in.
- OwnTracks doesn't send this report by itself, so a phone with location turned off can still show **No signal** or
  its last place instead.

## 0.8.3
- **The holiday note shows up.** The one-time note explaining the holiday decorations could miss its moment when
  the map opened, or end up hidden inside a dashboard you swipe between pages. It now opens on top of the whole
  screen once the map is ready. Tap **OK** and it doesn't come back.
- If your map still looks like before the update, see "The map didn't change after an update" in
  [docs/troubleshooting.md](docs/troubleshooting.md).

## 0.8.2
- **🎄 Holiday decorations.** Every year from December 1 to December 26, the map dresses up for the holidays:
  Christmas lights twinkle around the map, everyone wears a Santa hat, and whoever is driving turns into Santa's
  sleigh, with their name still under it. A Happy Holidays greeting sits above the People list. On December 27
  everything goes back to normal by itself, with no update needed, and it comes back next December.
- Don't want it? Tap **Turn off** in the greeting, or turn off **Holiday decorations** in Settings (⋮ → Settings).
  Like other settings, it's just for you and follows your login to every device.
- After this update, everyone sees a short note explaining it once. Tap **OK** and it doesn't come back.
- Phones set to reduce motion get still lights, without the twinkle.

## 0.8.1
- **Find My stays signed in.** Apple now ends a Find My sign-in that has no password behind it within hours, so
  iPhones on Find My needed a new link every day. The Find My link now has a **Keep me signed in** box. With it
  ticked, the person's Apple password is saved on your Home Assistant, encrypted, and used only to sign back in by
  itself, the way Home Assistant's own iCloud integration does. A new 6-digit code is only needed about every two
  months. It's off unless they tick it; without it, the password is still used once and thrown away.
- **Phones** shows "stays signed in" for Find My, or a **Reconnect Find My** button if it was set up without it.
- A kept password that Apple rejects (they changed it) is deleted right away, **Stop Find My** deletes it, and an
  unfinished sign-in leaves nothing behind. See [docs/find-my.md](docs/find-my.md) and SECURITY.md.

## 0.8.0
- **Trip playback (#64).** Pick a trip, or a drive in a driving report, and press play: a dot moves along the route
  with the time and the speed at that moment. Drag the slider to jump around, and tap **30×** to switch between
  10×, 30×, 60× and 120×.
- **Edit saved places and alerts (#71).** Places have an **Edit** button: change the name, move it or change its
  size. Home's spot and size stay in Home Assistant's settings, but you can still set its address. Alerts have an
  **Edit** button for the person who made them; other parents who chose **Get these too** keep getting them.
- **A saved place's own address (#65).** Give a place the address you want to see. While someone is there, the
  People list shows it instead of the street address looked up from the map, which can be off by a house or two.
  Leave it empty to go back to the looked-up one.
- **iPhone setup:** the setup page and Help now say what to do when OwnTracks 26.2.3 or newer says "not allowed"
  again after an update.

## 0.7.10
- **New versions show up on the map.** When a Family Locator update is out, admins see a banner at the top of the
  People list: the new version, the one you have, **What's new** (the release notes) and **Update**, which opens Home
  Assistant's update window with the Install button. **Later** hides it until the next version. People who can't
  install updates (not admins) don't see it.
- **Get an email for every release:** the README explains GitHub's **Watch → Custom → Releases**.

## 0.7.9
- **No more false hard braking.** When the phone briefly doesn't know its speed (OwnTracks sends -1), the driving
  report counted it as 0 mph, so a drive at 30 mph could show a hard brake that never happened. Unknown speed is now
  treated as missing, in the driving report and on the map.
- **Speeding has to last.** Two one-second bursts over the speeding speed with slightly slower driving between them
  counted as one 30-second speeding event. Now only time actually over the speed counts toward the 10 seconds; a
  short dip still keeps one stretch as one event.
- **Long history isn't cut short.** A time range with more than 20,000 points showed only the oldest 20,000, so the
  newest trips could be missing. History now comes in pages, and the From / To picker and driving report drives ask
  for exactly their time range.
- **README:** install from Home Assistant's Marketplace on 2026.11 and newer (HACS steps kept for older versions),
  and a clearer list of what leaves your home (map tiles, street names, road matching, notifications).
- Thanks @curfew3749 for the careful review (#68).

## 0.7.8
- **Your own public address wins over Home Assistant Cloud.** With a Nabu Casa subscription, setup links always
  went through Nabu Casa, even when you'd set your own address under Family Locator → Configure. Now your address
  is used when it's set; Nabu Casa only when it isn't. Phones already set up keep working; tap **New phone** to move
  one to your own address. (#59, thanks @daschmidt1994)
- **Alerts for several people can include people without a Home Assistant login** (phone-only family members).
  Before, only people with a Home Assistant person could be picked in **+ New alert**. (#60, thanks @richsimpson)
- **The overview map keeps everyone in view.** It smoothly zooms and pans as people move apart or closer, and
  pauses when you move the map yourself until you tap re-center. Turn it off with `auto_zoom: false`. (#62,
  thanks @Xento)
- **Compact layout:** `hide_header: true` hides the title and back button and puts 24h / 3d / 7d beside People.
  (#61, thanks @Xento)
- **Notifications open the map.** Tapping a crash alert, a Find My "sign in again" notice or "OwnTracks stopped"
  opens the Family Locator page you use (it used to open a page that doesn't exist on most installs). The Find My
  notice is sent once per problem instead of repeating, and Find My and OwnTracks notices have their own Android
  channel, **Family Locator notices**, which can be silenced without silencing crash alarms or alerts. (#66, thanks
  @lewisfab)

## 0.7.7
- **Stop-and-go traffic stays "Driving".** In a traffic jam the status, the pins and the live view kept switching
  between Driving, Walking and Stopped, because creeping forward looks like walking speed. Now, once someone is
  driving, Family Locator watches for what a jam has and a walk doesn't: the queue moving at car speed every few
  minutes, and staying on the road the car was on. They stay **Driving** (or **Driving (stopped)**) until they
  walk away from the road after parking, walk at a steady pace for 4 minutes with nothing faster, arrive at a saved
  place, or don't move on for 15 minutes. Walks after parking are still walks, and "Show all movement" colours
  them the same way.
- Live tracking stays on while sitting in traffic, so the phone doesn't drop to battery saver (or show No signal)
  in a long queue, and catches the drive again as soon as it moves.
- Checked on about a day of real driving: status changes inside drives went from 90 to 3, with walks outside drives
  still counted as walks.
- The Validate (Hassfest) check passes again (the setup example address is now a placeholder).

## 0.7.6
- **Setup works with a Cloudflare Tunnel or reverse proxy.** If Home Assistant didn't know its public address (its
  **Internet** URL was never filled in, which a working Cloudflare Tunnel doesn't need), setup stopped with "needs to
  be reachable from outside your home". Now it asks for the address instead (like `https://ha.example.com`), checks
  it's https and not an IP or `.local` name, and uses it for every setup and Find My link. It can be changed later
  under Family Locator → **Configure**. The remote access guide also explains the Cloudflare Access bypass for
  `/api/webhook/*`. (#43, thanks @mammothguns, @StevieMac70, and @richsimpson for the tips)
- **iPhones can get alerts.** Making an alert said there was no phone when the Home Assistant app's tracker wasn't on
  the person (common when Family Locator's tracker is used instead). Phones are now also found from the Home Assistant
  app signed in with that login. The quiet-phone recheck uses this too. (#44, thanks @Pocketsizedhulk)
- **Other trackers show their real speed.** With a tracker other than Family Locator or the Home Assistant app
  (Traccar, GPS Logger, a car...), the live view showed 0 and Stopped while driving. Speed is now worked out from
  the last two positions when the tracker's own speed can't be trusted. (#47, thanks @whistleon)
- **Driving reports use your units:** km and km/h for metric users, like the rest of the card. (#47)
- A SECURITY.md explains how to report a security or privacy problem privately. (#48, thanks @sloncek)

## 0.7.5
- **Alerts for several people work on a test run.** The message named whoever arrived or left with a template that
  read `trigger.to_state`, which a manual test run (Run actions in the automation) doesn't have, so it failed with
  `'dict object' has no attribute 'to_state'` and nothing was sent. It now names everyone on the alert when there's
  no one who triggered it. The same goes for "arrives or leaves" and for speeding alerts. (#46, #49, thanks
  @kanalia7355, and @Pocketsizedhulk for reporting)
  Alerts made before this are updated by themselves the next time the person who set them up opens the map.
- **Copy link works on http and in the Home Assistant app.** Copy link on a setup link or Find My link did nothing
  when Home Assistant was opened over http (common at home) or the app blocked the clipboard. It now falls back to
  the older copy command, and if that fails too it says to press and hold the link or use Share. (#45, thanks
  @lewisfab)

## 0.7.4
- **iPhones on Find My stay signed in.** Apple's sign-in has a short web session (runs out within about a day) and
  a long-lived "keep me signed in" token. Family Locator only reused the short session, so once it ran out it asked
  the person to sign in again, often every day or two. Now it renews the session from the saved token, the way
  icloud.com does, with no password or code. A new link is only needed when Apple really ended the sign-in
  (password changed, signed out everywhere, trusted browser removed, or Apple's trust ran out after about two months).
- A check that finds Apple's session stale renews it and tries again once, instead of going straight to
  "sign in again". Apple outages (5xx) no longer count as being signed out.
- Anyone already showing **Apple sign-in expired** is retried every hour from their saved token, so they come back
  by themselves if Apple still accepts it.

## 0.7.3
- **Find the drives with the events you're looking for.** In a driving report, tapping **Speeding**, **Hard braking**
  or **Rapid accel** now also filters the drives underneath to only the ones that had that event, with that event
  highlighted on each drive. A line above the list says how many there are, with **Show all drives** to go back
  (or tap **All drives**).

## 0.7.2
- **No more "No signal" after every drive.** In live mode OwnTracks only reports after the phone moves, so a parked
  phone went quiet and showed No signal about two minutes after arriving, until it moved again. Now a phone that
  slowed down and then went quiet goes back to battery saver after a few minutes, without the No signal flash.
  A phone last heard at driving speed still shows No signal, so a real loss of signal on the road is still shown.
  (#39, thanks @lewisfab)
- **Find My is only offered for iPhones.** Android phones no longer get "Add Find My backup" or "iPhone Find My"
  under Change source, unless Find My was already set up for them. A Find My link that was sent but never used
  can now be cancelled (**Cancel Find My link**). (#40, thanks @lewisfab)

## 0.7.1
- **Set your family's speeding speed in the card.** ⋮ → Settings → **Speeding starts at**: one family can flag 70 mph,
  another 80 mph (the default). Admins change it; everyone else sees it. It applies to speeding alerts straight
  away and to driving reports, older weeks included, without restarting anything. Shown in mph or km/h, whichever
  you use. **How speeding is checked** explains it underneath: speed comes from each phone's GPS, 10+ seconds at or
  over the speed counts, there are no road speed limits, and only drives count.
- **New "Is speeding" alert.** Alerts → New alert → Is speeding, for one person or several: one notification per
  stretch of speeding, with how fast they were going.
- Expanded sections in Settings and Troubleshooting no longer snap closed when someone's location updates.
- **See a drive from the driving report on the map.** Tap any drive in a person's driving report: the map comes
  into view with that drive's route, where it started and ended, and a marker everywhere a hard brake (red), rapid
  acceleration (red) or speeding (orange) happened. Tap a marker to see what it was, how fast, and when. Back
  returns to the whole report. Before, tapping a drive did nothing.

## 0.7.0
**A ⋮ menu keeps the screen tidy.** The new ⋮ button at the top of the card opens Settings, Troubleshooting and
What's new.

- **Settings, just for you.** Each login picks its own: **Units** (Automatic, Miles and mph, or Kilometres and km/h;
  Automatic uses your Home Assistant's units), clock (12 or 24 hours), language, map style, and who the map opens on.
  They're saved to your Home Assistant login, so they follow you to every phone and computer. (#24, thanks
  @richsimpson)
- **Troubleshooting inside the card.** It checks your own family first (phones not connected or not reporting,
  iPhones that should get a new setup link, Find My sign-ins that expired, your phone missing for alerts, an update
  waiting) and says exactly what to tap. Then common problems, a list of what was fixed in every earlier version, and
  a link to the full guide.
- **What's new** shows the version you have, whether a newer one is out (from Home Assistant's own update check, no
  extra internet calls), and what's in this release.
- **Show all movement** (Settings): draws every saved point as a line, not just trips, so you can retrace a walk around
  a park or a mall. Driving and walking get their own colours (pick your own), walking lines have a dark edge so they
  show on any map, and a From/To picker looks back at any time. No extra battery use. (#32, thanks @poetmike)
- **Alerts for several people at once.** Pick everyone an alert is about in one go, and choose **Arrives at or leaves a
  place** to cover both in one alert. Alerts for several people name whoever it was. Tapping an alert now opens the
  dashboard it was made on (it used to open `/mobile-dashboard`). (#25, thanks @cjhofer1979)
- **Tags and trackers on the map.** Phones → **+ Add a tag or tracker** puts anything Home Assistant already tracks on
  the family map with its own name and icon: a Tile on the keys, an AirTag or SmartTag shared into Home Assistant, the
  car, a GPS tracker. They're marked as less up to date than a phone. (#15, #25, thanks @TurboNikko)
- **Status says what's really happening.** The People list, the pins and the live view now use the same rule, so
  they agree: **Driving**, **Walking** (also when someone gets out of the car), **Stopped**, the saved place, or the
  name of the place they're at. The status sensor no longer stays on "Driving" for minutes after a stop.
- **An address for everyone**, also when they're in a saved place and for trackers without the Home Assistant app.
  The Home Assistant app's address is used from whichever of the person's trackers has one, and iPhone addresses
  are written on one line with commas. (#20, thanks @HQOFIQ)
- **Open on one person.** Card option `focus: person.leo`, a link ending in `?person=leo`, or Settings → Open on.
  (#30, thanks @JunpeiIchiban)
- **iPhones follow drives more closely.** New setup links include a `+follow` region, so iPhones report about every
  35 seconds while driving instead of minutes apart. iPhones set up earlier: Phones → the person → **New phone**
  (Troubleshooting points them out). (#27, thanks @bgriffis-griffenium)
- **iPhones no longer get "command_update_sensors" notices** when they go quiet: they get Apple's silent location
  request instead. (#22, #31, thanks @xgfreon and @Xento)
- **Encrypted iPhones now switch to live tracking.** Replies to encrypting phones were wrapped in a list, so OwnTracks
  on iPhone ignored every command, including the switch to Move mode while driving. (#28, #29, thanks @wandr247;
  this is very likely the "no live view" in #23)
- **Driving reports** for each person: drives, speeding, hard braking and rapid acceleration. (#26, thanks
  @bgriffis-griffenium)
- **Crash alert test**: the full YAML in the README, a person picker and a clear error. (#21, thanks @lewisfab)
- **Turkish.** The card, the phone setup page, crash alerts and the integration's settings are now in Turkish.
  (Thanks @erhanmete for asking, #16)
- **Find My in every language.** The Find My screens and messages from 0.6.0 are translated into all 13 languages,
  using Apple's own local name for Find My (Wo ist?, Buscar, Localiser, Dov'è, Zoek mijn, Encontrar, Znajdź, Hitta,
  Find, Finn, Etsi, Najít, Bul). The driving report title is translated too.
- **Troubleshooting and setup guide.** [docs/troubleshooting.md](docs/troubleshooting.md) now covers installing,
  setup links, phones that stop reporting, jumpy locations, alerts and the crash check, iPhone Find My, the map card,
  units (mph or km/h) and language, and privacy, with a link from the top of the README.
- Fixed a test that read a phone's encryption key before any setup link had made one.
- **ZeroTier**: a section in the remote access guide. (#18, thanks @AndriesMuylaert)
- New text in 0.7.0 is translated for the menu, Settings and form labels; the longer help text is English in other
  languages for now.

## 0.6.0
- **iPhones with Find My.** An iPhone can be located through Apple's Find My, either as a **backup for OwnTracks**
  (recommended) or as the person's **only** source. Find My keeps working even if someone closes all their apps.
  - **They sign in themselves.** Each person signs in to their own Apple Account on their setup link, enters Apple's
    code and picks their iPhone. The password is used once and never saved or shown to anyone; Home Assistant keeps
    only Apple's session. Only the person being located needs an iPhone.
  - **Adding someone:** tick **Also use Find My as a backup (iPhone)**, or choose **iPhone Find My** under
    "How to find them". **Already on the map:** Phones → the person → **Add Find My backup** or **Change source**.
  - **Backup:** when OwnTracks goes quiet for 15 minutes, Find My fills in (every minute while they move, 5 minutes
    away, 15 at home), and OwnTracks takes over again as soon as it reports.
  - **"Open OwnTracks" reminder:** if OwnTracks is quiet but Find My shows they've gone somewhere, they get a
    reminder through the Home Assistant app that opens OwnTracks, or the parents do. At most every 3 hours, never at
    night.
  - **Apple sign-in expired:** the person's row says so and the parents are told; **Reconnect Find My** sends them a
    new link. **Stop Find My** deletes the session.
  - Guide: [docs/find-my.md](docs/find-my.md).

## 0.5.2
- **Fixed: map squeezed beside the lists on computers.** The map card only put the map on top (with people, alerts,
  places and phones underneath) on phone-sized windows, so in a narrow dashboard column on a big screen it squeezed
  everything side by side. It now follows the card's own width: narrower than 700 px, the map goes on top; wider,
  side by side, as before. New card option `layout: stacked` or `layout: side` forces one. (Thanks Mike Cole, and
  @richsimpson in #9)

## 0.5.1
- **"Got it" on crash alerts.** When a crash alert goes out, whoever taps **Got it** clears it from every phone,
  and the rest of the family is told who has it, so nobody else calls around. The first tap wins. (Thanks @Jster42, #12)
- **Crash check can be turned off.** Settings → Devices & services → Family Locator → Configure → untick
  **Crash check**. It stays on by default, and the test action still works. (Thanks @rickyrickuk, #14)
- **Fixed: people showing up twice** on the map and in the People list. If someone already had a Home Assistant
  person (for example with the Home Assistant app), adding their phone to Family Locator could list the person and
  the phone separately. Family Locator now treats the phone as part of that person: it uses the profile chosen when
  they were added, or a person with the same first name if exactly one matches, and attaches the phone to that
  person in Home Assistant when an admin opens the map. If you hid one of the doubles, show them again from
  "Hidden from the map" at the bottom of the People list. (Thanks @Vidania80, #13)
- Family Locator now finds each phone's tracker even when Home Assistant gave it a different name (like `_2`).

## 0.5.0
- **People in the same spot no longer pile up on the map.** Their pins fan out around the spot, each with a
  line pointing back to exactly where they are (like Life360). Zoom in or out and they regroup on their own.
  (Thanks @HQOFIQ, #7)
- **13 languages.** The map card, the phone setup page, crash alerts, the status sensor and the setup screens now
  come in English, German, Spanish, French, Italian, Dutch, Portuguese, Polish, Swedish, Danish, Norwegian, Finnish
  and Czech. The card follows each user's Home Assistant language (or set `language:` on the card); the setup page
  follows the phone's language. (Thanks @HQOFIQ, #7)
- **Fixed: impossible top speeds** like "top 99 mph" on a short city trip. Speeds from trackers other than
  OwnTracks and the Home Assistant app (Traccar, car integrations…) come in their own units, so Family Locator now
  works their speed out from how far they moved. Single bad GPS fixes that jump out and back are ignored, and top
  speed is checked against how far the trip actually went. (Thanks @HQOFIQ, #7)
- Trips now show **average and top speed** side by side, in the list and in the trip details.

## 0.4.0
- **Choose how each person is located.** Besides OwnTracks, someone can be located by a tracker Home Assistant
  already has: **Google Maps location sharing**, the **Home Assistant app**, or another GPS tracker on their person.
  Pick it when adding them ("How to find them"), or later with **Phones → the person → Change source**. Trips are
  kept when switching. People located this way need no setup link. (Idea and approach from **Family Map** by
  @woody4165. Thank you! Also helps #1 and #8.)
- **A warning before leaving OwnTracks.** Switching someone to Google Maps, the Home Assistant app or another tracker
  first shows what they lose: no encryption on the phone, less accurate trips and alerts, no crash check, and for
  Google Maps that it can stop when Google signs Home Assistant out.
- The Phones list shows each person's source, and whether it's encrypted.
- New guide: [docs/google-maps.md](docs/google-maps.md), to set up Google Maps location sharing.
- **Address search follows your Home Assistant's country** instead of always searching the US. (From Family Map by @woody4165.)
- Crash check and live mode stay OwnTracks-only; other trackers report too seldom for them.

## 0.3.0
- **Permissions per login.** Admins can choose who each Home Assistant login sees on the map, whether it sees trip
  history (everyone's, only its own, or none) and whether it can follow someone live. Family Locator checks this
  inside Home Assistant for every request. Logins that existed before this update keep full access; new logins start
  with "only their own trips, no live". (Thanks @iacsha, #3)
- **Tap a person to follow them live.** Tapping someone zooms to where they are and follows them. Trips stay in the
  list until you tap one; closing a trip goes back to following. Add `on_person_tap: trail` to keep the old view.
  (Thanks @rainman149, #6)
- **Status above every pin** on the map, like "Driving · 45 mph" or "School · 20 min". (Thanks @HQOFIQ, #7)
- **km/h and km** when Home Assistant uses the metric system, including crash alerts (or set `units:` on the card). (Thanks @HQOFIQ and @whistleon, #7, #8)
- **Map-only mode** (`map_only: true`) for a full-screen map on phones. (#7)
- **Status sensor** per person (`sensor.family_locator_<name>_status`: "At School since 3:15 PM", "Driving", "No signal") for phone home-screen widgets. (#7)
- **Fixed:** with more than one person on the map, every pin after the first was drawn too low.
- Tapping someone with no phone no longer shows "Loading trips…" forever.
- **People without a phone are left off the map and People list automatically** (wall displays, MQTT logins).
- **Wall displays see everything by default:** a login without a phone sees everyone, all trips and live follow,
  like an admin, but can't change anything. An admin can still limit it.
- **Hide people from the map**, such as logins made for MQTT or other apps (admins: tap them → Hide from map), or with
  the card's new `exclude:` option.
- **The map library now ships with the integration** instead of loading from unpkg.com, so the map works without
  that CDN and no outside code runs inside Home Assistant. (Thanks @iacsha, #4)
- The `family_locator.watch` and `family_locator.test_crash_alert` actions are admin-only when a person runs them.
  Automations and scripts are unaffected.
- **Other trackers on the map:** new card option `trackers:` shows trackers that aren't a person, such as Traccar or a car tracker. (Thanks @whistleon, #8)
- **iPhone setup fixed:** the setup page now shows the iPhone step to turn on **Allow external configuration** in OwnTracks (Settings → Remote Control). Newer OwnTracks for iPhone has it off by default, which caused "URI or file configuration not allowed". (Thanks @richsimpson, #9)
- **Tidier Phones list:** it folds into one line ("3 phones · all connected"). Tap it to open, then tap a phone for New phone or Remove.
- First automated tests.

## 0.2.1
- Family Locator icon on the Integrations page and in HACS (Home Assistant 2026.3 and newer).
- The setup message now mentions Tailscale and links to the remote-access guide properly.
- Automatic checks (HACS and Home Assistant hassfest) run on every change.

## 0.2.0 (first public release)
- End-to-end encryption for every phone set up with a link (new key per link, no downgrade).
- Off-road aware trip lines: stretches away from roads are drawn exactly as recorded.
- Crash check with alarm, spoken warning, 30 s reminder and 60 s family alert; safe test action.
- "No signal" vs "Phone dead" using the Home Assistant app to check on quiet phones; near-live battery.
- Drive time and distance home by road.
- Driving / Walking status, saved place names, trips with filled-in no-signal gaps.
- Smart alerts (arrives, leaves, not there by a time, chosen days).
- One-time 24-hour setup links for iPhone and Android, kid accounts.
- The map card loads automatically with the integration.
