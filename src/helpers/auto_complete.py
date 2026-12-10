"""A saved title is marked Completed by itself the moment it is finished.

The owner, 10 December 2026: *"also add when a watchable or readable is
finished make it mark it as completed automatically!"*.

Every tick in the app - the player at its watched threshold, the reader at
a chapter's end, the details page's list, the collection page - goes
through `history.set_watched`, so that one function hands each tick here
(`note_marks`) and nothing else needs to know. The check runs on the
lookup pool, never on the thread that ticked.

**What "finished" means, per kind, and why it is no looser:**

- **A film**: it is watched. That is the whole of a film.
- **A series or an anime**: the newest aired episode (season 1 up; season
  0 is specials) is ticked *and* Cinemeta files the show as **Ended**. A
  show still airing is never finished, only caught up - marking it
  Completed would bury it at the bottom of his lists while new episodes
  arrive. Read from the meta already on disk (`stremio.cached_meta`):
  measured on his data, 400 of the 1,002 stored series metas carry a
  status, 326 Ended and 74 Continuing. No status, no verdict.
- **Manga, manhwa, manhua**: the newest chapter on the stored list is
  ticked *and* MangaDex says the publication is `completed`. The sites he
  reads from print no status at all, and MangaDex's title match is the
  strict one the schedule already trusts (0.85, `mangadex._search`). Not
  found, or anything but completed, and nothing changes.
- **Novels are not asked**: MangaDex holds comics, and would answer for a
  manga of the same name (the reason novels are not asked for genres
  either - integrations.md, "The banner names the latest chapter").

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
        elif kind in ("manga", "manhwa", "manhua"):
            why = _reading_finished(row, marks)
        if why:
            _complete(name, row, why)
    except Exception:
        logs.exception("The finished-title check failed")


def _film_finished(marks) -> str:
    from . import history
    return "the film is watched" if history.FILM_KEY in marks else ""


def _show_finished(row, entry) -> str:
    from . import history, stremio
    imdb = str(row.get("imdb_id") or entry.get("imdb_id") or "")
    if not imdb.startswith("tt"):
        return ""
    meta = stremio.cached_meta(imdb) or {}
    if str(meta.get("status") or "").strip().lower() != "ended":
        return ""
    today = time.strftime("%Y-%m-%d")
    last = None
    for video in meta.get("videos") or []:
        try:
            season = int(video.get("season") or 0)
            episode = int(video.get("episode") or video.get("number") or 0)
        except (TypeError, ValueError):
            continue
        aired = str(video.get("released") or video.get("firstAired") or "")[:10]
        if season < 1 or episode < 1 or (aired and aired > today):
            continue
        if last is None or (season, episode) > last:
            last = (season, episode)
    if last is None:
        return ""
    watched = history.watched_keys(entry) | history.watched_keys(row)
    if history.episode_key(*last) not in watched:
        return ""
    return f"S{last[0]:02d}E{last[1]:02d} is the last episode and the show has ended"


def _reading_finished(row, marks) -> str:
    from . import chapter_source, mangadex
    read = []
    for mark in marks:
        if str(mark).startswith("c"):
            try:
                read.append(float(str(mark)[1:]))
            except ValueError:
                continue
    if not read:
        return ""
    latest = chapter_source.latest_number(row)
    if latest is None or max(read) < latest:
        return ""
    status = mangadex.publication_status(str(row.get("title") or ""))
    if status != "completed":
        return ""
    return f"chapter {max(read):g} is the last and MangaDex lists it completed"


def _complete(name, row, why):
    from . import changes, storage
    if storage.update_entry(name, row["id"], {"status": COMPLETED,
                                               "updated_at": storage.now_iso()}):
        logs.info(f"auto-completed: {row.get('title')!r} - {why}")
        changes.bump()
