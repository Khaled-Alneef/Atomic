"""A cast member's filmography, from TMDB - the cast chips as doors.

The owner, 2 September 2026: "make the cast also clickable as the
genres". Cinemeta's meta carries the cast as bare names and nothing
else, so the page behind a name has to come from somewhere that files
titles *by person*. TMDB does, keylessly for us because artwork already
ships a read token: `search/person` names the actor, `person/<id>/
combined_credits` lists everything they were cast in. Measured 2
September 2026 on Alan Ritchson: 0.35s + 0.20s for 62 cast credits
(and 25 crew ones, which are not asked for - a producer credit is not
"as the genres").

Everything is answered from one in-memory list per name, so the first
page and every scroll batch after it are slices of the same answer -
the source has no paging of its own and needs none, a filmography being
a few hundred rows at most (Tom Cruise is the widest name tried).

Fails soft to [] with a `note`: no token, a refused host, an unknown
name, all read as an empty page saying why, never an exception into the
server.
"""
import threading
import time
import urllib.parse

from . import artwork, content_words, logs, storage, title_match

# Poster width for a grid tile. artwork.POSTER_SIZE_PATH is w500 for the
# tracker's own cards; w342 is the next size down and still twice what a
# 160px tile draws, and a filmography is a few hundred posters at once.
POSTER_SIZE = "w342"
TIMEOUT = 8

# TMDB genre ids that mark an appearance rather than a role: talk show
# (10767), news (10763), reality (10764). Alan Ritchson's credits carry
# six of these - The Tonight Show, Colbert, Seth Meyers, Kelly Clarkson -
# and every one of them is also "Self" or "Self - Guest" as the
# character, which is the second test below. Animation is 16, used with
# a Japanese origin to file a row as Anime.
_APPEARANCE_GENRES = {10767, 10763, 10764}
_ANIMATION = 16


def _anime_elsewhere(title, media) -> bool:
    """An animated show filed as anime by AniList or by the shipped and
    learned verdicts (helpers/anime_kind) though it is not Japanese -
    Castlevania, Link Click, Lookism. A credit carries no IMDb id, so this
    is by title. Films stay films: the Anime page is series-shaped."""
    if media != "tv":
        return False
    try:
        from . import anime_kind
        return anime_kind.verdict({"title": title, "genres": ["Animation"]},
                                  read_meta=False) is True
    except Exception:
        return False

# Below this the best search hit is somebody else with a similar name.
# The same 0.8 bar the details page's own id lookup uses.
MIN_NAME_MATCH = 0.8

# **The picture at the head of a cast page.** His ask, 12 September
# 2026: "in the cast page, I want you to add the actor image on top
# mid". w342 rather than FACE_SIZE's w185: the header draws it at 132
# CSS px - 165 device pixels on his 125% panel - and a round crop spends
# the whole width, so w185 would be the one upscaled picture on a page
# of correctly-sized ones.
PORTRAIT_SIZE = "w342"

# name (lowercased, as it was clicked) -> that person's portrait url, or
# "" for "TMDB has no picture of them". Filled for free by every path
# that already parses a `search/person` or `person/popular` row -
# `_person_id`, so a filmography fetch and every prefetch pay nothing
# for it, and `_face`, so every face card Discover or a search has drawn
# this session answers too. `portrait` below is the only thing that ever
# asks on its own, and only for a name whose filmography was cached to
# disk before any of this existed.
_PORTRAITS = {}


def _portrait_url(path):
    return f"{artwork.CDN}/{PORTRAIT_SIZE}{path}" if path else ""

# Bounded so a session that walked a hundred cast pages does not keep a
# hundred filmographies. Keyed by the lowercased name as it was clicked.
_CACHE_LIMIT = 24
_CACHE = {}
_CACHE_ORDER = []
_LOCK = threading.Lock()


def _person_id(name):
    """TMDB's id for an actor by that name, or 0.

    The best *name* match with an acting department - TMDB ranks its
    results by popularity, and a famous director sharing a surname would
    otherwise take an actor's page."""
    url = f"{artwork.API}/search/person?query={urllib.parse.quote(name)}"
    body = artwork._get_json(url, TIMEOUT) or {}
    best, score, path = 0, 0.0, ""
    for hit in body.get("results") or []:
        if not isinstance(hit, dict) or not hit.get("id"):
            continue
        value = title_match.similarity(name, str(hit.get("name") or ""))
        if str(hit.get("known_for_department") or "") != "Acting":
            value -= 0.1
        if value > score:
            best, score = int(hit["id"]), value
            path = str(hit.get("profile_path") or "")
    if score < MIN_NAME_MATCH:
        return 0
    # The portrait is in the answer already in hand, so the cast page's
    # own picture costs nothing on this path - the path a chip press and
    # every prefetch take. Recorded even when it is "": that is the
    # honest answer for a name TMDB has no picture of, and it stops
    # `portrait` asking again for one.
    _PORTRAITS[str(name or "").strip().lower()] = _portrait_url(path)
    return best


def _is_appearance(credit) -> bool:
    if set(credit.get("genre_ids") or []) & _APPEARANCE_GENRES:
        return True
    character = str(credit.get("character") or "").strip().lower()
    # "Self", "Himself", "Herself", "Self - Guest", "Self (archive
    # footage)" - the prefix is the test, the suffix varies.
    return character.startswith(("self", "himself", "herself"))


def _row(credit):
    """One credit as a grid row - the same keys discover._video_row
    writes, so server._grid_row and the details page read it unchanged.
    No IMDb id: TMDB's credit rows carry only TMDB's own, and the details
    page resolves an id-less title through _resolve_id_worker from the
    title and type it is handed."""
    media = str(credit.get("media_type") or "")
    title = str(credit.get("title") or credit.get("name") or "").strip()
    if not title or media not in ("movie", "tv"):
        return None
    date = str(credit.get("release_date") or credit.get("first_air_date") or "")
    poster = str(credit.get("poster_path") or "")
    genres = set(credit.get("genre_ids") or [])
    origin = [str(c).upper() for c in (credit.get("origin_country") or [])]
    if _ANIMATION in genres and ("JP" in origin
                                 or str(credit.get("original_language")) == "ja"
                                 or _anime_elsewhere(title, media)):
        label = "Anime"
    elif media == "movie":
        label = "Movie"
    else:
        label = "Series"
    rating = credit.get("vote_average")
    return {
        "title": title,
        "year": date[:4],
        "poster": f"{artwork.CDN}/{POSTER_SIZE}{poster}" if poster else "",
        "imdb_id": "",
        "type": label,
        # Only where enough people voted for the number to mean anything;
        # a single 10 on a short film is not a rating.
        "imdbRating": (f"{float(rating):.1f}"
                       if rating and int(credit.get("vote_count") or 0) >= 20
                       else ""),
        "genres": [],
    }


def _fetch(name):
    """The whole filmography, filtered, sorted and deduplicated - or [].
    Raises nothing; the caller reads an empty list as "nothing here"."""
    person = _person_id(name)
    if not person:
        return []
    url = f"{artwork.API}/person/{person}/combined_credits"
    body = artwork._get_json(url, TIMEOUT) or {}
    credits = [c for c in (body.get("cast") or [])
               if isinstance(c, dict) and not _is_appearance(c)]
    credits.sort(key=lambda c: (float(c.get("popularity") or 0),
                                int(c.get("vote_count") or 0)), reverse=True)
    rows, seen = [], set()
    for credit in credits:
        row = _row(credit)
        if row is None:
            continue
        key = row["title"].lower()
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows


def filmography(name):
    """Every title `name` was cast in, most popular first: (rows, note).

    The list is cached for the session on first ask, so paging it is a
    slice (see `page`). `note` says why a list is empty - the honest
    answer the page shows instead of "Looking around..." for ever."""
    key = str(name or "").strip().lower()
    if not key:
        return [], "no name"
    with _LOCK:
        _load_disk()
        if key in _CACHE:
            return _CACHE[key], ""
    if not artwork.available():
        return [], "no TMDB key"
    try:
        rows = _fetch(key)
    except Exception as error:
        return [], f"TMDB could not answer: {str(error)[:80]}"
    with _LOCK:
        _CACHE[key] = rows
        _CACHE_ORDER.append(key)
        while len(_CACHE_ORDER) > _CACHE_LIMIT:
            _CACHE.pop(_CACHE_ORDER.pop(0), None)
        if rows:
            _DISK[key] = {"at": time.time(), "rows": rows,
                          # Kept beside the rows so the next session's
                          # cast page draws its portrait without a
                          # request either - see `portrait`.
                          "face": _PORTRAITS.get(key, "")}
            while len(_DISK) > _DISK_LIMIT:
                del _DISK[min(_DISK, key=lambda k: _DISK[k].get("at", 0))]
            _save_disk()
    return rows, ("" if rows else "nothing under this name")


# **The click on a cast chip used to pay TMDB twice, serially, while
# the page said "looking..."** (8 September 2026, the owner: "the genre
# and cast pages are loading slow"). Measured on the frozen build:
# `route drawn, route=cast?name=Bryan Cranston, ms=665` - two requests
# of 0.1-0.6s each on this line, more on his - and the in-memory cache
# above died with the session. Two answers: the details page hands its
# chips' names to `prefetch` as it opens, so the filmographies are in
# memory before a chip can be pressed (lookup_pool, one job a name,
# never twice), and every filmography fetched is kept in
# people_cache.json for _DISK_TTL_S so the next session does not fetch
# it again. A filmography changes by a credit or two a month, which is
# why a week is safe.
_DISK_FILE = "people_cache.json"
_DISK_TTL_S = 7 * 24 * 3600
_DISK_LIMIT = 120
_DISK = {}
_DISK_LOADED = False
_INFLIGHT = set()


def _load_disk():
    """Under _LOCK. The on-disk filmographies, once per session."""
    global _DISK_LOADED
    if _DISK_LOADED:
        return
    _DISK_LOADED = True
    try:
        saved = storage.load(_DISK_FILE, {}) or {}
    except Exception:
        saved = {}
    now = time.time()
    for key, entry in (saved.items() if isinstance(saved, dict) else ()):
        try:
            at = float(entry.get("at") or 0)
            rows = entry.get("rows")
        except Exception:
            continue
        if now - at < _DISK_TTL_S and isinstance(rows, list) and rows:
            _DISK[str(key)] = {"at": at, "rows": rows}
            # Absent on every entry written before portraits existed,
            # which is the one case `portrait` pays a request for.
            face = entry.get("face")
            if face is not None:
                _DISK[str(key)]["face"] = str(face or "")
                _PORTRAITS.setdefault(str(key), str(face or ""))
            if str(key) not in _CACHE:
                _CACHE[str(key)] = rows
                _CACHE_ORDER.append(str(key))


def _save_disk():
    """Under _LOCK. Never raises - a lost cache is a slower next visit."""
    try:
        storage.save(_DISK_FILE, dict(_DISK))
    except Exception:
        logs.exception("people: could not write the filmography cache")


def prefetch(names):
    """Fetch these names' filmographies behind the page that shows their
    chips, so the chip's click answers from memory. Never raises."""
    try:
        from . import lookup_pool
    except Exception:
        return
    for name in names or ():
        key = str(name or "").strip().lower()
        if not key:
            continue
        with _LOCK:
            _load_disk()
            # **A name whose list is already cached still warms its
            # portrait.** The filmography can have been written to disk
            # by a session before portraits existed, and `portrait` is
            # the one path that pays a `search/person` of its own - paid
            # here, behind the details page, rather than inside the cast
            # route's answer.
            if key in _INFLIGHT or (key in _CACHE and key in _PORTRAITS):
                continue
            _INFLIGHT.add(key)

        def _warm(k=key, n=str(name)):
            try:
                rows, _note = filmography(n)
                got = portrait(n)
                logs.info(f"people: prefetched {n}: {len(rows)} titles"
                          + ("" if got else ", no portrait"))
            except Exception:
                logs.exception(f"people: prefetch failed for {n}")
            finally:
                with _LOCK:
                    _INFLIGHT.discard(k)

        try:
            lookup_pool.submit(_warm)
        except Exception:
            with _LOCK:
                _INFLIGHT.discard(key)


def page(name, skip, limit):
    """Rows `skip` onward, at most `limit` of them - the scroll batch."""
    rows, _note = filmography(name)
    skip = max(0, int(skip or 0))
    return rows[skip:skip + max(0, int(limit or 0))]


# A face on a card. w185 is TMDB's portrait thumbnail: a cast card draws
# 160 CSS px, 200 device pixels at the owner's 1.25, so w185 is within
# 8% of the drawn size and w342 would be twice the bytes for nothing.
FACE_SIZE = "w185"

# How long a Cast section on Discover keeps the same faces. Discover
# rebuilds on every visit (server._discover) and TMDB's trending list
# changes daily, so a per-visit request would be one call per page view
# for an answer that cannot have changed.
_POPULAR_TTL = 6 * 3600
_POPULAR = {"at": 0.0, "rows": []}


def _face(hit):
    """One `search/person` or `person/popular` row as a card.

    `kind` is "person" so the app opens this name's own page rather than
    a details page - windows/web_pages._from_page routes on it, the same
    way it routes a game to a launch and a title to the details page.
    """
    name = str(hit.get("name") or "").strip()
    if not name:
        return None
    path = str(hit.get("profile_path") or "")
    known = [str((k or {}).get("title") or (k or {}).get("name") or "").strip()
             for k in (hit.get("known_for") or []) if isinstance(k, dict)]
    known = [k for k in known if k][:2]
    # **Free for the cast page behind this card.** A plain assignment
    # rather than a locked one - a dict store is atomic under the GIL,
    # and both callers are on the request thread. setdefault so a strict
    # `_person_id` match is never overwritten by a loose search hit that
    # happens to carry the same name.
    _PORTRAITS.setdefault(name.strip().lower(), _portrait_url(path))
    return {"title": name,
            "kind": "person",
            "type": "Person",
            "poster": f"{artwork.CDN}/{FACE_SIZE}{path}" if path else "",
            "imdb_id": "",
            "year": "",
            # The meta line under a face: what this person is known for,
            # which is the one fact that tells two same-named actors
            # apart on a card.
            "note": "  ".join(known),
            "genres": []}


def portrait(name):
    """That person's TMDB portrait, or "" - the picture the cast page
    puts at its head (his ask, 12 September 2026).

    Answered from whatever request already parsed it (see _PORTRAITS),
    which is every path but one: a name whose filmography was cached to
    disk before portraits existed has no picture stored beside it, and
    that name - and only that name - pays one `search/person` here. The
    answer is then written into its disk entry, so it is paid once ever,
    and `prefetch` pays it behind the details page rather than inside
    the cast route wherever the chips were drawn first.
    """
    key = str(name or "").strip().lower()
    if not key:
        return ""
    if key in _PORTRAITS:
        return _PORTRAITS[key]
    with _LOCK:
        _load_disk()
        kept = (_DISK.get(key) or {}).get("face")
    if kept is not None:
        _PORTRAITS[key] = str(kept or "")
        return _PORTRAITS[key]
    if not artwork.available():
        return ""
    try:
        _person_id(key)          # records the portrait as a side effect
    except Exception:
        return ""
    url = _PORTRAITS.get(key, "")
    if url:
        with _LOCK:
            entry = _DISK.get(key)
            if isinstance(entry, dict):
                entry["face"] = url
                _save_disk()
    return url


def search(query, limit=20):
    """People whose name matches `query`, most prominent first.

    TMDB's own ranking is kept - it is popularity, which is what puts
    the actor above the crew member and the namesake. Acting-department
    rows first, because this is the cast list and a cinematographer
    sharing a name has no filmography to show behind the card.

    Fails soft to [] - a search page must still answer with its other
    sections when TMDB does not.
    """
    query = str(query or "").strip()
    if not query or not artwork.available():
        return []
    try:
        url = (f"{artwork.API}/search/person"
               f"?query={urllib.parse.quote(query)}&{content_words.TMDB_FLAG}=false")
        body = artwork._get_json(url, TIMEOUT) or {}
    except Exception:
        return []
    hits = [h for h in (body.get("results") or []) if isinstance(h, dict)]
    hits.sort(key=lambda h: (str(h.get("known_for_department") or "")
                             != "Acting",))
    rows = []
    for hit in hits:
        row = _face(hit)
        if row is not None:
            rows.append(row)
        if len(rows) >= max(1, int(limit or 1)):
            break
    return rows


def popular(limit=20):
    """The faces Discover shows when nothing has been typed.

    `person/popular`, not `trending/person/week`, and that was measured
    3 September 2026: trending answers 20 rows whose `known_for` is
    **absent**, so every card came up with a face and a blank line under
    it, while popular carries two titles per row ("Jason Statham -
    Snatch, The Meg") - which is the one fact that tells a face apart
    from another face. Cached for _POPULAR_TTL, because Discover is
    rebuilt on every visit.
    """
    if not artwork.available():
        return []
    import time as _time
    with _LOCK:
        if _POPULAR["rows"] and _time.time() - _POPULAR["at"] < _POPULAR_TTL:
            return _POPULAR["rows"][:limit]
    try:
        body = artwork._get_json(f"{artwork.API}/person/popular", TIMEOUT) or {}
    except Exception:
        return []
    rows = []
    for hit in body.get("results") or []:
        if not isinstance(hit, dict):
            continue
        row = _face(hit)
        # A face with no picture is a letter in a circle, which says
        # nothing about who the person is - dropped rather than drawn.
        if row is not None and row["poster"]:
            rows.append(row)
    if rows:
        with _LOCK:
            _POPULAR["at"] = _time.time()
            _POPULAR["rows"] = rows
    return rows[:limit]
