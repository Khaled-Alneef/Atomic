# Integrations rules

Read this before non-trivial integrations work (`integrations-engineer`).

## The sources

| Module | Service | Answers |
|---|---|---|
| `anilist.py` | graphql.anilist.co | anime search, public list progress, airing schedule, Crunchyroll `externalLinks` |
| `tvmaze.py` | api.tvmaze.com | series by IMDb id, next episode |
| `mangadex.py` | api.mangadex.org | manga matching, release history, *estimated* next chapter |
| `stremio.py` | Cinemeta + api.strem.io | anime/series search, metadata, latest aired episode, account watch progress |
| `release_schedule.py` | - | picks the source per medium, formats hover lines |
| `manga_sites.py` / `anime_sites.py` | user-configured | reading/video-site search across known engine shapes, generic fallback |
| `indexers.py` | feed.animetosho.org, subsplease.org | torrent releases **by title**, for the player |
| `updater.py` | api.github.com | release tags and the update download |

## What a source is allowed to need

**Revised by the owner, 19 August 2026.** The old rule here was "no API
keys anywhere". That is no longer the constraint, and it was blocking
the wrong things. The constraint is now:

> **An API key is fine. Requiring another application to be installed is
> not.**

- **Keys are allowed.** If a source needs one, it goes in Settings for
  the owner to paste, is stored in `settings.json` beside the Stremio
  `authKey`, and the feature stays dark and says why until it is given
  one. Never hardcode a key, never ship one, and never create an account
  to obtain one - that is the owner's to do.
- **A dependency on another installed app is not allowed.** Atomic has
  to work on a clean machine with nothing beside it. This is why the
  torrent engine is libtorrent *inside* the app (`torrent_engine.py`)
  rather than Stremio's streaming server. The same bar applies to
  anything else - no "install X first" features.

**Stremio is no longer a stream source at all** (19 August 2026, the
owner's ask). Both halves are gone from `streams.py` and must not come
back: `ensure_local_server()`/the 127.0.0.1:11470 route, and
`import_account_addons()`, which read the user's own Stremio addon
collection over their account key. The server was not free even as a
fallback - every torrent paid up to a 12s `ensure_local_server()` wait
plus a 6s peer poll before the built-in engine was asked for anything.
A build with no libtorrent now returns `reason="no-engine"` and the
player says so. Torrentio/TorrentsDB stay: they speak the Stremio addon
protocol but are public HTTP endpoints needing nothing installed.
The Stremio *account* in Settings is still read - by `stremio.py`, for
watch progress, and nothing else.

**libtorrent is why `packaging/build.py` re-execs on Python 3.13.** There
is no libtorrent wheel for the machine's default 3.15, so anything run
under 3.15 reports `torrent_engine.available() == False` and every
torrent looks broken. Test the player with the 3.13 interpreter.

The reason the old rule existed still holds and is worth keeping in
mind: a source that quietly stops answering is worse than no source, so
whatever a key unlocks must still fail soft and say so.

## Rules

- **Fail soft, always.** A flaky connection means a missing suggestion
  or schedule - never an error dialog, never a crash. Every lookup is
  wrapped, returns `None` rather than raising.
- **A background thread must never raise** - an uncaught exception kills
  it silently and the UI waits forever. Wrap the whole body in
  `try/except Exception` and emit *something* even on failure - page
  counters depend on every lookup reporting back.
- **Cross the thread boundary with a signal** - never touch a widget
  from a worker thread. Follow the existing pattern: a small `QObject`
  with a typed signal, connected in the page's `__init__`.
- **Carry the run id.** Lookups fired by a refresh carry that refresh's
  run number, so a lookup fired on page load can't be counted toward a
  later refresh's results. Shipped bug: a run ended early on a verdict
  belonging to a different lookup.
- **Cache on the entry, not in memory.** Results store on the entry with
  a checked-at timestamp; `release_schedule.needs_refresh` decides
  whether to look again (12h TTL, or immediately once the stored
  release time has passed). A normal page visit fires no requests at
  all.
- **Read bodies through `net.read_text`/`net.read_bytes`, never
  `resp.read()`.** `urlopen(timeout=)` bounds each socket operation, not
  the transfer: a host sending one byte a second resets that timer
  forever and the read never returns. `helpers/net.py` is the single
  implementation (size cap + wall-clock deadline) - do not copy it into
  a new module, which is exactly how five files were missed the first
  time. Compute the deadline *after* any throttle sleep.
- **Bound a chain, not just its steps.** Three engines at 6s each is not
  a 6s bound. `anime_sites.search_site`/`resolve_page_url` take a
  `deadline` and give each request `min(timeout, remaining)`
  (`_step_timeout`), giving up below 1s rather than opening a connection
  that cannot finish. Budget is 2x the per-request timeout: less would
  mean one dead engine ahead of the right one turns a real hit into a
  saved "no page found".
- **Work fired by typing goes to `lookup_pool.submit_latest`, not
  `submit`.** Every debounced keystroke but the last is stale before it
  answers; `submit_latest` replaces a queued job under the same key and
  runs one at a time. Not the shared queue - that is drained by
  page-load backfill, and a lookup the user is watching would wait
  behind all of it.
- **Cap concurrency - never one thread per entry.** `lookup_pool.py` is
  a shared 4-worker queue used by every per-entry background lookup in
  `tracker.py`. Shipped bug: unbounded per-entry threads on page load
  (up to 651 simultaneous connections measured) saturated the user's
  whole home network. Route new per-entry background work through it,
  don't spawn a bare `threading.Thread` in a loop.
- **A resolved page URL can go stale if fetched before it's ready.**
  Shipped bug: a fast Save read the url field before a ~1.5s background
  lookup finished, permanently storing an empty url with nothing to
  retry it. Anything that saves a background-resolved value must wait
  for it or re-resolve lazily on next use, not just read-and-forget.

## Being conservative on purpose

MangaDex has no "next chapter" field - nobody announces scanlation
dates - so that number is *extrapolated* from release history, labelled
"Expected" and flagged estimated. Deliberately conservative: title must
genuinely match (`title_match`, threshold 0.85 - MangaDex returns *The
Beginning After the End* for *The World After The End*, and inheriting
another series' schedule is the worst failure mode), the feed must
still be current, the interval plausible, and enough chapters to
measure exist. Anything short returns nothing - the honest answer.
Don't loosen these to raise the hit rate.

Respect throttles: MangaDex is spaced ~0.35s between requests and
retried once, since the tracker fires one lookup per entry at once.

**A series page is not the whole chapter list any more.** olympustaff
printed all 248 chapters of The Beginning After the End when
`chapter_source` was written; measured again 19 August 2026 it prints
**40**, plus chapter 1, and hangs the rest off `?page=2..7`. The reader
was therefore showing only the newest forty - which from inside a
chapter reads as a list holding nothing but what was just read.
`_page_urls`/`_more_pages` follow the paginator (six pages at a time,
each retried once, `MAX_LIST_PAGES` 24), and the page numbers are
*filled in* rather than taken as printed, because "1 2 3 ... 12" names
neither 4 nor 11. Retrying matters: one of six concurrent pages failed
on the first run and the list came back missing exactly the forty
chapters it held - a hole in the middle of the numbering, which is worse
than a short list because nothing says it is there. Full list measured
at 21.7s cold, 249 chapters, no gaps; `reader.CHAPTER_LIST_TIMEOUT` was
raised to 45s to fit it and the 6h cache means it is paid once.

**Watch progress comes from Stremio and nowhere else.** This is settled;
do not add a second source without a way to tell which one is right.
Every alternative was tried and removed in turn - an authenticated
Crunchyroll client (twice), a pasted Crunchyroll token, AniList by
username, and MAL-Sync feeding AniList. The failure they shared: a
source that is silently wrong is worse than no source, and with two
sources there is no way to know which is which. A card once showed
episode 7 for a show its owner had watched two episodes of.

`anilist.py` keeps only the airing schedule and streaming-link
resolution. It has no progress functions; that is deliberate.

**Reading Crunchyroll directly was built, shipped, and removed. Do not
rebuild it.** Three measured dead ends, in the order they were hit:

1. **Email/password cannot work.** Minting a token needs a client
   credential Crunchyroll issues to no third party, and the published
   one answers `auth.obtain_access_token.client_inactive` on both
   `www.crunchyroll.com` and `beta-api.crunchyroll.com`.
2. **A pasted browser token works but expires inside an hour**, so an
   account that looked connected quietly stopped answering. (For the
   record, since it is not guessable: the token is in the `token`
   request's *response* - that request's own headers carry `Basic`, not
   `Bearer`, and `Bearer` appears only on `content/v2` requests.)
3. It is against Crunchyroll's ToS, and it broke twice in one day.

Revisit only if Crunchyroll publishes an actual API.

Some services can't be *scraped* at all - Crunchyroll (JS-rendered
search, content API 401s without OAuth) and Netflix (search behind a
sign-in).
Both resolve via AniList's `externalLinks` instead, which needs no auth
on either service: `anime_sites._STREAMING_SITES` is the table, and
adding another such service is a row there, not new code. An
authenticated Crunchyroll client was tried twice and removed both times
(see above); AniList, kept current by MAL-Sync, is what answers instead.

**AniList files each season as its own work; this app's cards do not.**
`fetch_season_progress` finds a franchise's seasons, prefers the season
number written in the title over release order, and reports the furthest
one actually started - so "One-Punch Man" reads S02E05 rather than
sitting at E12 forever. Two traps already paid for, both measured live:
a 1-episode short (*Go! Saitama*) carried the franchise name **only as a
synonym** and took season 3's slot, which is why matching uses the
entry's own titles and never its synonyms; and a cour split
("Season 3 Part 2") is still season 3, which is why `_SEASON_NUMBER_RE`
deliberately does not match "Part".

**AniList rate-limits hard, and used to fail soft into silence.**
Sustained querying gets the whole network a `403` on every POST (not a
429). Measured lasting over an hour. `_post` now raises
`anilist.RateLimited` for 403/429 and `fetch_watch_progress` lets it
propagate - the schedule lookups still fail soft on purpose - so the
tracker can say so instead of reporting "not on your list".
`tracker.REASON_ANILIST_RATE_LIMITED` on the `resolved` signal is the
mechanism; extend that `reason` field rather than inventing another.
When a previously working AniList lookup starts returning nothing, check
for the 403 before believing the data changed.

**Crunchyroll ids come from Wikidata too, property P11330**
("Crunchyroll series ID" - not P4110, which Wikidata deprecates). Asked
before AniList, same shape as Netflix; coverage measured at 4 of 6 real
titles, the rest fall through to AniList. **Not probed before saving,
unlike Netflix: Crunchyroll answers 200 to a bogus id** (measured), so a
probe proves only that the site is up - the strict Wikidata title match
is the whole safeguard, and a free-text P11330 value is rejected by
shape first.

**Ask Wikidata with the full title only - never a shortened variant.**
`_query_variants`' subtitle-stripped head exists for *site* searches
that index romaji; a knowledge base's labels are canonical titles, so
the short form matches the **parent franchise**. Measured: "Bleach:
Thousand-Year Blood War" has no id of its own, so asking for "Bleach"
scored the 2004 series at 1.00 and returned that show's Crunchyroll and
Netflix pages, saved onto the entry permanently. Frieren resolves on its
full title alone, so the variant buys nothing even where it looked
useful.

**Wikidata's streaming-id coverage has a cliff, and current seasonal
anime is on the wrong side of it.** Measured over the owner's real
tracked titles: **0 of 3** carry a Crunchyroll (P11330), Netflix
(P1874) or Prime (P8055/P14440) id, though all three exist as entities
with exact label matches. Headline and older titles carry them; the
current season does not. So the Wikidata path is a genuine fallback, not
a replacement for AniList - and **Amazon Prime was measured and rejected
on exactly this** (roadmap #14). Don't propose a new streaming service
without measuring coverage over real entries first.

**Watch progress is not a Wikidata problem.** It is personal history;
only a list service the user keeps can answer it. AniList is the only
one wired up. Kitsu's public API answers keyless (candidate, roadmap
#17); MyAnimeList v2 403s without a client id.

**Netflix ids come from Wikidata (`wikidata.py`, property P1874), not
AniList.** Keyless and public, two requests per lookup, and it answered
for every title tried while AniList was blocked. AniList's Netflix rows
remain as a fallback. Two traps already paid for:
- *Many entities share one label.* "Frieren" returns a manga, a
  character, a painting, a Norwegian TV film and the anime. Label
  similarity alone cannot separate them; what does is that only the
  anime carries a Netflix id at all. Don't loosen that to "best label
  match" - it would pin an entry to a painting.
- *A correct id can still 404.* Netflix ids are global, its catalogue
  is regional. Frieren's id is right and 404s from this region, so the
  resolved URL is probed before being saved and a confirmed 404 is
  discarded. Only a 404 discards - a failed probe keeps the link.

## The anime indexers, and which ones this network can reach

`indexers.py` asks **by title**, which is the one thing an IMDb-keyed
addon cannot do, so it reaches fansub releases no id-based index
carries. Two are in it, both measured returning real magnets: **Anime
Tosho** (`feed.animetosho.org/json`, 75 rows in 0.4-2.5s, carrying
`info_hash`, a magnet with its trackers and a seeder count) and
**SubsPlease** (`subsplease.org/api/?f=search`, the current season).

**Do not re-add Nyaa, Tokyo Toshokan, AniDex, Erai-raws or ToshiMoe as
direct sources.** Measured 19 August 2026 from the owner's connection:
nyaa.si times out, tokyotosho.info / anidex.info / erai-raws.info reset
the connection before TLS, and tosho.moe / toshi.moe do not resolve at
all. **It is not DNS** - `dns_resolve` answers for the first four
(186.2.163.20, 172.67.214.1, 185.178.208.171, 185.178.208.159) and the
connection still dies, which is upstream filtering nothing in this app
can route around. All of them are reached second-hand anyway: Anime
Tosho *is* an index over Nyaa/TokyoTosho/AniDex (its rows carry
`nyaa_id`, `tosho_id`, `anidex_id`) and carries SubsPlease and Erai-raws
releases under their own group tags, and the "Torrentio Anime" default
addon is pinned to exactly those three providers and scrapes them from
its own server. AniRena answers 200 with an empty 9KB page for every
search shape tried - nothing to parse.

**A title search can return the wrong show, and that is the whole risk.**
`indexers.is_same_title` requires 60% of the entry title's significant
words to appear in the release name, and `episode_match` requires the
episode to be stated (`S01E05`, `- 05`, or a range that covers it) -
anything else is dropped rather than offered. Measured near-miss that
set the threshold: asking Anime Tosho for "Bleach: Thousand-Year Blood
War 05" returns "[BlackRabbit] Bleach (2004) - S05" in **first place**.
Don't loosen either check to raise the hit rate.

## A franchise's season split is the entry's, not TMDB's (5 September 2026)

His report: *"in JJK S01E01 it plays an ep from another season in
almost all sources!!!!!"* Measured on his Jujutsu Kaisen (tt12343534)
at S01E01: 68 rows, and **the head of the list was `[Erai-raws] Jujutsu
Kaisen: Shimetsu Kaiyuu - Zenpen - 01` at 687 seeders** - season 3, no
season number in its name, so `indexers.stated_seasons` saw nothing and
only the arc map (`anime_identity`) could have caught it. It could not:
the map was built on **TMDB's** season split, and TMDB files the whole
show as one 59-episode Season 1, so the AniList works for seasons 2
(2023-07) and 3 (2026-01) had no season to attach to and the stored map
was `{1: [jujutsu, kaisen]}` - the franchise's own name as season 1's
arc words, matching every release of every season.

Cinemeta's meta (`meta-series-<imdb>.json`, the file the details page
keeps) has S1 (24), S2 (23), S3 (12) with air dates that line up with
AniList's exactly, and that is the numbering the addons are asked in.
`anime_identity._entry_seasons` now reads the split from there, TMDB is
the fallback, both TMDB's English names and AniList's romaji are attached
to a season **by air date, never by number**, and the entry's own title
words can never be arc tokens. Rebuilt: S3 = shimetsu/kaiyuu/zenpen/
culling/game, the Erai-raws row dropped, every S01 row kept; Demon
Slayer's five arcs and Bleach TYBW's S17 rows unchanged. `_CACHE_VERSION`
is 2 so every v1 map on disk is rebuilt.

Two locks behind it, both in `streams.py`: `_promote_seeded_head` may no
longer move a row that states less about the season than the ranked head
does (it was what put the 687-seeder row above the S01 head), and an
arc season counts as in range whatever the numeric bound says.

## A big swarm starves the first piece (5 September 2026)

His report: *"the connecting to source takes a while then the buffering
then it goes to connecting to source again."* Measured with the real
solo `streams.prepare` on the release he hand-picked and the Judas S01
batch: **112 peers, 18MB/s, 153MB of the chosen file on disk in 14s, and
its first piece still missing** - so `await_start` returned `no-peers`
at the 12s cap and the player raced the rest ("connecting again"). Every
piece of the file outside the two head pieces sat at priority 1, and
libtorrent hands each block of a piece to one peer, so a hundred peers
filled the file while the head crawled. `torrent_engine.WARMING_FILL_
PRIORITY` (0 while the first piece is missing) and `close_redundant_
connections` off carry the numbers: first piece 12.6-21.1s -> 5.0-7.5s,
peers held through warming. A lane that is delivering bytes is no longer
cut at the cap either (`DELIVERING_CAP_S`).

## A hand pick is waited for, not budgeted (5 September 2026)

His report: *"when I played Obsession the source I select did not play,
instead played some 6 seeds source"*. His log had `pick_file` and then
`source 0 did not start (timeout)` 6.6s later, twice, on a 70-seeder and
an 11,451-seeder release. Traced on the real path: `streams.prepare`
slept `SOLO_METADATA_TIMEOUT + SOLO_DATA_WAIT` (2.5s each after
`requested_fixes_patch`) plus a 3s grace and returned `timeout` at
8.05s, while the engine arm it had started - allowed `data_wait_max`
12s, `DELIVERING_CAP_S` while bytes flow, and a resume's index and
seat-band waits on top - handed back a playable url at 9.81s to nobody.
The torrent stayed in the session at 68 peers and 11MB/s behind the
row the walk played next. `prepare()` now sleeps until its arms have
spoken (`_prepare_cap` is only a ceiling), releases the torrent if that
ceiling ever fires, and a race lane that wins after the race returned
gives its torrent back. Measured after: the same two picks return a
url at 6.8s and 12.6s. `await_start` logs why a lane was given up on.

## An .mp4 seat cannot be resolved, so it is seeked blind (5 September 2026)

His report: *"when I stop at some point in the movie and come watch it
again it starts from the beginning, not like the anime and series!"*
`torrent_engine.resolve_start` maps a time to a byte through Matroska
Cues and answers None for anything else - correctly - but the seat poll
in `player_resume_latency_patch` read None as "not yet" and waited its
whole 180s for a band that was never going to be armed, while the film
played from 0:00. His film sources are .mp4 (`ftyp` + a 5.3GB `mdat`,
the `moov` at the tail); anime and series are .mkv, which is the whole
difference he saw. `_Torrent.seat_resolvable()` now tells "never" from
"not yet" off the first 4KB, the poll seeks without a band in that case
and the engine follows the demuxer's reads (`_serve` refocuses on the
byte mpv asks for), and `await_start_band` stops charging an .mp4 resume
RESUME_BAND_WAIT for nothing. Measured over the engine's own server: a
ranged read at his seat answered in 15.5s cold and 5.8s with the swarm
up - slower than an indexed seat, never instead of it. Parsing the MP4
sample tables for an exact byte was the follow-up, and it landed the
same day - see "An MP4 seat is exact now" below.

## A genre tick walks its pages together, and reads its caches first (5 September 2026)

His report: *"in the watch and read pages, when I apply a filter like
romance it takes ages to load the cards!!!"* Two causes, one per side.

**Watch.** Anime is Cinemeta's series catalog filtered by `genre=Anime`,
so a second genre is applied to the rows and `discover_video` walks
catalog pages to fill a batch - serially, four pages per batch, at
0.3-10s a page cold, with 1-8 Romance anime in a page of 50. His log:
batches at +5.9, +9.2, +12.3, +22.8, +24.5, +25.2, +31.1 and +42.6s.
`LOCAL_GENRE_PAGES` (8) are now fetched together, so a batch scans 400
rows for the cost of its slowest page.

**Read.** The first `/api/genre` answers from disk (`reading_genre_
cached`, 0.03s, 35 Romance rows), but every `/api/more` continuation went
straight to `reading_genre_sites`: measured **19.1s** - 3.0s browsing
his six sites, 0.7s probing them, 16.0s classifying 150 titles against
MangaDex - and `pullGenre` asks up to four times. `_more_browse` now
answers from the caches and only sweeps live when they hold nothing
beyond what is on screen.

## Every source is asked at once

`find_streams` fans its addons, the indexers and `resolve_page` out over
one short-lived thread pool (`_run_all`, 6 workers) under one deadline.
It used to walk the addon table serially inside a loop over the episode
numberings, so a lookup cost the sum of every request and one slow host
delayed everything behind it - measured 3.7-4.5s serial against 1.3-2.6s
for the same answers. **Only the fallback numbering stays sequential and
conditional**, and that is deliberate: a later guess returns a
*different episode*, so it may run only when nothing else answered.

Not `lookup_pool`: that pool is four workers wide and shared with the
tracker's page-load backfill, so the one lookup the user is watching
would queue behind all of it.

## Short waits beat long ones

`streams.METADATA_TIMEOUT` and `DATA_WAIT` are both 12s, down from 45s
and 25s. **Waiting longer never rescued a dead release; it only delayed
a live one** - a swarm with the trackers in its magnet answers in
seconds. What makes short waits safe is that `prepare_fastest` is now a
*rolling* race: `RACE_WIDTH` workers pull from the candidate list and a
worker whose release fails takes the next one immediately, so being
wrong costs one more attempt rather than one more minute. The old
version started a fixed batch of three and waited for it, then the
player re-ran `prepare()` serially on the release that had just failed.
Measured after: `find_streams` 3.4s + `prepare_fastest` 6.7s to a
playable URL on Attack on Titan S01E05.

## Subtitles: where Arabic for anime actually comes from

**AnimeTosho release attachments** - measured 19 August 2026, live, on
the owner's own titles. Multi-sub groups (ToonsHub above all, Erai-raws)
publish every language track of a release as individually-downloadable
attachments on the release page: Solo Leveling S02E05 carries 19
including **Arabic [ara, ASS]**; Bleach TYBW and Wistoria answered too.
`subtitles._animetosho` searches the feed, opens up to 4 matching
release pages, and returns direct attachment URLs. Two traps paid for
in the same pass:
- attachments are **xz-compressed whatever the extension says**
  (`\xfd7zXZ` magic, handled in `_unpack`);
- `_parse_ass` used to take the **first** `Format:` line in the file,
  which is the [V4+ Styles] one (~23 columns), so every real .ass parsed
  to **zero cues**. Only the Format line naming Start/End is the events
  one. This bug silently broke every .ass subtitle from every source.

**AnimeTosho moved to animetosho.net** (7 November 2026). His report:
*"ALL arabic are gone"* on One Piece. `feed.animetosho.org` is NXDOMAIN at
Google's and Cloudflare's resolvers; `feed.animetosho.xyz` 308s to
`feed.animetosho.net`, which answers. Every subtitle search had been
raising there before its first row, silently, for every show. Attachments
are now relative `/download/<id>/subs/file/<n>`, labelled "Arabic [ara,
ASS]" or "ara [SRT]" (`subtitles._AT_*`). Measured after: One Piece 1144,
1160, 1161 carry Arabic in Judas, Erai-raws and ToonsHub releases (157-310
cues each), Solo Leveling S02E05 0 -> 6. The stream indexer
(`indexers.ANIMETOSHO_JSON`) had the same hole and moved the same day: 0 rows
for every title before, 23 of Solo Leveling S02E05's 100 sources after. Two
guards came with it, both for rows the live feed offered: past season 1 a
release must state its season (One Piece S22E59 drew "One Piece - 1-61 (East
Blue Arc)" as a pack holding 59), and a one- or two-word title must appear
whole ("May I Ask for One Final Thing ... Piece-of-Shit Prince" for One
Piece). A spin-off carrying the whole title ("Koisuru One Piece") still
passes.

**A long anime is one season on OpenSubtitles and on every fansub**
(7 November 2026). Cinemeta files One Piece as 23 seasons; opensubtitles.org,
its Stremio addon and the release groups number it 1-1165. `episode_order`
places a Cinemeta episode in TVmaze's broadcast order by air date (counting
Cinemeta's seasons is wrong for 590 of 1,179 One Piece episodes - its list
has holes), and subtitles asks S01E<n> beside the season form. SubDL answers
a season question with the whole season, rows marked `full_season` with
another episode in their name; `subtitles._names_other_episode` drops any
row whose name states a different episode or season.

**The Stremio OpenSubtitles addon is not the site** (21 September
2026). His report: Dagashi Kashi S01E02 showed no Arabic while
opensubtitles.org listed three. Measured: every source answered 0 rows,
and the addon holds **nothing in any language** for the show.
`subtitles._opensubtitles_org` asks the site's own keyless REST search
(the one VLC's VLSub uses: `X-User-Agent: VLSub 0.10.2`, path segments
in alphabetical order): his three in 0.4s, and Arabic the addon missed
across his library - Frieren 5 vs 1, JJK 6 vs an error, AoT 16 vs 4,
Breaking Bad 13 vs 3, never fewer. Rows go under "OpenSubtitles".

**A browsed .ass can be 36MB** (27 September 2026). A typeset fansub
(ESPADAS-3ASQ Bleach TYBW 48: 110,273 Dialogue lines of drawn effects,
22 embedded fonts) was refused by `read_file` on the 8MB download cap,
and the log's only word was "the file could not be read". mpv lists and
selects it in 0.45s. A file off his own disk now has its own cap,
`MAX_LOCAL_SUBTITLE_BYTES` (128MB); downloads keep `MAX_SUBTITLE_BYTES`.

English results ride along (OpenSubtitles addon has 1-2 per anime
episode) as feedstock for the AI translator: picking one with an AI key
configured translates it to Arabic on the fly (`player.
_fetch_subtitle_worker` → `ai_translate`). SubDL is implemented and
dark until its key is pasted. TMDB ships a bundled key
(`packaging/tmdb_token.txt`, gitignored - the owner's own).

## When a lookup looks wrong

Check the title match before the network - most "wrong schedule"
reports are a near-miss title resolving to a different series.
Reproduce with the real title string, not a tidied one. That's usually
the whole investigation; reserve deeper tracing for a genuinely
critical failure, not one wrong schedule.

## Testing

Never hit real APIs in a test - stub module-level functions, assert on
what the page does with the answer. See the `test` skill for the
harness pattern. Verify the real end-to-end flow (the actual dialog/
save path), not just the resolver function in isolation - a resolver
that's provably correct in isolation still shipped broken once because
the UI raced it.

## Covers, and the four ways one goes missing (3 September 2026)

Measured on his own configured sites while fixing "in the searching page
the readings images are not loading" and "the reading cover images from
the 3asq site are not clear at all".

- **A Madara search endpoint returns no art at all.** "solo leveling"
  comes back with thirteen rows and **3asq's carries no `cover_url`** -
  titles and URLs only. `fetch_manga_details`' docstring has said so
  since it was written; nothing was calling it for a *search* row, only
  for the one entry the tracker saved. That is the whole of the blank
  reading card. "kingdom" measured 16 rows of 55 without art.
- **A site's own cover can be too small for a card.** Hunter X Hunter's
  3asq cover is the file `cover_250x350.jpg` - 250px against a card that
  draws 201 device pixels and a details page that draws more. Read off
  the *file name* (`manga_sites.named_cover_width`), because probing
  each cover's header is a request per row and a catalogue page is 41 to
  900 of them.
- **A cover URL that works can stop working.** Two of Manhwa's first
  twenty-four cards ended blank on a cold cache: the URL 404s, the
  window's error handler strips the src, and nothing asks for anything
  better because the row *had* a cover.
- **MangaDex refuses this server's default User-Agent.** `uploads.
  mangadex.org` answers **400** to urllib's own UA and 200 with a
  browser one (measured, 148,640 bytes). Its covers were the fallback
  for every case above, so the fallback was silently dead - visible in
  the log only as `image fetch failed for uploads.mangadex.org:
  HTTPError`.

**All four are answered by one route, `/api/cover`, asked by the card.**
Filling covers *inside* the search was tried first and measured: three
runs of `_search` went from a **1.33s median to 2.23s and 3.34s with a
5.62s worst case**, because the chain is site round trips. Rule 7's
answer is to draw the row at once and fill it in - so the card asks,
the server walks the chain (the site's own card art, then MangaDex, then
AniList), **fetches each candidate before offering it**, and caches the
answer per (title, url). A replacement is also decoded in a detached
`Image()` before it is swapped in, because the first version replaced a
small-but-working cover with a 404 and left a blank tile.

Results, cold: Hunter X Hunter 250x350 → **600x642**; "Nano machine" and
"The Maid With a Child" (his two blank Manhwa tiles) → **512x742** and
**460x658**; the 3asq row in a "solo leveling" search → **720x972**.

## Warm a page's covers as it is answered

A reading catalogue meets cold covers constantly - the sweep brings
titles this machine has never seen - and a scanlation host takes
0.2-3.0s. Measured on the first screenful of 24 cards, cold: **Movies
94ms, Anime 154ms, Series 460ms, Manga 4.6s, Manhwa and Manhua over
14s**. Warm, all of them are 31-1669ms, so the cost is entirely the
first sight.

`web/backend.warm` takes the tokens of whatever a route just answered
and fetches them on four workers behind the response
(`server._warm_covers`, called once for every `/api/` answer). Bounded
to the first 200 and skipping anything already on disk. After it, cold
Manhwa's whole first screenful is decoded by the time the grid first
paints (993ms, 0 blanks).

## A chapter page can be 20MB

Every page of Kingdom (WAN) ch.886, fetched directly: twenty at 1.3-2.4MB
and **page 20 at 21,386,176 bytes** (7659x5500). `web/backend`'s image
cap was 16MB, so `net.read_bytes` raised "response body over the size
cap", the proxy answered 404, and the chapter had a hole in its last
page with nothing in the log to say why. The cap is 32MB, the wall clock
25s, and a size drop now names the size.

## A debrid stream keeps its info_hash and is not a torrent

`streams._prepare_with_debrid` hands back `kind="direct"` with a plain
HTTPS URL and **keeps `info_hash` for identity** - its own docstring
says so. So anything deciding "is this served out of the piece store"
must read `kind`/`engine`, never the hash: a guard that read the hash
sent every debrid play down the slow resume path, and his log says
`debrid: on - releases it has cached play over HTTPS`.

## Cinemeta takes one genre per catalog, and "anime" is one of them

`discover._KIND_TYPES` maps anime to the **series** content type, and what
makes the anime section anime is asking for `genre=Anime` - the
distinction exists only server-side (see `_video_catalog_urls`). So
"anime AND romance" cannot be asked for at all.

Asking `genre=Romance` on the series catalog and labelling the answer
Anime is what the code did, and it is wrong in the way that is hardest to
see: measured 4 September 2026 on the Anime page's Romance tick, **50
rows, every one labelled Anime**, headed by Off Campus, My Life with the
Walter Boys and Grey's Anatomy.

The fix is to ask the anime catalog and apply the wanted genre to the
**rows** (`local_genre` in `discover_video`), whose `genres` are real. One
page of 49 holds few of any one genre - Romance answered 1 - so a bounded
walk of further pages follows, and it needs a wall-clock budget of its
own: unbounded it took **17.8s**, at 4s it returns 14 Romance anime and
stops. A Cinemeta page is 0.3-10s depending on whether its CDN holds it,
so any loop over pages must be timed, not counted.

## An MP4 seat is exact now, and the index band is the container's (5 September 2026)

The follow-up above is done. `torrent_engine._mp4_find_moov` walks the
top-level atoms from the head (ftyp, then an mdat whose 64-bit size says
where a tail moov starts - his Obsession release: `moov` at
5,314,433,909, 6,784,467 bytes, ten tracks), `_mp4_parse_moov` reads the
first video track's stts/stss/stsc/stsz/stco tables, and
`_mp4_seat_for` answers the byte of the last sync sample at or before
the seat. Validated against ffprobe's packet positions on a 217MB test
file in both layouts: 10 of 10 timestamps equal the keyframe's `pos`.
`seat_resolvable` is the same tri-state for MP4 as for Matroska (None
while the moov's header is not on disk), and `_index_pieces` wants the
whole moov at the index's priority - **the 4MB tail band never covered a
6.78MB moov**, which is why an MP4 open blocked on pieces nothing had
prioritised.

**Found on the way: `_apply_windows` read a name no line ever bound.**
`for index, piece in enumerate(reversed(tail))` - `tail` was never
assigned, in the committed file too; the NameError landed in the
function's outer `except Exception: pass`, so the index deadlines and
the resume band's deadlines after it had never once been applied. Both
bands still arrived, on priority alone. Proved with `ast` (the name is
in no Store and no argument list), fixed by binding `tail` to the index
band. When a measured ordering "does nothing", check the function's
names before its numbers.

## A race lane is judged by its rate, not its first byte (5 September 2026)

`prepare_fastest` used to play whichever lane completed a first piece
first. His Obsession trace: an 11,451-seeder lane at 2.0-2.6MB/s won
three seconds ahead of a 390-seeder lane at 3.4-4.3MB/s, on a 3.1MB/s
film, and stalled. A lane now reports `torrent_engine.payload_rate` at
its first byte against `_playable_rate` (the chosen file's size over the
runtime the player passes, `runtime_s`, times PLAYABLE_RATE_MARGIN 1.5).
Fast enough wins at once; too slow is held as *provisional* for
RACE_SETTLE_S (3s) while a better lane may replace it, and plays if none
does. A debrid answer outranks any provisional lane. Without a size or a
runtime the threshold is zero and the first byte wins as before. Every
decision is one `race:` line in the log. Harnessed with mocked lanes
(scratch `race_harness.py`): fast-second beats slow-first at 1.2s, a
healthy first lane wins at 0.4s with no settle paid, a lone slow lane
is kept.

## The engine stream handed mpv a false end-of-file (5 September 2026)

His "seeking on the swarm path ... not pressing any buttons to play each
time". `_serve` ends a response on purpose when a piece does not arrive
inside PIECE_WAIT_S, expecting the reader to reopen. urllib answers a
body cut short with b"" and no exception (measured: 100 bytes declared,
10 sent -> b'0123456789', b'', b''), and `_EngineStream.read` reopened
only on an exception - so a tidily ended response reached mpv as EOF,
and under `keep-open=yes` mpv paused on its last frame until he pressed
play. The read now reopens from its offset on any empty read short of
the file's end (REOPEN_SILENCE_S bounds a dead swarm; a 404 is a real
stop); measured against a server that ends every response after 10
bytes, 1024 bytes came back identical over 104 reopens. Two locks in
the player behind it: `_ensure_playing_after_seat` lifts a pause mpv
took by itself while a seat was owed (never one the viewer pressed, and
never when the viewer was paused when they seeked - `_paused_at_seek`),
and `_seek_absolute` asks `torrent_engine.seat_on_disk` so a jump
*backwards* into never-fetched pieces takes a seat too.

## The cached debrid row leads its group (5 September 2026)

`_default_pick_key` sorts `debrid_cached` after `arabic` and before the
seeders, `_promote_seeded_head` leaves a cached head alone, and partials
are flagged from the library already in memory (`debrid.known_cached`,
no request) and ranked with the season term - they were ranked without
it, so a wrong-season row could lead a partial the player then started
on. The hand pick and the race's debrid lane are unchanged.

## Placeholder-aware covers, and what the census found (5 September 2026)

`server._placeholder_reason` rejects a fetched candidate that is named
like a stand-in, is not an image, is under COVER_MIN_EDGE (80px) on a
side, or is byte-identical to another title's accepted cover; the chain
then continues to the catalogue and the log says why. Measured first
over his six sites (browse and search rows, `cover_census.py`): 3asq 21
rows, TeamX 57, Lava Scans 82, SWAT 60, Mangalek 30, Azora 70 - no
repeated cover URL, no duplicated bytes, no placeholder-named file -
none of the *sites* does it. **The catalogue does.** Photographed on the
frozen build the same day: his Manga page drew Hunter X Hunter's card
as MangaDex's "You can read this at MANGADEX" picture, filed by
MangaDex as the title's cover art - 512x807, portrait, 369 distinct
colours, an ordinary title to the API - taken because the site's own
cover was a thin 250x350. No rule but its picture tells it from a real
cover - and not its bytes either: the proxy serves a re-encoding out
of its cache (59,480 bytes for the 148,640-byte CDN file), so a byte
hash never fired. A 16x16 average hash (`server._ahash`) is identical
across the three size variants and 72 bits from the nearest of 300 real
cached pictures; the two renditions seen (512x807 on the CDN, 600x642
in his cache, 110 bits apart) are seeded in
`server.KNOWN_PLACEHOLDER_AHASH`, hashes the duplicate rule proves later
are kept in `cover_placeholders.json`, and the chain now asks MangaDex
and AniList as two candidates so a refused MangaDex cover falls to
AniList's rather than back to the thin file. Lava Scans serves four
covers at 160-190px (real, and `thin` handles them) and Azora lists 33
rows with no art at all, which the chain already fills.

## A reading sweep answers with the rows it has (5 September 2026)

His report: *"the grid loading in reading pages on other device is super
super slow"*. Measured cold from his six sites: browse 180 rows 2.9s,
probe 0.8s, **classify 150 titles 53.2s** (22 by 8s, 56 by 20s) - the
MangaDex throttle (`_MIN_REQUEST_GAP` 0.35s, one lock) caps it at three
titles a second whatever `MEDIUM_WORKERS` says, and
`reading_sites_by_medium_all` returned nothing until every title had a
verdict. On the frozen build the cold Manga page's first batch never
came inside 70s. Every visit fired two sweeps (`liveBrowse` and the
first `moreOnScroll` pull) and the undisposed pages kept firing more.

Now one sweep runs at a time (`_SWEEP_INFLIGHT`; a second caller waits
for the running one), it returns at `CLASSIFY_BUDGET_S` (6s) with the
titles that have a medium while the rest keep classifying into the
cache, `_classify` asks MangaDex once per title however many sweeps
overlap (`_CLASSIFY_INFLIGHT`), and `server._more` answers `pending` so
app.js keeps pulling instead of calling an empty batch dry. Measured
after: first Manga batch at **8.6s** cold, 16 cards by 30s, and the log
says `reading sweep: 16 of 149 titles have a medium inside 6s; 133 still
classifying`.

## The anime search's second witness is Cinemeta's own meta (5 September 2026)

AniList answered 403 all evening, and `_anime_confirmed` had just been
changed to empty the section on that - which was "the Kingdom Anime is
not showing at all when searching". Cinemeta's search rows carry no
genres, but each row's meta does (`tt2404499`: Animation, Japan; the
Korean, American and 1994 Kingdoms none of it), so `_anime_by_meta` asks
`stremio.fetch_meta_cached` for every row at once, keeps `looks_anime`
rows, and waits `ANIME_META_WAIT` (5s: cold CDN misses answered in
3.7-6.0s, warm ones 0.5s, the disk cache 7ms). Only when that too has
nothing is the section empty. On the frozen build: `Cinemeta's meta kept
1 of 12 rows (12 answered inside 5s)` and the Anime section shows the
2012 Kingdom while AniList still refuses.

## A pull does not browse again, and a fresh install starts warm (6 September 2026)

His report the morning after the sweep learned to answer early: *"the
loading of the grids in the reading pages is super slow in the other
device!"*. Two costs a cold device still paid. Every pull re-ran the
six-site browse and the probe before waiting on a verdict (2.9s here,
the slow half on a slow connection): the browsed rows are kept for
`SWEEP_ROWS_TTL_S` (90s) and a pull they can still answer pays only
`CLASSIFY_PULL_BUDGET_S` (3s). And every verdict was paid from nothing:
the 936 title -> medium/genre verdicts this machine had collected from
the same six sites ship as `helpers/reading_seed` (a Python module, so
no spec change; regenerate, never edit) and are read under
`reading_meta.json` - the file wins, only unknown titles are asked.
`mangadex._MIN_REQUEST_GAP` is 0.25s (four a second, a fifth under the
documented five). When the cache already answers at least as many
titles as are being asked, the first budget is
`CLASSIFY_KNOWN_BUDGET_S` (1.5s) - measured, the seeded first sweep
knew 137 of 178 titles and still waited 6s for the rest.

Measured on the frozen build, cold copy (no reading cache, no
verdicts): first Manga batch **25 rows** at 8.6s with the 6s budget
(the night before: 3 rows), then 3s pulls with no browse - `149 of
178`, `161`, `174` - and a full grid on screen at 12s.

## A reading genre tick answers early too (6 September 2026)

His report: *"when I apply the filter in the other device it takes ages
to load the grid in the watch and read pages"*. Measured through
`server.answer` on a cold copy: `/api/genre?name=Romance&reading=1`
**23.6s**, and on a warm copy the continuation past the cache
(`/api/more` for `genre:Romance:1:all`) **17.6s** - `reading_genre_sites`
browsed the six sites again and classified every title before answering
a row. It shares the medium sweep's browse (`_browsed_rows`, kept 90s)
and budget (`_classify_pairs`, the same verdict the medium sweep reads)
now, `server._genre`/`_more_browse` answer `pending`, and app.js
`pullGenre` keeps walking while that is above zero
(GENRE_PENDING_BUDGET_MS) instead of calling an empty batch dry. After:
4.7s cold for the first page, 0.01s for the continuations, and 21
Romance rows on screen 12s after the tick on a cold Manga page. The
video genre pages are Cinemeta's own speed (1-5s a batch here) and are
untouched.

## A chapter with no pages says why, and is not marked read (6 September 2026)

Found by the aggressive reader pass: two of ten chapters opened a reader
that showed nothing and said nothing. Lava Scans lists its **paid
chapters** in the same list as the free ones (the "30" in a row's title
is the coin price, "مجاني" marks a free one) plus an "احدث فصل" ("latest
chapter") placeholder row, and answers **200 with no `<img>`** for any of
them. `chapter_source.chapter_pages` now says why when it has no pages
(`reason`: `locked` when the page carries purchase wording - "buy",
"purchase", the Arabic for coins - which measured present on both locked
pages and absent from the free chapter 211 of the same title; `empty`
otherwise; `unreachable` when the fetch failed), `backend.pages` logs
`chapter has no pages: host=... label=... reason=...`, and app.js
`openChapter` draws the reason with an "Open on the site" button and
**skips the read mark** - the pass had marked c174 and c214 read on two
blank readers. Photographed on the frozen build: row 173 of The Holy
Power Of Modern Medicine shows the message; row 168 reads and marks.

## The in-app download asks the service first, over four connections (7 September 2026)

His asks, in order that day: *"the downloading takes so long and many
times it does not download the ep, I want it to be like Stremio, it
somehow opens the browser"*, then *"the issue is the SPEED ... purely
on the internet speed"*, then *"retrieve the only in app download, and
make it as super fast as possible, cancel the browser download!"*. The
browser hand-off built for the first two (2-7 September: a direct link
opened in the system browser, then the engine's own URL served
patiently under `dl=1`) was **removed at his word** - the details
dialog's button, the player panel's, their bridges, and the engine's
browser-reader mode - and nothing references it now.

What was measured before the fix, source tree, copy of his data, Attack
on Titan S1E4: the queue **failed in 4s** - "Nothing could be
downloaded for this". The race's debrid lane wins with a direct HTTPS
link and keeps the hash for identity only, and `_run_video` then asked
the engine for a torrent it had never added. With a key in Settings
that is what most of his downloads met - the "many times it does not
download". And the speeds:

    a plain HTTPS file (proof.ovh.net)        7.9 MB/s   one stream
    the swarm, Attack on Titan S1E4, 28 peers 15.5 MB/s  peak, 0.4 in the first 10s
    Real-Debrid's CDN, the same episode       21.1 MB/s
    Real-Debrid's CDN, a second series S2E3   16.8 MB/s

`debrid.cached_hashes` called 4 of Attack on Titan's 30 releases held
and 0 of the second series' 16 while the service served every one at once, so
anything that asked the cache check first fell to the swarm.

`downloads._run_video` now asks the service for the best candidates
outright (`debrid.fetch_url`: the same addMagnet -> selectFiles -> link
as a play, but queued/downloading is polled up to FETCH_BUDGET_S with
the percentage in the job's detail line, and the torrent stays in the
account so a fetch that outran the budget is found ready next time),
and pulls the link over HTTP_WORKERS ranged connections into a
preallocated file in HTTP_PART_BYTES parts (`_fetch_ranged`), each part
retried on its own and the whole ones kept on the job so a pause
resumes where it stood. Only then the swarm, and the swarm is read in
order (`torrent_engine.sequential`) because with every piece at one
priority the head arrived last. A direct answer from the race is pulled
the same way. After, the same episode: **done in 34s, 499MB at
14.7MB/s overall with peaks of 25MB/s** on four connections. Not
exercised: the service's waiting branch - it held every release tried.

## A stalled swarm asks the service again, then the next release (7 September 2026)

His queue file that morning: two Attack on Titan episodes "paused" at 16%
and 10% with `0.0 MB/s - 6 peers`, which is what he called a failed
download. Nothing in `_run_video`'s progress loop ever gave up on a
swarm, and nothing in `debrid.fetch_url` said why the service had not
answered - every `None` it returned was silent.

Now `downloads._run_video` keeps `moving_since`: a swarm under
`SWARM_STALL_RATE` (60KB/s) for `SWARM_STALL_S` (90s) logs `download:
<hash> under 60KB/s for 90s at N% - looking elsewhere`, asks the service
once more with a 60s budget (a fetch that outran `SERVICE_BUDGET_S` may
have finished there since - the torrent stays in the account), and
otherwise re-runs `prepare_fastest` over the candidates it has not tried
(`tried`, up to `SWARM_SWITCHES` = 3 switches), logging `download:
switched to <hash>`. **The stalled torrent is released only once the
replacement is in hand**: after the re-ask's pull has delivered, or
after the race has returned another hash - a pull that fails leaves the
job on the swarm it had, not on a released torrent. `SERVICE_TRIES` is 4.

Harnessed (`h_stall.py`, mocked engine/race/service, `SWARM_STALL_S`
2s): the re-ask's link is pulled and A released after `pull_done`; with
no link the second race is given the candidates without A, returns B,
and A is released after B is in hand, the file coming from B; a link
whose pull fails keeps A through the failure and then switches. Each
resolved 3.2-3.5s after the loop began. `pause_all`, `resume_all` and
`cancel_all` touch only queued/running, paused, and queued/running/
paused rows respectively, and write the states to disk.

`debrid.fetch_url` names every `None` now: `not asked - no key` /
`cooling down`, `refused before (451)`, `selectFiles answered nothing`,
`info answered nothing`, `downloaded but no link`, `unrestrict answered
nothing`, each with the HTTP status or `budget spent`. The first such
line the frozen build wrote read `info answered nothing (HTTP None)`,
which was the 150s budget running out on a torrent the service was
still downloading - hence `_none_reason`.

On the frozen build (1.10.278, a copy of his data): Attack on Titan
S01E04 at the dialog's new **1080p** pick - Download pressed 17:49:17,
sources at 17:49:19.6, `debrid fetch: a6856c0c ready after 0s`, the
page's redraw on the finished row at 17:49:40; 209,688,402 bytes over
four connections, 14.3MB/s on the row while it ran. Kingdom (WAN) 883
at the chapter dialog's **Up to 900 px wide**: 21 pages, every one 900
wide, JPEG, a 9.3MB .cbz, about 35s. **Not exercised live**: a real
stall on the frozen build - a swarm cannot be starved on demand; the
harness is the proof of that path. Seen on the way and left alone: a
job cancelled during the service's poll runs on to the swarm for a few
seconds (`pick_file` at 17:53:55 for a job cancelled at 17:53:09) before
the loop's first check releases it - `_cancelled` is read between
candidates and at the loop's head, as before this change.

## A press is noticed where the worker stands; the queue runs top to bottom (7 September 2026)

His asks, in the evening: *"fix the cancelled job running on to the
swarm"*, then *"make the downloads latest on the bottom, so if I
download from ep1 to ep5 then 1 will be at top and load first! also
when I resume all make sure to start from the top ep 1"*.

**The cancel.** Cancel and Pause flip the row's state and put the id
in a set; the worker read that set between service candidates, after a
pull and at the top of each progress tick - and nowhere between the
service step and the swarm step. Measured before the fix
(`h_cancel.py`, the real `fetch_url` over a mocked `_api` answering
"downloading" for ever, the real `prepare_fastest` over a mocked lane,
a 5s service budget standing in for the 150s one): a Cancel 0.5s into
the service poll was honoured **4.02s** later, after the race had run,
the winner had been opened in the engine (`download_whole`,
`sequential`) and "Connecting to peers..." had been written onto the
cancelled row; a Cancel 0.5s into the race, 2.50s later with the
winner opened; a Pause the same as the Cancel. On the frozen build the
night before: `pick_file` at 17:53:55 for a Cancel at 17:53:09.

Now `_run_video` has `halted()` (cancelled or paused), read after
`find_streams`, after the service pass, after the race and after the
stall block's re-ask and re-race, and handed to both long waits as
`should_stop`: `debrid.fetch_url` asks it once a poll (`FETCH_POLL_S`)
and returns None with `the job was cancelled or paused; left to finish
there`; `streams.prepare_fastest` asks it every 100ms, and True ends
the race with no winner and every started lane let go (`race: stopped
by the caller after Ns; N lane(s) let go` - the lanes still inside
`prepare` hand theirs back through `_judge`, as after a timeout). A
race that has already answered when the press is read is `let_go`: a
cancel releases the torrent, a pause keeps it and remembers the pack
the way the progress loop does. `_update` drops `detail` and
`progress` on a row no longer queued or running unless the write
carries a state, so the row keeps the text it had at the press; a
paused row still takes its `parts`, which the resume reads.

Measured after: the Cancel in the service poll honoured in **0.11s**,
no race, nothing in the engine, no write; the Cancel in the race at
the next 100ms tick, winner never opened, the lanes' torrents released
at once and again when the lanes finished; the Pause 0.11s. A Cancel
during `find_streams` still waits for the search (up to 40s, no hook
there) and then stops before the service. Frozen build, S04E02 resumed
into the service's poll and cancelled: the redraw at 18:29:59.177, the
poll's own line 0.25s later, nothing in the following fifty seconds,
the row reading "Cancelled · Real-Debrid is fetching it...".

**The order.** `list_jobs` reversed the file, so the page read newest
first while the worker (`_next_queued`, file order) ran the oldest;
it is file order now, oldest at the top, newest at the bottom. And
Resume All resumed one job at a time through `resume()`, which wakes
the worker on the first job touched - the worker takes the first
*queued* job at that instant, so with the list newest first, Resume
All on E01-E05 started E05 while the rest were still being marked
(`h_order.py` records the old wake order as e5, e4, e3, e2).
`_resume_many` queues every matching paused job under the lock and
wakes the worker once; its first look finds the oldest. Frozen build:
a range E01-E04 queued reads E01, E02, E03, E04 at the bottom of the
list with E01 running; Pause All at E02 52%, Resume All, and the
worker took the top-most paused row - his older S04E03, above the
range - not E04.

## The slow pages, measured and answered as they arrive (7 September 2026)

His report: *"fix the searching, genre and the cast pages takes too long
to load!"* Measured in-process on the source tree with every HTTP
request timed by host (`h_slow.py`, a wrapper over `net.urlopen` /
`read_text` / `read_bytes`), against his log:

    /api/search?q=kingdom        5.94s   every fast source in by 1.1s; the route
                                         waited on Cinemeta's movie search (4.62s,
                                         one CDN miss), 3asq (4.69s) and a
                                         mangalik timeout (4.50s). His log: 6.0s, 4.4s.
    /api/genre?name=Mystery     18.67s   series and movies in at once; the anime
                                         kind walked eight Cinemeta pages that timed
                                         out at 4s, one erroring at 9.9s, then the
                                         same over genre=Animation. His log: 12.6s,
                                         continuations 9.2s and 13.4s.
    /api/cast?name=...           0.40s   TMDB, two requests; the wait he sees is
                                         the sixty covers after the draw.
    24 cast covers, cold          1.19s at 4 warm workers, 0.49s at 12

**A search is a job, answered with what is in.** `server._search_job`
keeps one set of futures per query for `SEARCH_JOB_TTL_S`; the first
answer waits `SEARCH_FIRST_WAIT_S` (1.5s) and says how many sources
are still running (`pending`), and app.js `pullSearch` asks again with
`more=1` every 650ms until none are, slotting each late section in by
its `order` (`mergeSections`) - never at the end. Every source is still
waited for, only not on screen: the race that once answered 22, 10, 16
rows is not back. Measured after: the first answer at 1.51s with 28
rows, the reading section on the second pull, 45-57 rows by 7s. Frozen
build: 1.5s (`web route slow` still names it - the threshold is 1s).

**A video genre answers with the kinds that are in.** `_genre_video`
waits `GENRE_FIRST_WAIT_S` (2s) on its three kinds and keeps a kind
still running in `_GENRE_LATE`; `_more_browse` hands the late rows over
on the page's next pull (`_genre_late_rows`, with how far the walk read
so the cursor moves - handed over at the old cursor, the catalogue
filter's walk saw its cursor stand still and stopped after one chunk,
his "only loads one more chunk of cards then stops"), and starts no
new batch while one is running - the anime walk is at most one in
flight. The walk itself is bounded whole, first page included
(`discover.LOCAL_GENRE_TOTAL_S` 12s; the walk's own 4s budget started
after a first page on VIDEO_TIMEOUT's 20s). Measured after: the first
answer 2.03s with 99 rows and `pending=1`, the anime rows landing at
+8.0s with the cursor 50 -> 200. `moreOnScroll` and `pullGenre` pull on
a 700ms timer while `pending` is above zero instead of on the scroll or
at once - asking again immediately was a busy loop.

**The cover warm is eight workers** (`backend._WARM_WORKERS`, from
four): 1.19s -> about 0.6s for a cast page's first screenful, the
scanlation hosts being what keeps it from twelve.

## A schedule click looks the title up bounded, under every name (7 September 2026)

His picture: "Wanmei Shijie" opened from the Schedule on "This entry
has no matched title", after a long "Looking this title up...".
Measured: Cinemeta's series search answered *Perfect World* for the
romaji in 2.6s - and the 0.8 similarity bar cannot see that with no
English name to compare against; the anime kind then spent 4.4s on its
meta wait (`ANIME_META_WAIT`, AniList refusing) for nothing; a second
search hit a CDN miss at 11s. `details._resolve_id_worker` now asks the
series catalog only (its rows are the anime kind's, confirmed - the id
is the same), bounds each query at `LOOKUP_STEP_S` (4s) with one
`LOOKUP_RETRY_S` (10s) pass on the first name (a query that answered in
0.1s one minute was lost to the 4s bound the next), and matches a row
against every name the entry carries: the calendar rows keep AniList's
english/romaji/native **and synonyms** (`titles`, `_UPCOMING_QUERY`) -
"Perfect World" is a synonym on a donghua with no English title field
- and they travel with the click into the transient entry
(`alt_titles`). Measured: Slime 0.62s, Kaiju No. 8 0.11s, Frieren
13.84s on a miss then the retry, "Wanmei Shijie" + "Perfect World"
0.40s -> tt14986786. The cached calendar carries `titles` only from its
next AniList fetch.

**A release time that has passed is looked up again from Home.** The
Qt tracker refreshed schedules on its own visits and the web Home
never did, so his Reacher banner read "Countdown: any moment now" for
as long as nobody opened the tracker. `server._refresh_stale_schedules`
runs on every Home draw over the rows it drew, `release_schedule.
needs_refresh` deciding (the same test as the tracker's), at most once
per entry per `SCHEDULE_REASK_S` (10 min); the worker writes
`next_release` through `storage.update_entry` and `changes.bump`s so
every page redraws (rule 13). Harnessed with `fetch` mocked: the
stored time replaced and the bump seen within 0.1s, the entry not
asked twice. A first draw of his library queued eight lookups (seven
manga at MangaDex's pace, one series).

**An empty answer keeps the old record.** On the frozen build's first
pass those eight lookups came back empty (AniList refusing, MangaDex
answering nothing for the estimate) and the worker wrote `None` over
`next_release` the way the tracker's refresh does - eight entries lost
their "Expected: ..." line in one Home draw, on a copy. The worker now
writes the record only when a source answered with a time, stamps
`next_release_checked_at` either way, and bumps only on a change; a
passed date kept reads "any moment now" until a source answers, and
needs_refresh asks again at SCHEDULE_REASK_S's pace. The tracker's own
visit still wipes as before.

## A genre tick answers from the index, and a reading tick never waits (8 September 2026)

His report, the morning after the progressive genre route landed:
*"when I select some filter in the watch or read pages, it loads but
super super slow fix that!"*. His own log of that night: four Romance
ticks on the Anime page at **2.0s each** with no rows, and after each
one the page's scroll top-up walking Cinemeta thirty rows a batch at
1-6s a batch on his line, through 781 anime rows over fifty seconds -
while every one of those rows had come with its genres and nothing
kept them. `discover_cache.json` holds the first page of each video
kind (30 rows) and nothing deeper.

**Watch.** `helpers/catalog_index` keeps every catalogue row
`discover_video` fetches, by kind, with its genres - browse pages,
scroll top-ups, and every page of a genre walk, whole (`_remember`),
not only the rows that matched. It is bounded at `MAX_ROWS` (4000) a
kind and written through `storage.save` at most every `WRITE_GAP_S`,
and at exit. `server._genre_video` answers the wanted genre's rows out
of it first (`GENRE_INDEX_LIMIT` 200, newest first), waits only 50ms on
the Cinemeta walk when the index gave `GENRE_INDEX_ENOUGH` (12) rows,
and asks Cinemeta for **the page's kind alone** - the Anime page's tick
used to fetch series and movies too and drop them in `_tab_rows`. The
walk still runs behind the answer as `pending` and warms the index as
it goes. A fresh install starts with `helpers/catalog_seed` (Cinemeta's
first ten pages of anime, series and movie, 499/498/494 rows, 357KB,
17ms to import; regenerate with the test skill's
`make_catalog_seed.py`), the oldest layer under what the machine
fetches itself.

Measured in-process on a copy of his data (`h_index.py`, `h_seed.py`):
the cold tick with no index 2.01s and 0 rows; after one tick's walk the
index held 449 anime rows and Comedy - never ticked - answered **100
rows in 0.06s**; Romance 29 rows in 0.05s (32 with the seed). With the
seed alone, an empty data directory: anime Romance 32 rows 0.05s, anime
Comedy 100 in 0.06s, series Crime 100 in 0.06s, movies Romance 48 in
0.05s, all-kinds Mystery 173 in 0.06s; series Sport had under 12 in the
seed and took the walk's 1.25s as before.

**Read.** The reading tick blocked twice over. Measured on a copy with
nothing on disk but the seed: the first answer took **7.84s** - the
six-site browse, the probe and the classification budget all inside
the request - and every pull after it blocked `CLASSIFY_KNOWN_BUDGET_S`
(1.5s) to hand over about one fresh row, nineteen rows at 22.8s,
because the verdicts arrive at MangaDex's pace whatever the request
does. Now `server._genre` draws what the disk has (`reading_genre_
cached`) and starts `reading_genre_sites` on a thread
(`_start_reading_sweep`, one per genre, not again inside
`RESWEEP_GAP_S`), and every pull reads `discover.reading_genre_now` -
the last browse's rows against the verdicts in memory, no network, no
wait - with `pending` held at 1 while the sweep runs and at the
sweep's own count after. Measured after: the empty copy answers in
0.01s, its pulls in 0-10ms, and the browse's thirteen Romance rows land
at +4.2s, the rest as they are classified; the Manga page on a copy of
his data 35 rows at 0.02s and six more at +5.7s with every pull under
10ms. What did not change: MangaDex's pace (`_MIN_REQUEST_GAP` 0.25s,
four a second), which is the ceiling on how fast a title this machine
has never seen gets its verdict.

**Measured again on his real data the same morning** - the copies above
were of the Claude package's stale shadow (rules/testing.md, "The
desktop app's %APPDATA% is not his"): his real `reading_meta.json` holds
**1,828** verdicts, not 936, and his real `discover_cache.json` 3,884
rows, not 652. `helpers/reading_seed` is regenerated from the real file
(`make_reading_seed.py`, 1,828 titles, 194KB), and on a true copy of
his data the Manga page's Romance tick answers **120 rows in 0.04s**
from the caches alone, no sweep needed. The video ticks are unchanged by
this (the index and its seed do not read his data).

**On the frozen build (1.10.285, a true copy of his data, 2578x1398)**:
the Anime page's Romance tick photographed 0.4s after the click reads
"32 of 92" with two full rows of Romance cards and their covers, the
same picture at 1.5s and 10s (the walk still warms the index behind it,
but the page already has more than GENRE_WANT and stops pulling); no
`web route slow` line for `/api/genre`, where his own log the night
before had 2.0s. The Manga page's Romance tick at 0.4s reads "121 of
226" with the first row's covers in, no sweep started (the caches
answered 120 rows and nothing was unknown), the second row's covers by
12s. Screenshots `r_04/r_15/r_100.png` and `m_04/m_120.png` in the
session's scratchpad.

## An anime row's genres are IMDb's three, so AniList's are added (21 September 2026)

His report: *"when I select a filter in the anime page like Romance, it
shows only few of the anime not all romance! and the loading ... takes
ages"*. Both halves were the source, not the walk. Cinemeta's genres are
IMDb's - three at most, "Animation" always one - so of 13 well-known
romance anime Cinemeta's meta tags **6** Romance (Toradora!, Horimiya,
Kaguya-sama, Kimi ni Todoke are "Animation / Comedy / Drama"). His index
held 1,505 anime rows and 94 said Romance; the catalogue walk that pages
past them found 2 new titles in 38s, because there were none to find.

`helpers/anime_genres` adds AniList's genres by **exact normalised
title** from a shipped table (`anime_genre_seed`, its top 2,000 anime,
TV-shaped only, mapped onto WATCH_GENRES; regenerate with the test
skill's `make_anime_genre_seed.py`). One function, `merged(row)`, at
the three places a row's genres are read: `catalog_index.rows_for`,
discover_video's walk filter, and `server._row_genres` (the card's own
`pgenres`, which the page filters on - `ROW_GENRES` is 10 so an
appended genre is not cut). Measured: Romance 94 -> 357, Mystery 52 ->
155, Sport 16 -> 42; on the frozen build the tick drew "201 of 230" in
3s and scrolling reached 355 within a second, all tagged Romance.
**No live AniList refresh, on purpose**: its limit is the network's,
and a 40-request burst risks the hour of 403s that takes the airing
schedule with it. Series and movie rows are untouched.

## Series, Movies and Read ticks, the same evening (21 September 2026)

*"the anime page now loads fast and good, but the series and movies and
read pages are not!"* Measured per route on the frozen build:

- **Series/Movies walked one Cinemeta page at a time.** Romance series:
  48 rows, then 50 every ~3s (249 in 30s); movies waited 14.5s on one
  CDN miss. `server._genre_video` asks `VIDEO_GENRE_PAGES` (4) pages at
  once for those kinds: 199 at 86ms, 876 by 1.9s (series).
- **Reading ticks had verdicts but no rows.** 211 titles were known
  Romance and 35 could be drawn - a card needs its site URL, and a
  browse's rows lived 90s. `helpers/reading_index` keeps every browsed
  row (seeded from discover_cache.json). **A site browse is its front
  wall only** - asking for 720 rows returned the same 196 - so
  `manga_sites.browse_site_page` reads page N, its address found per site
  once a session (3asq `page/{n}/`, TeamX and Lava `?page={n}`, Azora
  `series?page={n}`; Mangalek 403s, SWAT is an API) and
  `discover.reading_deep_browse` walks pages 2-12 three at a time.
  `_get_answered` was how a probe got past `_read` counting a 404 as a host
  failure; `_read` no longer does (5 November 2026, below).
- **The continuation compared against `skip`**, which grows by every
  batch handed over, duplicates included (682 against a page of 44), so
  the cache was never read again after the first pulls. It compares
  against `have` now. And a straggler left classifying held
  `sweep_pending()` at 1, so nothing gated on pending ever started.

After: Read Romance 43 -> 130 in 40s on a cold copy, the next tick 123
rows in 28ms; Manhwa photographed "118 of 271", Series "201 of 231".

## A cast chip's page is fetched before the chip is pressed (8 September 2026)

His follow-up the same morning: *"also the genre and cast pages are
loading slow"*. Measured on the frozen build from the Breaking Bad
details page: the **genre** chip drew `route=genre?name=Crime ms=78,
rows=200` (his own log of the night before: 1,458ms for Romance and
12,630ms for Mystery on 1.10.283) - the catalogue index above is what
answers it, nothing more was needed. The **cast** chip drew `route=cast
?name=Bryan Cranston ms=665, rows=60` after a page reading only
"looking..." (photographed at 0.5s): `people.filmography` paid TMDB's
`search/person` and `combined_credits` serially on the click (0.1-0.6s
each here, in-process 0.47-0.85s per name), and the in-memory cache died
with the session. Now `details._fill_cast_buttons` hands its chips'
names to `people.prefetch` as the page opens (lookup_pool, one job a
name, `_INFLIGHT` so never twice), and every filmography fetched is
kept in `people_cache.json` for `_DISK_TTL_S` (a week; 120 names at
most). Harnessed (`h_people.py`): three chips in memory 0.80s after the
page opened (6 requests), the click 0.003s and no request, the next
session's answer 0.008s from disk, an expired entry fetched again.
Discover's and the search page's faces are not prefetched (twenty a
page, two requests each); their click still costs the two requests.
On the frozen build, from the "Together" details page: `people:
prefetched Dave Franco: 59 titles` 1.1s after the page opened, and the
chip's press drew `route=cast?name=Dave Franco, ms=12, rows=59`: at
0.5s every card's title, year and rating is on screen with the cover
boxes still empty (`cast2_05.png`), at 2s every cover of the first two
rows is in (`cast2_20.png`) - the pictures are TMDB's CDN through the
proxy and were never the route's wait. `people_cache.json` 57KB on disk
after it.

## Resume on the newest chapter asks the site first (1 October 2026)

His report: Home's Resume re-opened the last chapter read while a newer
one was up, and only the list page showed it. `web_pages._continue` read
only the list on disk (`backend.chapters`: fresh, then any age) and no
path from the ring ever asked a site. Measured on a copy: Kingdom (WAN)
read to 888 with 889 on 3asq; six of eight lists 96-623h old, five 2-4
chapters behind. Now, **only when the list says he is on its newest
chapter** (anywhere else the next one is already in it), the ring puts
up "Checking for New Chapters..." and runs the details page's own
`list_chapters(refresh=True)` on `submit_watched`, then opens whatever
is next on the refreshed list. A list read in the last `RECHECK_GAP_S`
(120s) is trusted. Live checks 0.61-3.97s over his eight titles; frozen
build: 1.97s, the reader on chapter 889.

## Two works of one name: a title is never an identity (2 October 2026)

His report: *"when I tried to watch series what women want, it shows me
the movie and in my friends device the movie showed him the series
ep"*. One 2000 film and three series carry that name. Three places
matched by title, and each had to be closed on its own:

- **`web_pages._find`** (every card click) matched a history row by
  title within the Watch side, and Series and Movie are both Watch:
  whichever work was in history won every click of that name
  (harnessed, 4 of 4 clicks both ways). It takes the card's `imdb` now:
  an IMDb hit first, and a title hit never across a different id or the
  film/series line. Control: his 53 library and history titles resolve
  exactly as before.
- **`server._marked_progress` / `_saved_twin`** - the card's number and
  its saved twin - did the same, so the film's card read the series'
  S01E03. Same rule.
- **`artwork._tmdb_id`'s fallback searched the movie list for every
  kind.** The find loop was `for kind, field in ...`, overwriting the
  caller's `kind`; `find/tt26915551` answers nothing, so the series got
  movie 3981 (Mel Gibson) as its backdrop and logo. With that fixed, the
  fallback met TMDB's one tv show of the name (Malaysian, no IMDb id),
  so an exact-name fallback after an id miss must link back to that id
  (`_linked_imdb`); a franchise prefix (TYBW) is taken as before.
  `_recheck_kind` drops art cached that way, once per id per install.

Left alone, said out loud: `server._saved_titles` (the card's "saved"
tint) is still by title, so a saved series tints a same-named film's
card. Fixing it means app.js comparing ids.

## The banner names the latest chapter, and a released "next" is dropped (3 November 2026)

His ask: *"under the logo in the banner make it says the Manhwa and the last
Ch number released, also apply this to Kingdom and all readings, why is
Kingdom saying next ch 889???????"*. Kingdom's record said 889, estimated for
19 October, with 890 read and 893 on 3asq. MangaDex now answers nothing for
it, and "an empty answer keeps the old record" (7 September, above) kept it
for ever. That rule is right for a date that is late and wrong for a number
already out, so `release_schedule.spent` hides such a record on every surface
and the Home refresh drops it.

The number comes from the stored chapter list (`chapter_source.latest_number`,
under 6ms a banner), kept current by `server._refresh_chapter_lists`: once per
title per CACHE_TTL_S from a Home draw, and only a new number redraws. His
eight lists were up to 528h old and five chapters behind, three never fetched.

**Found because that refresh would have run it:** `_page_urls` compared hosts
exactly, his olympustaff entries are filed under `www.` and its paginator
links without it, so every refresh replaced a whole list with the first page:
Survival Story 305 -> 41. Compared without `www.` now: 308, Great Mage 278,
Beginning After the End 260, World After the End 258, Swordmaster 219.

**The genres beside the medium are the details page's, MangaDex's** (his
follow-up: *"also add the generes IF IT HAS like Kingdom and One piece"*). A
saved reading entry never stores any, so `_bullets`' read of `entry["genres"]`
found nothing; `backend._reading_genres` reads `discover.cached_genres`, and
`server._refresh_reading_genres` asks behind the draw for a title with no
record, once a session. Five of his eight have an answer on no live lookup:
The Eternal Supreme, Survival Story, World After the End and Swordmaster's
Youngest Son answer nothing, so the banner stays "Manhwa". The Beginning After
The End also answers nothing now, but keeps the five tags already on record:
an empty reply never wipes a verdict. Novels are not asked; MangaDex would
answer for a manga of the same name.

**A reading banner has no next chapter at all** (his word the same evening:
*"I do not want you to show the Next Chapter AT ALL in the banners"*). Neither
the number nor its Expected/Countdown line; `backend.schedule_lines` answers
nothing for a reading kind. Video banners keep their Expected line, and the
hover and the tracker still read the record, which is why `spent` stays.

## A resume opens at the seat, and the seat is where he stopped (3 November 2026)

His report: *"when I cont watching anything it takes ages to take me to
the point I stopped in in the player while that it plays from the
start!!!!!!"*, then *"make it always play at the moment the user stopped
on that series or anime or movie when he presses continue!!!!"*.

Photographed on the frozen build (Brooklyn Nine-Nine S05E13, 7:21, swarm):
first frame at 14.2s from 0:00 with its subtitles, "Resumed From 7:21" at
48s; a second run 65s. His log: 87s and 17.6s of head on 26 and 31 October.
`player_resume_latency_patch` opened from the head whenever the seat's band
was not proven on disk, on a 30 August measurement that mpv at a missing
seat blocks and falls back. That was before `atomic://`. Measured on it
(`ab.py`: real engine, real libmpv, one throttled local seeder, cold), time
to a picture at 7:21, 5MB/s:

    mkv  2MB pieces   head first 30.0s   at the seat  8.0s
    mkv 16MB pieces   head first 45.1s   at the seat 19.9s, control 21.4s
    mp4 16MB pieces   head first 45.7s   at the seat 20.4s

and at the seat no position below it was ever reported, 1s per wall second
after, across both containers, both piece sizes, 1.5MB/s and 5MB/s. So every
resume opens with `start=`; a stalled seat waits while bytes arrive and then
walks to the next source with the seat kept, never to the head.

The head-first path and its seat poll (`_load_from_head`, `_begin_seat_poll`,
`_seat_data_ready`, `_seat_blind`, `_arm_head_watchdog`) were removed at his
word the same day (rule 11): proved unreachable by walking the live closures
from what `_patch` installs.

**The rest of the wait was the head window.** The torrent is
`sequential_download`, whose picker takes anything wanted from the front of
the file, so unwatched head at priority 4 was served ahead of the seat band
at 7: index in at 2.9s and 7.5MB, seat piece at 8.0s and 32MB. While a seat
is owed the window is the urgent band only, the header is 4MB rather than two
pieces (32MB on his packs), and the seat's own pieces are wanted before the
rest of the band: **4.1-4.6s and 14.8-15.3s** for the same two mkv rows.
What did not help, so it is not re-tried: `request_queue_time` 1 instead of
3 (8.1s against a 6.2s control). On 16MB pieces the floor is three whole
pieces - a 16MB piece cannot be read before it is complete.

**Where he stopped was not what was saved, three ways.** `close_player` set
`_closing` and then called `_save_position`, which returns on `_closing`, so
the save at the stop has never run: stopped 4.0s after a periodic save, 4.00s
lost. Nothing under `RESUME_MIN_S` (30s) was saved or resumed, so leaving at
0:25 meant 0:00; it is 1s. And the head playback overwrote the seat: the
record read 441.48, then 30.82 and 35.83, so a stop inside those ten seconds
lost 7:21 for good. `_store_position` refuses a position short of an owed
seat.

**And a title off the list lost its place altogether.** Records were filed
under the saved uuid with nothing else on them, so removing a title orphaned
them: 38 records across 10 titles on his data, and Bleach: TYBW at 21:54 of
S04E10 opened S04E01 at 0:00. `imdb_id` is on the record now (`_same_work`).
The 38 old ones carry nothing to link them by and are left alone; such a title
opens the episode History names, from its start.

On the frozen build, a copy of his data, cold, press to picture at the seat:
Brooklyn Nine-Nine S05E13 at 7:21 over the swarm **16.0s** and 29.0s (48s and
65s before; 45s on a remembered source crawling at 0.09MB/s, which the
watchdog walked away from at 12s), a 54GB film at 1:30:17 **11.6s**, a direct
debrid link 5.5s. `seat: landed at` names it in his log: asked and landed
agreed to 0.1s on every run. Not exercised on the frozen build: a torrent .mp4
(the race took an .mkv lane; proven on the harness only), and a source that
cannot seek.

A harness trap from this pass: `lt.create_torrent` makes a hybrid v1+v2
torrent and `ti.info_hash()` then answers the truncated v2 hash, which is
the 29 August read_piece timeout again. `flags=v1_only` for a test seeder.


## MangaDar is its REST API, and a search names the medium (5 November 2026)

His ask: *"add this website as manga and manhwa and manhua source"*, and
*"Manga and Manhwa and Manhua and Novels each has its row!"*.

**MangaDar** (`wp-json/mangadar/v1`, keyless) fits none of the four engines,
so it is gated by host (`manga_sites._is_mangadar`) in search, browse, page
browse, `fetch_manga_details` and `_site_chapters`, and no other shape is ever
tried against it. A row's `type.slug` is the medium outright, so
`discover.teach_media` files it without asking MangaDex; "Other" (nobody knew)
is the one verdict it overrules. Page urls are signed and expire, so they are
asked for on each open. `light-novel` rows are left out. Measured: search
0.12-0.46s, browse 59 rows 0.51s, Kingdom's 939 chapters 0.43s, 20 pages 0.15s.

**A 404 is not a refusal.** `_read` counted any failed request against the
host, and a search a site has no rows for walks on through the other engines'
guesses: two 404s on `/wp-admin/admin-ajax.php` and the host answered nothing
for ten minutes. One "one piece" put TeamX, SWAT and Lava Scans on the list,
and the next "kingdom" drew MangaDar alone. 400/404/405/410 no longer count;
403, 429, 5xx and transport errors still do, so Mangalek and Azora still go on
it. `net.note_host_failure` now logs the moment a host goes on the list, which
is what found this: nothing had ever said so.

**The search's rows.** `server._with_medium` files the reading rows by
`discover.mediums_for`: the verdicts held (22 of 32 rows on six real queries)
at once, the rest asked under `SEARCH_MEDIUM_WAIT_S` (they took 0-1.48s). A
title no catalogue can name reads his own library if that says Manhwa or
Manhua ("Manga" says nothing: a search used to save every row as Manga), and
otherwise goes under "Other Readings" rather than a medium it may not be: 601
of 2,433 stored verdicts are "Other". Reading rows reach the page 1.5-4s in.

**A reading card opens the site it names** (5 November 2026). His report: Black
Clover *"only showing few chapters ... in the Mangadar site it has 392"*.
3asq files it as two listings, 18 and 30 chapters, and MangaDar has 399 rows
(392 numbered, plus extras). `web_pages._find` matched a reading card by title
against his History row, which pointed at 3asq, so MangaDar's card opened 3asq's
18. It takes the card's url now and a different address is not a match; marks
are kept by title, so they follow. A 3asq card still lists what 3asq has, and that is his decision, the same
day: a short list stays on its own site rather than switching to a fuller one.

**A faster reading search was built, measured and reverted at his word, the same
day** (*"revert the changes it takes long time like before"*). Accepting a known
engine's empty answer, not asking non-serving sites, ending the first answer when
the reading rows were in, and opening connections on a press of the field took the
sites' part from 1.6-5.4s to about 0.7s by the route's own clock, 1.1-2.0s (one
3.4s) on the frozen build. On his machine it read no faster. So the route's number
is not what he sees: find out what he is watching before trying this again.

## "Finished" is libtorrent's word, not the file system's (14 November 2026)

His friend's log: a press at 17:40 on a Prison Break .mp4 "takes him to the
end of the ep". Two pieces near the seat were given up on, the source walk
then logged `race: 33b033eb won (on disk)` - only a `local_file` stream says
that - and mpv, opened on the cache file at 1131.8s, read zeros (`Invalid NAL
unit size (0 > ...)`) and logged `seat: landed at 2527.9s`. `finished_file_
path` had passed a part-fetched file on `_fully_written`, whose NTFS allocation
test allows 2% missing and measured wrong both ways (`h_sparse.py`: 0.39% for a
complete file before the cache flushed, 100% with a 7MB hole after). On the
real engine with one 2MB piece of 120 missing it said True. `_file_pieces_
verified` now asks the torrent's handle while it is in the session and the
saved resume data's `have_pieces` otherwise; neither on hand is "not
finished". `_fully_written` was removed at his word the same day (rule 11);
its measurements are in `_file_pieces_verified`'s docstring.

**The player's Completed row and seek-strip band read the disk, not the
window.** `status.progress` is the share of the *wanted* pieces, and while
streaming only the window is wanted, so it read 0% -> 1.1% -> 25% -> 10%
while 85% of the file was on disk (69 rises and 23 drops in one 50s run).
`torrent_engine.on_disk` gives the playing file's whole pieces on disk
(per-block counting fell twice in a run) and how far one unbroken run reaches
from the playhead; the band is the larger of that and mpv's
`demuxer-cache-time` (64MiB at most - his "only ~2 mins ahead"), byte to time
in proportion to the file. 0.07ms a read.

## An outside subtitle is timed against the file's own tracks (17 November 2026)

His report: *"the episode I am in now seems to be not loading the subtitles
correctly ... I mean the Arabic"*. Silicon Valley S04E08 on the MAX WEB-DL
(TURG): the Arabic was clean UTF-8 and the right episode, and every line came
**50.2s late**. Measured against the English SDH muxed into the same file: 139
of 537 lines within 0.35s as loaded, 490 at -50.2s, both halves agreeing. The
episode's other two Arabic files: -46.2s (MOROSE), and no single shift at all
(OSN, a different cut).

`helpers/sub_sync` measures each fresh outside subtitle against the playing
file's own text tracks (every track in one file shares its clock, whatever the
language) and the player sets Delay from it, with a toast; a shift that does
not stand out (share under half, or a runner-up over 60%) is not applied and
says "This Subtitle Is Timed for Another Version". A delay already set for the
same pick on that episode is kept, and a hand edit while measuring wins.

**The reference is the Cues index, not the clusters.** mkvmerge writes a cue
point for every subtitle block, so `mkv_subs.cue_starts` reads every line's
start in about 20ms from 133KB at the file's tail, which the engine fetches
before playback - a cluster walk of a file still arriving stops at its first
hole. **The SeekHead can be two hops**: that file's first SeekHead (17 bytes)
names only a second one at the tail, which names the Cues.
`torrent_engine._matroska_layout` does not follow the hop, so resolve_start
answers None for such a file - left alone, said here.

**One OpenSubtitles file arrives twice** - the Stremio addon and the site,
two urls, one `/file/<id>` - so his S04E08 listed three Arabic files six
times. `subtitles.row_identity` is the file id; `_rank` folds by it and the
remembered pick matches by it.

Not covered: debrid and direct links (no file on this disk), most .mp4s and
anything without a text track, and a steady drift (a frame-rate mismatch),
which is rejected rather than half-fixed.

## The swarm was not slow; the deadlines were (23 November 2026)

His screenshot: Mythic Quest S02E05 (GLHF, 2.09GB, needs 1.47MB/s) on
"Buffering..." with 5 peers at 523KB/s, and his log waiting 18-29s per
piece. Measured on his release, real engine, a separate cache: the same
swarm gave **13-27MB/s** with no window (`download_whole`) and
**0.44-1.15MB/s** streaming. A bare libtorrent session with the engine's
window shape and 1s re-aim ran 6-10MB/s, so it was not the window. What
the piece queue showed: the blocked piece at 124 of 125 blocks, its last
block requested from a peer at 1-2KB/s for 10-20s while another sent
500-700KB/s. libtorrent re-asks a late piece's busy blocks from a faster
peer, and `_apply_windows` cleared and re-set every deadline each second
(and `wait_for`/`await_start` re-set theirs every 100ms/50ms), so no piece
was ever late. `_Torrent._set_deadline` sets once; `_apply_deadlines`
clears only when a deadline points at a piece no longer wanted (a seek -
the 25 August reason for clearing).

The evidence, honestly: never clearing at all, two alternated pairs,
first byte 63.5s/39.5s -> 6.5s/0.5s and 66MB/24MB -> 132MB/132MB served in
90s. The shipped change against the old behaviour, mpv-like reader (64MiB
readahead, playhead at 1.47MB/s), nine runs: mid-play frozen old 76/0/0%,
new 56/0/0/0/0/0%. Swarm variance is as large as the effect; read new
numbers against a control.

**The ~60s opening cliff was wanting nothing for a moment.** Seen on both
sides of that A/B (old 67.9/66.6s, new 65.4/62.5s): the seat's piece at
priority 7 requested from nobody, two peers left, both choking us, the rest
back at 66-71s - libtorrent's `min_reconnect_time`, 60s. Sampled every
0.25s from add(): one sample with no missing piece wanted, and 0.3s later
the seed sending 1.9MB/s was gone; that run had no picture in 100s. While a
resume is pending the window is the urgent band (1-4 pieces) and its scan
for a missing piece is capped at four windows, so a seat band already on
disk left a window of pieces this machine had. `_Torrent._keep_interested`
keeps KEEP_INTERESTED_PIECES (2) missing pieces wanted. Five alternated
pairs: old 3 zero-wanted samples and 1 run with no picture in 100s, new 0
and 0; 8MB at 37.8/37.3/45.3/22.3s/never against 21.8/27.6/47.1/28.1/23.1s.
The opening was still 15-25s to the first MB on this swarm; see the next
section for what it was spent on.

Tried and dropped: `max_out_request_queue` 96 (the one fast seed carried
250-450 queued blocks) - picture 62.5/30.6/1.3s against 2.6/12.6/34.8s
without it, no difference. Not built: switching sources mid-play on a slow
rate. On this release the swarm was never the limit, so a switch would
have walked away from a 27MB/s source.

## A resume's opening fetches four pieces, not six to fourteen (24 November 2026)

His ask after the above: *"fix the 15-25 sec first MB too"*. Split on the
same release, live: a peer at 0.5s, a first unchoke at 1-2s, and then the
swarm's rate (0.1-1.5MB/s, five real peers) spent on pieces nobody reads. A
resume opening needs the header, the Cues and the seat's piece - on GLHF's
2MB pieces that is 0, 1023, 1024 and 321. What was fetched instead, three
ways:

- **The header band walked.** `_apply_windows` skips pieces already on disk
  so a window is never idle, and that skip moved the header read past the
  header: pieces 1 to 9 fetched at priority 7 beside the Cues in one live
  run (seat armed at 53s). While a seat is owed, a window inside the header
  now stops at its end.
- **The header was 4MB by assumption** - three pieces here, while the file's
  first Cluster starts inside piece 0. `_resume_header_last` walks the top
  level of the Segment piece by piece to the first Cluster (Judas' Black
  Clover: 4.1MB of attached fonts, followed in full; the old 4MB cut them).
- **The tail was 4MB by assumption** - the Cues are the last 515KB here,
  32-621KB on all 26 Matroska files in this machine's cache. The index band
  is now the lowest SeekHead position in the file's second half to the end
  (`_mkv_tail_start`), and before the head is on disk the last 1MB.

The live swarm moved too much to compare variants (one run 13.9s, the next
53s with the same code), so the A/B is one local seeder at a fixed rate
(`local_ab.py`: the real engine, the real .torrent, his cached copy of the
file as the seed), three alternated pairs each:

    1.0MB/s   old 14.6 15.0 15.1s   new 9.6 9.6 9.6s    6 pieces -> 4
    0.5MB/s   old 27.1 25.1 23.1s   new 16.0 15.6 16.0s

What is left is the four pieces at whatever the swarm gives - that is
the floor (about 7MB, so ~7s at 1MB/s and ~14s at 0.5MB/s) while a piece
must be whole before it can be read.

## Film collections are TMDB's, and a film has a watched mark now (9 December 2026)

His ask: a Collections tab on Movies ("Movies as to be watched as series,
like Harry Potter, Guardians of the Galaxy"), with the started ones and their
progress on Home. `helpers/film_collections` is the whole of it. TMDB calls
these collections: a film's record carries `belongs_to_collection`, and
`/collection/{id}` lists the films **out of order** (Harry Potter's came back
with Goblet of Fire third) - sorted by release date here. 0.1-0.2s a request
with the bundled key.

**TMDB has no "every collection" call**, and its daily id export is names
only. So `helpers/collection_seed` ships the collections behind the 1,000
most-voted films (259 collections, 833 films, 80KB; 71s to build on eight
workers - regenerate with the test skill's `make_collection_seed.py`).
`collections.json` sits over it: a collection opened with a copy older than
a week is fetched again behind the page (a new sequel), and a film he opened
that no known collection holds is looked up (`find` + the film's record, at
most LEARN_PER_DRAW a Home draw) - on his data that learned Fate/stay night:
Heaven's Feel, Demon Slayer and Top Gun on the first draw.

**A film had no watched mark at all** - the player ticks an episode at
WATCHED_FRACTION and a film has none, so it left only a `history.touch`. It
now writes `history.FILM_KEY` at the same threshold
(player_watch_threshold_patch), the collection page's tick writes it by
hand, and a saved film whose status is Completed counts. Films watched
before that day carry none of these and read unwatched until ticked.

**Progress is Home's alone, and Home needs a film watched** (his picture the
same day: Home's row full of "0 of 3 watched" for collections he had only
opened a film of). **Superseded 12 December 2026: Home is saved collections
only** - *"why is the hobbit collection is on my home page? it is not even
saved!"*, after watching An Unexpected Journey put The Hobbit beside the
Middle-earth franchise he had saved. `continuing()` (Home's row and the
banner's `current_films`) walks `saved()` alone. The Collections tab, Discover's row and the search show no
progress at all. A collection's genres are those at least half its films
carry and its rating is vote-weighted (`genres`, `rating`) - TMDB's
collection answer has every film's `genre_ids` and `vote_average`, so the
seed carries them and the tab gets the catalogue's own Filter and Sort.

**Franchises are a hand-written seed, and a film may be in several** (10
December 2026: *"add a larger collections like Marvel and all of their movies
and the order to watch, it is ok for one movie to be on several collections
like Spiderman"*). TMDB has no franchise object, and its MCU keyword (180547)
lists 81 films of which 38 are features - One-Shots, making-ofs, Groot shorts
and a podcast are the rest; there is no keyword at all for the Wizarding World
or the Conjuring. So `helpers/franchise_seed` is 15 franchises, 172 places,
ids `f-<key>`, films and order written in the test skill's
`make_franchise_seed.py` and every other field fetched (3-9s; it prints each
resolved title). A franchise is never date-sorted or re-listed; opening an old
copy re-asks only its unreleased or incomplete films (`_refresh_franchise`,
0.5s for the MCU), into `franchise_films`, laid over the seed. A film counts
toward every collection holding it (`_film_collections`); the details sheet
shows each, and the banner takes one slide per run of films - the
collection furthest in, a collection whose touched films are already covered
adds none (MCU marathon: one slide, not four). A franchise name never repeats
a TMDB collection's short name ("Spider-Man: All Films", not "Spider-Man").

## What sits under a title, and a search that answers at the fast sources' pace (9 December 2026)

`helpers/related` fills the details page's sheet (server `_more_like`): the
film's collection, TMDB's recommendations (`/{movie|tv}/{id}/recommendations`,
then `/similar`; each row asked for its `external_ids` so a card opens by IMDb
id - 1.5-2.3s for 20, so they are prefetched as the page opens and kept a week
in `related_cache.json`), and the catalogue rows sharing the most genres. An
anime's suggestions are only titles AniList files (`anime_genres.extra`):
Frieren's row opened on Rick and Morty and Gravity Falls on IMDb's genres
alone. A reading title's rows are the reading index filtered by
`discover.cached_medium` (cache only - thousands of rows) and shared genres.

The search's first answer waited `SEARCH_FIRST_WAIT_S` on every source, and his
six reading sites take 0.8-2.7s (Lava Scans 1.5-2.1s on every query, nearly
always empty) while Cinemeta's three searches and the cast answer in
0.08-0.25s: 1.5s of "searching..." on nine queries in ten. The first answer now
waits for `SEARCH_FAST` (Anime, Series, Movies, Cast) plus a 0.15s grace, a
`more` pull returns on the first source to land (FIRST_COMPLETED, held at most
2.5s), and app.js re-pulls at once: first answer 0.3-0.5s on fifteen queries,
every later section on screen within ~10ms of its source finishing. The rest
is the sources: a Cinemeta CDN miss (2.7-4.6s) and Anime's meta confirmation
(up to 5.4s when AniList refuses). Fifteen queries, misspellings included,
had the wanted title first; "does not show the results wanted" did not
reproduce here.

**A new `/api/` route name must be checked against `answer()` first.** The
sheet's route was first called `more`, and `answer()` matched it ahead of the
`more` that every catalogue page asks for its next batch - so for one build
every watch and read page stopped at its first screen (his report: "why are
all watch and read pages not loading any more cards"). It is `related` now.
Measured on the frozen build, headless Edge scrolling the real pages: Movies
151 -> 534, Series 179 -> 533, Anime 150 -> 447 cards over four scrolls. A
control on the code before that day showed Manga 40 -> 48 and Manhwa 58 -> 73
and then nothing further, exactly as with the fix - that plateau is older
and separate. `grep -n 'if route == "<name>"' web/server.py` before naming one.

## A finished title marks itself Completed (10 December 2026)

His ask: *"when a watchable or readable is finished make it mark it as
completed automatically!"*. Every tick goes through `history.set_watched`,
which hands it to `helpers/auto_complete` on the lookup pool. A film is
finished when watched; a series or anime when its newest aired episode
(season 1 up) is ticked **and** Cinemeta's stored meta says Ended (400 of
his 1,002 metas carry a status: 326 Ended, 74 Continuing) - a show still
airing is only caught up; manga/manhwa/manhua when the newest chapter on the
stored list is ticked **and** MangaDex says `completed`
(`mangadex.publication_status`, the strict title match). Novels are not
asked (MangaDex would answer for a comic of the same name). Saved entries
only; never rewrites an existing Completed. Harnessed on a copy with
MangaDex stubbed: film, B99's last episode (the one before it did nothing),
Black Clover's newest (Continuing, unchanged), Survival Story ongoing vs
completed vs not the last chapter, an unsaved title. Not measured live: how
many of his manhwa MangaDex can match at all.

## Anime or series is one answer, helpers/anime_kind (11 December 2026)

His asks: *"why are the anime not showing as a row in the search??"*, *"when
I save an anime it is coming as series!!!!!"*, then *"why is Castelvania a
series and not an anime? ... apply to all pages"*. Measured first:

- **AniList's search is by whole words.** "haik" (typed on the way to
  Haikyuu!!) answers `[]`, so `_anime_confirmed` dropped every row and the
  section never drew; Haikyuu!! sat under Series and was saved as Series.
- **Cinemeta's genre=Anime catalogue is not anime.** His index's anime bucket
  held The Simpsons, Family Guy, Rick and Morty, South Park and Arcane (39
  animated rows naming no Japan) and 175 rows with no Animation genre at all
  (Business Proposal, The Newsroom). Its series catalogue holds Frieren.
- **Animation + Japan was too narrow**: Castlevania (US), Link Click (CN),
  Lookism (KR).

The rule: animated **and** (Japan, or AniList lists the exact title, or TMDB
tags one of `ANIME_KEYWORDS` - "anime inspired" is on Castlevania and Avatar,
"donghua"/"aeni"/"based on manhua|manhwa|web novel" on the Chinese and Korean
ones, and none of them on The Simpsons, Rick and Morty, Family Guy, Arcane,
Invincible, BoJack, Masha, Pingu or Larva Island), or an animated spin-off
whose name before the colon is a title this module itself decided is anime
(Castlevania: Nocturne). The spin-off rule may **not** use AniList's list:
AniList holds "Star Wars" and "Transformers" for their Japanese entries, and
the first build made The Clone Wars anime. "anime inspired" also brings
Teen Titans, RWBY, She-Ra, Voltron and The Boondocks - accepted, it is the
class Castlevania is in.

`helpers/anime_kind_seed` is the verdict for 2,154 animated catalogue rows
(1,453 by Japan, 12 by AniList, 40 by TMDB keyword, 8 spin-offs, 610 not;
regenerate with the test skill's `make_anime_kind_seed.py`); anything else is
learned on the lookup pool into `anime_kind.json`. `fit(rows, kind)` is applied
in `discover_video`, `catalog_index.rows_for`, `server._cached_browse` /
`_discover` / `_browse`; `kind_of` in `server._row`, the details page and the
save; `retype_saved` on every Home and Saved draw; `stremio.looks_anime` asks
it first; people's cast rows ask it by title. `artwork.tmdb_id` answers
`(None, None)`, a truthy tuple, for a title TMDB does not hold - check the
parts. A row neither Cinemeta nor TMDB knows (Haikyû!! Riku Tai Kû) stays
where its catalogue put it.

## A collection's next film is past the furthest watched, and its status can be his (12 December 2026)

His report: *"why is the home banner showing the 1st on the collection, I did
not even watch it, I skipped it on purpose!!!!"*. Middle-earth in story order
opens on The War of the Rohirrim; he started at film 2, and `state()`'s "next"
was the first unwatched released film, so film 1 for ever - on the banner, the
Home card, Saved and the collection page, which all read `state()`. "Next" is
now the first unwatched released film **after the furthest watched**; with
nothing watched, film 1. Past the last released film reads Completed whatever
was skipped. Measured on his data: Middle-earth next Rohirrim -> The
Desolation of Smaug; synthetic {F1} -> F2, {F3} of four -> Completed.

A saved collection's status was read off its films and could not be set.
`film_collections.set_status` stores one beside `saved` (`status`), for Select
mode's Change Status (`/api/saved_status?sub=collections`) and the row's
right-click menu (`web_pages._collection_menu`: the five statuses and a red
Remove, `unsave`/`resave` keeping its place for the undo). `saved_status`
honours it and moves it only as a title's moves: Plan to Watch -> Watching
once a film is watched, Watching/Plan to Watch -> Completed past the last.

## Outside subtitles are measured against the file, and the fitting rows lead (13 December 2026)

His reports: Arabic early/late with no auto delay (Family Guy S13E09), then
"why is only Opensubtitles 7 timed correctly?? on the Hobbit!", then "auto pick
also list first! both!". What is in place, all in `sub_sync`/`player`:

- **A link is measured where it is.** `remote_file.RangeFile` reads a debrid
  link's head and index by ranged GETs (2-4 requests, under 650KB); mpv's path
  for one is `atomicd://<base64>` (`player_seekable_stream_patch.decode_direct_uri`).
  His log of 11-13 December: 18 of 29 outside subtitles had gone unmeasured as
  "no file on this disk". MP4 text tracks come from `mp4_subs` (788/788 lines
  equal to ffprobe's). `sub_sync.reference_lines` is cached for a link or a
  finished file.
- **One delay, or parts.** `measure()` scores line overlap plus start agreement
  and returns `synced` (one delay), `segments` (a monotone piecewise retime -
  a broadcast's ad breaks, a theatrical file on an extended cut) or
  `other-cut`. Ground truth on the Hobbit (shared translations across cuts):
  80-93% of retimed lines land within 0.5s; the rest are where the English has
  nothing (Orc speech) and at part edges. A row made for the cut beats any
  retime, which is why the next point exists.
- **The voice.** `speech_sync` (pure Python - numpy is not in the build)
  corrects when the file's own English is itself off from speech: FG S13E09's
  English leads the voices by ~0.5s. Once per file, not on a torrent still
  arriving.
- **The fit pass.** After the search, the Arabic rows are downloaded and judged
  by `sub_sync.fit` (peaks + agreement, 0.03s a row against measure()'s
  0.5-0.8s, same verdict on 27 of 28 Hobbit rows; the 28th, a trailer, is
  refused by the span test). Names do not tell: Hobbit row 5 is named EXTENDED
  and is theatrical-timed, row 10 "Bluray-2160p" is extended-timed. Fitting
  rows are listed first and numbered from 1, the best is auto-picked unless a
  hand pick, Off, an on muxed track, an AI translation or a browsed file stands.
- **SubDL counts downloads per day** and answers 429 with Retry-After to the
  next midnight UTC (a test pass exhausted it). `subtitles.fetch` keeps every
  file per session and remembers a 429 per host; the fit pass asks SubDL for 3
  rows at most and never after a refusal. Do not widen that without a quota
  measurement.

## Skip times: three databases at once, and the file's chapters refuse a lone one (19 December 2026)

His report: *"the intro detection seems not correct"* on Studio Apartment, Good
Lighting, Angel Included. S01E01. Measured on his cached EMBER file (chapters
Intro 0-126 / Main EP 126-1325 / ED / PV): AniSkip's only submission put the
opening at 200.97-290.97 (Towa and Shintaro's first conversation), TheIntroDB
filed the ending credits 1324.95-1421 as the "intro", IntroDB had nothing, and
the episode has **no opening song** - 0:00-2:06 is a spoken prologue under the
staff credits. AniSkip was asked first and alone, so nothing could contradict it.

`skiptimes._ask_all` now asks AniSkip (MAL id), **TheIntroDB**
(`api.theintrodb.org/v2/media`, TMDB numbering - answers "Failed to resolve
episode mapping" rather than a wrong episode where Cinemeta's numbers differ) and
**IntroDB** (`api.introdb.app/segments`, IMDb numbering, has `no_intro`) in
parallel; both new ones are keyless, IMDb-keyed, 0.2-0.4s, and cover live action.
`_merge` marks an interval two sources overlap on (`sources`); `player._on_skips`
refuses a lone-source interval lying mostly inside a chapter that names no
section, in a file that names its sections. An opening past 85% of the runtime is
the credits (`OPENING_MAX_POSITION`). Agreement where they are right: JJK S01E03
op 191.7 / 192.2 / 192.0s, Demon Slayer S01E05 44.2 / 45.4 / 44.6s. The old
`api.theintrodb.com` host is dead and gone from the code.

Found on the way: `mal_id` took **"Jujutsu Kaisen PV"** (2018 promo, MAL 38777)
as season 1 because it aired first, so every JJK season-1 episode asked AniSkip
about a trailer. Promo titles (PV/CM/Trailer/Teaser/Promo) are skipped now.
Frozen build, a copy of his data: `skip offer: ed 1325.0-1415.0 [chapters]
(refused as story: op 201.0-291.0 [aniskip])`.

**Two databases agreeing can be one bad number twice** (the same evening: *"why
is family guy ep skipped only half of the intro?"*). S14E01 was offered 0-19.2;
its frames say 0-31. IntroDB's Family Guy rows are one machine upload (seasons
13-15 stamped within 11s, 32 of 54 at 15.1-15.3, about half the real length) and
TheIntroDB repeats them where nobody corrected it. Six more episodes checked by
frame were all mid-dance at 15.2. `skiptimes.snap_to_chapters` ends an opening
where the file's chapter it starts with ends (chapter under 100s, at most 20s
added: S03E16's first chapter runs 286s over a 31s opening), and for a file with
no chapters `season_length` takes the length two or more neighbours agree on,
only when IntroDB's row is from such an upload. Sixteen episodes of fifteen other
shows unchanged. TheIntroDB allows 30 requests per 10s; a test burst that passes
it reads as "no neighbours". The log's `chapter markers` line carries times now.
Frozen build: pressed at about 0:06, landed on the first shot after the title card.

## SubSource is a source, and SubtitleCat answers again (20 December 2026)

His report: I Parry Everything had Arabic from SubDL alone, and SubDL had spent
its downloads for the day (429 until midnight UTC). OpenSubtitles holds Arabic for
episodes 11 and 12, AnimeTosho's 86 release pages none, SubSource all 12.

- **SubSource** (`subtitles._subsource`, key in Settings, free: 60 requests a
  minute, 1,800 an hour, 7,200 a day). One entry per season, every episode's rows together, so the
  episode is read from the release names; a zip of a season is opened at the
  episode wanted (`_member_for`, the row's `want`). Checked live: each pack's
  episode has the same lines as the single file for it. Rows imported from
  Subscene have no file count. Where a season has its own entry, S02E10 is never
  the "tenth ever" (Breaking Bad S02E03 is). One Piece is one entry of 20 pages:
  8 are read and the list is kept 10 minutes. **A test that asks for twelve
  episodes at once passes 60 a minute**, and reads as "no rows".
- **SubtitleCat had matched nothing** since its page went from a table to
  `<span>Arabic</span> ... id="download_ar"`. A result "translated from Arabic" or
  "Aragonese" (its mislabel) has a person's Arabic as its `-orig.srt`. It ranks
  last now, and a machine translation never leads a person's among rows that fit,
  except the one the episode was last watched with (`_sub_kept_id`): the record does not
  say whether that was his pick.
- `subtitles.search` logs a source that raises. Two had died there in silence.

## TheSubtitleDB is a source, with no key (29 December 2026)

*"the damn subdl had no more credits, find me another site that has Arabic
subtitles for the anime I am watching"*. `subtitles._thesubtitledb`
(api.thesubtitledb.org): 500 downloads an hour per address, 0.3s an answer, Arabic
for 13 of Yozakura's 51 episodes and for most of his library. It ranks ahead of
SubDL so the fit pass spends SubDL last.

- **Nothing but SubDL had Arabic for Yozakura S01E21-24.** Asked and empty: subf2m,
  gestdown, AnimeTosho's Erai-raws, VARYG and ToonsHub releases (no Arabic track in
  season 1). Podnapisi is gone; Wyzie wants a key.
- **Its terms want its credit where a user finds it**: Settings, under the subtitle
  keys (`TSDB_CREDIT`). It stays.
- Its ids are not OpenSubtitles' file numbers (0 of 13), so one file can be listed
  from both. Some rows filed Arabic are French or ruined: `_holds_arabic`.

## A release date is checked by how near it is (25 December 2026)

His ask: *"check the black clover dates of ep release, and make it check for the
date more frequently!!!!"*. The date was right (S2E13, 26 December, the same on
AniList, TVmaze and Cinemeta); the checking was not. A date was trusted for 12h,
nothing was asked except on a Home draw, and `_EPISODES_ASKED` stamped a 5h-old
list "now", so a 6h limit let it reach 11h.

`release_schedule._ttl`: 30 minutes inside two days of the release, 2h inside
eight, 6h otherwise, 12h for reading (an estimate; MangaDex throttles). A time
passed over a day ago is asked hourly, not at every chance.
`server._schedule_watch` looks every 5 minutes whatever page is up; a followed
show's episode list is refetched after an hour, TMDB asked fresh. Only a
different date redraws.

- **AniList and TVmaze disagree on the hour** (14:00 against 09:25 UTC), and
  `fetch` falls to TVmaze whenever AniList refuses. `fallback_for_same_slot`
  keeps AniList's unless TVmaze moves it a day or more.
- **AniList's hour is the TV slot, not Crunchyroll's.** ScreenRant had E13
  streaming at 15:20 UTC, after a 20-minute shift AniList did not carry.
- **TMDB dates episodes nobody has announced**: S2E14-26 weekly from 2 January
  2027, where AniList ends the season at 13. Hidden the same day at his word:
  `stremio._undate_unconfirmed` takes the date off an episode only TMDB dates when
  TVmaze carries the show and lists nothing within a day of it (Black Clover 0 of
  13, Family Guy S25E02-04 0 of 3, A Will Eternal 5 of 5). Off the record, not only
  the row, or the episode would count as aired once the day passed.

**A collection's status set by hand holds until another film is watched** (the same
day: "why cannot I move the collections I am saving to the plan to watch? they are
stuck"). `saved_status` read films already watched as a reason to leave Plan to
Watch, so the pick was stored and overridden in the same moment. The count at the
pick is `status_at` in collections.json.

## An add-on's row is checked for its show, and a skip time for its start (25 December 2026)

*"why is the anime I am watching has wrong timing subtitles"*: the video was
another anime. TorrentsDB files "[Yozakura] Botan Kamiina ..." under Mission:
Yozakura Family's id ("Yozakura" is the group), and it won the race.
`helpers/release_names` compares a release with every name TMDB has for the title.
Over 72 titles and 5,893 rows it dropped 43, 40 of them other shows (the three
wrong ones: two of a Naruto fan re-edit, one Polish My Hero Academia). **The
English title alone cannot be the test**: Bleach TYBW would have lost 122 of 281.

*"the second ep did not show the intro skip!"* Overlapping is not agreeing:
AniSkip's exact 90.0s, 52s late, beat two databases that agreed on the start.
`skiptimes._agreeing`; 7 of 105 episodes changed, all 7 right by their frames.

*"why is S2EP2 has no skip?"* A Disney+ "Intro" chapter starts after the title card
(145-197 of a song at 120-209), and TheIntroDB repeats it. `whole_opening` widens
an anime's 45-75s opening to 90s back from its end, only where the file's own
subtitle lines are quiet but for one title line. **Real short openings exist** (The
World Is Still Beautiful, 70s; Mononoke, 80s): run any change against those.
An episode no source has an opening for (Yozakura S02E03) still has no button.

## Skip times are held against the file itself (27 December 2026)

His ask: *"check the latest uploaded Black Clover ep and why the skip intro is
miss timed, also on the anime I am watching now"*. Two causes, one each.

- **A release's chapters can all be late by the same amount.** EMBER's Mission:
  Yozakura Family marks its opening 78.0-168.0 on S01E11; by its frames it is
  75.0-165.0. `skiptimes.chapter_shift` holds the marks against the picture's
  keyframes in the Matroska index (`mkv_subs.video_keyframes`, no decoding): 0-1 of
  5-6 marks on a keyframe as written, 4-5 with everything 2.96-3.04s earlier. Over
  his cache ten files moved, all Yozakura, and correct ones (DKB E08, Anitsu E11, Black
  Clover E12, A-Rank Party) did not. **Two databases agreed with the late chapters**
  (78-168 on E11), so agreement does not settle this one.
- **TheIntroDB, alone, files Black Clover S02E13's opening at 144.0-228.2**, over
  fifteen spoken lines; it runs 0:00-1:30. `skiptimes.misfiled_opening` moves a lone
  row only when there is talk where it is filed and the file's first 90 seconds hold
  nothing but title cards. Tried from 47 places on every indexed file in the cache,
  it moved nothing but that episode. A file whose tracks all subtitle the song
  (Buzz-Subs) keeps the wrong place.

"Post-Credits Scene" was read as credits and offered Next Episode over the scene
(`player._chapter_words`). Frozen build, a copy of his data: both buttons came up over
the song and landed on the first shot after it.

## A song's own two cuts say when the buttons come (28 December 2026)

*"the skip intro button appeared 3 sec early or so, the next ep is too late!"*
Yozakura S01E13: IntroDB filed the opening at 92-182 (94.01-183.98 by its frames)
and the file's "Credits" chapter is 1352.1 for an ending that starts at 1336.0.

- **A broadcast song is 2157 frames, 89.965s, between two hard cuts**, and a cut is a
  compressed frame several times its neighbours' size. `mkv_subs.frame_sizes` reads
  the sizes from block headers, `skiptimes.song_at` finds the pair near any source's
  start, `player._find_songs` keeps asking while a torrent arrives. Nothing is decoded.
- **Only the exact length counts.** Allowing a frame or two more moved Black Clover
  S02E13's right 1340.2 to 1339.0. The pair with the least talk between it wins, not
  the largest: E07's largest was at 1325.3, still talking.
- Keyframes alone do not do it: 94.01 is not one. Right on E13 and E14 (both songs),
  E07 and E12 (endings); E11's ending is 0.35s late; no pair on the openings of E07,
  E11 and E12, which keep the filed time.
- Not covered: links, .mp4, a file with no text track. A jump straight to the ending
  of a torrent still arriving keeps the old time until the song's end is on disk.

The same episode had no Skip Intro at all before: "Scene 1" is a number, not a name,
and `_on_skips` had refused the opening as inside a story chapter (`_CHAPTER_NUMBERED`).

**A download is kept on disk** (the same evening). His log: Yozakura S01E24's Arabic
came down at 18:38, Atomic was reopened at 18:47, and SubDL refused the same file until
3:00 AM. `subtitle_files/` in the data folder holds what the site sent (30MB, oldest
used goes first) until the episode is marked watched (`forget_files`; a pack until its last
episode, anything unused 14 days), and `fetch` and `cached_text` read it before asking anybody. A SubDL
row naming a run of episodes ("[1 ~ 27] Complete") carries `want` now: it had been
opened at its largest file, and one download serves the whole season. Tested on made-up
zips only (rule 15).

**A refused SubDL row opens its page** (the same night). Nothing but SubDL had
Yozakura S01E24. Its limit is **300 downloads a day per internet address**, not the
key's (subdl.com/api-doc; only a paid key has its own), and its site is behind a
Cloudflare check: never read its pages from the app. A row he clicks opens in his
browser and `helpers/subtitle_inbox` watches Downloads for 10 minutes;
`subtitles.adopt` files what arrives as that row's own. The address Windows keeps
beside a download (`:Zone.Identifier`) says which row it is, and turns away other
sites' files. An automatic pick opens it too since 30
December 2026 (his Next Episode: "I did not press anything"), but only once no person's
translation is loaded, loading or left to try, and once an episode
(`player._open_owed_page`). The API's `subtitlePage` is not
in its documentation: without it the show's season list opens, whose address needs
some word after the id (`/sd1671873` is a 404, `/sd1671873/title` redirects).

**The zip the browser saved goes to the Recycle Bin when the episode is watched** (30
December 2026: "still did not delete it locally"). Only files `subtitle_inbox` took in,
listed in `subtitle_downloads.json`. He had been deleting each by hand while the log said
"kept file(s) deleted", which was only ever Atomic's own copy.
The file mpv is handed (`%TEMP%\atomic-subs-*`) goes the moment mpv has it
(`player._drop_sub_file`), since mpv reads a text subtitle whole; the text stays in
memory for a reload and the sync. At every close `subtitles.drop_watched` deletes the
kept files and zips of every episode History has ticked, by hand or long ago
(`subtitle_episodes.json` says whose each is); an unwatched episode's stay.

## A season's songs are known by their sound (30 December 2026)

*"why is the skip intro did not work?"* Mission: Yozakura Family S02E03, a day old: AniSkip,
TheIntroDB and IntroDB had 0 rows and its chapters are "Scene 1/2/3", so `song_at` had no
start to look near. `helpers/song_match` finds the songs of another episode of the season in
it: opening 24.95-114.95, ending 1215.03-1304.97, both right by the frames. A database's
time always wins; this only fills a kind that has none (`player._listen_for_songs`,
source "sound").

- One bit a sample, the sign of the sound at 500Hz, compared by XOR. The same song reads
  0.87-0.98 across releases, anything else 0.66 at most, over five Family Guy files too.
- The prints are kept (`song_prints.json`), learnt from the episode playing once a
  source has timed it. Before that, an earlier episode still in the cache is read. **With
  neither, there is no button**: the first episode of a season nobody has timed.
- A new ending song in the middle of a season is not heard (S01E01's reads 0.59).
- **`speech_sync._decode` read its file before mpv had closed it**: 114 of 180 runs came
  back short or empty. It ends mpv first now, which the subtitles' voice check gains by too.
- **mpv's own http reader cannot seek a link** here; it read on from the front and called an
  ending 2.4s early. `player_seekable_stream_patch._open_direct` is handed to it. A test
  server on 127.0.0.1 is taken for the torrent engine, not a link (`remote_file._LOOPBACK`),
  which hid that for an hour. Not run on a real debrid link.

## "S02 Part 2 - E08" is S02E20 (30 December 2026)

*"the op is not detected on the ep I am watching!!!"* His Mission: Yozakura Family S02E08
opened on "[Onalrie] ... S02 Part 2 - E08", which is "Mission 47", the eighth episode of the
second half. `_strip_noise` takes "Part 2" out before any number is read, so it matched.

- `indexers.other_part` refuses a part this episode is not in. The parts are the breaks over
  45 days in Cinemeta's own air dates (S2: 1-12, 13-24); no dates, no verdict. Only "Part"
  straight after a stated season counts: "S02E08 The Trial Part 2" is a name. It refused
  Onalrie and Erai-raws rows for E08 and E09. **Not covered**: E20 is still not offered the
  Onalrie file, and a wrong number inside the right half is not caught.
- **Skip times belong to the file, not the episode.** He changed to the right release, whose
  "Intro" is 161-251, and its chapters were never read. `player._forget_skips` runs on every
  new path, and the workers answer to `_skip_run`, so a late one of the last file is dropped.
- A database row refused as story no longer cancels the file's own "Opening" chapter, except
  one at 0:00 (Studio Apartment's "Intro" is talk).
- **The build carries `_internal/rd_token.txt`**, so a test copy with no key in Settings still
  reaches his Real-Debrid account. Hold that file aside for the run, and give the run its own
  TEMP: the video cache is in it and his Atomic may be playing from it.

## Skip times can belong to another version of the episode (1 January 2027)

*"why is there skip intro appearing in the ep I am watching?"* Re:Zero S01E03, which has
no opening: the button covered 162.6-252.8, thirty-three spoken lines. AniSkip's row was
measured on a 2950s file and TheIntroDB puts that episode's credits at 2734s; his file
runs 1507s. Both had timed the Director's Cut, which reuses the episode numbers, so they
agreed and outvoted IntroDB's "no intro" and the file's chapters.

- `skiptimes._other_version` drops a row whose `episodeLength` is over 1.25 times longer or
  shorter than the file (releases of one version: 10% at most over 14 shows; another
  version: about double), and a source's whole answer when it starts the credits that far
  past the end. TheIntroDB and IntroDB give no length, so a shorter version is not told.
- The length is part of `fetch`'s cache key, and `song_match` passes it
  (`mkv_subs.runtime`, off the header): asked without one, an answer was kept unfiltered.
- **Record the answers once and replay them for a before/after**: a second live pass went
  over TheIntroDB's 30 requests per 10s and read as eight changes that were not there.
- Not covered: S01E09, where IntroDB alone files 40-148 over dialogue. Named chapters
  refuse it; a file without them still shows the button.

## Comics are read from two free sources (1 January 2027)

His ask: *"take them from other sources and make them directly readable like the mangas"*.
`helpers/comic_sources`, type "Comic" (own site only, like "Novel": a name lookup at
MangaDex, AniList or TMDB answers for the manga or film of that name).

- **WEBTOON's** official free chapters (72 series, Marvel's 13 first). Its pictures need its
  Referer. **The Internet Archive**: `SERIES`, 30 hand-picked Fawcett and Ace series, out of
  copyright. Sites of scanned new issues are left out on purpose, and no official Arabic
  source that can be read in the app was found; the Arabic ones are links under Sites.
- An issue keeps its own word (`plain`: "Issue 148"), never "Chapter N". Archive addresses
  carry spaces (`_address`). The first open of an issue took 2-7s.
- The classics' covers are fetched 3 at a time behind launch: asked for by the page they
  held all six of its connections and left the Sites tab blank.
- The link cards are the `comicsites` shelf (file `comics.json`); the catalogue's cache is
  `comics_cache.json`.

## A Director's Cut's 12 is not episode 12 (2 January 2027)

*"when I pressed next ep from ep 11 to 12 it played wrong source that spoiled on
me!!!!"* Re:Zero season 1 was re-edited into 13 double episodes, and packs number
them 01-13. 943dbbf0's "Re.Zero S1 (Director's Cut)/[Judas] Re Zero S1 Dc - 12.mkv"
won the race for S01E12 (and for E11 half an hour before): 3010s, the end of the season.

- `indexers.is_directors_cut` ("Shin Henshuu-ban", "DC 12" too) is asked of the
  release and of the file's own folders, in the row filter, the engine's file choice
  and the debrid one. **A pack often holds both versions**, so a name listing the cut
  among several seasons says nothing; the path does. A row keeps them apart in
  `named`, because `title` has the two lines run together.
- Torrentio, S01E12: 18 of 100 rows dropped, all the cut; the six good files of
  mixed packs kept. 26 other episodes of 25 shows: two rows lost, both Evangelion's,
  whose cut keeps the broadcast numbers.
- Not covered: a file of the cut that says so nowhere.

The Arabic rows' numbers were out of order after a change of source (6, 7, 8, 4, 1, 5,
2, 3): `_maybe_start_fit` dropped the last file's order and not its numbers.
