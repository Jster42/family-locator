# Clan Radar 0.9.9b1 "Clans": test report

- **Build:** `origin/beta-clans-do-not-install` (`c0a4553`, "0.9.9b1: clans, also with people from another home
  (test build)")
- **Date:** Sunday, December 20, 2026
- **Where:** two throwaway Home Assistants in Docker on a home server, never a real family's HA
- **Result:** all automated checks pass. Testing found one permissions issue in Clan Radar worth fixing before
  release, plus several smaller UX suggestions.

## Summary

| Area | Checks | Result |
|---|---|---|
| Unit tests in the branch, including `tests/test_clans.py` | 657 | All pass |
| Two-home clan tests (API and browser) | 27 | All pass, after the test-setup fixes below |
| Android emulator: real OwnTracks and Companion | 4 | All pass |
| Clan Radar issues found | 1 permissions, 4 UX | See [Findings](#findings-and-suggestions) |

## Test setup

Two Home Assistant 2026.12.2 containers on one home server, each with Clan Radar 0.9.9b1. Each has its own https address
through a reverse proxy with a wildcard certificate and local DNS. Each home reaches the other over https, the
way two real homes would. Both are named "Clan Radar sandbox".

| Home | HA | Public address | Town | People (login) |
|---|---|---|---|---|
| A | test HA A (Docker) | `https://home-a.example.net` | Springfield, MA | **Alice** (owner, admin), **Ben**, **Cara** (kid) |
| B | test HA B (Docker) | `https://home-b.example.net` | Northampton, MA | **Dan** (owner, admin), **Eve**, **Finn** |

- **6 unique people, 3 per HA.** Each has an HA login, an HA person, and a Clan Radar phone. Everyone is made up,
  at made-up addresses.
- **Trip permissions:** Alice and Dan are admins (all trips). Eve is set to all trips. Ben and Cara keep a new
  login's default (their own trips only). Finn is in no clan.
- **Phones (the hardware at hand):**
  - Dan is the Android emulator (Pixel 7, Android 35) with the real OwnTracks app.
  - Alice's Companion app runs on the same emulator, signed in to Home A.
  - The other 5 are simulated OwnTracks phones that send encrypted reports the way the app does.
  - No iPhone was available.
- **Browsers:** Chromium through Playwright, at desktop size (1366×900) and phone size (390×844, touch, mobile).

The test code and the scripts that build the two HAs live in a private harness (not in this pull request); they can be shared on request.

## What was tested, and what happened

### 1. The start

| Test | Outcome |
|---|---|
| Each home has exactly its 3 people as Clan Radar phones and as HA logins; 6 unique in all | Pass |
| Before any clan, nobody sees any clan or anyone from the other home | Pass |

### 2. Making the clan and linking the homes (in the browser)

| Test | Outcome |
|---|---|
| Alice (desktop): ⋮ → Clans → name "Weekend Crew" → Create; then "Invite someone from another home" gives a one-time link on Home A's https address with `#k=` key | Pass |
| Dan (phone-size browser on Home B): ⋮ → Clans → paste the link with other words around it → Join; "You joined Weekend Crew" shows; no sideways scrolling | Pass |
| The used invite pasted again (by Finn) is refused with `link_used`, and Finn stays out | Pass |

![Alice's invite](img/a-alice-desktop-invite.png)
*Alice (Home A, desktop) after making the clan and an invite link.*

![Dan joined](img/b-dan-phone-joined.png)
*Dan (Home B, phone size) right after joining. Home A's people arrive a few seconds later.*

### 3. Who may do what

| Test | Outcome |
|---|---|
| Ben (not an admin) joins the clan himself | Pass |
| Ben can't add someone else (Alice): `not_allowed` | Pass |
| Cara (kid) joins herself and is "Waiting for a parent's OK" | Pass |
| Cara (kid) can't invite another home: `not_allowed` | Pass |
| Eve joins herself on Home B's side | Pass |
| Alice (desktop) sees "Waiting for a parent's OK", taps **Allow**, and the button goes away | Pass |

![Kid allowed](img/a-alice-desktop-kid-allowed.png)
*Alice's Clans panel after allowing Cara: 5 people, Dan and Eve shown as "Another home".*

### 4. Who sees whom (API, polled until the homes have synced)

| Login | Sees from the other home | Outcome |
|---|---|---|
| Alice, Ben (Home A) | Dan, Eve | Pass |
| Dan, Eve (Home B), before Cara is allowed | Alice, Ben (not Cara) | Pass |
| Cara, while waiting for the OK | Nobody | Pass |
| Dan, after Alice allows Cara | Alice, Ben, Cara | Pass |
| Cara, after she's allowed | Dan, Eve | Pass |
| Finn (no clan) | Nobody; no clans listed at all | Pass |
| Either home's HA entities | None made for people from the other home | Pass |

### 5. Movement and trip history

| Test | Outcome |
|---|---|
| Ben drives home in real time (12 points, 5 s apart); Eve on Home B sees him arrive near home, with battery 61% | Pass |
| Eve (all trips) gets Ben's points from Home A | Pass |
| Dan (admin) gets Ben's trips | Pass |
| Ben (own trips only) is refused Dan's trips: `unauthorized` | Pass, after the setup fix in Finding 1 |
| Finn is refused Ben's trips: `unauthorized` | Pass |

### 6. The map for each of the 6 logins, at desktop and phone size (12 runs, read-only)

Each run checked:
- The "My home / Weekend Crew" switcher shows for clan members and is absent for Finn.
- People from the other home are not in "My home", only in the clan view.
- Tapping someone from the other home opens them. Admins and Eve see "…is in your clan from another home"; Ben and
  Cara see "Trip history for Dan is turned off for your login".
- At phone size, the page doesn't scroll sideways.
- The card has no JavaScript errors.
- The browser sent no changes (writes are blocked).

**Outcome:** all 12 passed.

![Alice clan view](img/a-alice-desktop-clan.png)
*Alice's clan view (desktop). Eve shows with an "Another home" chip; Dan is further down the list.*

![Eve clan view on phone](img/b-eve-phone-clan.png)
*Eve's clan view (Home B, phone size): her home at the top of the map, Home A at the bottom.*

![Ben history off](img/a-ben-desktop-remote-dan.png)
*Ben taps Dan: trip history is off for his login, as intended.*

![Finn](img/b-finn-desktop-home.png)
*Finn is in no clan: no switcher, and only Home B's people.*

### 7. Leaving

| Test | Outcome |
|---|---|
| Eve leaves; Home A drops her within seconds, and her history at Home A is gone (`track` refused) | Pass |
| Eve no longer sees Home A | Pass |
| Eve joins again and shows up at Home A again | Pass |

### 8. A real phone (Android emulator)

| Check | Outcome |
|---|---|
| Dan's real OwnTracks joins Home B from the setup link: Chrome → **Connect my phone** → **Apply** | Pass |
| Dan's phone reports to Home B (connected) | Pass |
| Dan drives in real time (10 GPS fixes, 4 s apart) and Home A follows him to the end point | Pass |
| Alice's Companion app (Home A) → Clan Radar → **Weekend Crew** lists Dan ("Driving", Northampton, "Another home") and Eve | Pass |

![Companion](img/companion-alice-clan.png)
*Alice's Companion app on the emulator with the clan picked: Dan (driving, real phone) and Eve at Northampton;
Ben and Alice at Springfield.*

## Findings and suggestions

### Finding 1: a login linked to its phone only through Clan Radar gets everyone's trips (fix before release)

- **What happens:** when an admin adds a phone and picks the person in Clan Radar (`clan_radar/add` with
  `person`), the member is linked to that person. But the tracker is not added to the HA person's
  `device_trackers`.
- **Why it matters:** `access.has_phone()` only looks at the person's `device_trackers`. So a new non-admin login
  set up this way counts as a "family screen" (`DISPLAY = FULL`), not a person (`NEW_LOGIN`, own trips only), and
  gets **all trips**. With clans, that now includes trips of people from **other homes**.
- **Seen in the first run:** Ben, a new login, was given Dan's (Home B) trip history.
- **Workaround used in the test:** attach each tracker to its person, as HA's People settings would. With that,
  Ben and Cara are correctly limited.
- **Suggestions:**
  - Make `has_phone()` also count members whose Clan Radar `person` link points at the login's person.
  - Or have `async_add_member(..., person=…)` add the tracker to that person.
  - Since this exists on `main` too, consider making clans require `history == "all"` *and* an explicit admin
    grant before showing another home's trips.

### Finding 2: "0 trips" shown when trip history is off (UX)

Ben tapping Dan sees "Dan's trips · 0 trips · 0.0 mi · last 24 hours" above "Trip history for Dan is turned off".
The counts look like real data. **Suggestion:** hide the trip counts when history isn't allowed.

### Finding 3: old speed shown next to "No signal" (UX)

In Companion, Ben showed "No signal" next to "30 mph" from his last drive point. That's because the simulated
phone stopped reporting mid-trip. **Suggestion:** hide or grey out speed once someone is "No signal" or "Phone
dead".

### Finding 4: the moment right after joining (UX)

Right after Dan joins, his clan box says "1 person" and lists only Dan, until the first sync a few seconds later.
**Suggestion:** a short "Connecting to the other home…" line until the link's first message gets through, so it
doesn't look like the join failed.

### Finding 5: the join message on phones (UX, minor)

"Pick it above the list to see everyone" shows on the Clans panel, but the switcher is on the people view, which
the phone user has to go back to first. **Suggestion:** a **Show clan** button in the success message that picks
it.

### Not tested yet (suggested next)

| Area | Why it matters | How |
|---|---|---|
| clanradar.net relay | AGENTS.md says Albert's server may pass only phone webhooks, not clan hooks | Pair one test HA with a test household, link to the other |
| Nabu Casa cloudhooks | Invite links are `hooks.nabu.casa/...` | A test HA with a Nabu Casa trial |
| One home offline, then back | Backoff (10 s up to 15 min), "can't be reached" note after 10 min, catch-up of held-back points | Stop home B's HA for 15 min, then start it |
| Restart persistence | Links, people and `seq` after an HA restart on each side | Restart one HA mid-test |
| Rename, delete clan, "Remove their home" | Rename sync (`named_at`), `bye` / 410 handling | More two-home tests |
| Three homes | People passed on through a second link ("everyone sees everyone") | A third test HA |
| Limits | 20 clans, 20 links, 50 remote people, 800 points per send | API tests with a backlog of points |
| Real iPhone and a second real Android | Only one emulator was available | Real phones on the test HAs, briefly |
| Kids' own logins | Cara's login used the default permissions only | Set kid permissions to "none" and re-check |

### Notes on the test harness

- The first run found 2 problems in the test setup, now fixed:
  - Logins left over from earlier sandbox tests broke "3 per home". Reset now removes every non-owner login.
  - The permissions issue in Finding 1.
- The second run had 4 failures in the map test (Ben and Cara, at desktop and phone size), because the test
  expected the wrong text. It now expects "turned off" for logins limited to their own trips. After that the map
  tests passed (12 of 12).
- The emulator's first report came from its previous position (Springfield) before the Northampton fix. That's an
  emulator detail, not Clan Radar. The live drive then moved Dan correctly.
- **Suggestion:** one clean end-to-end run of everything together before release.

## Files

- This report: `docs/test-reports/0.9.9b1-clans/` (Markdown, PDF and the screenshots in `img/`).
- Screenshots show made-up people at made-up places; addresses are replaced with `home-a.example.net` and `home-b.example.net`, and the invite link in the first screenshot is masked.
