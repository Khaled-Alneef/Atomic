# Atomic — Version Description Document

**Version 3.33** · 5 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.33 |
| Release date | 2026-12-05 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 135,872,814 bytes |
| Asset SHA-256 | `115aa7649f32c747215a3241199e5bfb3ce12caed5ad06013654c0740e0bc650` |
| App exe SHA-256 | `bde1f07f71e40df06f1a515b59dc795bd29e528fd8276d90c37b1a2f42de46dc` (`app\Atomic.exe`, 8,510,978 bytes) |
| Bridge SHA-256 | `7b701918d26a8e4111d0c51cc44bfd1e9e8d85263bafec0f9b6818c4f6059429` (11,204,876 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.32 — `docs/VDD-3.32.md` |

---

## 2. System overview

Unchanged from 3.32.

---

## 3. Inventory of materials released

As 3.32 §3. No module added or removed.

**Changes since the last release** (`git log released/3.32..released/3.33`):

| Commit | Summary |
|---|---|
| 0bdac72 | Atomic 3.33 |

The release is one commit on `development`; its message carries the
measurements below.

---

## 4. What this version provides

**Cards are the same share of the screen on every monitor.** On a smaller
or scaled display — a laptop at 125% or 150% — posters, their titles and
the gaps between them shrink so they take the same share of the screen as
on a 1080p monitor at 100%, and more fit on each row. Every page with
cards follows: Discover (rows and Top 10), Home, Movies, Series, Anime,
the reading pages, search, genre and cast pages, Games, Apps and
Websites. A 1080p monitor at 100%, 2K at 125% and 4K at 200% are
unchanged.

---

## 5. Design notes

**The cause was the display scale, not a change since 3.10.** Every card
size is a CSS pixel, and Windows' scale makes a CSS pixel bigger. 3.10
and 3.32 were run side by side at the same window and scale on a copy of
his data: Movies and Discover's Top 10 drew pixel-identical (0 of
1,168,000 and 0 of 464,000 pixels differing).

**`--card-k`** (app.js `cardScale`) is the screen's width in CSS px over
`CARD_SCREEN_REF_PX` (1920, his 27" at 100%), clamped to 0.5–1 and
re-read on every resize, so a window carried to another monitor follows.
The screen rather than the window: an unmaximised window keeps its cards'
size and fits fewer. app.css zooms `.card`, `.gc` and `.sc` by it, and
multiplies the grid's column minimum and every card gap by it. Zoom, not
transform: a zoomed card takes its zoomed size in layout, so columns, row
heights and the `contain-intrinsic-size` stand-ins all follow. Each page
logs `card scale` with k, the screen width and the device ratio.

---

## 6. Configuration and user data

Unchanged from 3.32.

## 7. External interfaces

Unchanged from 3.32.

## 8. Installation and removal

Unchanged from 3.32 §8.

---

## 9. Known limitations

Carried forward from 3.32 §9, and:

- **Measured at 125% only.** The test monitor is a 1080p panel fixed at
  125%; 150% is the same formula with k = 0.667, not photographed.
- **The hover lean was not exercised** on the smaller cards: it needs the
  real pointer.
- **Text inside a card shrinks with it**, by design (the same share of
  the screen as on the 27"); page headings, filters and banners do not.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), on the test monitor
(1920x1080 at 125%), never his.

**Before:** 3.10 (source, at its commit) and 3.32 (frozen) photographed on
Discover, Discover scrolled and Movies — identical card sizes, posters
200 device px (10.4% of the screen) against 160 (8.3%) on his 27".

**Source preview:** Movies posters 160 px, 6 → 7 columns in a 1920x960
window; Discover's Top 10 5 → 6 across; Home's rows and Games follow; log
`card scale, k=0.8, screen=1536, dpr=1.25`.

**Frozen build:** the same on Discover and Movies, a hovered card's box
drawn round the smaller card. **Release build:** Defender clean on the
app exe and the bridge; the archive read back for 3.33 in both version
places, and app.css/app.js inside `app.zip` carry the new rules.

**Not exercised:** his laptop itself, and 150%.
