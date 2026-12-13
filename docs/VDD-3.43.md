# Atomic — Version Description Document

**Version 3.43** · 13 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.43 |
| Release date | 2026-12-13 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,536,542 bytes |
| Asset SHA-256 | `a66570a8349fd29898cca008d0912597e6a7968fde45acde878c20104c753f2b` |
| App exe SHA-256 | `d3ac36262d83375b32b437b29ec0a3d6ad0a25c654d558c4efb052af5ee500a0` (`Atomic\Atomic.exe` in `app.zip`, 8,814,766 bytes) |
| Bridge SHA-256 | `f4e8b6f7d67b73564768a72bb2c4ff2ced82c3f49c045a850bf369b88bfe5231` (11,181,114 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.42 — `docs/VDD-3.42.md` |

---

## 2. System overview

As 3.42. Outside subtitles in the player are now measured against the
playing file, retimed when they belong to another cut, moved to the voices
when the file's own English is off, and the Arabic rows made for the file
are listed first and picked automatically (§4).

---

## 3. Inventory of materials released

As 3.42 §3, plus three modules: `helpers/remote_file.py` (ranged reads of
a remote link), `helpers/mp4_subs.py` (MP4 text-track timings) and
`helpers/speech_sync.py` (speech onsets, pure Python).

**Changes since the last release** (`git log released/3.42..released/3.43`):

| Commit | Summary |
|---|---|
| 38b9135 | Atomic 3.43 |

The message carries its measurements.

---

## 4. What this version provides

- **Rows made for the version playing.** After the subtitle search the
  Arabic rows are downloaded and judged against the file's own text track.
  Those timed for it are listed first, captioned "made for this video",
  the Arabic rows are numbered from 1 in list order, and the best one is
  loaded unless he picked a subtitle, turned subtitles off, has a track
  inside the file on, chose an AI translation or a file from his disk.
- **Retiming.** A subtitle for another cut (theatrical on an extended
  file) or a broadcast is retimed in parts; one that matches but runs
  early or late gets the delay. Works on debrid links and MP4 files.
- **The voice.** When the file's own English is itself off from speech,
  the subtitle is moved to the voices (once per file).
- **Motion.** A false video-sync verdict saved on 1 October (a stale
  audio timestamp read as a 1,327-second gap) is recognised and dropped,
  returning that machine to display-resample.

---

## 5. Design notes

`sub_sync.measure` scores line overlap plus start agreement (within
0.75 s) against a chance baseline at five far shifts; `segments` is a
monotone Viterbi over 12-line candidate windows. `sub_sync.fit` is the
cheap judge for a list (start-to-start peaks + agreement, 0.03 s a row).
`sub_sync.reference_lines` is cached for a link or a finished file.
`subtitles.fetch` keeps every fetched file for the session and remembers
a 429 per host until its Retry-After; the fit pass asks SubDL for at most
three rows and never after a refusal.

---

## 6. Configuration and user data

Unchanged from 3.42 §6. An automatically picked row is remembered like a
hand pick, so the next play of the episode opens on it.

## 7. External interfaces

As 3.40 §7. SubDL's download quota: a daily allowance answered with
`429`, `X-RateLimit-Remaining: 0` and `Retry-After` to the next midnight
UTC (measured 13 December 2026).

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.42 §9, plus:

- A theatrical-timed subtitle retimed onto the extended cut places 80-93%
  of lines within 0.5 s; the rest fall where the file's English has no
  lines (Orc speech) and at part boundaries. A row made for the cut is
  exact, which is why those are picked first.
- The voice check is skipped on a torrent still arriving, and not run on
  a file with no text track and no subtitle delay to judge.
- The old start-only matcher (`best_shift`) is unused and kept pending
  the owner's approval to remove it (CLAUDE.md rule 11).

---

## 10. Verification performed

On copies of his data (`copy_real_data.py`), on the test monitor, muted,
never his.

**Harnesses:** local file against ranged-link reads on four files
(identical references, 2-4 requests); Family Guy S13E07-E09 HDTV rows
retimed in 3 parts (99%), a row already in step kept at 0, wrong episodes,
a shuffled copy, a trailer and another film refused; the Hobbit's 58 rows
against the EXTENDED file (14 extended-timed synced, theatrical rows
retimed); `fit` against `measure` on 28 rows (27 same, the trailer refused
by span); the fit pass and auto pick on the real methods (nothing loaded,
a theatrical row loaded, an extended row loaded, a hand pick, embedded
Arabic, an embedded English pick, no text track).

**Frozen build:** the Hobbit with a theatrical row remembered — retimed in
14 parts, then the fit pass (12 of 58 rows, 4.8 s, 4 made for the cut)
switched to the 88% row, synced at −0.36 s; with his real remembered
GECKOS row (82%) it stayed. The Subtitles panel photographed with Arabic
1-4 "made for this video" on top and the loaded row highlighted under its
new number.

**Release build:** Defender clean on the bridge and the app exe (twice
each) and on the asset; the app exe's archive read back for 3.43 in both
version places and in `whats_new`, and for `_renumber_arabic`,
`_auto_fit_pick`, `_fit_order`, `speech_sync`, `mp4_subs` and
`remote_file`.
