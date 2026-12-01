# Atomic — Version Description Document

**Version 3.31** · 1 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.31 |
| Release date | 2026-12-01 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 135,870,863 bytes |
| Asset SHA-256 | `8a036ff0a0339141dc1228eb96b85575aa6d6e2669a6e32c03a9e56c9682a697` |
| App exe SHA-256 | `0e5e4f024053f2b6de808ede7fa00f1d7be104b06f86ebfbe6be356c7bd79e39` (`app\Atomic.exe`, 8,509,268 bytes) |
| Bridge SHA-256 | `f1f63e23dea6665792890a8537347b0efb9321e3f690c11098aadd16ab856d70` (11,204,558 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.30 — `docs/VDD-3.30.md` |

---

## 2. System overview

Unchanged from 3.30.

---

## 3. Inventory of materials released

As 3.30 §3. No module added or removed.

**Changes since the last release** (`git log released/3.30..released/3.31`):

| Commit | Summary |
|---|---|
| f6c7ccd | Atomic 3.31 |

The release is one commit on `development`; its message carries the
measurements below.

---

## 4. What this version provides

**Icons stay sharp on hover, both ways.** App, game and website icons on
Home, in the reader's launcher and in the video player's launcher
blurred while hovered and on the way back. Every frame is now one of two
pictures drawn 1:1, at any display scale.

**Home's apps and websites slide on hover**, as the reader's always did,
and a pointer resting near a tile's left edge no longer makes the icon
flicker back to its rest size.

**The reader's Apps, Websites and Games tabs keep their icons.** Each tab
is built once per reader page and shown again as it was, instead of
being rebuilt with fresh pictures on every click and every opening.

---

## 5. Design notes

**Two pictures, never one scaled.** The hover drew the 28px icon at 110%:
35 device pixels at 125% stretched to 38.5. Each tile now carries a
second picture cut at the hovered size in whole device pixels
(`app.js tileIconPx`: rest `round(28 * dpr)`, hovered rest plus
`2 * round(rest * 0.05)`), asked from the image route with `exact=1`, and
the hover shows one or the other in the same frame (`.tart.grown`). The
hovered picture rests at opacity 0.001, not 0, so Blink paints and
rasters it before it is needed. Without a hover picture (a cover with its
own query, or a failed fetch) the rest one still grows by `transform`.
The player's `_LaunchTile` does the same with `_tile_icon_px` and swaps
at the curve's middle.

**The slide is whole device pixels on a staircase of the same curve.**
`--tile-shift` is `round(6 * dpr) / dpr`, and `tileEase` writes a CSS
`linear()` with a jump wherever `--ease-out` crosses the middle of a
device pixel. The slide is the `translate` property: the rows' entrance
(`.rvrow.in .tile`) sets `transform: none` at higher specificity, which
is why Home's slide had never run. A translated box is hit-tested where
it is drawn, so `.tile:hover::after` covers the ground it vacates.

**The launcher keeps its tiles.** `launcherData` (the last
`/api/launchers` answer) and `launcherTiles` (per tab: the rows' JSON and
the nodes) live for the page; `launcherFetch` is asked once as the
reader's bar is built, and a fresh answer replaces a tab's nodes only
when its rows changed.

---

## 6. Configuration and user data

Unchanged from 3.30.

## 7. External interfaces

Unchanged from 3.30. The image route is asked for one more size per icon
(`?w=<hovered>&exact=1`).

## 8. Installation and removal

Unchanged from 3.30 §8.

---

## 9. Known limitations

Carried forward from 3.30 §9, and:

- **The reader launcher's reload was not reproduced off his screen.** In
  headless Edge over the real server and a copy of his data, the old
  code also drew every icon in its first frame after a tab click. What
  changed is what was rebuilt; the visible effect is his to confirm.
- **A tile with no hover picture** still grows by scaling its rest
  picture; that path was not measured.

---

## 10. Verification performed

**Icon sharpness**, gradient energy against one LANCZOS resample to the
drawn size (1.00 = as sharp as a picture cut for it), every frame of
hover in and out recorded with transitions slowed 20x: before, 0.60 when
settled hovered and 0.58 for the first 80ms of leaving; after, every
frame one of the two pictures 1:1 (0.985-1.00) at 100, 125, 150 and
200%, in headless Edge with the real CSS and JS (GPU raster on and off)
and in offscreen Qt for the player.

**Hover held at the edge:** real mouse events resting 2px and 5px inside
a tile's left edge flipped `:hover` every 30ms with the slide on; held
steady after, at all four scales.

**Launcher:** over the real server and a copy of his data
(`copy_real_data.py`), new pictures per tab click or reopening went from
6 (Apps), 6 (Websites), 2 (Games) every time to 0 after each tab's first
showing; a kept tile still sends its open and closes the menu.

**Release build:** Defender clean on the app exe, the bridge and the
asset; the archive read back for 3.31 in both version places and the new
code present.

**Not exercised:** the running window (rules 10 and 14) — his own window
covered the test monitor throughout, and a hover needs his pointer. The
owner confirmed the hover and the launcher on the development builds.
