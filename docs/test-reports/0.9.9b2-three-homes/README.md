# Clan Radar 0.9.9b2 "Clans": three homes, two clans

- **Build:** `origin/beta-clans-do-not-install` (`fa1068b`, "0.9.9b2: fixes from the two-home clans test")
- **Date:** Sunday, December 20, 2026
- **Where:** three throwaway Home Assistants in Docker on a home server, never a real family's HA
- **Result:**
  - **Two clans, one home in the middle:** 13 of 13 pass. Only that home sees all three; the other two never see
    each other.
  - **All three homes in one clan:** a chain works, but linking every pair (a triangle) multiplies everyone to about
    100 entries per home, and deleting the clan then crashed. Two fixes before release, see
    [Also tested](#also-tested-all-three-homes-in-one-clan).
  - One small address-formatting issue, not related to clans.

## Setup

Three Home Assistant containers, each with Clan Radar 0.9.9b2 and its own https address. Each home reaches the
others over https. Two people per home, six in all, each with an HA login, an HA person and a simulated OwnTracks
phone. Everyone is made up, at made-up places.

| Home | Town | People (login) |
|---|---|---|
| A | Springfield, MA | **Alice** (owner, admin), **Ben** |
| B | Northampton, MA | **Dan** (owner, admin), **Eve** |
| C | Amherst, MA | **Gina** (owner, admin), **Hank** |

Two clans, with home B in the middle:

| Clan | Homes | People |
|---|---|---|
| Road Trip | A and B | Alice, Ben, Dan, Eve |
| Book Club | B and C | Dan, Gina, Hank (Eve joins later in the test) |

Homes A and C have no link to each other. Ben, Eve and Hank keep a new login's permissions (own trips only).
Browsers are Chromium through Playwright at desktop size (1366×900) and phone size (390×844).

The test code and the scripts that build the HAs live in a private harness (not in this pull request); they can be
shared on request.

## What was tested, and what happened

### 1. Who sees whom

Checked over the API for all six logins, then watched for 45 s to make sure nobody from the wrong clan shows up and
nobody shows twice.

| Login | Sees from other homes | Outcome |
|---|---|---|
| Alice, Ben (A) | Dan, Eve | Pass |
| Dan (B, both clans) | Alice, Ben, Gina, Hank, each once | Pass |
| Eve (B, Road Trip only) | Alice, Ben | Pass |
| Gina, Hank (C) | Dan | Pass |

Home A's clan holds nobody from home C, even as names an admin could manage, and home C's holds nobody from A.
Pass.

### 2. Movement stays inside its clan

| Test | Outcome |
|---|---|
| Hank drives in Amherst (8 points, 5 s apart); Dan sees him arrive, with battery and trip points | Pass |
| Alice, Ben and Eve never see Hank | Pass |
| Eve is refused Hank's trips, although her home has them | Pass |
| Ben drives in Springfield; Dan and Eve see him arrive; Gina and Hank never do | Pass |

### 3. In the browser

| Test | Outcome |
|---|---|
| Dan (desktop) has My home, Road Trip and Book Club. Road Trip lists Dan, Eve, Alice, Ben; Book Club lists Dan, Gina, Hank | Pass |
| Alice (phone) has only Road Trip: Alice, Ben, Dan, Eve | Pass |
| Eve (phone) has only Road Trip | Pass |
| Gina (phone) has only Book Club: Gina, Hank, Dan | Pass |

![Dan, Road Trip](img/three-dan-desktop-road-trip.png)
*Dan (home B) with Road Trip picked: Eve and himself in Northampton, Ben and Alice in Springfield.*

![Dan, Book Club](img/three-dan-desktop-book-club.png)
*Dan with Book Club picked: Hank and Gina in Amherst. Nobody from Springfield.*

![Alice](img/three-alice-phone.png)
*Alice (home A, phone size): only Road Trip in the switcher, and nobody from Amherst.*

![Gina](img/three-gina-phone.png)
*Gina (home C, phone size): only Book Club, with Dan as the one person from another home.*

### 4. Changes stay inside their clan

| Test | Outcome |
|---|---|
| Eve joins the Book Club: Gina and Hank now see Dan and Eve; Eve sees Gina and Hank; Alice and Ben still don't | Pass |
| Hank leaves the Book Club: gone from home B; nothing changes for home A | Pass |
| Dan ends the Book Club link: home C drops out of B and C sees nobody; Road Trip still linked and working | Pass |

## Findings and suggestions

### Finding: a town's own point shows as "Massachusetts, United States" (address, minor)

- **What happens:** Gina's and Hank's address shows "Massachusetts, United States", in home C and in home B. Their
  spot is exactly the Amherst town point.
- **Why:** for that point Photon answers with the town itself (`osm_key: "place"`, `type: "city"`,
  `name: "Amherst"`) and no `city` field. `_photon_feature_to_nominatim` in `geocoder.py` takes the city only from
  `city` / `town` / `village` / `locality`, and uses `name` only when nothing else is left. State and country are
  there, so "Amherst" is dropped.
- **Other places are fine:** Springfield gives "City Hall Place, Springfield" and Northampton
  "84 Bancroft Road, Northampton". A point a little off the town center gives a street in Amherst.
- **Suggestion:** when `osm_key == "place"` and no city came back, use `name` as the city
  ("Amherst, Massachusetts, United States"). Only Photon users, and only at a town's exact point, so it's rare.

### Note: "Home" next to a speed (UX, minor)

Ben and Hank show "Home" next to "25 mph" in Dan's view, because their last report was the end of a drive, still
moving. Same as the "No signal" speed fix in 0.9.9b2: consider hiding speed once someone is at a place.

## Also tested: all three homes in one clan

Same three homes and six people, with one clan ("Road Trip") instead of two. 6 of 10 tests pass: the chain works, but
the triangle breaks.

### A chain works (A–B–C)

Alice invites Dan; Dan invites Gina. Homes A and C have no link, and hear of each other through B ("a home passes people
on to its other links in the same clan").

| Test | Outcome |
|---|---|
| One clan, the same id in all three homes; links: A 1, B 2, C 1 | Pass |
| Every login sees the other homes' 4 people, once, and it stays that way for 60 s | Pass |
| Home A's clan lists Dan, Eve, Gina and Hank, all through its one link to B | Pass |
| Hank drives in Amherst; Alice follows him through B, with his trip points | Pass |
| Hank leaves; he's gone from A and B and stays gone; he joins again and shows up again | Pass |

### Finding A: a triangle multiplies everyone (fix before release)

- **What happens:** Alice also invites Gina, so every pair of homes is linked. This is allowed: joining a clan the
  home is already in adds another link. Within about 2 minutes, each home held about **100 entries for 6 people**:
  - Home A held 19–20 copies each of Dan, Eve and Gina, and **19 copies of its own Alice and Ben**.
  - Every login saw everyone about 17–20 times, including people from its own home.
  - Hank left, and 1–3 copies of him stayed in every home.
  - It stops only at the cap of 50 people per link (`MAX_REMOTE`), with 2 links per home.
- **Why:** a home gives someone from another home a new id on every link (`remote_id(lid, rid)`), and passes them on
  under that id. Around a loop, each hop makes a new id. `_take_sync` only drops ids that are exactly its own
  (`clan_rids`) or that it already has, so the copies keep coming back as "new" people.
- **Suggestions, in order:**
  1. **Now:** refuse to join a clan this home is already in (in `async_join`, when `cid` is already in
     `self.clans`), with a clear message, like "Your home is already in this clan through another home". Clans then
     stay a tree, which works (the chain above). One check, no change to ids or privacy.
  2. **Recommend separate clans** with one home in the middle (the main test above) for families who shouldn't all
     see each other.
  3. **Later, if every home should be able to link to every other:** give each person one id that stays the same
     everywhere (for example `home_uuid:person_uuid`, set by their own home). A home then shows each id once and
     drops its own people coming back. To keep what per-link ids protect against (one home taking over another's
     ids), keep per-link ids for storage and history, use the global id only to show each person once, and prefer
     the direct link to the person's own home (or have that home sign the id).

### Finding B: deleting a clan can fail with `unknown_error` (fix before release)

- **What happens:** deleting the clan at home C during the triangle failed:
  `KeyError: 'clan_9c84a4776045'` in `_drop_people` (from `async_delete` → `async_end_link`).
- **Why:** `_drop_people` lists the people to drop, then awaits a database delete for each. While it waits, a sync
  coming in can drop the same person, and the next `self.people.pop(pid)` raises.
- **Suggestion:** `self.people.pop(pid, None)` (and skip the database delete if it was already gone). The triangle
  made the window wide, but two homes can hit it too when a sync arrives during a delete.
- Deleting again a moment later worked; all three test homes were cleaned up.

## Files

- This report: `docs/test-reports/0.9.9b2-three-homes/` (Markdown, PDF and the screenshots in `img/`).
- Screenshots show made-up people at made-up places.
