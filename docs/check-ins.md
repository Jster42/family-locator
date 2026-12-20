# Check-ins

A check-in tells the family where you are: "Sam checked in at Grandma's." Handy when you get somewhere safely, or to say where you are when it isn't one of your saved places.

## Checking in

1. Open the map and tap **Check in** (above the People list, or on your own trips page). On a computer with the full map, tap **Show list** first.
2. **Where are you?** starts with the place you're at, or the street address. In [private mode](private-mode.md) it only uses neighbourhood maps your Home Assistant already has, or your own address server, so somewhere new may have no address. Change it to anything you like, such as "Grandma's" or "Football", or clear it to just say you checked in.
3. Tap **Check in**.

If your location is more than 15 minutes old, the box still starts with it and says how old: "At Home since 7:38 AM" or "From your last location, 3 hr ago". Change it if you've left.

Admins also see **Save as a place**. After the check-in, it opens **New place** with the name you typed, at the spot where the map had you. Check the pin and size, then tap **Save place**. A saved place is shared with the whole family and sent to everyone's phones, like any other saved place. It's greyed out when the name is the place you're already at, or another saved place's name, so you don't get two of the same place. Type a new name to save a smaller place inside a big one.

You can only check yourself in. An admin can't check in for someone else, so "Sam checked in" always means Sam did.

## Getting check-ins

Check-ins only go to people who ask for them:

1. Tap **⋮ → Settings**.
2. Under **Get check-ins**, turn on the phones you want them on.

The notification uses the person's name from Home Assistant (or the name in Clan Radar if they have no Home Assistant person). Tapping it opens the map on the person who checked in. It opens on the dashboard where you turned on **Get check-ins**. You only get check-ins from people your login is allowed to see. To stop, switch your phones off again. If a phone you'd switched on isn't listed any more (you removed the Home Assistant app or renamed the phone), tap **Stop getting check-ins**.

## A Check in button on your dashboard

Clan Radar doesn't need to know who's who for this: a button checks in whoever presses it.

- **Quick check-in** (no typing): a button that runs the **Check in** action.

  ```yaml
  type: button
  name: Check in
  icon: mdi:map-marker-check-outline
  tap_action:
    action: perform-action
    perform_action: clan_radar.check_in
  ```

  Add `data: { place: "School" }` to always use the same place. With no place it uses the saved place where the map has you, however old that location is, or just says you checked in if you aren't at one.

- **Check in with the box**: a button that opens the map with `?checkin=1` added to its address, for example `navigate_path: /clanradar?checkin=1`.

## History

Check-ins show in a person's trips list, between their trips, for anyone allowed to see that person's trips. They're kept as long as the location history (90 days unless you changed it in Clan Radar's options).

## For automations

Every check-in fires a `clan_radar_check_in` event with `id`, `member`, `name` and `place`. No coordinates are included.

## Where a check-in's place goes

- Clan Radar's own database, for as long as location history is kept.
- The `clan_radar_check_in` event. Home Assistant's recorder and automation traces keep events for their own time.
- The notifications, which pass through Google's or Apple's push service and stay in each phone's notification list.
- A place saved with **Save as a place** becomes a normal Home Assistant zone. It's sent to the family's OwnTracks phones and stays until you delete it.

## Good to know

- Tapping **Check in** twice can send two check-ins.
- Someone added with the same name as a person who was removed with their history kept gets a new id, so they don't see that history. Once the old history has expired, the id can be used again.
