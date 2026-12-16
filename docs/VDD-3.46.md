# Atomic — Version Description Document

**Version 3.46** · 17 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.46 |
| Release date | 2026-12-17 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,587,408 bytes |
| Asset SHA-256 | `5bde31350187972c0709d834e9c3f2df77441a262bc8f564c62237ffe9f980a4` |
| App exe SHA-256 | `cd2fabe85c79a63a5f88d7bf89a789bb243f8bbed3323ebadbca404e80069b9d` (`Atomic\Atomic.exe` in `app.zip`, 8,864,062 bytes) |
| Bridge SHA-256 | `ed34bd6f1b15939aa93ad269c0254b2420acaa33f1c9328895ef3109b53bd7fe` (11,180,907 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.45 — `docs/VDD-3.45.md` |

---

## 2. System overview

As 3.45. Camera moves are drawn at the display's rate, leaving a chapter asks
whether to keep the reading music, and Home's Reading row is ordered by what
was read last (§4).

---

## 3. Inventory of materials released

As 3.45 §3, plus two modules: `helpers/motion` and `helpers/music_prompt`.

**Changes since the last release** (`git log released/3.45..released/3.46`):

| Commit | Summary |
|---|---|
| c305979 | Atomic 3.45.1 — smooth motion; suggestions under a title opened from the Schedule |
| 0d7a25b | Atomic 3.45.2 — smooth motion is on or off, and only follows the camera |
| a9c3bfe | Atomic 3.45.3 — its choices read On and Off |
| 2db0ea9 | Atomic 3.46 — the music question and its setting; Home's Reading order |

Each message carries its measurements.

---

## 4. What this version provides

- **Smooth motion.** Camera moves and rolling credits are drawn at the
  display's rate instead of 24 times a second. The picture moves whole or is
  the film's own frame; nothing in it is moved apart from the rest. On by
  default. Settings > Watching > Smooth motion.
- **The reading music asks before it closes.** Leaving a chapter while it plays
  brings up "Do you want to keep the music on?" with Yes, No and the seconds
  left. No, or no answer in time, closes it. Kept music carries on into the next
  chapter of any title.
- **Music auto close countdown duration**, Settings > Reading: 0 to 60 seconds
  in steps of 5, 10 by default. 0 closes the music at once without asking.
- **One music window.** Leaving a chapter and coming straight back no longer
  opens a second one.
- **Home's Reading row** starts with the title read last. Completed titles stay
  at the end.
- **Schedule.** A title opened from the Schedule shows its suggestions when the
  page is scrolled down.

---

## 5. Design notes

- `helpers/motion` is a GPU shader. One motion is fitted to the whole picture
  and used only where it accounts for it. A graphics chip that cannot keep up is
  left with the file's own frames.
- `reader.leave_music` is the one place both readers leave through. "Running"
  means the music's window exists, not that it is heard, so music paused by hand
  is still asked about.
- `music_prompt` is a tool window that takes no focus, because the page under it
  is a WebView2 and paints over ordinary widgets. One clock draws the line,
  counts the seconds and ends the wait.
- `reader._adopt_launch` hands a launch whose window has not appeared yet to the
  next reader instead of starting another.
- `server._home` sorts Watching and Reading each over its own kinds of History
  row, because a title can be both watched and read.
- `ATOMIC_MUSIC_STANDIN` names a program to open instead of the browser, for
  tests that must make no sound. It is never set in normal use.

---

## 6. Configuration and user data

As 3.45 §6, plus two keys in `settings.json`: `smooth_motion` (true or false, on
when absent) and `music_close_seconds` (0 to 60, 10 when absent).

## 7. External interfaces

Unchanged from 3.45 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.45 §9, except its first item (nothing is interpolated),
plus:

- Smooth motion follows the camera only. A person moving across a still
  background keeps the file's own rate.
- Music whose browser cannot be identified on the machine is neither asked about
  nor closed, as before.
- Music left before its window has appeared is cancelled without asking.

---

## 10. Verification performed

On copies of the owner's data, on the second monitor (1920x1080).

- **Smooth motion**: filmed off a 165 Hz screen, a pan 24 positions a second and
  20.9 px apart became 165 and 3.0 px. 0.3-0.7 ms a picture on an RTX 5070 Ti.
- **The music question**, on the frozen build with a silent stand-in for the
  browser: asked on Escape, mouse button 4 and the back button, not on the next
  chapter inside the reader. Yes kept the same window for 16 s and into another
  title; No closed it; the waits measured 10.1 s at 10 and 15.2 s at 15; 0 closed
  in 0.2 s with no question. Ten exits in a row asked ten times, one window
  throughout. Closing the app closed the kept music.
- **Two windows**: 3.45.3 left 2 on a quick exit and return, and 1 after
  closing. This version leaves 1 and none.
- **Home**: the order matches History on a copy of the owner's data, and the last
  title in the row moved to the front after a chapter of it was opened, with no
  page change.
- **Seen once and not reproduced**: the window did not answer for 2.5 s while a
  chapter with an 11,993 px tall page loaded. No code of the app's own was
  running at that moment, and 20 further exits did not repeat it.
- **Not exercised**: the owner's real music and browser with this version, the
  2560x1440 240 Hz panel, and hover on the question's buttons.

**Release build:** Defender found the bridge, the app exe and the asset clean,
twice each. The app exe's archive was read back for 3.46 in both version places
and in `whats_new`, and for the new names. The release exe was started once,
drew Home and showed its notes.
