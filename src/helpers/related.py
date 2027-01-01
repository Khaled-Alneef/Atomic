"""What sits under a title's page: its collection, what is like it, and what
else he might want - the rows the details page's lower sheet draws.

The owner, 9 December 2026: *"when I scroll down on any read or watch, it
shows its collection (if there is any), and show related and suggestions to
watch or read, just like Youtube!"*.

Three rows at most, each from the cheapest source that can answer it:

- **The collection** (films only): helpers/film_collections, on disk.
- **More Like This**: for a film or a series, TMDB's own recommendations
  (`/{movie|tv}/{id}/recommendations`, `/similar` when those are empty). Its
  rows carry TMDB ids only, and a card opens a title by its IMDb id, so each
  is asked for its `external_ids` - 20 small requests on six workers, so
  the whole answer is kept on disk for a week (`related_cache.json`) and is
  fetched behind the page as it opens (`prefetch`). For a reading title, the
  reading index (every row his sites have browsed) filtered to the same
  medium and ranked by the genres it shares - all on disk.
- **You Might Also Like**: the catalogue index (video) or the medium's own
  catalogue (reading) - what this machine already holds, sharing the most
  genres, best rated first. No network.

Fails soft everywhere: a row that cannot be answered is a row not drawn.
"""

import threading
import time

from . import logs, storage

CACHE_FILE = "related_cache.json"
CACHE_TTL_S = 7 * 24 * 3600
CACHE_MAX = 300          # titles kept
ROW_MAX = 20
WORKERS = 6
POSTER = "https://image.tmdb.org/t/p/w342"
READING_KINDS = ("manga", "manhwa", "manhua", "novel", "comic")

_lock = threading.Lock()
_inflight = set()


def _kind(entry) -> str:
    return str((entry or {}).get("type") or "").strip().lower()


def is_reading(entry) -> bool:
    return _kind(entry) in READING_KINDS


def is_novel(entry) -> bool:
    return _kind(entry) == "novel"


# ---- novels: their own sites, their own tags ---------------------------
#
# The owner, 9 December 2026: "why the novels has no suggestions?". A novel
# went down the reading path, which asks MangaDex's genres and the scanlation
# sites' index - a novel is in neither. Its tags are its site's own
# (novel_sites.details, each with the site's genre link), and the site lists
# every novel under a tag (novel_sites.genre_page). So More Like This is the
# listings of its first two tags, on its own site, fetched behind the page as
# it opens and kept with the TMDB answers; Popular is the Novels catalogue
# in its own language.
NOVEL_GENRES_ASKED = 2


def _novel_key(entry) -> str:
    url = str((entry or {}).get("url") or "").strip()
    return f"novel:{url}" if url.startswith("http") else ""


def _fetch_novel_like(entry):
    from . import novel_sites
    found = novel_sites.details(entry) or {}
    site = novel_sites.site_for(entry) or {}
    links = [l for l in found.get("genre_links") or [] if l.get("url")]
    lists = [novel_sites.genre_page(site.get("id"), link["url"], 1) or []
             for link in links[:NOVEL_GENRES_ASKED]]
    mine = str(entry.get("title") or "").strip().lower()
    out, seen = [], {mine}
    for i in range(max((len(l) for l in lists), default=0)):
        for rows in lists:                      # interleaved, both tags early
            if i < len(rows):
                row = rows[i]
                key = str(row.get("title") or "").strip().lower()
                if key and key not in seen:
                    seen.add(key)
                    out.append(row)
    return out[:ROW_MAX]


def novel_like(entry):
    """(rows, pending) for a novel - see above."""
    key = _novel_key(entry)
    if not key:
        return [], False
    cached = _cache_get(key)
    if cached is not None:
        return cached, False
    prefetch(entry)
    return [], key in _inflight


def popular_novels(entry, skip=()):
    from . import novel_sites
    site = novel_sites.site_for(entry) or {}
    mine = str(entry.get("title") or "").strip().lower()
    taken = {mine} | {str(t).strip().lower() for t in skip}
    rows = [r for r in novel_sites.cached_rows()
            if str(r.get("title") or "").strip().lower() not in taken]
    same = [r for r in rows if not site.get("lang") or r.get("lang") == site["lang"]]
    return (same or rows)[:ROW_MAX]


def is_comic(entry) -> bool:
    return _kind(entry) == "comic"


def comics_like(entry):
    """(like, popular) for a comic: its publisher's, then the rest of its
    genre, then whatever else the catalogue opens on. From disk."""
    from . import comic_sources
    rows = comic_sources.cached_rows()
    url = str((entry or {}).get("url") or "")
    mine = next((r for r in rows if r.get("url") == url), None) or entry or {}
    rows = [r for r in rows if r.get("url") != url]
    author, genres = str(mine.get("author") or ""), set(mine.get("genres") or ())
    like = [r for r in rows if genres & set(r.get("genres") or ())]
    like.sort(key=lambda r: (str(r.get("author") or "") != author,
                             -len(genres & set(r.get("genres") or ()))))
    like = like[:ROW_MAX]
    taken = {r.get("url") for r in like}
    return like, [r for r in rows if r.get("url") not in taken][:ROW_MAX]


# ---- TMDB recommendations, cached ------------------------------------

def _cache_get(imdb):
    try:
        stored = storage.load(CACHE_FILE, {}) or {}
        hit = stored.get(imdb)
        if isinstance(hit, dict) and time.time() - float(hit.get("at") or 0) < CACHE_TTL_S:
            return list(hit.get("rows") or [])
    except Exception:
        pass
    return None


def _cache_put(imdb, rows):
    try:
        with _lock:
            stored = storage.load(CACHE_FILE, {}) or {}
            if not isinstance(stored, dict):
                stored = {}
            stored[imdb] = {"at": time.time(), "rows": rows}
            while len(stored) > CACHE_MAX:
                oldest = min(stored, key=lambda k: (stored[k] or {}).get("at", 0))
                stored.pop(oldest, None)
            storage.save(CACHE_FILE, stored)
    except Exception:
        logs.exception("Could not keep the related titles")


def _fetch_recommendations(imdb, kind_hint):
    """TMDB's recommendations for one IMDb id, as entries the cards can
    open: title, type, imdb_id, poster, year."""
    from concurrent.futures import ThreadPoolExecutor
    from . import artwork
    api = artwork.API
    media, tmdb = artwork.tmdb_id(imdb)
    if not tmdb:
        return []
    media = media or ("movie" if kind_hint == "movie" else "tv")
    rows = []
    for path in ("recommendations", "similar"):
        answer = artwork.get_json(f"{api}/{media}/{int(tmdb)}/{path}") or {}
        rows = [r for r in answer.get("results") or []
                if isinstance(r, dict) and not r.get("adult")
                and (r.get("poster_path") or "")]
        if rows:
            break
    rows = rows[:ROW_MAX]

    def external(row):
        try:
            ids = artwork.get_json(f"{api}/{media}/{int(row['id'])}/external_ids") or {}
            return str(ids.get("imdb_id") or "")
        except Exception:
            return ""

    with ThreadPoolExecutor(WORKERS, thread_name_prefix="related") as pool:
        imdbs = list(pool.map(external, rows))
    out = []
    for row, other in zip(rows, imdbs):
        if not other.startswith("tt"):
            continue
        animated = 16 in (row.get("genre_ids") or [])
        if media == "movie":
            kind = "Movie"
        else:
            kind = "Anime" if animated and row.get("original_language") == "ja" else "Series"
        date = str(row.get("release_date") or row.get("first_air_date") or "")
        out.append({"title": str(row.get("title") or row.get("name") or ""),
                    "type": kind, "imdb_id": other,
                    "poster": POSTER + str(row.get("poster_path")),
                    "year": date[:4], "rating": row.get("vote_average")})
    return out


def recommendations(entry):
    """(rows, pending): what is on disk for this title, and whether a fetch
    is still running for it. Starts one when there is none."""
    imdb = str((entry or {}).get("imdb_id") or "").strip()
    if is_reading(entry) or not imdb.startswith("tt"):
        return [], False
    cached = _cache_get(imdb)
    if cached is not None:
        return cached, False
    prefetch(entry)
    return [], imdb in _inflight


def prefetch(entry):
    """Fetch the recommendations behind the page, once per title at a time.
    Called as the details page opens, so the sheet usually finds them on
    disk when it is first scrolled to."""
    if is_novel(entry):
        _prefetch_novel(entry)
        return
    imdb = str((entry or {}).get("imdb_id") or "").strip()
    if is_reading(entry) or not imdb.startswith("tt") or _cache_get(imdb) is not None:
        return
    with _lock:
        if imdb in _inflight:
            return
        _inflight.add(imdb)
    kind = "movie" if _kind(entry) in ("movie", "movies") else "tv"

    def work():
        began = time.monotonic()
        try:
            rows = _fetch_recommendations(imdb, kind)
            _cache_put(imdb, rows)
            logs.info(f"related: {len(rows)} for {imdb} in "
                      f"{time.monotonic() - began:.1f}s")
        except Exception as error:
            logs.info(f"related: {imdb} failed ({type(error).__name__})")
        finally:
            with _lock:
                _inflight.discard(imdb)
    try:
        from . import lookup_pool
        lookup_pool.submit(work)
    except Exception:
        with _lock:
            _inflight.discard(imdb)


def _prefetch_novel(entry):
    key = _novel_key(entry)
    if not key or _cache_get(key) is not None:
        return
    with _lock:
        if key in _inflight:
            return
        _inflight.add(key)
    entry = dict(entry)

    def work():
        began = time.monotonic()
        try:
            rows = _fetch_novel_like(entry)
            _cache_put(key, rows)
            logs.info(f"related: {len(rows)} novels like {entry.get('title')!r} in "
                      f"{time.monotonic() - began:.1f}s")
        except Exception as error:
            logs.info(f"related: novel {entry.get('title')!r} failed ({type(error).__name__})")
        finally:
            with _lock:
                _inflight.discard(key)
    try:
        from . import lookup_pool
        lookup_pool.submit(work)
    except Exception:
        with _lock:
            _inflight.discard(key)


# ---- what is already on this machine ---------------------------------

def _video_genres(entry, imdb):
    genres = [g for g in (entry.get("genres") or []) if g]
    if genres:
        return genres
    try:
        from . import catalog_index
        with catalog_index._lock:
            index = catalog_index._load()
            for bucket in index.values():
                row = bucket.get(imdb)
                if row and row.get("genres"):
                    return list(row["genres"])
    except Exception:
        pass
    try:
        from . import stremio
        for kind in ("movie", "series"):
            meta = stremio.cached_meta(imdb, kind) or {}
            meta = meta.get("meta", meta) if isinstance(meta, dict) else {}
            if meta.get("genres"):
                return list(meta["genres"])
    except Exception:
        pass
    return []


def _rating(row):
    try:
        return float(row.get("imdbRating") or row.get("rating") or 0)
    except (TypeError, ValueError):
        return 0.0


def similar_video(entry, skip=()):
    """Catalogue rows of the same kind sharing the most genres with this
    title (at least two, or all of them when it has fewer), best rated
    first."""
    imdb = str(entry.get("imdb_id") or "")
    kind = {"movie": "movie", "movies": "movie", "anime": "anime"}.get(_kind(entry), "series")
    genres = {g.lower() for g in _video_genres(entry, imdb)}
    if kind == "anime":
        # **Anime by AniList's word, compared on AniList's genres.** The
        # anime catalogue holds Western animation too, and on IMDb's three
        # genres "Animation, Adventure" is all Frieren and Rick and Morty
        # need to match - measured 9 December 2026, Frieren's row opened on
        # Rick and Morty and Gravity Falls. A row AniList does not file
        # (anime_genres.extra is empty) is not offered, and "Animation",
        # which every row carries, says nothing.
        from . import anime_genres
        genres |= {g.lower() for g in anime_genres.extra(entry.get("title"))}
        genres.discard("animation")
    if not genres:
        return []
    need = min(2, len(genres))
    try:
        from . import anime_genres, catalog_index
        with catalog_index._lock:
            rows = list((catalog_index._load().get(kind) or {}).values())
    except Exception:
        return []
    scored = []
    for row in rows:
        other = str(row.get("imdb_id") or "")
        if not other or other == imdb or other in skip:
            continue
        if kind == "anime" and not anime_genres.extra(row.get("title")):
            continue
        try:
            mine = {g.lower() for g in anime_genres.merged(row)}
        except Exception:
            mine = {g.lower() for g in row.get("genres") or []}
        shared = len(genres & mine)
        if shared >= need:
            scored.append((shared, _rating(row), row))
    scored.sort(key=lambda t: (-t[0], -t[1]))
    out = []
    for _shared, _r, row in scored[:ROW_MAX]:
        row = dict(row)
        row.setdefault("type", {"movie": "Movie", "anime": "Anime"}.get(kind, "Series"))
        out.append(row)
    return out


def popular_video(entry, skip=()):
    """The best rated of the same kind, for a title nothing is like: a new
    season TMDB recommends nothing for and whose genres match no row (The
    Prince of Tennis II's, off the Schedule, 16 December 2026) had an empty
    page under it."""
    kind = {"movie": "movie", "movies": "movie", "anime": "anime"}.get(_kind(entry), "series")
    imdb = str(entry.get("imdb_id") or "")
    try:
        from . import anime_genres, catalog_index
        with catalog_index._lock:
            rows = list((catalog_index._load().get(kind) or {}).values())
    except Exception:
        return []
    out = []
    for row in sorted(rows, key=_rating, reverse=True):
        other = str(row.get("imdb_id") or "")
        if not other or other == imdb or other in skip:
            continue
        if kind == "anime" and not anime_genres.extra(row.get("title")):
            continue                    # see similar_video: Western animation
        row = dict(row)
        row.setdefault("type", {"movie": "Movie", "anime": "Anime"}.get(kind, "Series"))
        out.append(row)
        if len(out) == ROW_MAX:
            break
    return out


def similar_reading(entry, skip=()):
    """Reading-index rows of the same medium, ranked by shared genres."""
    from . import discover, reading_index
    title = str(entry.get("title") or "").strip().lower()
    medium = str(entry.get("type") or "").strip()
    genres = {g.lower() for g in (entry.get("genres") or discover.cached_genres(title))}
    if not genres:
        return []
    need = min(2, len(genres))
    scored, seen = [], {title} | set(skip)
    for row in reading_index.rows():
        name = str(row.get("title") or "").strip()
        key = name.lower()
        if not name or key in seen:
            continue
        if discover.cached_medium(name).lower() != medium.lower():
            continue
        shared = len(genres & {g.lower() for g in discover.cached_genres(name)})
        if shared >= need:
            seen.add(key)
            scored.append((shared, row))
    scored.sort(key=lambda t: -t[0])
    out = []
    for _shared, row in scored[:ROW_MAX]:
        row = dict(row)
        row["type"] = medium
        out.append(row)
    return out


def collections_of(entry):
    """Every collection a film is in, its own series first and then the
    franchises (Spider-Man: Homecoming is in three) - [] for anything else.
    A film no known collection holds is sent to TMDB behind the answer."""
    if _kind(entry) not in ("movie", "movies"):
        return []
    imdb = str(entry.get("imdb_id") or "")
    try:
        from . import film_collections as fc
        rows = [fc.get(r["id"]) for r in fc.collections_of(imdb)]
        rows = [r for r in rows if r and r.get("parts")]
        if not rows:
            fc._learn_some([imdb])
        return rows
    except Exception:
        logs.exception("Could not find the title's collections")
        return []
