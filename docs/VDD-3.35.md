# Atomic — Version Description Document

**Version 3.35** · 5 December 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.35 |
| Release date | 2026-12-05 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 136,811,969 bytes |
| Asset SHA-256 | `12c6c691edaa00ce6a3615e32da17f592c55094a4a0d4c635891050365a8157c` |
| App exe SHA-256 | `0f89baa80d8beb931408c4b1766e02d31b90d9051612ce6630c10e31cfa0a1de` (`app\Atomic.exe`, 8,540,169 bytes) |
| Bridge SHA-256 | `26c565886d75c779291d71ee96d6d78467b3effff0aa6e0b796073b406bd18e3` (11,204,885 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.34 — `docs/VDD-3.34.md` |

---

## 2. System overview

Unchanged from 3.34.

---

## 3. Inventory of materials released

As 3.34 §3. No module added or removed; `helpers/episode_order.py` gains
`cached_map` and `build_cached`, read by `helpers/imdb_ratings.py`.

**Changes since the last release** (`git log released/3.34..released/3.35`):

| Commit | Summary |
|---|---|
| 5845b7d | Atomic 3.35 |

The message carries its measurements.

---

## 4. What this version provides

**IMDb ratings on every season.** My Hero Academia, Naruto, Naruto
Shippuden, One Piece and Demon Slayer showed IMDb's numbers on their
first season or two only; every season has them now.

**IMDb ratings refresh daily**, as IMDb publishes them (3.34: weekly).
An open episode list redraws itself when fresh numbers arrive, and a
One Piece episode that aired after its order was worked out gets its
rating without a restart.

---

## 5. Design notes

**IMDb's episode 0.** IMDb's season 2 of My Hero Academia holds a rated
recap numbered 0, so it counted 26 episodes and every later season start
was one ahead of Cinemeta's: seasons 3-8, 0 of 167 rated. A season's
length now counts episodes numbered 1 and up. The index schema is 2; an
install with a 3.34 index answers from it until the replacement lands
(12.1 s on the frozen build).

**A season that does not start on an IMDb season start is placed by
broadcast order.** Naruto (220), Shippuden (500) and One Piece (1,180)
are one IMDb season each, cut by Cinemeta into 5, 22 and 23. Those
seasons are placed by `episode_order`'s map - TVmaze's episode list in
broadcast order matched to Cinemeta by air date - built on a worker the
first time a season needs it, from TVmaze's list on disk (a day) or two
requests. Matching by position instead agreed with that map on every
episode of Naruto, Shippuden, Demon Slayer, My Hero Academia and Black
Clover and disagreed on **590 of One Piece's 1,179**, whose Cinemeta list
has holes and doubles - so "equal totals means position holds" is not
used: One Piece's 1,179 meets IMDb's 1,180 the day one more episode is
listed. Demon Slayer's season 3 is broadcast 33-43, IMDb's S02E08-18,
which is Entertainment District inside IMDb's longer season 2.

**Refreshing like TMDB.** The index's TTL is a day (64.6 MB downloaded in
2.0 s, a 12 s below-normal child, at most once a day and only on a day a
title page or the player opens). `ensure` is asked on every draw with
one redraw callable per page, kept once, and called when a stale index
is replaced; a failed refresh keeps the drawn numbers and retries after
an hour. The broadcast map is rebuilt from a fresh TVmaze list when an
*aired* episode of the season is missing from it, at most every
`episode_order.REFETCH_S` (10 min); a listed unaired episode never asks.

---

## 6. Configuration and user data

As 3.34; `imdb_index.db` is rebuilt daily rather than weekly, and
`tvmaze-episodes-<id>.json` (already written for subtitles) is now also
written for a title whose seasons are placed by broadcast order.

## 7. External interfaces

As 3.34, and `api.tvmaze.com` asked for a title whose seasons do not line
up with IMDb's (two requests, cached a day; again after 10 min only when
an aired episode is missing). If it refuses, those seasons show TMDB's
number alone, as before.

## 8. Installation and removal

Unchanged from 3.34 §8.

---

## 9. Known limitations

Carried forward from 3.34 §9, and:

- **The first time a season placed by broadcast order is opened**, its
  IMDb numbers arrive about a second after the list (One Piece's map:
  1.2 s on a worker), then instantly for the session.
- **Not exercised on the frozen build:** One Piece, the player's episode
  panel, and a real day-old refresh (harnessed with the build stubbed).

---

## 10. Verification performed

All on copies of his data (`copy_real_data.py`), on the test monitor,
never his.

**Harnesses:** a fresh index from IMDb's files; 15 titles' every season
against Cinemeta's live lists - 3,188 ratings, every season rated,
spot-checked against IMDb's own rows (Naruto S5E1-5 = episodes 180-184,
One Piece S21E01 = 892, BNHA S03E01 6.4 and S08E01 9.1, Demon Slayer
S3E1 = IMDb S02E08), and every rating 3.34 gave unchanged; position
against broadcast order on six titles (above); the refresh paths with
the build and TVmaze stubbed - 23 h no build, 25 h one build and one
redraw however often drawn, a failure no retry inside the hour, an aired
gap rebuilt after 10 min, an unaired one not; 0.36 ms a draw.

**Frozen build:** Naruto season 5 and My Hero Academia seasons 3 and 8
photographed with IMDb beside TMDB, the copy's 3.34 index rebuilt as
schema 2 in 12.1 s behind them. **Release build:** Defender clean on the
bridge, the app exe and the asset; the archive read back for the new
names and the removed ones.
