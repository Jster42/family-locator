# Updating Clan Radar to the new name

> [!CAUTION]
> # 🛑 STOP: MAKE A BACKUP FIRST
> **Don't update, uninstall or delete anything until you have a fresh Home Assistant backup.**
> Go to **Settings → System → Backups → Back up now** and wait until it's finished. It's the only sure way back.

**Already on 0.9.2 or 0.9.3 and your family is on the map?** Back up, update and restart. That's all.

## Coming from 0.9.1 or older

The new version uses a new folder name. Home Assistant 2026.11 and newer (Marketplace) won't update across that. It says
*"changed its domain from family_locator to clan_radar, uninstall it and install it again"*. **Don't uninstall yet.** Pick one:

### Way 1: keep everything (recommended)
1. **Make a backup** (see above).
2. With File editor, Studio Code Server or Samba, make a folder called `old_clan_radar` in `/config`. Move the
   `family_locator` folder that's **inside `custom_components`** into it. **Leave `/config/family_locator` alone: that's your location history.**
3. Restart Home Assistant. Clan Radar shows an error for now. That's expected.
4. Go to **Settings → Marketplace → Clan Radar → ⋮ → Refresh information**, then **Install**. Restart again.
5. Go to **Settings → Devices & services → Add integration → Clan Radar**. On **Bring your family over**, tick the backup
   box and tap **Submit**.

### Way 2: if you can't move folders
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

### Home Assistant 2026.10 and older (HACS)
Make a backup, update in HACS and restart. Then do step 5 of Way 1.

**With each of these, nobody has to set up their phone again.** Until your family is over, the map shows nobody and phones aren't
tracked. Can't find Clan Radar in the Marketplace? Use **Add from link** and enter `hurrell87/clan-radar`.

## Deleted it already, and the map is empty?

Your family is most likely still on your Home Assistant. **Make a backup**, then update to 0.9.4 or newer and restart.
- **Clan Radar not added yet?** Add it under **Settings → Devices & services → Add integration**. It offers to bring your family back.
- **Already added, but empty?** Open **Settings**. The notice **Clan Radar is empty, but your family is still here** brings them back.

If you've already added people again, Clan Radar doesn't offer this, so nobody gets replaced. Restore your backup instead.

Once everyone is back on the map and their older trips are there, you can delete the `old_clan_radar` folder.
