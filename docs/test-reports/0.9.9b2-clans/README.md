# Clan Radar 0.9.9b2 "Clans": retest report

- **Build:** `origin/beta-clans-do-not-install` (`fa1068b`, "0.9.9b2: fixes from the two-home clans test")
- **Date:** Sunday, December 20, 2026
- **Where:** the same two throwaway Home Assistants in Docker as the 0.9.9b1 test, never a real family's HA
- **Result:** all 5 findings from the 0.9.9b1 report are fixed, and all 6 reruns Jonathan asked for pass. No new
  Clan Radar issues were found.

## Summary

| Area | Checks | Result |
|---|---|---|
| Unit tests in the branch | 660 | All pass |
| Two-home clan tests (API and browser) | 32 (29 + 3 new) | All pass |
| Android emulator: real OwnTracks and Companion | 4 | All pass |
| Findings from 0.9.9b1 | 5 | All fixed |
| New Clan Radar issues | 0 | |

## Setup

Same as the 0.9.9b1 test: two Home Assistant 2026.12.2 containers, each at its own https address. Home A is in
Springfield (Alice owner, Ben, Cara kid). Home B is in Northampton (Dan owner, Eve, Finn). Dan's phone is the
Android emulator with the real OwnTracks app, and Alice's Companion app runs on the same emulator. The other 5
phones are simulated OwnTracks phones. Browsers are Chromium through Playwright at desktop size (1366×900) and
phone size (390×844).

One change from 0.9.9b1: the test setup no longer attaches each phone's tracker to its HA person. People are set up
the way an admin does it in Clan Radar (`clan_radar/add` with `person`), which is what Finding 1 was about.

The test code and the scripts that build the two HAs live in a private harness (not in this pull request); they can be shared on request.

## Jonathan's 6 reruns

| # | Rerun asked for | Outcome |
|---|---|---|
| 1 | Movement and trip history without the "attach tracker" workaround | Pass |
| 2 | Eve is refused the other home's trips until an admin ticks "other homes" | Pass |
| 3 | No "0 trips" when trip history is off | Pass |
| 4 | Right after joining: "Connecting…" or the other home's people within about 5 s, then **Show clan** | Pass |
| 5 | Companion: a phone that stopped mid-drive shows "No signal" with no speed | Pass |
| 6 | The map credit folds into its ⓘ after about 10 s | Pass |

### 1. Trip history with phones linked only in Clan Radar (Finding 1)

| Test | Outcome |
|---|---|
| Ben's phone is linked to his person only in Clan Radar. `clan_radar/access/list` shows him as a person with a phone (`phone: true`), trip history "own", and other homes off | Pass |
| Ben is refused Dan's trips: `unauthorized` | Pass |
| Finn (no clan) is refused Ben's trips | Pass |
| Dan (admin) gets Ben's trips | Pass |

### 2. Trips of people from other homes need an admin's tick

| Test | Outcome |
|---|---|
| Eve (all trips at home) with "other homes" off is refused Ben's trips: `unauthorized` | Pass |
| Eve still sees where Ben is, without the tick | Pass |
| Dan ticks "other homes" for Eve; she then gets Ben's trips | Pass |

![Eve sees Alice's trips](img/b-eve-desktop-remote-alice.png)
*Eve, after Dan's tick, opens Alice from the other home: "Alice is in your clan from another home. Their trips here
start from when they joined."*

### 3. No "0 trips" when history is off (Finding 2)

The map test ran for all 6 logins at desktop and phone size (12 runs). Logins without the other home's trips see
"Trip history for Dan is turned off for your login" and no trip counts.

![Ben, history off](img/a-ben-desktop-remote-dan.png)
*Ben taps Dan: only the "turned off" note, no "0 trips · 0.0 mi" line.*

### 4. Right after joining (Findings 4 and 5)

Dan joins at phone size on Home B. Within a few seconds the panel shows either "Connecting to the other home…" or
Home A's people. **Show clan** in the success message picks the clan, and Alice and Ben show in the list. The
"Connecting" line is gone once they arrive.

![Show clan](img/b-dan-phone-show-clan.png)
*Dan (phone size) after tapping Show clan: the clan is picked, and Ben shows with an "Another home" chip.*

### 5. No old speed next to "No signal" (Finding 3)

Ben's simulated phone stopped reporting right after a drive point at 48 mph.

| Check | Outcome |
|---|---|
| Browser (Alice, phone size): Ben's row says "No signal" and shows no mph | Pass |
| Companion (Alice, emulator): Ben's row says "No signal · last seen 4 min ago" and shows no mph. In 0.9.9b1 it said "30 mph" | Pass |

![Ben no signal](img/a-alice-phone-ben-no-signal.png)
*Alice (phone size): Ben is No signal, with no speed.*

![Companion](img/companion-alice-clan.png)
*Alice's Companion app on the emulator: the clan with Dan (real phone, driving) and Eve at Northampton, and Ben
"No signal" with no speed.*

### 6. The map credit folds

For Alice at desktop and phone size, the credit ("Esri, HERE, Garmin, © OpenStreetMap contributors") is folded
into its ⓘ 10 s after the card opens.

![Credit folded](img/a-alice-phone-credit-folded.png)
*Alice (phone size) after 10 s: only the ⓘ is left at the bottom right, so names near the bottom aren't covered.*

## Everything else from 0.9.9b1, rerun

All still pass:
- Making the clan and the one-time invite.
- Kids waiting for a parent's OK, and kids not able to invite.
- Who sees whom from each login.
- No HA entities for people from the other home.
- Leaving and joining again.
- Dan's real OwnTracks joining Home B, and his live drive showing at Home A.

## The open question: the default for other homes' trips

Jonathan asked whether "off until an admin ticks it" is the right default for trips of people from other homes,
even for a login that already sees everyone's trips at home.

**Answer from the tester: yes, keep it off until an admin ticks it.** That's how 0.9.9b2 already works, so no change is
needed.

## Notes

- **Pins overlap on a phone** (Jonathan's note): seen here too. At phone size, Alice's and Cara's pins sit on top of
  each other at Springfield, and Alice's and Ben's labels touch. It's cosmetic.
- **Browser error `Object {"log":[],"name":""}`** (Jonathan's note): not seen here. The card logged no JavaScript
  errors in any browser run.
- **Test harness:**
  - The first try at the "No signal" test waited for the wrong field. A phone that goes quiet mid-drive gets
    `status: "no_signal"`, while `quiet` is only for a phone that goes quiet while staying somewhere. Fixed in the
    test, then it passed.
  - The browsers run in UTC, so times on browser screenshots read 5 hours ahead (for example "Since 9:18 PM").
    Companion shows local time. Setting the browser time zone is a small harness fix for next time.
- **Not tested yet:** same list as the 0.9.9b1 report (relay with clan hooks, Nabu Casa cloudhooks, one home
  offline, restarts, three homes, limits, a real iPhone).

## Files

- This report: `docs/test-reports/0.9.9b2-clans/` (Markdown, PDF and the screenshots in `img/`).
- The 0.9.9b1 report it follows up: `docs/test-reports/0.9.9b1-clans/`.
- New tests in the private harness for 0.9.9b2: `test_ben_linked_only_in_clan_radar_is_a_person_not_a_screen`,
  `test_other_homes_trips_need_an_admins_tick`, `test_map_credit_folds`, `test_quiet_phone_shows_no_speed`.
- Screenshots show made-up people at made-up places.
