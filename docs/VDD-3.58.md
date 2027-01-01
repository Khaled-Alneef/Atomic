# Atomic — Version Description Document

**Version 3.58** · 1 January 2027

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.58 |
| Release date | 2027-01-01 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,421,245 bytes |
| Asset SHA-256 | `f9b1c0ae7ca514ba97422365f1a2429aea0df3524e6727b56c87f244e4e3ac17` |
| App exe SHA-256 | `066812da4fa07dc59f1dacc1c30ee720d072b39a0997f59ee6a797063ac4eee7` (`Atomic\Atomic.exe` in `app.zip`, 9,063,813 bytes) |
| Bridge SHA-256 | `ffee45ab269cd044050c0f8940fab8b83ec382394f70ef3d00e15371670aaa9f` (11,179,663 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.57 — `docs/VDD-3.57.md` |

---

## 2. System overview

As 3.57.

---

## 3. Inventory of materials released

As 3.57 §3, plus `helpers/song_match`.

**Changes since the last release** (`git log released/3.57..released/3.58`):

| Commit | Summary |
|---|---|
| `4f185f4` | Atomic 3.57.1 - The player's windows keep whole corners on the 2K panel |
| `48db7fd` | Atomic 3.57.2 - Skip Intro finds a season's songs by their sound, and black captions stay whole |
| `4cfc079` | Atomic 3.57.3 - Skip Intro follows the file that is playing, and a character before a fast pan stays whole |
| `5d0ab59` | Atomic 3.58 |

---

## 4. What this version provides

- **Skip times from another version of an episode are ignored**, such as a Director's Cut
  that reuses the episode numbers.
- **Skip Intro and Next Episode by sound**, where no source has a time, from another episode
  of the season.
- **Skip times follow the file**: changing the source asks again.
- **A season in two parts** no longer opens an episode of the wrong part.
- **Motion smoothing** keeps black captions whole, and steps at the film's own rate where a
  small thing drawn on twos stands before a fast pan.
- **The player's windows** keep whole corners at 133% and the other scales tried.

---

## 5. Design notes

- **A time measured on a file over 1.25 times longer or shorter is dropped**
  (`skiptimes._other_version`). Releases of one version differ by 10% at most over 14 shows;
  another version is about double. AniSkip states the length; for TheIntroDB and IntroDB it
  is read off credits filed past the end of the file.
- **The file's length is part of the lookup's cache key**, and `song_match` reads it off the
  Matroska header (`mkv_subs.runtime`).
- **Songs are compared one bit a sample at 500 Hz.** The same song reads 0.87-0.98, anything
  else 0.66 at most. A source's own time always wins.

---

## 6. Configuration and user data

As 3.57 §6, plus `song_prints.json`, the songs learnt from episodes already timed.

## 7. External interfaces

As 3.57 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.57 §9, plus:

- A wrong opening only one database files, measured on the same version, still shows in a
  file without named chapters (Re:Zero S01E09).
- TheIntroDB and IntroDB times from a shorter version than the file are not recognised.
- The first episode of a season nobody has timed has no skip button.
- The skip-time fix was run from the built app's code on the databases' answers, not watched
  on screen in the player.
