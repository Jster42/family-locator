# Remote access: letting phones reach your Home Assistant

Family phones send their location over the internet, from cellular data or anyone's Wi-Fi. Your Home Assistant has to be reachable from outside your home over **HTTPS**. Family Locator supports three ways. You only need one.

You do **not** need to open any ports on your router for either one.

---

## Option 1: Home Assistant Cloud (Nabu Casa). This is the easiest.

1. In Home Assistant go to **Settings → Home Assistant Cloud** and sign up or log in.
2. Make sure **Remote control** is on.
3. Add Family Locator (**Settings → Devices & services → Add integration**).

That's it. Each phone gets its own private, random cloud address, created automatically. The subscription also supports the Home Assistant project.

---

## Option 2: Cloudflare Tunnel (free, needs your own domain)

You'll need:
- A domain name (a few dollars a year) that uses **Cloudflare** for its DNS. A free Cloudflare account is enough.
- Home Assistant OS or Supervised, so you can install apps (add-ons).

### Steps

1. **Turn on WebSockets** for your domain in the Cloudflare dashboard (Network → WebSockets).
2. **Install the Cloudflared app.** In Home Assistant go to **Settings → Apps (Add-ons) → App store → ⋮ → Repositories**, add
   `https://github.com/homeassistant-apps/repository`, then install **Cloudflared**. Don't start it yet.
3. **Trust the tunnel in Home Assistant.** Go to **Settings → System → Network** and set:
   - Reverse proxy, Trust X-Forwarded-For: **on**
   - Reverse proxy, Trusted proxies: **172.30.33.0/24**

   Then restart Home Assistant.
4. **Set the address.** In the Cloudflared app's **Configuration**, set `external_hostname` to the address you want, for example `ha.yourdomain.com`.
5. **Start the app**, open its **Log**, copy the Cloudflare login link it shows, open it and approve the tunnel.
6. Check that `https://ha.yourdomain.com` opens your Home Assistant from your phone with Wi-Fi turned off.
7. Go to **Settings → System → Network → Home Assistant URL** and set the **Internet** URL to `https://ha.yourdomain.com`.
8. Add Family Locator (**Settings → Devices & services → Add integration**). If it asks for your public address,
   type `https://ha.yourdomain.com` there (that happens when step 7 wasn't done).

**Using Cloudflare Access** (email codes, one-time passcodes or other Zero Trust rules in front of Home Assistant)?
Phones can't sign in to those, so their locations are blocked. Add an Access application with a **Bypass** policy for
`ha.yourdomain.com/api/webhook/*`. Webhook addresses are long random secrets, so that's what keeps them private.
(Thanks @richsimpson.)

The Cloudflared app's own documentation covers more options:
https://github.com/homeassistant-apps/app-cloudflared/blob/main/cloudflared/DOCS.md

### Is Cloudflare able to see locations?

No. Locations are end-to-end encrypted on the phone, so Cloudflare only passes along scrambled data. See [SECURITY.md](../SECURITY.md).

---

## Option 3: Tailscale (free, a VPN)

Tailscale gives Home Assistant a private **https://** address like `https://homeassistant.tail1234.ts.net`.

1. Make a free Tailscale account, then install the **Tailscale** app in Home Assistant (Settings → Apps (Add-ons) → App store).
2. In the app's **Configuration**, show the unused options and set **share_homeassistant** to:
   - **serve**: only devices signed in to your Tailscale can reach Home Assistant. **Every family phone then needs the Tailscale app installed and switched on all the time.** If it's off, the phone saves its locations and sends them when the VPN reconnects. Only OwnTracks does that: for someone on the Home Assistant app, anything while the VPN is off is lost.
   - **funnel**: the ts.net address works from any phone, with no VPN app needed on family phones. Locations are still end-to-end encrypted, so only your Home Assistant can read them.
3. Add the trusted-proxy lines shown in the Tailscale app's **Documentation** tab to `configuration.yaml`, then restart Home Assistant.
4. Start the Tailscale app, sign in, and check that `https://homeassistant.<your-tailnet>.ts.net` opens Home Assistant from your phone with Wi-Fi turned off.
5. Go to **Settings → System → Network → Home Assistant URL** and set the **Internet** URL to that address.
6. Add Family Locator (**Settings → Devices & services → Add integration**).

> A plain VPN to your home network with an address like `http://192.168.1.50:8123` won't work: Family Locator needs an **https://** address.

## Option 4: ZeroTier (a VPN, like Tailscale "serve")

ZeroTier puts your phones and Home Assistant on one private network (Home Assistant has a **ZeroTier One** app). It
works for Family Locator, with two conditions:

- **Every family phone needs the ZeroTier app installed and connected all the time**, like Tailscale "serve". If it's
  off, the phone saves its locations and sends them when ZeroTier reconnects.
- **Family Locator needs an https:// address.** ZeroTier gives Home Assistant a private IP (for example
  `10.147.17.5`), which only works over plain http. Put a certificate in front of it: for example, a reverse proxy app
  (Nginx Proxy Manager or Caddy) with a domain name that points at the ZeroTier address and a certificate from a DNS
  challenge (Let's Encrypt). Then set that https address as the **Internet** URL under Settings → System → Network.

If that's more than you want to set up, Tailscale's "funnel" (no app on the phones) or Home Assistant Cloud is simpler.
(#18)

---

## Other setups

Any **HTTPS** address that reaches Home Assistant from the internet works, for example your own reverse proxy with a valid certificate. Set it as the **Internet** URL under **Settings → System → Network**, or type it when Family Locator's setup asks for your public address (you can change it later under Family Locator → Configure). Plain `http://` and bare IP addresses are refused, because phones would send data without HTTPS.

## If remote access stops working

Phones keep recording while they can't reach your home, and send everything once the connection is back. The gaps fill in on the map as dotted lines.
