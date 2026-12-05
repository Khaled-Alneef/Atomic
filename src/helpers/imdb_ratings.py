"""IMDb's own per-episode ratings, from IMDb's published datasets.

The owner's ask, 5 December 2026: show the IMDb rating for every episode
beside (to the left of) TMDB's, on the title page's list and the
player's episode panel.

## Why the datasets, and not anything else

Measured from this machine that day:

- **IMDb's GraphQL answers 403** on all three hosts the site itself uses
  (caching.graphql.imdb.com, graphql.imdb.com, api.graphql.imdb.com).
  The site is not an option.
- **Cinemeta's `rating` is not IMDb's rating today.** Over Breaking Bad's
  62 episodes Cinemeta rated, **0** agreed with IMDb's current number
  within 0.1 (the pilot: Cinemeta 7.7, IMDb 9.1); over Bleach's 366,
  23 did. Whatever Cinemeta carries is an old snapshot, and it rates no
  anime at all (helpers/ratings has the table). So it is not used for
  this column.
- **IMDb's non-commercial datasets answer keyless**:
  `title.ratings.tsv.gz` (8.8MB) and `title.episode.tsv.gz` (55.8MB) at
  datasets.imdbws.com, refreshed daily, downloaded here in 0.3s and
  2.0s. That is the source.

## The index, and why it is built in a child process

The two files join into one SQLite table of rated episodes - 884,806
rows, 26MB - plus every (series, season)'s episode count, 433,960 rows.
A season's lookup is one indexed query, ~0.5ms, no socket.

Building it is pure-Python parsing of ten million lines. The first
version (text mode, float() per row) took **120s**; reading bytes,
looking each episode's id up in a dict of the ratings' raw bytes, and
converting only the 900k rows that survive took it to **7.6s**, plus
**4.4s** for the season counts - measured 5 December 2026 on 3.13.
Twelve seconds of a thread holding the GIL in the window's process would
stall every frame behind it (CLAUDE.md rule 7), so it runs in a second
copy of the app (`--imdb-index`, main.py, the mpv host's pattern) at
below-normal priority, which ends itself if the app goes first. Once a
week; a stale index keeps answering while its replacement builds.

## Numbering: one season layout must match before anything is printed

Cinemeta's series ids are IMDb's, and its seasons are usually IMDb's
too - per-season episode counts matched exactly on 9 of 11 real titles
(JJK, Breaking Bad, Attack on Titan, Frieren, Bleach's 16 seasons,
Reacher, Solo Leveling, Brooklyn Nine-Nine, Silicon Valley). Two did not:

    One Piece      IMDb: one season of 1,180   Cinemeta: 23 seasons
    Demon Slayer   IMDb: 26 / 18 / 11 / 8      Cinemeta: 26 / 7 / 11 / 11 / 8

Demon Slayer is the dangerous shape: Cinemeta's season 3 (Entertainment
District) and IMDb's season 3 (Swordsmith Village) both hold 11
episodes, so a count check on the season alone would print the wrong
arc's ratings and look entirely right. The rule here is therefore that
**the season on screen must start, counted in episodes from the first,
exactly where one of IMDb's seasons starts** - then its episodes are
read forward from there by position. That covers both shapes measured:
the same layout (the nine above: every start agrees, and episode N is
episode N), and his Black Clover, where Cinemeta's season 1 is all 170
episodes and IMDb's are 51 / 51 / 52 / 16, so Cinemeta's season 2 (the
2026 series, 26 episodes) starts at 170 - IMDb's season 5. Demon Slayer
keeps seasons 1, 2 (the first 7 of IMDb's 18), 4 and 5; its season 3
starts at 33, inside IMDb's season 2, and answers nothing, as does every
One Piece season after the first (episode 8 is no season start of
IMDb's one). Anything refused prints TMDB's number alone.

Fails soft to {} everywhere: no index yet, a failed download, a title
IMDb does not carry. A missing rating is a row without one.
"""

import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
import zlib
from pathlib import Path

from . import logs, net, storage

BASE_URL = "https://datasets.imdbws.com/"
RATINGS_FILE = "title.ratings.tsv.gz"
EPISODES_FILE = "title.episode.tsv.gz"

INDEX_NAME = "imdb_index.db"
_SCHEMA = 1

# IMDb refreshes the files daily; a rating moves by a tenth over months.
TTL_SECONDS = 7 * 24 * 3600
# A failed build (no network, a refused host) is tried again this soon,
# not on every list that draws.
RETRY_AFTER_S = 3600

# Measured 55.8MB and 8.8MB on 5 December 2026. A cap well above that,
# so the files can grow for years, and below "an endless body".
MAX_DOWNLOAD_BYTES = 400_000_000
DOWNLOAD_BUDGET_S = 600
# The whole child, download and build: 2.3s + 12s measured, so this is
# room for a slow line, not a target.
BUILD_TIMEOUT_S = 900

FLAG = "--imdb-index"

_lock = threading.Lock()
_building = False
_failed_at = 0.0
_waiters = []
_cache = {}             # imdb id -> (index mtime, {season: {...}}, counts)


def index_path() -> Path:
    return Path(storage.DATA_DIR) / INDEX_NAME


def _index_mtime():
    try:
        return index_path().stat().st_mtime
    except OSError:
        return None


def available() -> bool:
    """Whether an index is on disk to answer from (fresh or not)."""
    return _index_mtime() is not None


def ensure(on_ready=None) -> bool:
    """Make sure an index exists and is fresh; True if one answers now.

    With none on disk, `on_ready` is called (from the build's thread,
    with no arguments) once one has been built - the caller's way to
    redraw. A stale one answers at once and is replaced behind it, so no
    callback is kept. Never blocks and never opens a socket here."""
    global _building
    stamp = _index_mtime()
    fresh = stamp is not None and (time.time() - stamp) < TTL_SECONDS
    with _lock:
        if stamp is None and on_ready is not None:
            _waiters.append(on_ready)
        if fresh or _building:
            return stamp is not None
        if time.time() - _failed_at < RETRY_AFTER_S:
            return stamp is not None
        _building = True
    threading.Thread(target=_build_in_child, daemon=True,
                     name="imdb-index").start()
    return stamp is not None


def _child_command():
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        # main.py, never sys.argv[0] - mpv_proxy._spawn has why: from a
        # harness argv[0] is the harness, which would then run itself.
        command.append(str(Path(__file__).resolve().parent.parent / "main.py"))
    return command + [FLAG, str(index_path()), str(os.getpid())]


def _build_in_child():
    """Run the build as a second process and wait for it. Never raises."""
    global _building, _failed_at
    ok = False
    started = time.monotonic()
    try:
        # CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS: it competes
        # with nothing the owner is watching.
        flags = (0x08000000 | 0x00004000) if os.name == "nt" else 0
        done = subprocess.run(_child_command(), creationflags=flags,
                              stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE,
                              timeout=BUILD_TIMEOUT_S)
        ok = done.returncode == 0 and available()
        tail = (done.stderr or b"").decode("utf-8", "replace").strip()
        if ok:
            logs.info(f"imdb index: built in {time.monotonic() - started:.1f}s"
                      f" - {tail[-200:]}")
        else:
            logs.warning(f"imdb index: build failed (exit {done.returncode})"
                         f" - {tail[-400:]}")
    except Exception as error:
        logs.warning(f"imdb index: could not run the build: {error}")
    with _lock:
        _building = False
        if not ok:
            _failed_at = time.time()
        waiters = list(_waiters) if ok else []
        if ok:
            _waiters.clear()
            _cache.clear()
    for callback in waiters:
        try:
            callback()
        except Exception:
            pass                        # a page that went while we built


def _season_episodes(videos):
    """{season: [episode numbers]} out of Cinemeta's rows, seasons > 0."""
    out = {}
    for video in videos or []:
        try:
            season = int(video.get("season") or 0)
            number = int(video.get("number") or video.get("episode") or 0)
        except (AttributeError, TypeError, ValueError):
            continue
        if season > 0 and number > 0:
            out.setdefault(season, []).append(number)
    return out


def _series(imdb_id):
    """(ratings {season: {episode: rating}}, counts {season: n}) for one
    series out of the index, cached per index file. None with no index."""
    stamp = _index_mtime()
    if stamp is None:
        return None
    cached = _cache.get(imdb_id)
    if cached and cached[0] == stamp:
        return cached[1], cached[2]
    try:
        parent = int(str(imdb_id).strip()[2:])
    except ValueError:
        return {}, {}
    uri = index_path().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=2)
    try:
        rated = {}
        for season, episode, rating in db.execute(
                "SELECT season, episode, rating FROM ep WHERE parent=?",
                (parent,)):
            rated.setdefault(season, {})[episode] = rating / 10
        counts = dict(db.execute(
            "SELECT season, n FROM seasons WHERE parent=?", (parent,)))
    finally:
        db.close()
    _cache[imdb_id] = (stamp, rated, counts)
    return rated, counts


def season_ratings(imdb_id, season, videos) -> dict:
    """IMDb's rating for each episode of one Cinemeta season,
    `{number: 8.2}` - or {} when there is no index yet, IMDb has none,
    or the two disagree about where this season starts (module
    docstring). `videos` is Cinemeta's whole `videos` list.

    Safe on the UI thread: a file stat, and on a new series one indexed
    SQLite read (~0.5ms). Never a socket."""
    try:
        imdb_id = str(imdb_id or "").strip()
        season = int(season or 0)
        if not imdb_id.startswith("tt") or season <= 0:
            return {}
        found = _series(imdb_id)
        if not found:
            return {}
        rated, counts = found
        ours = _season_episodes(videos)
        numbers = ours.get(season) or []
        if not numbers or not counts:
            return {}
        # Where this season starts, counted in episodes from the first:
        # Cinemeta's side, and every season start IMDb has.
        start = sum(len(ours[earlier]) for earlier in ours if earlier < season)
        starts, total = {}, 0
        for number in sorted(counts):
            starts[total] = number
            total += counts[number]
        if start not in starts:
            return {}
        # Walk forward from the IMDb season this one starts on. Usually
        # that is the same season and episode N is episode N; on Black
        # Clover one Cinemeta season of 170 is IMDb's four, so episode 52
        # is IMDb's S02E01.
        layout = sorted(counts)
        first = layout.index(starts[start])
        out = {}
        for number in numbers:
            position, index = number, first
            while index < len(layout) and position > counts[layout[index]]:
                position -= counts[layout[index]]
                index += 1
            if index >= len(layout):
                continue
            score = (rated.get(layout[index]) or {}).get(position)
            if score:
                out[number] = score
        return out
    except Exception:
        logs.exception("imdb season ratings failed")
        return {}


# ---------------------------------------------------------------------------
# The child: download both files and write the index. Runs in its own
# process (main.py's --imdb-index branch), so it imports nothing of Qt's.
# ---------------------------------------------------------------------------

def _parent_alive(pid):
    """False once the app that started us has gone - then the build is
    for nobody, and a process left holding Atomic.exe open would stop the
    next build from replacing it (CLAUDE.md rule 6)."""
    if os.name != "nt" or not pid:
        return True
    import ctypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, 0, int(pid))      # SYNCHRONIZE
    if not handle:
        return False
    try:
        return kernel.WaitForSingleObject(handle, 0) != 0     # 0 = exited
    finally:
        kernel.CloseHandle(handle)


class _ParentGone(Exception):
    pass


def _download(name, target, parent):
    """One dataset file to disk, bounded by size and wall clock - the
    same bounds net.read_bytes gives, streamed to a file because 56MB
    has no business in memory twice."""
    deadline = net.deadline_in(DOWNLOAD_BUDGET_S)
    request = urllib.request.Request(
        BASE_URL + name, headers={"User-Agent": "Atomic"})
    total = 0
    with net.urlopen(request, timeout=30) as resp, open(target, "wb") as out:
        while True:
            chunk = resp.read1(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                raise ValueError(f"{name} over the size cap")
            if time.monotonic() > deadline:
                raise TimeoutError(f"{name} over the time budget")
            if total % (32 << 20) < len(chunk) and not _parent_alive(parent):
                raise _ParentGone()
    return total


def _blocks(path):
    """The file's lines in blocks of a few MB, as bytes, header dropped.
    zlib directly rather than gzip.open: per-line text decoding was most
    of the first version's 120s."""
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    rest = b""
    first = True
    with open(path, "rb") as handle:
        while True:
            raw = handle.read(1 << 22)
            if not raw:
                break
            chunk = rest + decoder.decompress(raw)
            cut = chunk.rfind(b"\n") + 1
            rest = chunk[cut:]
            lines = chunk[:cut].split(b"\n")
            lines.pop()
            if first:
                lines = lines[1:]
                first = False
            yield lines
    tail = rest + decoder.flush()
    if tail.strip():
        yield [line for line in tail.split(b"\n") if line]


def build_main(target, parent_pid) -> int:
    """The child's whole job. Exit code 0 with the index in place, or
    non-zero with a line on stderr for the parent's log."""
    started = time.monotonic()
    target = Path(target)
    work = target.with_name(target.name + ".build")
    work.mkdir(parents=True, exist_ok=True)
    ratings_gz = work / RATINGS_FILE
    episodes_gz = work / EPISODES_FILE
    temp_db = work / INDEX_NAME
    try:
        sizes = (_download(RATINGS_FILE, ratings_gz, parent_pid),
                 _download(EPISODES_FILE, episodes_gz, parent_pid))
        fetched = time.monotonic() - started

        # **A merge, not a lookup table.** Both files are sorted by id as
        # bytes (measured 5 December 2026: 0 inversions over 1,739,383 and
        # 10,091,850 lines), so the two are walked side by side. The first
        # version held every rating in a dict and peaked at 631MB of
        # private memory; this holds one line of each. An out-of-order id
        # stops the build rather than silently dropping ratings - the old
        # index, if any, keeps answering.
        def rating_lines():
            previous = b""
            for block in _blocks(ratings_gz):
                for line in block:
                    key, _, value = line.partition(b"\t")
                    if key < previous:
                        raise ValueError("ratings file is not sorted by id")
                    previous = key
                    yield key, value
            yield None, None

        if temp_db.exists():
            temp_db.unlink()
        db = sqlite3.connect(str(temp_db))
        ratings_iter = rating_lines()
        try:
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            db.execute("CREATE TABLE ep (parent INTEGER, season INTEGER,"
                       " episode INTEGER, rating INTEGER, votes INTEGER)")
            db.execute("CREATE TABLE seasons (parent INTEGER,"
                       " season INTEGER, n INTEGER)")
            db.execute("CREATE TABLE meta (k TEXT, v TEXT)")

            missing = b"\\N"
            rows, counts, written = [], {}, 0
            rated_key, rated_value = next(ratings_iter)
            previous = b""
            for index, block in enumerate(_blocks(episodes_gz)):
                if index % 16 == 0 and not _parent_alive(parent_pid):
                    raise _ParentGone()
                for line in block:
                    first_tab = line.find(b"\t")
                    last_tab = line.rfind(b"\t")
                    key = line[first_tab + 1:last_tab]    # b"parent\tseason"
                    counts[key] = counts.get(key, 0) + 1
                    episode_id = line[:first_tab]
                    if episode_id < previous:
                        raise ValueError("episode file is not sorted by id")
                    previous = episode_id
                    while rated_key is not None and rated_key < episode_id:
                        rated_key, rated_value = next(ratings_iter)
                    if rated_key != episode_id:
                        continue
                    _, parent, season, episode = line.split(b"\t")
                    if season == missing or episode == missing:
                        continue
                    # Converted only for the ~900k rows that survive: a
                    # float() per rating was 13s of the first version.
                    score, _, votes = rated_value.partition(b"\t")
                    whole, _, tenth = score.partition(b".")
                    rows.append((int(parent[2:]), int(season), int(episode),
                                 int(whole) * 10 + int(tenth or b"0"),
                                 int(votes)))
                # Written a block at a time, never held whole: the list of
                # 900k tuples was most of what was left at 406MB.
                if rows:
                    db.executemany("INSERT INTO ep VALUES (?,?,?,?,?)", rows)
                    written += len(rows)
                    rows = []

            season_rows = []
            for key, n in counts.items():
                parent, _, season = key.partition(b"\t")
                if season == missing or not parent.startswith(b"tt"):
                    continue
                season_rows.append((int(parent[2:]), int(season), n))
            counts = None
            db.executemany("INSERT INTO seasons VALUES (?,?,?)", season_rows)
            db.execute("CREATE INDEX ep_parent ON ep (parent)")
            db.execute("CREATE INDEX seasons_parent ON seasons (parent)")
            db.executemany("INSERT INTO meta VALUES (?,?)",
                           [("schema", str(_SCHEMA)),
                            ("built", str(time.time()))])
            db.commit()
        finally:
            # The ratings reader is suspended inside its open file when
            # the episodes run out; closed here, or Windows refuses to
            # delete the download (the .build folder was left, measured).
            ratings_iter.close()
            db.close()

        # A reader holds the file only for the length of one query, so a
        # refused replace is a moment, not a lock.
        for attempt in range(40):
            try:
                os.replace(temp_db, target)
                break
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)
        sys.stderr.write(
            f"{written} episodes, {len(season_rows)} seasons,"
            f" downloads {sum(sizes) / 1e6:.1f}MB in {fetched:.1f}s,"
            f" total {time.monotonic() - started:.1f}s\n")
        return 0
    except _ParentGone:
        sys.stderr.write("the app closed; build abandoned\n")
        return 3
    except Exception as error:
        sys.stderr.write(f"{type(error).__name__}: {error}\n")
        return 1
    finally:
        for leftover in (ratings_gz, episodes_gz, temp_db):
            try:
                leftover.unlink()
            except OSError:
                pass
        try:
            work.rmdir()
        except OSError:
            pass
