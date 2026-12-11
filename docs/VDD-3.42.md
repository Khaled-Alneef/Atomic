# Atomic — Version Description Document

**Version 3.42** · 12 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.42 |
| Release date | 2026-12-12 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,488,143 bytes |
| Asset SHA-256 | `8db6fb9a3fda0e5072e4d8d8058a55394d6c5ce17c705be162a538803c2c03be` |
| App exe SHA-256 | `3970ed46c3284bce35e4a18a4d52ee905f87daec0f233447d79f7aedbfbcc723` (`Atomic\Atomic.exe` in `app.zip`, 8,765,651 bytes) |
| Bridge SHA-256 | `bd86dce82e641e840d308f4306a74c4d7ec228f10a692dc7fe8d3588ecc1e636` (11,179,635 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.41 — `docs/VDD-3.41.md` |

---

## 2. System overview

As 3.41. One defect fixed on the Saved page (§4).

---

## 3. Inventory of materials released

As 3.41 §3. No module added or removed.

**Changes since the last release** (`git log released/3.41..released/3.42`):

| Commit | Summary |
|---|---|
| e8c211c | Atomic 3.42 |

The message carries its measurements.

---

## 4. What this version provides

**The Saved page's filter works again.** A status tick or a name typed in
the filter hides every other row, and a status group with nothing left in
it goes with its line. It had counted the right rows ("1 of 2") while
leaving every row on screen since Saved became a numbered list (3.38).

---

## 5. Design notes

`.srow` and `.sgroup` are flex boxes, and an author `display` overrides
the browser's `[hidden] { display: none }`; `app.css` now has
`.srow[hidden], .sgroup[hidden] { display: none; }`. `app.js`
`savedGroupMarks` marks the first and last showing row of each group
(`.sfirst`, `.slast`) and the first showing status line (`.sgtop`), since
`:first-child`, `+` and `:has(+ …)` read hidden neighbours too. It runs
from `applyFilter` and from `savedRenumber` during a drag.

---

## 6. Configuration and user data

Unchanged from 3.41 §6.

## 7. External interfaces

Unchanged from 3.40 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.41 §9.

---

## 10. Verification performed

On a copy of his data (`copy_real_data.py`), on the test monitor, never
his.

**Frozen build:** reproduced first on the 3.41 build (Series › Completed
reading "1 of 2" with both rows drawn). After: Series › Completed showing
Game of Thrones alone under the filter bar, the empty Watching group and
its line gone; "brook" leaving Brooklyn Nine-Nine alone (the rig's typed
characters do not reach the field's own text, so the box itself was not
photographed with them in it); Collections › Plan to Watch "2 of 4" with
the line between its two covers and none under the last; Clear All
Filters bringing every row back.

**Release build:** Defender clean on the bridge and the app exe (twice
each) and on the asset; `app.css` and `app.js` read out of `app.zip` for
the `[hidden]` rule and `savedGroupMarks`; the app exe's archive read back
for 3.42 in both version places and in `whats_new`.
