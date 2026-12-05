# Atomic — Version Description Document

**Version 3.34** · 5 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.34 |
| Release date | 2026-12-05 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 136,807,001 bytes |
| Asset SHA-256 | `9028b51fa252ea5abd1ddd93ece742814e026231e33b6fd3fa9eb5cae2d1ec90` |
| App exe SHA-256 | `7db0381b3413318df97a7a73d008807dc496bbfbfe803630ae46313e9583a8ff` (`app\Atomic.exe`, 8,535,356 bytes) |
| Bridge SHA-256 | `f992e7a978c07c726b44eef61c7e4a57340589625f2abde98350c7af04daa772` (11,202,251 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.33 — `docs/VDD-3.33.md` |

---

## 2. System overview

Unchanged from 3.33.

---

## 3. Inventory of materials released

As 3.33 §3, and one module added: `helpers/imdb_ratings.py` (IMDb's
per-episode ratings and the index they are read from). Removed from
`helpers/ratings.py`: `cinemeta_scores` and `CINEMETA_SEASON_SHARE`,
which had no caller left (rule 11, at his word).

**Changes since the last release** (`git log released/3.33..released/3.34`):

| Commit | Summary |
|---|---|
| a177d38 | Cards scale up on screens wider than 1920 CSS px, not only down |
| afcf0a8 | Atomic 3.34 |

Each message carries its measurements.

---

## 4. What this version provides

**IMDb ratings on every episode.** The title page's episode list and the
player's episode panel show IMDb's rating immediately left of TMDB's on
each row ("Oct 3, 2026 · IMDb 9.3 · TMDB 8.1"); either one with no number
is left out. Before, each season showed one source - Cinemeta's when it
rated most of the season, TMDB's otherwise.

**Cards the same share of the screen on 2K and 4K too.** 3.33 shrank
cards on scaled screens and never enlarged them; a 2K monitor at 100%
drew posters a quarter smaller than 1080p. Cards now scale up as well,
with covers fetched at the larger size. 1080p and anything at or under
1920 CSS px wide is unchanged.

---

## 5. Design notes

**Where IMDb's numbers come from.** IMDb's GraphQL answered 403 from here
on all three hosts the site uses, and Cinemeta's `rating` turned out to
be an old snapshot: 0 of Breaking Bad's 62 rated episodes agreed with
IMDb's current number within 0.1 (pilot 7.7 against 9.1); it rates no
anime. IMDb's non-commercial datasets answer keyless -
`title.ratings.tsv.gz` (8.8 MB) and `title.episode.tsv.gz` (55.8 MB) at
datasets.imdbws.com - and are joined once a week into `imdb_index.db` in
the data folder (36 MB: 884,806 rated episodes and every series' season
lengths). A season's lookup is one indexed read, under 1 ms.

**Built in a second process.** The join is a merge over the two files,
both sorted by id (0 inversions measured over 11.8M lines): 120 s and
631 MB in the first version, 10.6 s and 313 MB peak now. It runs as
`Atomic.exe --imdb-index <path> <parent pid>` (main.py, before Qt is
imported, the mpv host's pattern) at below-normal priority, so the
parsing never holds the window's interpreter, and it abandons itself if
the app closes first. A stale index answers while its replacement
builds; with none yet the lists draw TMDB's numbers at once and redraw
when the build lands (about 20 s, the first time only).

**A season is matched by where it starts.** A Cinemeta season gets IMDb's
numbers only when it begins, counted in episodes from the first, exactly
where one of IMDb's seasons begins; its episodes are then read forward
by position. Measured over 11 titles: nine share one layout; Black
Clover's Cinemeta season 1 (170) is IMDb's 51/51/52/16, so its season 2
is IMDb's season 5; Demon Slayer keeps seasons 1, 2, 4 and 5 and refuses
3, which starts inside IMDb's season 2 and would otherwise carry the
next arc's ratings; One Piece (one IMDb season of 1,180) keeps season 1
only.

**Cards.** `CARD_K_MAX` is 2.5 (from 1): 2K at 100% is k = 1.333, 4K at
100% 2.0, each 8.3% of the screen per poster as on 1080p. A card's cover
is asked for at 160 x max(1, k) CSS px (`cardArtCss`).

---

## 6. Configuration and user data

As 3.33, and `imdb_index.db` in the data folder, written by the app
itself, rebuilt weekly; deleting it only means one more build.

## 7. External interfaces

As 3.33, and `datasets.imdbws.com` (two files, weekly, keyless). If it
refuses, the IMDb half of each row is absent and TMDB's stays; a failed
build is retried after an hour.

## 8. Installation and removal

Unchanged from 3.33 §8.

---

## 9. Known limitations

Carried forward from 3.33 §9, and:

- **The first IMDb numbers arrive about 20 s after a list first opens**
  on an install with no index (download plus build), then instantly.
- **Not exercised:** the weekly rebuild of a stale index, a failed
  download, and the build's effect on frame timing (it is a separate
  process; not timed).
- **The 2K card change is unphotographed on a 2K panel** - none is
  connected here; it is the same formula 3.33 measured at 125%.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), on the test monitor,
never his, sound off (`ATOMIC_NO_AUDIO`).

**Harnesses:** the real child build into a temp folder (exit 0, the
index's numbers equal to IMDb's files row for row on JJK, Breaking Bad,
Demon Slayer and One Piece); the season mapping over 11 titles against
Cinemeta's live lists; both lists' rating methods offscreen - TMDB drawn
in 1.2 ms with no index, the build's callback at 17.3 s, then both.

**Frozen build:** the copy's first index built by the app's own child in
10.6 s (`imdb index: built`, 884,806 episodes); Brooklyn Nine-Nine S7
photographed with TMDB alone at 1.5 s and "IMDb 7.9 · TMDB 7.7" at 26 s,
no page switch, every number equal to the index; Black Clover S2 on the
title page and in the player's episode panel at S02E09, the same line on
both. **Release build:** Defender clean on the bridge, the app exe and
the asset; the archive read back for 3.34 in both version places, the
new names present and the removed ones absent.
