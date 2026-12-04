# Atomic — Version Description Document

**Version 3.32** · 4 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.32 |
| Release date | 2026-12-04 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 135,871,962 bytes |
| Asset SHA-256 | `774875cc92ef56920dfd76223c5102b2c70fa93ea31566bfc831fe2a0b5f5d8a` |
| App exe SHA-256 | `5113eac85cbc9e33e2f0f8997434567c684330dc2fbf35bfd190ae327ff48b63` (`app\Atomic.exe`, 8,510,876 bytes) |
| Bridge SHA-256 | `b6f593487f318755b6316e65e6e49fe4ec32fcf24d5937c513518c975195fa59` (11,204,026 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.31 — `docs/VDD-3.31.md` |

---

## 2. System overview

Unchanged from 3.31.

---

## 3. Inventory of materials released

As 3.31 §3. No module added or removed.

**Changes since the last release** (`git log released/3.31..released/3.32`):

| Commit | Summary |
|---|---|
| 6d849d7 | Atomic 3.32 |

The release is one commit on `development`; its message carries the
measurements below.

---

## 4. What this version provides

**A fan re-edit is never offered as an episode.** Lost S02E02 was playing
"Chronologically Lost", the whole show re-cut into story order, which
Torrentio files under that episode. Rows naming themselves chronological,
a fan edit, a supercut or a recut are dropped from every episode's list,
and the file picker refuses a torrent whose own name says so.

**1080i TV captures are their own group, below 720p.** Torrentio's row
name calls them 1080p, so they sat among the BluRays and were reached by
the automatic pick and the walk.

**A source written off during a connection drop comes back once it
plays.** Data arriving clears its "dead" record, which used to hold it at
the back of every walk for 24 hours.

**The player's statistics name the drawn surface** beside the release's
own size when the two differ ("1916x1080 · shown on 1920x1080").

---

## 5. Design notes

**`indexers.is_recut`** is one pattern asked in two places:
`streams._drop_wrong_season` (an addon row's release name, so the row
never reaches the list, the pick or a race) and
`torrent_engine._pick_file_chosen` (the torrent's own `info.name()`, for
a row that reached the engine another way). Dropped, not demoted: a
demoted re-cut still won a race on rate, which is how it got on screen.
Only words naming the act of re-cutting, never "Complete" or
"Collection".

**"Day N" is masked like "Part N"** before any loose episode read
(`_PART_NUM_RE`), and `_names_episode` now asks `indexers.episode_match`
about the masked name: it answered "exact" for S02E02 on "005 - 1977 (Day
1 to Day 2)". Masking alone moved the re-cut's pick to "098 - Epilogue
(2)", which is why the refusal above is the fix and the mask is only the
right reading.

**1080i** is `_quality_rank` 1.5, read off the title before the name in
`_stream_from_addon`. **`prepare()`** calls `_remember_dead((),
winner_hash=info_hash)` once data has arrived, so a hand pick and a lane
that delivered but lost a race both clear their record.

**`_mpv_surface`** reads `osd-dimensions`; `_close_panel` stops
`panel.stats_timer` before `deleteLater` (rules/ui.md, a self-running Qt
object never calls a lambda).

---

## 6. Configuration and user data

Unchanged from 3.31. `stream_dead.json` loses a record as soon as that
release delivers data.

## 7. External interfaces

Unchanged from 3.31.

## 8. Installation and removal

Unchanged from 3.31 §8.

---

## 9. Known limitations

Carried forward from 3.31 §9, and:

- **The 2-second dead verdict stands.** Thirty-odd Lost releases were
  written dead in the same second (05:11:07) during a drop; they are
  reordered, not hidden, and expire after 24 hours unless one delivers.
- **The re-cut pattern is words.** A re-edit that names itself none of
  them is still judged by its file names only.
- **No picture comparison of sources.** Frames pulled at 10:00 from the
  two Silence releases landed on a near-black frame; the REMUX and the
  2160p upscale did not deliver inside 180s.

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`).

**His Stremio**, read off his account: Torrentio on default settings
answers 112 rows for `tt0411008:2:2`; Atomic's ranking over the same rows
leads its 1080p group with the same 166-seeder release.

**Re-cut filter:** over Torrentio's S01E01 answers for 679 titles of his
library, 50,683 rows, 9 dropped — Fist of the North Star Recut, a Horimiya
supercut, Gotham and Mandalorian fan edits, a Dragon Ball Super recut — no
genuine episode. **Picker:** old against new over every cached pack (10
packs × 24 asks), differing only on the re-cut; every real S02E02 release
still picks its own S02E02 file.

**Frozen build:** Lost S2E2's 1080p group photographed reading 166 → 73 →
53 → 33 seeders, the 45-seeder re-cut row gone. **Release build:**
Defender clean on the app exe, the bridge and the asset; the archive read
back for 3.32 in both version places and the new code present.

**Not exercised:** playback of the fixed list on his screen.
