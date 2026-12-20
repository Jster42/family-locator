# Design note: homes as the top level of a clan

Status: proposal, from the 0.9.9b2 three-home test (`docs/test-reports/0.9.9b2-three-homes/`). Not built.

## The problem

Today a clan in each Home Assistant holds a flat list of "people from other homes". A home gives each of them a new
id on every link (`remote_id(lid, rid)`) and passes them on to its other links under that id. That's safe in a chain
(A–B–C), but around a loop each hop makes a new id, and nothing can tell that two entries are the same person.

In the test, three homes in one clan with every pair linked grew to about 100 entries for 6 people in 2 minutes. Each
home got its own people back, and someone who left never fully went.

## The idea

A **home** is the top-level object in a clan, and **people are nested under the home they belong to**. Only that home
says who its people are.

```
clan "Road Trip"
  home 9f3c…  "Springfield"     version 42, signed by 9f3c…
    person a1  Alice
    person a2  Ben
  home 41d7…  "Northampton"     version 17, signed by 41d7…
    person b1  Dan
    person b2  Eve
  home c88e…  "Amherst"         version 8,  signed by c88e…
    person c1  Gina
```

Which of a home's people are in which clan stays per person, as today (Eve in Road Trip, not in Book Club).

## How it fixes the triangle

| Problem | With homes on top |
|---|---|
| The same person arrives two ways | A person is `(home id, person id)`. Two ways, one key: shown once. |
| A home's own people come back around | A home drops any home entry with its own home id. |
| Someone who left lingers | Each home's list has a version only that home raises. A newer list without Hank replaces any older copy that still has him. |
| Which way to trust | Keep the highest version; on a tie, the direct link to that home. |

## Trust

Today's per-link ids stop one home from taking over another's ids. Homes on top keep that, and go further:

- **Home id = key.** Each home makes an Ed25519 key pair once (PyNaCl is already used). Its home id is the fingerprint
  of the public key.
- **Signed lists.** A home signs its own list: version, its people, their status and newest points. Homes in the middle
  pass it on unchanged. They can drop it, but can't add a fake person, remove a real one, or move someone.
- **Checked on arrival.** A list is taken only if the signature matches the home id, and its version is newer than the
  one already held.
- Links stay as they are (a webhook and a shared key per pair of homes). The signature is about who said it, the link
  key about who may hear it.

## Wire

A sync becomes a list of signed home lists instead of a flat list of people:

```json
{"t": "sync", "v": 2, "name": "Road Trip", "named_at": 1766264400,
 "homes": [
   {"home": "9f3c…", "pub": "…", "ver": 42, "label": "Springfield",
    "people": [{"id": "a1", "name": "Alice", "kid": false, "snap": {…}, "points": […]}],
    "sig": "…"}
 ]}
```

A home lists its own home, and every home it holds for this clan, at its newest version. Points could move out of the
signed part if they're too big for one message, each signed on its own.

## Other things it makes easy

- **Show the home:** the card could say "Amherst" or "the Smith home" instead of just "Another home".
- **Trips per home:** the "other homes" tick could be per home.
- **Remove a home:** dropping a home is one entry, with all its people.

## Costs

- **Wire v2:** both sides must speak it. A 0.9.9 home could stay on v1 links, with v2 only between homes that both
  know it.
- **Migration:** people from other homes are stored, with their history, under per-link ids. Keep those for storage
  and add `(home id, person id)` on top, so history isn't lost.
- **The home key** must survive backup and restore (keep it in `.storage` with the rest of Clan Radar). A home that
  loses it comes back as a new home, and its people show up again once.
- **Clock-free versions:** versions only go up per home, so no clocks need to agree.

## Until then

Refuse to join a clan this home is already in (`async_join`, when `cid` is already in `self.clans`). Clans then stay
a tree, which works today. This design is what lets every home link to every other later, which also keeps a clan
together when the home in the middle is offline.
