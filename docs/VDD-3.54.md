# Atomic — Version Description Document

**Version 3.54** · 25 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.54 |
| Release date | 2026-12-25 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 137,698,465 bytes |
| Asset SHA-256 | `75427b63934fee2e618305d2b1aa536bc272e695099b9e12f4676af740d86a92` |
| App exe SHA-256 | `88da2ce9d0005bb1d1aeb1a59266258712cec61ec42ca27cee41b6072a7ed8e8` (`Atomic\Atomic.exe` in `app.zip`, 8,977,988 bytes) |
| Bridge SHA-256 | `91ce3d3a94259c6bdc8d382aaa21b4253c3932a6c51be6531fa9d13d7eacdabd` (11,180,261 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.53 — `docs/VDD-3.53.md` |

---

## 2. System overview

As 3.53.

---

## 3. Inventory of materials released

As 3.53 §3. No module added.

**Changes since the last release** (`git log released/3.53..released/3.54`):

| Commit | Summary |
|---|---|
| (this release) | Atomic 3.54 — a collection keeps the status chosen for it; unannounced episodes show no date |

---

## 4. What this version provides

- **A saved collection stays in the status chosen for it**, films already watched or
  not. The next film watched in it moves it on, as before.
- **Episodes nobody has announced stay listed, with no date.**

---

## 5. Design notes

- **The number of films watched at the pick is kept beside it** (`status_at`). A pick
  made before this version is counted from the first look at it.
- **TVmaze decides whether a date only TMDB gives is real.** The date is taken off when
  TVmaze carries the show and lists nothing within a day of it, and comes back once it
  does. A show TVmaze does not carry keeps TMDB's dates.
- **The date is taken off the record, not only the row**, or the episode would count as
  aired once that day passed.

---

## 6. Configuration and user data

As 3.53 §6. `collections.json` gains `status_at`; older versions ignore it.

## 7. External interfaces

As 3.53 §7. TVmaze's episode list is also read for a show with dates only TMDB gives.

## 8. Installation and removal

Unchanged from 3.40 §8.

---

## 9. Known limitations

Carried forward from 3.53 §9, except that unannounced episodes' dates are no longer
shown, plus:

- A real date TVmaze has not listed yet is hidden until it does.
- Dragging a collection only reorders it within its status.
