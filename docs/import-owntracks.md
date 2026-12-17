# Import history from OwnTracks Recorder

If you already stored locations in an [OwnTracks Recorder](https://github.com/owntracks/recorder) add-on
(or another ot-recorder), you can copy that history into Family Locator’s `points.db` so trips and driving
reports have a past on day one.

## Set the Recorder URL

1. **Settings → Devices & services → Family Locator → Configure**.
2. **OwnTracks Recorder URL**: the HTTP base your Home Assistant can reach, for example:

   `http://ce284df8-owntracks-recorder:8083`

   The hostname is specific to your Supervisor install (the add-on’s slug). Leave empty to disable import.
3. Save, then reload Family Locator or restart Home Assistant if you just updated the integration.

## Run an import

From Developer tools → Actions is not wired yet; use the websocket command (same channel the map card uses),
for example with the Home Assistant websocket API or a small script:

```json
{
  "type": "family_locator/import_owntracks",
  "member": "jeff",
  "days": 90,
  "user": "jeff"
}
```

- **member**: Family Locator member id (from Phones / the member list).
- **days**: how far back to pull (default 90, matching the default retention).
- **user**: optional OwnTracks Recorder username (defaults to the person slug, e.g. `jeff` from `person.jeff`).

Points are inserted with `INSERT OR IGNORE` on `(member, tst)`, so re-running is safe. Imported rows are marked
backfilled so they do not trigger live crash checks.

## After import

Open the person’s trips on the map. Older points outside your retention window will be pruned on the next daily
cleanup unless you raise **Keep location history for (days)** in Configure.
