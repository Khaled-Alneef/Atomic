# Atomic — Version Description Document

**Version 3.36** · 7 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.36 |
| Release date | 2026-12-07 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 136,830,438 bytes |
| Asset SHA-256 | `785b09f946e51858acb1b558507744600ffab87c575cddaf2c1ffc265703fd24` |
| App exe SHA-256 | `5c5bec526caa29f49e13718fb30fa9e625459fdad6808b1d3e9cd2bc2384b3ee` (`app\Atomic.exe`, 8,557,962 bytes) |
| Bridge SHA-256 | `9ec1fd0f4330abf1cae106471954f6f07b2e115b1983dd75a32c690753d779ca` (11,203,805 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.35 — `docs/VDD-3.35.md` |

---

## 2. System overview

Unchanged from 3.35.

---

## 3. Inventory of materials released

As 3.35 §3, and one module added: `helpers/data_transfer.py` - the
export/import categories, writing a chosen export, reading one back, and
planning a merge or a replace. `helpers/settings_dialog.py` loses
`_read_backup` and `_BackupError` to it.

**Changes since the last release** (`git log released/3.35..released/3.36`):

| Commit | Summary |
|---|---|
| 1b42ae1 | Atomic 3.36 |

The message carries its measurements.

---

## 4. What this version provides

**Export by category.** Settings > Data's Back Up Data and Restore Data
are now **Export Data** and **Import Data**. Export opens a page of tick
boxes grouped Watch (Anime, Series, Movies), Read (Manga, Manhwa, Manhua,
Novels), Library (Games, Apps, Websites), Activity (Watch & Read History,
Resume Positions) and App (Settings, Sites & Addons, Caches & Everything
Else), each with its count or size. Everything is ticked except the
caches; a kind with nothing saved is greyed.

**Import by category, merged or replaced.** Import shows what the file
holds, lets the kinds be unticked, and asks how: **Merge** (chosen by
default) adds what this PC does not have and changes nothing saved here;
**Replace** makes the ticked kinds exactly what the file holds and leaves
every other kind alone. Full backups made by earlier versions still
import.

---

## 5. Design notes

**Slices of a shared file.** `series.json` holds every watched kind and
`tracker.json` every read one, told apart by `type`. Exporting Anime
writes a `series.json` holding the anime alone; Movies takes every watched
type that is not Anime or Series and Manga every read type that is not
Manhwa, Manhua or Novel, so all of a file's categories together are the
whole file. A manifest (`atomic-export.manifest`, deliberately not
`.json`) names the categories; a zip without one is read as an old full
backup carrying every category its files hold.

**Why Import had to change with Export.** The old restore wrote each file
back whole, so an anime-only `series.json` would have deleted the
importing PC's series and films.

**What a merge treats as the same entry.** Any shared identity: the id,
history's `key`, the IMDb id, a game's exe path, or kind plus title/name
(case-insensitive) - the last because one show added on two PCs carries
two uuids. A matched entry keeps this PC's copy. An object file
(`settings.json`, `reading_place.json`) gains only keys this PC lacks.

**Export runs on a worker.** Measured on his data: the old backup zipped
**1,530 files, 73 MB** every time, on the UI thread. The default ticks
write 15 files, 86 KB, in 125 ms; with the caches, 2.9 s and 3.2 s over
two runs - behind a sticky "Exporting..." toast.

**A disabled Accent button looked enabled.** The drawn button's Accent
branch never read `isEnabled()`; Export... with nothing ticked was white
and dead (photographed). It wears the plain disabled outline now, wherever
a drawn Accent button is disabled.

---

## 6. Configuration and user data

As 3.35. No stored file changes shape. An import writes through
`storage.save` (each file keeps its `.bak`) and bumps `helpers.changes`.

## 7. External interfaces

Unchanged from 3.35.

## 8. Installation and removal

Unchanged from 3.35 §8.

---

## 9. Known limitations

Carried forward from 3.35 §9, and:

- **A version before 3.36 cannot read a partial export correctly**: it
  restores every `.json` member whole, so an anime-only file would
  replace that PC's whole `series.json`. Update the other PC first.
- **Merge keeps this PC's copy of an entry both PCs have**, so progress
  made only on the other PC does not come across for that title; Replace
  does.
- **Not exercised on the frozen build:** Windows' Save and Open pickers
  and the Import page behind them (they take the focus - CLAUDE.md
  rule 14); the Import page was photographed from the source tree with
  Settings' real stylesheet on the test monitor instead.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), on the test monitor,
never his.

**Harnesses:** a partial export (anime + websites) imported into a PC
with its own series, film, anime and website - Replace kept the series
and film and replaced only the anime and websites; Merge kept all of
that PC's entries, matched a title saved under another uuid (its
progress kept), and added only the missing ones; a second identical
merge changed nothing; a full round trip of all 1,530 files came back
equal; an old manifest-less backup, a truncated zip (refused) and a
`../` member (ignored). The real `_backup_data` / `_restore_data` driven
end to end with the pickers stubbed, the change counter bumped.

**Frozen build:** Settings > Data, the Export page with its defaults,
Select All on and off, and Export... dimming with nothing ticked,
photographed. **Release build:** Defender clean on the bridge, the app
exe and the asset; the archive read back for 3.36, the new names and the
removed ones.
