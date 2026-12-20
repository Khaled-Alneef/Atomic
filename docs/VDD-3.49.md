# Atomic — Version Description Document

**Version 3.49** · 20 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.49 |
| Release date | 2026-12-20 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,676,595 bytes |
| Asset SHA-256 | `c7a20e3226ff460679ddb5f4262e77d799e89866cfdbe9afc982b70d223bb53d` |
| App exe SHA-256 | `e0a6066adc4627a29fb00bfe03859115847b1795ffe92ef0d51d73fef15e64e7` (`Atomic\Atomic.exe` in `app.zip`, 8,953,558 bytes) |
| Bridge SHA-256 | `e07e74ead949b71c447c9be50dd7e84bd029f60e84e62a835197df2492f8295d` (11,180,195 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.48 — `docs/VDD-3.48.md` |

---

## 2. System overview

As 3.48. Two more subtitle sources answer in the player (§4).

---

## 3. Inventory of materials released

As 3.48 §3. No module added.

**Changes since the last release** (`git log released/3.48..released/3.49`):

| Commit | Summary |
|---|---|
| 939f2a3 | Atomic 3.49 — SubSource, SubtitleCat's new page, the version and its notes |

The message carries its measurements.

---

## 4. What this version provides

- **Arabic subtitles from SubSource**, once its free key is in Settings > API Keys. A
  file holding a whole season is opened at the episode being watched.
- **SubtitleCat answers again.** Its pages had changed and no title had matched. A
  person's Arabic filed there as an original is offered as one; the rest is marked
  auto-translated, and the source is listed last.
- **A person's translation before a machine's** among the subtitles that fit the video.
  The one an episode was last watched with stays.

---

## 5. Design notes

- SubSource files a season as one entry, so the episode is read from each row's release
  names. Where a season has an entry of its own, "S02E10" is never read as the show's
  tenth episode overall.
- Its key is added to a request by address, never stored in a subtitle's record, and is
  dropped when a download redirects to another host.
- A show's list is kept for 10 minutes, and at most 8 pages of 100 are read.
- A source that fails during a search is now named in the log.

---

## 6. Configuration and user data

As 3.48 §6. The SubSource key field was already in Settings and is now used.

## 7. External interfaces

As 3.48 §7, plus `api.subsource.net` (keyed; free keys allow 60 requests a minute,
1,800 an hour and 7,200 a day).

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.48 §9, plus:

- A show with more than 800 Arabic rows on SubSource (One Piece) is read newest first
  and not to its end.
- Most of SubtitleCat is machine translation.

---

## 10. Verification performed

On copies of the owner's data, on the second monitor (1920x1080), while SubDL was
refusing downloads.

- **SubSource, live**: Arabic for 12 of 12 episodes of I Parry Everything; each season
  pack gave the same lines as the single file for that episode. Against a local
  stand-in: refusals, a rejected key, redirects, paging and a pack missing the episode.
- **SubtitleCat, live**: 12 of 12 episodes, 7 with a person's translation; Breaking Bad,
  Frieren and Inception answered; three other titles had nothing there.
- **In the player**: SubSource's Arabic loaded by itself on episode 1, 100 % of its lines
  starting with the video's own; a saved SubtitleCat choice stayed on.
- **Not exercised**: saving these subtitles beside a downloaded episode.

**Release build:** Defender found the bridge, the app exe and the asset clean, twice
each. The app exe's archive was read back for 3.49 in both version places and for the
new names. The exe that was started and played is the one in the asset, byte for byte.
An earlier build of the same version showed its notes as an update does.
