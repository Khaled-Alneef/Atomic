# Atomic — Version Description Document

**Version 3.44** · 14 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.44 |
| Release date | 2026-12-14 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,538,331 bytes |
| Asset SHA-256 | `bc21af71b55315f5d6b14457f55d298e94c32983852e50f9a58458d6abceb5ff` |
| App exe SHA-256 | `0f77d6c7a37a9becf650e5f59ce904b15c616f5389f144868b8640c60469033b` (`Atomic\Atomic.exe` in `app.zip`, 8,816,880 bytes) |
| Bridge SHA-256 | `3488a5617fcda181a3712098a97ebbb5191b10c40a23d8683501d14a778175b0` (11,180,096 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.43 — `docs/VDD-3.43.md` |

---

## 2. System overview

As 3.43. The outside-subtitle timing check measures spoken lines only, no
longer stalls the player while it runs, and a delay it sets stays with the
subtitle it was measured for (§4).

---

## 3. Inventory of materials released

As 3.43 §3. No modules added or removed.

**Changes since the last release** (`git log released/3.43..released/3.44`):

| Commit | Summary |
|---|---|
| 675e886 | Atomic 3.44 |

The message carries its measurements.

---

## 4. What this version provides

- **Signs and karaoke are left out of the timing check.** A file whose own
  English track is mostly typeset signs and song syllables (the Chihiro
  Blu-ray of Taisho Otome Fairy Tale: 234 dialogue lines in 5,351 cue
  points), and an Arabic file of the same shape, overlapped at any shift.
  The check applied -242 s and auto-picked that row over the right one.
  Bursts are now dropped by timing on both sides. On that episode the
  Crunchyroll row measures -1.11 s and Athbul-Khayal -7.11 s, which match
  the dialogue alone.
- **No freeze while it runs.** The check holds the interpreter for its
  whole run. It took 3.9 s on that file and now takes 0.19 s. The
  matching pass over the Arabic list went from 1.89 s to 0.01 s a row.
- **A measured delay belongs to its subtitle.** It is marked as the sync's
  on the episode record, measured again on the next open, and put back to
  0 when the next subtitle cannot be placed or one of the file's own
  tracks is picked. A delay he moved by hand still stands.

---

## 5. Design notes

`sub_sync._spoken`: a line is kept when at most one other line starts
within 1 s of it, and the thinned set is used only when it keeps under
60% of the lines. An ordinary dialogue track is therefore left exactly as
it was. A track left with fewer than 20 lines (signs only) is not used as
a reference. `save_sub_prefs(synced=True)` writes `sync_delay` beside
`delay`. `PlayerPage._keeps_own_delay` keeps a stored delay only when it
differs from that mark. For a record written before the mark, it keeps
the delay only when it is under `HAND_DELAY_MAX_S` (60 s).
`_drop_sync_delay` runs on a non-synced verdict and on a pick of a
non-external track.

---

## 6. Configuration and user data

As 3.43 §6, plus the `sync_delay` field in an episode's `sub_prefs` in
`player_state.json`. Older records are read as before.

## 7. External interfaces

Unchanged from 3.43 §7.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.43 §9, plus:

- A stored delay of 60 s or more from before this version is treated as
  the sync's and measured again, even if it was typed by hand.
- With a 0.19 s check the UI can still wait about 0.17 s beside it. That
  is within the one-second rule and is not eliminated.

---

## 10. Verification performed

On copies of his data (`copy_real_data.py`). The scratch files were
written, never his.

**Harnesses:**
- Reproduced his -242.00 s / 3.9 s on the Chihiro file with the same two
  Arabic rows, then -1.11 s / -7.11 s after the fix. Ground truth is the
  file's Dialogue-style lines: -1.1 s and -7.1 s.
- The EMBER Blu-ray, episodes 3, 7 and 9: old and new code compared on
  both rows. Crunchyroll was "other-cut" before and is -1.11 s every time
  now. Athbul-Khayal reads -7.1 s every time (E09 was -242 s before).
- Every cached video's text tracks: 30 of 37 untouched, the 7 thinned all
  Taisho Blu-ray typesets. Every Arabic file on disk: 32 of 32 untouched.
- UI work beside the measurement, in an offscreen Qt panel rebuild plus
  his player_state.json save: 0.01 s alone, 1.3-1.8 s beside the old
  check, 0.17 s beside the new one.
- The kept-delay and drop rules, run with the real unbound methods on a
  copy of his player_state.json:
  - His episode 9 record (-242, embedded English) restores and then
    drops to 0.
  - A sync followed by an "other-cut" drops to 0.
  - A delay he nudged survives an "other-cut" and is kept on reopen.
  - An outside track picked in the list keeps the delay, and a track of
    the file's own drops it.

**Frozen build:** both changed modules read back out of the archive with
the new names. The frozen `sub_sync` code, run on his file, gives -1.11 s
and -7.11 s. **Not exercised live:** playback of that episode in the
frozen player. The owner tests that.

**Release build:** Defender found the bridge, the app exe and the asset
clean, twice each. The app exe's archive was read back for 3.44 in both
version places and in `whats_new`, and for `_spoken`, `_drop_sync_delay`,
`HAND_DELAY_MAX_S` and `sync_delay`.
