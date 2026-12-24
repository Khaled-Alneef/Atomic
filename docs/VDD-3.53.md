# Atomic — Version Description Document

**Version 3.53** · 25 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.53 |
| Release date | 2026-12-25 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,697,945 bytes |
| Asset SHA-256 | `ff9203b8ddb3374d273f663c12a540e62c09c4c65fb006f7f7c548ac26af1810` |
| App exe SHA-256 | `6a57e88d5a7cd18423a4f44cb5146b0e0e696993fb34f132d5605b2f60e1d34c` (`Atomic\Atomic.exe` in `app.zip`, 8,975,740 bytes) |
| Bridge SHA-256 | `0ba2905daabf1e4b6cc51315d9ea740d7620f4187a4f80e4d00712653b2540e1` (11,179,905 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.52 — `docs/VDD-3.52.md` |

---

## 2. System overview

As 3.52. Saved shows' release dates are now kept current in the background (§4).

---

## 3. Inventory of materials released

As 3.52 §3. No module added.

**Changes since the last release** (`git log released/3.52..released/3.53`):

| Commit | Summary |
|---|---|
| 19cd0cd | Atomic 3.52.1 — smooth motion no longer tears a person the camera follows; scenes with printed words glide from their first frame |
| (this release) | Atomic 3.53 — release dates checked by how near they are, and while the app is simply open |

---

## 4. What this version provides

- **Release dates checked more often**: every 30 minutes inside two days of an
  episode, every 2 hours inside eight days, every 6 hours otherwise. It was 12 hours.
- **Checked while the app is open on any page.** It was only when Home was drawn.
- **A followed show's episode list refetched hourly.** It was 6 hours, and could reach 11.
- **A person the camera follows is no longer torn** by smooth motion.
- **Scenes with words printed into the film** glide from their first frame.

---

## 5. Design notes

- **Nearer means oftener.** A slot moves late: Black Clover S2E13 was reported moved
  by 20 minutes days before it aired.
- **AniList's time is kept over TVmaze's for the same slot.** They differ by hours, and
  TVmaze answers whenever AniList refuses, so more checks would have moved the
  countdown back and forth. A move of a day or more is taken from either.
- **Only a different date redraws a page.**
- **Reading titles keep 12 hours**: their dates are estimates, and MangaDex throttles.
- Smooth motion's cut-out is limited to one small, compact thing: under 1% of the
  picture, over no more than 5% of its width.

---

## 6. Configuration and user data

As 3.52 §6. `motion.json` is rewritten for the new shader.

## 7. External interfaces

As 3.52 §7, asked more often: AniList, TVmaze, Cinemeta and TMDB, for saved shows not
finished or dropped.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.52 §9, plus:

- A shown time is the Japanese broadcast's; a streaming service can be an hour or more later.
- Dates TMDB lists for episodes nobody has announced are shown as given.
- After a season's last episode the countdown reads "any moment now" until a source
  names the next one.
- Where the camera follows something large, that shot plays at the film's own frames.
