# Atomic — Version Description Document

**Version 3.57** · 30 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.57 |
| Release date | 2026-12-30 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,764,245 bytes |
| Asset SHA-256 | `9daee9c022c167b0eb3f5edc8ec29cc9b4d0cc27eecd3424f9f403a8cac8edfd` |
| App exe SHA-256 | `01614194b5ff1141ff64733bde8d8979df23fd77416aba4206901ae91fc232ea` (`Atomic\Atomic.exe` in `app.zip`, 9,042,116 bytes) |
| Bridge SHA-256 | `b8bc5931db8dbb784c9dd8ae8d3d020081fd74be3d1b4103144594e89fed78ca` (11,180,059 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.56 — `docs/VDD-3.56.md` |

---

## 2. System overview

As 3.56.

---

## 3. Inventory of materials released

As 3.56 §3, plus `helpers/subtitle_inbox`.

**Changes since the last release** (`git log released/3.56..released/3.57`):

| Commit | Summary |
|---|---|
| `1280b92` | Atomic 3.56.1 - Words stay whole in smooth motion, and skip buttons are held against the file |
| `0977748` | Atomic 3.56.2 - The player says when a subtitle site's daily limit is reached |
| `c97e41f` | Atomic 3.56.3 - Skip Intro and Next Episode come up as the song starts |
| `550c058` | Atomic 3.56.4 - A person before a slow pan is no longer held like a printed title |
| `44fea17` | Atomic 3.56.5 - An eased pan past a blurred thing in front is smoothed |
| `be90330` | Atomic 3.56.6 - A tilt past a layer that slides stays smooth, and panel corners fit at 125% |
| `18b9adb` | Atomic 3.56.7 - TheSubtitleDB is a source, and a subtitle is downloaded once |
| `0121cd2` | Atomic 3.56.8 - A refused SubDL row opens its page, and the download loads itself |
| `4641ce6` | Atomic 3.56.9 - SubDL's page opens by itself when an episode starts without Arabic |
| `75377ed` | Atomic 3.57 |

---

## 4. What this version provides

- **TheSubtitleDB** as a subtitle source, with no key, asked before SubDL.
- **SubDL's page when its daily downloads run out**: it opens in the browser, and the file
  downloaded there loads into the video.
- **A subtitle is downloaded once** and kept until the episode is watched.
- **Watched episodes leave no subtitles behind**: Atomic's copies are deleted, and the file
  taken in from Downloads goes to the Recycle Bin.
- **Skip Intro and Next Episode** come up as the song starts.
- **Motion smoothing** keeps names, titles and signs whole and stays on in more scenes.

---

## 5. Design notes

- **`subtitle_files/`** holds what a site sent, `subtitle_episodes.json` whose episode each
  file is, and `subtitle_downloads.json` the browser downloads taken in. At every close,
  anything belonging to an episode ticked in `history.json` is deleted.
- **Only a file Atomic loaded** is moved out of Downloads, with second copies of the same
  download, and only while it is unchanged. It goes to the Recycle Bin.
- **The file mpv is handed is deleted once mpv has it**; the text stays in memory for a
  reload.

---

## 6. Configuration and user data

As 3.56 §6, plus the folder and two files above.

## 7. External interfaces

As 3.56 §7, plus `api.thesubtitledb.org`. Its terms ask for a credit, which Settings
carries. SubDL's pages are opened in the browser and never read by the app.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.56 §9, plus:

- A watched episode opened again in a later sitting downloads its subtitle again.
- A season's zip stays until its last episode is watched.
- The motion smoothing fix for names over a moving picture was measured on recorded clips,
  not watched in the player.
- Of the clean-up at close, two watched and one unwatched episode were checked in the built
  app; hand-ticked episodes and the Recycle Bin at close were checked with made-up files.
