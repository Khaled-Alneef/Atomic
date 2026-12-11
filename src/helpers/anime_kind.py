"""Is this title anime? One answer for every page.

The owner, 11 December 2026: *"be more accurate of distinguishing between
anime and series, like why is Castelvania a series and not an anime? make
sure to apply to all pages, home discovery saved search and all!"*

Until then each surface had its own rule, and none of them was right:

- the Anime page and Discover's anime row are Cinemeta's `genre=Anime`
  catalogue, which on his index held The Simpsons, Family Guy, Rick and
  Morty, South Park and Arcane beside Castlevania (39 animated rows whose
  meta names no Japan) and 175 rows with no Animation genre at all;
- the Series page is Cinemeta's series catalogue, which holds Frieren and
  One Piece as well;
- stremio.looks_anime (search, details, player) wanted Animation *and*
  Japan, so Castlevania was Series and so were Link Click (China) and
  Lookism (Korea), which AniList itself files as anime;
- a saved entry kept whatever row it was saved from.

**The rule, measured on 11 December 2026 against TMDB's keywords for twenty
titles:** a title is anime when it is animated *and* one of

1. Japan is among its countries (Cinemeta's meta);
2. AniList lists its exact title (helpers/anime_genre_seed, AniList's top
   4,238 - Link Click, Lookism, Lord of Mysteries, Scissor Seven);
3. TMDB tags it with one of ANIME_KEYWORDS - "anime inspired" is on
   Castlevania and Avatar: The Last Airbender, "donghua" on Swallowed Star
   and Perfect World, "aeni" on Lookism - none of which is on The Simpsons,
   Rick and Morty, Family Guy, Arcane, Invincible, BoJack, South Park, Blue
   Eye Samurai, Masha and the Bear, Pingu or Larva Island.

Not animated (its genres say so) is never anime. Everything else is unknown
until learned: `learn` asks Cinemeta's meta and TMDB on the lookup pool and
keeps the verdict in FILE, so a page draws with what is known and the next
draw has the rest. The shipped seed (helpers/anime_kind_seed, regenerate
with the test skill's make_anime_kind_seed.py) is every animated row of the
catalogues answered once, so a fresh install starts right.

Readers: `verdict(row)` (True / False / None), `is_anime(row)`, and
`fit(rows, kind)` for a list drawn under "anime" or "series".
"""

import threading
import time

from . import logs, storage

FILE = "anime_kind.json"
ANIME_KEYWORDS = frozenset({
    "anime", "anime inspired", "donghua", "aeni", "based on manga",
    "based on manhua", "based on manhwa", "based on light novel",
    "based on web novel", "based on webcomic or webtoon"})
# How many unknown titles one draw may queue to learn; the rest wait for the
# next draw. Each costs a Cinemeta meta and two TMDB requests (0.2-0.6s).
LEARN_PER_CALL = 24
WRITE_GAP_S = 10.0

_lock = threading.Lock()
_learned = None          # imdb -> bool (the file over the seed)
_by_title = None         # norm title -> bool, for rows with no IMDb id
_asked = set()           # imdb ids queued this session
_dirty = False
_last_write = 0.0


def _norm(title) -> str:
    from . import anime_genres
    return anime_genres.norm(title)


def _load():
    global _learned, _by_title
    if _learned is not None:
        return _learned
    table, titles = {}, {}
    try:
        from . import anime_kind_seed
        for imdb, (flag, title) in anime_kind_seed.ROWS.items():
            table[imdb] = bool(flag)
            if title:
                titles.setdefault(_norm(title), bool(flag))
    except Exception:
        logs.exception("anime kind: the seed could not be read")
    try:
        stored = storage.load(FILE, {}) or {}
        for imdb, record in (stored.items() if isinstance(stored, dict) else ()):
            if isinstance(record, dict) and "anime" in record:
                table[imdb] = bool(record["anime"])
                if record.get("title"):
                    titles[_norm(record["title"])] = bool(record["anime"])
    except Exception:
        pass
    _learned, _by_title = table, titles
    return table


def _genres_of(data):
    genres = data.get("genres")
    if genres is None:
        genres = data.get("genre")
    if not genres:
        return None
    return {str(g).strip().lower() for g in genres}


def _animated(genres):
    """True / False from a genre list, None when there is none."""
    if genres is None:
        return None
    return bool(genres & {"animation", "anime"})


def anilist_lists(title) -> bool:
    """Whether AniList's table (the shipped seed) holds this exact title."""
    try:
        from . import anime_genres
        key = anime_genres.norm(title)
        return bool(key) and key in anime_genres._load()
    except Exception:
        return False


def _imdb_of(data) -> str:
    for field in ("imdb_id", "imdb", "id"):
        value = str(data.get(field) or "")
        if value.startswith("tt"):
            return value
    return ""


def verdict(data, meta=None, read_meta=True):
    """True (anime), False (not anime) or None (not known yet) for a row, an
    entry or a Cinemeta meta. Never asks the network, never raises.

    `meta` is the title's Cinemeta meta when the caller has it; otherwise the
    one on disk is read when the row's own fields cannot settle it and
    `read_meta` allows (a page of hundreds of catalogue rows passes False)."""
    try:
        data = data if isinstance(data, dict) else {}
        imdb = _imdb_of(data)
        with _lock:
            table = _load()
            if imdb and imdb in table:
                return table[imdb]
        title = str(data.get("title") or data.get("name") or "")
        animated = _animated(_genres_of(data))
        country = str(data.get("country") or "")
        if (animated is None or not country) and imdb and (meta is not None or read_meta):
            if meta is None:
                from . import stremio
                meta = stremio.cached_meta(imdb, "series") or \
                    stremio.cached_meta(imdb, "movie")
            if isinstance(meta, dict):
                if animated is None:
                    animated = _animated(_genres_of(meta))
                country = country or str(meta.get("country") or "")
                title = title or str(meta.get("name") or "")
        if animated is False:
            return False
        if animated and "japan" in country.lower():
            return True
        if animated and anilist_lists(title):
            return True
        if not imdb and title:
            with _lock:
                known = _by_title.get(_norm(title)) if _by_title else None
            if known is not None and animated is not False:
                return known
        if animated and country:
            # Animated, not Japanese, not AniList's: TMDB's keywords decide,
            # and until they have, this is not known.
            return None
        return None
    except Exception:
        return None


def is_anime(data, meta=None, default=False, read_meta=True) -> bool:
    found = verdict(data, meta, read_meta)
    return default if found is None else found


def fit(rows, kind, learn_unknown=True, read_meta=False):
    """`rows` as a list drawn under `kind` may hold them: "anime" drops what
    is known not to be anime, "series" drops what is known to be anime. An
    unknown row stays where its catalogue put it and is queued to learn.
    Anything else is returned as it is. Each kept row's `type` is the one
    the page draws it as."""
    if kind not in ("anime", "series"):
        return rows
    kept, unknown = [], []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        found = verdict(row, read_meta=read_meta)
        if found is None:
            unknown.append(row)
        if kind == "anime" and found is False:
            continue
        if kind == "series" and found is True:
            continue
        kept.append(row)
    if learn_unknown and unknown:
        learn([r for r in unknown if _animated(_genres_of(r)) is not False])
    return kept


def kind_of(entry, read_meta=True) -> str:
    """The type a saved or History row should carry: "Anime" or "Series" for
    a show whose verdict is known, its own type otherwise (a film stays a
    film). Never raises."""
    current = str((entry or {}).get("type") or "")
    if current not in ("Anime", "Series"):
        return current
    found = verdict(entry, read_meta=read_meta)
    if found is None:
        return current
    return "Anime" if found else "Series"


# ---- learning ------------------------------------------------------------

def learn(rows):
    """Queue up to LEARN_PER_CALL unknown rows on the lookup pool, each once
    a session. Never raises."""
    try:
        from . import lookup_pool
        queued = 0
        for row in rows or []:
            imdb = _imdb_of(row if isinstance(row, dict) else {})
            if not imdb:
                continue
            with _lock:
                if imdb in _asked or imdb in _load():
                    continue
                _asked.add(imdb)
            lookup_pool.submit(_learn_one, imdb,
                               str(row.get("title") or row.get("name") or ""))
            queued += 1
            if queued >= LEARN_PER_CALL:
                break
    except Exception:
        logs.exception("anime kind: could not queue a lookup")


def decide(imdb, title="", timeout=8):
    """(verdict, why) from the network: Cinemeta's meta, then TMDB. Verdict
    None when neither could be asked. Used by `learn` and by the seed
    builder, so both reach the same answer."""
    from . import artwork, stremio
    meta = stremio.fetch_meta_cached(imdb, "series", timeout) or \
        stremio.fetch_meta_cached(imdb, "movie", timeout) or {}
    title = title or str(meta.get("name") or "")
    animated = _animated(_genres_of(meta)) if meta else None
    country = str(meta.get("country") or "")
    if animated is False:
        return False, "not animated"
    if animated and "japan" in country.lower():
        return True, "animated, Japan"
    if animated and anilist_lists(title):
        return True, "animated, AniList lists it"
    found = artwork.tmdb_id(imdb, timeout)
    media, number = found if isinstance(found, tuple) else ("tv", found)
    if not media or not number:
        # tmdb_id answers (None, None) for a title TMDB does not hold.
        return (None, "no TMDB record") if animated is None else (False, "animated, no TMDB record")
    path = "keywords"
    body = artwork.get_json(f"{artwork.API}/{media}/{number}?append_to_response={path}",
                            timeout) or {}
    words = body.get("keywords") or {}
    words = words.get("results") or words.get("keywords") or []
    names = {str(w.get("name") or "").strip().lower() for w in words}
    tmdb_animated = 16 in {g.get("id") for g in body.get("genres") or []}
    if animated is None:
        animated = tmdb_animated
    if not animated:
        return False, "not animated (TMDB)"
    hit = sorted(names & ANIME_KEYWORDS)
    if hit:
        return True, f"TMDB keyword {hit[0]!r}"
    if str(body.get("original_language") or "") == "ja":
        return True, "TMDB original language ja"
    # **An animated spin-off of an anime is anime.** TMDB tags Castlevania
    # "anime inspired" and not Castlevania: Nocturne (measured 11 December
    # 2026), so the name before the subtitle is asked of what is known.
    for mark in (":", " - "):
        head = title.split(mark, 1)[0] if mark in title else ""
        if head and _norm(head) != _norm(title):
            # Only a head this module decided from the title's own record:
            # AniList's list holds "Star Wars" and "Transformers" for their
            # Japanese entries, which made The Clone Wars anime on the first
            # build of this rule.
            with _lock:
                _load()
                known = _by_title.get(_norm(head))
            if known:
                return True, f"animated, a spin-off of {head.strip()!r}"
    return False, "animated, no anime keyword on TMDB"


def _learn_one(imdb, title):
    global _dirty
    try:
        found, why = decide(imdb, title)
        if found is None:
            return
        with _lock:
            table = _load()
            changed = table.get(imdb) != found
            table[imdb] = found
            if title:
                _by_title[_norm(title)] = found
            _pending[imdb] = {"anime": found, "title": title, "why": why,
                              "at": time.time()}
            _dirty = True
        logs.info(f"anime kind: {title or imdb} -> "
                  f"{'anime' if found else 'not anime'} ({why})")
        _flush()
        if changed:
            from . import changes
            changes.bump()
    except Exception:
        logs.exception("anime kind: a lookup failed")


_pending = {}


def _flush(force=False):
    global _dirty, _last_write
    with _lock:
        if not _dirty or (not force and time.monotonic() - _last_write < WRITE_GAP_S):
            return
        batch = dict(_pending)
        _pending.clear()
        _dirty = False
        _last_write = time.monotonic()
    try:
        stored = storage.load(FILE, {}) or {}
        if not isinstance(stored, dict):
            stored = {}
        stored.update(batch)
        storage.save(FILE, stored)
    except Exception:
        logs.exception("anime kind: could not write what was learned")


def flush():
    _flush(force=True)


# ---- saved rows ----------------------------------------------------------

_RETYPE_GAP_S = 60.0
_last_retype = 0.0


def retype_saved():
    """Saved shows whose verdict is known carry it: a Series that is anime
    becomes Anime and an Anime that is not becomes Series - the owner's
    Haikyuu!!, saved from the search's Series row before the save learned to
    ask. Once a minute at most; every change is one storage.update_entry and
    a log line. Unknown titles are queued to learn. Never raises."""
    global _last_retype
    now = time.monotonic()
    if now - _last_retype < _RETYPE_GAP_S:
        return 0
    _last_retype = now
    changed = 0
    try:
        rows = storage.load("series.json", []) or []
        unknown = []
        for entry in rows:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            if entry.get("type") not in ("Anime", "Series"):
                continue
            want = kind_of(entry)
            if verdict(entry) is None:
                unknown.append(entry)
            if want != entry.get("type"):
                if storage.update_entry("series.json", entry["id"], {"type": want}):
                    changed += 1
                    logs.info(f"anime kind: saved {entry.get('title')!r} "
                              f"{entry.get('type')} -> {want}")
        if unknown:
            learn(unknown)
        if changed:
            from . import changes
            changes.bump()
    except Exception:
        logs.exception("anime kind: the saved retype failed")
    return changed
