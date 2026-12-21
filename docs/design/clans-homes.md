# Design: homes as the top level of a clan

- **Status:** built in [#162](https://github.com/hurrell87/Clan-Radar/pull/162) (0.9.9b6, branch `clans-v2-homes`). See
  [As built](#as-built-099b6) for where it differs from this proposal. From the three-home tests of 0.9.9b2 and 0.9.9b3
  (`docs/test-reports/0.9.9b2-three-homes/`).
- **Decided:** clans don't go into a release until this design is built. The 0.9.9b clan builds stay test builds,
  so v2 is the only clan format a release ever has: no 0.9.9 homes to stay compatible with, and no clan data to
  migrate.
- **Asks of the maintainer:** the decisions under [Open questions](#open-questions), then build in the
  [phases](#build-in-phases) below.

## The problem

Today each Home Assistant holds a clan's people from other homes as a flat list. A home gives each of them a new id
on every link (`remote_id(lid, rid)`) and passes them on to its other links under that id. In a chain (A–B–C) that
works. Around a loop each hop makes a new id, and nothing can tell that two entries are the same person.

Measured in 0.9.9b2, with three homes in one clan and every pair linked:
- About 100 entries for 6 people per home within 2 minutes, stopped only by `MAX_REMOTE` (50 per link).
- Each home got its own people back, 19 copies each.
- Someone who left kept 1–3 copies in every home.

0.9.9b3 stops a home from joining a clan it's already in (`already_in`), so clans stay a tree. That works, but:
- A home cut off from the clan (its only link ended) keeps the clan with no links, and can't join again:
  `already_in`. Only deleting the clan there helps.
- A tree has a single point of failure: if the home in the middle is offline, the homes on either side lose each
  other.

## Goals

1. Each person shows once in every home, however many ways they arrive.
2. A home never gets its own people back.
3. Someone who leaves, and a home that leaves, is gone from every home within a minute or two.
4. A home that's gone for good is forgotten, even when two other homes could keep repeating it to each other.
5. Any home may link to any other in the same clan: no loops to avoid, no refusals.
6. A home in the middle can pass other homes' people on, but can't invent, change or hide anyone without it showing.
7. Nothing new for users to set up. Updating from a 0.9.9b test build keeps a home's own people and their history.

Not a goal: hiding a clan's people from a home in the middle. As today, a home that passes people on sees them.

## The model

A clan holds **homes**; each home holds **its own people**. Only a person's own home says who they are, where they
are, and whether they're in the clan.

```
clan "Road Trip"  (cid, as today)
  home 9f3c…  "Springfield"     ver 42, alive 2026-12-20 17:31, signed by 9f3c…
    person a1  Alice
    person a2  Ben
  home 41d7…  "Northampton"     ver 17, signed by 41d7…
    person b1  Dan
    person b2  Eve
  home c88e…  "Amherst"         ver 8,  signed by c88e…
    person c1  Gina
```

- A person is identified by **(home id, person id)**. The person id is today's `clan_rids` value: random, per person,
  stable, set by their home.
- Which of a home's people are in which clan stays per person (Eve in Road Trip, not in Book Club).
- Locally, each remote person still gets a storage id for the database (today's `clan_…` ids), so history code
  stays as it is. The storage id becomes `hash(home id, person id)`, the same on every link.

## Identity and trust

- **Home key:** each home makes an Ed25519 key pair once (PyNaCl is already a dependency), stored in Clan Radar's
  `.storage` file. The **home id is the fingerprint** of the public key (for example the first 16 bytes of its
  SHA-256, hex).
- **Signed home list:** a home signs its own list for each clan: home id, public key, clan id, version, label, and
  its people with their snapshot (status, place, battery, kid, the kid's OK). The signature covers all of it.
- **Points** (location history) are too big to sign with the list. Each batch of a person's points is signed by
  their home on its own: home id, person id, first and last `tst`, and the points.
- **Checked on arrival:** a list or batch is taken only if:
  - its key matches the home id,
  - its signature is valid,
  - its clan id is this clan,
  - and, for a list, its version is newer than the one held.
  Anything else is dropped and counted (see [Diagnostics](#diagnostics)).
- **Links stay as they are:** a webhook and a shared key per pair of homes. The link key says who may hear a message.
  The home signature says who said it.

What this protects:
- A home in the middle can't add a fake person, remove a real one, move anyone, or approve a kid. It can still
  drop a home's list, but a home that's dropped turns stale and then shows as "can't be reached" (see below). It
  doesn't silently change.
- An old list can't be replayed, because the version must go up.

## Versions and liveness

- **Version:** a whole number per home and clan, stored with the key, that only goes up. The home raises it when
  anything in its list changes: someone joins, leaves, moves to another place, or a kid is approved.
- **Alive stamp:** the home also raises the version at least every `HEARTBEAT_S` (5 min today), even when nothing
  changed. So a home that's still there always has a newer version coming.
- **Stale:** if no newer version of a home arrives for `FAILING_AFTER_S` (30 min today), other homes show that home's
  people as "can't be reached" and stop passing the home on.
- **Forgotten:** after 7 days stale, the home and its people are removed, with their history at this home.

This is what makes goal 4 work. When home C's only link ends, homes A and B may each still hold C and list it to the
other, but neither can make C's version go up. C turns stale within 30 minutes everywhere and is forgotten later. No
loop can keep a home alive, because only the home itself can sign a newer version.

## Merge rules

When a sync arrives on link L:

```
for each home list H in the message:
    if H.home == my home id:                 drop   # my own people coming back around
    if not valid(H):                         drop   # signature, key, clan, size
    held = homes[H.home]
    if held and H.ver <= held.ver:           note L as a way to H.home; keep held
    else:                                    homes[H.home] = H; note L as a way to H.home
for each point batch P:
    if valid(P) and P.home != my home id:    store under storage_id(P.home, P.person); skip points already held
```

- **People inside a home:** a newer list replaces the older one. Anyone not in the newer list has left the clan, and
  their history at this home is deleted.
- **What a home sends on link L:**
  - its own list (re-signed only when it changes or for the alive stamp),
  - every other home it holds for this clan that isn't stale, as it holds it (unchanged, with the original
    signature),
  - points it hasn't sent on L yet.
- A home lists another home on L even if it learned it from L. Versions make that harmless, and the rules stay
  simple.

## Joining, leaving and links

- **Joining:**
  - Any home may join a clan through any home that's in it, also when it's already in the clan through another
    one. The second link only adds a way.
  - `already_in` goes away.
  - A home that's cut off simply joins again.
- **A person leaves:** their home raises its version without them. Everyone has it within a sync or two.
- **A home leaves a clan** (its last person leaves, or the clan is deleted there): it sends a final signed list with
  `"left": true` and no people, on every link. Homes holding it delete it and its people at once, and pass the final
  list on. They keep the `left` version for 7 days, so an older copy can't bring the home back.
- **A link ends:** only that way is gone. Homes still reachable another way stay. A home that was reachable only
  through that link turns stale, and then is forgotten, as above.
- **Kids:** a kid's OK is in their own home's signed list, so no other home can approve one.

## Concurrency

The `KeyError` in 0.9.9b2 (`_drop_people`, a sync dropping the same person while a delete awaited the database)
shows the rule: **one `asyncio.Lock` per clan** around every change to its homes, people or links. That covers sync
in, join, leave, end link and delete. Inside the lock, don't hold a list of ids across an `await` without
re-checking it, and use `pop(key, None)`. Database deletes can run after the lock is released, from a list made
inside it.

## Wire v2

`hello` and `welcome` carry `"v": 2` (see [Test builds before v2](#test-builds-before-v2)).

```json
{"t": "sync", "v": 2, "cid": "…", "name": "Road Trip", "named_at": 1766264400,
 "homes": [
   {"home": "9f3c…", "pub": "…", "cid": "…", "ver": 42, "label": "Springfield", "left": false,
    "people": [{"id": "…", "name": "Alice", "kid": false, "ok": true, "snap": {"status": "stationary", "place": "home"}}],
    "sig": "…"}
 ],
 "points": [
   {"home": "9f3c…", "person": "…", "from": 1766260000, "to": 1766264000, "points": [], "sig": "…"}
 ]}
```

- **Limits** (replace `MAX_REMOTE`, which was per link):
  - `MAX_HOMES` = 20 homes per clan,
  - `MAX_PEOPLE` = 50 people per home,
  - `POINTS_PER_SEND` as today across all batches,
  - `MAX_BYTES` as today. Points that don't fit wait for the next send, as today.
- **Every message is still sealed** with the link key (`clan_wire.seal`). The signatures sit inside.
- **Cleaning:** everything is still cleaned on arrival (`clean_person`, `clean_point`, `clean_snap`), after the
  signature check and before storing.

## Test builds before v2

- **Message versions:** `hello` and `welcome` carry `"v": 2`. A home on a 0.9.9b clan build that gets a v2 invite, or
  the other way round, is refused with `update_needed`: "The other home needs to update Clan Radar". There are no
  mixed clans.
- **No migration:** on the first start of a v2 build, clans from 0.9.9b test builds (their links, people from other
  homes and those people's history) are deleted. The changelog says to make the clan again. A home's own people and
  their history aren't touched.
- **Backup and restore:** the home key is in `.storage`, so a restored home keeps its id. A home that loses its key
  comes back as a new home: its people show up again once, and the old home turns stale and is forgotten.

## Card

- Group people from other homes under their home's label (the home's `location_name` by default, or a name set in
  Clans), instead of a plain "Another home" chip.
- Show "can't be reached since …" for a stale home's people.
- The "other homes" trips tick could later be per home. Not needed for v2.
- New strings in all 13 translations.

## Diagnostics

Each clan keeps counters, in the debug log and in Home Assistant's diagnostics download for Clan Radar (new): lists taken, lists dropped by reason (signature, old
version, own home, too big), homes stale and forgotten, and points dropped. These make loops and bad homes visible
in the field.

## Test plan

Unit tests (`tests/test_clans.py`):
- Signing and checking: a bad signature, a wrong key for a home id, another clan's id, and a replayed old version.
- Merge: the same home arriving two ways, your own home coming back, a newer version removing a person, and `left`.
- Liveness: stale after `FAILING_AFTER_S` with no newer version, forgotten after 7 days, and two homes repeating a
  third that can't keep it alive.
- Concurrency: a sync arriving during delete or end link, with no `KeyError`.
- First start of a v2 build: 0.9.9b clans are deleted, and the home's own people and history are kept.

Live tests, with three test HAs (`bin/clans-test --three` in the private harness, `tests/clans3`):
- Chain A–B–C: everyone once; drives and history through B.
- Triangle (every pair linked): everyone once and steady for 60 s, with no copies.
- Leave in a triangle: gone everywhere within 2 syncs, and not back for 60 s.
- B ends its link to C while A–C remains: still everyone once.
- C cut off completely: stale, then joins again with a new invite.
- B offline (container stopped) in a triangle: A and C still see each other directly.
- A 0.9.9b home and a v2 home: the join is refused with `update_needed`, and nothing is half-linked.
- Two clans with one home in the middle: the 13 existing tests still pass.

## Acceptance

- All test plan items pass, with the 0.9.9b2 numbers turned around: at most one entry per person per home, at any
  time.
- No `unknown_error` from clan actions under sync load.
- No loss of a home's own people or history when a 0.9.9b clan build updates to v2.

## Build in phases

Clans went from nothing to 0.9.9b1 in a day, and b2 and b3 followed the same day. At that pace v2 is a few days of
building. The rest is test rounds: each full live run on three test homes takes 10–15 minutes, and findings come back
the same day.

| Phase | What | Size |
|---|---|---|
| 0.9.9b4 (test build, optional) | For testers until v2: join when the clan here has no links left (`if cid in self.clans and self.clans[cid]["links"]`); `pop(pid, None)` in `_drop_people`; the per-clan lock | an hour or two |
| v2 core | Home key, home lists with versions and liveness, merge rules, storage ids by (home, person), `left`, joining any way, the per-clan lock | the biggest part: most of `clans.py` and `clan_wire.py` |
| v2 trust | Signed lists and point batches, checks on arrival, diagnostics | small: PyNaCl does the signing |
| v2 start | `"v": 2`, `update_needed`, deleting 0.9.9b clans on first start | small |
| Card | Home labels, "can't be reached", translations | small |
| Tests | Unit and live, as above. The live harness already covers the chain, triangle, leaving, cut-off and two clans | a day of rounds |

The total is about 2–4 days to a v2 test build that passes the plan above, then clans can go into a release.

## Open questions

1. **Signatures in the first release?** Recommended, since nothing ships before v2 anyway. Without them, a home in
   the middle could fake people, as in the 0.9.9b builds.
2. **Home label:** HA's `location_name`, or a name set in Clans (and can a home change it)?
3. **Stale and forget times:** 30 minutes and 7 days, as proposed?
4. **Limits:** 20 homes per clan and 50 people per home?
5. **0.9.9b4:** worth a test build with the stopgap for testers, or go straight to v2?

## As built (0.9.9b6)

Built in [#162](https://github.com/hurrell87/Clan-Radar/pull/162). Where it differs from the proposal above:

- **History points aren't signed.** The signed list carries each person's newest reading. Older points passed on through
  a home in the middle could be changed, but not who is in the clan or where they are now.
- **Homes aren't named back on the link they're heard by.** Without this, two homes kept a cut-off home alive for each
  other until it went stale. Found live on three homes.
- **A home dropped because no link names it is remembered** with its version, so an old copy still going round can't bring
  it back. A new link in the clan clears that and re-signs our own list, so a home that joins again with an unchanged list
  isn't taken for an old copy.
- **Versions are seconds** (or one more than the last), so a home that left and joined again still counts up.
- **Unchanged lists go as `{home, ver}`.** The other side answers `need` when it doesn't hold that version.
- **The card doesn't group people by home yet.** It gets `fl_home` and `fl_unreachable` on each person from another home.
- **"Stop seeing" someone from another home** still ends the link they come by.
