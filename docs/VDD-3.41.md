# Atomic — Version Description Document

**Version 3.41** · 12 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.41 |
| Release date | 2026-12-12 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,488,058 bytes |
| Asset SHA-256 | `7feae06605540c8d5bedabe88926fb0c52736f73c799e5a761123186afb0490c` |
| App exe SHA-256 | `a8914b26fa7da3ba90b80745b89ee868c37bd359b6a24c80dc138b45d149cdd1` (`Atomic\Atomic.exe` in `app.zip`, 8,765,517 bytes) |
| Bridge SHA-256 | `ac933b11adf40ca5859fb6acb503685d3ece55d6b7803f82527bf9f8a8b35657` (11,180,349 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.40 — `docs/VDD-3.40.md` |

---

## 2. System overview

As 3.40. Saved collections gain a status of their own and a right-click
menu, and Home's collections are the saved ones (§4).

---

## 3. Inventory of materials released

As 3.40 §3. No module added or removed.

**Changes since the last release** (`git log released/3.40..released/3.41`):

| Commit | Summary |
|---|---|
| c6a2532 | Atomic 3.41 |

The message carries its measurements.

---

## 4. What this version provides

**A saved collection has a right-click menu** — Watching, Plan to Watch,
On Hold, Dropped, Completed, and a red **Remove** that can be undone from
its message, back at the place it held.

**Select mode's Change Status works on the Collections tab.** A status set
by hand is kept, and moves by itself only as a title's does: Plan to Watch
becomes Watching once a film is watched; Watching or Plan to Watch becomes
Completed past the last film. On Hold, Dropped and a hand-set Completed
stay.

**Home shows only saved collections.** Watching a film no longer puts its
collection on Home's Continue Collections row or the banner by itself.

**A collection's next film is after the furthest one watched.** A film
skipped on the way stays skipped; with nothing watched it is film 1. The
banner, the Home card, Saved and the collection page all follow it.

---

## 5. Design notes

**Status is stored beside the list:** `collections.json` › `status`, id →
status, written by `film_collections.set_status`, removed with the
collection by `unsave` and put back by `resave`. `saved_status(st, cid)`
reads it over what the films say.

**Next:** `state()` takes the first unwatched released film whose index is
above the furthest watched one; none means the end, which reads Completed
whatever was skipped.

**Home:** `continuing()` walks `saved()` only; `current_films()` (the
banner) is built on it.

---

## 6. Configuration and user data

As 3.40, and `collections.json` carries a `status` map for saved
collections given a status by hand. Older files without it read as before.

## 7. External interfaces

Unchanged from 3.40 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.40 §9, and:

- **Watching only a collection's last film** reads Completed and leaves
  Home, since "next" never goes back past the furthest film watched.
- **An unsaved collection with a film in progress** is no longer on Home's
  banner; the film is, if the film itself is saved.
- **Remove in a right-click menu** is a button inside the menu, which the
  arrow keys skip (titles' menus are the same); it is pressed with the
  pointer.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), on the test monitor,
never his.

**Harnesses:** `continuing()` and `current_films()` on his data before and
after (The Hobbit gone from both while unsaved); `set_status` through
`/api/saved_status?sub=collections` for On Hold, Plan to Watch and a Plan to
Watch with a film watched (reads Watching), and a status from the wrong
side refused; `unsave`/`resave` keeping place, date and status; `state()`
on four films for nothing watched, film 2 only, films 2–4 and film 4 only.

**Frozen build:** Home with Continue Collections showing only Middle-earth;
Saved › Collections with its groups; the right-click menu on The Hobbit
(statuses, separator, red Remove) and On Hold chosen, the row regrouped
with "Moved to On Hold"; Select mode showing Change Status on Collections;
the banner on *The Hobbit: The Desolation of Smaug* and the Middle-earth
card reading "Film 3 next". Not driven: the Change Status dropdown's
native list and the menu's Remove (both by harness instead).

**Release build:** Defender clean on the bridge and the app exe (twice
each) and on the asset; the app exe's archive read back for 3.41 in both
version places and in `whats_new`, and for `set_status`, `unsave`,
`_collection_menu` and `state()`'s `furthest`.
