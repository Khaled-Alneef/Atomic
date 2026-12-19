# Atomic — Version Description Document

**Version 3.48** · 20 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.48 |
| Release date | 2026-12-20 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,666,921 bytes |
| Asset SHA-256 | `405209b4f1f63e26e073fad2bbc43b32d2779e2ec0b084a4669880336599d7ef` |
| App exe SHA-256 | `65cb78e3987b78afd254549bd0cde6afd7849792ced8417925aa14f9410c9bde` (`Atomic\Atomic.exe` in `app.zip`, 8,945,267 bytes) |
| Bridge SHA-256 | `0d1db41e79776d776c91e53c7fab0f5d01aef63bbece57dd1062cedfd5436713` (11,180,030 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.47 — `docs/VDD-3.47.md` |

---

## 2. System overview

As 3.47. Pointing at the player's seek bar shows a small picture of that moment
(§4).

---

## 3. Inventory of materials released

As 3.47 §3, plus two modules: `helpers/seek_preview` (takes the pictures) and
`helpers/seek_preview_window` (draws them).

**Changes since the last release** (`git log released/3.47..released/3.48`):

| Commit | Summary |
|---|---|
| f6998be | Atomic 3.48 — pictures over the seek bar, the version and its notes |

The message carries its measurements.

---

## 4. What this version provides

- **A picture over the seek bar.** It shows the moment under the pointer, with the
  time, follows the pointer, works during a drag, and settles on the exact second
  when the pointer rests. It replaces the strip's tooltip.
- **Pictures ready before they are asked for**, collected across the whole film or
  episode while it plays, and kept for the next time that title is opened.

---

## 5. Design notes

- A second mpv runs in a process of its own (`--preview-host`), with no window and
  no sound, below normal priority. The one playing cannot be asked: a seek there is
  a seek.
- **A torrent's pieces** are wanted only while playback has film in hand: 10 s from
  a swarm twice the film's rate, beside playback's urgent pieces; 20 s plus twice
  their cost from a slower one, instead of its window. At most 15 % of the file, and
  400 MB.
- **A direct link** is read from its own index, over at most ten connections, with a
  ceiling a minute and a pause after failures. Each read ends when its keyframe is
  whole.
- **A torrent too heavy to spare enough pieces** takes its pictures from the debrid
  service's copy of the same file, the same size to the byte or not at all.
- While its own picture is on the way, one up to 5 % of the film away may stand in.

---

## 6. Configuration and user data

As 3.47 §6, plus `seek_previews/` in the data directory: the pictures of titles
played before, 120 MB at most, the oldest let go of first.

## 7. External interfaces

As 3.47 §7. No new service. A title playing over a debrid link is read over more
connections to that service than before, and a heavy torrent may cause one further
request to it for the same release.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.47 §9, plus:

- On a torrent with few peers the first pictures take about 10–15 s, and until then
  the time is shown alone.
- A stream that is an HLS playlist shows the time alone.
- Dolby Vision profile 5 shows the time alone: its colours mean nothing without the
  Dolby metadata.

---

## 10. Verification performed

On copies of the owner's data, on the second monitor (1920x1080).

- **Pace**: median 4.2 ms a frame, 99th percentile 7–12 ms, over sweeps of the bar;
  no film frame dropped in a 6 s sweep against a 5 s control.
- **The right picture**: taken from partial data and from the whole file, 40 of 40
  identical on a Matroska and on an MP4, over a link; 40 of 40 on an MP4 torrent
  with only those pieces present.
- **Direct links**: a 48 GB remux and an 80 GB Dolby Vision film, 100 pictures in
  about 15 s each; the film's own first frame not delayed (alternated with and
  without).
- **Torrents**: 50 of 50 hovers had a picture at once after 12 s of playing one
  episode. With the released limits playback was late in one run of six, by 0.4 s;
  without pictures in one of four, by 1.1 s.
- **Nine films the owner had not watched**, opened from the Movies page with the
  app's own choice of source.
- **Not exercised**: the owner's 2560x1440 panel at 125 % was tried by him and not
  measured; HLG film; a link to a server that refuses ranges.

**Release build:** Defender found the bridge, the app exe and the asset clean,
twice each. The app exe's archive was read back for 3.48 in both version places and
in `whats_new`, and for the new names. The release exe was started from the unpacked
asset: it showed its notes as an update does, and played a film with all 100 of its
pictures in after 14 s.
