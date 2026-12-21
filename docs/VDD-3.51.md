# Atomic — Version Description Document

**Version 3.51** · 21 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.51 |
| Release date | 2026-12-21 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,684,729 bytes |
| Asset SHA-256 | `1459dead56f3c117c25dab9f586c05aab2fa28279fa18b62b3e87fbed25bdef0` |
| App exe SHA-256 | `bbe277e5101858c99098ad1a8341e6fac749ed78e8daf344bfffd6a5c3642d05` (`Atomic\Atomic.exe` in `app.zip`, 8,962,641 bytes) |
| Bridge SHA-256 | `28b6d3d04044df32635b34ef90cdba703e7f7d8f1d637d499edc761e77a2775b` (11,180,190 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.50 — `docs/VDD-3.50.md` |

---

## 2. System overview

As 3.50. Smooth motion is always on and handles more of what a camera does over
text, depth and repeating patterns (§4); the player's top bar and its 2x hold are
fixed.

---

## 3. Inventory of materials released

As 3.50 §3. No module added; the Smooth motion row left Settings.

**Changes since the last release** (`git log released/3.50..released/3.51`):

| Commit | Summary |
|---|---|
| f6e4784 | Atomic 3.50.1 — smoothing always on; a still layer for titles and credits; dips and parallax carried; the shader file named by its text; the player's title |
| 21143a2 | Atomic 3.50.2 — the unused Motion blur mode removed |
| e3f4b20 | Atomic 3.50.3 — a pan out of a dissolve carried from its first steady frames |
| 9164b19 | Atomic 3.50.4 — the still layer judged against this frame's camera (broken roof tiles) |
| f944d7e | Atomic 3.50.5 — a 2x hold without the freeze: 20ms audio buffer, filter kept above 1x |
| d6b085b | Atomic 3.51 — the version and its notes |

Every message carries its measurements.

---

## 4. What this version provides

- **Still text over a moving camera stays still.** Titles and credits keep their place
  and sharpness while the scene behind them glides, and the scene no longer drops back
  to the film's steps when text comes in.
- **Shots with depth glide whole.** Layers within a quarter of the camera's motion of
  it are carried with it.
- **Repeating patterns hold together.** Roof tiles and a ship's rigging no longer break
  up under a moving camera.
- **A pan out of a cross-fade glides from its start.**
- **Smooth motion is always on**, and its Settings row is gone.
- **The 2x hold** (Space or the left button) no longer freezes the picture at the press.
- **The player's top bar** shows the full title and always the season and episode.

---

## 5. Design notes

- **The still layer.** Found once a frame after the camera: a 3x3 with an edge whose
  pattern is the same in both frames where it stands, beats the camera's match by
  0.15 of correlation, changes along the camera's way, beats this place's own search
  vector when that differs from the camera (unless the match is exact), and was still
  in the pair before. Mixed in place; the background beside it taken from the frame it
  does not cover; left out of the camera's decision while under 40% of the detail.
- **Decisions.** Up to three refused frames carried through while the camera keeps its
  track; a frame fully accounted for, with the camera on its track, counts as four of
  the twelve a let-go waits for and starts the carry whole.
- **The shader file is named by a fingerprint of its text** (`motion._digest`): a
  change made without a VERSION bump reached the build and not the player once.
- **2x.** mpv's queued audio played out at the old speed and held the picture
  (200ms at the default 200ms buffer); `audio_buffer` is 0.02. The fps filter keeps the
  1x rate above 1x, so a hold rebuilds nothing; the GPU watch ignores the pictures mpv
  skips there.
- Shader version 11: it compiles again once, in the hidden second copy, on first launch.

---

## 6. Configuration and user data

As 3.50 §6. `smooth_motion` in `settings.json` is no longer read. `motion.json` is
rewritten for the new shader.

## 7. External interfaces

As 3.50 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.50 §9, plus:

- Names fading in over a character who moves smear a few glyphs at the middle of a
  frame for the 0.3s they are faint.
- A 2x press still holds about one film frame (45-58ms), the audio device's own
  latency; a 10ms buffer measured no better.
- A speed below 1x, set from the speed panel, still rebuilds the filter.

---

## 10. Verification performed

Offline through ffmpeg's libplacebo with the shader itself on the owner's own files,
on the frozen build's own warm run under D3D11, and in a window on the second monitor
(1920x1080, 165Hz) for the 2x hold.

- **Still text** (I Left My A-Rank Party E01 5:20): 18.7% of the title's pixels over 25
  levels off -> 0.1%; fade-in 30% -> 5% outside the film's two frames; ED names over the
  chest 2.6% -> 0.0%.
- **Remade frames** (every other frame held back): harbour 25.4 -> 35.2dB, title 29.7 ->
  32.3, sword pan 36.3 -> 38.8, credits 40.3 -> 43.1, E02 title 37.8 -> 42.5 (each
  against 3.50); ep 5 dissolve 40.5 -> 44.2 (against 3.50.2), roof 39.3 -> 39.35
  (against 3.50.3); Silicon Valley S06E01 35.2 -> 35.4.
- **Repeating patterns**: rigging ~9,000 wrongly still pixels a frame -> ~200; roof
  29,543 -> 8.
- **Refusals kept**: a figure walking against a pan and one walking over a still
  background, never carried.
- **2x hold**: press 242-400ms frozen -> 45-58ms, release 9ms; 2x itself unchanged.
- **GPU**: 0.55-0.62ms a refresh at 1080p (3.50: 0.37-0.48).
- **Not exercised**: a live 240Hz panel for the motion work, and the sound at a 20ms
  audio buffer.

**Release build:** Defender found the bridge, the app exe and the asset clean, twice each. The app exe's archive was read back for 3.51 in both version places and its notes. The bridge at the tag is the one extracted from the asset, byte for byte.
