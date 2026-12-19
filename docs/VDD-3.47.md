# Atomic — Version Description Document

**Version 3.47** · 19 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.47 |
| Release date | 2026-12-19 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,598,537 bytes |
| Asset SHA-256 | `c983c6cb0c4610fe123088e242eb4826fcff89c1b37e5bb8db9b290b93bf575a` |
| App exe SHA-256 | `afd60858eeb0933254f549b9835ab6ea9813387b424a542574c5b4e616e1f878` (`Atomic\Atomic.exe` in `app.zip`, 8,877,415 bytes) |
| Bridge SHA-256 | `6dd32c9c390adf62807804c7c4537b61ea7ed91bd395bafbca656364d27ba5f5` (11,179,563 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.46 — `docs/VDD-3.46.md` |

---

## 2. System overview

As 3.46. Skip Intro asks three databases and the file's own chapters, and covers
series as well as anime; smooth motion no longer flickers rolling credits (§4).

---

## 3. Inventory of materials released

As 3.46 §3. No module added or removed.

**Changes since the last release** (`git log released/3.46..released/3.47`):

| Commit | Summary |
|---|---|
| 42d87cf | Atomic 3.46.1 — skip times from three databases; chapters refuse a lone wrong one |
| 5212390 | Atomic 3.46.2 — smooth motion: credits no longer flicker |
| 8b51a8b | The test rig's guard (testing only) |
| 6ba546e | Atomic 3.46.3 — Skip Intro goes to the end of the intro |
| d425925 | Atomic 3.47 — the version and its notes |

Each message carries its measurements.

---

## 4. What this version provides

- **Skip Intro on series.** It was anime only, unless the file named its chapters.
- **No Skip Intro over the story** when one database names an intro inside a part
  the file itself marks as the episode.
- **Skip Intro ends where the intro ends**, when the databases stop halfway.
- **Smooth motion.** Rolling credits no longer flicker, and a camera move no
  longer drops out of its glide for single frames.

---

## 5. Design notes

- `skiptimes._ask_all` asks AniSkip, TheIntroDB and IntroDB at once. An interval
  two of them overlap on outranks the chapter names; a lone one does not.
- `skiptimes.snap_to_chapters` ends an opening where the chapter it starts with
  ends: a chapter under 100 s, at most 20 s added.
- `skiptimes.season_length` is for files without chapters. It acts only on an
  IntroDB row from a bulk upload, and takes the length two or more neighbouring
  episodes agree on.
- `skiptimes.mal_id` no longer takes a trailer for a show's first season.
- `helpers/motion` carries both source frames to the same moment and mixes them.

---

## 6. Configuration and user data

Unchanged from 3.46 §6.

## 7. External interfaces

As 3.46 §7, plus two keyless services: `api.theintrodb.org` (30 requests in 10 s)
and `api.introdb.app`. They are sent an IMDb id, a season and an episode number,
and nothing else. The unreachable `api.theintrodb.com` is gone.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.46 §9, plus:

- Intro times are contributed by users, so an episode nobody has timed has no
  Skip Intro unless its file names the chapter.
- In a file without chapters, an intro both databases have wrong stays wrong when
  fewer than two neighbouring episodes have been corrected.

---

## 10. Verification performed

On copies of the owner's data, on the second monitor (1920x1080).

- **Studio Apartment S01E01**, frozen 3.46.1: the false intro at 3:21 refused, the
  ending still offers Next Episode.
- **Family Guy S14E01**, frozen build before 3.46.3's number: offered 0.0-31.1
  instead of 0.0-19.2; pressed during the piano, it landed on the first shot after
  the title card.
- **Six more Family Guy episodes**: the databases' 15 s was mid-intro in each, read
  off the frames; all now end at 30-31.5 s. Sixteen episodes of other shows,
  short intros and long, are unchanged.
- **Smooth motion**: a minute of rolling credits went from 282 jolts to 16; the
  flicker measured on screen at 165 Hz from 0.195 to 0.038-0.063.
- **Not exercised**: the no-chapters path in the frozen build (run on live data from
  source), and how much of a library the two new databases cover.

**Release build:** Defender found the bridge, the app exe and the asset clean,
twice each. The app exe's archive was read back for 3.47 in both version places and
in `whats_new`, and for the new names. The release exe was started four times and
drew Home; its notes showed in the three launches that were set up as an update.
