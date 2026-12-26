# Atomic — Version Description Document

**Version 3.56** · 26 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.56 |
| Release date | 2026-12-26 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,718,610 bytes |
| Asset SHA-256 | `c86dcdd09202eb85437356829ad001bd1d7e27aad914ba6fd6da726ee1dfb150` |
| App exe SHA-256 | `01edb7caeece548d642c5f23bf1d23064cd881331db0cdf4f6976d7f09fab35f` (`Atomic\Atomic.exe` in `app.zip`, 8,996,537 bytes) |
| Bridge SHA-256 | `2b968c40f62f280af998dc72392a81acb4987d12a106dbccf833095daae212c1` (11,180,596 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.55 — `docs/VDD-3.55.md` |

---

## 2. System overview

As 3.55.

---

## 3. Inventory of materials released

As 3.55 §3. No module added or removed.

**Changes since the last release** (`git log released/3.55..released/3.56`):

| Commit | Summary |
|---|---|
| (this release) | Atomic 3.56 — motion smoothing can be turned on and off inside the player |

---

## 4. What this version provides

- **A Motion Smoothing button in the player**, beside the speed: ON or OFF, applied at
  once and kept for every title. On by default.
- **Turning it on while paused keeps the picture on screen.**

---

## 5. Design notes

- **The setting is `in_between_pictures`.** Settings files can still hold
  `motion_smoothing` and `smooth_motion` from removed features; neither is read.
- **The shader keeps its first frame as both of its pair.** It shows the earlier one, and
  with nothing there the picture was black until the next film frame, which never comes
  while paused.
- **`am_run` changes each time it is switched on**, so pictures mpv kept from an earlier
  use are not shown.

---

## 6. Configuration and user data

As 3.55 §6, plus `in_between_pictures` in `settings.json`.

## 7. External interfaces

As 3.55 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.55 §9, plus:

- The shader changed, so smoothing is compiled again after the first launch (about 10
  seconds). A video opened before that starts without it.
- The button was photographed on a 1920x1080 screen at 100% scale only.
- During one test run the app took the foreground as the player opened. The cause is not
  known, and it did not happen when the same steps were repeated.
