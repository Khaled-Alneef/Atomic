"""A saved title is marked Completed by itself the moment it is finished.

The owner, 10 December 2026: *"also add when a watchable or readable is
finished make it mark it as completed automatically!"*.

Every tick in the app - the player at its watched threshold, the reader at
a chapter's end, the details page's list, the collection page - goes
through `history.set_watched`, so that one function hands each tick here
(`note_marks`) and nothing else needs to know. The check runs on the
lookup pool, never on the thread that ticked.

**What "finished" means, per kind, and why it is no looser:**

- **A film**: it is watched - the player ticks a film at 80% of its
  runtime (player_watch_threshold_patch.FILM_WATCHED_FRACTION; the owner,
  11 December 2026: "when a movie is 80% watched make it marked as
  complete"). That is the whole of a film.
- **A series or an anime**: the newest aired episode (season 1 up; season
  0 is specials) is ticked *and* Cinemeta files the show as **Ended**. A
  show still airing is never finished, only caught up - marking it
  Completed would bury it at the bottom of his lists while new episodes
  arrive. Read from the meta already on disk (`stremio.cached_meta`):
  measured on his data, 400 of the 1,002 stored series metas carry a
  status, 326 Ended and 74 Continuing (11 December 2026: all 1,002, 716
  Ended, 284 Continuing, 2 Upcoming). No status, no verdict. And no
  episode dated after today may be on the list - "if there are no more
  episodes coming", his words. A meta that says otherwise and is older
  than stremio.EPISODE_LIST_REFRESH_S is fetched again before the answer
  is no, since a show can end after its list was written.
- **Readings are never completed by themselves.** The owner, 11 December
  2026: "do not do it for manga and reading stuff, because it is hard to
  know if there is more chapters coming or not". The first version asked
  MangaDex's publication status at the newest chapter; it is gone at his
  word, and `mangadex.publication_status` has no caller now.

**And a save starts at Plan to Watch / Plan to Read** (the same day: "when
something added to list it should be always on Plan to Watch mode, until the
user start watching it by playing any ep or ch"). details.save_to_library
writes it; `note_started` - the player opening, a reader opening a chapter -
moves a Plan to row on to Watching or Reading, and touches no other status.

Only a saved entry has a status, so an unsaved title is left alone, and an
entry already Completed is not written again. The write is storage.
update_entry plus changes.bump (CLAUDE.md rule 13), and a log line names
what was completed and why.
"""

import time

from . import logs

READ_FILE = "tracker.json"
WATCH_FILE = "series.json"
COMPLETED = "Completed"


def note_marks(entry, marks):
    """history.set_watched's hand-off: ticks just written. Never raises."""
    try:
        if not marks:
            return
        from . import lookup_pool
        lookup_pool.submit(_check, dict(entry or {}), list(marks))
    except Exception:
        logs.exception("Could not queue the finished-title check")


def _saved_row(entry):
    """(file, saved entry) for this title, or (None, None)."""
    from . import history, storage
    want_id = str(entry.get("id") or entry.get("entry_id") or "")
    key = history.title_key(entry)
    imdb = str(entry.get("imdb_id") or "")
    for name in (WATCH_FILE, READ_FILE):
        rows = [r for r in storage.load(name, []) or [] if isinstance(r, dict)]
        for row in rows:
            if want_id and str(row.get("id") or "") == want_id:
                return name, row
        for row in rows:
            if imdb and str(row.get("imdb_id") or "") == imdb:
                return name, row
            if history.title_key(row) == key and \
                    str(row.get("type") or "") == str(entry.get("type") or ""):
                return name, row
    return None, None


def _check(entry, marks):
    try:
        name, row = _saved_row(entry)
        if row is None or not row.get("id"):
            return
        if str(row.get("status") or "").strip().lower() == "completed":
            return
        kind = str(row.get("type") or entry.get("type") or "").strip().lower()
        why = ""
        if kind in ("movie", "movies"):
            why = _film_finished(marks)
        elif kind in ("series", "anime"):
            why = _show_finished(row, entry)
        if why:
            _complete(name, row, why)
    except Exception:
        logs.exception("The finished-title check failed")


def _film_finished(marks) -> str:
    from . import history
    return "the film is watched" if history.FILM_KEY in marks else ""


def _last_aired(meta):
    """(the newest aired (season, episode) of season 1 up or None, whether
    any episode is dated after today)."""
    today = time.strftime("%Y-%m-%d")
    last, coming = None, False
    for video in (meta or {}).get("videos") or []:
        try:
            season = int(video.get("season") or 0)
            episode = int(video.get("episode") or video.get("number") or 0)
        except (TypeError, ValueError):
            continue
        if season < 1 or episode < 1:
            continue
        aired = str(video.get("released") or video.get("firstAired") or "")[:10]
        # No date because nobody has announced one (stremio.
        # _undate_unconfirmed) is still to come, not already out.
        if video.get("unconfirmed") or (aired and aired > today):
            coming = True
            continue
        if last is None or (season, episode) > last:
            last = (season, episode)
    return last, coming


def _show_finished(row, entry) -> str:
    from . import history, stremio
    imdb = str(row.get("imdb_id") or entry.get("imdb_id") or "")
    if not imdb.startswith("tt"):
        return ""
    meta = stremio.cached_meta(imdb) or stremio.fetch_meta_cached(imdb, "series") or {}
    watched = history.watched_keys(entry) | history.watched_keys(row)

    def verdict(meta):
        last, coming = _last_aired(meta)
        if last is None or history.episode_key(*last) not in watched:
            return None, last
        ended = str(meta.get("status") or "").strip().lower() == "ended"
        return (ended and not coming), last

    done, last = verdict(meta)
    if done is None:
        return ""
    if not done:
        # Caught up on a list that may be stale: ask Cinemeta once more.
        age = stremio.meta_age_s(imdb, "series")
        if age is None or age < stremio.EPISODE_LIST_REFRESH_S:
            return ""
        stremio.refresh_meta(imdb, "series")
        done, last = verdict(stremio.cached_meta(imdb) or {})
        if not done:
            return ""
    return (f"S{last[0]:02d}E{last[1]:02d} is the last episode, the show has "
            f"ended and nothing more is dated")


def _complete(name, row, why):
    from . import changes, storage
    if storage.update_entry(name, row["id"], {"status": COMPLETED,
                                               "updated_at": storage.now_iso()}):
        logs.info(f"auto-completed: {row.get('title')!r} - {why}")
        changes.bump()


# The status a play moves a saved title on from, and to.
STARTED = {"plan to watch": "Watching", "plan to read": "Reading"}


def note_started(entry):
    """The player opened this title, or a reader opened one of its
    chapters: a saved row still at Plan to Watch / Plan to Read moves to
    Watching / Reading. No other status is touched - a Completed title
    played again stays Completed, an On Hold one stays where he put it.
    On a thread of its own (a file read and one write, off the UI thread
    the player opens on), so it is not queued behind the lookup pool's
    backfill. Never raises."""
    try:
        import threading
        threading.Thread(target=_start, args=(dict(entry or {}),),
                         name="atomic-started", daemon=True).start()
    except Exception:
        logs.exception("Could not queue the started-title check")


def _start(entry):
    try:
        from . import changes, storage
        name, row = _saved_row(entry)
        if row is None or not row.get("id"):
            return
        status = STARTED.get(str(row.get("status") or "").strip().lower())
        if not status:
            return
        if storage.update_entry(name, row["id"], {"status": status,
                                                   "updated_at": storage.now_iso()}):
            logs.info(f"started: {row.get('title')!r} - {row.get('status')} -> {status}")
            changes.bump()
    except Exception:
        logs.exception("The started-title check failed")
