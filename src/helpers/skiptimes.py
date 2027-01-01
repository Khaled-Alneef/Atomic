"""Where an episode's opening, ending and recap are, so the player can
offer to skip them.

Four sources, and they are genuinely different kinds of answer rather
than one with backups:

  * **The release's own chapter markers.** Free, instant, offline, and
    exactly right when present - a lot of fansub mkvs carry chapters
    named "Opening", "OP", "Intro", "Ending", "Preview". mpv exposes
    them as `chapter-list`, so the player reads these itself (see
    player._skips_from_chapters); nothing in this module is needed for
    them.
  * **AniSkip.** A crowd-sourced database keyed by *MyAnimeList* id and
    episode number. Verified live 21 August 2026: Demon Slayer
    (mal 38000) episode 5 answers `op 44.2 -> 134.2` and
    `ed 1290.6 -> 1380.6` in 1.7s. It needs no key.
  * **TheIntroDB** (`api.theintrodb.org/v2/media`, keyless) and
    **IntroDB** (`api.introdb.app/segments`, keyless), both keyed by
    **IMDb id**, so they answer for live action too, which AniSkip
    never could. They are asked beside AniSkip, never after it.

**Why all three at once, and why agreement counts** (19 December 2026).
His report: *"the intro detection seems not correct"* on Studio
Apartment, Good Lighting, Angel Included. S01E01. Measured on his own
cached EMBER file and the three databases:

    AniSkip       op     200.97 -> 290.97   one submission, 1419.9s cut
    TheIntroDB    intro 1324.95 -> 1421.00  (the ending credits)
    IntroDB       nothing
    the file      Intro 0 -> 126, Main EP 126 -> 1325, ED, PV

and the episode itself, read off its frames and its English track:
**there is no opening song in episode 1**. 0:00-2:06 is a spoken
prologue with the staff credits drawn over it, ending on the title
card; 3:21-4:51 is dialogue (Towa and Shintaro introducing themselves).
So the one source that answered put "Skip Intro" over the story, a
second source called the credits an intro, and the file's chapters were
the only thing that knew where the story was. AniSkip being first and
alone was the whole failure: nothing could contradict it.

Now each source is asked in parallel, an interval two sources agree on
(any overlap, same kind) is `confirmed`, and a lone one has to survive
the checks the player makes against the file's chapters. On the titles
where the sources were compared they agree closely when they are right:
Jujutsu Kaisen S01E03's opening is 191.7 / 192.2 / 192.0s, Demon Slayer
S01E05's 44.2 / 45.4 / 44.6s.

**TheIntroDB numbers episodes the TMDB way, IntroDB the IMDb way** -
the same as Cinemeta, which is what `season`/`episode` here are. Where
the two differ (JJK S2E1 is TMDB's S1E25) TheIntroDB answers "Failed to
resolve episode mapping" rather than the wrong episode, so asking it
with Cinemeta's numbers is safe. The old `api.theintrodb.com` host has
no DNS record and is gone from here.

The MAL id comes from AniList, which this app already talks to -
`Media.idMal` on a title search. Cached per title, because it never
changes.

Everything fails soft to an empty list: no skip data means no Skip
button, never an error and never a wrong seek.
"""

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import logs, net, title_match

_UA = "Atomic/1.0"
DEFAULT_TIMEOUT = 8

ANISKIP_URL = "https://api.aniskip.com/v2/skip-times"
# Both keyed by IMDb id and keyless - see the module docstring. 0.3-0.4s
# each from here, 19 December 2026.
THEINTRODB_URL = "https://api.theintrodb.org/v2/media"
INTRODB_URL = "https://api.introdb.app/segments"

# What this app calls each kind, whatever a source calls it.
OPENING = "op"
ENDING = "ed"
RECAP = "recap"

_ANISKIP_TYPES = {
    "op": OPENING, "mixed-op": OPENING,
    "ed": ENDING, "mixed-ed": ENDING,
    "recap": RECAP,
}

# An interval shorter than this is noise, and one longer than this is not
# an opening - both have been seen in crowd-sourced data, and a Skip
# button that jumps four minutes into the episode is worse than none.
MIN_SPAN_S = 3.0
MAX_SPAN_S = 150.0

# **Where in the file each kind is allowed to sit, as a fraction of the
# runtime.** Measured live 24 August 2026 over three of the owner's own
# titles, and this is not a tidy-up: AniSkip files *endings at the head
# of episode 1* on all three.
#
#     Iruma-kun ep1   ed    4.08 ->   94.08     0.3% of the file
#     Iruma-kun ep1   ed   42.65 ->  132.65     2.9%
#     Attack on Titan ep1  ed   24.41 ->  114.41     1.7%
#     Jujutsu Kaisen ep1   ed  223.97 ->  313.96    15.8%
#
# against every *real* ending in the same sample at 89.7 - 94.6%. The
# player offers "Next Episode" over an ending interval, so the first of
# those is the owner's screenshot: **"Next Episode ->" showing at 0:22
# of Welcome to Demon-School, Iruma-kun S01E01**, twenty-two seconds
# into a twenty-four minute episode. The gap between 15.8% and 89.7% is
# wide enough that 0.5 needs no defending; it is set there rather than
# at 0.85 so a double-length premiere whose credits genuinely start
# early still keeps its offer.
#
# A recap is the mirror image - "previously on" is at the head or it is
# not a recap. Measured: Jujutsu Kaisen S01E03 recap 0.50-41.62,
# Iruma-kun S01E02 recap 24.08-51.04, both inside the first 2%.
#
# Openings deliberately have **no** position rule. The same measurement
# has Jujutsu Kaisen ep2's real opening at 24.3% and Demon Slayer's
# double-length premiere at 44%, so any threshold tight enough to be
# useful would throw away real data.
ENDING_MIN_POSITION = 0.5
RECAP_MAX_POSITION = 0.35
# **An "opening" in the last stretch of the file is the credits filed
# under the wrong name.** TheIntroDB answered Studio Apartment S01E01
# with an intro at 1324.95 -> 1421.00 of a 1420s file - 93% in, exactly
# the file's own "ED" chapter (19 December 2026). The rule openings had
# no position check for still holds at the head: Demon Slayer's double
# length premiere has its OP at 44%. 0.85 is far past that and well
# inside every ending measured (89.7 - 94.6%).
OPENING_MAX_POSITION = 0.85

# How long each kind actually runs, from the 18 openings / 20 endings
# measured 22 August 2026 (both median 90.0s) and the recaps measured
# since (17.4 - 90.0s). Used only to choose between two crowd entries
# that overlap - see _resolve_overlaps.
CANONICAL_SPAN_S = {OPENING: 90.0, ENDING: 90.0, RECAP: 45.0}

# **How far an opening may be lengthened, and by what.** His report, 19
# December 2026: *"why is family guy ep skipped only half of the intro?"*
# S14E01 was offered 0.0-19.2; the real one, read off the frames of the
# file he played, is 0.0-31.0 (the dance, the title card at 30s).
#
# IntroDB's Family Guy rows are one machine upload: seasons 13-15 stamped
# between 18:22:48 and 18:22:59 of 8 April 2026, one submission each, and
# 32 of those 54 say 15.1-15.3. Six episodes checked by frame (S13E02/07/10,
# S14E03/04/06) are all still mid-dance there, and the two fetched far
# enough end at 30. TheIntroDB says 29.9-30.8 where somebody corrected it and
# repeats the 15.2 where nobody has - so "two sources agree" was one bad
# number twice. The two ways out, neither of which trusts that number:
#
# * snap_to_chapters: the file's own chapter starting where the opening
#   starts says where it ends (31.0-31.5 in all seven files).
# * season_length: without chapters (the Netflix release has none), the
#   length neighbouring episodes agree on.
#
# The limits are S03E16's: opening 0.0-31.0, first chapter 0.0-286. An
# unlimited rule skips four minutes of story there.
EXTEND_MAX_S = 20.0
SNAP_START_S = 3.0
SNAP_CHAPTER_MAX_S = 100.0
# Each side. TheIntroDB allows 30 requests in 10s (its x-ratelimit headers),
# so one lookup is at most 11 of them; a refusal leaves the number as it was.
NEIGHBOURS = 5
NEIGHBOUR_AGREE_S = 1.5
NEIGHBOUR_GAIN_S = 5.0
BATCH_STAMP_S = 3.0

_stamps = {}            # (imdb, season, episode) -> IntroDB's updated_at
_openings = {}          # (source, imdb, season, episode) -> opening length
_mal_cache = {}
_skip_cache = {}
_lock = threading.Lock()
CACHE_TTL_S = 12 * 60 * 60


def _get_json(url, timeout):
    request = urllib.request.Request(url, headers={
        "Accept": "application/json", "User-Agent": _UA})
    deadline = net.deadline_in(timeout)
    with net.urlopen(request, timeout=timeout) as response:
        return json.loads(net.read_text(response, deadline))


_PROMO_WORDS = re.compile(
    r"\b(PV|CM|CMs|Trailer|Teaser|Promo|Promotional)\b", re.I)


def mal_id(title: str, timeout: float = DEFAULT_TIMEOUT, season=None):
    """The MyAnimeList id for `title` - for `season` of it, when the
    franchise files each season as its own anime - via AniList, or None.

    **`season` matters, and ignoring it was the owner's "in Bleach ep3s4
    the skip intro button is totally inaccurate" (24 August 2026).**
    AniSkip is keyed by MAL id, and MAL files Bleach: Thousand-Year
    Blood War as four ids (41467 / 53998 / 56784 / 60636, one per
    cour). This used to take AniList's single best match - part 1 - so
    asking for S04E03 fetched **part 1 episode 3's** intervals: an
    opening at 137.5s, correct for an episode nobody was watching, drawn
    over the one playing. Measured live; and part 4's own id answers
    404 (no crowd entry yet), so the right behaviour for that episode
    today is **no button**, which this now produces.

    The season is resolved by listing every AniList match for the title
    and taking the Nth by start date - the same order seasons air in.
    A title with exactly one match keeps it whatever the season (One
    Piece is one entry with one long numbering), and a season past the
    list answers None rather than the wrong part's data.

    Cached for the session per (title, season): ids do not change."""
    title = (title or "").strip()
    if not title:
        return None
    try:
        season = int(season) if season else 0
    except (TypeError, ValueError):
        season = 0
    key = (title.lower(), season)
    with _lock:
        if key in _mal_cache:
            return _mal_cache[key]
    query = {
        "query": ("query($s:String){Page(perPage:10){media(search:$s,"
                  "type:ANIME,format_in:[TV,TV_SHORT,ONA])"
                  "{idMal episodes startDate{year month day}"
                  " title{romaji english}}}}"),
        "variables": {"s": title},
    }
    found = None
    try:
        request = urllib.request.Request(
            "https://graphql.anilist.co", data=json.dumps(query).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Accept": "application/json", "User-Agent": _UA})
        deadline = net.deadline_in(timeout)
        with net.urlopen(request, timeout=timeout) as response:
            body = json.loads(net.read_text(response, deadline))
        rows = (((body or {}).get("data") or {}).get("Page") or {}).get("media") or []
        # Checked, not trusted: AniList's search is fuzzy and will
        # happily answer with a spin-off. Skipping to the wrong place in
        # an episode is a worse failure than not offering to skip.
        matches = []
        for media in rows:
            names = [n for n in (media.get("title") or {}).values() if n]
            # **A promo is not a season.** AniList files trailers as
            # ONAs under the show's own name, and the season order below
            # is by start date, so a promo that aired first *was* season
            # 1: "Jujutsu Kaisen PV" (2018, 3 episodes, MAL 38777) took
            # the slot of the 2020 series (40748), and AniSkip was asked
            # about a trailer for every season-1 episode - 404, no
            # button (19 December 2026). Matched on whole words only.
            if any(_PROMO_WORDS.search(name) for name in names):
                continue
            if media.get("idMal") and any(
                    title_match.similarity(title, name) >= 0.7
                    for name in names):
                matches.append(media)
        if len(matches) == 1 or season <= 1:
            # One entry is the whole franchise; and season 1 of a
            # per-part franchise is the earliest entry either way.
            if matches:
                def aired(media):
                    date = media.get("startDate") or {}
                    return (date.get("year") or 9999,
                            date.get("month") or 99, date.get("day") or 99)
                found = int(sorted(matches, key=aired)[0]["idMal"])
        elif season >= 2 and len(matches) >= season:
            def aired(media):
                date = media.get("startDate") or {}
                return (date.get("year") or 9999,
                        date.get("month") or 99, date.get("day") or 99)
            found = int(sorted(matches, key=aired)[season - 1]["idMal"])
    except Exception:
        found = None
    with _lock:
        _mal_cache[key] = found
    return found


# **An opening filed at exactly 0.0 and exactly 90.0 seconds long is a
# default somebody typed, not a measurement.**
#
# The owner, 25 August 2026, with a screenshot: "it shows skip intro,
# while it is not the intro now, not all intros [are] in the beginning of
# the video ... you should always use the API". The API *was* being used,
# and the API is what was wrong - asked live that day, AniSkip answers
# `From Old Country Bumpkin to Master Swordsman` with
#
#     ep1  op 0.00 -> 90.00      ep2  op 0.00 -> 90.00
#     ep3  op 0.00 -> 90.00
#
# three episodes, the same two round numbers each time, over a frame the
# owner screenshotted at 0:12 showing story.
#
# Surveyed over 26 openings across ten of his titles before drawing this
# line, because "starts at zero" alone is not enough to condemn one:
#
#     6 openings start under 1.0s, 20 start later
#     Spy x Family     ep1 0.00 + 96.02   ep2 0.00 + 90.12   - real
#     Frieren          ep3 1.35 + 90.00                      - real
#     Attack on Titan  ep3 4.00 + 92.00                      - real
#
# So a show whose opening genuinely runs from the first frame exists and
# must keep its button. What separates it is that a real submission
# carries a measured length - 96.02, 90.12, 92.00 - while the default
# carries the nominal 90.00 exactly. Both halves must match before an
# interval is thrown away, and only for an opening: an ending or a recap
# at 0.0 is already handled by ENDING_MIN_POSITION and its neighbours.
PLACEHOLDER_START_S = 0.05
PLACEHOLDER_SPAN_S = 90.0
PLACEHOLDER_SPAN_EPSILON_S = 0.05


def _is_placeholder_opening(kind, start, span) -> bool:
    return (kind == OPENING and start < PLACEHOLDER_START_S
            and abs(span - PLACEHOLDER_SPAN_S) < PLACEHOLDER_SPAN_EPSILON_S)


def _clean(intervals, episode_length=0.0, resolve=True):
    """Drop what cannot be a real opening/ending/recap, resolve crowd
    entries that contradict each other, and sort by start.

    `resolve=False` keeps overlapping rows from different sources apart,
    so _merge can count how many sources agree before choosing one."""
    out = []
    length = float(episode_length or 0.0)
    for row in intervals or []:
        try:
            start = float(row.get("start"))
            end = float(row.get("end"))
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        span = end - start
        if span < MIN_SPAN_S or span > MAX_SPAN_S:
            continue
        # An interval that runs past the file is data about a different
        # cut of the episode - seen in crowd-sourced entries, where an
        # "op" can be filed at 21 minutes into a 24 minute episode.
        if length and start >= length:
            continue
        kind = row.get("type") or OPENING
        if _is_placeholder_opening(kind, start, span):
            continue        # a typed default, not a measured opening
        # **Where it sits, not only how long it is** - see the note on
        # ENDING_MIN_POSITION for the four measured intervals this
        # rejects and the one screenshot it explains.
        if length:
            where = start / length
            if kind == ENDING and where < ENDING_MIN_POSITION:
                continue
            if kind == RECAP and where > RECAP_MAX_POSITION:
                continue
            if kind == OPENING and where > OPENING_MAX_POSITION:
                continue
        cleaned = {"type": kind, "start": start, "end": end,
                   "source": row.get("source") or ""}
        if row.get("sources"):
            cleaned["sources"] = list(row["sources"])
        if row.get("snapped"):
            cleaned["snapped"] = row["snapped"]
        if row.get("starts"):
            cleaned["starts"] = list(row["starts"])
        out.append(cleaned)
    out.sort(key=lambda row: row["start"])
    return _resolve_overlaps(out) if resolve else out


def _resolve_overlaps(rows):
    """One interval per kind per stretch of the episode.

    AniSkip returns several submissions for the same episode and they
    overlap. Measured live 24 August 2026:

        Iruma-kun ep1   op   31.41 -> 145.06   (113.6s)
                        op  114.96 -> 204.01    (89.0s)
        Attack on Titan ep1  op   47.37 -> 137.37    (90.0s)
                             op   75.00 -> 135.00    (60.0s)

    Both pairs overlap, so the player showed the button, seeked to the
    first interval's end, and landed *inside the second one* - where the
    same button appeared again. That is the owner's "the skip intro and
    the skip recap btn are really inaccurate", and it is the crowd data
    disagreeing rather than the offer being computed wrongly.

    The winner is the one whose length is closest to what that kind
    actually runs (CANONICAL_SPAN_S). Note that neither "keep the
    earlier" nor "keep the later" works: Iruma's real title sequence is
    the *later* entry (89.0s, a standard OP) and Attack on Titan's is
    the *earlier* one (90.0s), and picking by length gets both right.
    Kept intervals of *different* kinds are left alone - a recap
    running into an opening is normal, and `_current_skip` takes the
    first match, which is the recap."""
    kept = []
    for row in rows:
        want = CANONICAL_SPAN_S.get(row["type"], 90.0)
        clash = None
        for other in kept:
            if (other["type"] == row["type"]
                    and row["start"] < other["end"]
                    and other["start"] < row["end"]):
                clash = other
                break
        if clash is None:
            kept.append(row)
            continue
        if abs((row["end"] - row["start"]) - want) < abs(
                (clash["end"] - clash["start"]) - want):
            kept[kept.index(clash)] = row
    kept.sort(key=lambda row: row["start"])
    return kept


# AniSkip 500s at random on entries that are perfectly fine a second
# later - measured 22 August 2026 on One Piece (mal 21) episode 1, eight
# identical requests: 200,200,200,500,500,500,200,200. A single try
# therefore loses the button on about a third of the openings this
# episode has data for, and nothing about that is visible from the chair.
# Only a 5xx is retried: a 404 is AniSkip's honest "no entry", and asking
# again cannot change it.
ANISKIP_TRIES = 3
ANISKIP_RETRY_PAUSE_S = 0.4


def _aniskip(mal, episode, episode_length, timeout):
    types = "&".join(f"types[]={name}" for name in
                     ("op", "ed", "recap", "mixed-op", "mixed-ed"))
    # **episodeLength is deliberately left at 0, which is AniSkip's
    # "unknown".** Sent as the real runtime it is a *filter*, and the
    # entry has to have been submitted against a matching length or the
    # whole episode 404s - so passing the duration mpv had just reported
    # was throwing away real data. Measured 22 August 2026 over six of
    # the owner's titles, thirteen episodes:
    #
    #     episodeLength sent as the real runtime    6/13 answered
    #     episodeLength left at 0                  10/13 answered
    #
    # One Piece episodes 2 and 5, Frieren 5 and Bleach TYBW 5 all 404 with
    # it and return an op and an ed without it. It is also *why the offer
    # came and went*: the length is whatever mpv knew when the lookup
    # fired, so the same episode answered or did not depending on how far
    # the file had loaded. Nothing is lost by dropping it - `_clean` still
    # holds every interval against the real duration, locally, where a
    # mismatch can be judged instead of 404'd.
    url = (f"{ANISKIP_URL}/{int(mal)}/{int(episode)}"
           f"?{types}&episodeLength=0")
    body = None
    for attempt in range(ANISKIP_TRIES):
        try:
            body = _get_json(url, timeout)
            break
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == ANISKIP_TRIES - 1:
                raise
            time.sleep(ANISKIP_RETRY_PAUSE_S)
    rows = []
    for result in (body or {}).get("results") or []:
        interval = result.get("interval") or {}
        kind = _ANISKIP_TYPES.get(str(result.get("skipType") or "").lower())
        if not kind:
            continue
        rows.append({"type": kind, "source": "aniskip",
                     "start": interval.get("startTime"),
                     "end": interval.get("endTime"),
                     "measured_on": result.get("episodeLength")})
    return rows


def _ms(value):
    try:
        return None if value is None else float(value) / 1000.0
    except (TypeError, ValueError):
        return None


def _theintrodb(imdb, season, episode, episode_length, timeout):
    """TheIntroDB v2: {"intro": [{start_ms, end_ms}], "recap": [...],
    "credits": [...], "preview": [...]}, one list per kind. A start of
    null is the head of the file and an end of null is its end (seen on
    credits and previews); the end needs the runtime, so without one a
    row with no end is left out. "preview" is not a kind here - the tail
    already offers the next episode."""
    url = THEINTRODB_URL + "?" + urllib.parse.urlencode(
        {"imdb_id": imdb, "season": int(season or 1), "episode": int(episode)})
    try:
        body = _get_json(url, timeout)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return []           # "no submissions for this media"
        raise
    rows = []
    length = float(episode_length or 0.0)
    for name, kind in (("intro", OPENING), ("recap", RECAP), ("credits", ENDING)):
        for item in (body or {}).get(name) or []:
            start = _ms(item.get("start_ms"))
            end = _ms(item.get("end_ms"))
            start = 0.0 if start is None else start
            if end is None:
                if not length:
                    continue
                end = length
            rows.append({"type": kind, "source": "theintrodb",
                         "start": start, "end": end})
    return rows


def _introdb(imdb, season, episode, timeout):
    """IntroDB: {"intro": {start_sec, end_sec, submission_count}, "recap",
    "outro", ..., "no_intro": bool}. Returns (rows, no_intro): no_intro
    is IntroDB saying outright that this episode has no opening, which
    is the only source that can say so - see _merge."""
    url = INTRODB_URL + "?" + urllib.parse.urlencode(
        {"imdb_id": imdb, "season": int(season or 1), "episode": int(episode)})
    body = _get_json(url, timeout) or {}
    rows = []
    for name, kind in (("intro", OPENING), ("recap", RECAP), ("outro", ENDING)):
        item = body.get(name)
        if not isinstance(item, dict):
            continue
        rows.append({"type": kind, "source": "introdb",
                     "start": item.get("start_sec"), "end": item.get("end_sec")})
        if kind == OPENING:
            _stamps[(imdb, int(season or 1), int(episode))] = (
                str(item.get("updated_at") or ""), item.get("submission_count"))
    return rows, bool(body.get("no_intro"))


# **Times measured on another version of the episode** (1 January 2027, his
# "why is there skip intro appearing in the ep I am watching?"). Re:Zero S01E03
# has no opening; the button was up over 162.6-252.8, thirty-three spoken
# lines. AniSkip's 165.4 was measured on a 2950s file and TheIntroDB puts that
# episode's credits at 2734s, where his file runs 1507s: both had timed the
# Director's Cut, which reuses the episode numbers at twice the length. They
# agreed with each other, so they outvoted IntroDB's "no intro" and the
# file's own chapters.
#
# Over 14 shows and 91 episodes on AniSkip, releases of one version differ by
# 10% at most (Frieren S01E02, 1561-1567 against 1470) and another version is
# about double (Kingdom S01E01 3004, Re:Zero 2950-3470).
OTHER_VERSION = 1.25


def _other_version(source, rows, length) -> list:
    """The rows of one source's answer that were measured on a file of about
    this length. AniSkip says the length for each row. The other two give
    none, so theirs is read off the credits: an ending that starts far past
    the end of this file says the whole answer is about a longer one."""
    length = float(length or 0.0)
    if not length:
        return rows

    def number(value):
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    if source == "aniskip":
        return [row for row in rows if not number(row.get("measured_on"))
                or 1 / OTHER_VERSION <= number(row["measured_on"]) / length
                <= OTHER_VERSION]
    if any(row["type"] == ENDING
           and number(row.get("start")) > length * OTHER_VERSION for row in rows):
        return []
    return rows


# How near two sources' starts have to be to be the same measurement.
AGREE_START_S = 6.0


def _agreeing(rows):
    """The rows of one cluster whose start another source also names, or
    all of them when no two sources agree.

    **Overlapping is not agreeing** (25 December 2026, his "the second ep
    did not show the intro skip!"). Mission: Yozakura Family S01E02:
    TheIntroDB 59.1-148.9, IntroDB 61-160, AniSkip 111.4-201.4. All three
    overlap, so they were one cluster, and AniSkip's exact 90.0s won on
    length: the button came up 52s into the opening's song, marked as named
    by three sources. Length decides only between rows that agree on where."""
    backing = [len({r.get("source") for r in rows
                    if abs(r["start"] - row["start"]) <= AGREE_START_S})
               for row in rows]
    most = max(backing, default=0)
    # Every start equally well backed stays in: Kingdom S01E02 has two
    # sources at 75s (its narration) and two at 100s (the song), and there
    # the length is what tells.
    if most < 2:
        return rows
    firm = [row["start"] for row, n in zip(rows, backing) if n == most]
    return [row for row in rows
            if any(abs(row["start"] - start) <= AGREE_START_S for start in firm)]


def _merge(rows, no_intro=False):
    """One interval per kind per stretch of the episode, carrying which
    sources named it (`sources`).

    Same-kind rows that overlap are one cluster; of those whose start two
    sources agree on (_agreeing), the cluster keeps the row whose length
    is nearest what that kind runs (the measured rule of
    _resolve_overlaps) and the set of sources that agree. Where
    two clusters of one kind overlap after that, the one more sources
    name wins, then the canonical length.

    Two lone-source rows are refused here because a second source has
    already contradicted them:

    * IntroDB's `no_intro` against a single source's opening.
    * A single source's row that sits mostly (over half its length)
      inside a confirmed row of **another** kind. TheIntroDB answered
      Demon Slayer S01E05 with a recap 0.02 -> 134.99 over an opening
      the other two put at 44.6 -> 134.6, so "Skip Recap" at 0:00 would
      have thrown away the cold open. A real recap ends where the
      opening begins; it does not run through it."""
    clusters = []
    for row in sorted(rows, key=lambda r: r["start"]):
        home = None
        for cluster in clusters:
            if cluster["type"] == row["type"] and any(
                    row["start"] < other["end"] and other["start"] < row["end"]
                    for other in cluster["rows"]):
                home = cluster
                break
        if home is None:
            clusters.append({"type": row["type"], "rows": [row]})
        else:
            home["rows"].append(row)
    merged = []
    for cluster in clusters:
        want = CANONICAL_SPAN_S.get(cluster["type"], 90.0)
        agreed = _agreeing(cluster["rows"])
        best = min(agreed,
                   key=lambda r: abs((r["end"] - r["start"]) - want))
        sources = sorted({r.get("source") or "" for r in agreed} - {""})
        merged.append(dict(best, sources=sources, starts=sorted(
            {float(r["start"]) for r in cluster["rows"]})))
    kept = []
    for row in sorted(merged, key=lambda r: (-len(r["sources"]), r["start"])):
        if no_intro and row["type"] == OPENING and len(row["sources"]) < 2:
            continue
        if len(row["sources"]) < 2:
            span = row["end"] - row["start"]
            inside = max((min(row["end"], o["end"]) - max(row["start"], o["start"])
                          for o in kept if o["type"] != row["type"]
                          and len(o["sources"]) >= 2), default=0.0)
            if span > 0 and inside > span * 0.5:
                continue
        if any(o["type"] == row["type"] and row["start"] < o["end"]
               and o["start"] < row["end"] for o in kept):
            continue
        kept.append(row)
    kept.sort(key=lambda r: r["start"])
    return kept


def _ask_all(title, imdb, season, episode, episode_length, timeout):
    """Every crowd source at once, under one deadline. Returns
    (rows, no_intro, said) - `said` is one word per source for the log:
    how many rows it gave, or why it gave none."""
    from concurrent.futures import ThreadPoolExecutor

    def aniskip():
        mal = mal_id(title, timeout, season=season)
        if not mal:
            return [], "no MAL id"
        try:
            return _aniskip(mal, episode, episode_length, timeout), f"mal {mal}"
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return [], f"mal {mal}, none"
            raise

    def theintrodb():
        if not imdb:
            return [], "no IMDb id"
        return _theintrodb(imdb, season, episode, episode_length, timeout), ""

    def introdb():
        if not imdb:
            return ([], False), "no IMDb id"
        return _introdb(imdb, season, episode, timeout), ""

    jobs = {"aniskip": aniskip, "theintrodb": theintrodb, "introdb": introdb}
    rows, no_intro, said = [], False, []
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {name: pool.submit(job) for name, job in jobs.items()}
        for name, future in futures.items():
            try:
                answer, note = future.result(timeout=timeout * 2 + 2)
            except Exception as error:
                said.append(f"{name} failed ({type(error).__name__})")
                continue
            if name == "introdb":
                answer, no_intro = answer
            fitting = _other_version(name, answer, episode_length)
            words = f"{len(answer)} row(s)"
            if len(fitting) < len(answer):
                words += (f" ({len(answer) - len(fitting)} timed on another "
                          "version of the episode)")
                if name == "introdb":
                    no_intro = False
            rows.extend(fitting)
            if note:
                words += f", {note}"
            if name == "introdb" and no_intro:
                words += ", says no intro"
            said.append(f"{name} {words}")
    return rows, no_intro, said


def snap_to_chapters(rows, chapters):
    """Openings that stop inside the chapter they start with, carried to
    that chapter's end. `chapters` is [(start, end)], without the ones the
    file itself names as story. See EXTEND_MAX_S for why and the limits."""
    out = []
    for row in rows or []:
        row = dict(row)
        if row.get("type") == OPENING:
            start, end = float(row["start"]), float(row["end"])
            for a, b in chapters or []:
                if (abs(a - start) <= SNAP_START_S
                        and b - a <= SNAP_CHAPTER_MAX_S
                        and 0.0 < b - end <= EXTEND_MAX_S):
                    row.update(end=b, snapped="chapter")
                    break
        out.append(row)
    return out


# **A streaming service's "Intro" can start after the title card**
# (25 December 2026, his "why is S2EP2 has no skip?"). Mission: Yozakura
# Family S02E02, the Disney+ release: chapter 'Intro' 145.1-197.3, and
# TheIntroDB repeats that start (145.1-211.0). By its frames the song runs
# 120-209: the button was due 25s late and landed 12s inside the song. No
# source had the right start, so it is counted back from the end.
#
# Genuinely short openings exist, so length alone may not move one. Of 86
# anime with a filed opening, six were under 82s: Mononoke 80, Lodoss 82,
# Pluto 36-40, Pokemon ~60, Yu-Gi-Oh 70 and The Girl Downstairs 40. What
# leaves them alone: the length limits, two databases agreeing, an opening
# too near 0:00 to have 90s before its end, and talk in the added part.
WHOLE_OPENING_S = 90.0
SHORT_OPENING_MIN_S = 45.0
SHORT_OPENING_MAX_S = 75.0
# A line of the cold open may still be on screen as the song starts.
TALK_SLACK_S = 2.0
# One short line is the title card, not talk: that release subtitles its
# logo (138.0-141.3, 22 of 23 tracks with nothing else in the added 24s).
# Before the real 70s openings of The World Is Still Beautiful S01E02-03,
# lines cover 65% and more of the added 20s.
TITLE_LINES = 1
TITLE_SHARE = 0.25


def short_opening(row) -> bool:
    """Whether `row` is an opening short enough to be checked at all."""
    if row.get("type") != OPENING:
        return False
    span = float(row["end"]) - float(row["start"])
    return SHORT_OPENING_MIN_S <= span <= SHORT_OPENING_MAX_S


def whole_opening(row, crowd, tracks):
    """An anime's short opening widened to the whole song, or `row` as it is.

    `crowd` is what the databases say of the opening, `tracks` the playing
    file's own subtitle lines, {track: [(start, end)]}. Only ever widened
    over seconds in which nobody talks, going by the middle track (one of
    24 may carry lyrics or credits); a file with no lines to read says
    nothing about who is talking, so nothing moves."""
    if not short_opening(row) or not any(tracks.values()):
        return row
    start, end = float(row["start"]), float(row["end"])
    same = [c for c in crowd or [] if c.get("type") == OPENING
            and abs(float(c["start"]) - start) <= AGREE_START_S]
    if any(len(c.get("sources") or []) >= 2 for c in same):
        return row

    def quiet(a, b):
        counts, covers = [], []
        for lines in tracks.values():
            inside = [min(e, b) - max(s, a) for s, e in lines if s < b and e > a]
            counts.append(len(inside))
            covers.append(sum(inside))
        middle = len(counts) // 2
        return (sorted(counts)[middle] <= TITLE_LINES
                and sorted(covers)[middle] <= (b - a) * TITLE_SHARE)

    longer = max((float(c["end"]) for c in same), default=end)
    if 0.0 < longer - end <= EXTEND_MAX_S and quiet(end, longer - TALK_SLACK_S):
        end = longer
    first = end - WHOLE_OPENING_S
    if first <= 0.0 or first >= start or not quiet(first + TALK_SLACK_S, start):
        return row
    return dict(row, start=first, end=end, snapped="song")


# **A release's chapters can all sit late by the same amount** (27 December
# 2026, his "the time is also seems incorrect"). EMBER's Mission: Yozakura
# Family: S01E11's 'Intro' says 78.0-168.0, and by its frames the song runs
# 75.0-165.0. Its button came up 3s late and landed 3s into the story. A
# chapter is put where a scene cuts, and an encoder puts a keyframe there, so
# the file's own index says it: of 5-6 marks, 0-1 lie on a keyframe as written
# and 4-5 do 2.96s (one episode 3.04s) earlier, no other shift passing 2.
# DKB's S01E08, Anitsu's S01E11 and four A-Rank Party files have them right as
# written, and are left alone.
SHIFT_REACH_S = 5.0
SHIFT_STEP_S = 0.02
SHIFT_HIT_S = 0.06
SHIFT_MIN_HITS = 4
SHIFT_MIN_SHARE = 0.6
SHIFT_LEAD = 2          # over the marks as written, and over any other shift


def chapter_shift(starts, keyframes) -> float:
    """Seconds to add to a file's chapter marks to put them on its scene
    cuts; 0.0 unless the index is clear about it. A release with keyframes at
    a fixed spacing answers for several shifts alike, so it says nothing."""
    from bisect import bisect_left
    marks = [float(t) for t in starts if float(t) > 1.0]
    keys = sorted(float(k) for k in keyframes or [])
    if len(marks) < SHIFT_MIN_HITS or not keys:
        return 0.0

    def hits(shift):
        count = 0
        for mark in marks:
            at = bisect_left(keys, mark + shift - SHIFT_HIT_S)
            count += at < len(keys) and keys[at] <= mark + shift + SHIFT_HIT_S
        return count

    steps = int(round(SHIFT_REACH_S / SHIFT_STEP_S))
    scored = [(hits(i * SHIFT_STEP_S), i * SHIFT_STEP_S)
              for i in range(-steps, steps + 1)]
    best = max(count for count, _s in scored)
    top = [shift for count, shift in scored if count == best]
    middle = top[len(top) // 2]
    others = max((count for count, shift in scored
                  if abs(shift - middle) > 0.3), default=0)
    if (best < max(SHIFT_MIN_HITS, SHIFT_MIN_SHARE * len(marks))
            or best - max(hits(0.0), others) < SHIFT_LEAD):
        return 0.0
    return round(middle, 2)


# **An opening filed over the story** (27 December 2026, his Black Clover
# S02E13). TheIntroDB, the only source that had it, says 144.0-228.2: fifteen
# spoken lines. The song runs 0:00-1:30, where the file's tracks hold nothing
# but the logo and the episode's title card. Moved only when both halves are
# there: talk where it is filed and one song's length of quiet at the start.
# Lyrics read as talk too, and a file subtitling its song has no such quiet.
SPOKEN_LINES = 6
SPOKEN_SHARE = 0.25
CARD_LINES = 3
CARD_SHARE = 0.15


def misfiled_opening(row, tracks):
    """`row` moved to the file's first 90 seconds, or `row` as it is."""
    if (row.get("type") != OPENING or row.get("source") == "chapters"
            or len(row.get("sources") or []) >= 2 or not any(tracks.values())):
        return row
    start, end = float(row["start"]), float(row["end"])
    if start < WHOLE_OPENING_S:
        return row

    def talk(a, b):
        """(lines, share of the time) of the middle track."""
        counts, covers = [], []
        for lines in tracks.values():
            inside = sorted((max(s, a), min(e, b)) for s, e in lines
                            if s < b and e > a)
            covered, reach = 0.0, a
            for s, e in inside:
                covered += max(0.0, e - max(s, reach))
                reach = max(reach, e)
            counts.append(len(inside))
            covers.append(covered / (b - a))
        middle = len(counts) // 2
        return sorted(counts)[middle], sorted(covers)[middle]

    lines, share = talk(start, end)
    if lines < SPOKEN_LINES or share < SPOKEN_SHARE:
        return row
    lines, share = talk(0.0, WHOLE_OPENING_S)
    if lines > CARD_LINES or share > CARD_SHARE:
        return row
    return dict(row, start=0.0, end=WHOLE_OPENING_S, snapped="quiet start")


# **The song itself, found in the file** (28 December 2026, his "the intro
# button appeared 3 sec early or so, the next ep is too late!"). Mission:
# Yozakura Family S01E13: the databases put the opening at 92 and the ending
# at 1332 and 1345, the file's "Credits" chapter is at 1352.1, and by the
# frames they start at 94.0 and 1336.0. A broadcast song is cut to 2157
# frames, 89.965s, and starts and ends on a hard cut. A
# cut is a picture several times the size of those around it, so two of them
# one song apart are the song, and sizes are read without decoding anything.
# The strongest pair was the true start wherever the frames could be checked,
# but for one on E07 beginning in the last of the talk (1325.28 for 1336.0),
# which is why the quietest pair wins and size only decides between equals.
# Only the exact length counts: a frame or two more found E12's ending at
# 1334.33 for 1336.0, and moved Black Clover S02E13's right 1340.2 to 1339.0.
SONG_MIN_S = 89.935
SONG_MAX_S = 89.995
SONG_REACH_S = 6.0
SONG_CUT = 3.5          # times the frames around it; false pairs mostly 1.4-3.1


def _cuts(frames):
    """{seconds: how many times bigger than its neighbours} for the frames
    that stand out."""
    out = {}
    for i, (when, size) in enumerate(frames):
        near = sorted(s for _t, s in frames[max(0, i - 24):i] + frames[i + 1:i + 25])
        if len(near) >= 24:
            ratio = size / max(1.0, near[int(len(near) * 0.75)])
            if ratio >= SONG_CUT:
                out[when] = ratio
    return out


def song_spans(start):
    """The two stretches of the file song_at needs for a song filed at `start`."""
    pad = SONG_REACH_S + 1.1
    middle = (SONG_MIN_S + SONG_MAX_S) / 2
    return [(max(0.0, start - pad), start + pad),
            (start + middle - pad, start + middle + pad)]


def song_at(starts, frames, tracks):
    """(start, end) of the song filed near any of `starts`, or None.
    `frames` holds each start's two stretches, {start: (head, tail)}; `tracks`
    is the file's subtitle lines, without which nothing says who is talking."""
    if not any((tracks or {}).values()):
        return None
    found = []
    for near in starts:
        head, tail = frames.get(near) or (None, None)
        if not head or not tail:
            continue
        ends = _cuts(tail)
        for a, x in _cuts(head).items():
            if abs(a - near) > SONG_REACH_S:
                continue
            for b, y in ends.items():
                if not SONG_MIN_S <= b - a <= SONG_MAX_S:
                    continue
                said = []
                for lines in tracks.values():
                    inside = [min(e, b) - max(s, a) for s, e in lines
                              if s < b - 0.2 and e > a + 0.2]
                    said.append((sum(inside), len(inside)))
                talk, count = sorted(said)[len(said) // 2]
                if count <= CARD_LINES and talk <= CARD_SHARE * (b - a):
                    found.append((round(talk), -min(x, y), a, b))
    return min(found)[2:] if found else None


def _opening_length(source, imdb, season, episode, timeout):
    """One source's opening length for an episode, or None. Kept for the
    session, failures excepted: the next episode asks about the same ones."""
    key = (source, imdb, season, episode)
    if key in _openings:
        return _openings[key]
    try:
        rows = (_theintrodb(imdb, season, episode, 0.0, timeout)
                if source == "theintrodb"
                else _introdb(imdb, season, episode, timeout)[0])
    except Exception:
        return None
    spans = [float(r["end"]) - float(r["start"]) for r in rows
             if r["type"] == OPENING and r["start"] is not None
             and r["end"] is not None]
    _openings[key] = max(spans) if spans else None
    return _openings[key]


def _stamp_seconds(value):
    from datetime import datetime
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def season_length(rows, imdb, season, episode, timeout=DEFAULT_TIMEOUT):
    """Openings known only from a bulk upload, lengthened to what the
    neighbouring episodes agree on. Touches nothing unless IntroDB's row
    here was stamped within BATCH_STAMP_S of the next or previous
    episode's, no other kind of source named it, and two or more
    neighbours in TheIntroDB agree on one at least NEIGHBOUR_GAIN_S longer
    (which a copy of IntroDB's number never is). Never raises; a worker's call, up to a dozen requests."""
    from concurrent.futures import ThreadPoolExecutor
    out = [dict(row) for row in rows or []]
    imdb = str(imdb or "").strip().lower()
    season, episode = int(season or 1), int(episode or 0)
    target = next((r for r in out if r.get("type") == OPENING
                   and "introdb" in (r.get("sources") or [])
                   and "aniskip" not in r["sources"]
                   and not r.get("snapped")), None)
    stamp, count = _stamps.get((imdb, season, episode), ("", 0))
    here = _stamp_seconds(stamp)
    span = float(target["end"]) - float(target["start"]) if target else 0.0
    if not target or here is None or (count or 0) > 1:
        return out
    beside = [e for e in (episode - 1, episode + 1) if e > 0]
    around = [e for e in range(episode - NEIGHBOURS, episode + NEIGHBOURS + 1)
              if e > 0 and e != episode]
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda e: _opening_length(
                "introdb", imdb, season, e, timeout), beside))
            stamps = [_stamp_seconds(_stamps.get((imdb, season, e), ("",))[0])
                      for e in beside]
            if not any(x is not None and abs(x - here) <= BATCH_STAMP_S
                       for x in stamps):
                return out
            lengths = list(pool.map(lambda e: _opening_length(
                "theintrodb", imdb, season, e, timeout), around))
    except Exception:
        return out
    longer = sorted(x for x in lengths
                    if x and NEIGHBOUR_GAIN_S <= x - span <= EXTEND_MAX_S)
    groups = [[y for y in longer if abs(y - x) <= NEIGHBOUR_AGREE_S]
              for x in longer]
    best = max(groups, key=len, default=[])
    if len(best) >= 2:
        target.update(end=float(target["start"]) + best[len(best) // 2],
                      snapped="season")
    return out


def describe(rows) -> str:
    """The kept intervals for the log, e.g. "op 44.6-134.6 [aniskip,introdb]"."""
    return ", ".join(
        f"{row['type']} {float(row['start']):.1f}-{float(row['end']):.1f}"
        f" [{','.join(row.get('sources') or [row.get('source') or '?'])}]"
        + (f" (moved {row['shifted']:+.2f}s onto the scene cuts)"
           if row.get("shifted") else "")
        + (" (widened to the whole song)" if row.get("snapped") == "song"
           else " (was filed over talk)" if row.get("snapped") == "quiet start"
           else " (start from the song's own cuts)" if row.get("snapped") == "cuts"
           else f" (end from the {row['snapped']})" if row.get("snapped") else "")
        for row in rows) or "nothing"


def fetch(title: str, season=None, episode=None, episode_length: float = 0.0,
          timeout: float = DEFAULT_TIMEOUT, imdb: str = "") -> list:
    """Skip intervals for one episode, as
    [{"type": "op"/"ed"/"recap", "start": s, "end": s, "source": ...,
      "sources": [every source that named it]}].

    Never raises and never blocks the UI thread - call it from a worker.
    An empty list is the normal answer when no source knows the episode,
    and the player simply shows no button."""
    if not episode:
        return []
    imdb = str(imdb or "").strip().lower()
    # The length is part of the question: the same episode from a file of
    # another version has other answers (_other_version).
    key = ((title or "").lower(), imdb, int(season or 0), int(episode),
           round(float(episode_length or 0.0)))
    now = time.monotonic()
    with _lock:
        row = _skip_cache.get(key)
        if row and now - row[0] < CACHE_TTL_S:
            return [dict(x) for x in row[1]]

    try:
        rows, no_intro, said = _ask_all(title, imdb, season, episode,
                                        episode_length, timeout)
    except Exception:
        rows, no_intro, said = [], False, ["lookup failed"]
    cleaned = _merge(_clean(rows, episode_length, resolve=False),
                     no_intro=no_intro)
    if first_episode(season, episode):
        cleaned = [row for row in cleaned if row["type"] != RECAP]
    try:
        logs.info(f"skip times: {title} S{int(season or 0):02d}E{int(episode):02d}"
                  f" - {'; '.join(said)} -> {describe(cleaned)}")
    except Exception:
        pass
    with _lock:
        _skip_cache[key] = (time.monotonic(), [dict(x) for x in cleaned])
    return cleaned


def first_episode(season, episode) -> bool:
    """Whether this is the very first episode of the whole series - the
    one case where a recap is not merely unlikely but impossible, since
    there is nothing before it to recap.

    Shared with the player, which applies the same rule to a *chapter
    marker* named "Recap": the owner watched Attack on Titan S01E01 and
    was offered "Skip Recap" over the cold open. Season 2 episode 1
    deliberately does not qualify - a season premiere recapping the
    previous season is a real thing."""
    try:
        return int(episode or 0) == 1 and int(season or 1) <= 1
    except (TypeError, ValueError):
        return False
