# Atomic — Version Description Document

**Version 3.30** · 30 November 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.30 |
| Release date | 2026-11-30 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 135,862,717 bytes |
| Asset SHA-256 | `3989c072337af873c5d9d1d8c61707d579a49d507c3bc118a77a556c7169da94` |
| App exe SHA-256 | `f2e06fb9931460ef98c87e4e0ded2ec2e01241bf430b06f2f546aaf6d65dd532` (`app\Atomic.exe`, 8,508,010 bytes) |
| Bridge SHA-256 | `2899857ac1855bfdae61cf3ebfb7c1ccefb73346fbe2b5294e10bf94b74d7909` (11,203,919 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.29 — `docs/VDD-3.29.md` |

---

## 2. System overview

Unchanged from 3.29.

---

## 3. Inventory of materials released

As 3.29 §3. No module added or removed.

**Changes since the last release** (`git log released/3.29..released/3.30`):

| Commit | Summary |
|---|---|
| 85db761 | Atomic 3.30 |

The release is one commit on `development`; its message carries the
measurements below.

---

## 4. What this version provides

**The reading music closes when a chapter is left.** Leaving with the
back button or mouse button 4 left the music playing in the browser.

**TeamX is removed.** olympustaff.com put a Cloudflare challenge in front
of every page (403 to the app; the challenge page in a real browser). The
owner's decision was to remove it rather than have the app get around the
challenge: it leaves every install's site list, its rows leave the reading
catalogue, and titles saved from it read their chapters off the other
sites.

**A borrowed chapter list is borrowed briefly.** When a title's own site
answers nothing, the list read off another site is kept 10 minutes, not
the full 6 hours, so the title returns to its own site soon after it
answers.

**Azora works end to end.** Search answers (it never had); covers are the
real art on every surface, including titles already saved with the
site's "no cover" picture; a series lists every chapter with its date;
chapters the site sells carry a LOCKED badge and a "Locked" label, and
open to the reader's "locked" message.

---

## 5. Design notes

**The default browser moved.** On Windows build 26300
`UrlAssociations\http\UserChoice` exists and is empty, and the choice is
in `UserChoiceLatest\ProgId` ("YandexHTML" here). `reader.
_default_browser_path` answered "", `_hush_browser_window` returned before
installing its sweep, no window handle was recorded, and every leave
logged `music: closed now (window not seen yet)`. The new key is read
first; Yandex's `browser.exe` is in `_NEW_WINDOW_SWITCH`, so the music
gets a window of its own instead of a tab of his.

**Retired hosts.** `manga_sites.RETIRED_HOSTS` (`olympustaff.com`) is read
by `list_sites` (dropped from the saved list), `reading_index._usable` and
`discover._serving_sites_only` (rows filtered), and `chapter_source.
list_chapters` / `_cached` / `stale_chapters` (a title filed under it
skips it; a list read off it is not current). Undoing it is removing the
host and re-adding the site in Settings.

**Borrowed lists** are stored with `fallback: True` and `FALLBACK_TTL_S`
(10 min). Before, a MangaDar list stood in for TeamX's under the
title's own key for six hours.

**Azora's shape.** Its pages are server-rendered with their data inline:
search is `series?searchTerm=` (the page's own schema.org SearchAction),
and a query it cannot match returns the whole catalogue
(`initialTotalCount:2524` against 1-5 for a hit), so more than 200 is
read as no answer. A card's `<img>` carries `data-fallback-src="…/
nocover.jpg"` before the real `src`, and `\bsrc=` matched inside the
fallback attribute's name; the pattern now wants whitespace before the
attribute. A series page prints 26 chapter links and every chapter as a
record (`slug:"chapter-54",number:54,…,createdAt:…,isLocked:!0`), so the
list is built from the records, and each chapter page carries its own
record, which decides whether it opens. A series' cover is the page's
first `featuredImage`; its `og:image` is a 1200x630 share banner.

**Stand-in covers heal from Home.** A saved title whose `cover_url` is
named like a placeholder (`server._PLACEHOLDER_NAME_RE`) is looked up
again behind the Home draw, once per session, and a real answer replaces
the record and its cached file.

---

## 6. Configuration and user data

`manga_sites.json` loses any olympustaff.com row on first load.
`tracker.json`: entries whose cover is a placeholder get a new `cover_url`
and an empty `cover_path`. `reader_cache.json`: rows may carry
`fallback: true`, and chapter rows may carry `locked: true`. Otherwise
unchanged from 3.29.

## 7. External interfaces

olympustaff.com is no longer contacted. Azora's `series?searchTerm=` page
is new. Otherwise unchanged from 3.29.

## 8. Installation and removal

Unchanged from 3.29 §8.

---

## 9. Known limitations

Carried forward from 3.29 §9, and:

- **Azora's "The Beginning After The End"** is a novel there, and its
  search row is labelled with the site's word for novel rather than its
  title.
- **Which other site a former TeamX title reads from** is the best title
  match, not the longest list: Swordmaster's Youngest Son came from SWAT
  (200 chapters) in one measured run while MangaDar lists 223.
- **The lock state is the page's at the time it is read**: a chapter list
  is kept up to 6 hours, so a LOCKED badge can outlive the lock; the
  chapter itself opens by its page's current record.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), against the live sites.

**Music:** the default browser resolves to Yandex's `browser.exe` with
`--new-window`. Not exercised live: it plays sound through his browser
(rule 14).

**TeamX removal:** his site list 7 -> 6 sites on disk, 0 of 2,172
catalogue rows from olympustaff, his five TeamX titles listed from other
sites with olympustaff asked 0 times.

**Fallback lists:** a borrowed list is current at once and not after 10
minutes; the title's own answer is then kept the full 6 hours.

**Azora:** search "swordmaster" 5 rows 0.6s, nonsense 0, an Arabic query
0 (not the catalogue); covers 18/18 placeholders -> 0 on a browse page,
with 3asq (21 rows) and Lava Scans (30) parsing identically; Swordmaster
26 -> 223 chapters, "My Husband and I Cannot Live in the Same World" 54
with 48-54 locked; locked 54 and 48 open to "locked" with no pages with
and without the list's flag, free 47 opens 13 pages even when a stale
flag says locked; 3asq Kingdom (396) and Lava Scans Serpent Ancestor
(110) chapter lists identical with and without the change; his three
saved Azora titles healed from the placeholder to the site's art.

**Release build:** Defender clean on the app exe, the bridge and the
asset; the archive read back for 3.30 in both version places and the
new code present.

**Not exercised:** the changes photographed in the running window (rule
10) — each was checked through the app's own functions, the owner
confirmed the covers and the locked chapters on his screen against the
development builds.
