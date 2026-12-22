# Atomic — Version Description Document

**Version 3.52** · 22 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.52 |
| Release date | 2026-12-22 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,690,069 bytes |
| Asset SHA-256 | `e0faa960af1a59be2315a4ebcbec87b704647f5c41b611002388f702e990318b` |
| App exe SHA-256 | `5db1000b41f107bec3a05a687424fd94998490a6e5a3100932113906e26a0039` (`Atomic\Atomic.exe` in `app.zip`, 8,967,149 bytes) |
| Bridge SHA-256 | `2c4402e3c14af93803e3550659446cdd9beda346bab1a37057b7b10a1fdb08e5` (11,180,699 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.51 — `docs/VDD-3.51.md` |

---

## 2. System overview

As 3.51. Smooth motion now handles a shot whose camera follows something (§4).

---

## 3. Inventory of materials released

As 3.51 §3. No module added.

**Changes since the last release** (`git log released/3.51..released/3.52`):

| Commit | Summary |
|---|---|
| 951981a | Atomic 3.51.1 — one solid thing a fast camera follows is carried along its own path; specks around drifting still places |
| (this release) | Atomic 3.52 — the version and its notes |

---

## 4. What this version provides

- **What a fast camera follows stays steady and whole** while the scene behind it
  glides. It used to shake and lose pieces.
- **No specks** where a still place's surroundings drift with the camera.

---

## 5. Design notes

- **Why not leave such a shot alone.** Showing the film's own frames for it was built
  first and refused on sight: the snow then steps 24px a frame.
- **One thing, one motion.** 8px cells whose own motion reproduces them where the
  camera's does not; at least 70% of them agreeing on one motion, over 0.2% of the
  picture, three frames in a row. Its look is remembered, so what passes in front is
  not taken for it. The background beside it comes from the frame it does not cover.
- **Only under a camera moving 1.2% of the picture's height a frame or more** (13px at
  1080p). Below that it took a man by a car and a hand with a mug for the thing, which
  is what the "Full" mode was removed for on 16 December 2026.
- Shader version 14: it compiles again once, in the hidden second copy, on first launch.

---

## 6. Configuration and user data

As 3.51 §6. `motion.json` is rewritten for the new shader.

## 7. External interfaces

As 3.51 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.51 §9, plus:

- A few rough pixels on the followed thing's edge while something passes in front of it.
- Marks right behind it that the film redraws every frame (a sled's track) are slightly
  ragged.
- Under a slower camera, a followed thing is carried with the picture as before.

---

## 10. Verification performed

Offline through ffmpeg's libplacebo with the shader itself on the owner's own files, and
on the frozen build's own warm run under D3D11. The owner watched the shot in the
3.51.1 build and approved it.

- **The shot** (Family Guy S09E07 17:17): largest step of the sled per refresh at 240Hz
  23.3px -> 1.4; frames held back and remade, error around it 15.5 -> 1.8 levels.
- **Earlier scenes**: A-Rank E01 5:20 and 10:06 and Silicon Valley S06E01 7:13 and S05E06
  7:17 pixel-identical to the shader without this layer. A-Rank E01 5:24, its ending and
  E07 6:15 were identical too, run just before the camera-speed rule was added.
- **16 other stretches of 599 frames**, eight files: the layer never came on.
- **GPU**: 0.80-0.81ms a refresh at 1080p (0.73 before); on the shot itself typically
  1.4ms, none of its frames delayed or dropped.

**Release build:** Defender found the bridge, the app exe and the asset clean, twice each. The app exe's archive was read back for 3.52 in both version places and its notes, and its own warm run compiled shader 14. The bridge at the tag is the one extracted from the asset, byte for byte.
