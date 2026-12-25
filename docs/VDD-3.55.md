# Atomic — Version Description Document

**Version 3.55** · 25 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.55 |
| Release date | 2026-12-25 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,713,938 bytes |
| Asset SHA-256 | `dd364054e075b03619d4ba8a1752f1ed06ad20e807e303ef34ea051141ac96b1` |
| App exe SHA-256 | `5a110543dcbe143ef042efd1ef635c3b490e5b2e23c76b75ffd8209a5671f665` (`Atomic\Atomic.exe` in `app.zip`, 8,992,751 bytes) |
| Bridge SHA-256 | `65ae4e0c50c895a5353414a09da8286d9429547ff953a3c5fb0e809beb57ad19` (11,179,315 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.54 — `docs/VDD-3.54.md` |

---

## 2. System overview

As 3.54.

---

## 3. Inventory of materials released

As 3.54 §3, plus one module: `src/helpers/release_names.py`.

**Changes since the last release** (`git log released/3.54..released/3.55`):

| Commit | Summary |
|---|---|
| (this release) | Atomic 3.55 — a source's releases are checked for their show; Skip Intro starts and ends where the song does |

---

## 4. What this version provides

- **A different show no longer plays in place of the one picked** when an add-on lists
  it under the wrong title.
- **The player says when the video may be the wrong show**: three or more subtitles
  measured, none fitting, and the release's name is not the title's.
- **Skip Intro starts at the right moment when the databases disagree.**
- **In anime, Skip Intro covers the whole song** when the video marks only part of it.

---

## 5. Design notes

- **A release is compared with every name TMDB has for the title**, not the English one
  alone. Over 72 titles and 5,893 rows, 43 were dropped and 40 of those were other shows.
- **When two databases agree on a start, only those are considered**; length decides
  between starts equally well backed. 7 of 105 episodes changed, each right by its frames.
- **A short opening (45-75s) is counted back 90s from its end** only for an anime, only
  when no two databases agree on it, and only where the file's own subtitle lines show
  nobody talking. One title line is allowed.

---

## 6. Configuration and user data

As 3.54 §6. A new cache folder, `title_names/`, holds each title's names for 30 days;
it can be deleted.

## 7. External interfaces

As 3.54 §7. TMDB is also asked for a title's alternative titles and translations.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.54 §9, plus:

- Direct links, and rows that carry no release name, are not checked for their show.
- Three of the 43 dropped rows were the right show: two of a fan re-edit of Naruto and
  one Polish release of My Hero Academia.
- An episode with no opening in its file or in any database has no Skip Intro
  (Mission: Yozakura Family S02E03).
- A short opening is left as marked when the file has no subtitle lines to read.
- The wrong-show message and the changed Skip Intro button were proven on the code and
  against the videos, not on a screenshot of the running app.
