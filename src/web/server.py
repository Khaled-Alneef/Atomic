"""Atomic's Home and Discover, over HTTP, with no Qt in it.

Reads the same JSON files the app writes and hands them to the page as
plain rows. Nothing here is a view, and nothing here knows what a card
looks like.

Served over http:// deliberately. Every origin problem that cost days on
the QtWebEngine attempt - covers refused from an opaque origin, a page
the scheme handler could not answer - simply does not arise when a page
and its images share one ordinary origin.
"""

import io
import json
import pathlib
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import backend
# **Imported at module level on purpose.** The storage-race fix of 5
# September 2026 turned four direct reads of discover_cache.json into
# storage.load(...) calls, and the script that did it looked for "import
# storage" before adding this line, found it in a function-local import
# below, and added nothing - so every one of the four raised NameError
# inside its own try/except and the Discover page answered from an empty
# cache on every device from 1.10.268 on. The owner's "the discover page
# in the other device is only showing cast", 6 September 2026, was this.
from helpers import logs, storage

DATA = backend.DATA_DIR
COVERS = DATA / "image_cache"

if getattr(sys, "frozen", False):
    # PyInstaller unpacks datas to _MEIPASS; __file__ points inside the
    # archive, where nothing can be opened.
    STATIC = pathlib.Path(sys._MEIPASS) / "static"
else:
    STATIC = pathlib.Path(__file__).resolve().parent / "static"

MAGIC = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8"}

# What discover_cache.json calls each section, and what to call it on
# screen. The file is a *dictionary* keyed by these names, each holding
# {at, rows} - reading it as a list walks the keys instead, which are
# strings, so every row is filtered out and the page shows nothing
# against 1,287 cached titles. That was the bug.
# **No Latest Chapters and no Reading row** - the owner, 1 October 2026:
# "remove the Latest Ch row in discover page also the Reading row, and
# make the Other as Other Readings". Both caches stay (the reading
# catalogue and the schedule read them, and _PREWARMED_SECTIONS still
# warms them); only the rows are gone from this page.
# **The order is his**, 9 December 2026: "change the Discover page rows sort
# to: Movies Collections, Movies, Series, Anime, Manga, Manhwa, Manhua,
# Novels". Movies Collections is not a discover_cache.json section - _discover
# puts it ahead of these from helpers/film_collections.
DISCOVER_SECTIONS = (
    ("movie", "Movies"),
    ("series", "Series"),
    ("anime", "Anime"),
    ("medium:Manga", "Manga"),
    ("medium:Manhwa", "Manhwa"),
    ("medium:Manhua", "Manhua"),
    # **Novels, where Other Readings was** - the owner, 10 October 2026:
    # "in the discover, remove the other readings row and replace it with
    # Novels!". Not a discover_cache.json section: _discover lays the
    # Novels page's own cache (novel_sites.CACHE_FILE) in under this key.
    ("novels", "Novels"),
    # The Comics page's own cache, the same way (comic_sources.CACHE_FILE).
    ("comics", "Comics"),
)

# How many titles a Discover row holds - Netflix's Top 10 (see _discover).
TOP10 = 10


def _rows(name):
    try:
        rows = json.loads((DATA / name).read_text(encoding="utf-8-sig"))
    except Exception:
        return []                # a lost list, never a lost page
    return [r for r in rows if isinstance(r, dict)]


def _history(kinds):
    """Watch or read history, newest first.

    series.json holds only what has been *saved* - three entries on his
    machine against 41 in History - so a page built from saved entries
    alone looks empty while he has plainly been watching things.
    """
    wanted = tuple(k.lower() for k in kinds)
    rows = [r for r in _rows("history.json")
            if str(r.get("type", "")).lower() in wanted]
    rows.sort(key=lambda r: str(r.get("last_opened") or ""), reverse=True)
    return rows


# Every title's watched marks, rebuilt only when history.json changes.
# _row is called once per card and a page can be five hundred of them, so
# reading the file per card would be five hundred reads of the same list.
_MARKS = {"at": None, "index": {}}


def _marks():
    try:
        stamp = (DATA / "history.json").stat().st_mtime
    except OSError:
        stamp = None
    if _MARKS["at"] != stamp:
        found = {}
        for row in _rows("history.json"):
            marks = [str(k) for k in (row.get("watched") or []) if k]
            if not marks:
                continue
            # The row's own progress travels with its marks - see
            # _last_mark for the one case where it outranks them.
            said = str(row.get("progress") or "").strip()
            imdb = str(row.get("imdb_id") or "").strip()
            # By IMDb id as well, and the title key remembers whose id
            # it was: two works of one name (What Women Want, the film
            # and the series - the owner, 2 October 2026) must not share
            # ticks through the title. See _marked_progress's lookup.
            for key in (str(row.get("entry_id") or ""),
                        f"imdb:{imdb}" if imdb else "",
                        str(row.get("title") or "").strip().lower()):
                if key:
                    found[key] = (marks, said, imdb)
        _MARKS["index"] = found
        _MARKS["at"] = stamp
    return _MARKS["index"]


# **The episode after (season, number), across a season boundary when
# the map on disk says the season ended.** The owner, 6 September 2026:
# "the cards in the main page and the history still show S01E09" - the
# builders below wrote E+1 inside the season because, as their notes
# said, nothing stored knew how long a season was. Cinemeta's map does,
# and it is on disk (meta-series-<id>.json, written by the details page
# and the player), so the card reads it the way player._starting_episode
# now does: the next episode while the season has it, the next season's
# first when it has not and there is one, the watched episode itself
# when the last season is done, and the old E+1 only when no map exists.
_AIRED_CACHE = {}


def _aired_map(entry):
    """{season: highest aired episode} from the meta file on disk, or
    None. Cached per title against the file's mtime: Home and History
    ask for dozens of cards per draw."""
    imdb = str((entry or {}).get("imdb_id") or "").strip().lower()
    if not imdb.startswith("tt"):
        return None
    path = DATA / f"meta-series-{re.sub(r'[^a-z0-9]', '', imdb)}.json"
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    hit = _AIRED_CACHE.get(imdb)
    if hit and hit[0] == stamp:
        return hit[1]
    aired = {}
    try:
        from helpers import stremio
        body = json.loads(path.read_text(encoding="utf-8-sig"))
        videos = (body.get("meta") or {}).get("videos") or []
        # Undated announcement rows count as unaired too (2 October 2026,
        # Witch Hat Atelier's placeholder S2E1 - stremio.unaired_episodes).
        unaired = stremio.unaired_episodes(videos)
        for video in videos:
            if not isinstance(video, dict):
                continue
            season = int(video.get("season") or 0)
            number = int(video.get("number") or video.get("episode") or 0)
            if season < 1 or number < 1:
                continue
            if (season, number) in unaired:
                continue
            aired[season] = max(aired.get(season, 0), number)
    except Exception:
        aired = {}
    _AIRED_CACHE[imdb] = (stamp, aired or None)
    return aired or None


def _season_step(entry, season, number):
    """The label for the episode after (season, number) - see _AIRED_CACHE."""
    aired = _aired_map(entry)
    # **A mark on an episode that has not aired** is clamped the way
    # player._apply_meta_bounds clamps a request for one: the last real
    # season at its last aired episode. 2 October 2026: the player had
    # stepped into Witch Hat Atelier's undated placeholder S2E1 and
    # ticked it, and the card read S02E02 for a season that has not
    # aired (stremio.unaired_episodes).
    if aired and season > max(aired):
        season = max(aired)
        number = int(aired[season])
    elif aired and season in aired and number > int(aired[season]):
        number = int(aired[season])
    following = f"S{season:02d}E{number + 1:02d}"
    if not aired or season not in aired:
        return following
    if number + 1 <= int(aired[season]):
        return following
    if int(aired.get(season + 1) or 0) >= 1:
        return f"S{season + 1:02d}E01"
    return f"S{season:02d}E{number:02d}"


def _last_mark(marks, kind="", said="", entry=None, following=True):
    """**The episode or chapter he is on, not the one he finished.**

    The owner, 3 September 2026: *"make the ep and season number on the
    cards on main page, saved and all pages display the progress, shows
    the ep you are watching right now not the one you finished!"* - so
    the furthest tick plus one, which is where Continue on the same card
    already takes him (web_pages._next_chapter_index does exactly this
    at the other end, one index *newer* than the furthest read).

    A tick means finished: history.set_watched is called when the reader
    opens a chapter and when the player crosses its watched threshold.
    So "S01E05 ticked" and "showing S01E05" disagreed with the ring
    beside it, which opened E6 - the number said the past and the button
    meant the present.

    The furthest tick is what the next one is counted from, and the two
    shapes are told apart the way history writes them: episodes as
    `season:number` (history.episode_key) and chapters as `c<number>`.
    Compared as numbers, never as text - "c964" against "c1185" sorts
    the wrong way as text and 1185 is the one he has read.

    A season boundary is not guessable here (nothing in history.json
    says how many episodes a season has), so E+1 is offered inside the
    same season; the player corrects itself the moment the next episode
    is actually opened and writes its own mark.
    """
    episodes, chapters = [], []
    for mark in marks:
        if ":" in mark:
            season, _, number = mark.partition(":")
            try:
                episodes.append((int(season), int(number)))
            except ValueError:
                pass
        elif mark[:1] in ("c", "C"):
            try:
                chapters.append(float(mark[1:]))
            except ValueError:
                pass
    # **An episode number for something watched, a chapter for something
    # read - never the other.** Found 3 September 2026 on a screenshot of
    # Discover from the source run: the *anime* One Piece card read "1999
    # Ch 1191", which is the chapter of the manga he is reading. `_marks`
    # is indexed by lowercased title as well as by id, and "one piece" is
    # one string for two works on two different sides of the app, so the
    # anime card inherited the manga's ticks.
    #
    # The shape of the mark is what tells them apart, and the entry
    # already knows which shape it wants - the same rule
    # web_pages._find applies to the other half of this collision (a
    # reading card that opened the anime's details page). A video entry
    # with only chapter marks against its name now says nothing, which
    # is the honest answer.
    reading = str(kind or "").strip().lower() in READING_KINDS
    # **A season-0 mark is not a position and is dropped here.** The
    # owner, 4 September 2026, testing Jujutsu Kaisen: marking episode 1
    # showed S01E02 and unmarking it showed a number out of nowhere.
    # Measured on that title's own history row, live: its ticks are
    # `0:1 0:2 0:3 0:4 0:6 0:7 0:8` plus the `1:1` he had just added -
    # seven marks whose season is 0 because the release they were written
    # from named none (history.episode_key stores 0 then). Taking the max
    # over all of them gave (1,1) while `1:1` was there and (0,8) the
    # moment it was not, which is the whole of "where did that come
    # from?". A mark with no season cannot be placed against one that has
    # one, so it does not get a vote.
    episodes = [(s2, n) for s2, n in episodes if s2 >= 1]
    if episodes and not reading:
        season, number = max(episodes)
        # **A tick list is only a position when it runs from the start.**
        # The owner, 4 September 2026: "when I selected the 1st ep as
        # watched then as unwatched the issue happened again!!"
        #
        # Unmarking episode 1 *clears* the entry's progress
        # (details._clear_video_progress, because correct_progress
        # refuses a zero episode), so this fallback is asked again - and
        # with fifty older ticks still on the row it answered S01E51 for
        # a title he had just declared himself at the start of.
        #
        # `max + 1` says "where you are" only if everything below it is
        # ticked too; a set with holes is a set of episodes, which is
        # what history.py says it is. So the run is checked, and a
        # broken one offers nothing rather than a number nobody meant.
        run = {n for s2, n in episodes if s2 == season}
        if len(run) != number or min(run) != 1:
            return ""
        # **A season of 0 is "no season", and it loses to what the entry
        # says about itself.** The owner, 4 September 2026, twice: first
        # a card reading **S00E52**, then the same card reading **E52**
        # with "I am watching ep 1 maybe this is why!".
        #
        # history.episode_key writes `season:number` and stores 0 when
        # the release named no season, so such a mark carries a number
        # with nothing to anchor it - and measured over his own
        # history.json, exactly **one** of the twelve rows that have
        # episode marks has them in this shape, with fourteen of them
        # against a stored progress of S01E01. A number nothing agrees
        # with is worse than the entry's own answer, so `said` wins when
        # it has one; a row with no progress of its own still gets the
        # episode, which is all there is to give.
        return _season_step(entry, season, number)
    if chapters and (reading or not kind):
        # ":g" so 1185.0 reads "1186" and a half chapter (1185.5) reads
        # "1186.5" rather than being rounded into a chapter that is not
        # the next one. `following=False` is the reading card's rule
        # (see _progress_text): the chapter itself, not the one after.
        return f"Ch {max(chapters) + (1 if following else 0):g}"
    return ""


def _marked_progress(entry, following=True):
    """This entry's furthest tick, or "" if it has none.

    The id is asked first and the title second: an id names one work,
    while a title can name two (see _last_mark for the anime that wore
    the manga's chapter number). The entry's own type is carried through
    so a mark of the wrong shape is not offered at all.
    """
    index = _marks()
    kind = str(entry.get("type") or "")
    imdb = str(entry.get("imdb_id") or "").strip()
    for key in (str(entry.get("id") or entry.get("entry_id") or ""),
                f"imdb:{imdb}" if imdb else "",
                str(entry.get("title") or "").strip().lower()):
        if key and key in index:
            marks, said, theirs = index[key]
            if imdb and theirs and theirs != imdb:
                continue        # another work that shares the name
            # The entry's own progress, if it has one, else the history
            # row's - either is an answer a season-0 mark must beat.
            found = _last_mark(marks, kind,
                               str(entry.get("progress") or "").strip() or said,
                               entry=entry, following=following)
            if found:
                return found
    return ""


_SAID_RE = re.compile(r"^[Ss](\d+)[Ee](\d+)$")


def _one_on(said, reading, entry=None):
    """The number a card shows, given the furthest **finished** one.

    Two facts that were not lined up before, and the whole of "readings
    progress ch in the main page cards do not reflect real" (the owner,
    4 September 2026):

      * an entry's stored `progress` is what was last *opened or ticked*
        - tracker._write_progress is called by the reader with the
          chapter it opened and by the mark menu with the one marked, and
          details' own facts line calls it "read up to";
      * `_last_mark` reports the furthest tick **plus one**, which is his
        rule from 3 September: "shows the ep you are watching right now
        not the one you finished".

    So the same shelf printed Kingdom as "Ch 884" off the entry and
    "Ch 885" off its ticks - one card, one number, two meanings. Both
    are finished-positions; this is the single place either becomes the
    one he is on.

    **S01E01 is the not-started state and is shown as itself**, his ask
    the same day, with a screenshot: "when 1st ep season one is marked as
    unwatched that means that the user did not watch anything in this
    watchable yet so stop showing these random numbers and just show
    S01E01 and make it start there when resuming". So S01E01 is what a
    card says when nothing has been watched (see _progress_text), and a
    *stored* S01E01 - episode one watched - reads S01E02, which is the
    episode he is on. The two states are one apart and both say a true
    thing, which is what the earlier "show nothing at all" could not.

    A season boundary is not guessable here (nothing stored says how
    many episodes a season has), so E+1 stays inside the season - the
    same rule, and the same reason, as _last_mark's.
    """
    said = str(said or "").strip()
    if not said:
        return ""
    if reading or said.replace(".", "", 1).isdigit():
        try:
            number = float(said.split()[-1].lstrip("Cch "))
        except (TypeError, ValueError):
            return said if said.lower().startswith("ch") else f"Ch {said}"
        if number <= 0:
            return ""
        return f"Ch {number + 1:g}"
    found = _SAID_RE.match(said)
    if not found:
        return said                 # a shape nothing here writes - left alone
    season, number = int(found.group(1)), int(found.group(2))
    if season <= 0 or number <= 0:
        return ""
    return _season_step(entry, season, number)


def _starts_at_one(entry):
    """Whether "nothing confirmed" on this entry means S01E01.

    True for any anime or series **this app has a record of** - a saved
    entry, a History row, a schedule row it opened. What it excludes is a
    catalogue row: a Discover card carries a title, a poster and an
    imdb_id and nothing else, and must not be given a progress line it
    never had. A film has no episode to be on, and a game, app or website
    is not a watchable at all - both go through this same function.

    Widened from "saved only" on 4 September 2026, because the two cards
    he photographed reading S01E52 and S01E05 are **not saved** - neither
    is in series.json - so the saved-only gate left them on exactly the
    tick-and-guess path the rule exists to end.
    """
    if str(entry.get("type") or "").strip().lower() not in ("anime", "series"):
        return False
    return bool(entry.get("id") or entry.get("entry_id") or entry.get("key")
                or entry.get("last_opened") or entry.get("progress"))


# The saved entries, by id and by lowercased title, rebuilt only when
# one of the two files moves. _row is called once per card and a
# catalogue page is hundreds of them, so resolving a twin per card
# against _rows() would be two file reads each - 1800 on a full Discover
# page. Same shape, and the same reason, as _MARKS above.
_TWINS = {"at": None, "watch": {}, "read": {}}


def _twin_index():
    stamps = []
    for name in ("series.json", "tracker.json"):
        try:
            stamps.append((DATA / name).stat().st_mtime)
        except OSError:
            stamps.append(None)
    stamp = tuple(stamps)
    if _TWINS["at"] != stamp:
        for side, name in (("watch", "series.json"), ("read", "tracker.json")):
            found = {}
            for saved in _rows(name):
                for key in (str(saved.get("id") or ""),
                            str(saved.get("title") or "").strip().lower()):
                    if key:
                        found.setdefault(key, saved)
            _TWINS[side] = found
        _TWINS["at"] = stamp
    return _TWINS


def _saved_twin(entry):
    """The saved row this one is a copy of, by id or by title, or None.

    A History row, a schedule row and a Home card can all name the same
    work, and only one of them is the store that gets written when
    progress moves. Resolving to it here is what stops the same title
    reading one number in History and another on Home - and stops the
    live patch (which sends every row through _progress_text, see
    _progress_now) disagreeing with the card it lands on.

    Kept to the entry's own side: "One Piece" is a manga he reads and an
    anime he does not have, and a title is one string for both (see
    _saved_titles for the third face of that collision).
    """
    side = _row_side(str(entry.get("type") or ""))
    if not side:
        return None
    index = _twin_index()[side]
    imdb = str(entry.get("imdb_id") or "").strip()
    film = str(entry.get("type") or "").strip().lower() in ("movie", "movies")
    for key in (str(entry.get("id") or entry.get("entry_id") or ""),
                str(entry.get("title") or "").strip().lower()):
        if key and key in index:
            saved = index[key]
            # A title hit is not a twin across an IMDb id or the film/
            # series line - What Women Want is a 2000 film and three
            # series (the owner, 2 October 2026; web_pages._find).
            theirs = str(saved.get("imdb_id") or "").strip()
            if imdb and theirs and theirs != imdb:
                continue
            kind = str(saved.get("type") or "").strip().lower()
            if side == "watch" and entry.get("type") and kind                     and film != (kind in ("movie", "movies")):
                continue
            return saved
    return None


def _progress_text(entry):
    """The number under a card: **the one Continue will open.**

    That is the whole rule now, and it is the one the owner keeps asking
    for in different words - 3 September, "shows the ep you are watching
    right now not the one you finished", and 4 September, with a
    screenshot of two cards reading S01E52 and S01E05: "when 1st ep
    season one is marked as unwatched that means that the user did not
    watch anything in this watchable yet so stop showing these random
    numbers and just show S01E01 and make it start there when resuming".

    So the card is written against player._starting_episode, which is
    what actually opens when he presses the round button:

        confirmed S01E02  -> plays S01E03  -> the card says S01E03
        nothing confirmed -> plays S01E01  -> the card says S01E01

    Three things it therefore does **not** do, each of which produced one
    of his reports:

      * **it does not read a tick list as a position.** Unmarking episode
        1 clears the entry's own number (details._clear_video_progress),
        and the fallback to ticks then answered with every older mark
        still on the row - 51 of them on one card, 4 on the other, which
        is his S01E52 and S01E05 exactly. `_starting_episode` never looks
        at ticks, so neither does this.
      * **it does not state an unconfirmed number as fact.** An
        unverified `progress` is a lookup's guess at the latest episode
        *aired* (tracker._progress_display says so, and refuses it too),
        and `_starting_episode` refuses it as well - it plays S01E01.
      * **it does not read a reading entry's `progress`.** For manga that
        field holds the *site's newest chapter*; the chapter he has read
        is `last_watched_chapter` (tracker._write_progress). Measured on
        his own file: Kingdom `progress` 884 against `last_watched_chapter`
        883, Survival 302 against 295, The Eternal Supreme no progress at
        all against 558 - which is why nothing he did to a chapter ever
        moved that number.

    Every row is resolved to its saved twin first, so the same title
    cannot read one number in History and another on Home.
    """
    entry = _saved_twin(entry) or entry
    kind = str(entry.get("type") or "").strip().lower()
    # A film has no episode to be on - tracker.UNTRACKED_TYPES, and the
    # Qt card returns "" for one. Said here because the rule below hands
    # a video row S01E01 when nothing is confirmed, and every film in
    # History carries a stored "S01E01" that means only "opened".
    if kind == "movie":
        return ""
    if entry.get("show_last_watched") is False:
        return ""                   # his own per-entry tick in Add/Edit

    if kind in READING_KINDS:
        chapter = entry.get("last_watched_chapter")
        said = f"{chapter:g}" if chapter else ""
        if not said:
            # A History row has no `last_watched_chapter` - it is not a
            # saved entry - and its own `progress` *is* his position,
            # written by the reader as it opened the chapter. The two
            # stores are told apart by shape, which is how they are
            # actually written: history formats it ("Ch 883"), a tracker
            # entry keeps the site's release count bare ("884").
            raw = str(entry.get("progress") or "").strip()
            said = raw if raw[:1].lower() == "c" else ""
        # **The chapter he last read, not the next one.** The owner, 1
        # October 2026: "make the readings in the cards, show the last ch
        # watched not the next to watch". Reading only - a video card
        # still says the episode Continue plays (his 3 September rule
        # above stands for those). Continue itself is unchanged: it opens
        # the chapter after this one, asking the site first when this is
        # the newest it knows (web_pages._continue).
        if said:
            try:
                number = float(said.split()[-1].lstrip("Cch "))
            except (TypeError, ValueError):
                return said if said.lower().startswith("ch") else f"Ch {said}"
            if number > 0:
                return f"Ch {number:g}"
        return _marked_progress(entry, following=False)

    # Video. Only a *confirmed* number counts, and it counts as finished,
    # so the card says the one after it - which is the one Continue
    # opens. Everything else is S01E01, for the same reason: that is what
    # player._starting_episode plays when there is nothing confirmed.
    if entry.get("progress_verified"):
        found = _one_on(str(entry.get("progress") or "").strip(), False, entry)
        if found:
            return found
    elif not entry.get("id"):
        # **No saved store, so the ticks are the record.** He marked
        # episode 1 of Jujutsu Kaisen - a title he has not saved - and
        # expected S01E02, which is right: nothing else knows he watched
        # it. A saved entry is the other way round and deliberately so;
        # its own number is the record, and a tick list that disagrees
        # with an emptied one is the stale marks that read S01E52.
        #
        # _last_mark is strict about what counts: a clean run from
        # episode 1, no season-0 marks. Anything else falls through to
        # S01E01, which is what Continue would play.
        found = _marked_progress(entry)
        if found:
            return found
    return "S01E01" if _starts_at_one(entry) else ""


def _year_text(entry):
    """This entry's year, with an open range closed - see
    backend.years_text, which is the one rule for every surface."""
    return backend.years_text(entry.get("year"))


def _entry_kind(entry) -> str:
    try:
        from helpers import anime_kind
        return anime_kind.kind_of(entry, read_meta=False)
    except Exception:
        return str((entry or {}).get("type") or "")


def _row(entry, kind="title", resume=False):
    """One entry, as the page wants it.

    `kind` is what the app should *do* with a click, decided here where
    the source file is known rather than guessed at the far end. A game
    launches, an app or website opens its targets, everything else opens
    the details page - and getting that wrong sent a clicked game to
    another title's episode list.
    """
    # The tick wins over `progress`: see _last_mark for why they differ
    # and why the difference read as marking being broken.
    progress = _progress_text(entry)
    bits = [_year_text(entry), progress,
            str(entry.get("quality") or "").strip()]
    # **The meta line, and the same line with the number left out.**
    # A mark written by the reader, the player or the details page has
    # to move this number *without* redrawing the page (the owner, 3
    # September 2026: "make the ep and season / ch numbers change
    # immediately when marked as watched/unwatched"), and a page that is
    # redrawn loses the scroll and the rows a catalogue has paged in. So
    # the card carries the parts either side of the number as well, and
    # app.js re-joins them against /api/progress - see `progressInto`.
    others = [b for b in (bits[0], bits[2]) if b]
    # Whether the cover offers a continue ring. Home gave every tracker
    # medium two targets (the owner's ask - anime, series and movies used
    # to be one); games, apps and websites have nothing to resume, and
    # neither does a Discover row, which is not in the library at all -
    # `resume` is opt-in per section for exactly that reason.
    return {
        "kind": kind,
        "resume": bool(resume),
        "id": str(entry.get("id") or entry.get("entry_id")
                  or entry.get("key") or ""),
        "title": str(entry.get("title") or entry.get("name") or "").strip(),
        # The title's kind, not the row's it came from (helpers/anime_kind):
        # a History row or an old save of an anime reads Anime everywhere.
        "type": _entry_kind(entry),
        "meta": "  ".join(b for b in bits if b)[:40],
        "prog": progress,
        "metabase": "  ".join(others)[:40],
        # For the filter's genre checkboxes - see _row_genres.
        "genres": _row_genres(entry),
        # A cover the site named small - the card asks for a better one
        # rather than this page waiting on it. See _thin_cover.
        "thin": _thin_cover(entry),
        "cover": backend.cover_url(
            entry, "comics.json" if kind == "comicsite" else None),
        # **The picture's real address, beside the proxied one.** The
        # owner, 3 September 2026: "when I press on a card on the genre
        # and cast pages, it shows me the ep list correctly but the bg
        # image and the logo are not loading."
        #
        # A card clicked on one of those pages has no saved entry to
        # find, so the app builds a transient one - and it was building
        # it with `cover_url: ""`. The details page's ground is a blur of
        # *the entry's own cover* (details._seed_backdrop_from_cover),
        # resolved through `cover_path` then `cover_url`/`poster`, so an
        # entry carrying neither opens on flat black however good the
        # card that opened it looked. `cover` cannot stand in for it:
        # that is this server's `/img/<token>`, which means nothing to
        # helpers/images' cache.
        "art": _remote_art(entry),
        "url": str(entry.get("url") or ""),
        "imdb": str(entry.get("imdb_id") or ""),
        # Read by _drop_restricted on the way out and never sent.
        "restricted": _restricted_entry(entry),
    }


def _restricted_entry(entry) -> bool:
    if _row_side(entry.get("type")) == "read":
        return False
    try:
        from helpers import anime_genres
        return anime_genres.is_restricted(entry)
    except Exception:
        return False


def _drop_restricted(body):
    """Every card an answer carries, without the titles this app does not
    show - the owner, 15 October 2026: "do not even show them or show
    their cards anywhere at all". Every /api/ answer passes through here,
    so a row from the catalogue index, the browse cache, a cast page or a
    search is caught whatever route built it (anime_genres.is_restricted
    decides; _row marks). Measured on his data: 14 rows of 7,218."""
    if isinstance(body, dict):
        body.pop("restricted", None)
        for value in body.values():
            _drop_restricted(value)
    elif isinstance(body, list):
        body[:] = [item for item in body
                   if not (isinstance(item, dict) and item.get("restricted"))]
        for item in body:
            _drop_restricted(item)
    return body


def _remote_art(entry):
    """The entry's picture as the rest of the app knows it: an http URL,
    or a path on this machine. Empty when it has neither."""
    for key in ("cover_url", "poster", "cover", "image", "art"):
        value = str(entry.get(key) or "").strip()
        if value.startswith("http"):
            return value
    for key in ("cover_path", "cover", "poster"):
        value = str(entry.get(key) or "").strip()
        if value and not value.startswith("http"):
            return value
    return ""


# The three files a card's *look* depends on: what has been ticked, and
# what is in the library. A page patches itself against them rather than
# being redrawn - see app.js progressInto.
LIVE_FILES = ("history.json", "series.json", "tracker.json")


def _live_stamp():
    marks = []
    for name in LIVE_FILES:
        try:
            marks.append(int((DATA / name).stat().st_mtime_ns))
        except OSError:
            marks.append(0)
    return marks


def _progress_now():
    """Every marked title's current number, and what is saved.

    Keyed exactly as `_marked_progress` looks one up - the entry id and
    the lowercased title - so a card can be matched by whichever of the
    two it carries.

    `saved` is here for the same reason the numbers are. The owner, 3
    September 2026: *"the color of year and rating changes colors in the
    cards in the watch pages, but ... they do not change immediately
    when I save or unsave, I need to go to another page then it will
    refresh"*. That colour is `_grid_row`'s `saved` flag, and it is the
    only mark on a catalogue card saying "you have this" - so it moves
    with the numbers, off the same answer, without the page being
    redrawn.

    `stamp` covers all three files (LIVE_FILES), so the page can tell an
    answer it has already applied from a new one.
    """
    stamp = _live_stamp()
    # **Both shapes per key, because a key can name two works.** The
    # page patches a card by id or by lowercased title (app.js
    # progressInto) and the card knows its own type, so the answer
    # carries the episode form and the chapter form separately rather
    # than picking one here - "one piece" is a manga and an anime.
    #
    # **The saved row wins over the history row of the same name.**
    # Measured 4 September 2026 on two screenshots of the same Home,
    # seconds apart: the shelf drew Reacher S01E02 / Kingdom Ch 884 -
    # `_row`, off series.json and tracker.json - and this answer then
    # patched them to S01E01 and Ch 883, which are history.json's copies
    # of the same numbers, one step behind. Every visit to Home therefore
    # showed the right number and quietly walked it backwards, which is
    # the shape of every "still shows that 5" report. history.json is
    # written when something is *opened*; the saved entry when progress
    # is *edited*, so the two disagree until the next open catches up.
    # **One answer, computed the one way.** The owner, 4 September 2026,
    # with a second screenshot of the same two cards: "STILL THERE THE
    # ISSUE".
    #
    # This used to re-derive the number here - the saved row's, else the
    # history row's, else the ticks - and every time _progress_text's
    # rule changed, this one did not. It is why a History row drawn
    # S01E01 was patched to S01E02 a second later, and why the earlier
    # walk (Reacher drawn S01E02, patched to S01E01) happened at all.
    #
    # So the rows themselves go through _progress_text, exactly as `_row`
    # sends them, and the patch cannot say anything the card would not.
    # Saved entries are applied last so they win over a History row of
    # the same name - the saved store is the one that gets written when
    # progress moves, and it is what the card was drawn from.
    marks, read = {}, {}
    for row in _rows("history.json") + _rows("series.json") + _rows("tracker.json"):
        side = _row_side(str(row.get("type") or ""))
        if not side:
            continue
        said = _progress_text(row)
        if not said:
            continue
        into = read if side == "read" else marks
        for key in (str(row.get("id") or row.get("entry_id") or ""),
                    str(row.get("title") or "").strip().lower()):
            if key:
                into[key] = said

    return {"stamp": stamp,
            # Exactly what the card says, because it is the same call -
            # see _progress_text, which is the single rule for the number
            # under every card in this app.
            "marks": marks,
            "read": read,
            # Both sides, kept apart: a card knows its own type and the
            # page picks the list its side asks for - see _saved_titles
            # for the anime that wore the manga's accent.
            "saved": sorted(_saved_titles("watch")),
            "saved_read": sorted(_saved_titles("read"))}


# Reading genres live in their own map, title -> [tags], written by
# helpers/discover as MangaDex answers about each title
# (discover._save_reading_meta). Video rows carry theirs on the row
# already, out of Cinemeta's meta. Re-read only when the file moves: it
# is 936 titles on his machine and a page asks about sixty of them.
_READING_GENRES = {"at": None, "map": {}}


def _reading_genres():
    path = DATA / "reading_meta.json"
    try:
        stamp = path.stat().st_mtime
    except OSError:
        stamp = None
    if _READING_GENRES["at"] != stamp:
        found = {}
        try:
            body = json.loads(path.read_text(encoding="utf-8-sig"))
            for title, names in (body.get("genres") or {}).items():
                if isinstance(names, list) and names:
                    found[str(title).strip().lower()] = [str(n) for n in names]
        except Exception:
            found = {}
        _READING_GENRES["map"] = found
        _READING_GENRES["at"] = stamp
    return _READING_GENRES["map"]


# **The genres a page offers to tick, whether or not its loaded rows
# happen to carry them.** The owner, 4 September 2026: "add to the watch
# and read pages genres in the filter, like add to anime filter: Romance
# and other genres."
#
# Built from the rows alone, the Anime page offered six ticks - the
# genres its thirty cached rows happened to name - and Romance was not
# among them. These are the two vocabularies the app already browses by:
# Cinemeta's genre catalogs on the watch side (the same names
# details.GenreBrowsePage opens) and MangaDex's tags on the read side,
# less the ones discover.BLOCKED_GENRES filters out everywhere else.
#
# A tick with nothing loaded behind it is not a dead end: the page asks
# the genre route for it and merges what comes back (app.js pullGenre),
# which is the same source the genre page uses.
WATCH_GENRES = ("Action", "Adventure", "Animation", "Comedy", "Crime",
                "Documentary", "Drama", "Family", "Fantasy", "History",
                "Horror", "Music", "Mystery", "Romance", "Sci-Fi",
                "Sport", "Thriller", "War", "Western")
READ_GENRES = ("Action", "Adventure", "Comedy", "Drama", "Fantasy",
               "Historical", "Horror", "Isekai", "Martial Arts",
               "Mystery", "Psychological", "Romance", "School Life",
               "Sci-Fi", "Slice of Life", "Sports", "Supernatural",
               "Thriller", "Tragedy")


def _genre_choices(side):
    return list(READ_GENRES if side == "read" else WATCH_GENRES)


# How many genres a card carries. The filter builds its checkbox list
# from what the page's rows actually name, so this only bounds the
# payload - six is more than any of these sources puts on one title
# that is worth ticking.
# Room for Cinemeta's three and AniList's additions on an anime row (up
# to five more measured in the seed): at 6 an appended Romance could be
# the one cut off, and the page's filter would hide the card.
ROW_GENRES = 10


def _row_genres(entry):
    """This row's genres, for the filter's checkboxes.

    The owner, 4 September 2026: "add to the filters a checkbox for each
    genre like Romance and etc...". A video row already carries them
    (discover._video_row copies Cinemeta's); a reading row does not, and
    its tags are in reading_meta.json under the lowercased title - the
    same map the reading genre browse reads.
    """
    names = entry.get("genres") or entry.get("genre") or []
    if isinstance(names, str):
        names = [names]
    # An anime row also carries AniList's genres, or the page's own
    # filter hides the rows the genre route just returned for being
    # Cinemeta-tagged "Animation / Comedy / Drama" - helpers/anime_genres.
    try:
        from helpers import anime_genres
        names = anime_genres.merged(dict(entry, genres=list(names)))
    except Exception:
        pass
    if not names and _row_side(entry.get("type")) == "read":
        names = _reading_genres().get(
            str(entry.get("title") or "").strip().lower(), [])
    out, seen = [], set()
    for name in names:
        name = str(name or "").strip()
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            out.append(name)
        if len(out) >= ROW_GENRES:
            break
    return out


def _person_row(row):
    """One face as a card - `kind` "person", so a click opens that name's
    own page rather than a details page it has no entry for.

    The owner, 3 September 2026: *"add cast for discover page and the
    search page also with anime, series and etc... also to the search
    suggestion, and take their images from IMDB or TMDB or any API"*.
    TMDB is the API: it is the only one of the two that publishes a
    person endpoint without an account (IMDb has no public API at all),
    and this app already carries a TMDB read token for artwork, so the
    faces cost no new key - see helpers/people.
    """
    return {"kind": "person",
            "resume": False,
            "id": "",
            "title": str(row.get("title") or ""),
            "type": "Person",
            # What they are known for, which is what tells two faces
            # apart. No progress and no year on a person, so `metabase`
            # is the same line and the live progress patch leaves these
            # cards alone.
            "meta": str(row.get("note") or "")[:40],
            "prog": "",
            "metabase": str(row.get("note") or "")[:40],
            "cover": backend.remote_url(row.get("poster") or ""),
            "url": "",
            "imdb": ""}


CAST_LIMIT = 20


def _cast_section(query=""):
    """The Cast row for Discover (nothing typed) or a search (a query).

    Its own section rather than rows mixed into the others: a face is
    not a title, it opens a different page, and a card that looks like
    the rest but behaves differently is the trap _row's `kind` exists to
    avoid. Empty when TMDB has no token or nothing answers, and an empty
    section is simply not drawn (app.js sectionsInto).
    """
    try:
        from helpers import people
        rows = (people.search(query, CAST_LIMIT) if query
                else people.popular(CAST_LIMIT))
    except Exception:
        return None
    rows = [r for r in rows or [] if r.get("title")]
    if not rows:
        return None
    return {"title": f"Cast  ({len(rows)})", "style": "person",
            "rows": [_person_row(r) for r in rows]}


# One resolved cover per (title, page url), for the life of the process.
# A search is re-run on every keystroke the owner commits and a card is
# re-drawn on every visit; the chain behind this is up to three requests
# and must be paid once.
_CARD_COVERS = {}
_CARD_COVER_CAP = 400


# A season suffix, for _cover_titles. Deliberately anchored to the end
# and deliberately not matching "Part": a cour split ("Season 3 Part 2")
# is still season 3, which is the same reason anilist._SEASON_NUMBER_RE
# leaves Part alone.
_SEASON_TAIL_RE = re.compile(
    r"\s*(?::|-)?\s*(?:season\s*\d+|s\d+|\d+(?:st|nd|rd|th)\s*season)\s*$",
    re.IGNORECASE)


def _cover_titles(title):
    """The names to try for one title's *artwork*, best first.

    **Only ever for art.** The owner, 4 September 2026, asked for the one
    schedule row a forced-failure test could not recover: "Link Click
    Season 3" is a real title with no catalogue entry of its own, so
    cover_fetch answered nothing and the row stayed blank while its two
    neighbours healed.

    Dropping a trailing season is exactly the shortened variant
    `.claude/rules/integrations.md` forbids for *identity* - asking
    Wikidata for "Bleach" instead of "Bleach: Thousand-Year Blood War"
    scored the 2004 series at 1.00 and pinned the wrong pages onto the
    entry, permanently. A cover is not identity: the franchise poster is
    the right picture for a season of it, nothing is written back onto
    the entry, and the alternative on screen is an empty rectangle. So
    the full title is asked first and always, and the shortened form is
    only ever a fallback for the picture.
    """
    title = str(title or "").strip()
    if not title:
        return []
    names = [title]
    short = _SEASON_TAIL_RE.sub("", title).strip(" -:–—")
    if short and short.lower() != title.lower() and len(short) >= 3:
        names.append(short)
    return names


def _card_cover(title, page_url, thin=False, imdb_id="", kind=""):
    """Art for one card the sweep gave none for - or gave one that does
    not work.

    **Asked by the card, not by the search.** The owner, 3 September
    2026: "in the searching page the readings images are not loading" -
    measured that day, "solo leveling" comes back with thirteen rows and
    3asq's carries no `cover_url` at all, because Madara's search
    endpoint answers titles and URLs and no art. The Qt tracker never
    saw this: it called `fetch_manga_details` for the entry it saved,
    which is the chain that ends in a cover.

    Filling them *inside* the search was the first shape and it was
    measured and rejected the same hour: three runs of the real
    `_search` against his own sites went from a 1.33s median to 2.23s
    and 3.34s with a 5.62s worst case, because the chain is site round
    trips and the answer waited on all of them. Rule 7 says show what
    there is and fill the rest in, so the page draws the row at once
    with a blank slab and asks for this per card (app.js askForCover).
    Every blank reading card benefits, not only a search's: "kingdom"
    measured 16 rows without art.

    **Every candidate is fetched before it is offered, and that was
    measured too.** The first version answered with whichever URL the
    chain named and left the page to find out: on Hunter X Hunter it
    named MangaDex's cover, which this server cannot fetch without a
    browser User-Agent (`image fetch failed for uploads.mangadex.org:
    HTTPError` in his own log), so the card replaced a small-but-working
    250x350 with a 404 and went blank. A cover that cannot be fetched is
    not an answer, and proving it costs nothing that was not going to be
    paid anyway - the blob lands in the same on-disk cache the page's own
    request would have filled.
    """
    title = str(title or "").strip()
    page_url = str(page_url or "").strip()
    imdb_id = str(imdb_id or "").strip()
    kind = str(kind or "").strip().lower()
    key = (title.lower(), page_url, bool(thin), imdb_id, kind)
    if key in _CARD_COVERS:
        return {"cover": _CARD_COVERS[key]}

    # **A watched title asks a different chain, and it had none at all.**
    # The owner, 4 September 2026: "in the schedule page some of the
    # cover images do not load" and "the history still does not load
    # images". Neither page reproduced with his cache warm - every one of
    # the 39 schedule and 41 history rows answered 200 here. What his own
    # log holds is why: `image fetch failed for images.metahub.space:
    # HTTPError` and `image fetch failed for 3asq.online: TimeoutError`.
    # The page's capture-phase error handler then hides that <img> and
    # strips its src for good, so one timeout is a permanently blank row.
    #
    # A grid card has survived that since 3 September, because it asks
    # here for something better (app.js askForCover). A history or
    # schedule row had no such ask, and this route had nothing to answer
    # a video row with anyway - it is the reading chain end to end. So
    # the same `cover_fetch.resolve` the search suggestions have used
    # since 30 August answers those: TMDB by IMDb id, then the catalogue
    # by title, with the file landing in the same image_cache the rest of
    # the app reads.
    # **A person is not a media title.** `askForCover` asks this route
    # for any coverless card regardless of kind, and a face with no TMDB
    # profile photo fell into the video/anime fallback below, which
    # searches cover_fetch.resolve by *title* - so a person whose name
    # happens to match a show (TMDB's own "Kingdom" person entry, known
    # for "Icy Lake") got that show's poster on their card. Nothing here
    # can tell a person's card from a video card except `kind`, so it is
    # the one thing this route must trust before treating a title as a
    # thing with a poster.
    if kind == "person":
        _CARD_COVERS[key] = ""
        return {"cover": ""}
    # **Nor is a novel a manga.** The reading chain below asks MangaDex
    # and AniList by title, and for a novel they answer with its manga
    # adaptation's cover - a different work's picture on the card. A
    # novel's cover is its own site's; when that fails the card stays
    # blank, which is the honest answer.
    if kind in ("novel", "comic"):
        _CARD_COVERS[key] = ""
        return {"cover": ""}
    if kind and kind not in READING_KINDS:
        found = ""
        try:
            from helpers import cover_fetch
            want = "anime" if kind == "anime" else "video"
            for name in _cover_titles(title):
                path = cover_fetch.resolve("", imdb_id=imdb_id, title=name,
                                           kind=want, timeout=6)
                if path:
                    found = backend.local_url(str(path))
                    if found:
                        break
        except Exception:
            found = ""
        while len(_CARD_COVERS) >= _CARD_COVER_CAP:
            try:
                del _CARD_COVERS[next(iter(_CARD_COVERS))]
            except (StopIteration, KeyError, RuntimeError):
                break
        _CARD_COVERS[key] = found
        return {"cover": found}

    answer_url = ""
    try:
        from helpers import manga_sites
        site = (str((manga_sites.fetch_manga_details(
                    page_url, timeout=5, title=title) or {}).get("cover_url")
                    or "") if page_url else "")
        # **The two catalogues as two candidates, not one.** The chain
        # used to ask manga_sites._external_cover, which answers with
        # MangaDex's cover and asks AniList only when MangaDex has none -
        # so when MangaDex's cover is a stand-in (Hunter X Hunter, see
        # _placeholder_reason) there was nowhere further to go and the
        # card kept the site's 250x350 file. AniList is asked for its own
        # picture once MangaDex's is refused.
        from helpers import mangadex, anilist

        def catalogue_mangadex():
            try:
                return str(mangadex.fetch_cover_url(title, 5) or "") if title else ""
            except Exception:
                return ""

        def catalogue_anilist():
            try:
                return str(anilist.fetch_manga_cover(title, 5) or "") if title else ""
            except Exception:
                return ""
        # **catalogue_anilist is defined but deliberately left out of
        # `order`** (5 September 2026, the day after it was added). Every
        # AniList call goes through anilist._post's global throttle - one
        # request per _MIN_REQUEST_GAP (0.7s), enforced by a lock held
        # for the whole sleep - which is fine for the odd schedule or
        # Crunchyroll lookup this module was built for, and is not fine
        # for a catalogue page: a cold Manga/Manhwa/Manhua grid can have
        # a couple dozen rows whose MangaDex cover is missing or a
        # placeholder, and every one of them queued up behind that same
        # 0.7s-apart lock. Measured live on a first-ever page: two covers
        # in a row cost 19.5s and 27.6s, climbing as more rows joined the
        # queue, on a page whose *rows* had already drawn in 14ms - "the
        # grids take ages to load the first time, and going to another
        # page and back fixes it" was this, not a data problem, because
        # the second visit reads the resolved covers already sitting in
        # _CARD_COVERS. Revisit only behind a bound that keeps it out of
        # the live request path - a background/warm-pool enrichment that
        # updates _CARD_COVERS after the fact, not another catalogue this
        # function calls inline.
        #
        # **Which one is asked first depends on why we are asking.** A
        # row with *no* art wants the site's own cover for this exact
        # slug before anybody else's art for a matching title - that is
        # fetch_manga_details' own rule and the reason it exists. A row
        # whose art is too small for a card is a different question: the
        # site has already given what it has (Hunter X Hunter's 3asq
        # cover is the file `cover_250x350.jpg`, measured), so the
        # catalogue is asked first and the site's small file is what we
        # fall back to. Either way a candidate under the floor is
        # skipped while a better one is still untried, and nothing is
        # offered that could not be fetched.
        order = ([catalogue_mangadex, lambda: site] if thin
                 else [lambda: site, catalogue_mangadex])
        # **Two passes, not a running floor.** The first accepts only a
        # candidate big enough for a card; the second accepts whatever
        # can be fetched. So a thin row is never left with nothing when
        # the catalogue has no better picture than the site's own - it
        # keeps the small one it already had, which is still a picture.
        floors = [manga_sites.CARD_COVER_MIN_WIDTH, 0] if thin else [0]
        dead = set()
        for floor in floors:
            for get in order:
                candidate = manga_sites.upgrade_cover_url(get() or "")
                if not candidate or candidate in dead:
                    continue
                named = manga_sites.named_cover_width(candidate)
                if floor and named and named < floor:
                    continue
                # remote_url answers the *path* ("/img/<token>") and
                # fetch_image wants the bare token - passing one where
                # the other was wanted made every candidate look
                # unfetchable (found 3 September 2026: _card_cover
                # answered "" in 1.6s with nothing in the log, because
                # fetch_image's "no such token" path does not log).
                path = backend.remote_url(
                    candidate, _cover_headers(candidate, page_url))
                if not path:
                    continue
                blob, _kind = backend.fetch_image(path[len("/img/"):])
                if blob:
                    # **A picture that is not this title's cover is no
                    # cover** - see _placeholder_reason. The chain then
                    # goes on to the catalogue, as it does for no art.
                    why = _placeholder_reason(candidate, blob, title)
                    if why:
                        _say(f"cover: placeholder rejected for "
                             f"{title[:40]!r}: {why}")
                        dead.add(candidate)
                        continue
                    answer_url = path
                    break
                dead.add(candidate)   # proven unfetchable; do not retry
            if answer_url:
                break
    except Exception:
        answer_url = ""
    while len(_CARD_COVERS) >= _CARD_COVER_CAP:
        try:
            del _CARD_COVERS[next(iter(_CARD_COVERS))]
        except (StopIteration, KeyError, RuntimeError):
            break
    _CARD_COVERS[key] = answer_url
    return {"cover": answer_url}


# **A site's stand-in art is not a cover, and the chain must not stop on
# it** (5 September 2026, "placeholder-aware covers"). A scanlation host
# can answer a card's art request with something that is not this
# title's picture at all: a "no image" default, a lazy-loader's blank, a
# site logo, an error page with an image type on it. `_card_cover` used
# to accept anything that fetched, so a placeholder counted as "has a
# cover" and the catalogue was never asked. Measured on his six sites
# the same day (cover_census over browse and search rows): 3asq 21 rows,
# TeamX 57, Lava Scans 82, SWAT 60, Mangalek 30, Azora 70 - no cover URL
# repeated across titles, no two rows with the same bytes, no
# placeholder-named file, so none of them is doing it *today*; the
# guard is for the day one does, and it says so in the log when it
# fires. Four tells, each cheap because the bytes are already in hand:
#
#   * the file is named like a stand-in (placeholder, no-image, logo...);
#   * the body is not an image at all (an HTML error page);
#   * it is too small to be a cover - under COVER_MIN_EDGE on a side;
#     a real small cover (Lava Scans serves some at 160x229) is well
#     above this and is handled by the `thin` path, not here;
#   * the same bytes were already accepted as another title's cover -
#     one picture standing for two different titles is a stand-in.
#     Remembered per process (_COVER_BLOBS), never on disk.
def _say(message):
    """One line in atomic.log, and never a failure: this module reaches
    helpers lazily (see the route handlers), and a log line inside the
    cover chain's own try/except must not be the thing that empties a
    card."""
    try:
        from helpers import logs
        logs.info(message)
    except Exception:
        pass


_PLACEHOLDER_NAME_RE = re.compile(
    r"(placeholder|no[-_]?image|no[-_]?cover|nocover|noimg|no[-_]?thumb"
    r"|default[-_]?(cover|image|thumb|poster)|missing|blank\.|spinner"
    r"|loading\.|/logo[s]?[./_-]|[-_]logo\.)", re.I)
COVER_MIN_EDGE = 80
_COVER_BLOBS = {}
_COVER_BLOBS_CAP = 4000
# **A stand-in this app has seen with its own eyes, by its bytes.** The
# fifth tell, and the one that fired first: photographed on the frozen
# build the day the guard was written, his Manga page drew Hunter X
# Hunter's card as MangaDex's "You can read this at MANGADEX" picture.
# MangaDex files that image as the title's cover art (512x807, a
# perfectly portrait JPEG - no name, size, shape or colour rule tells it
# from a real cover; measured: 369 distinct colours against 16-291 for
# real covers), its API marks the title as ordinary (13 languages, a
# latest chapter), and the chain took it because the site's own cover
# was a thin 250x350. Berserk, Naruto and Bleach on MangaDex carry real
# covers, so it is per title, not per catalogue. **By what it looks
# like, not by its bytes**: an exact hash was tried first and never
# fired - the proxy hands the chain a re-encoding out of its own cache
# (59,480 bytes for a 148,640-byte CDN file, measured through
# backend.fetch_image), so no byte hash of the CDN file could match. A
# 16x16 average hash of the decoded picture (_ahash) is the same for all
# three size variants MangaDex serves (distance 0) and 72 bits from the
# nearest of 300 real pictures in his cache (median 119), so
# PLACEHOLDER_AHASH_MAX 16 refuses it on first sight, re-encoded or not,
# with room to spare. Anything the duplicate rule catches later joins
# the list on disk (COVER_PLACEHOLDERS_FILE) and stays refused across
# restarts.
KNOWN_PLACEHOLDER_AHASH = {
    # MangaDex's "You can read this at MANGADEX" cover, 5 September 2026,
    # in the two renditions seen that day: the 512x807 the CDN serves for
    # the URL now, and the 600x642 (cat logos in the corners) the proxy's
    # cache still held for the same URL from an earlier fetch - 110 bits
    # apart, which is why both are listed.
    "fffff81df80ff81ffbdff81ff007e0078001c003a0079f1780018001ffffffff",
    "1ff81ff8bffdfffffffff81ffc3ff01ff81ffffff00fffffffff3ffc1ff81ffc",
}
PLACEHOLDER_AHASH_MAX = 16
COVER_PLACEHOLDERS_FILE = "cover_placeholders.json"
_learned_placeholders = None


def _ahash(blob, image=None):
    """The picture's 16x16 average hash as 64 hex digits, or "" when it
    does not decode. Robust to re-encoding and to the size variant.

    Takes an already-decoded `image` when the caller has one - see
    _placeholder_reason, which used to decode the same blob twice (once
    for the size check, once more in here) and so paid a full JPEG/PNG
    decode - the expensive half of this check, measured ~3ms of the
    ~4ms total - a second time for every single cover on every reading
    page. Doubling the one cost this function cannot avoid is the whole
    difference between "a few ms" and "a few ms twice", multiplied by
    every card on the page."""
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QImage
        if image is None:
            image = QImage.fromData(bytes(blob))
        if image.isNull():
            return ""
        grey = image.convertToFormat(QImage.Format.Format_Grayscale8).scaled(
            16, 16, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        stride = grey.bytesPerLine()
        buf = grey.constBits()
        buf.setsize(stride * grey.height())
        raw = bytes(buf)
        pixels = [raw[y * stride + x] for y in range(16) for x in range(16)]
        mean = sum(pixels) / 256.0
        bits = "".join("1" if p >= mean else "0" for p in pixels)
        return f"{int(bits, 2):064x}"
    except Exception:
        return ""


def _ahash_distance(a, b) -> int:
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except (TypeError, ValueError):
        return 256


def _placeholder_hashes():
    """The known stand-ins: the seeded ones plus every hash the duplicate
    rule has proved on this machine, read once from disk."""
    global _learned_placeholders
    if _learned_placeholders is None:
        learned = set()
        try:
            from helpers import storage
            stored = storage.load(COVER_PLACEHOLDERS_FILE, [])
            learned = {str(h) for h in (stored or [])
                       if isinstance(h, str) and len(h) == 64}
        except Exception:
            learned = set()
        _learned_placeholders = learned
    return KNOWN_PLACEHOLDER_AHASH | _learned_placeholders


def _known_placeholder(digest):
    """The known stand-in this picture is within PLACEHOLDER_AHASH_MAX
    of, or ""."""
    if not digest:
        return ""
    for known in _placeholder_hashes():
        if _ahash_distance(digest, known) <= PLACEHOLDER_AHASH_MAX:
            return known
    return ""


def _remember_placeholder(digest):
    if not digest or _known_placeholder(digest):
        return
    _placeholder_hashes()
    _learned_placeholders.add(digest)
    try:
        from helpers import storage
        storage.save(COVER_PLACEHOLDERS_FILE, sorted(_learned_placeholders))
    except Exception:
        pass


def _placeholder_reason(url, blob, title):
    """Why `blob`, fetched for `url`, is not `title`'s cover - or ""."""
    try:
        path = urllib.parse.urlsplit(str(url or "")).path
        if _PLACEHOLDER_NAME_RE.search(path):
            return f"named like a stand-in ({path.rsplit('/', 1)[-1][:40]})"
        head = bytes(blob[:32]).lstrip()
        if head[:1] == b"<" or head[:5].lower() == b"<!doc":
            return "not an image (a page was sent)"
        image = None
        try:
            from PyQt6.QtGui import QImage
            image = QImage.fromData(bytes(blob))
            if not image.isNull():
                if image.width() < COVER_MIN_EDGE or image.height() < COVER_MIN_EDGE:
                    return f"too small ({image.width()}x{image.height()})"
        except Exception:
            image = None
        digest = _ahash(blob, image)
        if not digest:
            return ""
        known = _known_placeholder(digest)
        if known:
            return f"a known stand-in ({known[:12]})"
        owner = str(title or "").strip().lower()
        seen = _COVER_BLOBS.get(digest)
        if seen and owner and seen != owner:
            _remember_placeholder(digest)
            return f"the same picture already stands for {seen[:40]!r}"
        if owner and seen is None:
            while len(_COVER_BLOBS) >= _COVER_BLOBS_CAP:
                try:
                    del _COVER_BLOBS[next(iter(_COVER_BLOBS))]
                except (StopIteration, KeyError, RuntimeError):
                    break
            _COVER_BLOBS[digest] = owner
    except Exception:
        return ""
    return ""


# What a cover host wants to be asked with. urllib's default User-Agent
# is refused outright by MangaDex (measured: HTTPError on every
# uploads.mangadex.org cover) and the scanlation sites check the Referer
# - chapter_source has sent both for its pages since it was written, and
# a cover is the same kind of request.
def _cover_headers(url, page_url=""):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                             "AppleWebKit/537.36",
               "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}
    origin = ""
    try:
        parts = urllib.parse.urlsplit(page_url or url)
        if parts.scheme and parts.netloc:
            origin = f"{parts.scheme}://{parts.netloc}/"
    except Exception:
        origin = ""
    if origin:
        headers["Referer"] = origin
    return headers


def _people(query):
    """Faces for the window's search suggestions - the Qt panel's half
    of the same ask. Answered on its own route because the suggestion
    list is filled by helpers/global_search, not by this page."""
    section = _cast_section(str(query or "").strip())
    return {"rows": (section or {}).get("rows") or []}


def _saved_titles(side=""):
    """Titles already in the library, lowercased.

    The catalogue grid writes a saved row's meta line in ACCENT, which is
    the only mark on a card saying "you have this" - tracker._grid_record
    does the same test against the same three files.

    **Which file is asked depends on the side.** The owner, 3 September
    2026: *"the one piece anime date on the card on the anime pages has
    a teal color like it is saved while it is not saved"*. He reads the
    manga One Piece and does not have the anime, and this was one set
    over both files - so a title he keeps on one side of the app marked
    every card of that name on the other. The same collision put the
    manga's chapter number on the anime's card (see _last_mark) and sent
    a reading card to the anime's details page (web_pages._find); this
    is the third face of it.

    `side` is "watch", "read", or "" for the old both-files answer,
    which nothing should want and which is kept only so a caller that
    genuinely does not know a row's medium is not forced to guess.
    """
    files = {"watch": ("series.json",), "read": ("tracker.json",)}.get(
        side, ("series.json", "tracker.json"))
    found = set()
    for name in files:
        for entry in _rows(name):
            title = str(entry.get("title") or "").strip().lower()
            if title:
                found.add(title)
    # His own lists count as saved too (helpers/custom_lists).
    try:
        from helpers import custom_lists
        for one_side in ([side] if side in ("watch", "read") else ("watch", "read")):
            found |= custom_lists.titles(one_side)
    except Exception:
        logs.exception("the custom lists could not be read for the saved marks")
    return found


def _saved_sides():
    """{"watch": {...}, "read": {...}} - both, read once."""
    return {"watch": _saved_titles("watch"), "read": _saved_titles("read")}


def _row_side(kind):
    """"read", "watch", or "" for a type this app does not file.

    windows/web_pages.entry_side by the same table - not imported from
    it, because that module pulls in Qt and run.py serves these routes
    with no Qt in the process at all.
    """
    kind = str(kind or "").strip().lower()
    if kind in READING_KINDS:
        return "read"
    if kind in ("anime", "series", "movie", "movies"):
        return "watch"
    return ""


def _is_saved(entry, saved):
    """Whether this row is in the library, on its own side of the split.

    `saved` is either a `_saved_sides()` mapping or a plain set, so a
    caller that still hands a set through keeps working. A row whose
    type names no side is asked of both, which is the old answer and the
    honest one when nothing is known about it.
    """
    title = str(entry.get("title") or "").strip().lower()
    if not title:
        return False
    if not isinstance(saved, dict):
        return title in saved
    side = _row_side(entry.get("type"))
    if side:
        return title in saved.get(side, ())
    return any(title in group for group in saved.values())


def _grid_row(entry, saved_titles):
    """One catalogue row, as tracker._grid_record builds it.

    The meta line is year and rating joined by two spaces (web_grid line
    649), the rating being "* 7.4" from a Cinemeta row's imdbRating to
    one decimal - "7.0" written ":g" renders "7", which reads as a
    different number. Reading rows carry neither and get a blank line,
    which is why .m has a min-height.
    """
    row = _row(entry)
    year = _year_text(entry)
    raw = entry.get("imdbRating")
    rating = ""
    if raw not in (None, ""):
        try:
            rating = f"★ {float(raw):.1f}"
        except (TypeError, ValueError):
            rating = f"★ {str(raw).strip()}" if str(raw).strip() else ""
    row["meta"] = "  ".join(part for part in (year, rating) if part)
    # **The same two facts as numbers, for the page's Sort control.**
    # The owner, 4 September 2026: "in the watch, and read pages, add a
    # list button on the right that change the sort". app.js sorts the
    # cards it already holds, so it needs the values rather than the
    # display line above - "2020-2025  * 6.8" is not a number, and the
    # year in it is a range. Both are optional: a reading row has
    # neither, and applySort leaves those rows in the source's order
    # rather than inventing one.
    try:
        row["year"] = int(str(year)[:4]) if str(year)[:4].isdigit() else 0
    except (TypeError, ValueError):
        row["year"] = 0
    try:
        row["rating"] = round(float(raw), 1) if raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        row["rating"] = 0.0
    row["saved"] = _is_saved(entry, saved_titles)
    # **The site under the title, on every reading card.** The owner, 10
    # October 2026: "add in the manhwa manga and manhua the site name
    # under the read name like the novels!" A reading row has no year or
    # rating, so the meta line was empty; the sweep's rows already carry
    # `site_name` (3asq, SWAT...), and an older row is named by its
    # site_id or its url's host.
    if not row["meta"] and str(entry.get("type") or "").strip().lower() in READING_KINDS:
        row["meta"] = _site_label(entry)
    return row


def _site_card(row, entry):
    """`row` wearing the site under its title instead of a chapter.

    The owner, 6 November 2026: "Always in the discovery page show the
    website name under the card not the chapter!!! especially when
    searching and hitting enter". A search for "one piece" returns it from
    3asq and MangaDar, and `_row` put his own mark ("Ch 1199", kept by
    title) under both, so two places to read it read as one card twice -
    and app.js progressInto wrote the mark over anything else on the line.
    `site` tells the page to leave this line alone."""
    if str(entry.get("type") or "").strip().lower() not in READING_KINDS:
        return row
    label = _site_label(entry)
    if label:
        row.update(meta=label, metabase=label, prog="", site=label)
    return row


def _site_label(entry) -> str:
    name = str(entry.get("site_name") or "").strip()
    if name:
        return name
    try:
        if str(entry.get("type") or "") == "Novel":
            from helpers import novel_sites
            return novel_sites.site_name(entry)
        if str(entry.get("type") or "") == "Comic":
            from helpers import comic_sources
            return comic_sources.site_name(entry)
        from helpers import manga_sites
        site = manga_sites.get_site(str(entry.get("site_id") or ""))
        if site is None:
            import urllib.parse as _up
            host = (_up.urlsplit(str(entry.get("url") or "")).hostname or "").lower()
            host = host[4:] if host.startswith("www.") else host
            site = next((s for s in manga_sites.list_sites()
                         if host and host == ((_up.urlsplit(str(s.get("base_url") or "")).hostname
                                               or "").lower().removeprefix("www."))), None)
        return str((site or {}).get("name") or "")
    except Exception:
        return ""


# How many titles the banner rotates through. Home shows one at a time
# and pages between them; more than a handful is a pager nobody reads.
HERO_SLIDES = 6


def _collection_films(saved):
    """The film he is on in each collection he is part way through, as a
    transient Movie entry for the banner (film_collections.current_films).
    Its place among the slides is its own History row's, like any title
    (`_touched` matches by title); a film he also saved is left to the saved
    entry, which carries the banner art."""
    try:
        from helpers import film_collections as fc
        have = {str(e.get("imdb_id") or "") for e in saved}
        out = []
        for _row, film, last in fc.current_films():
            if film["imdb"] in have:
                continue
            _art, real = _tmdb_art(film.get("poster"))
            out.append({"title": film["title"], "type": "Movie",
                        "imdb_id": film["imdb"], "poster": real,
                        "_film": True, "_placed_as": last.get("title") or ""})
        return out
    except Exception:
        logs.exception("Could not find the collections' films for the banner")
        return []


def _heroes(candidates):
    """Every banner-worthy entry, in order, without repeats.

    Saved entries are asked before history, because hero_backdrop and
    hero_logo are written onto the saved entry - a history row for the
    same show has neither.
    """
    found, seen = [], set()
    for entry in candidates:
        hero = backend.hero_for(entry)
        if isinstance(hero, dict):
            block = entry.get("next_release")
            hero["next_at"] = (str(block.get("at") or "")
                               if isinstance(block, dict) else "")
        if not hero:
            continue
        if entry.get("_film"):
            # Continue plays it as a transient entry (app.js reads `film`),
            # the way a collection's own Continue does - it has no saved id.
            hero["film"] = True
        key = (hero.get("id") or hero.get("title") or "").lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(hero)
        if len(found) >= HERO_SLIDES:
            break
    # A cover-as-backdrop fallback lived here for a day, so that Movies
    # and Anime - whose entries carry no hero_backdrop - got a banner
    # too. Removed with the banners themselves; Home is back to drawing
    # exactly the art helpers/hero_art has written, and nothing else.
    return found


def _recent_first(name, stamp):
    """One shelf's entries, most recently opened first.

    The owner, 4 September 2026: *"make the apps and games in the main
    pages when opened become the first in sort in the main page after
    ~1.5 sec"*. Launching something already writes the stamp - games.py
    and link_grid record `last_played` / `last_used` the moment they run
    a target, and that is what those shelves' own "Last Played" sort
    reads - so Home was simply never sorting by it. The ~1.5s is the
    page noticing: web_pages._check_covered stats the file every 150ms
    and Home redraws when it moves.

    Entries never opened keep the file's own order, behind the ones that
    have been: a shelf is a list he arranged by hand, and this lifts
    what he just used out of it rather than replacing his order with a
    usage ranking.

    Sorted as text, deliberately - these are fixed-shape ISO stamps from
    storage.now_iso, so ordering them as strings is ordering them in
    time, and a malformed one sorts with the rest instead of raising.
    """
    def key(pair):
        index, entry = pair
        when = str(entry.get(stamp) or "").strip()
        # (0, ...) for opened and (1, ...) for never, so the two groups
        # cannot interleave; newest first inside the first group, which
        # is what `reverse=True` could not express alongside a stable
        # tail in file order.
        return (0, _reverse_text(when), index) if when else (1, "", index)

    return [entry for _index, entry in sorted(enumerate(_rows(name)), key=key)]


def _reverse_text(text):
    """A string that sorts the other way round under an ascending sort."""
    return "".join(chr(0x10FFFF - ord(c)) for c in text)


def _linked(name, kind):
    """Apps and websites: what they open is the useful second line.

    Module level, not inside _home, since the player and the reader
    list the same rows (`launchers`) - the owner, 29 October 2026:
    "open my apps and websites from inside the video player and
    reader"."""
    out = []
    # Most recently opened first - see _recent_first.
    for entry in _recent_first(name, "last_used"):
        row = _row(entry, kind)
        # What it opens lives in `targets`, a list of
        # {type, target} - not in a flat `url` field like every
        # other kind of entry here.
        target = ""
        for item in (entry.get("targets") or []):
            if isinstance(item, dict) and item.get("target"):
                target = str(item["target"])
                break
        # **No path under the name.** home._build_quick_list draws
        # the icon and the name and nothing else - the owner, 1
        # September 2026, with a screenshot of the Qt page: this is
        # "not at all what I wanted". What it *does* carry is the
        # red "Not found" when the target is gone, on the right.
        row["meta"] = ""
        row["url"] = target
        if kind == "app":
            gone = _missing_targets(entry)
            if gone:
                row["missing"] = "Not found"
                row["missing_paths"] = gone
        out.append(row)
    return out


def _launchers():
    """Apps and Websites for the reader's launcher menu, in Home's order
    (most recently opened first) and with Home's rows, so a launch from
    inside the reader is the same click as one from Home."""
    return {"kind": "launchers",
            "apps": _linked("apps.json", "app"),
            "websites": _linked("websites.json", "site"),
            "games": _launch_games()}


def _launch_games():
    """Games for the launcher menu - the owner, 29 October 2026: "add
    games tab with the apps and websites in reader and video player".
    Home's games order (last played first) and Home's rows, with one
    change: the launcher draws a 28px square, so the game's own exe icon
    is its picture where it has one, not the poster a Home card wants."""
    out = []
    for entry in _recent_first("games.json", "last_played"):
        row = _row(entry, "game")
        row["meta"] = ""
        try:
            from helpers import art_paths
            icon = backend.local_url(art_paths.resolve_art_path(entry.get("icon")))
        except Exception:
            icon = ""
        if icon:
            row["cover"] = icon
        out.append(row)
    return out


def _home():
    """Home: what he has saved, and nothing else.

    **Watching used to be watch history**, on the reasoning in _history
    that series.json holds only saved entries and a page built from them
    "looks empty while he has plainly been watching things". The owner
    settled it on 1 September 2026: "under Watching and Reading in the
    main page show only the saved ones not the history". So Watching is
    series.json filtered to the three video types, exactly as Reading has
    always been tracker.json - two rows of the library, not of activity.

    History is still read, but only to *order* them: the row he last
    opened leads, which is what made the history version feel right, and
    the banner follows the same order.
    """
    _retype_saved()
    saved = _rows("series.json")
    reading = _rows("tracker.json")
    wanted = ("anime", "series", "movie")
    watching = [e for e in saved
                if str(e.get("type", "")).lower() in wanted]
    # **"Hide them from the Home page too."** The setting has sat in
    # Settings > General (app_settings.get_hide_sections_from_home) and
    # only the sidebar ever read the hidden list; this page drew every
    # section regardless - the owner, 7 September 2026: "when the hide
    # from home page too in the settings is checked, it does not hide
    # them from home". The keys are the nav pages' (series:cat_anime,
    # manga:cat_manga, games, ...), the same list the sidebar hides.
    hidden = _hidden_on_home()
    if hidden:
        watching = [e for e in watching if _home_key(e) not in hidden]
        reading = [e for e in reading if _home_key(e) not in hidden]
    # Saved's Show on Home ticks, per tab (_on_home).
    watching = [e for e in watching if _on_home(e)]
    reading = [e for e in reading if _on_home(e)]
    # A release time that has passed is looked up again behind this
    # draw - see _refresh_stale_schedules.
    _refresh_stale_schedules(watching, "series.json")
    _refresh_stale_schedules(reading, "tracker.json")
    _refresh_chapter_lists(reading)
    _refresh_reading_genres(reading)
    _heal_placeholder_covers(reading)
    # And every episode list a card reads, from the APIs, behind it too -
    # see _refresh_episode_lists.
    _refresh_episode_lists(watching + _history(("Anime", "Series"))[:EPISODE_LISTS_PER_DRAW])

    def _last_opened_first(entries, kinds):
        """Sorted as History has them; what it has never seen goes last, in
        the order it stood. One side's kinds at a time, because a title can
        be both: the Black Clover he reads must not move when he watches it."""
        recent = {}
        for position, row in enumerate(_history(kinds)):
            for key in (str(row.get("entry_id") or ""),
                        str(row.get("title") or "").strip().lower()):
                if key:
                    recent.setdefault(key, position)

        def place(entry):
            for key in (str(entry.get("id") or ""),
                        str(entry.get("title") or "").strip().lower()):
                if key in recent:
                    return recent[key]
            return len(recent) + 1

        entries.sort(key=place)

    _last_opened_first(watching, VIDEO_KINDS)
    # Reading was left in the file's order until 17 December 2026 (the owner:
    # "the most recent reading is not coming first to the left like
    # watching"): One Piece, opened in November, led the one read that night.
    _last_opened_first(reading, READING_KINDS)
    # Completed at the end of each row, whatever was opened last (the
    # owner, 10 December 2026). Stable, so the rest keep their order.
    watching.sort(key=lambda e: _is_completed(e.get("status")))
    reading.sort(key=lambda e: _is_completed(e.get("status")))

    # **The banner leads on whatever was opened last, watched or read.**
    # The owner, 2 September 2026: "make the banner in the home page
    # shows the latest watched/read on the most left point". This used
    # to be every watching entry followed by every reading one, so a
    # chapter read five minutes ago sat behind three shows last touched
    # in August - the medium decided the order, not the clock.
    #
    # Its own index, over every kind rather than the three video ones,
    # because a reading row is invisible to `recent` above and would
    # score "after everything" here too.
    seen_at = {}
    for position, row in enumerate(_history(VIDEO_KINDS + READING_KINDS)):
        for key in (str(row.get("entry_id") or ""),
                    str(row.get("title") or "").strip().lower()):
            if key:
                seen_at.setdefault(key, position)

    def _touched(entry):
        for key in (str(entry.get("id") or ""),
                    str(entry.get("title") or "").strip().lower(),
                    str(entry.get("_placed_as") or "").strip().lower()):
            if key in seen_at:
                return seen_at[key]
        return len(seen_at) + 1

    films = ([] if "series:cat_movies" in (hidden or ())
             else _collection_films(watching))
    ordered = sorted(list(watching) + list(reading) + films, key=_touched)

    heroes = _heroes(ordered)
    sections = [
        # The collections he has started or saved, with how far he is - the
        # first row of the approved Collections mockup, put on Home at his
        # word (9 December 2026), and above Watching at his next ("make the
        # collection row at home page 1st on top of Watching"). Hidden with
        # the Movies page.
        {"title": "Continue Collections", "style": "collections",
         "key": "series:cat_movies",
         "rows": _continue_collections()},
        {"title": "Watching",
         "rows": [_row(e, resume=True) for e in watching]},
        {"title": "Reading",
         "rows": [_row(e, resume=True) for e in reading]},
        *_custom_home_sections(hidden),
        {"title": "Games", "key": "games",
         "rows": [_row(e, "game") for e in _recent_first("games.json",
                                                         "last_played")]},
        # `style: list` - these two were a list of icon, name and link
        # in the Qt Home, not a shelf of posters, and a website has no
        # poster to show anyway.
        {"title": "Quick Apps", "style": "list", "key": "apps",
         "rows": _linked("apps.json", "app")},
        {"title": "Websites", "style": "list", "key": "websites",
         "rows": _linked("websites.json", "site")},
    ]
    if hidden:
        sections = [s for s in sections if s.get("key", "") not in hidden]
    return {"kind": "rows", "note": "",
            "hero": heroes[0] if heroes else None,
            "heroes": heroes, "sections": sections}


_HOME_KEYS = {"movie": "series:cat_movies", "series": "series:cat_series",
              "anime": "series:cat_anime", "manga": "manga:cat_manga",
              "manhwa": "manga:cat_manhwa", "manhua": "manga:cat_manhua",
              "novel": "manga:cat_novels", "comic": "comics"}


def _home_key(entry) -> str:
    return _HOME_KEYS.get(str((entry or {}).get("type") or "").lower(), "")


# The Discover sections whose whole content is one nav page's medium -
# hidden with that page when "Hide them from Discover page too" is on.
# The reading blocks that mix mediums (Reading, Latest chapters, Other)
# are not here: their rows are dropped one by one, by type (_home_key).
_DISCOVER_KEYS = {"anime": "series:cat_anime", "series": "series:cat_series",
                  "movie": "series:cat_movies",
                  "medium:Manga": "manga:cat_manga",
                  "medium:Manhwa": "manga:cat_manhwa",
                  "medium:Manhua": "manga:cat_manhua",
                  "novels": "manga:cat_novels", "comics": "comics"}


def _hidden_on_discover() -> set:
    """The owner, 1 October 2026: "in the preferences settings add a
    checkbox says Hide them from Discover page too" - the Home rule
    (_hidden_on_home) for the Discover page, with its own switch."""
    try:
        from helpers import app_settings
        if not app_settings.get_hide_sections_from_discover():
            return set()
        return {str(k) for k in (app_settings.get_hidden_sections() or [])}
    except Exception:
        return set()


def _hidden_on_home() -> set:
    try:
        from helpers import app_settings
        if not app_settings.get_hide_sections_from_home():
            return set()
        return {str(k) for k in (app_settings.get_hidden_sections() or [])}
    except Exception:
        return set()


# entry id -> when it was last sent for a schedule lookup from here
_SCHEDULE_ASKED = {}
SCHEDULE_REASK_S = 600.0


# How often _schedule_watch looks. Looking is a read of series.json; only
# what release_schedule and stremio call stale is asked for.
SCHEDULE_WATCH_S = 300.0


def _schedule_watch_once():
    saved = [e for e in _rows("series.json")
             if str(e.get("type") or "").strip().lower() != "movie"]
    _refresh_stale_schedules(saved, "series.json")
    _refresh_episode_lists([e for e in saved if _followed(e)])


def _schedule_watch():
    """Keep the saved shows' dates current while the app is simply open.

    Every check hung off a Home draw until 25 December 2026, so Atomic
    left on one page, Home included, asked about nothing however stale a
    date got. Reading titles stay with the Home draw: their dates are
    estimates. Never raises - the thread would end in silence."""
    while True:
        time.sleep(SCHEDULE_WATCH_S)
        try:
            _schedule_watch_once()
        except Exception:
            logs.exception("The schedule watch failed")


def _refresh_stale_schedules(entries, file_name):
    """A stored release time that has passed is looked up again, in the
    background, and the answer written onto the entry.

    The Qt tracker did this on its own page visits
    (tracker._refresh_schedules) and the web Home never did, so a banner
    kept "Countdown: any moment now" for as long as nobody opened the
    tracker - the owner's picture of Reacher, 7 September 2026 ("the
    countdown is stuck at any moment now, fix it and make it always
    update"). release_schedule.needs_refresh is the same test the
    tracker uses (a passed time, or a check older than its TTL); an
    entry is asked at most once per SCHEDULE_REASK_S from here, and the
    write goes through storage.update_entry and changes.bump so every
    page redraws (CLAUDE.md rule 13)."""
    try:
        from helpers import lookup_pool, release_schedule
    except Exception:
        return
    now = time.monotonic()
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        try:
            if not release_schedule.needs_refresh(entry):
                continue
        except Exception:
            continue
        key = str(entry["id"])
        if now - _SCHEDULE_ASKED.get(key, 0.0) < SCHEDULE_REASK_S:
            continue
        _SCHEDULE_ASKED[key] = now
        try:
            lookup_pool.submit(_refresh_schedule_worker, dict(entry), file_name)
        except Exception:
            logs.exception("Could not queue a schedule refresh")


# imdb id -> when its episode list was last sent for a refresh from here
_EPISODES_ASKED = {}
# How many history rows a Home draw looks at past the saved ones: the
# Watching row and the banner draw from the newest, and a history of a
# few hundred titles must not queue a few hundred lookups per launch.
EPISODE_LISTS_PER_DRAW = 40


def _followed(entry):
    """A saved show whose next episode he is waiting on."""
    from helpers import release_schedule
    return bool(entry.get("status")) and (
        entry["status"] not in release_schedule.FINISHED_STATUSES)


def _refresh_episode_lists(entries):
    """Every show a Home card reads keeps its episode list current from
    Cinemeta and TMDB, in the background - stremio.EPISODE_LIST_REFRESH_S.

    The owner, 5 October 2026: "make the app updates auto from APIs".
    A card's next episode (_season_step) reads the list on disk, and
    that list was fetched only when the title's page or the player
    asked for it - so a saved show whose new season had appeared on
    TMDB (Black Clover S2) kept reading "season finished" on Home until
    he opened it. Each list older than EPISODE_LIST_REFRESH_S is fetched
    again on lookup_pool, once per title per that interval from here,
    and only a list that changed bumps helpers/changes so the page
    redraws (CLAUDE.md rule 13) - an unchanged refresh costs no redraw."""
    try:
        from helpers import lookup_pool, stremio
    except Exception:
        return
    now = time.monotonic()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("type") or "").strip().lower() == "movie":
            continue
        imdb = str(entry.get("imdb_id") or "").strip()
        if not imdb.startswith("tt"):
            continue
        limit = (stremio.EPISODE_LIST_FOLLOWED_S if _followed(entry)
                 else stremio.EPISODE_LIST_REFRESH_S)
        if now - _EPISODES_ASKED.get(imdb, -1e9) < limit:
            continue
        age = stremio.meta_age_s(imdb)
        if age is not None and 0 <= age < limit:
            # Counted from when the list was fetched, not from this look:
            # stamped "now", a list 5h old was left until it was 11h old.
            _EPISODES_ASKED[imdb] = now - age
            continue
        _EPISODES_ASKED[imdb] = now
        try:
            lookup_pool.submit(_refresh_episodes_worker, imdb,
                               str(entry.get("title") or ""))
        except Exception:
            logs.exception("Could not queue an episode-list refresh")


# entry id -> when its chapter list was last sent for a refresh from here
_CHAPTERS_ASKED = {}


def _refresh_chapter_lists(entries):
    """Every saved reading title's chapter list stays current, in the
    background, because the banner's "Last Released Chapter" reads it - the same
    shape as _refresh_episode_lists below.

    Measured 3 November 2026 on his eight: lists up to 528h old and five
    chapters behind, three never fetched at all, because a list was read
    only when the title's page or the reader asked. Live they took
    0.55-4.58s each. Once per title per chapter_source.CACHE_TTL_S, the
    module's own measure of current, and only a new number redraws
    (CLAUDE.md rule 13)."""
    try:
        from helpers import chapter_source, lookup_pool
    except Exception:
        return
    now = time.monotonic()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("id") or "")
        if not key or now - _CHAPTERS_ASKED.get(key, -1e9) < chapter_source.CACHE_TTL_S:
            continue
        _CHAPTERS_ASKED[key] = now
        at = chapter_source.listed_at(entry)
        if at and time.time() - at < chapter_source.CACHE_TTL_S:
            continue
        try:
            lookup_pool.submit(_refresh_chapters_worker, dict(entry))
        except Exception:
            logs.exception("Could not queue a chapter-list refresh")


_GENRES_ASKED = set()


def _refresh_reading_genres(entries):
    """A saved reading title the sweeps never classified has no genres on
    record, so its banner could not show them however many MangaDex has.
    Asked behind the draw, once per title per session, and only where the
    record is empty; a redraw only if an answer came. Novels are skipped,
    as in backend._reading_genres."""
    try:
        from helpers import discover, lookup_pool
    except Exception:
        return
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "").strip()
        if (not title or title in _GENRES_ASKED or entry.get("genres")
                or str(entry.get("type") or "").strip().lower() in ("novel", "comic")):
            continue
        _GENRES_ASKED.add(title)
        if discover.cached_genres(title):
            continue
        try:
            lookup_pool.submit(_refresh_genres_worker, title)
        except Exception:
            logs.exception("Could not queue a reading-genres lookup")


# **A saved title whose cover is a site's stand-in is looked up again.**
# The owner, 30 November 2026: "there is no cover in the main page for the
# saved from Azora". Three titles saved from Azora that evening carried
# `cover_url` .../theme/defaults/nocover.jpg and a `cover_path` holding that
# picture - the card parser had read the placeholder (manga_sites.
# _IMG_SRC_RE) - and a card with a file on disk never asks /api/cover, so
# nothing would ever replace it. Behind the Home draw, once per entry per
# session, an entry whose cover_url is named like a stand-in
# (_PLACEHOLDER_NAME_RE) asks the site for its cover again; a real answer
# replaces the record and drops the stand-in file, and the page redraws.
_COVERS_HEALED = set()


def _heal_placeholder_covers(entries):
    try:
        from helpers import lookup_pool
    except Exception:
        return
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        cover = str(entry.get("cover_url") or "")
        url = str(entry.get("url") or "")
        if (entry["id"] in _COVERS_HEALED or not url.startswith("http")
                or not cover
                or not _PLACEHOLDER_NAME_RE.search(urllib.parse.urlsplit(cover).path)):
            continue
        _COVERS_HEALED.add(entry["id"])
        try:
            lookup_pool.submit(_heal_cover_worker, dict(entry))
        except Exception:
            logs.exception("Could not queue a cover heal")


def _heal_cover_worker(entry):
    """Never raises - a lookup_pool worker dies silently."""
    try:
        from helpers import changes, manga_sites, storage
        found = manga_sites.fetch_manga_details(
            entry["url"], title=entry.get("title")) or {}
        new = str(found.get("cover_url") or "")
        title = str(entry.get("title") or "")[:40]
        if (not new.startswith("http")
                or _PLACEHOLDER_NAME_RE.search(urllib.parse.urlsplit(new).path)):
            logs.info(f"cover heal: {title} - no real cover found")
            return
        storage.update_entry("tracker.json", entry["id"],
                             {"cover_url": new, "cover_path": ""})
        changes.bump()
        logs.info(f"cover heal: {title} - stand-in replaced "
                  f"({urllib.parse.urlsplit(new).netloc})")
    except Exception:
        logs.exception("A cover heal from Home failed")


def _refresh_genres_worker(title):
    """Never raises - a lookup_pool worker dies silently."""
    try:
        from helpers import changes, discover
        names = discover.ask_reading_genres(title)
        logs.info(f"reading genres asked from Home: {title[:40]} -> {names or 'none'}")
        if names:
            changes.bump()
    except Exception:
        logs.exception("A reading-genres lookup from Home failed")


def _refresh_chapters_worker(entry):
    """Never raises - a lookup_pool worker dies silently."""
    try:
        from helpers import changes, chapter_source
        before = chapter_source.latest_number(entry)
        chapter_source.list_chapters(entry, refresh=True)
        after = chapter_source.latest_number(entry)
        if after != before:
            changes.bump()
            logs.info(f"chapter list refreshed from Home: "
                      f"{str(entry.get('title'))[:40]} {before} -> {after}")
    except Exception:
        logs.exception("A chapter-list refresh from Home failed")


def _refresh_episodes_worker(imdb, title):
    """Never raises - a lookup_pool worker dies silently."""
    try:
        from helpers import changes, stremio
        if stremio.refresh_meta(imdb, "series"):
            changes.bump()
            logs.info(f"episode list refreshed from Home: {title[:40]} - changed")
    except Exception:
        logs.exception("An episode-list refresh from Home failed")


def _refresh_schedule_worker(entry, file_name):
    """Never raises - a lookup_pool worker dies silently."""
    try:
        from helpers import changes, release_schedule
        kind = str(entry.get("type") or "").strip().lower()
        if kind in ("manga", "manhwa", "manhua", "other"):
            medium = release_schedule.MEDIUM_MANGA
        elif kind == "anime":
            medium = release_schedule.MEDIUM_ANIME
        else:
            medium = release_schedule.MEDIUM_SERIES
        found, manga_id = release_schedule.fetch(
            medium, entry.get("title") or "", imdb_id=entry.get("imdb_id"),
            manga_id=entry.get("mangadex_id"))
        if release_schedule.fallback_for_same_slot(entry.get("next_release"), found):
            found = entry["next_release"]
        # **An empty answer keeps the old record.** The tracker's own
        # refresh writes None over it, which on a tracker visit is a
        # finished show losing a stale date; here, fired from every Home
        # draw, it was AniList's 403 wiping "Expected: ..." off eight of
        # his entries in one pass (measured on a copy, 7 September
        # 2026). A passed date kept reads "any moment now" until a
        # source answers - honest - and needs_refresh asks again at
        # SCHEDULE_REASK_S's pace until one does.
        fields = {"next_release_checked_at": storage.now_iso()}
        if isinstance(found, dict) and found.get("at"):
            fields["next_release"] = found
        # A chapter already out is another matter: see release_schedule.spent.
        if release_schedule.spent(entry, fields.get("next_release",
                                                     entry.get("next_release"))):
            fields["next_release"] = None
            found = None
        if manga_id:
            fields["mangadex_id"] = manga_id
        storage.update_entry(file_name, entry["id"], fields)
        # Only a different answer redraws: asked every half hour near a
        # release, an unchanged date would rebuild the page each time.
        if ("next_release" in fields
                and fields["next_release"] != entry.get("next_release")):
            changes.bump()
        at = str((found or {}).get("at") or "") if isinstance(found, dict) else ""
        logs.info(f"schedule refreshed from Home: {str(entry.get('title'))[:40]} "
                  f"-> {at or ('that chapter is already out, record dropped' if 'next_release' in fields else 'nothing known, kept what it had')}")
    except Exception:
        logs.exception("A schedule refresh from Home failed")


# Which banner pool each discover section feeds, and how often each pool
# is drawn from. The owner's split, 2 September 2026: "30% movie, 30%
# series, 30% anime, 10% reading" - every reading section (the latest
# strip, the popular strip and the four medium strips) is one 10% pool
# together, not six pools, or reading would be drawn six times as often
# as he asked.
_BANNER_POOL = {"anime": "anime", "series": "series", "movie": "movie"}
_BANNER_WEIGHTS = (("movie", 30), ("series", 30), ("anime", 30),
                   ("reading", 10))


def _banner_pick(pools):
    """One discover row to draw the banner from, or None.

    A weighted draw over the mediums that actually have rows, then a
    uniform draw inside the chosen one restricted to rows carrying a
    poster - the banner is the poster, so a row without one would be a
    banner with no picture. A medium with no cached rows drops out and
    its weight is shared by the rest, so a cache holding only anime
    still gets a banner rather than a 70% chance of none."""
    import random
    choices = [(name, weight, [r for r in pools.get(name) or []
                               if r.get("poster") or r.get("cover_url")])
               for name, weight in _BANNER_WEIGHTS]
    choices = [(name, weight, rows) for name, weight, rows in choices if rows]
    if not choices:
        return None
    rows = random.choices([c[2] for c in choices],
                          weights=[c[1] for c in choices], k=1)[0]
    return random.choice(rows)


def _discover():
    try:
        cached = storage.load("discover_cache.json", {})
    except Exception:
        cached = {}
    if not isinstance(cached, dict):
        cached = {}

    try:
        from helpers import novel_sites
        block = storage.load(novel_sites.CACHE_FILE, {})
        if isinstance(block, dict) and block.get("rows"):
            cached = dict(cached, novels=block)
    except Exception:
        pass
    try:
        from helpers import comic_sources
        block = storage.load(comic_sources.CACHE_FILE, {})
        if isinstance(block, dict) and block.get("rows"):
            cached = dict(cached, comics=block)
    except Exception:
        pass

    sections, total, newest, banner = [], 0, 0.0, None
    pools = {}
    hidden = _hidden_on_discover()

    def shown(key, rows):
        """`rows` with a hidden page's titles taken out - all of them when
        the section is that page's medium, one by one by type when it
        mixes mediums."""
        if not hidden:
            return rows
        if _DISCOVER_KEYS.get(key) in hidden:
            return []
        return [r for r in rows if _home_key(r) not in hidden]
    if _DISCOVER_KEYS.get("movie") not in hidden:
        tops = _top_collections(TOP10)
        if tops:
            sections.append({"title": "Top 10 Movies Collections",
                             "style": "collections",
                             "key": "discover:collections", "rows": tops})
    for key, label in DISCOVER_SECTIONS:
        block = cached.get(key)
        if not isinstance(block, dict):
            continue
        rows = shown(key, _kind_fit([r for r in (block.get("rows") or [])
                                     if isinstance(r, dict) and r.get("title")], key))
        # **One title, one place in a Top 10.** The same series listed by
        # two reading sites is two cached rows - photographed 1 October
        # 2026, "The Crimson Dragon Martial Emperor" at both #1 and #2 of
        # Top 10 Other Readings. The first (higher-ranked) one is kept.
        seen = set()
        unique = []
        for row in rows:
            name = " ".join(str(row.get("title") or "").casefold().split())
            if name in seen:
                continue
            seen.add(name)
            unique.append(row)
        rows = unique
        if not rows:
            continue
        total += len(rows)
        try:
            newest = max(newest, float(block.get("at") or 0))
        except (TypeError, ValueError):
            pass
        pools.setdefault(_BANNER_POOL.get(key, "reading"), []).extend(rows)
        # **Every Discover row is a numbered Top 10** - the owner, 1
        # October 2026: first "make sure that the card numbering design in
        # the discovery page is applied to all rows ALL", then "make sure
        # that the Discover page rows show Top 10 ONLY, like Top 10 Manga
        # Top 10 Anime and so on". The order is the catalogue's own
        # (Cinemeta's `top`, the reading sites' browse order), so the
        # rank is a place in that list - nothing is invented. app.js
        # draws `style: "top10"` with the rank as an outlined numeral.
        # The banner still draws from the whole cached section (`pools`).
        sections.append({"title": f"Top 10 {label}", "style": "top10",
                         "key": f"discover:{key}",
                         # A reading row names its site - _site_card.
                         "rows": [_site_card(_row(e), e) for e in rows[:TOP10]]})

    # **A different banner every visit, weighted by medium.** The owner,
    # 2 September 2026: "make the banner in the discover changes when I
    # reload the page by going to other page then coming back, make it
    # like before it shows: 30% movie, 30% series, 30% anime, 10%
    # reading". It took rows[0] of the first cached section, which is
    # the anime block, so 300 builds of this page measured 300 times the
    # same anime title. Pages rebuild on every visit, so one weighted
    # draw per build is the whole mechanism - no state to keep. The
    # draw is over the mediums first and a row inside the chosen one
    # second, so a 198-row reading block does not outweigh a 30-row
    # movie block. Measured after, 300 builds on his cache: Anime 96 /
    # Movie 86 / Series 83 / Reading 35 (32/29/28/12%), 296 of 299
    # consecutive picks different, 117 distinct titles, and the sections
    # themselves byte-identical to before.
    first = _banner_pick(pools)
    if first is not None:
        # Discover rows carry no hero art - they are search results,
        # not saved entries - so the banner is the row's own poster,
        # widened and dimmed by the page. Better than no banner, and
        # honest about being the poster.
        picture = backend.cover_url(first)
        if picture:
            banner = {"title": str(first.get("title") or ""),
                      "imdb": str(first.get("imdb_id") or ""),
                      "type": str(first.get("type") or ""),
                      "url": str(first.get("url") or ""),
                      # The same picture twice on purpose: blurred and
                      # blown up as the wide backdrop, and sharp at its
                      # own size as the cover. A discover row has no
                      # separate wide art to use.
                      "backdrop": picture, "cover": picture,
                      # The picture's own address, for a save: `cover` is
                      # this server's token and means nothing on disk.
                      "art": _remote_art(first),
                      "logo": "",
                      # **The same four lines Home's banner draws.** The
                      # owner, 2 September 2026: "make the discover page
                      # banner have the same". It had a single `meta`
                      # holding the year, which is also line 2 of the
                      # bullet run - so the year appeared twice and
                      # nothing else appeared at all. backend._bullets
                      # is the one method both banners now go through,
                      # which is what makes them the same by
                      # construction rather than by looking alike today.
                      "hide_title": False, "poster": True,
                      "meta": "",
                      "bullets": backend._bullets(first),
                      # **Save, not Continue.** The owner, 3 September
                      # 2026: "in the discovery page, instead of the
                      # continue btn in the banner make it 'Save to My
                      # List' or 'Remove from My List'". Continue was
                      # always wrong here: a Discover title is not in
                      # the library, so `id` is empty and the button
                      # opened the details page - the same thing the
                      # button beside it does. `list` tells the page
                      # which of the two words to draw, and it is
                      # re-read from the file rather than remembered,
                      # so a title saved from the details page shows as
                      # saved the next time the banner draws it.
                      "list": _listed(first),
                      "id": ""}

    # **No cast row.** The owner, 10 October 2026: "remove the cast row
    # from Discover page". It sat at the foot of the page (_cast_section,
    # which the search page still uses for its own Cast section).
    note = f"Ranked from {total} titles"
    if newest:
        age = (time.time() - newest) / 3600.0
        note += f", found {age:.0f}h ago" if age >= 1 else ", found just now"
    # **Still filling, and the page keeps asking.** Reproduced on the
    # frozen build against a copy with no discover cache, 6 September
    # 2026: the sections above come from disk and the cache is written
    # by the launch prewarm (tracker.prewarm_discover) over the first
    # 10-70s, so a cold device's Discover drew the cast row alone and
    # stayed that way until the page was rebuilt by a switch - the
    # owner's "only showing cast" and "loads even when I am in the
    # page". `pending` is true while the prewarm is still answering, and
    # a section missing with nothing in flight asks for one more warm at
    # most once per DISCOVER_KICK_S; app.js pullDiscover re-asks this
    # route while pending and redraws the sections in place.
    pending = _discover_pending(cached)
    if pending and not total:
        note = "Looking around..."
    elif not sections:
        note = "nothing cached - run a discover in the app first"
    return {"kind": "rows", "sections": sections, "note": note,
            "hero": banner, "pending": pending}


# The sections the launch prewarm fills - the reading mediums arrive from
# one sweep, so any one of them missing means the sweep is owed.
_PREWARMED_SECTIONS = ("anime", "series", "movie", "reading",
                       "reading_latest", "medium:Manga")
DISCOVER_KICK_S = 600.0
_DISCOVER_KICKED_AT = 0.0


def _discover_pending(cached) -> bool:
    global _DISCOVER_KICKED_AT
    missing = [key for key in _PREWARMED_SECTIONS
               if not ((cached.get(key) or {}).get("rows")
                       if isinstance(cached.get(key), dict) else None)]
    if not missing:
        return False
    try:
        from windows import tracker
        if tracker.discover_warming():
            return True
        if time.time() - _DISCOVER_KICKED_AT >= DISCOVER_KICK_S:
            _DISCOVER_KICKED_AT = time.time()
            tracker.prewarm_discover()
            return tracker.discover_warming()
    except Exception:
        return False
    return False


def _cached_posters():
    """Every reading poster the discover cache holds, by lowercased title."""
    found = {}
    try:
        cached = storage.load("discover_cache.json", {})
    except Exception:
        return found
    if not isinstance(cached, dict):
        return found
    # **The reading sections, not every section.** This says "reading
    # poster" and read the whole cache - so a reading search row with no
    # cover of its own borrowed one from the *anime* block by title, and
    # a manga card came up wearing the anime's art. That is the owner's
    # "why is it showing anime under the reading when I searched Demon
    # Slayer", 2 September 2026: the rows were right and the pictures
    # were from the wrong medium.
    reading_blocks = ("reading", "reading_latest", "medium:Manga",
                      "medium:Manhwa", "medium:Manhua", "medium:Other")
    for key, block in cached.items():
        if key not in reading_blocks or not isinstance(block, dict):
            continue
        for row in (block.get("rows") or []):
            if not isinstance(row, dict):
                continue
            title = str(row.get("title") or "").strip().lower()
            picture = row.get("poster") or row.get("cover_url") or ""
            if title and picture and title not in found:
                found[title] = picture
    return found


# **One row per work in a search, never one per season.** The owner, 2
# September 2026: "do NOT show each season separated on any condition in
# the search results". Cinemeta files every season as its own title, so
# "Kingdom" came back as five identical-looking cards and "Demon Slayer"
# as six - a list of the same show, where he was looking for the show.
#
# Only the *trailing* season marker is cut, and only from the end, so
# "Kingdom" and "Animal Kingdom" stay two works while "Kingdom 3rd
# Season", "Kingdom II" and "Kingdom S3" become one. Applied to the
# search alone: a catalogue page is a library and listing the seasons
# there is right.
_SEASON_TAIL = re.compile(
    r"\s*(?:[:\-–]\s*)?(?:"
    r"season\s*\d+|\d+(?:st|nd|rd|th)\s+season|part\s*\d+|"
    # \b before the bare numeral forms: without it "Taxi" lost its "xi"
    # and "The Matrix" its "ix" (review, 3 September 2026).
    r"cour\s*\d+|s\d{1,2}|\b[ivx]{1,4}|\b\d{1,2}"
    r")\s*$", re.IGNORECASE)


def _work_key(title):
    """A title with its season marker taken off, for grouping."""
    plain = " ".join(str(title or "").strip().lower().split())
    for _ in range(3):          # "kingdom 3rd season" -> "kingdom"
        cut = _SEASON_TAIL.sub("", plain).strip(" :-–")
        if not cut or cut == plain:
            break
        plain = cut
    return plain


def _one_per_work(rows):
    """The first row of each work, in the order they arrived.

    First rather than "best": Cinemeta returns its own relevance order
    and the season the search matched most closely leads it, so keeping
    the leader keeps the answer the source gave.
    """
    seen, out = set(), []
    for row in rows:
        key = _work_key(row.get("title"))
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(row)
    return out


# How long the search page may spend before it draws what it has. Rule
# 7's one second is the target for what is already local; a search is
# five round trips to five services and cannot be, so this is the point
# at which a straggler stops being worth waiting for - measured against
# an anime lookup that took 18.5s to answer with nothing.


def _search(text, more=False):
    """Every source's results for one query, as sections.

    The window's search field sends Enter here through
    WebDiscoverPage.start_search - main._search_in_discover navigates to
    Discover and then calls `start_search`, and a page without that
    method silently showed the ordinary Discover instead, which is
    exactly what the owner reported.

    Anime, series, movies and reading are asked in parallel: serially
    this is the sum of four site searches, and one slow source would
    hold up every other.
    """
    text = str(text or "").strip()
    if not text:
        return {"kind": "rows", "sections": [], "note": ""}

    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    from helpers import discover as finder

    def video(kind):
        try:
            return finder.discover_video(kind, text, limit=30) or []
        except Exception:
            return []

    def reading():
        """His own reading sites, and only those.

        The owner, 1 September 2026: "in the search results, show only
        the available readings in the websites from the settings".
        discover_reading asks MangaDex, which knows every manga there is
        and cannot say whether *he* can open it - so a result was as
        likely to be a dead end as a title he could read.

        manga_sites.search_all asks the sites in Settings, in parallel
        and under one deadline, and returns only what they answered with.
        Its own docstring carries the same instruction from an earlier
        round: "only show the ones in the websites provided so that it
        definitely will show the ch list".
        """
        try:
            from helpers import manga_sites
            rows = manga_sites.search_all(text) or []
        except Exception:
            return []
        # **Only sites that can actually open a chapter list.**
        # discover._serving_sites_only exists for this and carries the
        # measurement: Mangalek browses and searches perfectly and
        # answers 403 to every series page it publishes. Its rows are
        # also the ones with no cover - seven of thirteen for "solo
        # leveling", every one of them Mangalek - so this removes the
        # blank cards and the dead ends in one pass. The owner's own
        # instruction, quoted in that function: "only show the ones in
        # the websites provided so that it definitely will show the ch
        # list".
        try:
            from helpers import discover as _finder
            rows = _finder._serving_sites_only(rows) or rows
        except Exception:
            pass
        # **A row with no cover borrows one.** Not every site puts a
        # picture on a search row - seven of thirteen came back without
        # one - and the discover cache already holds a thousand reading
        # rows with posters, indexed by title. Free, local, and it only
        # fills gaps.
        posters = _cached_posters()
        out = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("title"):
                continue
            picture = (row.get("cover_url")
                       or posters.get(str(row.get("title") or "").strip().lower())
                       or "")
            out.append({"title": row.get("title"), "url": row.get("url") or "",
                        "cover_url": picture,
                        "site_id": row.get("site_id") or "",
                        "site_name": row.get("site_name") or "",
                        "type": "Manga", "imdb_id": "", "year": ""})
        return _with_medium(finder.ranked_by_title(out, text)[:SEARCH_READING_ROWS])

    def novels():
        """The four novel sites - helpers/novel_sites, under its own
        deadline. Interleaved there, so a short section still holds both
        languages."""
        try:
            from helpers import novel_sites
            return novel_sites.search_all(text) or []
        except Exception:
            return []

    def comics():
        try:
            from helpers import comic_sources
            return comic_sources.search_all(text) or []
        except Exception:
            return []

    # **Cast is asked with the rest, not after them.** One more worker
    # rather than a fifth round trip: people.search is a single TMDB
    # call (0.2-0.4s measured) and running it after the others would add
    # its whole cost to a page that is already the slowest here.
    def faces():
        try:
            from helpers import people
            return people.search(text, CAST_LIMIT)
        except Exception:
            return []

    # **One source may not hold the whole page.** The owner, 4 September
    # 2026: "the search still takes long when I hit enter!". The five
    # jobs already run in parallel, so the page costs the slowest of
    # them - and measured on his own connection, for "legend of the
    # northern blade":
    #
    #     discover_video anime     18,481 ms  ->  0 rows
    #     discover_video series        719 ms  -> 11
    #     discover_video movie         715 ms  -> 22
    #     manga_sites.search_all     1,628 ms  ->  3
    #     _serving_sites_only            1 ms
    #     people.search                259 ms  ->  0
    #
    # Eighteen and a half seconds spent on a section that then had
    # nothing in it. Rule 7's answer is a page that shows what has
    # arrived rather than an empty surface waiting on the slowest
    # source, so the wait is bounded and a job that misses it is simply
    # a section that is not there - which is what an 18s empty answer
    # was going to be anyway.
    #
    # The pool is not waited on: a straggler finishes into a result
    # nobody reads, on a daemon-less worker that ends with it. Shutting
    # down with wait=True here would put the whole 18s back.
    job = _search_job(text, video, reading, faces, novels, comics)
    # **The first answer waits SEARCH_FIRST_WAIT_S, not for the slowest
    # source.** Measured 7 September 2026 on "kingdom": every source but
    # three had answered inside 1.1s, and the route took 5.9s because it
    # waited for Cinemeta's movie search (4.6s, one CDN miss), 3asq
    # (4.7s) and a mangalik timeout (4.5s). His log had the same route
    # at 6.0s and 4.4s. So the sections that are in are drawn, the rest
    # are counted as `pending`, and the page asks again with more=1
    # (SEARCH_MORE_WAIT_S a pull) until nothing is pending - every source
    # is still waited for, only not on screen. Rule 7's "show what it
    # has so far"; not the race that once answered 22, 10, 16 rows.
    #
    # **And not for the reading sites at all** (9 December 2026, the owner:
    # "the search needs a lot of optimization it seems, it is super slow
    # most of the time"). Measured on ten real queries: Cinemeta's three
    # searches and the cast answered in 0.08-0.25s (one CDN miss 4.6s), his
    # six reading sites in 0.8-2.7s - Lava Scans 1.5-2.1s on every query,
    # nearly always with nothing - so the first answer sat at the full
    # 1.5s nine times in ten with Movies, Series, Anime and Cast long in.
    # It now waits for those (SEARCH_FAST) and gives the rest a short grace;
    # a pull with `more` returns the moment *any* pending source lands
    # (FIRST_COMPLETED), and app.js asks again at once, so a late section
    # is on screen when it is ready rather than at the next 650ms tick.
    fast = [f for name, f in job["jobs"].items() if name in SEARCH_FAST]
    rest = [f for name, f in job["jobs"].items() if name not in SEARCH_FAST]
    if more:
        waiting = [f for f in job["jobs"].values() if not f.done()]
        if waiting:
            wait(waiting, timeout=SEARCH_MORE_WAIT_S, return_when=FIRST_COMPLETED)
    else:
        wait(fast, timeout=SEARCH_FIRST_WAIT_S)
        wait(rest, timeout=SEARCH_FIRST_GRACE_S)
    found, pending = {}, []
    for name, future in job["jobs"].items():
        if not future.done():
            pending.append(name)
            continue
        try:
            found[name] = future.result()
        except Exception:
            found[name] = []

    sections, total = [], 0
    cast = [r for r in found.get("Cast") or [] if r.get("title")]
    # **A title the Anime section holds is not listed under Series as
    # well** - the owner, 7 September 2026: "attack on titan on the
    # searching page appears as series not an anime". Cinemeta's series
    # search returns anime among the rest; the Anime section is those
    # rows confirmed as anime, so the same ids come out of Series here.
    # When Anime is still pending the page does the same the moment it
    # arrives (app.js mergeSections).
    anime_ids = {str(r.get("imdb_id") or "") for r in found.get("Anime") or []
                 if isinstance(r, dict) and r.get("imdb_id")}
    # **Each medium its own row.** The owner, 5 November 2026: "why does it
    # show all readings in one row and the novels in another? ... Manga and
    # Manhwa and Manhua and Novels each has its row!". One job answers all
    # three (_with_medium files them), so they arrive together.
    reading_rows = found.get("Reading") or []
    for name in SEARCH_MEDIA:
        found[name] = [r for r in reading_rows if isinstance(r, dict)
                       and r.get("medium") == name][:SEARCH_MEDIUM_ROWS]
    for order, name in enumerate(SEARCH_SECTIONS):
        if name == "Collections":
            # Asked of the collections on this machine - no network, so
            # it is in the first answer whatever the sites are doing.
            # The owner, 9 December 2026: "why are the collections not
            # appearing on the search page?"
            cards = _search_collections(text)
            if cards:
                total += len(cards)
                sections.append({"title": f"Collections  ({len(cards)})",
                                 "style": "collections", "key": "collections",
                                 "order": order, "rows": cards})
            continue
        rows = [r for r in found.get(name) or [] if isinstance(r, dict)
                and r.get("title")]
        if name == "Series" and anime_ids:
            rows = [r for r in rows if str(r.get("imdb_id") or "") not in anime_ids]
        if name in ("Anime", "Series"):
            rows = _one_per_work(rows)
        if not rows:
            continue
        total += len(rows)
        shaped = [_row(e) for e in rows]
        if name in ("Novels", "Comics") or name in SEARCH_MEDIA:
            # The site under each title, never the chapter - _site_card.
            shaped = [_site_card(row, e) for row, e in zip(shaped, rows)]
        sections.append({"title": f"{name}  ({len(rows)})",
                         "key": name.lower().replace(" ", "-"),
                         "order": order, "rows": shaped})
    if cast:
        total += len(cast)
        sections.append({"title": f"Cast  ({len(cast)})", "style": "person",
                         "key": "cast", "order": len(SEARCH_SECTIONS),
                         "rows": [_person_row(r) for r in cast]})
    if pending:
        note = (f"{total} so far for “{text}” · still searching "
                + ", ".join(pending).lower())
    else:
        note = (f"{total} results for “{text}”" if total
                else f"nothing found for “{text}”")
    return {"kind": "rows", "sections": sections, "note": note, "hero": None,
            "pending": len(pending), "query": text}


# One running search per query, kept SEARCH_JOB_TTL_S so the page's pulls
# find the same futures the first answer left running.
_SEARCH_JOBS = {}
_SEARCH_LOCK = threading.Lock()
SEARCH_FIRST_WAIT_S = 1.5
# What the first answer waits for (see _search), and how much longer it
# gives the rest - long enough for a site that answers with them.
SEARCH_FAST = ("Anime", "Series", "Movies", "Cast")
SEARCH_FIRST_GRACE_S = 0.15
# A pull with `more` is held until a pending source lands, at most this.
SEARCH_MORE_WAIT_S = 2.5
SEARCH_JOB_TTL_S = 120.0

# The search page's rows, in the order they draw. "Other Readings" exists
# only when a title has no known medium; filing one under a medium it may
# not be is the silent wrong answer, and a saved title carries that type.
SEARCH_MEDIA = ("Manga", "Manhwa", "Manhua", "Other Readings")
# **Discover's own order, Cast last** - the owner, 9 December 2026: "in the
# search page, make the rows sort exactly like the discover make the actors
# in last bottom" (server.DISCOVER_SECTIONS: Movies Collections, Movies,
# Series, Anime, Manga, Manhwa, Manhua, Novels). Other Readings has no
# Discover row and stays after Novels; Cast is appended after all of these.
SEARCH_SECTIONS = ("Collections", "Movies", "Series", "Anime", "Manga", "Manhwa",
                   "Manhua", "Novels", "Comics", "Other Readings")
# All sites' answers before they are split, and one row's worth after.
SEARCH_READING_ROWS = 60
SEARCH_MEDIUM_ROWS = 30
# How long a search waits on a medium nobody has answered yet. Measured 5
# November 2026 on six real queries, his verdicts on a copy: of 32 rows 22
# were known at once, and the rest took 0.0-1.48s. Past this a title goes
# under Other Readings, says so in the log, and is right on the next search.
SEARCH_MEDIUM_WAIT_S = 4.0


def _library_media():
    """title -> the medium his own saved entry says, for a title no catalogue
    can name. Only ever asked about those: a row saved from a search before
    this was filed by medium reads "Manga" whatever it is, so it must not
    overrule a catalogue. Which is why "Manga" says nothing here."""
    try:
        rows = storage.load("tracker.json", []) or []
    except Exception:
        return {}
    return {str(e.get("title") or "").strip().lower(): e.get("type")
            for e in rows if isinstance(e, dict)
            and e.get("type") in ("Manhwa", "Manhua")}


def _with_medium(rows):
    """`rows`, each with its `medium` and the `type` its card opens with."""
    from helpers import discover
    verdicts = discover.mediums_for([r.get("title") for r in rows],
                                    SEARCH_MEDIUM_WAIT_S)
    late = [r.get("title") for r in rows if r.get("title") not in verdicts]
    if late:
        logs.info(f"search: {len(late)} of {len(rows)} reading rows had no "
                  f"medium inside {SEARCH_MEDIUM_WAIT_S:.0f}s: {late[:5]}")
    library = None
    for row in rows:
        medium = verdicts.get(row.get("title"))
        if medium not in discover.MEDIUM_LANGUAGES:
            if library is None:
                library = _library_media()
            medium = library.get(str(row.get("title") or "").strip().lower())
        row["medium"] = medium or "Other Readings"
        # What the Read pages give a title nobody can name.
        row["type"] = medium or "Manga"
    return rows


def _search_job(text, video, reading, faces, novels, comics):
    from concurrent.futures import ThreadPoolExecutor
    now = time.monotonic()
    with _SEARCH_LOCK:
        for key in [k for k, v in _SEARCH_JOBS.items()
                    if now - v["at"] > SEARCH_JOB_TTL_S]:
            _SEARCH_JOBS.pop(key, None)
        job = _SEARCH_JOBS.get(text)
        if job is not None:
            return job
        pool = ThreadPoolExecutor(max_workers=7, thread_name_prefix="search")
        job = {"at": now,
               "jobs": {"Anime": pool.submit(video, "anime"),
                        "Series": pool.submit(video, "series"),
                        "Movies": pool.submit(video, "movie"),
                        "Reading": pool.submit(reading),
                        "Novels": pool.submit(novels),
                        "Comics": pool.submit(comics),
                        "Cast": pool.submit(faces)}}
        pool.shutdown(wait=False)
        _SEARCH_JOBS[text] = job
        return job



# What each of the six catalogue rows reads, and out of which file. The
# app splits the same data the same way: series.json holds what is
# watched and tracker.json what is read.
SECTIONS = {
    "movies": ("series.json", ("Movie", "Movies")),
    "series": ("series.json", ("Series",)),
    "anime": ("series.json", ("Anime",)),
    "manga": ("tracker.json", ("Manga",)),
    "manhwa": ("tracker.json", ("Manhwa",)),
    "manhua": ("tracker.json", ("Manhua",)),
    "novels": ("tracker.json", ("Novel",)),
    "comics": ("tracker.json", ("Comic",)),
}

# Which discover-cache section holds each medium's catalogue. The cache
# paints instantly; the live call underneath it is a site search and
# takes seconds, so the page asks for that separately (rule 7).
BROWSE_CACHE = {
    "movies": "movie", "series": "series", "anime": "anime",
    "manga": "medium:Manga", "manhwa": "medium:Manhwa",
    "manhua": "medium:Manhua",
}


def _cached_browse(key):
    try:
        cached = storage.load("discover_cache.json", {})
    except Exception:
        return []
    block = cached.get(key) if isinstance(cached, dict) else None
    if not isinstance(block, dict):
        return []
    return _kind_fit([r for r in (block.get("rows") or [])
                      if isinstance(r, dict) and r.get("title")], key)


def _kind_fit(rows, key):
    """A cached "anime" or "series" block as that page may show it -
    helpers/anime_kind (the owner, 11 December 2026: "be more accurate of
    distinguishing between anime and series ... home discovery saved search
    and all!"). The cache holds what Cinemeta's catalogues answered, and
    those mix the two. Any other key is returned as it is."""
    if key not in ("anime", "series"):
        return rows
    try:
        from helpers import anime_kind
        return anime_kind.fit(rows, key)
    except Exception:
        return rows


MEDIUM_TITLE = {"movies": "Movies", "series": "Series", "anime": "Anime",
                "manga": "Manga", "manhwa": "Manhwa", "manhua": "Manhua",
                "novels": "Novels", "comics": "Comics"}


def _category_note(route):
    """tracker._category_note, by the same words it uses."""
    key = BROWSE_CACHE.get(route, "")
    if key.startswith("medium:"):
        return f"Most followed {key.split(':', 1)[1].lower()}"
    return "Most watched"


def _thin_cover(entry):
    """Whether this reading row's cover is too small for a card.

    The owner, 3 September 2026: *"the reading cover images from the
    3asq site are not clear at all ... make sure to take the before Qt
    as reference (in results, not in methods to fix)"*. What Qt ended up
    with was `fetch_manga_details`' chain - the site's own card art,
    then MangaDex, then AniList - because the tracker called it for the
    entry it saved. The web catalogue draws the sweep's own rows, so a
    site that publishes a small file keeps it: measured that day, Hunter
    X Hunter's 3asq cover is the file `cover_250x350.jpg`, 250px wide
    against a card that draws 201 device pixels and a details page that
    draws more.

    **Read out of the file's own name, so nothing is asked of any
    host.** The alternative was probing each cover's header, which is a
    request per row - 41 on Manhwa, hundreds once a page has been
    scrolled - and this page has to be on screen inside a second (rule
    7, and see app.js SETTLE_MS for what a catalogue page already pays).
    A named width is the case that actually bites here, because a small
    file this side of the floor is small *because the site named it
    that*: WordPress's `-193x278` crops and 3asq's literal
    `cover_250x350`. Anything else keeps its cover.

    The replacement is fetched by the card, not here (app.js
    askForCover), for the same reason: the chain is site round trips and
    the page must not wait on them.
    """
    if str(entry.get("type") or "").strip().lower() not in READING_KINDS:
        return False
    for key in ("cover_url", "poster", "cover"):
        value = str(entry.get(key) or "")
        if value.startswith("http"):
            try:
                from helpers import manga_sites
                named = manga_sites.named_cover_width(value)
                return bool(named) and named < manga_sites.CARD_COVER_MIN_WIDTH
            except Exception:
                return False
    return False


def _medium(route):
    """One medium's page, laid out as the Qt page it replaces.

    The owner, 1 September 2026: "use the same design as before but with
    the WebView2". Before is a *catalogue grid* and nothing else - the
    page name small at the top, tracker._category_note under it ("Most
    watched", "Most followed manhwa"), then one wrapping grid of every
    row the browse cache holds. It carries no banner and no library
    sections; those were mine and are gone.

    The whole cache, uncapped, exactly as the Qt grid draws it - the card
    CSS carries `content-visibility`, so the rows below the fold cost
    nothing until they are scrolled to.
    """
    if route == "novels":
        return _novels_page()
    if route == "comics":
        return _comics_page()
    rows = _cached_browse(BROWSE_CACHE.get(route, ""))
    saved = _saved_sides()
    side = _row_side(MEDIUM_TITLE.get(route, route))
    return {"kind": "grid", "hero": None, "browse": route,
            # Movies | Collections, centred over the page - see
            # _collections_page.
            "movietabs": MOVIE_TABS if route == "movies" else None,
            "movietab": "movies",
            # What the filter may tick, and what a tick with nothing
            # behind it should ask for - see _genre_choices.
            "genrechoices": _genre_choices(side),
            "genrereading": 1 if side == "read" else 0,
            "genrekind": {"movies": "movies", "series": "series",
                          "anime": "anime"}.get(route, "all"),
            "title": MEDIUM_TITLE.get(route, route.title()),
            "note": _category_note(route),
            "rows": [_grid_row(e, saved) for e in rows]}


# ---- the Movies page's Collections tab ---------------------------------
#
# The owner, 9 December 2026: a second tab on Movies for "Movies as to be
# watched as series, like Harry Potter, Guardians of the Galaxy", and on
# the mockup he approved: the started ones with their progress bar on Home,
# every collection on this tab. helpers/film_collections holds the data and
# the measurements; this turns it into cards and the film list.
MOVIE_TABS = [{"key": "movies", "label": "Movies"},
              {"key": "collections", "label": "Collections"}]


def _tmdb_art(path, base=None):
    """A TMDB picture path as this server's proxied card art, and the
    real address beside it (the details page keys its cache by that)."""
    from helpers import film_collections as fc
    if not path:
        return "", ""
    url = (base or fc.POSTER) + path
    return backend.cover_url({"poster": url}), url


def _years(parts) -> str:
    years = sorted({p["date"][:4] for p in parts if p.get("date")})
    if not years:
        return ""
    return years[0] if len(years) == 1 else f"{years[0]}–{years[-1]}"


def _film_count(n) -> str:
    return f"{n} film" + ("" if n == 1 else "s")


def _collection_card(row, st, progress=False, order=0):
    """One collection as a card: three posters fanned, the name, how many
    films and when, and - on Home only - how far he is.

    **No progress anywhere but Home** - the owner, 9 December 2026: "do not
    show the progress at all in the movies page even if it is saved". Home's
    row is the one about where he is; the tab, Discover and the search are
    about what there is. The card still carries `status` for the tab's
    Started / Not Started filter, and `genres`, `rating` and `year` for the
    same Filter and Sort every other page has."""
    from helpers import film_collections as fc
    parts = row.get("parts") or []
    posters = []
    for part in ([{"poster": row.get("poster")}] + parts):
        art, _real = _tmdb_art(part.get("poster"))
        if art and art not in posters:
            posters.append(art)
        if len(posters) == 3:
            break
    card = {"id": str(row["id"]), "title": fc.short_name(row.get("name")),
            "meta": " · ".join(b for b in (_film_count(st['total'] or len(parts)),
                                          _years(parts), str(row.get("order") or "")) if b),
            "posters": posters, "progress": None, "next": None,
            "genres": fc.genres(row), "rating": fc.rating(row),
            "year": max((int(p["date"][:4]) for p in parts
                         if fc.released(p) and p["date"][:4].isdigit()), default=0),
            "order": order,
            "status": "started" if st["watched"] else "not started"}
    if progress and st["watched"] and st["total"]:
        card["progress"] = {"watched": st["watched"], "total": st["total"],
                            "pct": round(100 * st["watched"] / st["total"])}
    if st["next"] is not None:
        part = parts[st["next"]]
        art, real = _tmdb_art(part.get("poster"))
        card["next"] = {"no": st["next"] + 1, "title": part["title"],
                        "imdb": part.get("imdb", ""), "art": real, "cover": art}
    return card


def _collections_page():
    from helpers import film_collections as fc
    watched, opened = fc.marks()
    rows = fc.all_rows()
    return {"kind": "collections", "hero": None, "title": "Movies",
            "movietabs": MOVIE_TABS, "movietab": "collections",
            "note": f"{len(rows)} collections",
            "genrechoices": list(WATCH_GENRES),
            "rows": [_collection_card(r, fc.state(r, watched, opened), order=i)
                     for i, r in enumerate(rows)]}


def _top_collections(limit):
    """Discover's row: the most-voted collections."""
    try:
        from helpers import film_collections as fc
        watched, opened = fc.marks()
        return [_collection_card(r, fc.state(r, watched, opened), order=i)
                for i, r in enumerate(fc.all_rows()[:limit])]
    except Exception:
        logs.exception("Could not build the Discover collections row")
        return []


def _search_collections(text, limit=20):
    """Collections whose name holds the query, then those holding a film
    whose title does ("azkaban" finds Harry Potter)."""
    try:
        from helpers import film_collections as fc
        words = " ".join(str(text or "").casefold().split())
        if len(words) < 2:
            return []
        named, holding = [], []
        for row in fc.all_rows():
            if words in str(row.get("name") or "").casefold():
                named.append(row)
            elif any(words in str(p.get("title") or "").casefold()
                     for p in row.get("parts") or []):
                holding.append(row)
        hits = (named + holding)[:limit]
        if not hits:
            return []
        watched, opened = fc.marks()
        return [_collection_card(r, fc.state(r, watched, opened), order=i)
                for i, r in enumerate(hits)]
    except Exception:
        logs.exception("Could not search the collections")
        return []


def _runtime_text(minutes) -> str:
    minutes = int(minutes or 0)
    if minutes <= 0:
        return ""
    return f"{minutes // 60}h {minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"


def _collection_page(cid):
    """One collection, listed the way a series' episodes are: numbered in
    release order (a franchise in its own watch order), each with its year and runtime and whether it is
    watched, and one button that plays the next."""
    from helpers import film_collections as fc
    row = fc.get(cid)
    if row is None:
        return {"kind": "collection", "error": "This collection is not known."}
    watched, opened = fc.marks()
    st = fc.state(row, watched, opened)
    parts = row.get("parts") or []
    today = time.strftime("%Y-%m-%d")
    films = []
    for i, part in enumerate(parts):
        art, real = _tmdb_art(part.get("poster"))
        out = fc.released(part, today)
        films.append({"no": f"{i + 1:02d}", "title": part["title"],
                      "year": part["date"][:4], "runtime": _runtime_text(part.get("runtime")),
                      "imdb": part.get("imdb", ""), "cover": art, "art": real,
                      "watched": part.get("imdb") in watched,
                      "next": i == st["next"],
                      "coming": "" if out else f"Coming {part['date'][:4]}"})
    total = sum(int(p.get("runtime") or 0) for p in parts if fc.released(p, today))
    # A franchise is in the order to watch it, which is not always the
    # order it came out in (the MCU opens on 2011's Captain America) - so it
    # says which. A TMDB collection is in release order and says nothing.
    bits = [_film_count(st["total"]), _years(parts), str(row.get("order") or ""),
            (_runtime_text(total) + " in all") if total else "",
            f"{st['watched']} of {st['total']} watched" if st["watched"] else ""]
    if st["next"] is None:
        cta = "Watch Again · Film 1" if st["total"] else ""
        nxt = films[0] if films and st["total"] else None
    else:
        nxt = films[st["next"]]
        cta = ("Continue" if st["watched"] or st["last"] else "Start") + \
            f" · Film {st['next'] + 1}"
    poster, _real = _tmdb_art(row.get("poster"))
    ground, _real = _tmdb_art(row.get("backdrop"), fc.BACKDROP)
    return {"kind": "collection", "id": str(row["id"]),
            "saved": _listed({"collection": str(row["id"])}),
            "title": str(row.get("name") or ""), "poster": poster,
            "backdrop": ground, "meta": "  ·  ".join(b for b in bits if b),
            "cta": cta, "next": nxt, "films": films}


def _collection_mark(imdb, title, on):
    """The film list's tick: History's FILM_KEY, which is what the player
    writes at the watched threshold. set_watched bumps helpers/changes,
    so Home and this page redraw (rule 13)."""
    from helpers import history
    imdb = str(imdb or "").strip()
    if not imdb.startswith("tt"):
        return {"ok": False}
    entry = {"imdb_id": imdb, "title": str(title or ""), "type": "Movie"}
    history.set_watched(entry, [history.FILM_KEY], bool(on))
    return {"ok": True}


def _continue_collections():
    """Home's row: every collection he has started and not finished."""
    try:
        from helpers import film_collections as fc
        shown = _home_statuses_for("collections", COLLECTION_STATUSES)
        return [_collection_card(row, st, progress=True) for row, st in fc.continuing()
                if fc.saved_status(st, row["id"]) in shown]
    except Exception:
        logs.exception("Could not build the collections row")
        return []


# ---- under a title's page ---------------------------------------------
#
# The owner, 9 December 2026: "when I scroll down on any read or watch, it
# shows its collection (if there is any), and show related and suggestions
# to watch or read, just like Youtube!". The details page's lower sheet is
# this route in a web view (windows/details._MoreSheet); helpers/related
# finds the rows and says where each comes from.

def _more_like(title, kind, imdb, url, entry_id=""):
    """The sheet's page: the collection (a film in one), then two tabs of
    grid cards. The owner, 9 December 2026: "make the (More Like This) and
    the You Might Also Like as tabs on the top of the page ... and show them
    as cards like the movies page" - so the rows are _grid_row's, the
    catalogue's own card, and app.js moreInto draws the tabs."""
    from helpers import related
    entry = {"title": str(title or "").strip(), "type": str(kind or ""),
             "imdb_id": str(imdb or "").strip(), "url": str(url or ""),
             "id": str(entry_id or "")}
    saved = _saved_sides()
    collections, tabs, pending = [], [], False

    def cards(rows):
        out = []
        for e in rows:
            e = dict(e)
            if e.get("rating") and not e.get("imdbRating"):
                e["imdbRating"] = e["rating"]
            out.append(_grid_row(e, saved))
        return out

    try:
        if related.is_novel(entry):
            # The novel sites' own tags and catalogue (helpers/related).
            like, pending = related.novel_like(entry)
            popular = related.popular_novels(
                entry, [e.get("title") for e in like])
            tabs = [{"key": "like", "label": "More Like This",
                     "rows": [_novel_row(e, saved) for e in like]},
                    {"key": "also", "label": "Popular Novels",
                     "rows": [_novel_row(e, saved) for e in popular]}]
        elif related.is_comic(entry):
            like, popular = related.comics_like(entry)
            tabs = [{"key": "like", "label": "More Like This",
                     "rows": [_novel_row(e, saved) for e in like]},
                    {"key": "also", "label": "Popular Comics",
                     "rows": [_novel_row(e, saved) for e in popular]}]
        elif related.is_reading(entry):
            like = related.similar_reading(entry)
            medium = entry["type"].strip().title()
            taken = {entry["title"].lower()} | {str(e.get("title") or "").lower()
                                                for e in like}
            popular = [e for e in _cached_browse(f"medium:{medium}")
                       if str(e.get("title") or "").lower() not in taken][:related.ROW_MAX]
            tabs = [{"key": "like", "label": "More Like This", "rows": cards(like)},
                    {"key": "also", "label": f"Popular {medium}", "rows": cards(popular)}]
        else:
            from helpers import film_collections as fc
            rows = related.collections_of(entry)
            skip = {entry["imdb_id"]} | {p.get("imdb", "")
                                         for row in rows for p in row["parts"]}
            if rows:
                # **One card per collection, the collection's own** - the
                # owner, 9 December 2026: "if it is in a collection, then show
                # the collection as one item like in the home page and movies
                # collections". A film in its series and in franchises shows
                # every one (10 December 2026: "it is ok for one movie to be
                # on several collections"). Each opens the collection's page
                # inside the sheet; their films are left out of the tabs below.
                watched, opened = fc.marks()
                collections = [_collection_card(row, fc.state(row, watched, opened))
                               for row in rows]
            recs, pending = related.recommendations(entry)
            recs = [e for e in recs if e.get("imdb_id") not in skip]
            skip |= {e.get("imdb_id") for e in recs}
            also, label = related.similar_video(entry, skip), "You Might Also Like"
            if entry["imdb_id"] and not (recs or also or pending):
                kind = entry["type"].strip().title()
                also = related.popular_video(entry, skip)
                label = {"Movie": "Popular Movies", "Anime": "Popular Anime"}.get(
                    kind, "Popular Series")
            tabs = [{"key": "like", "label": "More Like This", "rows": cards(recs)},
                    {"key": "also", "label": label, "rows": cards(also)}]
    except Exception:
        logs.exception("Could not build the rows under a title")
    # `sheettabs`, not `tabs`: app.js go() draws Saved/History's own tab row
    # for any answer carrying `tabs`, and drew a second bar here.
    return {"kind": "more", "collections": collections, "sheettabs": tabs,
            "pending": pending, "note": "", "hero": None}


# ---- the Novels page --------------------------------------------------
#
# The owner, 10 October 2026: a Novels section "like the manga and
# others". Its catalogue is not the reading sweep (that is image sites
# classified by MangaDex) but helpers/novel_sites' four text sites, two
# Arabic and two English, interleaved so both languages are on the first
# screen. The page is the same grid with the same three calls: the disk
# cache drawn at once (_novels_page), the live first page appended behind
# it (/api/browse), and the sites' further pages on scroll (/api/more),
# where `skip` counts *pages*, not rows - each site pages on its own.
NOVELS_NOTE = "Popular on Kolnovel, Rewayat Club, ReadNovelFull and Novel Fire"


def _novel_row(entry, saved):
    """A grid row whose meta line is the site it comes from - the only
    way to tell the Arabic Shadow Slave from the English one at a glance."""
    row = _grid_row(entry, saved)
    if not row.get("meta"):
        row["meta"] = str(entry.get("site_name") or "")
    return row


def _novels_page():
    try:
        from helpers import novel_sites
        rows = novel_sites.cached_rows()
    except Exception:
        rows = []
    saved = _saved_sides()
    # No genre filter: its vocabulary is the reading catalogue's, read off
    # MangaDex, and a novel row's genres are its site's own words in its
    # own language. `None` and not [] - app.js tests the key for truth.
    return {"kind": "grid", "hero": None, "browse": "novels",
            "genrechoices": None, "genrereading": 1, "genrekind": "all",
            "title": "Novels", "note": NOVELS_NOTE,
            "skip": 1 if rows else 0,
            "rows": [_novel_row(e, saved) for e in rows]}


def _novel_genre(site, url, name):
    """One site's genre listing - a novel's genre chip opened (the owner,
    10 October 2026: "make the genres clickable like other watch and
    read!"). The genre is the site's own word, so the page is that site's
    list; `browse` carries site and address so scrolling pages it."""
    from helpers import comic_sources
    if site in comic_sources._BY_ID:
        rows, saved = comic_sources.in_genre(name), _saved_sides()
        return {"kind": "grid", "hero": None, "title": str(name or ""),
                "note": f"{len(rows)} comics", "browse": "comics", "skip": 1,
                "back": True, "rows": [_novel_row(e, saved) for e in rows]}
    try:
        from helpers import novel_sites
        rows = novel_sites.genre_page(site, url, 1)
        where = novel_sites._BY_ID.get(site, {}).get("name", "")
    except Exception:
        rows, where = [], ""
    saved = _saved_sides()
    return {"kind": "grid", "hero": None, "title": str(name or ""),
            "note": (f"{where} · " if where else "") + f"{len(rows)} novels so far",
            "browse": f"novelgenre:{site}:{url}", "skip": 1, "back": True,
            "rows": [_novel_row(e, saved) for e in rows]}


def _novels_live(page):
    try:
        from helpers import novel_sites
        rows = novel_sites.browse(max(1, int(page)))
    except Exception as error:
        return [], str(error)[:120]
    saved = _saved_sides()
    return [_novel_row(e, saved) for e in rows], ""


# ---- the Comics page -----------------------------------------------------
#
# The owner, 1 January 2027: "the comics, take them from other sources and
# make them directly readable like the mangas and manhwas". The Novels page's
# shape over helpers/comic_sources, whose catalogue is one page. The links the
# page was first made of are its second tab: a subscription's comics can only
# be opened on the site that sells them.
COMIC_TABS = [{"key": "comics", "label": "Comics"},
              {"key": "comicsites", "label": "Sites"}]


def _comics_page():
    try:
        from helpers import comic_sources
        rows = comic_sources.cached_rows()
    except Exception:
        logs.exception("comics: the catalogue could not be read")
        rows = []
    saved = _saved_sides()
    return {"kind": "grid", "hero": None, "browse": "comics",
            "movietabs": COMIC_TABS, "movietab": "comics",
            # None, as on the Novels page: the filter's ticks come off the
            # rows, and the whole catalogue is on the page.
            "genrechoices": None, "genrereading": 1, "genrekind": "all",
            "title": "Comics", "note": "", "skip": 1,
            "rows": [_novel_row(e, saved) for e in rows]}


def _comics_live():
    from helpers import comic_sources
    saved = _saved_sides()
    return [_novel_row(e, saved) for e in comic_sources.browse()]


def _browse(route):
    """A live catalogue for one medium - a site sweep, so its own route.

    **tracker._fetch_browse_rows, not a fresh call of our own.** It is
    what the Qt page has always used: it writes the sweep into the same
    shared cache (memory and disk), fills all four `medium:` keys from
    the one sweep that produced them, and returns the *merged* list
    rather than the page it just fetched - so the depth already on
    screen is kept. Calling helpers.discover directly, as this did for a
    day, bypassed all three.

    Imported here rather than at module scope: tracker pulls in Qt, and
    run.py serves these same routes with no Qt in the process at all.
    """
    if route == "novels":
        rows, error = _novels_live(1)
        return {"rows": rows, "error": error} if error else {"rows": rows}
    if route == "comics":
        return {"rows": _comics_live()}
    kind = BROWSE_CACHE.get(route, "")
    if not kind:
        return {"rows": []}
    try:
        from windows import tracker
        rows = tracker._fetch_browse_rows(kind) or []
    except Exception as error:
        return {"rows": [], "error": str(error)[:120]}
    rows = _kind_fit([r for r in rows if isinstance(r, dict) and r.get("title")], kind)
    saved = _saved_sides()
    return {"rows": [_grid_row(e, saved) for e in rows]}



# ---- the shelves: Games, Apps, Websites ----------------------------
#
# windows/games.py and windows/link_grid.py are twins on purpose (the
# same SORT_OPTIONS, the same CARD_MARGINS, the same drag-reorder
# helper), so this is one route with a table rather than three.
#
# `art` is the difference that matters: a game draws its Steam poster at
# the full 160x216 card cover, an app or a website draws its icon square
# at 160x160 - link_grid's own words, "store icons are square originals,
# and cropping one to the movie tile's portrait would cut the sides off
# every logo".
SHELVES = {
    "games": {"file": "games.json", "title": "Games", "kind": "game",
              "shape": "poster", "noun": ("game", "games"),
              "sorts": ["Custom Order", "Name (A-Z)",
                        "Date Added (Newest)", "Last Played"],
              "stamp": "last_played"},
    "apps": {"file": "apps.json", "title": "Apps", "kind": "app",
             "shape": "square", "noun": ("app", "apps"),
             "sorts": ["Custom Order", "Name (A-Z)",
                       "Date Added (Newest)", "Last Used"],
             "stamp": "last_used"},
    "websites": {"file": "websites.json", "title": "Websites",
                 "kind": "site", "shape": "square",
                 "noun": ("website", "websites"),
                 "sorts": ["Custom Order", "Name (A-Z)",
                           "Date Added (Newest)", "Last Used"],
                 "stamp": "last_used"},
    # Links to comics sites, in a file of their own (helpers/comic_sites).
    "comicsites": {"file": "comics.json", "title": "Comics",
                   "kind": "comicsite", "shape": "square",
                   "noun": ("site", "sites"),
                   "sorts": ["Custom Order", "Name (A-Z)",
                             "Date Added (Newest)", "Last Used"],
                   "stamp": "last_used"},
}


def _missing_targets(entry):
    """This entry's app targets that are no longer on disk.

    link_grid.missing_app_targets, by its own rule: app targets only. A
    "site" target is a URL and asking the same question of one means a
    network probe, which that function is explicit about not doing.
    Re-stated here rather than imported because link_grid pulls in Qt and
    run.py serves these routes with no Qt in the process.
    """
    found = []
    for target in (entry.get("targets") or []):
        if not isinstance(target, dict) or target.get("type") != "app":
            continue
        path = str(target.get("target") or "")
        if path and not pathlib.Path(path).exists():
            found.append(path)
    return found


def _shelf_row(entry, shelf):
    row = _row(entry, shelf["kind"])
    row["name"] = str(entry.get("name") or entry.get("title") or "").strip()
    row["title"] = row["name"]
    row["shape"] = shelf["shape"]
    row["cover"] = backend.cover_url(entry, shelf["file"])
    # Comics: the site's language and whether it is free (comic_sites).
    row["meta"] = str(entry.get("note") or "")

    targets = [t for t in (entry.get("targets") or [])
               if isinstance(t, dict) and t.get("target")]
    missing = _missing_targets(entry)
    if missing:
        # "Not found" only when nothing on this card can launch - an
        # entry that opens three programs and lost one still works, and
        # saying otherwise would be wrong rather than cautious
        # (link_grid's own note).
        row["missing"] = ("Not found" if len(missing) >= len(targets)
                          else f"{len(missing)} of {len(targets)} not found")
        row["missing_paths"] = missing
    # What the page sorts by, so a sort never needs the server again.
    row["added_at"] = str(entry.get("added_at") or "")
    row["used_at"] = str(entry.get(shelf["stamp"]) or "")
    return row


def _shelf(route):
    shelf = SHELVES[route]
    if route == "comicsites":
        try:
            from helpers import comic_sites
            comic_sites.ensure()
        except Exception:
            logs.exception("comics: could not write the built-in sites")
    entries = _rows(shelf["file"])
    # The sort he last picked here (app_settings.get_shelf_sort), so the
    # page opens in it rather than in Custom Order every visit.
    try:
        from helpers import app_settings
        sort = app_settings.get_shelf_sort(route)
    except Exception:
        sort = ""
    if sort not in shelf["sorts"]:
        sort = shelf["sorts"][0]
    return {"kind": "shelf", "shelf": route, "hero": None,
            "title": shelf["title"], "sorts": shelf["sorts"], "sort": sort,
            "noun": list(shelf["noun"]),
            "movietabs": COMIC_TABS if route == "comicsites" else None,
            "movietab": route,
            "rows": [_shelf_row(e, shelf) for e in entries],
            "note": ""}


def _human_bytes(count) -> str:
    count = float(count or 0)
    if count >= 1000 * 1024 * 1024:
        return f"{count / (1024 * 1024 * 1024):.2f} GB"
    return f"{count / (1024 * 1024):.0f} MB"


def _size_text(job) -> str:
    """'123 MB / 456 MB · 27%' for a job that knows its size - the
    owner's ask, 7 September 2026: "add (how much loaded MBs/total MBs),
    also a %". The pull and the swarm both write bytes_done/bytes_total
    beside the fraction; a chapter job counts pages and says nothing."""
    total = int(job.get("bytes_total") or 0)
    if total <= 0:
        return ""
    done = max(0, min(int(job.get("bytes_done") or 0), total))
    return f"{_human_bytes(done)} / {_human_bytes(total)} · {100.0 * done / total:.0f}%"


def _downloads():
    """The queue as it stands, for a page that asks again every second.

    DownloadsPage polls on its own QTimer for the same reason: a download
    has no event to listen to, and a second is short enough that a
    progress bar reads as moving.
    """
    try:
        from helpers import downloads as queue
    except Exception as error:
        return {"kind": "downloads", "rows": [], "error": str(error)[:120]}
    try:
        jobs = list(queue.list_jobs() or [])          # oldest first, the worker's order
    except Exception as error:
        return {"kind": "downloads", "rows": [], "error": str(error)[:120]}

    # downloads_page.STATE_TEXT, so the two pages call a state the same
    # thing in front of the user.
    names = {queue.QUEUED: "Queued", queue.RUNNING: "Downloading",
             queue.DONE: "Finished", queue.FAILED: "Failed",
             queue.CANCELLED: "Cancelled", queue.PAUSED: "Paused"}
    active = {queue.QUEUED, queue.RUNNING, queue.PAUSED}
    rows = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        state = str(job.get("state") or "")
        rows.append({
            "id": str(job.get("id") or ""),
            "title": str(job.get("label") or ""),
            "state": state,
            "state_text": names.get(state, state.title()),
            # `progress` is a fraction on the record; the bar wants a
            # percentage and nothing else should do that arithmetic.
            "percent": round(100.0 * float(job.get("progress") or 0.0), 1),
            "detail": str(job.get("detail") or "")[:160],
            "size_text": _size_text(job) if state in active else "",
            "active": state in active,
            "can_pause": state in (queue.QUEUED, queue.RUNNING),
            "can_resume": state == queue.PAUSED,
        })
    return {"kind": "downloads", "title": "Downloads", "rows": rows,
            "folder": _download_folder(),
            "any_running": any(r["can_pause"] for r in rows),
            "any_paused": any(r["can_resume"] for r in rows),
            "any_active": any(r["active"] for r in rows)}


def _download_folder():
    """Where downloads land - downloads_page.saved_folder, without Qt.

    That module reads settings.json's "download_folder" and falls back to
    downloads.default_folder(); it is two lines, and importing it here
    would pull Qt into a server run.py starts without any.
    """
    try:
        stored = json.loads(
            (DATA / "settings.json").read_text(encoding="utf-8-sig"))
        folder = stored.get("download_folder") if isinstance(stored, dict) else None
        if folder:
            return str(folder)
    except Exception:
        pass
    try:
        from helpers import downloads as queue
        return str(queue.default_folder() or "")
    except Exception:
        return ""



# ---- Saved, History and Schedule -----------------------------------
#
# The window's bar opens these three (main.open_section), and they were
# header tabs on each tracker page before that. They had no web route at
# all, so set_active_section fell through and left the page on its own
# default - the owner's "the history/saved/schedule pages take me to the
# series page when I click on them".
VIDEO_KINDS = ("anime", "series", "movie")
READING_KINDS = ("manga", "manhwa", "manhua", "other", "novel", "comic")

# The two pills every one of these three pages opens with.
TABS = [{"key": "watch", "label": "Watch"}, {"key": "read", "label": "Read"}]

# Saved alone has a third (the owner, 1 January 2027: "add on the saved page,
# add next to Read and Watch tabs a new tab called Custom").
SAVED_TABS = TABS + [{"key": "custom", "label": "Custom"}]

# A week, matching tracker._SCHEDULE_DISK_TTL_S: the calendar covers
# seven days, so even a day-old copy still names most of what is coming
# and _calendar_rows drops whatever has already aired.
CALENDAR_TTL_S = 7 * 24 * 60 * 60
# tracker.SCHEDULE_RELEASED_LIMIT - the Read side lists what landed, not
# the whole sweep.
RELEASED_LIMIT = 20


def _side_rows(side):
    """Everything saved on one side of the Watch/Read split."""
    if side == "read":
        return [e for e in _rows("tracker.json")
                if str(e.get("type", "")).lower() in READING_KINDS
                or not e.get("type")]
    return [e for e in _rows("series.json")
            if str(e.get("type", "")).lower() in VIDEO_KINDS]


def _status_card(entry, resume=True):
    """A saved card: the status under the title, the number under that.

    tracker's own card draws all three, and the number in ACCENT - which
    is the only colour on the card and the thing being looked for.
    """
    row = _row(entry, resume=resume)
    row["status"] = str(entry.get("status") or "").strip()
    row["progress"] = _progress_text(entry)
    return row


# The statuses a saved title can carry, in the order Saved lists them -
# tracker._WATCHING_STATUSES / _READING_STATUSES, word for word (the owner,
# 11 December 2026: Watching, Plan to Watch, On Hold, Dropped, Completed).
# Kept here rather than imported because this module is the web server
# and must answer without a Qt page having been built.
SAVED_STATUSES = {
    "watch": ("Watching", "Plan to Watch", "On Hold", "Dropped", "Completed"),
    "read": ("Reading", "Plan to Read", "On Hold", "Dropped", "Completed"),
}


# Saved's inner tabs - the owner, 10 December 2026: "add on the Watch tab
# on the saved page more inside tabs on the mid like the collection and
# movies tabs on the movies page make it says Movies Series Anime
# Collections, and also for the read tab make it says Manga Manhwa Manhua
# Novels". key -> (label, the entry types it holds). "Other" is not one he
# named: it is drawn only when a reading entry carries that type (or none),
# so no saved title can fall off the page.
SAVED_SUBTABS = {
    "watch": (("movies", "Movies", ("movie", "movies")),
              ("series", "Series", ("series",)),
              ("anime", "Anime", ("anime",)),
              ("collections", "Collections", ())),
    "read": (("manga", "Manga", ("manga",)),
             ("manhwa", "Manhwa", ("manhwa",)),
             ("manhua", "Manhua", ("manhua",)),
             ("novels", "Novels", ("novel", "novels")),
             ("comics", "Comics", ("comic",)),
             ("other", "Other", ("other", ""))),
}


def _retype_saved():
    """A saved show carries its kind (helpers/anime_kind.retype_saved) -
    the owner, 11 December 2026: "why is Haikyuu on the series list on the
    saved? fix it". Once a minute at most. Never raises."""
    try:
        from helpers import anime_kind
        anime_kind.retype_saved()
    except Exception:
        logs.exception("Saved: the anime/series retype failed")


def _saved(side="watch", sub=""):
    """Saved, one numbered list per inner tab, in his own order.

    The owner, 10 December 2026: *"change the whole saved page design I
    want it to be like the collection page as a list and numbered, I want
    you to make it draggable to re-sort and always when added to list make
    it on the bottom of the list"*. So the order is the file's own -
    details.save_to_library appends, which is the bottom - and a drag is
    storage.move_entry on that file (`_saved_move`). A collection's place
    is its key's place in collections.json's `saved`, which set_saved
    appends to the same way. Status is no longer a grouping: it is a word
    on the row, and the Filter's status ticks still narrow the list.

    The grouped version this replaces, for the record of why statuses are
    all offered: the owner, 4 September 2026, "re-add like the Qt the other
    than Watching / Reading like on hold and so on in the saved!" - the
    filter offers every status of the side, used or not (`statuses`).
    """
    if side == "custom":
        return _saved_custom(sub)
    side = side if side in ("watch", "read") else "watch"
    tabs = SAVED_SUBTABS[side]
    if side == "watch":
        _retype_saved()
    entries = _side_rows(side)

    def kind_of(entry):
        return str(entry.get("type") or "").strip().lower()

    counts = {key: sum(1 for e in entries if kind_of(e) in kinds)
              for key, _label, kinds in tabs if kinds}
    colls = _saved_collection_rows() if side == "watch" else []
    if side == "watch":
        counts["collections"] = len(colls)
    shown = [(k, label) for k, label, _kinds in tabs
             if k != "other" or counts.get("other")]
    keys = [k for k, _label in shown]
    if sub not in keys:
        sub = next((k for k in keys if counts.get(k)), keys[0])
    if sub == "collections":
        rows = colls
    else:
        kinds = next(kinds for k, _label, kinds in tabs if k == sub)
        rows = [_status_card(e) for e in entries if kind_of(e) in kinds]
    statuses = (list(COLLECTION_STATUSES) if sub == "collections"
                else list(SAVED_STATUSES[side]))
    # **Grouped by status, in the statuses' order** - the owner, 11
    # December 2026: "always sort the Saved like this 1- Watching 2- Plan to
    # Watch 3- On Hold 4- Dropped 5- Completed" (it was "Completed always at
    # the bottom" the day before; Completed is still last). Stable, so his
    # dragged order holds inside each group. A status outside the list goes
    # after Dropped and before Completed. app.js draws a line per group.
    rows = sorted(rows, key=lambda r: _status_rank(r.get("status"), statuses))
    for i, row in enumerate(rows):
        row["no"] = f"{i + 1:02d}"
    label = dict(shown)[sub]
    n = len(rows)
    return {"kind": "saved", "hero": None, "title": "Saved",
            "tabs": SAVED_TABS, "tab": side, "cardstyle": "status",
            "subtabs": [{"key": k, "label": lab, "count": counts.get(k, 0)}
                        for k, lab in shown],
            "sub": sub, "statuses": statuses,
            "homestatuses": _home_statuses_for(sub, statuses),
            "rows": rows,
            "note": (f"{n} saved in {label}" if n else f"nothing saved in {label} yet")}


def _library_match(entry):
    """The Watch or Read list's own entry for this title, or None, by
    custom_lists.same - which never crosses a film and a series, or an anime
    and a manga, of one name."""
    from helpers import custom_lists
    name = "series.json" if custom_lists.side(entry) == "watch" else "tracker.json"
    return next((r for r in _rows(name) if custom_lists.same(r, entry)), None)


def _listed(entry) -> bool:
    """Whether a title is saved in any list - what a Save button wears."""
    from helpers import custom_lists
    if custom_lists.holding(entry):
        return True
    if entry.get("collection"):
        from helpers import film_collections as fc
        return str(entry["collection"]) in fc.saved()
    return _library_match(entry) is not None


def _custom_rows(items):
    """One custom list's rows, both sides together, in his own order.

    A title that is also in the Watch or Read list is drawn from that entry,
    so its status and number are the ones every other page shows; any other
    is drawn from the list's own record, with History's number under it and
    the status a save would give it now (`_unsaved_status`).
    `key` is the row's place in this list, `id` only ever the library's."""
    from helpers import film_collections as fc
    watched, opened = fc.marks()
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("collection"):
            card = _saved_collection_row(str(item["collection"]), watched, opened)
            if card is None:
                continue
            card["word"] = "Collection"
        else:
            entry = _library_match(item)
            shown = dict(item)
            if entry is None:
                shown.pop("id", None)
            card = _status_card(shown if entry is None else entry)
            card["word"] = card["type"]
            if not card["status"]:
                card["status"] = _unsaved_status(item) if entry is None else ""
        card["key"] = str(item.get("id") or "")
        out.append(card)
    return out


# The Custom tab's groups: the two sides' statuses paired, because one list
# holds both. The owner, 1 January 2027: "add on the custom saved page a
# separators like the other pages make their names: Watching / Reading, Plan
# to Watch / Read and so on".
CUSTOM_GROUPS = (("Watching / Reading", ("Watching", "Reading")),
                 ("Plan to Watch / Read", ("Plan to Watch", "Plan to Read")),
                 ("On Hold", ("On Hold",)),
                 ("Dropped", ("Dropped",)),
                 ("Completed", ("Completed",)))


def _unsaved_status(entry) -> str:
    """What a title that is only in his own lists stands at, by the rule
    details.save_to_library gives a new save: started once History holds it,
    a watched film Completed, otherwise Plan to."""
    from helpers import custom_lists, history
    reading = custom_lists.side(entry) == "read"
    if not history.started(entry):
        return "Plan to Read" if reading else "Plan to Watch"
    if (str(entry.get("type") or "").strip().lower() in ("movie", "movies")
            and history.FILM_KEY in (history.get(entry).get("watched") or ())):
        return "Completed"
    return "Reading" if reading else "Watching"


def _saved_custom(sub=""):
    """Saved's Custom tab: an inner tab per list he made
    (helpers/custom_lists), grouped by CUSTOM_GROUPS. His dragged order holds
    inside each group, as on the other two tabs."""
    from helpers import custom_lists
    lists = custom_lists.all_lists()
    chosen = next((r for r in lists if str(r["id"]) == sub),
                  lists[0] if lists else None)
    rows = _custom_grouped(chosen["items"]) if chosen else []
    names = [label for label, _words in CUSTOM_GROUPS]
    for i, row in enumerate(rows):
        row["no"] = f"{i + 1:02d}"
    used = {str(r.get("status") or "") for r in rows}
    statuses = [s for _label, words in CUSTOM_GROUPS for s in words if s in used]
    n = len(rows)
    note = ("Make a list, then add anything you watch or read to it"
            if chosen is None else
            f"{n} saved in {chosen['name']}" if n else
            f"nothing saved in {chosen['name']} yet")
    return {"kind": "saved", "hero": None, "title": "Saved",
            "tabs": SAVED_TABS, "tab": "custom", "cardstyle": "status",
            "subtabs": [{"key": str(r["id"]), "label": str(r.get("name") or ""),
                         "count": len(r["items"])} for r in lists],
            "sub": str(chosen["id"]) if chosen else "",
            "statuses": statuses, "homechoices": names,
            "homestatuses": (_custom_home_groups(chosen["id"]) if chosen else []),
            "rows": rows, "note": note}


def _custom_grouped(items) -> list:
    """A custom list's rows by CUSTOM_GROUPS, his own order inside each."""
    rows = _custom_rows(items)
    group_of = {word.lower(): label for label, words in CUSTOM_GROUPS for word in words}
    for row in rows:
        row["group"] = group_of.get(str(row.get("status") or "").lower(),
                                    str(row.get("status") or ""))
    names = [label for label, _words in CUSTOM_GROUPS]
    rows.sort(key=lambda r: _status_rank(r["group"], names))
    return rows


def _custom_home_groups(list_id) -> list:
    """Which groups of one custom list Home shows - none until he ticks some.

    The other tabs start with everything ticked because Home already showed
    the Watch and Read lists. A custom list was never on Home, and putting
    every one there unasked would fill it with rows he did not ask for."""
    try:
        from helpers import app_settings
        mine = app_settings.get_home_statuses().get(str(list_id)) or []
    except Exception:
        mine = []
    return [label for label, _words in CUSTOM_GROUPS if label in mine]


def _custom_home_sections(hidden=()) -> list:
    """Home's row for each custom list with something ticked under Show on
    Home - the owner, 1 January 2027: "add the show on home button also on
    the custom lists!"."""
    out = []
    try:
        from helpers import custom_lists
        for row in custom_lists.all_lists():
            ticked = _custom_home_groups(row["id"])
            if not ticked:
                continue
            cards = [c for c in _custom_grouped(row["items"]) if c["group"] in ticked
                     and (_home_key({"type": "Movie"}) if c.get("kind") == "collection"
                          else _home_key(c)) not in (hidden or ())]
            out.append({"title": str(row.get("name") or ""),
                        "key": f"list:{row['id']}", "rows": cards})
    except Exception:
        logs.exception("Home: the custom lists could not be drawn")
    return out


# What a saved collection's status can be: read off its films until he sets
# one by hand (film_collections.saved_status, 12 December 2026).
COLLECTION_STATUSES = SAVED_STATUSES["watch"]


def _status_rank(status, statuses) -> int:
    words = [s.lower() for s in statuses]
    word = str(status or "").strip().lower()
    if word in words:
        return words.index(word) * 2
    return words.index("completed") * 2 - 1 if "completed" in words else len(words) * 2


def _is_completed(status) -> bool:
    return str(status or "").strip().lower() == "completed"


def _home_statuses_for(sub, statuses) -> list:
    """The statuses of one Saved tab that Home shows - every one, until he
    unticks some (app_settings.get_home_statuses)."""
    try:
        from helpers import app_settings
        mine = app_settings.get_home_statuses().get(sub)
    except Exception:
        mine = None
    if mine is None:
        return list(statuses)
    return [s for s in statuses if s in mine]


# An entry's type -> its Saved tab, for Home's per-tab status ticks.
_SAVED_TAB_OF = {kind: key for side in SAVED_SUBTABS.values()
                 for key, _label, kinds in side for kind in kinds}


def _on_home(entry) -> bool:
    """Whether Home shows this saved entry: its status is ticked under
    Show on Home on its Saved tab (an entry with no status reads as the
    side's first, as Saved draws it)."""
    kind = str(entry.get("type") or "").strip().lower()
    sub = _SAVED_TAB_OF.get(kind, "")
    side = "read" if kind in READING_KINDS or not kind else "watch"
    statuses = SAVED_STATUSES[side]
    status = str(entry.get("status") or "").strip() or statuses[0]
    if status not in statuses:
        return True
    return status in _home_statuses_for(sub, statuses)


def _saved_status_set(side, ids, status, sub=""):
    """Select mode's Change Status: one status onto every picked entry, each
    through storage.update_entry, then one changes.bump for the lot (rule
    13). The statuses are the side's own - the right-click menu's list.
    The Collections tab's picks are collections.json's (film_collections)."""
    if sub == "collections":
        from helpers import film_collections as fc
        changed = fc.set_status(ids, status)
        return {"ok": bool(changed), "changed": changed}
    side = side if side in ("watch", "read") else "watch"
    if status not in SAVED_STATUSES[side]:
        return {"ok": False, "changed": 0}
    from helpers import storage
    name = "tracker.json" if side == "read" else "series.json"
    stamp = storage.now_iso()
    changed = sum(1 for i in ids if i and storage.update_entry(
        name, i, {"status": status, "updated_at": stamp}))
    if changed:
        try:
            from helpers import changes
            changes.bump()
        except Exception:
            pass
    return {"ok": bool(changed), "changed": changed}


def _home_statuses_set(sub, statuses):
    from helpers import app_settings
    keys = {k for side in SAVED_SUBTABS.values() for k, _l, _kinds in side}
    if sub not in keys:
        from helpers import custom_lists
        if custom_lists.get(sub) is None:
            return {"ok": False}
    app_settings.set_home_statuses(sub, statuses)
    try:
        from helpers import changes
        changes.bump()
    except Exception:
        pass
    return {"ok": True}


def _saved_collection_rows():
    """His saved collections as list rows, in the order he keeps them."""
    out = []
    try:
        from helpers import film_collections as fc
        keep = fc.saved()
        if not keep:
            return out
        watched, opened = fc.marks()
        for cid in keep:
            card = _saved_collection_row(cid, watched, opened)
            if card is not None:
                out.append(card)
    except Exception:
        logs.exception("Saved collections could not be drawn")
    return out


def _saved_collection_row(cid, watched, opened):
    from helpers import film_collections as fc
    row = fc.get(cid)
    if row is None:
        return None
    st = fc.state(row, watched, opened)
    card = _collection_card(row, st, progress=bool(st["watched"]))
    card["status"] = fc.saved_status(st, cid)
    card["kind"] = "collection"
    card["cover"] = (card.get("posters") or [""])[0]
    return card


def _saved_move(side, sub, moved, target):
    """A drop on Saved's list: `moved` takes `target`'s place (storage.
    move_in_list's "onto"), in the file the list is read from. Bumps
    helpers.changes at the write, so Home and any open page follow (rule
    13)."""
    moved, target = str(moved or ""), str(target or "")
    if not moved or not target or moved == target:
        return {"ok": False}
    if side == "custom":
        from helpers import custom_lists
        ok = custom_lists.move(sub, moved, target)
    elif side == "watch" and sub == "collections":
        from helpers import film_collections as fc
        ok = fc.move_saved(moved, target)
    else:
        from helpers import storage
        name = "tracker.json" if side == "read" else "series.json"
        ok = storage.move_entry(name, moved, target)
        if ok:
            try:
                from helpers import changes
                changes.bump()
            except Exception:
                pass
    return {"ok": bool(ok)}


def _history_when(stamp):
    """"Just now" / "3h ago" / "12 Aug" - tracker._history_when, to the
    word. Relative near the present, absolute past a week, which is how
    a person reads "when did I watch this"."""
    from datetime import datetime, timezone
    text = str(stamp or "").strip()
    if not text:
        return ""
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    gap = datetime.now(timezone.utc) - when
    minutes = gap.total_seconds() / 60
    if minutes < 2:
        return "Just now"
    if minutes < 60:
        return f"{int(minutes)}m ago"
    if minutes < 60 * 24:
        return f"{int(minutes // 60)}h ago"
    if gap.days < 7:
        return f"{gap.days}d ago"
    return when.astimezone().strftime("%d %b")


def _history_page(side="watch"):
    """Everything opened, newest first, on one side of the split.

    **A list of rows, not a strip of posters.** The owner, 2 September
    2026: "the history is not showing like it was in the Qt, make it the
    same design with keeping the WebView2". tracker._build_history_row is
    what it was: a 46x62 cover, the title with its progress under it, and
    on the right when it was opened over an "In Saved" / "Not saved" tag
    - that tag being the whole reason the section exists, since a title
    reached through Discover leaves a trace here and nowhere else.

    The header carries the count and Clear History, exactly as the Qt
    page's did.
    """
    side = side if side in ("watch", "read") else "watch"
    kinds = READING_KINDS if side == "read" else VIDEO_KINDS
    rows = [r for r in _rows("history.json")
            if str(r.get("type", "")).lower() in kinds]
    rows.sort(key=lambda r: str(r.get("last_opened") or ""), reverse=True)
    saved = _saved_sides()

    out = []
    for entry in rows:
        row = _row(entry)
        # **No tick count on the line at all** - the owner, 4 September
        # 2026: "do not show how many ch/ep marked at all!". It had said
        # "7 episodes marked" beside S01E01 about seven *specials*
        # (helpers/episode_watch_state_patch), and counting only the
        # placeable marks was still one more number on a row whose one
        # useful number is the one in front of it.
        #
        # `metabase` is the rest of the line either side of that number,
        # so app.js can replace the number in place when a mark is
        # written rather than redrawing the page (see _progress_now and
        # progressInto). With nothing else on the line it is empty, and
        # the separator with it.
        row["meta"] = row["prog"]
        row["metabase"] = ""
        row["sep"] = ""
        row["when"] = _history_when(entry.get("last_opened"))
        row["saved"] = _is_saved(entry, saved)
        # **History's own key, for Remove from History.** The owner, 11
        # December 2026: "when I go to history and remove some then leave
        # its page and come back again, the removed are back there!". The
        # menu sent the card's `id`, which _row makes the saved entry's id
        # whenever the row carries one - so history.forget matched nothing
        # for 22 of his 70 rows (every saved title, and titles whose save
        # had since been removed), and the row only left the screen.
        row["hkey"] = str(entry.get("key") or "")
        out.append(row)
    return {"kind": "history", "hero": None, "title": "History",
            "tabs": TABS, "tab": side, "rows": out,
            "note": (f"{len(out)} title{'s' if len(out) != 1 else ''}"
                     if out else
                     "Nothing here yet. Anything you play or read shows up "
                     "here - including titles you have not saved.")}


def _when_words(at):
    """"Tomorrow", "Today", or the weekday - the Qt page's own headings."""
    from datetime import datetime, timezone
    try:
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return "Scheduled", "", ""
    local = when.astimezone()
    today = datetime.now(timezone.utc).astimezone().date()
    days = (local.date() - today).days
    head = ("Today" if days == 0 else "Tomorrow" if days == 1
            else local.strftime("%A") if 0 < days < 7
            else local.strftime("%d %b"))
    slot = local.strftime("%A %I:%M %p").replace(" 0", " ")
    left = when - datetime.now(timezone.utc)
    total = int(left.total_seconds())
    if total < 0:
        countdown = "now"
    elif total < 3600:
        countdown = f"{total // 60}m"
    elif total < 86400:
        countdown = f"{total // 3600}h {(total % 3600) // 60}m"
    else:
        countdown = f"{total // 86400}d {(total % 86400) // 3600}h"
    return head, slot, countdown


def _calendar_rows():
    """The week's airing calendar, off disk.

    `schedule_cache.json` is written by tracker._save_upcoming_calendar
    and is the *only* thing that ever knew about a show the owner has not
    saved - AniList's 403 is why it exists at all (tracker's own note).
    Read here rather than fetched: this server holds no network budget,
    and tracker.prewarm_discover queues _fetch_upcoming_calendar at every
    launch whenever the in-memory copy is over 12h old - which is what
    keeps the file current now that the Qt Schedule tab, the other thing
    that used to refill it, is no longer built at all.
    """
    from datetime import datetime, timezone
    try:
        stored = json.loads(
            (DATA / "schedule_cache.json").read_text(encoding="utf-8-sig"))
        age = time.time() - float(stored["at"])
    except Exception:
        return []                    # unreadable, or no stamp on it
    if age < 0 or age > CALENDAR_TTL_S:
        return []
    now = datetime.now(timezone.utc)
    found = []
    for row in (stored.get("rows") or []):
        if not isinstance(row, dict) or not row.get("at"):
            continue
        try:
            when = datetime.fromisoformat(str(row["at"]).replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when <= now:
            continue                  # already out; the Qt page drops it too
        found.append((when.isoformat(), row))
    found.sort(key=lambda item: item[0])
    return found


def _released_rows():
    """The Read side's "Recently Released" - the same rows Discover's
    Latest strip draws, which is the one list the Qt page used here
    (tracker._fetch_released_rows shares its cache entry). No dates:
    nobody announces a scanlation, so these are what has *landed*."""
    try:
        cached = storage.load("discover_cache.json", {})
    except Exception:
        return []
    block = cached.get("reading_latest") if isinstance(cached, dict) else None
    rows = (block or {}).get("rows") if isinstance(block, dict) else None
    # **Reading kinds only, one row per title.** The owner, 2 September
    # 2026: "in the reading schedule there is HxH anime!!!!". Measured
    # that day: the row was 3asq's *manga* (its poster is the volume 35
    # cover, the url its chapter list) sitting first because the site's
    # front page leads with a popular-titles slider that
    # manga_sites._browse_html now skips - so the wrong picture was a
    # symptom of the wrong order, not of a video row. This guard is for
    # the day a video row does land in the block: nothing here can show
    # an episode, so a Watch kind is dropped rather than listed as a
    # chapter. Duplicates go too - the same cache held Hunter X Hunter
    # at seven indexes (a slider card and a wall card share a url, but
    # two sites do not), and a schedule listing one title twice reads as
    # two releases.
    out, seen = [], set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("type") or "").strip().lower() in _WATCH_KINDS:
            continue
        key = " ".join(str(row.get("title") or "").lower().split())
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(row)
        if len(out) >= RELEASED_LIMIT:
            break
    return out


_WATCH_KINDS = frozenset({"anime", "series", "movie", "movies", "video"})


def _schedule_row(entry, when="", saved=False):
    row = _row(entry)
    head, slot, countdown = _when_words(when) if when else ("", "", "")
    row.update({"day": head, "slot": slot, "countdown": countdown,
                "at": str(when or ""),
                # The other names AniList knows the title by, for the
                # details page's id lookup (web_pages._transient).
                "titles": [t for t in (entry.get("titles") or []) if t],
                "saved": bool(saved), "progress": _progress_text(entry)})
    return row


def _schedule(side="watch"):
    """What is due: everything saved first, then everything else.

    **Two groups, and every saved row above every unsaved one** - the
    owner's ask twice over, most recently 2 September 2026: "in the
    schedule make all appear and the saved on top like the old Qt
    design". tracker._schedule_rows is explicit that this is not one
    sorted list with a tiebreak, because a tiebreak only orders within a
    shared clock slot.

    It showed one row before this, because it read `next_release` off the
    saved files and nothing else - and `next_release` is only ever
    written onto a title the owner keeps. Everything the Qt page listed
    under "Airing Soon" comes from the calendar cache, which this never
    opened (see _calendar_rows), so 40 rows were sitting on disk unread.
    """
    side = side if side in ("watch", "read") else "watch"
    saved_entries = _side_rows(side)
    saved_titles = {str(e.get("title") or "").strip().lower()
                    for e in saved_entries}

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    mine = []
    for entry in saved_entries:
        block = entry.get("next_release")
        at = str((block or {}).get("at") or "") if isinstance(block, dict) else ""
        if not at:
            continue
        try:
            when = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when <= now:
            continue
        mine.append((when.isoformat(), entry))
    mine.sort(key=lambda item: item[0])
    saved_rows = [_schedule_row(entry, when, saved=True)
                  for when, entry in mine]

    # **Only what he actually keeps.** The owner, 4 September 2026:
    # "make sure that the schedule cards be from watch and read we really
    # have!", with a screenshot of one of these rows opening a details
    # page that read "This entry has no matched title, so there is no
    # episode list to show."
    #
    # That is what a calendar row is: `_calendar_rows` reads
    # schedule_cache.json, which is the week's whole airing calendar and
    # was written precisely because it "is the only thing that ever knew
    # about a show the owner has not saved". A title he does not keep has
    # no entry, so opening it builds a transient one with no id - nothing
    # to list episodes from, and nothing for a mark to be written onto,
    # which is the second half of his report ("mark as watched ... when I
    # enter from the schedule page they have the old issue").
    #
    # This reverses the 2 September ask that put the whole calendar here
    # ("in the schedule make all appear"), and it is the later
    # instruction: a row that cannot be opened is worse than a shorter
    # list. The Saved block above is untouched.
    # **Every row is one of his own entries.** The owner, 4 September
    # 2026: "make sure that the schedule cards be from watch and read we
    # really have!", with a screenshot of a row that opened a details
    # page reading "This entry has no matched title, so there is no
    # episode list to show."
    #
    # That is what these rows were. `_calendar_rows` reads
    # schedule_cache.json, which its own docstring calls "the *only*
    # thing that ever knew about a show the owner has not saved", and
    # this loop kept exactly those - `title.lower() in saved_titles` was
    # a *skip*. A title he does not keep has no entry, so opening it
    # builds a transient one with no id: nothing to list episodes from,
    # and nothing for a tick to be written onto, which is the second half
    # of his report ("the mark as watched and unwatched ... when I enter
    # from the schedule page they have the old issue").
    #
    # So the calendar is now a source of *dates* for titles he already
    # has, and the row itself is built from his entry - its id, its
    # cover, its progress. The Saved block above is untouched; this one
    # catches what that block misses, which is a title of his with no
    # `next_release` stamp written onto it yet.
    mine_by_title = {}
    for entry in saved_entries:
        key = " ".join(str(entry.get("title") or "").lower().split())
        if key and key not in mine_by_title:
            mine_by_title[key] = entry
    already = {str(e.get("id") or "") for _w, e in mine}

    def _his(title):
        return mine_by_title.get(" ".join(str(title or "").lower().split()))

    # **Both: his own first, then everything else airing.** The owner, 4
    # September 2026, in two steps - "make sure that the schedule cards
    # be from watch and read we really have!", and then "re-add the
    # schedule cards even the unsaved, and make sure to show the ones in
    # the app!!!! like the Qt before".
    #
    # The first version of this loop kept only what he does *not* have
    # (`title in saved_titles` was a `continue`), which is why a row
    # opened a page reading "This entry has no matched title": a title he
    # does not keep has no entry, so nothing could list its episodes or
    # take a tick. Keeping only his own answered that and emptied the
    # Watch tab - measured on his files, **none** of the forty calendar
    # rows is one of his three watched titles.
    #
    # So both, in that order. A row of his is built from his entry - its
    # id, its cover, its progress - and opens exactly as it does from
    # Home. A row that is not his is the calendar's own, as it was
    # before, and opens the details page on its title and picture; the
    # calendar carries no IMDb id for any of its forty rows (measured),
    # so an unsaved one still has no episode list to show, and that is
    # the same answer the Qt page gave.
    rest, others = [], []
    if side == "read":
        for item in _released_rows():
            entry = _his(item.get("title"))
            if entry is not None:
                if str(entry.get("id") or "") in already:
                    continue
                rest.append(_schedule_row(entry, saved=True))
                already.add(str(entry.get("id") or ""))
                continue
            row = dict(item)
            row.setdefault("cover_url", item.get("poster") or "")
            others.append(_schedule_row(row))
    else:
        for when, item in _calendar_rows():
            entry = _his(item.get("title"))
            if entry is not None:
                if str(entry.get("id") or "") in already:
                    continue
                row = _schedule_row(entry, when, saved=True)
                episode = str(item.get("episode") or "").strip()
                if episode and not row.get("progress"):
                    row["progress"] = f"E{episode}"
                rest.append(row)
                already.add(str(entry.get("id") or ""))
                continue
            row = dict(item)
            episode = str(item.get("episode") or "").strip()
            if episode:
                row["progress"] = f"E{episode}"
            others.append(_schedule_row(row, when))
    rest += others

    blocks = []
    if saved_rows:
        blocks.append({"title": "Saved",
                       "note": "Upcoming releases from your Saved list",
                       "rows": saved_rows})
    if rest:
        blocks.append({"title": ("Recently Released" if side == "read"
                                 else "Airing Soon"),
                       "note": ("The newest chapters from your sites"
                                if side == "read"
                                else "Everything else airing this week"),
                       "rows": rest})
    total = len(saved_rows) + len(rest)
    return {"kind": "schedule", "hero": None, "title": "Schedule",
            "tabs": TABS, "tab": side, "blocks": blocks,
            "note": (f"{len(saved_rows)} saved  ·  {len(rest)} more"
                     if total else "nothing scheduled")}


# How many rows one "load more" asks for. tracker._category_more_worker
# passes its own DISCOVER_LIMIT (30) for both halves of this, and the
# measurement quoted below was taken with that number - so this is 30,
# and not Discover's per-row TOP10, which caps a row rather than a page.
#
# **It went missing, and that is worth recording.** A block of this file
# was duplicated - eleven functions defined twice, the stale copy
# shadowing the newer one - and removing the duplicate took this constant
# with it, because it lived only in the removed half. The check
# afterwards looked for names defined *twice* and never for names that
# had become undefined, so `_more` raised NameError on every call and
# answered `{"rows": [], "error": ...}`. The page then counted two dry
# batches and stopped asking: the owner's "the watch and read pages do
# not load when scrolling down", twice.
MORE_LIMIT = 30


def _more(route, have, skip):
    """The next batch past what is already on screen.

    tracker._category_more_worker's own split, and its measurement:
    "Video kinds page Cinemeta by `skip`, the *source's* cursor, not the
    screen's row count - the two drift apart and paging by the screen
    count is what killed the Series section. The reading kinds have no
    offset to ask for: the sweep is re-run wider (limit = `have` + one
    page) and the overlap is dropped by title" - +29 new rows for Manhwa,
    +25 Other, +11 Manhua, +3 Manga on his own sites.
    """
    if route.startswith(("genre:", "cast:")):
        return _more_browse(route, have, skip)
    if route == "novels":
        rows, error = _novels_live(skip + 1)
        answer = {"rows": rows, "skip": skip + 1, "pending": 0}
        if error:
            answer["error"] = error
        return answer
    if route == "comics":
        return {"rows": [], "skip": skip, "pending": 0}
    if route.startswith("novelgenre:"):
        _kind, site, url = route.split(":", 2)
        try:
            from helpers import novel_sites
            found = novel_sites.genre_page(site, url, max(1, skip) + 1)
        except Exception:
            found = []
        saved = _saved_sides()
        return {"rows": [_novel_row(e, saved) for e in found],
                "skip": max(1, skip) + 1, "pending": 0}
    kind = BROWSE_CACHE.get(route, "")
    if not kind:
        return {"rows": [], "skip": skip}
    try:
        from helpers import discover
        pending = 0
        if kind.startswith("medium:"):
            medium = kind.split(":", 1)[1]
            found = discover.reading_sites_by_medium_all(limit=have + MORE_LIMIT)
            rows = (found or {}).get(medium) or []
            # Titles the sweep is still classifying - the page keeps
            # asking while this is non-zero instead of calling an empty
            # batch "dry" (discover.CLASSIFY_BUDGET_S).
            pending = int(discover.sweep_pending() or 0)
        else:
            video = "movie" if route == "movies" else route
            rows = discover.discover_video(video, query="", limit=MORE_LIMIT,
                                           skip=skip)
    except Exception as error:
        return {"rows": [], "skip": skip, "error": str(error)[:120]}
    rows = [r for r in (rows or []) if isinstance(r, dict) and r.get("title")]
    saved = _saved_sides()
    return {"rows": [_grid_row(r, saved) for r in rows],
            "skip": skip + len(rows), "pending": pending}


# One Cinemeta genre page is 50 rows (measured 2 September 2026: a
# genre catalog asked for 60 answered 50, series and movies alike), so a
# scroll batch asks for exactly one page per kind rather than MORE_LIMIT
# - a 30-row slice of a 50-row page is the same request paid twice.
GENRE_PAGE = 50
# The first cast page. TMDB answers a whole filmography in one call
# (62 credits for Alan Ritchson, measured), so this is a slice of memory
# and the size is only how much the page draws before its first scroll.
CAST_PAGE = 60


# The three kinds a video genre or a cast page can be filtered to, and
# what each asks its source for. "All" is the page as it was.
BROWSE_TABS = (("all", "All", ()),
               ("anime", "Anime", ("anime",)),
               ("series", "Series", ("series",)),
               ("movies", "Movies", ("movie", "movies")))


def _tab_rows(rows, tab):
    """`rows` filtered to one of BROWSE_TABS. "all" keeps everything.

    The type is the row's own - discover._video_row and people._row both
    write it, and people's is already Anime/Series/Movie (it reads
    TMDB's animation genre plus a Japanese origin, see helpers/people).
    """
    wanted = dict((key, kinds) for key, _label, kinds in BROWSE_TABS).get(tab)
    if not wanted:
        return rows
    return [r for r in rows
            if str(r.get("type") or "").strip().lower() in wanted]


def _browse_tabs(tab):
    return [{"key": key, "label": label} for key, label, _k in BROWSE_TABS], (
        tab if tab in dict((k, 1) for k, _l, _n in BROWSE_TABS) else "all")


_READING_SWEEPS = {}           # genre -> the thread running its sweep
_READING_SWEEPS_LOCK = threading.Lock()
_READING_SWEEP_STARTED = {}     # genre -> monotonic of the last start


def _reading_sweep_running(name):
    with _READING_SWEEPS_LOCK:
        thread = _READING_SWEEPS.get(name)
        return bool(thread is not None and thread.is_alive())


def _start_reading_sweep(name):
    """Run discover.reading_genre_sites for `name` on a thread, one per
    genre at a time, and no more than once every RESWEEP_GAP_S - the
    page pulls every 700ms while pending and each pull must not start a
    browse of its own. Returns True while a sweep is running."""
    with _READING_SWEEPS_LOCK:
        thread = _READING_SWEEPS.get(name)
        if thread is not None and thread.is_alive():
            return True
        last = _READING_SWEEP_STARTED.get(name, 0.0)
        if time.monotonic() - last < RESWEEP_GAP_S:
            return False

        def _run():
            try:
                from helpers import discover
                found = discover.reading_genre_sites(name, limit=120)
                logs.info(f"reading genre sweep: {name}: {len(found or [])} rows, "
                          f"{int(discover.sweep_pending() or 0)} still classifying")
            except Exception:
                logs.exception(f"reading genre sweep failed for {name}")

        thread = threading.Thread(target=_run, name=f"genre-sweep-{name}", daemon=True)
        _READING_SWEEPS[name] = thread
        _READING_SWEEP_STARTED[name] = time.monotonic()
        thread.start()
        return True


_READING_DEEP = [None]          # the thread reading deeper listing pages
_READING_DEEP_LOCK = threading.Lock()


def _start_reading_deep():
    """Run discover.reading_deep_browse on a thread, one at a time for the
    whole app (the pages are the same for every genre). True while one
    runs or was just started, False once every page has been read."""
    from helpers import discover
    with _READING_DEEP_LOCK:
        thread = _READING_DEEP[0]
        if thread is not None and thread.is_alive():
            return True
        if not discover.reading_deep_left():
            return False
        thread = threading.Thread(target=discover.reading_deep_browse,
                                  name="reading-deep", daemon=True)
        _READING_DEEP[0] = thread
        thread.start()
        return True


def _genre_kinds(tab):
    """Which catalogs a tab covers - all three unless it names some."""
    for key, _label, names in BROWSE_TABS:
        if key == tab and names:
            return tuple(k for k in ("anime", "series", "movie") if k in names)
    return ("anime", "series", "movie")


def _genre_indexed(name, tab="all", want=None):
    """Rows carrying this genre out of helpers/catalog_index - every
    catalogue row this machine has ever fetched, with its genres, newest
    first and deduplicated across the kinds a tab covers.

    No network and no wait: this is a read of one file the app already
    keeps. Soft, because a page drawn from Cinemeta alone is slower but
    correct, and an unreadable index must not empty a genre."""
    want = int(want or GENRE_INDEX_LIMIT)
    rows, seen = [], set()
    try:
        from helpers import catalog_index
        for kind in _genre_kinds(tab):
            for row in catalog_index.rows_for(kind, name, limit=want):
                key = str(row.get("imdb_id") or "")
                if key and key not in seen and len(rows) < want:
                    seen.add(key)
                    rows.append(dict(row))
    except Exception:
        return []
    return rows


def _genre_video(name, skip, limit, tab="all", have=0):
    """One page of a video genre, series and movies both, from one
    cursor: (rows, next cursor, kinds still running).

    **The index first, and only the page's kind from Cinemeta** (8
    September 2026, the owner: "when I select some filter in the watch
    or read pages, it loads but super super slow"). Every catalogue row
    this machine has fetched is in helpers/catalog_index with its
    genres; the rows carrying this genre are answered at once, with no
    wait, and the Cinemeta walk runs behind them as `pending`. A tab
    names one kind, so the other two are not asked at all - the Anime
    page's tick used to fetch series and movies too and throw them away
    (_tab_rows). On a machine that has never scrolled, the index is
    empty and the walk is waited for as before.

    **One skip for both kinds, advanced by the larger batch.** Two
    cursors packed into the one integer the page hands back was the
    alternative, and it buys nothing: both catalogs page from 0 in
    lockstep while they last, and once the shorter one is spent every
    later skip is past its end and answers [], so nothing is ever served
    twice and the cursor never has to know which of the two ran out.
    Dry when both answer nothing.

    **Both catalogs at once, not one after the other.** Measured 3
    September 2026 on Action: a Cinemeta genre page is 0.3-1.0s when its
    CDN has it and 2-10s when it does not, and the serial version paid
    both in a row - 9.9s for the skip=50 batch, 5.1s for skip=100, 6.6s
    for the empty answer past the end. Two workers make a batch cost its
    slower page rather than the sum: per-kind pages measured serially
    at skips 250-400 summed to 4.3 / 1.4 / 1.3 / 3.3s, while the
    parallel batch (skips 750-900, so not the same pages - Cinemeta's
    jitter is per request) took 1.9 / 1.1 / 2.9 / 1.2s of wall, and the
    dry answer past the end 0.44s. The page stops after two dry
    batches (app.js moreOnScroll), so the end costs under a second."""
    from concurrent.futures import ThreadPoolExecutor
    from helpers import discover

    # **The cursor has to advance by pages read, not by rows kept.** The
    # owner, 4 September 2026: "in the anime page, when I select Romance
    # in the filter it does show only 1 anime, while there are more as
    # romance!". The count is answered by app.js pullGenre walking this
    # route - and the walk was standing still. Measured that day, asking
    # for Romance anime four times in a row:
    #
    #   /api/genre        14 rows   unique 14
    #   /api/more skip=50 20 rows   unique 14   (every one already shown)
    #   skip=100          30 rows   unique 14
    #   skip=150           5 rows   unique 14
    #
    # Because anime is series-filtered-by-genre at the Cinemeta end, the
    # genre is applied to the *rows* and discover_video walks several
    # catalog pages to fill one answer (rules/integrations.md). It read
    # ~200 rows to hand back 20 - and `advanced` below counted the 20,
    # so the next batch re-walked almost exactly the same pages. Each
    # kind now reports how far it actually read, and the cursor takes
    # the furthest of the three.
    progress = {}
    kinds = _genre_kinds(tab)
    # **The index answers a continuation too** (8 September 2026, the
    # owner: "the first chunk of cards loads perfectly and fast, but when
    # I scroll down the new cards loading is super super super slow").
    # This used to read the index only for the first answer, so every
    # scroll-down went to the Cinemeta walk - and measured on his own
    # data the walk hands back *nothing* for its first twelve seconds
    # while the page pulls into an empty answer every 700ms. His index
    # holds far more than the 200 rows the first answer carries: Drama
    # 964, Comedy 637, Mystery 248, Thriller 225. All of it is on disk
    # and was being ignored.
    want = (GENRE_INDEX_LIMIT if skip <= 0
            else min(GENRE_INDEX_MAX, max(GENRE_INDEX_LIMIT, have + limit)))
    indexed = _genre_indexed(name, tab, want)
    if skip > 0 and len(indexed) > have:
        # The index still holds rows this page has not drawn. Hand them
        # over and ask Cinemeta nothing: the page drops what it already
        # shows by title (app.js moreOnScroll), so a superset is safe,
        # and the walk that is already running keeps warming the index
        # behind it.
        return indexed, skip, 0

    def _one(kind, start, count, reached):
        try:
            return discover.discover_video(kind, genre=name, limit=count,
                                           skip=start, reached=reached) or []
        except Exception:
            return []

    def _page(kind):
        if kind == "anime":
            # The anime kind is the catalogue filtered by genre, and its
            # walk already fetches LOCAL_GENRE_PAGES at once.
            return _one(kind, skip, limit, progress)
        # **Series and movies: VIDEO_GENRE_PAGES pages at once, not one.**
        # The owner, 21 September 2026, after the Anime tick was fixed:
        # "the series and movies ... pages are not!". Measured that day on
        # the frozen build, Romance: the series continuation added 50
        # rows every ~3s - one Cinemeta page per walk, the page polling
        # an unchanged answer every 700ms in between - 249 cards in 30s;
        # movies waited 14.5s on one page that missed Cinemeta's CDN.
        # Pages are asked together and kept in order up to the first
        # that answers nothing, so the cursor never skips a hole.
        starts = [skip + GENRE_PAGE * n for n in range(VIDEO_GENRE_PAGES)]
        with ThreadPoolExecutor(max_workers=len(starts),
                                thread_name_prefix="genre-page") as pages:
            answered = list(pages.map(lambda s: _one(kind, s, GENRE_PAGE, None),
                                      starts))
        rows = []
        for start, got in zip(starts, answered):
            if not got:
                break
            rows.extend(got)
            discover._note_reached(progress, start + len(got))
        return rows

    # **Three catalogs, not two.** The genre page grew Anime / Series /
    # Movies tabs on 3 September 2026, and the Anime tab came back empty
    # every time: Cinemeta's genre catalogs answer `series` and `movie`
    # and nothing else, so there was never an anime row to show. The
    # anime catalog is the same call with a different kind - the Anime
    # page has always used it - and asking all three costs the slowest
    # of them rather than their sum, which is why this pool exists.
    # **Answered as the kinds arrive.** Measured 7 September 2026 on
    # Mystery: series and movies answered at once and the route took
    # 18.7s, all of it the anime kind - Cinemeta files anime as series
    # filtered by genre, so that kind walks eight catalog pages for the
    # wanted genre (LOCAL_GENRE_PAGES) and each page took 4s to time out,
    # one 9.9s to error, then the same again over genre=Animation. His
    # log had the page at 12.6s and its continuations at 9.2s and 13.4s.
    # The kinds that are in after GENRE_FIRST_WAIT_S are answered; a
    # kind still running is left running, its future kept in
    # _GENRE_LATE, and `pending` tells the page to pull `/api/more`,
    # where _genre_late_rows hands the late rows over (server._more_browse).
    from concurrent.futures import wait
    pool = ThreadPoolExecutor(max_workers=max(1, len(kinds)),
                              thread_name_prefix="genre")
    futures = {kind: pool.submit(_page, kind) for kind in kinds}
    pool.shutdown(wait=False)
    # With the index answering, the page has rows to draw now and the
    # walk's rows arrive on its pull; nothing waits. **Any indexed row is
    # enough** (15 October 2026, the owner: "when I select some filter
    # like War in the anime page it takes ages"): his Western tick had 6
    # anime rows in the index and still paid the whole 2.0s for a walk
    # that found nothing to add. Only an empty index waits for it.
    wait(list(futures.values()),
         timeout=0.05 if indexed else GENRE_FIRST_WAIT_S)
    rows, advanced, late = list(indexed), 0, 0
    for kind, future in futures.items():
        if not future.done():
            with _GENRE_LOCK:
                _GENRE_LATE.setdefault(name, {})[kind] = (future, progress, skip)
            late += 1
            continue
        try:
            batch = future.result() or []
        except Exception:
            batch = []
        rows.extend(batch)
        advanced = max(advanced, len(batch))
    # `progress` is shared by the three workers and only ever grows, so
    # the read is safe without a lock (see _note_reached).
    advanced = max(advanced, int(progress.get("skip") or 0) - skip)
    return rows, skip + max(1, advanced), late


GENRE_FIRST_WAIT_S = 2.0
# Cinemeta genre-catalogue pages a series/movie continuation asks for at
# once - see _genre_video's `_page`. Four is 200 rows per walk, the cost
# of its slowest page rather than four walks in a row.
VIDEO_GENRE_PAGES = 4
# The most the first answer carries: a Manga page draws 117 rows in 49ms
# on his machine, so 200 is well inside the second and several screens
# deep; the walk's rows follow on the pull. (GENRE_INDEX_ENOUGH, the 12
# rows that once had to be indexed before the walk was not waited on,
# went 15 October 2026 - any indexed row is enough now.)
GENRE_INDEX_LIMIT = 200
# What a *continuation* may carry. The page drops what it already draws,
# so a batch is a superset of the rows beyond it and this only bounds
# how large that superset may get - a page scrolled 1,200 rows deep is
# past anything the index holds for a genre on his machine (Drama, the
# biggest, is 964).
GENRE_INDEX_MAX = 1200
# A reading genre's sweep is not restarted inside this after it ends: a
# browse the sites answered with nothing is asked again in a minute, not
# on every 700ms pull.
RESWEEP_GAP_S = 60.0
_GENRE_LATE = {}          # genre name -> {kind: Future still running}
_GENRE_LOCK = threading.Lock()


def _genre_late_rows(name):
    """(rows, still running, reached) from the kinds a genre answer left
    running, or None when nothing was left running for this genre.

    `reached` is how far the late walk read, so the caller's cursor moves
    past it: handed over at the old cursor, the page's walk saw its
    cursor stand still and stopped after that one chunk - the owner, 7
    September 2026: "it only loads one more chunk of cards then stops"."""
    with _GENRE_LOCK:
        kinds = _GENRE_LATE.get(name)
        if not kinds:
            return None
        rows, running, reached = [], 0, 0
        for kind, (future, progress, skip) in list(kinds.items()):
            if future.done():
                del kinds[kind]
                try:
                    batch = future.result() or []
                except Exception:
                    batch = []
                rows.extend(batch)
                reached = max(reached, skip + len(batch),
                              int(progress.get("skip") or 0))
            else:
                running += 1
        if not kinds:
            _GENRE_LATE.pop(name, None)
    return rows, running, reached


def _more_browse(route, have, skip):
    """The next batch of a genre or cast page - the owner, 2 September
    2026: "make the same genres/cast member pages load when I scroll
    down until there is no more to load at all". Before this the genre
    page answered no `browse` key at all, so the page never asked (100
    rows of Action, then nothing, measured)."""
    tab = "all"
    try:
        if route.startswith("cast:"):
            body, _sep, tab = route[len("cast:"):].rpartition(":")
            if tab not in dict((k, 1) for k, _l, _n in BROWSE_TABS):
                body, tab = route[len("cast:"):], "all"
            # The whole filmography is one cached list, so a tab is a
            # slice of the filtered list rather than a new request.
            from helpers import people
            everything = _tab_rows(people.page(body, 0, 10000), tab)
            rows = everything[skip:skip + MORE_LIMIT]
            skip = skip + len(rows)
        else:
            rest, _sep2, tab = route[len("genre:"):].rpartition(":")
            if tab not in dict((k, 1) for k, _l, _n in BROWSE_TABS):
                rest, tab = route[len("genre:"):], "all"
            body, _sep, flag = rest.rpartition(":")
            if flag == "1":
                # No cursor at the reading end: the sweep is re-run wider
                # and the page drops what it already shows by title,
                # exactly as _more does for the medium pages.
                #
                # **From the caches first** (5 September 2026, the
                # owner: "in the watch and read pages, when I apply a
                # filter like romance it takes ages to load the cards").
                # The first page already answers from disk
                # (reading_genre_cached, 0.01s for 35 Romance rows on his
                # machine); this continuation went straight to the live
                # sweep, measured at **18.5s** - 3.0s browsing his six
                # sites, 0.7s probing them, and 16.0s classifying 150
                # titles against MangaDex - and pullGenre asks for it
                # up to four times. The sweep is only worth paying when
                # the caches have nothing beyond what is on screen.
                from helpers import discover
                wanted = have + MORE_LIMIT
                rows = []
                try:
                    rows = list(discover.reading_genre_cached(
                        body, limit=wanted) or [])
                except Exception:
                    rows = []
                cached = list(rows)
                pending = 0
                # Against `have`, what the page draws - not `skip`, which
                # grows by every batch handed over, duplicates included:
                # measured 21 September 2026, the cursor reached 682
                # while the cache held 63 Romance rows and the page 44,
                # so this branch ran on every pull and the cache's rows
                # were never handed over again.
                if len(rows) <= max(0, have):
                    # No wait here either (8 September 2026): the rows
                    # whose verdicts are in, and a sweep started behind
                    # if none is running and the browse has gone stale.
                    browsed, unknown = discover.reading_genre_now(body, limit=wanted)
                    known = {str(r.get("title") or "").strip().lower() for r in rows}
                    rows = rows + [r for r in browsed
                                   if str(r.get("title") or "").strip().lower() not in known]
                    running = _reading_sweep_running(body)
                    if not running and (not browsed and not unknown):
                        # Nothing browsed inside SWEEP_ROWS_TTL_S: browse
                        # again behind the answer, once.
                        running = _start_reading_sweep(body)
                    pending = 1 if running else int(discover.sweep_pending() or 0)
                    if not running and unknown and not pending:
                        pending = unknown
                # **Nothing known beyond what the page draws: read deeper
                # into the sites' listings.** 21 September 2026: this
                # branch used to end the walk here - measured, a Romance
                # continuation answered 2,447 empty batches in 25s with
                # `pending` 0, while page 2 onwards of four of his six
                # sites held 28 more Romance titles already classified.
                # One step at a time, app-wide (_start_reading_deep), until
                # discover.READ_DEEP_MAX_PAGE; `pending` keeps the page
                # pulling while it runs and the rows it keeps arrive
                # through reading_genre_cached above.
                # Not gated on `pending`: a straggler left classifying by
                # the front sweep holds sweep_pending() at 1 indefinitely -
                # measured on the frozen build, "1 still classifying" and
                # 58 empty pulls in 40s with the deep browse never started.
                if (len(cached) <= have and not _reading_sweep_running(body)
                        and _start_reading_deep()):
                    pending = max(int(pending or 0), 1)
                skip = skip + len(rows)
            else:
                # A kind the first answer left running is handed over
                # before the catalog is asked for more; while one is
                # still running, no new batch is started - the anime
                # walk is at most one in flight.
                late = _genre_late_rows(body)
                if late is not None and (late[0] or late[1]):
                    rows, pending, reached = late
                    skip = max(skip, reached)
                    if not rows:
                        # **The walk has nothing yet, and the index
                        # might.** Measured on his data, 8 September
                        # 2026: every continuation took this branch and
                        # answered 0 rows in 0.00s while the anime kind
                        # walked its pages, so the page pulled into an
                        # empty answer every 700ms for as long as
                        # LOCAL_GENRE_TOTAL_S - which is exactly "the
                        # first chunk loads fast and then scrolling is
                        # super super slow". Whatever the index holds
                        # beyond what is drawn costs a file read.
                        rows = _genre_indexed(body, tab,
                                              min(GENRE_INDEX_MAX,
                                                  have + GENRE_PAGE))
                else:
                    rows, skip, pending = _genre_video(body, skip, GENRE_PAGE,
                                                       tab, have=have)
    except Exception as error:
        return {"rows": [], "skip": skip, "error": str(error)[:120]}
    rows = [r for r in (rows or []) if isinstance(r, dict) and r.get("title")]
    if not route.startswith("cast:"):
        rows = _tab_rows(rows, tab)
    saved = _saved_sides()
    return {"rows": [_grid_row(r, saved) for r in rows], "skip": skip,
            "pending": int(locals().get("pending") or 0)}


def _cast(name, tab="all"):
    """Everything one cast member was in - the cast chips as doors, the
    owner's ask of 2 September 2026 ("make the cast also clickable as
    the genres"). helpers.people asks TMDB and keeps the whole list for
    the session; this draws the first CAST_PAGE and `browse` lets the
    page scroll for the rest."""
    name = str(name or "").strip()
    if not name:
        return {"kind": "grid", "rows": [], "title": "", "note": "",
                "back": True}
    try:
        from helpers import people
        rows, note = people.filmography(name)
    except Exception as error:
        rows, note = [], str(error)[:120]
    # **The actor's own picture, at the head of their page** - his ask,
    # 12 September 2026: "in the cast page, I want you to add the actor
    # image on top mid". Through the app's own proxy like every other
    # remote picture, and "" where TMDB has none, which app.js reads as
    # "draw the plain heading" rather than a grey hole. Free on this
    # line in every case but a filmography cached to disk by an older
    # build - see people.portrait for what that one pays.
    try:
        face = people.portrait(name)
        face = backend.remote_url(face) if face else ""
    except Exception:
        face = ""
    rows = [r for r in rows if isinstance(r, dict) and r.get("title")]
    # **Anime / Series / Movies, as on the genre page.** The owner, 3
    # September 2026: "in the genre and the cast pages add tabs Anime
    # Series Movies". A filmography is one list from TMDB with the kind
    # already on every row (helpers.people._row), so this is a filter
    # rather than a second request - which is why it is applied before
    # the page is cut to CAST_PAGE and why `skip` counts the *filtered*
    # rows the page is showing.
    tabs, tab = _browse_tabs(tab)
    rows = _tab_rows(rows, tab)
    first = rows[:CAST_PAGE]
    saved = _saved_sides()
    return {"kind": "grid", "hero": None, "title": name, "face": face,
            "browse": f"cast:{name}:{tab}", "skip": len(first),
            "browsetabs": tabs, "browsetab": tab,
            # **A way out.** The owner, 3 September 2026: "in the same
            # genere/ cast pages there is no back button, add it". These
            # two routes are drawn inside web_reader's shell, which
            # covers the whole window - the app's own bar is behind it
            # and Escape was the only exit. `back` is what makes app.js
            # draw the door (see backRow).
            "back": True,
            "note": (f"{len(rows)} titles" if rows
                     else (note or "nothing under this name")),
            "rows": [_grid_row(r, saved) for r in first]}


def _genre(name, reading, tab="all"):
    """Everything filed under one genre - the genre browse, as a grid.

    Same sources details.GenreBrowsePage asks: reading genres come from
    the owner's *own* sites (discover.reading_genre_sites, the browse the
    Manga/Manhwa/Manhua sections use) rather than MangaDex's tag browse,
    whose cards carry no site url and can only ever open the "where
    should this be read from" flow. Video genres come from Cinemeta's
    genre catalogs, series and movies both.
    """
    name = str(name or "").strip()
    if not name:
        return {"kind": "grid", "rows": [], "title": "", "note": "",
                "back": True}
    rows, skip, pending = [], 0, 0
    try:
        from helpers import discover
        if reading:
            try:
                rows = list(discover.reading_genre_cached(name, limit=120) or [])
            except Exception:
                rows = []
            # **The sweep runs behind the answer** (8 September 2026,
            # see discover.reading_genre_now): what the disk has is
            # drawn now, the six-site browse and the classification go
            # to a thread, and the page's pulls collect the rows as
            # their verdicts land. `pending` is what makes the page
            # keep pulling; 1 stands for "the sweep has not said yet".
            now_rows, unknown = discover.reading_genre_now(name)
            for row in now_rows:
                if not any((r.get("title") or "").lower() == (row.get("title") or "").lower()
                           for r in rows):
                    rows.append(row)
            if len(rows) < GENRE_PAGE or unknown:
                _start_reading_sweep(name)
                pending = 1
                # And the deeper listing pages at once, rather than after
                # the page's pulls have run the cache dry: measured on
                # the frozen build, the first deep rows landed 11.6s
                # after a cold tick that way. One step, app-wide.
                if _start_reading_deep():
                    pending = 1
        else:
            rows, skip, pending = _genre_video(name, 0, GENRE_PAGE, tab)
    except Exception as error:
        return {"kind": "grid", "rows": [], "title": name,
                "back": True, "note": str(error)[:120]}
    rows = [r for r in rows if isinstance(r, dict) and r.get("title")]
    # A reading genre has one kind and no tabs to offer; a video genre
    # is two Cinemeta catalogs and anime mixed together, which is what
    # the tabs are for.
    tabs, tab = _browse_tabs(tab)
    if not reading:
        rows = _tab_rows(rows, tab)
    saved = _saved_sides()
    # `browse` is what makes the page ask for more on scroll (app.js
    # moreOnScroll), and `skip` is the source's cursor after this first
    # page - not the row count, which for a video genre is two catalogs'
    # worth. _more_browse continues from it.
    return {"kind": "grid", "hero": None, "title": name,
            "browse": f"genre:{name}:{'1' if reading else '0'}:{tab}",
            "skip": skip if not reading else len(rows),
            "browsetabs": [] if reading else tabs, "browsetab": tab,
            "back": True,                      # see _cast
            "note": f"{len(rows)} titles" if rows else "nothing under this one",
            "pending": pending,
            "rows": [_grid_row(r, saved) for r in rows]}


def _warm_covers(body):
    """Fetch this answer's pictures behind it - see backend.warm.

    Every shape this module answers with is walked, because they all
    carry `/img/<token>` covers: a grid's `rows`, a sections page's
    `sections[].rows`, and the list pages' own `rows`. The tokens are
    handed over in the order they will be drawn in, so the head of the
    page is warmed first.
    """
    if not isinstance(body, dict):
        return body
    tokens = []

    def take(rows):
        for row in rows or ():
            if not isinstance(row, dict):
                continue
            cover = str(row.get("cover") or "")
            if cover.startswith("/img/"):
                tokens.append(cover[5:])

    take(body.get("rows"))
    for section in body.get("sections") or ():
        if isinstance(section, dict):
            take(section.get("rows"))
    for block in body.get("blocks") or ():
        if isinstance(block, dict):
            take(block.get("rows"))
    if tokens:
        backend.warm(tokens)
    return body


def answer(route, query=None):
    query = query or {}
    one = lambda k, d="": (query.get(k) or [d])[0]      # noqa: E731

    if route in SECTIONS:
        return _medium(route)
    if route == "collections":
        return _collections_page()
    # `related`, never `more`: `/api/more` is every catalogue page's next
    # batch (the route below), and the sheet's route first took that name -
    # answered ahead of it, so from 9 December 2026's sheet build every
    # watch and read page stopped loading cards past its first screen (his
    # report: "why are all watch and read pages not loading any more cards").
    if route == "related":
        return _more_like(one("title"), one("type"), one("imdb"), one("url"),
                          one("id"))
    if route == "collection":
        return _collection_page(one("id"))
    if route == "listed":
        # A Save button asking what it should say, after anything changed.
        return {"on": _listed({"title": one("title"), "type": one("type"),
                               "imdb_id": one("imdb"), "collection": one("coll")})}
    if route == "collection_mark":
        return _collection_mark(one("imdb"), one("title"), one("on", "1") == "1")
    if route == "genre":
        return _genre(one("name"), one("reading") == "1", one("tab", "all"))
    if route == "cast":
        return _cast(one("name"), one("tab", "all"))
    if route == "novelgenre":
        return _novel_genre(one("site"), one("url"), one("name"))
    if route == "saved":
        return _saved(one("tab", "watch"), one("sub"))
    if route == "saved_status":
        return _saved_status_set(one("tab", "watch"),
                                 [i for i in one("ids").split("|") if i],
                                 one("status"), one("sub"))
    if route == "home_statuses":
        return _home_statuses_set(one("sub"),
                                  [s for s in one("statuses").split("|") if s])
    if route == "saved_move":
        return _saved_move(one("tab", "watch"), one("sub"), one("moved"),
                           one("target"))
    if route == "history":
        return _history_page(one("tab", "watch"))
    if route == "schedule":
        return _schedule(one("tab", "watch"))
    if route in SHELVES:
        return _shelf(route)
    if route == "launchers":
        return _launchers()
    if route == "downloads":
        return _downloads()
    if route == "more":
        def _int(name):
            try:
                return int(one(name, "0") or 0)
            except ValueError:
                return 0
        return _more(one("medium"), _int("have"), _int("skip"))
    if route == "browse":
        return _browse(one("medium"))
    if route == "progress":
        return _progress_now()
    if route == "people":
        return _people(one("q"))
    if route == "cover":
        return _card_cover(one("title"), one("url"), one("thin") == "1",
                           one("imdb"), one("type"))
    if route == "home":
        return _home()
    if route == "discover":
        return _discover()
    if route == "featured":
        return backend.featured_art(one("title"), one("imdb"),
                                    one("type"))
    if route == "search":
        return _search(one("q"), more=one("more") == "1")
    if route == "settings":
        return backend.settings()
    if route == "hero":
        return backend.hero_meta(one("id"))
    if route == "herologo":
        return backend.hero_logo(one("id"))
    if route == "chapters":
        return backend.chapters(one("id"), live=one("live") == "1")
    if route == "pages":
        try:
            index = int(one("i", "0"))
        except ValueError:
            index = 0
        return backend.pages(one("id"), index)
    if route == "read_state":
        return backend.read_state(one("id"))
    if route == "mark":
        return backend.mark_read(one("id"), one("key"),
                                 one("read", "1") == "1")
    if route == "opened":
        return backend.chapter_opened(one("id"))
    if route == "highlights":
        return backend.novel_highlights(one("id"), one("key"))
    if route == "highlight":
        return backend.set_novel_highlight(one("id"), one("key"),
                                           one("spans"), one("on", "1") == "1")
    if route == "place":
        return backend.reading_place(one("id"))
    if route == "place_set":
        return backend.save_reading_place(
            one("id"), one("key"), one("page", "0"), one("frac", "0"),
            one("done", "0") == "1")
    return {"kind": "rows", "sections": [], "note": "not built yet"}



# **Card art, decoded at the size it is drawn.** The owner: "reading card
# covers still blurry". They are not upscaled - measured, his are 844x1200
# and 764x1200 - they are downscaled by four, in the browser, on every
# paint. Qt never does that: images.thumbnail_or_avatar decodes at the
# target size and hands Qt a pixmap that needs no scaling.
#
# So the server scales instead, once, and caches the result. Through
# QImage because it is already in the process and reads every format the
# covers come in; a build without Qt (run.py serves these same routes)
# simply gets the original, which is what happened before this existed.
_SCALED = {}
_SCALED_CAP = 400


def _image_width(blob) -> int:
    """The pixel width of an encoded picture from its header alone -
    QImageReader reads the size without decoding the pixels - or 0."""
    try:
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
        from PyQt6.QtGui import QImageReader
        store = QByteArray(bytes(blob))
        buffer = QBuffer(store)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        size = QImageReader(buffer).size()
        buffer.close()
        return max(0, int(size.width())) if size.isValid() else 0
    except Exception:
        return 0


def _wanted_width(query):
    """The `w=` a card or a page asks for, in device pixels, or 0.

    **4000, not 2000.** The cap was written for cards, which ask for
    200; a reader page is drawn 1100-1900 logical pixels wide and asks
    in *device* pixels, so on a 1.25 display it asks for up to 2400 and
    the old ceiling silently halved it.
    """
    try:
        return max(0, min(4000, int((query.get("w") or ["0"])[0])))
    except (TypeError, ValueError):
        return 0


def _remember_scaled(key, value):
    """**Evict the oldest, never refuse the newest.** This used to stop
    scaling altogether once the dict held 400 entries, and a session
    crosses 400 easily - measured 3 September 2026: one Discover answer
    emits 270 distinct cover URLs, Home 32, a catalogue page 60 - after
    which every later picture went out at its original size (780x439
    originals average 382KB against 85KB scaled) and the browser
    downscaled it on every paint: the blurry-cover bug this cache exists
    to fix, back for the rest of the session. The dict is insertion
    ordered, so the oldest entry is the first key."""
    while len(_SCALED) >= _SCALED_CAP:
        try:
            del _SCALED[next(iter(_SCALED))]
        except (StopIteration, KeyError, RuntimeError):
            break
    _SCALED[key] = value


def _enlarged(blob, width):
    """`blob` enlarged to `width` pixels with PIL, or None.

    Separate from _scaled's Qt path because enlarging and reducing want
    different resamplers - see the table at the call site for the four
    that were measured. Returns None on anything unexpected, which puts
    the caller back on Qt.
    """
    try:
        from PIL import Image, ImageFilter
        image = Image.open(io.BytesIO(blob))
        image.load()
        if image.width <= 0:
            return None
        height = max(1, round(image.height * width / image.width))
        big = image.resize((width, height), Image.LANCZOS)
        big = big.filter(ImageFilter.UnsharpMask(radius=1.0, percent=60,
                                                 threshold=3))
        store = io.BytesIO()
        if big.mode in ("RGBA", "LA", "P"):
            # Same rule as the Qt path below: JPEG has no alpha and
            # writes transparent pixels black.
            big.save(store, "PNG", compress_level=1)
            return store.getvalue(), "image/png"
        if big.mode != "RGB":
            big = big.convert("RGB")
        big.save(store, "JPEG", quality=95)
        return store.getvalue(), "image/jpeg"
    except Exception:
        return None


# The largest edge a browser will hold as a single texture. 16384 on
# every desktop GPU Chromium runs on; past it the image is downsampled to
# fit, silently, however it was produced. See _scaled for the measurement
# that made this matter - a 800x17103 strip enlarged to 1000x21379.
MAX_IMAGE_EDGE = 16384
# How tall, relative to its width, a page has to be to be a long strip
# rather than a printed page. Same threshold and same reasoning as
# windows/reader.STRIP_ASPECT_MIN - a paged scan is 1.4-1.5, a strip is
# 15-20.
STRIP_ASPECT_MIN = 3.0


def _scaled(blob, kind, width, exact=False):
    """`blob` resampled to `width` device pixels, or as it came.

    `exact` is the reader's mode and it is the whole of the owner's "the
    manga still has no size and quality as before in Qt", 4 September
    2026.

    **What Qt did, and what a browser does instead.** windows/reader.py
    decodes a page once at the size it will occupy - `scaledToWidth(...,
    SmoothTransformation)` - tags the pixmap with the screen's device
    ratio and blits it 1:1. The browser was handed the scan at its own
    resolution with a CSS width beside it, so *the compositor* resampled
    it on every paint, with the cheap filter it uses for that. Same
    source, same drawn size, different resampler - and on a manga page,
    which is line art on white, that filter is exactly what softens the
    inking.
    
    So the reader now asks for the page at its drawn width in device
    pixels and this does the resample, with Qt, once, and caches it -
    which is Qt's pipeline exactly. Two rules differ from the card path
    because of it:

      * **it may scale up.** A card never wants that (a 250px cover
        blown up to 200 is nonsense), but a manga page drawn at 1100
        logical px on a 1.25 display is 1375 device pixels and Qt made
        those pixels itself. Cards keep the old "already about right,
        leave it" shortcut; the reader does not.
      * **quality 95, not 92.** A page is the thing being read rather
        than a thumbnail beside a title, and the difference is a few
        percent of bytes on an image that is already megabytes.
    """
    if not blob or width <= 0:
        return blob, kind
    key = (hash(blob), width, bool(exact))
    hit = _SCALED.get(key)
    if hit is not None:
        return hit
    try:
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
        from PyQt6.QtGui import QImage
        image = QImage()
        if not image.loadFromData(blob):
            return blob, kind
        if image.width() == int(width):
            _remember_scaled(key, (blob, kind))
            return blob, kind
        if not exact and image.width() <= width * 1.15:
            # Already about the right size - scaling it would only cost
            # a decode and lose a little.
            _remember_scaled(key, (blob, kind))
            return blob, kind
        # **Never hand the browser a picture it cannot hold.** The
        # owner, 5 September 2026: "the eternal supreme ch 550 is the one
        # that has the quality issue!". Measured on that chapter, every
        # page, against a 1.25 display:
        #
        #     source        asked  served         over 16384?
        #     800 x 17103    1000  1000 x 21379   source and served
        #     800 x 13465    1000  1000 x 16831   served
        #     800 x 15275    1000  1000 x 19094   served
        #     800 x 16000    1000  1000 x 20000   served
        #
        # A long strip is 13,000-17,000px tall to begin with, the reader
        # lays it out at its own width in *CSS* px, and askForExact then
        # multiplies by the device ratio - so an 800px scan was enlarged
        # to 1000 and every page came out past the 16,384-pixel edge a
        # browser can texture. Chromium answers that by downsampling the
        # whole image to fit, which is the softness he is looking at, and
        # it lands on the strips only: a manga page is 1920px tall and
        # never comes near it.
        #
        # So the width is clamped to whatever keeps the height inside the
        # limit. It is a ceiling, not a target - a page that already fits
        # is untouched - and it is applied before the enlarge/reduce
        # decision below so neither branch can produce an image the
        # renderer will then quietly ruin.
        if image.height() > 0:
            fits = int(image.width() * MAX_IMAGE_EDGE / image.height())
            width = max(1, min(int(width), max(1, fits)))
            if image.width() == int(width):
                _remember_scaled(key, (blob, kind))
                return blob, kind
        # **A long strip is never enlarged.** 800px is the format these
        # sites publish, not a scan that came out small: measured the
        # same day, his manhwa and manhua sources are 800px on every page
        # of every chapter, and lavascans' own unsuffixed variant is
        # *smaller* at 690px. `_enlarged` exists for a manga chapter
        # scanned narrow (One Piece ch906, 890-921px against a 1100
        # target) - inventing pixels for a strip buys nothing and was
        # what pushed these pages over the edge above.
        if exact and image.height() >= image.width() * STRIP_ASPECT_MIN                 and width > image.width():
            _remember_scaled(key, (blob, kind))
            return blob, kind
        if exact and width > image.width():
            # **An enlargement is a different job from a reduction, and
            # Qt is not the tool for it.** The owner, 4 September 2026:
            # "make the small pages bigger, keep them sharp".
            #
            # Whole chapters are scanned small - One Piece ch906 is 890
            # to 921 px across all sixteen pages, against a medium
            # target of 1100 - so drawing them at their own resolution
            # is the "small" he is complaining about, and enlarging them
            # is the only way to make them the size of every other
            # chapter. What is left is *who* enlarges, and the four
            # candidates were measured on that page, taken to the 1375
            # device pixels it occupies (mean absolute gradient - edge
            # contrast, which on line art is exactly the "sharp"):
            #
            #   the browser's own stretch (bilinear)   10.18
            #   Qt scaledToWidth, SmoothTransformation 10.33   50ms
            #   PIL LANCZOS                            12.04   31ms
            #   PIL LANCZOS + UnsharpMask(1.0, 60, 3)  13.53   86ms
            #
            # So the enlargement Qt was doing was worth almost nothing
            # over letting the compositor do it, and this is 31% more
            # edge contrast than either. PNG was measured too and buys
            # nothing (13.41) for 2.6x the bytes and 40% more time - the
            # loss is in the resampler, not the encoder. 80% unsharp
            # scored 13.77 and was left alone: past this the inking
            # starts to carry a halo.
            out = _enlarged(blob, int(width))
            if out is not None:
                _remember_scaled(key, out)
                return out
        from PyQt6.QtCore import Qt as _Qt
        small = image.scaledToWidth(
            int(width), _Qt.TransformationMode.SmoothTransformation)
        store = QByteArray()
        buffer = QBuffer(store)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        # **PNG when the picture has transparency, JPEG when it does
        # not.** JPEG has no alpha, so Qt writes the transparent pixels
        # as black - which is the owner's "remove the black icon BG from
        # the websites logos", 2 September 2026. It was never a
        # background: every one of his website icons is a 512x512 RGBA
        # PNG, a card asks for 200 device pixels, 512 > 200 x 1.15 so
        # every one of them was scaled - and re-encoded to JPEG on the
        # way out. The four that looked right (the apps' `art`) are
        # RGB with nothing to lose.
        #
        # Covers stay JPEG: they are photographs, they have no alpha,
        # and a 200px PNG of one is several times the bytes.
        if image.hasAlphaChannel():
            saved = small.save(buffer, "PNG")
            out_kind = "image/png"
        else:
            saved = small.save(buffer, "JPG", 95 if exact else 92)
            out_kind = "image/jpeg"
        if not saved:
            return blob, kind
        buffer.close()
        out = (bytes(store), out_kind)
    except Exception:
        return blob, kind
    _remember_scaled(key, out)
    return out


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return                    # the console is not a request log

    def _send(self, body, kind, cache=False):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        # Pictures never change under a given URL and are worth keeping.
        # Everything else must not be cached: the app writes these JSON
        # files while the page is open, and a cached answer is a page
        # showing what was true when it last looked. Measured - a fixed
        # discover route kept reporting the old count from cache while
        # the server returned the new one to curl.
        self.send_header("Cache-Control",
                         "max-age=86400" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, raw = self.path.partition("?")
        query = urllib.parse.parse_qs(raw)

        if path.startswith("/api/"):
            # A route that raises used to print to a stderr the frozen
            # exe does not have and hand the page a dropped fetch - an
            # empty surface with nothing in atomic.log (review, 3
            # September 2026). Logged, and answered with an error the
            # page can show.
            began = time.monotonic()
            try:
                # Warmed here rather than inside each route: every
                # answer goes through this one place, and the warming
                # must happen *after* the body is built (the tokens are
                # registered by backend.cover_url as the rows are made)
                # and *before* it is sent, so the fetches are already
                # under way when the browser starts asking.
                body = json.dumps(_warm_covers(_drop_restricted(answer(path[5:], query))),
                                  ensure_ascii=False)
                # **A slow answer says so in his log.** The page reports
                # when it drew (app.js sayRender) and nothing reported
                # the wait before it, so an empty page waiting on a
                # route could not be told from a page that never loaded
                # (5 September 2026, a log from another device with
                # empty pages and no line to explain them). One second
                # is rule 7's bound; the reading sweeps are the routes
                # expected here, with their time.
                took = time.monotonic() - began
                if took >= 1.0:
                    _say(f"web route slow: {path}?{raw[:60]} ms={int(took * 1000)}")
            except Exception as error:
                try:
                    from helpers import logs
                    logs.exception(f"web route {path} failed")
                except Exception:
                    pass
                body = json.dumps({"kind": "rows", "sections": [],
                                   "rows": [], "note": "",
                                   "error": str(error)[:160]},
                                  ensure_ascii=False)
            self._send(body.encode("utf-8"),
                       "application/json; charset=utf-8")
            return

        if path.startswith("/cover/"):
            target = COVERS / pathlib.Path(path[7:]).name
            try:
                blob = target.read_bytes()
            except OSError:
                self.send_error(404)
                return
            kind = "image/webp"
            for mime, magic in MAGIC.items():
                if blob.startswith(magic):
                    kind = mime
                    break
            blob, kind = _scaled(blob, kind, _wanted_width(query))
            self._send(blob, kind, cache=True)
            return

        if path.startswith("/img/"):
            blob, kind = backend.fetch_image(path[5:])
            if blob is None:
                self.send_error(404)
                return
            # `exact=1` is the reader asking for the page at the size it
            # will actually be drawn - see _scaled.
            exact = (query.get("exact") or [""])[0] == "1"
            wanted = _wanted_width(query)
            # **A cached page smaller than the reader asks for is
            # re-fetched once before it is enlarged.** The launch-time
            # shrink pass (helpers/images.shrink_existing) re-encoded
            # chapter pages in this cache to 1200px tall until 5
            # September 2026, so the file on disk can be a third of what
            # the host serves; enlarging it would draw the damage. The
            # host is asked again, once per token, and only when the
            # reader wants more pixels than the file has - a scan that is
            # genuinely small pays one fetch a session, and a shrunk one
            # is replaced on disk by the original it should have kept.
            if exact and wanted > 0:
                have = _image_width(blob)
                if 0 < have < wanted:
                    fresh, fresh_kind = backend.fetch_image(path[5:], refresh=True)
                    if fresh and _image_width(fresh) > have:
                        _say(f"page cache: {path[5:]} was {have}px wide, "
                             f"the host serves {_image_width(fresh)}px; "
                             f"replaced")
                        blob, kind = fresh, fresh_kind
            blob, kind = _scaled(blob, kind, wanted, exact=exact)
            self._send(blob, kind, cache=True)
            return

        if path.startswith("/static/"):
            target = STATIC / pathlib.Path(path[8:]).name
            if not target.exists():
                self.send_error(404)
                return
            kind = ("text/css" if target.suffix == ".css"
                    else "application/javascript" if target.suffix == ".js"
                    else "text/plain")
            self._send(target.read_bytes(), kind + "; charset=utf-8")
            return

        self._send((STATIC / "index.html").read_bytes(),
                   "text/html; charset=utf-8")


def start(port=0):
    """Serve on a free port; returns the URL and the server."""
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=_schedule_watch, name="schedule-watch", daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/", server
