# Atomic — Version Description Document

**Version 3.50** · 21 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.50 |
| Release date | 2026-12-21 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,678,414 bytes |
| Asset SHA-256 | `39c04bd60071442d94ac2738d5c8ad390ac43f16019c2e5bb3c4e93f4baf4f0d` |
| App exe SHA-256 | `5a96be4e46dbb24b62d3a9fbd28286476f636be134021ee5f1c36b3687343015` (`Atomic\Atomic.exe` in `app.zip`, 8,956,010 bytes) |
| Bridge SHA-256 | `2ba765f553eee1ffd46676edf2cd7c3bfefef65a28011c66739258a00da3d711` (11,180,271 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.49 — `docs/VDD-3.49.md` |

---

## 2. System overview

As 3.49. Smooth motion carries more of what it was built for (§4).

---

## 3. Inventory of materials released

As 3.49 §3. No module added.

**Changes since the last release** (`git log released/3.49..released/3.50`):

| Commit | Summary |
|---|---|
| 4000f1b | Atomic 3.50 — smooth motion judged by whether the camera's motion reproduces the next frame, the version and its notes |

The message carries its measurements.

---

## 4. What this version provides

- **Fast camera moves glide.** A pan or tilt is carried at the screen's rate when moving
  the earlier frame by the camera's motion reproduces the later one. The fastest moves,
  which judder most, were the ones it used to give up on.
- **Shots with depth glide through.** Layers moving at slightly different speeds (sky,
  town, trees) no longer make it let go partway through a shot.

---

## 5. Design notes

- The shader's earlier test counted block vectors that agree with the camera; they get
  noisier as the camera gets faster. I Parry Everything S01E03 12:10-12:13 is one rigid
  tilt of 30px a frame, the camera found to 0.3px, and the vote read 0.62-0.78 against
  0.85: 2.2s of 30px steps.
- The new test lays the earlier frame, moved by the camera, on the later one. Each place
  may land within 0.5px plus 2% of the motion; where 95% of the detail matches and
  standing still would have matched almost none of it better, the picture is carried.
- The carry is the larger of the two tests, so nothing the old one carried is lost.
- Shader version 9: it compiles again once, in the hidden second copy, on first launch.

---

## 6. Configuration and user data

As 3.49 §6. Nothing new is stored; `motion.json` is rewritten for the new shader.

## 7. External interfaces

As 3.49 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.49 §9, plus:

- A person moving against the camera still keeps the film's own 24 steps, by design.
- Measured on a 165Hz screen and offline at 240 pictures a second, not on a 240Hz panel
  live.

---

## 10. Verification performed

Offline through ffmpeg's libplacebo with the shader itself, and on the frozen build on
the second monitor (1920x1080, 165Hz) against copies of the owner's data.

- **12:10 tilt**: 52 jumps of 30px -> none over 4.1px at 240Hz; on screen 165 pictures a
  second, median step 3.6px.
- **12:51-12:54 town tilt**: two let-gos with steps of up to 4.9px -> largest step 1.0px;
  on screen at most 1.25px through both.
- **Remade frames** (every other frame held back): better where the new shader differs,
  e.g. episode 3 40.5 -> 47.7dB; two Silicon Valley frames of a slow drift slightly softer.
- **A person over a 20px pan**, held still or walking against it: refused down to 5% of
  the picture; walking with it, carried.
- **Not exercised**: a live 240Hz panel; a website playing the same scene.

**Release build:** Defender found the bridge, the app exe and the asset clean, twice each. The app exe's archive was read back for 3.50 in both version places, the notes, and shader version 9 with the new test. The bridge at the tag is the one extracted from the asset, byte for byte.
