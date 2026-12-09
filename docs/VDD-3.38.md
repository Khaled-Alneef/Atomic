# Atomic — Version Description Document

**Version 3.38** · 9 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.38 |
| Release date | 2026-12-09 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,364,976 bytes |
| Asset SHA-256 | `02be4dfad080faa7e69cc27be68ba1aa30fd0362fb3b968fb2186102dbae066a` |
| App exe SHA-256 | `fe03ddfeed460735c3f6fa51f07e4b807611bb775f5bc20ce1b8e1e83c6008cb` (`Atomic\Atomic.exe` in `app.zip`, 8,651,069 bytes) |
| Bridge SHA-256 | `23cc00b33a479c72ad8d855cec7a1cbf683e7e275ef7f81ff9c2a0ab8098ae74` (11,180,340 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.37 — `docs/VDD-3.37.md` |

---

## 2. System overview

Unchanged from 3.37.

---

## 3. Inventory of materials released

As 3.37 §3; no module added or removed.

**Changes since the last release** (`git log released/3.37..released/3.38`):

| Commit | Summary |
|---|---|
| 2de506f | Atomic 3.38 |

The message carries its measurements.

---

## 4. What this version provides

**Save to My List on a collection.** A collection's page has the same
button as Discover's banner (Save to My List; Saved to My List with a
tick; Remove from My List in red under the pointer). Saved collections
appear in Saved › Watch grouped as Plan to Watch, Watching or Completed
from their films, and reach the status filter there.

**Home.** Continue Collections is the first row, and takes a saved
collection with nothing watched yet (no progress line; its ring starts
Film 1). The banner has a slide for the film he is on in each collection
part way through — the one he stopped in, or the next once it is
watched — and its Continue plays it.

**The episode and chapter list's corners** are no longer cut off.

---

## 5. Design notes

**A collection is saved in collections.json, not series.json.** Every
series.json entry is something the player or the tracker can open; a
collection is neither. `film_collections.saved` / `set_saved` hold the
list and bump `helpers.changes` at the write (rule 13).

**A next film has no History row**, so it sorted behind everything and
off the end of the six banner slides. It is placed by the History row of
the film he touched last in that collection (`_placed_as`). A film he
also saved is left to the saved entry, which carries the banner art.

**The cut corners were a cascading stylesheet.** The details panel's
`QFrame { border; radius }` reached every QFrame inside it, a QScrollArea
included, so the episode list wore a second rounded border; the list's
opaque square ground (`scroll_area`'s `ground`, which keeps scrolling at
the blit path) painted over its arcs everywhere but under the scrollbar.
Scoped to `QFrame#DetailsPanel`.

---

## 6. Configuration and user data

As 3.37, and `collections.json` gains a `saved` map (collection id →
when saved). Nothing else changes shape.

## 7. External interfaces

Unchanged from 3.37.

## 8. Installation and removal

Unchanged from 3.37 §8.

---

## 9. Known limitations

Carried forward from 3.37 §9, and:

- **A Saved collection card's cover continues the next film**, as every
  Saved card's cover resumes; its title opens the collection.
- **The banner slide's Continue was not pressed on the frozen build**: it
  sends the same message as a collection card's ring (`mode: continue`,
  a transient entry), which was exercised.
- `windows/downloads_page.py` and one panel in `windows/player.py` carry
  the same unscoped `QFrame` selector and were not examined.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), on the test monitor,
never his, with the test app muted (`ATOMIC_NO_AUDIO`) from the moment
an early run's stray click started the player for about ten seconds.

**Harnesses:** Home's Continue Collections empty before a save, Harry
Potter in it after, empty after removal; the banner on his history (the
Philosopher's Stone slide, which he had opened) and after marking it
watched (Chamber of Secrets first).

**Frozen build:** the collection page's three button faces and its
saved state after reopening; Saved › Plan to Watch holding the collection;
Home with Continue Collections above Watching; the Chamber of Secrets
banner slide; Brooklyn Nine-Nine's episode panel at all four corners,
diffed against the build before (header 0px, list 2,460px once shifted
by the removed 1px border). **Release build:** Defender clean on the
bridge, the app exe and the asset; the archive read back for 3.38 and the
new names.
