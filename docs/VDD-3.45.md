# Atomic — Version Description Document

**Version 3.45** · 15 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.45 |
| Release date | 2026-12-15 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,549,920 bytes |
| Asset SHA-256 | `7ad56fa184d00f7598a3475757bb6e7a83c491b7fef56640ef5836dc60b0aaf0` |
| App exe SHA-256 | `96cb51da68732c895ae8a84772c2412cdb4b3b656a927ec58652b304635388b7` (`Atomic\Atomic.exe` in `app.zip`, 8,827,069 bytes) |
| Bridge SHA-256 | `38ba858fd4847a136acfb66b79ce81c8ae162393a1fadf20cfed8bb8fd0775ee` (11,180,468 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.44 — `docs/VDD-3.44.md` |

---

## 2. System overview

As 3.44. Subtitle lines that scroll across the frame are drawn at the
display's rate, the display-synchronised playback mode is no longer given up
on a false reading, and the subtitle matching neither stalls the player nor
moves songs away from their place (§4).

---

## 3. Inventory of materials released

As 3.44 §3, plus two modules: `helpers/moving_text` and `helpers/ui_first`.

**Changes since the last release** (`git log released/3.44..released/3.45`):

| Commit | Summary |
|---|---|
| f8e3e28 | Atomic 3.45 |

The message carries its measurements.

---

## 4. What this version provides

- **Scrolling subtitle lines glide.** mpv draws subtitles into the video's
  frames, so an ASS `\move` across the frame stepped 24 times a second.
  While such a line is up, the frames are repeated to the display's rate.
  The pictures are the same and nothing is blended.
- **Display-synchronised playback is kept.** A skip in the first second
  could be read as a picture running away from its sound, and the machine
  was then kept in the less even audio-clocked mode for good. Verdicts
  written before this version are dropped once.
- **Subtitle matching does not freeze the player.** It does a quarter of the
  work on files with many tracks, and hands the interpreter over while it runs.
- **Songs stay in place.** A subtitle that translates songs the video's own
  tracks do not carry is moved as a whole. Subtitles for another film or
  episode are no longer accepted by cutting them into many pieces.
- **Player windows and messages.** A window closes together with its
  corners. A message changes its text, size and place in one step.
- **Keys.** P and N alone do nothing in the player. Ctrl+P and Ctrl+N change
  the episode.

---

## 5. Design notes

- `moving_text.scrolls` takes a line only if its path starts or ends off the
  frame and it has no drawing, clip, font or angle of its own. Fansub signs
  are timed to the video's frames and must step with them. Turning the filter
  on skips nothing; turning it off skips one video frame, at the line's end.
- `PlayerPage._picture_runs` measures the picture's rate against the clock
  over 0.15 s. No single reading (gap, display estimate or vsync ratio)
  condemns a machine without it. Verdicts carry `judged_by`.
- `sub_sync.single` scores every (track, peak) at three points and runs the
  fine search on the best 8. `sub_sync._drop_out_of_order` uses the longest
  chain of hits whose shown times run forward: a cut never reorders lines. A
  split may also pass on the share of the room above chance it fills (0.6;
  wrong pairs measured 0.38 or less, right ones 0.84 or more).
- `ui_first` lowers Python's thread switch interval to 0.2 ms only while a
  decorated function runs.
- `_hide_overlay` hides a window and its corner pieces in one
  `DeferWindowPos` batch.

---

## 6. Configuration and user data

As 3.44 §6. `video_sync.json` records gain `judged_by`; a record without it is
removed on first read.

## 7. External interfaces

Unchanged from 3.44 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.44 §9, except its last item (the wait beside the
check), plus:

- The video itself still has the frames its file holds (24 a second for most
  anime). Nothing is interpolated.
- The first two or three steps of a scrolling line, at the frame's edge, are
  still at the video's rate.
- After a subtitle is picked the window can still wait about 0.2 s.
- A subtitle carrying scenes the video lacks can occasionally have the lines
  around the cut placed less exactly than before.

---

## 10. Verification performed

On copies of the owner's data, on the second monitor (1920x1080, 165 Hz).

- **Scrolling text**, filmed off the screen at every refresh on the reported
  release and scene: 3.44 source 23 positions a second, 37 px apart; frozen
  build 156 a second, 5 px. Pause, seek, track change, 2x speed and a new file
  in the middle of a line each left the filter in the right state. Cost on
  that file: GPU 4% to 7%, CPU 17% to 22% of a core.
- **Sync probe**: 0 of 800 simulated good screens condemned; runaways of 2x to
  36x caught in 0.17-0.27 s. On a real core, seven good-screen cases with skips
  in the first second stayed in display-resample. A genuine runaway could not
  be reproduced on this machine.
- **Matching**: 408 file and subtitle pairs, same track and shift from the new
  search on all of them. With the order rule, 12 wrong pairs that were accepted
  as splits are refused, two become a single shift, and three real splits are
  unchanged. 720 cuts made from real dialogue: lines thrown far away in about
  215 before, none after.
- **Freeze**: six picks each, the window not answering for 1.25-1.35 s before
  and 0.18-0.22 s after (source tree).
- **Closing windows**, sampled every 4 ms: the box without its corners for
  12-149 ms before; 14 of 14 closes clean on the frozen build.
- **Keys**: plain N and P on the frozen build change nothing. Ctrl+N and
  Ctrl+P were checked on the key handler only.
- **Not exercised**: the owner's 2560x1440 240 Hz panel.

**Release build:** Defender found the bridge, the app exe and the asset clean,
twice each. The app exe's archive was read back for 3.45 in both version
places and in `whats_new`, and for the new names. The release exe was started
once and drew Home.
