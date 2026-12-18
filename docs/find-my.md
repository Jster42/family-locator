# iPhones with Find My

Family Locator can locate an iPhone through Apple's **Find My**, either as a **backup for OwnTracks** or as the
person's **only** source. Find My is built into every iPhone, so it keeps working even if someone closes all their
apps.

**Each person signs in to their own Apple Account, on their own setup link.** Whoever runs Home Assistant never sees
or types their Apple password. Only the person being located needs an iPhone; the people watching can use any phone.

## Backup or only?

| | OwnTracks + Find My backup (recommended) | Find My only |
|---|---|---|
| While OwnTracks runs | full accuracy, speed, crash check | — |
| When OwnTracks is closed | Find My keeps them on the map, and they're reminded to open OwnTracks | — |
| Needs an app installed | OwnTracks | nothing |
| Crash check | while OwnTracks runs | no |
| Trips and live follow | exact while OwnTracks runs, rougher otherwise | rougher (checked about once a minute while moving) |

## Set it up

**Adding someone new:** tap **Add person**. Under **How to find them**:
- keep **OwnTracks** and tick **Also use Find My as a backup (iPhone)**. Their setup link gets an extra step,
  "Backup for iPhone: Find My", that they can do or skip; or
- choose **iPhone Find My** to use only Find My. Family Locator first shows what that means (no crash check, less
  exact). Their link is just the Apple sign-in.

**Someone already on the map:** open **Phones**, tap them, then **Add Find My backup**, or **Change source → iPhone
Find My**. Send them the link it shows.

**What they do on their link:**
1. Sign in with their Apple Account email and password, and tick **Keep me signed in** (see below).
2. Type the 6-digit code Apple sends to their iPhone.
3. Pick their iPhone from the list. Only that device is located.

## When OwnTracks gets closed

If OwnTracks goes quiet for 15 minutes while Find My is set up as a backup, Find My fills in: it's checked every
minute while they move, every 5 minutes when they're out, and every 15 at home. Their row in **Phones** shows
"via Find My".

If Find My shows they've gone somewhere (more than 300 m from where OwnTracks last saw them), OwnTracks was closed,
not just sitting still. Family Locator then sends a reminder:
- to **them**, if they have the Home Assistant app: "Family Locator isn't running. Tap to open OwnTracks."
- otherwise to the **parents** (everyone on the map who isn't a kid and has the Home Assistant app): "Alexa's
  OwnTracks stopped at 2:15 PM. Ask them to open OwnTracks."

At most one reminder every 3 hours, none between 10 PM and 7 AM. As soon as OwnTracks reports again, it takes over.

## Privacy and security

- **Keep me signed in** (recommended): Apple now ends a sign-in that has no password behind it within hours. With
  this ticked, their password is saved on your Home Assistant, encrypted (`.storage/family_locator_findmy/<person>/keep.bin`,
  key in `.storage/family_locator_findmy/.key`, both readable only by Home Assistant), and used only to sign back in
  by itself, the same way Home Assistant's own iCloud integration does. Apple still trusts your Home Assistant from
  the 6-digit code, so no code is needed until that trust runs out (about every two months). It's never logged or
  shown to anyone. The key sits on the same machine, so this protects the password from casual reading, not from
  someone with full access to your Home Assistant's files or backups.
- Without it, their Apple password is used once, to sign in, then thrown away, and they'll have to sign in again each
  time Apple ends the session (often daily).
- Home Assistant keeps Apple's sign-in session (in `.storage/family_locator_findmy/`), which lets it ask Find My
  where the chosen iPhone is. Anyone with full access to your Home Assistant's files could misuse that session while
  it's valid, so only use this if the person trusts whoever runs your Home Assistant.
- To stop it: an admin taps **Stop Find My** (this deletes the session and any kept password), or the person
  changes their Apple Account password (a kept password that stops working is deleted on its own).
- Find My locations aren't end-to-end encrypted by Family Locator the way OwnTracks locations are.

## When Apple ends the session

With **Keep me signed in**, Family Locator signs back in by itself and nobody notices. Without it, Apple ends the
session within about a day. The person's row then says **Apple sign-in expired**, and the parents get a
notification. Tap **Reconnect Find My** and send them the new link; they sign in again themselves, this time ticking
**Keep me signed in**. A row that says "Apple signs it out daily" is set up without it: reconnect once to fix that.

A new sign-in with a code is still needed if they change their Apple Account password, remove your Home Assistant
from their trusted browsers, or Apple's trust runs out (about every two months).

## Limits

- Find My is reached the same way as Home Assistant's own Apple iCloud integration, through the pyicloud library.
  It isn't an official Apple service, and Apple has broken it before. If that happens, OwnTracks keeps working.
- Find My has no speed, so there's no crash check from it, and trips are drawn from fewer points.
- Accounts with Advanced Data Protection or security keys may need extra steps Apple decides on.
