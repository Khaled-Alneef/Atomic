"""Film collections - Harry Potter, Guardians of the Galaxy, John Wick -
watched in order, the way a series is.

The owner, 9 December 2026: *"in the Movies page ... add one more tab ...
Movies as to be watched as series, like Harry Potter, Guardians of the
Galaxy and so on"*, and on the mockup: *"make the 1st row with the progress
bar on home page while the second row on the movies (Collections) tab"*.
So two surfaces read this module: the Movies page's Collections tab (every
collection) and Home's "Continue Collections" row (the ones he has saved).

**TMDB is the source, and its word for these is "collection".** A film's
record carries `belongs_to_collection`, and `/collection/{id}` lists the
films (in no particular order - Harry Potter's came back with Goblet of
Fire third - so they are sorted by release date here). Measured 9 December
2026 with the bundled key: 0.1-0.2s a request over the kept-alive
connection, 0.64s for a discover page.

**What there is to list ships with the app.** TMDB has no "every
collection" call, and its daily id export carries names only. The way in is
the films: `collection_seed` is the 259 collections behind the 1,000
most-voted films (833 films, 80KB; 71s to build with eight workers - far
too slow for a page, rule 7, hence a seed). Over that sits `collections.json`:
a collection is fetched again when it is opened and its copy is older than
REFRESH_S (a new sequel appears), and a film he opens that the seed does not
know is looked up (`_learn`) so its collection joins the list.

**What "watched" means for a film.** Until this, nothing did: the player
ticks an *episode* at WATCHED_FRACTION and a film has none, so a film left
only a `history.touch`. Now the same threshold writes `history.FILM_KEY` on
a film (player_watch_threshold_patch), the collection page's tick writes it
by hand, and a saved film whose status is Completed counts too. A film
watched before 9 December 2026 carries none of those - it reads unwatched
until ticked.

**Franchises are collections too, and a film may sit in several.** The
owner, 10 December 2026: *"add a larger collections like Marvel and all of
their movies and the order to watch, it is ok for one movie to be on
several collections like Spiderman"*. TMDB keeps no such collection (its
are one series each), and its MCU keyword measured 81 films of which 38 are
features - so `franchise_seed` is a list written by hand, in watch order
(make_franchise_seed.py holds the order and says why), with ids
`f-<key>`. A franchise is never sorted by date and never re-listed from
TMDB: only its films' own records are asked again (`_refresh_franchise`),
so an announced film's date, poster and IMDb id stay current. Where a film
is held by more than one collection, every one of them counts it
(`_film_collections`) - Spider-Man: Homecoming moves the MCU, Spider-Man
and Spider-Man (Avengers) at once.

Everything here fails soft: a lookup that cannot finish costs a collection
in a list, never a page.
"""

import threading
import time

from . import logs, storage

FILE = "collections.json"
POSTER = "https://image.tmdb.org/t/p/w342"
BACKDROP = "https://image.tmdb.org/t/p/w1280"
# A collection's film list is asked again when it is opened and its copy is
# older than this - long enough that a page visit fires no request, short
# enough that an announced sequel shows within the week.
REFRESH_S = 7 * 24 * 3600
# "This film belongs to no collection" is remembered this long.
NONE_TTL_S = 30 * 24 * 3600
# How many unknown films one Home draw may send to TMDB: History holds up
# to 500 titles and a first launch must not queue all of them at once.
LEARN_PER_DRAW = 20

FRANCHISE_PREFIX = "f-"

_lock = threading.RLock()
_seed_rows = None
_asked = set()          # collection ids refreshed this session
_learning = set()       # imdb ids looked up this session


def _now() -> float:
    return time.time()


def is_franchise(cid) -> bool:
    return str(cid or "").startswith(FRANCHISE_PREFIX)


def short_name(name) -> str:
    """"Harry Potter Collection" -> "Harry Potter": the card has no room
    for the word every card would repeat."""
    text = str(name or "").strip()
    for tail in (" Collection", " collection"):
        if text.endswith(tail) and len(text) > len(tail):
            return text[: -len(tail)].strip()
    return text


# TMDB's movie genre ids, named the way the app's own filter names them
# (server.WATCH_GENRES): "Science Fiction" is "Sci-Fi" there, and "TV Movie"
# is a format, not a genre, so it is left out. A collection's own genres are
# its films' (`genres`) - the owner, 9 December 2026: "make it has the same
# filters and sort as the other pages (add categories to all collections)".
TMDB_GENRES = {28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy",
               80: "Crime", 99: "Documentary", 18: "Drama", 10751: "Family",
               14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music",
               9648: "Mystery", 10749: "Romance", 878: "Sci-Fi",
               53: "Thriller", 10752: "War", 37: "Western"}


def genre_names(ids) -> list:
    return [TMDB_GENRES[i] for i in ids or () if i in TMDB_GENRES]


def _part(raw) -> dict:
    (tmdb, title, date, poster, imdb, runtime,
     genres, rating, votes) = (list(raw) + [None] * 9)[:9]
    return {"tmdb": int(tmdb or 0), "title": str(title or ""),
            "date": str(date or ""), "poster": str(poster or ""),
            "imdb": str(imdb or ""), "runtime": int(runtime or 0),
            "genres": [str(g) for g in genres or ()],
            "rating": float(rating or 0), "votes": int(votes or 0)}


def genres(row) -> list:
    """A collection's genres: every genre at least half its films carry,
    most common first - so Harry Potter is Adventure, Fantasy, Family and
    not every genre any one sequel ever touched. A collection whose films
    agree on nothing takes its first film's."""
    parts = row.get("parts") or []
    counts = {}
    for part in parts:
        for name in part.get("genres") or ():
            counts[name] = counts.get(name, 0) + 1
    keep = [g for g, n in sorted(counts.items(), key=lambda kv: -kv[1])
            if n * 2 >= len(parts)]
    return keep or list((parts[0].get("genres") if parts else None) or [])


def rating(row) -> float:
    """The films' TMDB rating, weighted by how many people rated each -
    so a sequel nobody saw does not drag a classic down. 0 when none is
    rated."""
    total = weight = 0.0
    for part in row.get("parts") or []:
        votes = int(part.get("votes") or 0)
        if part.get("rating") and votes:
            total += float(part["rating"]) * votes
            weight += votes
    return round(total / weight, 1) if weight else 0.0


def _seed() -> dict:
    global _seed_rows
    if _seed_rows is None:
        rows = {}
        try:
            from . import collection_seed
            for raw in collection_seed.ROWS:
                cid, name, poster, backdrop, votes, parts = raw
                rows[str(cid)] = {"id": int(cid), "name": str(name),
                                  "poster": str(poster or ""),
                                  "backdrop": str(backdrop or ""),
                                  "votes": int(votes or 0),
                                  "parts": [_part(p) for p in parts],
                                  "fetched_at": 0}
        except Exception:
            logs.exception("The collection seed could not be read")
        try:
            from . import franchise_seed
            for raw in franchise_seed.ROWS:
                key, name, order, poster, backdrop, votes, parts = raw
                cid = FRANCHISE_PREFIX + str(key)
                rows[cid] = {"id": cid, "name": str(name), "order": str(order),
                             "franchise": True, "poster": str(poster or ""),
                             "backdrop": str(backdrop or ""),
                             "votes": int(votes or 0),
                             "parts": [_part(p) for p in parts],
                             "fetched_at": 0}
        except Exception:
            logs.exception("The franchise seed could not be read")
        _seed_rows = rows
    return _seed_rows


def _load() -> dict:
    data = storage.load(FILE, {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("collections", {})
    data.setdefault("films", {})
    if not isinstance(data.get("franchise_films"), dict):
        data["franchise_films"] = {}
    if not isinstance(data.get("saved"), dict):
        data["saved"] = {}
    if not isinstance(data.get("status"), dict):
        data["status"] = {}
    if not isinstance(data.get("status_at"), dict):
        data["status_at"] = {}
    return data


def _save(data):
    try:
        storage.save(FILE, data)
    except Exception:
        logs.exception("Could not write the collections cache")


def all_rows() -> list:
    """Every collection known, most-voted first: the seed under whatever
    this machine has fetched since."""
    with _lock:
        seed = _seed()
        data = _load()
        rows = dict(seed)
        for cid, row in data["collections"].items():
            if (isinstance(row, dict) and row.get("parts")
                    and not is_franchise(cid)):
                rows[str(cid)] = _with_genres(row, seed.get(str(cid)))
        fresh = data["franchise_films"]
        for cid, row in seed.items():
            if row.get("franchise"):
                rows[cid] = _franchise_row(row, fresh)
    return sorted(rows.values(), key=lambda r: -int(r.get("votes") or 0))


def _franchise_row(row, fresh) -> dict:
    """A franchise as shipped, with each film's record as this machine last
    fetched it laid over it (`_refresh_franchise`). The order and the films
    are always the seed's: a copy on disk can never re-order a franchise."""
    if not fresh:
        return row
    parts = [dict(p, **fresh[str(p["tmdb"])]) if str(p["tmdb"]) in fresh else p
             for p in row["parts"]]
    stamp = max((float(fresh.get(str(p["tmdb"]), {}).get("fetched_at") or 0)
                 for p in row["parts"]), default=0)
    return dict(row, parts=parts, fetched_at=stamp)


def _with_genres(row, seeded):
    """A copy cached before films carried genres and ratings (the first
    build of 9 December 2026) takes them from the seed, and is fetched
    again once this session so a collection the seed does not hold gets
    them too."""
    parts = row.get("parts") or []
    if all("genres" in p for p in parts):
        return row
    known = {p["tmdb"]: p for p in (seeded or {}).get("parts") or []}
    row = dict(row, parts=[dict(known.get(p.get("tmdb")) or {}, **p)
                           if "genres" not in p else p for p in parts])
    key = str(row.get("id"))
    if key not in _asked:
        _asked.add(key)
        _queue(_refresh_worker, key)
    return row


def get(cid):
    """One collection, or None. Opening it asks TMDB again behind the
    answer when the copy is old - see REFRESH_S."""
    key = str(cid or "").strip()
    if not key:
        return None
    with _lock:
        data = _load()
        if is_franchise(key):
            row = _seed().get(key)
            row = _franchise_row(row, data["franchise_films"]) if row else None
        else:
            row = data["collections"].get(key) or _seed().get(key)
    if row is None:
        return None
    if _now() - float(row.get("fetched_at") or 0) > REFRESH_S and key not in _asked:
        _asked.add(key)
        _queue(_refresh_franchise if is_franchise(key) else _refresh_worker, key)
    return row


def _film_collections() -> dict:
    """imdb id -> every collection id holding that film: TMDB's own
    collection first (the series it is part of), then the franchises,
    biggest first - plus what `_learn` has answered."""
    index = {}
    rows = all_rows()
    for row in sorted(rows, key=lambda r: bool(r.get("franchise"))):
        for part in row.get("parts") or []:
            if part.get("imdb"):
                held = index.setdefault(part["imdb"], [])
                if str(row["id"]) not in held:
                    held.append(str(row["id"]))
    with _lock:
        for imdb, answer in _load()["films"].items():
            if isinstance(answer, list) and answer and answer[0]:
                held = index.setdefault(imdb, [])
                if str(answer[0]) not in held:
                    held.insert(0, str(answer[0]))
    return index


def _film_index() -> dict:
    """imdb id -> the one collection that is the film's own series (TMDB's
    where there is one), for callers that want a single answer."""
    return {imdb: cids[0] for imdb, cids in _film_collections().items() if cids}


def collections_of(imdb) -> list:
    """Every known collection holding this film, its own series first."""
    rows = {str(r["id"]): r for r in all_rows()}
    return [rows[c] for c in _film_collections().get(str(imdb or ""), []) if c in rows]


# ---- his films -------------------------------------------------------

def _film_marks():
    """(watched imdb ids, {imdb id: last opened iso}) from History and the
    saved library."""
    from . import history
    watched, opened = set(), {}
    for row in history.recent((), limit=history.MAX_TITLES):
        imdb = str(row.get("imdb_id") or "").strip()
        if not imdb.startswith("tt"):
            continue
        if str(row.get("type") or "").strip().lower() in ("movie", "movies"):
            opened[imdb] = str(row.get("last_opened") or "")
        if history.FILM_KEY in (row.get("watched") or ()):
            watched.add(imdb)
            opened.setdefault(imdb, str(row.get("last_opened") or ""))
    try:
        for entry in storage.load("series.json", []) or []:
            if not isinstance(entry, dict):
                continue
            imdb = str(entry.get("imdb_id") or "").strip()
            if (imdb.startswith("tt")
                    and str(entry.get("type") or "").lower() in ("movie", "movies")
                    and str(entry.get("status") or "").lower() == "completed"):
                watched.add(imdb)
    except Exception:
        pass
    return watched, opened


def released(part, today=None) -> bool:
    today = today or time.strftime("%Y-%m-%d")
    return bool(part.get("date")) and part["date"] <= today


def state(row, watched, opened) -> dict:
    """Where he stands in one collection: how many of its released films
    are watched, which film is next (the first released one not watched),
    and when he last opened any of them."""
    today = time.strftime("%Y-%m-%d")
    parts = row.get("parts") or []
    out = [p for p in parts if released(p, today)]
    done = [p for p in out if p.get("imdb") in watched]
    # **Next is after the furthest film watched**, never a film he passed -
    # the owner, 12 December 2026: "why is the home banner showing the 1st
    # on the collection, I did not even watch it, I skipped it on
    # purpose!!!!". Middle-earth in story order opens on The War of the
    # Rohirrim; he started at An Unexpected Journey (film 2), and the first
    # unwatched film was film 1 for ever. A film skipped behind him stays
    # skipped; with nothing watched, it is the first film.
    furthest = max((i for i, p in enumerate(parts) if p.get("imdb") in watched),
                   default=-1)
    nxt = next((i for i, p in enumerate(parts)
                if i > furthest and released(p, today)
                and p.get("imdb") not in watched), None)
    last = max((opened.get(p.get("imdb"), "") for p in parts), default="")
    return {"total": len(out), "watched": len(done), "next": nxt,
            "started": bool(done) or bool(last), "last": last}


def marks():
    return _film_marks()


def saved() -> dict:
    """The collections on his list, id -> when it was saved. Kept in
    collections.json beside the fetched rows: a collection is not a title,
    so it has no place in series.json, whose every entry is something the
    player or the tracker can open."""
    with _lock:
        return dict(_load()["saved"])


def set_saved(cid, on) -> bool:
    """The collection page's Save to My List. Bumps helpers.changes at the
    write, so the Saved page redraws wherever it is (rule 13)."""
    cid = str(cid or "").strip()
    if not cid or (on and get(cid) is None):
        return False
    with _lock:
        data = _load()
        if on:
            data["saved"].setdefault(cid, int(time.time()))
        else:
            data["saved"].pop(cid, None)
        _save(data)
    _bump()
    return True


def unsave(cid):
    """Saved's right-click Remove: take one collection off his list and
    answer (place, saved-at) for `resave`, or None if it was not on it."""
    cid = str(cid or "").strip()
    with _lock:
        data = _load()
        keys = list(data["saved"])
        if cid not in keys:
            return None
        place = (keys.index(cid), data["saved"].pop(cid),
                 data["status"].pop(cid, None))
        data["status_at"].pop(cid, None)
        _save(data)
    _bump()
    return place


def resave(cid, index, stamp, status=None) -> bool:
    """The undo of `unsave`: back at the place it held, with the time it was
    first saved (Home orders a saved collection by it)."""
    cid = str(cid or "").strip()
    if not cid or get(cid) is None:
        return False
    with _lock:
        data = _load()
        items = [(k, v) for k, v in data["saved"].items() if k != cid]
        items.insert(min(int(index), len(items)), (cid, stamp))
        data["saved"] = dict(items)
        if status:
            data["status"][cid] = status
        _save(data)
    _bump()
    return True


def move_saved(moved, target) -> bool:
    """Saved's drag for a collection: `moved` takes `target`'s place in the
    order he keeps them (the `saved` dict's own order, which set_saved
    appends to - so a new one is always at the bottom). Same "onto" rule
    as storage.move_in_list."""
    moved, target = str(moved or ""), str(target or "")
    with _lock:
        data = _load()
        keys = list(data["saved"])
        if moved not in keys or target not in keys or moved == target:
            return False
        down = keys.index(moved) < keys.index(target)
        keys.remove(moved)
        keys.insert(keys.index(target) + (1 if down else 0), moved)
        data["saved"] = {k: data["saved"][k] for k in keys}
        _save(data)
    _bump()
    return True


STATUSES = ("Watching", "Plan to Watch", "On Hold", "Dropped", "Completed")


def saved_status(st, cid=None) -> str:
    """A saved collection's place in Saved's groups. From its films: past
    the last released film is Completed, one watched is Watching, none is
    Plan to Watch - the words a saved series carries.

    **Unless he set one** (the owner, 12 December 2026: "there is no change
    status on select mode on the saved page on collections"). A status set
    by hand is kept, as a title's is, and moves only the way a title's moves
    by itself (auto_complete): a Plan to Watch with a film watched reads
    Watching, and a Watching or Plan to Watch past its last film reads
    Completed. On Hold, Dropped and a hand-set Completed stay as set.

    **Only a film watched after he set it moves it** (the owner, 25
    December 2026: "why cannot I move the collections I am saving to the
    plan to watch? they are stuck"). Counting the films already watched
    undid the pick in the same moment: Marvel and the Wizarding World were
    both stored as Plan to Watch on his machine and drawn as Watching. How
    many were watched at the pick is kept beside it (`status_at`)."""
    # Past the last film is Completed, films he skipped on the way or not.
    if st["total"] and st["next"] is None and st["watched"]:
        films = "Completed"
    else:
        films = "Watching" if st["watched"] else "Plan to Watch"
    mine = status_of(cid) if cid else None
    if not mine:
        return films
    if st["watched"] <= _watched_when_set(cid, st["watched"]):
        return mine
    if films == "Completed" and mine in ("Watching", "Plan to Watch"):
        return films
    if mine == "Plan to Watch" and films == "Watching":
        return films
    return mine


def status_of(cid):
    """The status he set on a saved collection by hand, or None."""
    with _lock:
        return _load()["status"].get(str(cid or "")) or None


def _watched_when_set(cid, now) -> int:
    """How many films were watched when he set this collection's status. A
    pick from before that was kept is counted from the first look at it. A
    film unticked since lowers it, so ticking one again counts as new."""
    cid = str(cid)
    with _lock:
        data = _load()
        kept = data["status_at"].get(cid)
        if not isinstance(kept, int) or now < kept:
            data["status_at"][cid] = kept = int(now)
            _save(data)
        return kept


def set_status(ids, status) -> int:
    """Select mode's Change Status and the right-click menu's statuses, onto
    saved collections; one bump for the lot (rule 13)."""
    if status not in STATUSES:
        return 0
    with _lock:
        data = _load()
        hit = [c for c in (str(i or "") for i in ids) if c in data["saved"]]
        for cid in hit:
            data["status"][cid] = status
            # Taken again at the next look, which is the redraw below.
            data["status_at"].pop(cid, None)
        if hit:
            _save(data)
    if hit:
        _bump()
    return len(hit)


def continuing() -> list:
    """The collections on his list that he has not finished, the one he
    touched last first - Home's row, and what the banner's collection slides
    are drawn from (current_films). Films he has opened that no known
    collection holds are sent to TMDB behind the answer (`_learn`).

    **Only saved collections** - the owner, 12 December 2026: "why is the
    hobbit collection is on my home page? it is not even saved!". Until then
    a collection with one film watched came to Home whether he had saved it
    or not (the 9 December design), so watching An Unexpected Journey put The
    Hobbit Collection on Home beside Middle-earth, the franchise he had saved
    that holds it. Home is what he saved, for collections as for titles."""
    watched, opened = _film_marks()
    index = _film_collections()
    rows = {str(r["id"]): r for r in all_rows()}
    unknown = [i for i in sorted(opened, key=lambda k: opened[k], reverse=True)
               if i not in index]
    _learn_some(unknown)
    keep = saved()
    out = []
    for cid in keep:
        row = rows.get(cid)
        if row is None:
            continue
        st = state(row, watched, opened)
        # Nothing watched is still his choice: the card then shows no
        # progress, only the ring to start it (9 December 2026).
        if st["next"] is not None:
            out.append((row, st, max(_epoch(st["last"]), float(keep.get(cid) or 0))))
    # The one touched last first - opening a film or saving the collection.
    out.sort(key=lambda item: item[2], reverse=True)
    return [(row, st) for row, st, _when in out]


def current_films() -> list:
    """(collection, film, last) for every collection he is part way through: the
    film he opened last while it is still unwatched (stopped mid-film), and
    otherwise the next one. Home's banner shows these beside his saved
    titles - the owner, 9 December 2026: "if I play a movie from a
    collection make it also appear in the home page banner like other
    watchings". A collection only saved, with no film opened or watched, is
    not here: nothing of it is being watched yet."""
    watched, opened = _film_marks()
    today = time.strftime("%Y-%m-%d")
    out = []
    # **A slide per run of films, not per collection holding them.** A film
    # in its own series and two franchises (Spider-Man: Homecoming) would
    # otherwise put three slides on the banner for one evening's watching,
    # and an MCU marathon one for the MCU and one each for Iron Man, Captain
    # America and Captain Marvel. So the collections are taken furthest-in
    # first (on a tie the smaller, which is the film's own series), and one
    # whose touched films an earlier pick already holds adds no slide:
    # watching the MCU in order shows the MCU's next film; watching only the
    # Iron Man films shows Iron Man 3.
    taken, covered = [], set()
    ranked = sorted(continuing(), key=lambda rs: (-rs[1]["watched"],
                                                  len(rs[0].get("parts") or ())))
    for row, st in ranked:
        if not (st["watched"] or st["last"]):
            continue
        touched = {p.get("imdb") for p in row.get("parts") or ()
                   if p.get("imdb") in watched or p.get("imdb") in opened}
        if touched and touched <= covered:
            continue
        covered |= touched
        taken.append((row, st))
    for row, st in taken:
        parts = row.get("parts") or []
        last = max(parts, key=lambda p: opened.get(p.get("imdb"), ""), default=None)
        if (last is not None and opened.get(last.get("imdb"))
                and last.get("imdb") not in watched and released(last, today)):
            film = last
        else:
            film = parts[st["next"]]
        if film.get("imdb"):
            # `last` is the film he touched last, whose History row places
            # the slide: a next film he has never opened has no row of its own
            # and would sort behind everything, off the end of the banner.
            out.append((row, film, last or film))
    seen, unique = set(), []
    for item in out:
        if item[1]["imdb"] not in seen:
            seen.add(item[1]["imdb"])
            unique.append(item)
    return unique


def _epoch(stamp) -> float:
    """History's ISO time as seconds, 0 when there is none, so an opened
    film and a saved collection can be ordered together."""
    text = str(stamp or "").strip()
    if not text:
        return 0.0
    try:
        from datetime import datetime
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return when.timestamp()
    except Exception:
        return 0.0


# ---- TMDB, behind the page ------------------------------------------

def _queue(fn, *args):
    try:
        from . import lookup_pool
        lookup_pool.submit(fn, *args)
    except Exception:
        logs.exception("Could not queue a collection lookup")


def _get(path):
    from . import artwork
    return artwork._get_json(f"{artwork.API}{path}", 8)


def _fetch_collection(cid) -> dict:
    """/collection/{id}, with each film's IMDb id and runtime - which a
    collection's `parts` do not carry, so each film's own record is asked
    for the ones this machine does not already know."""
    raw = _get(f"/collection/{int(cid)}")
    known = {}
    for row in all_rows():
        for part in row.get("parts") or []:
            if part.get("imdb"):
                known[part["tmdb"]] = part
    parts = []
    for p in raw.get("parts") or []:
        if p.get("adult") or not p.get("release_date"):
            continue
        have = known.get(p.get("id")) or {}
        imdb, runtime = have.get("imdb", ""), have.get("runtime", 0)
        if not imdb:
            try:
                film = _get(f"/movie/{int(p['id'])}")
                imdb = str(film.get("imdb_id") or "")
                runtime = int(film.get("runtime") or 0)
            except Exception:
                pass
        parts.append({"tmdb": int(p["id"]), "title": str(p.get("title") or ""),
                      "date": str(p["release_date"]),
                      "poster": str(p.get("poster_path") or ""),
                      "imdb": imdb, "runtime": runtime,
                      "genres": genre_names(p.get("genre_ids") or []),
                      "rating": round(float(p.get("vote_average") or 0), 1),
                      "votes": int(p.get("vote_count") or 0)})
    parts.sort(key=lambda x: x["date"])
    old = _seed().get(str(cid)) or {}
    return {"id": int(cid), "name": str(raw.get("name") or old.get("name") or ""),
            "poster": str(raw.get("poster_path") or old.get("poster") or ""),
            "backdrop": str(raw.get("backdrop_path") or old.get("backdrop") or ""),
            "votes": int(old.get("votes") or 0), "parts": parts,
            "fetched_at": _now()}


def _store(row) -> bool:
    """Keep a fetched collection; True when its films changed."""
    if is_franchise(row.get("id")):
        return False
    with _lock:
        data = _load()
        key = str(row["id"])
        before = data["collections"].get(key) or _seed().get(key) or {}
        if not row.get("votes"):
            row["votes"] = int(before.get("votes") or 0)
        changed = ([p.get("tmdb") for p in before.get("parts") or []]
                   != [p.get("tmdb") for p in row["parts"]])
        data["collections"][key] = row
        _save(data)
    return changed


def _bump():
    try:
        from . import changes
        changes.bump()
    except Exception:
        pass


def _refresh_worker(cid):
    try:
        row = _fetch_collection(cid)
        if len(row["parts"]) >= 1 and _store(row):
            logs.info(f"collections: {short_name(row['name'])} now lists "
                      f"{len(row['parts'])} films")
            _bump()
    except Exception as error:
        logs.info(f"collections: refresh of {cid} failed ({type(error).__name__})")


def _refresh_franchise(cid):
    """A franchise opened with an old copy: its films' own records again -
    only those not out yet or missing an IMDb id or a runtime, which is
    where a date moves, a poster arrives or an id is filed. Its order and
    its films stay the seed's (see the module docstring)."""
    try:
        row = _seed().get(str(cid))
        if row is None:
            return
        with _lock:
            fresh = dict(_load()["franchise_films"])
        today = time.strftime("%Y-%m-%d")
        changed = 0
        for part in _franchise_row(row, fresh)["parts"]:
            if released(part, today) and part.get("imdb") and part.get("runtime"):
                continue
            try:
                film = _get(f"/movie/{int(part['tmdb'])}")
            except Exception:
                continue
            new = {"title": str(film.get("title") or part["title"]),
                   "date": str(film.get("release_date") or part["date"]),
                   "poster": str(film.get("poster_path") or part["poster"]),
                   "imdb": str(film.get("imdb_id") or part["imdb"]),
                   "runtime": int(film.get("runtime") or part["runtime"] or 0),
                   "fetched_at": _now()}
            if any(new[k] != part.get(k) for k in new if k != "fetched_at"):
                changed += 1
            fresh[str(part["tmdb"])] = new
        # Every film stamped, the ones that needed nothing included, so the
        # franchise reads as fresh for REFRESH_S.
        for part in row["parts"]:
            fresh.setdefault(str(part["tmdb"]), {})["fetched_at"] = _now()
        with _lock:
            data = _load()
            data["franchise_films"].update(fresh)
            _save(data)
        if changed:
            logs.info(f"collections: {row['name']} - {changed} film(s) updated")
            _bump()
    except Exception as error:
        logs.info(f"collections: refresh of {cid} failed ({type(error).__name__})")


def _learn_some(imdbs):
    now = _now()
    with _lock:
        films = _load()["films"]
    sent = 0
    for imdb in imdbs:
        if sent >= LEARN_PER_DRAW:
            break
        if imdb in _learning:
            continue
        answer = films.get(imdb)
        if isinstance(answer, list) and len(answer) > 1 and not answer[0] \
                and now - float(answer[1] or 0) < NONE_TTL_S:
            continue
        _learning.add(imdb)
        sent += 1
        _queue(_learn_worker, imdb)


def _learn_worker(imdb):
    """Which collection a film he opened belongs to: TMDB's find, then the
    film's record. The answer is remembered either way."""
    cid = 0
    try:
        found = _get(f"/find/{imdb}?external_source=imdb_id")
        hits = found.get("movie_results") or []
        if hits:
            film = _get(f"/movie/{int(hits[0]['id'])}")
            cid = int((film.get("belongs_to_collection") or {}).get("id") or 0)
    except Exception as error:
        logs.info(f"collections: lookup of {imdb} failed ({type(error).__name__})")
        return
    with _lock:
        data = _load()
        data["films"][imdb] = [cid, _now()]
        _save(data)
    if not cid:
        return
    known = str(cid) in _seed() or str(cid) in _load()["collections"]
    if not known:
        try:
            row = _fetch_collection(cid)
            if len(row["parts"]) < 2:
                return
            _store(row)
            logs.info(f"collections: learned {short_name(row['name'])} from {imdb}")
        except Exception as error:
            logs.info(f"collections: fetch of {cid} failed ({type(error).__name__})")
            return
    _bump()
