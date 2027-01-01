"""When the next episode/chapter of a tracker entry lands, and how that
reads on the card's hover tooltip.

One place for the three sources, because each medium has a different one:

  Anime   AniList's published airing schedule (helpers/anilist.py)
  Series  TVMaze's published airing schedule (helpers/tvmaze.py)
  Manga   estimated from MangaDex release history (helpers/mangadex.py) -
          nothing publishes scanlation release dates, so this one is a
          projection, and says so on the card ("Expected" + an estimated
          flag) rather than stating a guess as fact.

The looked-up time is cached on the entry itself (`next_release`) and the
countdown is rendered fresh on every hover from that stored timestamp -
so the remaining time is always right without re-hitting an API to show
a tooltip.
"""

from datetime import datetime, timedelta, timezone

from . import anilist, mangadex, tvmaze

MEDIUM_ANIME = "anime"
MEDIUM_SERIES = "series"
MEDIUM_MANGA = "manga"

# How long a stored lookup stays fresh, by how near the release is. One
# 12h figure until 25 December 2026, when the owner asked for the date to
# be checked "more frequently!!!!" over Black Clover: S2E13's broadcast
# had been moved by 20 minutes days before it aired, and a date checked
# in the morning was not asked about again until night. A slot moves
# late, so the closer it is the oftener it is asked.
#
# Manga keeps the 12h: its date is worked out from past chapters, so
# asking again finds nothing new, and MangaDex is the throttled source.
_TTL = timedelta(hours=12)
_TTL_BY_DISTANCE = (                       # (release within, ask again after)
    (timedelta(days=2), timedelta(minutes=30)),
    (timedelta(days=8), timedelta(hours=2)),
)
_TTL_PUBLISHED = timedelta(hours=6)        # further off, or no date known
# A time that has passed is asked about at every chance for a day, then
# hourly: a season that has ended has no next episode to find, and the
# background watch (server._schedule_watch) would ask for ever.
_PASSED_EAGER = timedelta(days=1)
_TTL_LONG_PASSED = timedelta(hours=1)
_READING_TYPES = {"manga", "manhwa", "manhua", "other"}


def _ttl(entry, when, now) -> timedelta:
    if str(entry.get("type") or "").strip().lower() in _READING_TYPES:
        return _TTL
    if when:
        for within, ttl in _TTL_BY_DISTANCE:
            if when - now <= within:
                return ttl
    return _TTL_PUBLISHED


# Nothing new is coming for these, so they're never looked up.
FINISHED_STATUSES = {"Completed", "Dropped"}


# ---- lookup ----------------------------------------------------------

def fetch(medium: str, title: str, imdb_id=None, known_latest_chapter=None,
          manga_id=None):
    """Look up the next release. Blocking (call it off the UI thread) and
    fails soft: any lookup problem just means no schedule is known.

    Returns (next_release, manga id): the dict stored as the entry's
    `next_release` (or None), and - manga only - the MangaDex id this
    title resolved to, for the caller to cache on the entry and pass back
    in as `manga_id` next time. That id is returned separately from the
    schedule rather than inside it precisely because it outlives one: a
    lookup that comes back empty overwrites `next_release` with None, and
    an id stored in there would be lost with it, putting the search this
    exists to avoid back on the next refresh (see
    mangadex.fetch_next_chapter). Anime and series have a real published
    schedule keyed by title/IMDb id, so they have nothing to cache."""
    if medium == MEDIUM_MANGA:
        found, resolved_id = mangadex.fetch_next_chapter(
            title, known_latest_chapter, manga_id)
        return _pack(found, "mangadex"), resolved_id
    if medium == MEDIUM_SERIES:
        return _pack(tvmaze.fetch_next_episode(imdb_id, title), "tvmaze"), None

    found = anilist.fetch_next_episode(title)
    if found:
        return _pack(found, "anilist"), None
    # AniList is the anime schedule source, but it only knows what it has
    # an entry for and the tracker's title has to match one. Anime entries
    # carry the same IMDb id Series entries do, and TVMaze lists plenty of
    # anime by it - so an exact-id lookup is a free second chance at a
    # real schedule rather than showing nothing.
    if not imdb_id:
        return None, None
    return _pack(tvmaze.fetch_next_episode(imdb_id, title), "tvmaze"), None


def _pack(found, source):
    if not found or not found.get("at"):
        return None
    return {
        "at": found["at"].astimezone(timezone.utc).isoformat(),
        "episode": found.get("episode"),
        "season": found.get("season"),
        "chapter": found.get("chapter"),
        "estimated": bool(found.get("estimated")),
        "source": source,
    }


def fallback_for_same_slot(stored, found) -> bool:
    """Whether `found` is only TVmaze's word on an episode AniList has
    already dated. fetch() falls to TVmaze whenever AniList refuses, and
    the two disagree: Black Clover S2E13 was 14:00 UTC on one and 09:25 on
    the other (25 December 2026), so one 403 would move the countdown 4h35
    and the next answer move it back. A move of a day or more is taken -
    that is news, whoever brings it."""
    if not (isinstance(stored, dict) and isinstance(found, dict)):
        return False
    if (stored.get("source"), found.get("source")) != ("anilist", "tvmaze"):
        return False
    ours, theirs = _release_time(stored), _release_time(found)
    return bool(ours and theirs and ours > datetime.now(timezone.utc)
                and abs(theirs - ours) < timedelta(days=1))


def needs_refresh(entry: dict, force: bool = False) -> bool:
    """Whether this entry's schedule is worth (re-)looking up now."""
    if entry.get("status") in FINISHED_STATUSES:
        return False
    # **Never for a novel.** Nobody publishes a novel's next chapter date,
    # and the reading source here is MangaDex, which answers for the
    # *manga* adaptation of the same name - "The Beginning After the End"
    # the novel would inherit the manga's schedule, the worst failure the
    # integrations rules name. No lookup, no line on the card.
    # Nor for a comic, whose name MangaDex would match to a manga of it.
    if entry.get("type") in ("Novel", "Comic"):
        return False
    if force:
        return True
    stored = entry.get("next_release")
    when = _release_time(stored)
    now = datetime.now(timezone.utc)
    checked_at = _parse(entry.get("next_release_checked_at"))
    # Already past: whatever it pointed at has aired, so there's a new
    # one to find regardless of how recently this was checked.
    if when and when <= now:
        return (now - when < _PASSED_EAGER or not checked_at
                or now - checked_at > _TTL_LONG_PASSED)
    return not checked_at or now - checked_at > _ttl(entry, when, now)


# ---- display ---------------------------------------------------------

def spent(entry: dict, record=None) -> bool:
    """Whether a schedule's chapter is already out, so "Next Chapter" would
    name one behind what the site lists or what he has read.

    The owner, 3 November 2026: "why is Kingdom saying next ch 889???????".
    Measured on a copy of his data: the record said 889, estimated for 19
    October, with 890 read and 893 on 3asq. MangaDex has answered nothing
    since, and an empty answer keeps the old record, correctly for a date
    that is merely late - but a number already released is not late, it is
    false, and nothing else was ever going to take it down."""
    stored = entry.get("next_release") if record is None else record
    chapter = stored.get("chapter") if isinstance(stored, dict) else None
    if not chapter:
        return False
    known = []
    try:
        known.append(float(entry.get("last_watched_chapter") or 0))
    except (TypeError, ValueError):
        pass
    try:
        from . import chapter_source
        known.append(chapter_source.latest_number(entry) or 0)
    except Exception:
        pass
    try:
        return float(chapter) <= max(known, default=0)
    except (TypeError, ValueError):
        return False


def tooltip_lines(entry: dict, medium: str) -> list:
    """The extra hover lines for an entry, or [] when nothing's known.

    Identical wording for every medium - "Expected:" then "Countdown:" -
    so a card reads the same whichever page it's on. Manga adds the
    chapter number it's counting down to, which anime/series have no
    equivalent for (the number a schedule gives is per-cour and doesn't
    line up with the season/episode already shown above it)."""
    when = _release_time(entry.get("next_release"))
    if not when or spent(entry):
        return []
    local = when.astimezone()
    remaining = when - datetime.now(timezone.utc)

    lines = []
    if medium == MEDIUM_MANGA:
        chapter = (entry.get("next_release") or {}).get("chapter")
        if chapter:
            lines.append(f"Next Chapter: {chapter:g}")
    lines.append(f"Expected: {format_slot(local)}")
    lines.append(f"Countdown: {format_countdown(remaining)}")
    return lines


def format_slot(local: datetime) -> str:
    """"Monday 8:00 PM" - always the weekday name, never a date, so every
    card reads the same way. Something more than a week out is genuinely
    ambiguous stated as a weekday alone, but the countdown sitting right
    underneath it resolves that ("Monday 8:00 PM" + "10d 13h 1m" can
    only mean the Monday after next)."""
    clock = local.strftime("%I:%M %p").lstrip("0")
    return f"{local.strftime('%A')} {clock}"


def format_countdown(remaining: timedelta) -> str:
    """"2d 5h 23m", trimmed to the units that matter at this distance."""
    seconds = int(remaining.total_seconds())
    if seconds <= 0:
        return "any moment now"
    seconds += 30  # to the nearest minute, not the one just gone
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


# ---- internals -------------------------------------------------------

def _parse(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    # Stored values are written with an offset, but a hand-edited or
    # older data file might not have one - assume UTC rather than blowing
    # up on a naive/aware comparison later.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _release_time(stored):
    return _parse(stored.get("at")) if isinstance(stored, dict) else None
