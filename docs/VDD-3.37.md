# Atomic — Version Description Document

**Version 3.37** · 9 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.37 |
| Release date | 2026-12-09 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,358,137 bytes |
| Asset SHA-256 | `7874750819ebc8facc632459b7aa76a4ec81823a405a13cbce012ba9ea163934` |
| App exe SHA-256 | `d9bc2cf82f5bde137b6cdf016d1d335d7ba95dfe18fbd2ee8fac14e4ddd47547` (`Atomic\Atomic.exe` in `app.zip`, 8,647,000 bytes) |
| Bridge SHA-256 | `563233449c1d7464b06b46b53745622b65d865f06497f7644ea1050d9ea0e20c` (11,178,939 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.36 — `docs/VDD-3.36.md` |

---

## 2. System overview

Unchanged from 3.36.

---

## 3. Inventory of materials released

As 3.36 §3, and three modules added:

- `helpers/film_collections.py` — TMDB's film collections: the shipped
  seed, `collections.json` over it, a film's watched mark, a collection's
  state, its genres and rating, and the collections Home continues.
- `helpers/collection_seed.py` — generated (259 collections, 833 films);
  regenerate with the test skill's `make_collection_seed.py`, never edit.
- `helpers/related.py` — what sits under a title: TMDB's recommendations,
  the catalogue rows sharing its genres, a reading title's neighbours, and
  a novel's site-genre neighbours, kept a week in `related_cache.json`.

**Changes since the last release** (`git log d27a6c1..released/3.37` —
releases 3.30 to 3.36 were cut elsewhere and carry no `released/` tag;
`d27a6c1` is development brought up to 3.36's tree, checked identical to
`v3.36` under `src/` and `packaging/`):

| Commit | Summary |
|---|---|
| 03467bc | Every sort loads its cards at the bottom, as Most Watched does |
| d7262b3 | Atomic 3.37 |

The messages carry their measurements.

---

## 4. What this version provides

**Collections on Movies.** Movies has two tabs, Movies and Collections.
A collection opens to its films in release order, each with its own
watched tick, and a Continue that plays the first unwatched film. The
Collections tab has the catalogue's Filter (genres, All / Started / Not
Started) and Sort, and no progress; Home's **Continue Collections** row
carries the progress, for collections with at least one film watched.
Collections head Discover (Top 10 Movies Collections) and have their own
section in the search.

**What sits under a title.** Scrolling down any details page brings up
its collection (as one card), **More Like This** and **You Might Also
Like** as tabs of grid cards, on the title's own backdrop, blurred.
Scrolling up at the top, or Escape, goes back. Films and series take
TMDB's recommendations; anime only titles AniList files; manga, manhwa
and manhua the reading index of the same medium; novels the titles their
own site files under the same genres, and that site's popular novels.

**Search.** Rows in Discover's order with Cast last; the first answer in
about half a second; Discover in the sidebar leaves a search.

**Cards with no cover** show the app's mark on a slab, with no frame.

---

## 5. Design notes

**TMDB has no "every collection" call**, so the seed is built from the
collections behind the 1,000 most-voted films and the app learns more as
films are opened (`LEARN_PER_DRAW` a Home draw).

**A film had no watched mark.** The player ticks an episode at 85% and a
film had nothing; it now writes `history.FILM_KEY` at the same point.
Films watched before 3.37 read unwatched until ticked.

**The sheet is the page going on.** A web view cannot be see-through over
Qt, so the sheet's document is handed a picture of the page, lays it
where the page is, and scrolls it up while the rows come from below — one
curve, transforms only. It lives in a holder widget of its own: as a
child of the page it made every sibling native, and the page stack then
covered it.

**A page claims its wheel** from the app-wide relay (`wheel_claims`),
which had scrolled the episode list wherever the pointer was. While the
sheet is up the wheel reaches Qt, so it is forwarded to the document.

**A new `/api/` route name is checked against `answer()` first.** The
sheet's route was first `more`, which shadowed the catalogue's next-batch
route and stopped every watch and read page at its first screen — caught
before release; it is `related`.

---

## 6. Configuration and user data

As 3.36, and two new cache files in the data directory:
`collections.json` (collections fetched over the seed) and
`related_cache.json` (suggestions, a week). The resume and history files
gain `film` marks. No existing file changes shape.

## 7. External interfaces

As 3.36, and TMDB's `/collection/{id}`, `/{movie|tv}/{id}/recommendations`,
`/similar` and `/external_ids`, with the bundled key. A refusal leaves the
seed's collections and the catalogue's own suggestions.

## 8. Installation and removal

Unchanged from 3.36 §8.

---

## 9. Known limitations

Carried forward from 3.36 §9, and:

- **Films watched before 3.37 carry no watched mark**, so their
  collections do not appear on Home until a film is watched or ticked.
- **A wheel over the episode list while the sheet is closed was not
  exercised live**: a posted wheel reaches Qt only under the real pointer.
  Proved offscreen and on the sheet's own document in headless Edge.
- **Six SWAT rows** in a manhwa's suggestions show the mark: their cover
  URL answers a page and MangaDex and AniList have nothing either. The
  same rows show the mark in the search.
- **Manga and Manhwa's catalogue scroll plateaus** after its first few
  batches (40 → 48, 58 → 73 measured); a control on the code before this
  release does the same, so it is older than 3.37 and not addressed here.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), on the test monitor,
never his.

**Harnesses:** the wheel relay offscreen (a notch over the left column
moved the list 60px before, 0 after); the sheet's document in headless
Edge at 100% and 125% (a notch up from 1, 3 and 4px leaves, from 12px
glides first); novel suggestions on three Arabic novels (20 rows each,
1.5-2.0s).

**Frozen build:** Movies › Collections, a collection's page, Home's
Continue Collections and Discover, photographed; the sheet opened on a
film, a series, a manhwa and a novel (picture in place 28-52ms, 142-174
frames over ~720ms); the catalogue pages scrolled in headless Edge
against the frozen server (Movies 151 → 534, Series 179 → 533, Anime
150 → 447 cards); "kingdom hearts" and a manhwa's suggestions with every
card holding a source. **Release build:** Defender clean on the bridge,
the app exe and the asset; the archive read back for 3.37 and the three
new modules, `3.36.1` absent.
