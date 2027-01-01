# Atomic — Version Description Document

**Version 3.59** · 1 January 2027

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.59 |
| Release date | 2027-01-01 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,841,854 bytes |
| Asset SHA-256 | `a912d933ea1988bff5f0947c85e7ad0ff0031cb232b0a31e33cba8ca7fa974bd` |
| App exe SHA-256 | `8db1ac94b2d09a608d56357dd09d3a76cf2baf5f39d9fbaff68df7f63b930c0d` (`Atomic\Atomic.exe` in `app.zip`, 9,117,720 bytes) |
| Bridge SHA-256 | `3adca39c8d9a13b9f6637febf7082913a1f9e1ac1b78dfdc9572c150d4663a6f` (11,180,220 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.58 — `docs/VDD-3.58.md` |

---

## 2. System overview

As 3.58, with a Comics page and custom lists.

---

## 3. Inventory of materials released

As 3.58 §3, plus `helpers/comic_sources`, `helpers/comic_sites`, `helpers/custom_lists`,
`windows/comics` and `windows/save_menu`.

**Changes since the last release** (`git log released/3.58..released/3.59`):

| Commit | Summary |
|---|---|
| `a953347` | Atomic 3.58.1 - The player's episode list reaches its own bottom corner |
| `9973494` | Atomic 3.59 |

---

## 4. What this version provides

- **A Comics page**: 102 series read inside Atomic, from WEBTOON's official free chapters and
  the Internet Archive's out-of-copyright classics. Its Sites tab holds links, English and
  Arabic.
- **Custom lists**: any number, each mixing things to watch and read, under Saved › Custom.
  Every Save button asks which list, and a list can have a row on Home.
- **Deleting a list asks first**, and every delete, clear and remove question has the same
  outlined red button.
- **Alerts** have smooth corners and no frame of Windows' own.
- **The player's episode list** is whole down to its bottom corner after full screen.

---

## 5. Design notes

- **A comic is asked for at its own site only.** A name lookup at MangaDex, AniList or TMDB
  answers for the manga or film of that name.
- **Sites of scanned new issues are not used.** The Archive series are 30, picked by hand.
- **Windows 11 frames a popup itself**, over the corners painted for it
  (`theme.without_system_frame`).
- **A button's outline is rounded inward.** To the nearest pixel, 24 of 96 positions at 125%
  lost a side; 0 of 96 now at 100, 125, 133, 150 and 175%.

---

## 6. Configuration and user data

As 3.58 §6, plus `custom_lists.json` (the lists), `comics.json` (the Sites tab's links) and
`comics_cache.json` (the catalogue).

## 7. External interfaces

As 3.58 §7, plus webtoons.com and archive.org, neither needing a key.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.58 §9, plus:

- No official Arabic source of comics readable in the app was found.
- A classic issue can take 2-7 seconds on its first open.
- Not checked: a whole comic chapter through the Download button, a real drag in a custom
  list, and the alert on a 2K panel.
