# Adding a family member (2 minutes)

<p align="center">
  <img src="../images/screens/phones.jpg" width="30%" alt="Phones list">
  <img src="../images/screens/setup_link.jpg" width="30%" alt="Setup link">
  <img src="../images/screens/join.jpg" width="30%" alt="Setup page on the phone">
</p>

## On your Home Assistant (you)

1. Open the Family Locator map and scroll down to **Phones**.
2. Tap **Add person**.
   - **Name:** how they show on the map.
   - **Person (optional):** link them to their Home Assistant person, so the person entity follows this phone.
   - **Kid:** tick this for children. Kids are tracked but can't manage ClanRadar or get the parents' safety alerts. Their Home Assistant login is not changed; administrators retain their privileges.
   - If the tracker cannot be linked, add it manually in **Settings → People → Track devices**. Removing a tracker there will not cause ClanRadar to reattach it.
3. Tap **Save**. You get a **setup link**.
4. Tap **Share…** or **Copy link** and send it **privately** (a text message is fine).
   The link works **once** and expires after **24 hours**. It contains that phone's encryption key, so don't post it anywhere public.

## On their phone (them)

1. **Open the link.** A page opens: "Hi Nana! Join Family Locator".
2. **Install OwnTracks** with the App Store or Google Play button, open it once, then come back to the page.
3. In OwnTracks, turn on **Allow external configuration**. It can be turned off again once setup is done.
   - **Android:** ☰ → **Preferences** → **Remote Control** → **Allow external configuration** → **Enable**.
   - **iPhone:** tap **ⓘ** on the map → **Settings** → **Remote Control** → **Allow external configuration** → **Continue**. Without this, iPhone shows "URI or file configuration not allowed". If OwnTracks first says "You need to setup your own OwnTracks server", tap **Continue**.
4. Tap **Connect my phone**. OwnTracks opens and asks to import a configuration. Tap **Import** / **OK**.
   You should see "🔒 Your location will be encrypted on your phone" under the button.
5. **Allow location:**

   **Android**
   - Location: **Allow all the time**, with **Use precise location** on.
   - Allow **notifications** (Android needs this to keep tracking in the background).
   - Settings → Apps → OwnTracks → Battery → **Unrestricted**.
   - Optional: Settings → Apps → OwnTracks → Notifications → turn off **Ongoing** to hide the always-on notification. Tracking keeps running.

   **iPhone**
   - Settings → OwnTracks → Location → **Always**, with **Precise Location** on.
   - Settings → OwnTracks → **Background App Refresh** on.
   - **Don't swipe OwnTracks closed** in the app switcher.
   - In the Home Assistant app's notification settings, allow **Critical Alerts** so the crash check can sound even on silent.

6. Done. They never need to open OwnTracks again.

Back on the map, the Phones list shows them as **Live** or **Online**, with **🔒 encrypted** after their first check-in.

## Optional but recommended: the Home Assistant app

If the person also has the **Home Assistant app** signed in on the same phone:
- They can receive alerts and the crash check.
- When their phone has been quiet for a while, Family Locator can quietly ask that app whether the phone is still on. That's how it tells **"No signal"** from **"Phone dead"** and shows a near-live battery level.

To avoid two location sources fighting, turn **off** the Home Assistant app's own location sensors on that phone (App settings → Manage sensors → Background location, Location zone, Single accurate location).

## New phone, reinstall, or lost phone

Tap **New phone** next to the person. A fresh link and a fresh encryption key are made, and **the old phone is cut off immediately**. Send them the new link.

**Remove** deletes the person, their phone's secret address, their device in Home Assistant and their location history.
