"""A subtitle he downloads in his browser, taken into the player.

**The owner, 29 December 2026**: "find me a site that has the arabic
Subtitles for the ep I am watching", then "Build it": pressing a SubDL row
that is refused opens its page, and Atomic loads the zip he downloads.
SubDL allows 300 downloads a day to one internet address without a paid
plan (subdl.com/api-doc) and then answers 429 until midnight UTC. Its web
pages stand behind a bot check, so nothing here reads them: he presses
Download himself, and this only watches the Downloads folder.

A file is taken when it is new since the press, whole, came from subdl.com
(Windows keeps the address beside a downloaded file; a browser that keeps
none is trusted), is Arabic and does not name another episode.

**It goes to the Recycle Bin when the episode is watched** (30 December 2026:
"why is it not deleted after watched?", "still did not delete it locally").
It was left in Downloads as his own file, and his Recycle Bin showed him
deleting each by hand, the last one 7s after it loaded. Only a file taken in
here goes, with its second copies ("... (1).zip"), and only while it is still
the file that was taken."""
import io
import os
import re
import threading
import time
import urllib.parse
import zipfile

from . import logs, storage, subtitles

WAIT_S = 600            # how long after the press a download is waited for
POLL_S = 0.5
_FILE_ID_RE = re.compile(r"/subtitle/(\d+-\d+)")


def folder() -> str:
    from PyQt6.QtCore import QStandardPaths
    return QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DownloadLocation)


def snapshot(where) -> dict:
    """{path: (modified, size)} of the subtitle-like files there."""
    found = {}
    try:
        with os.scandir(where) as entries:
            for item in entries:
                if item.name.lower().endswith(subtitles.FILE_EXTENSIONS):
                    try:
                        # os.stat: a DirEntry's own size on Windows can be
                        # the one from before the file was finished.
                        stat = os.stat(item.path)
                    except OSError:
                        continue
                    found[item.path] = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        pass
    return found


def _origin(path) -> str:
    """The addresses Windows wrote beside a download, or ""."""
    try:
        with open(path + ":Zone.Identifier", encoding="utf-8",
                  errors="replace") as handle:
            return "\n".join(line.split("=", 1)[1].strip()
                             for line in handle.read(8192).splitlines()
                             if line.startswith(("HostUrl=", "ReferrerUrl=")))
    except OSError:
        return ""


def _from_elsewhere(origin) -> bool:
    hosts = [urllib.parse.urlsplit(u).hostname or "" for u in origin.split("\n")
             if u.startswith("http")]
    return bool(hosts) and not any(
        h == "subdl.com" or h.endswith(".subdl.com") for h in hosts)


def _file_id(address) -> str:
    match = _FILE_ID_RE.search(address or "")
    return match.group(1) if match else ""


# {kept name (subtitles._shelf): [{path, mark, due}]}: on disk, because an
# episode is often finished in a later sitting than the one it was fetched in.
TAKEN_FILE = "subtitle_downloads.json"
_LOCK = threading.RLock()


def _taken() -> dict:
    found = storage.load(TAKEN_FILE, {})
    return found if isinstance(found, dict) else {}


def _mark(path):
    try:
        stat = os.stat(path)
        return [stat.st_mtime_ns, stat.st_size]
    except OSError:
        return None


def _holds_several(path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return sum(n.lower().endswith(subtitles.FILE_EXTENSIONS[:5])
                       for n in archive.namelist()) > 1
    except Exception:
        return False


def _note_taken(row, path):
    """Remember a file taken in, so it can go when the episode is watched."""
    try:
        if not row.get("want") and _holds_several(path):
            return      # a season's zip on one episode's row: the rest is his
        name = subtitles._shelf(row["url"]).name
        with _LOCK:
            taken = _taken()
            files = [f for f in taken.get(name, ()) if f.get("path") != path]
            taken[name] = files + [{"path": path, "mark": _mark(path)}]
            storage.save(TAKEN_FILE, taken)
        subtitles._write_owners()
        if name in subtitles._FINISHED:     # opened past its watched mark
            let_go([name])
    except Exception:
        logs.exception("Noting a downloaded subtitle failed")


def _copies(path, mark):
    """The same download saved twice: same address, same size."""
    number = _file_id(_origin(path))
    return [p for p, m in snapshot(os.path.dirname(path)).items()
            if number and p != path and m[1] == mark[1]
            and _file_id(_origin(p)) == number]


def _recycle(path) -> bool:
    from PyQt6.QtCore import QFile
    done = QFile.moveToTrash(path)
    return bool(done[0] if isinstance(done, tuple) else done)


def let_go(names, wait=False):
    """The episode of these kept names is watched. Marked on disk first, so a
    file in use, or Atomic closed right after, is seen to the next time."""
    with _LOCK:
        taken = _taken()
        changed = False
        for name in names:
            for file in taken.get(name, ()):
                changed = changed or not file.get("due")
                file["due"] = True
        if changed:
            storage.save(TAKEN_FILE, taken)
        due = any(f.get("due") for files in taken.values() for f in files)
    if due and wait:
        _empty_due()
    elif due:
        threading.Thread(target=_empty_due, daemon=True).start()


def _empty_due():
    try:
        with _LOCK:
            taken, gone, kept = _taken(), 0, 0
            for name in list(taken):
                left = []
                for file in taken[name]:
                    path, mark = file.get("path"), file.get("mark")
                    if not file.get("due"):
                        left.append(file)
                    elif mark and _mark(path) == mark:
                        for each in _copies(path, mark) + [path]:
                            if _recycle(each):
                                gone += 1
                            elif each == path:
                                left.append(file)
                                kept += 1
                if left:
                    taken[name] = left
                else:
                    del taken[name]
            storage.save(TAKEN_FILE, taken)
        if gone or kept:
            logs.info(f"subtitle: episode watched, {gone} browser download(s) "
                      f"moved to the Recycle Bin, {kept} could not be yet")
    except Exception:
        logs.exception("Deleting a downloaded subtitle failed")


def already_here(row, where=None) -> bool:
    """Whether this very row was downloaded in the browser before; if so it
    is taken in, and subtitles.cached_text has it."""
    wanted = _file_id(row.get("url"))
    if not wanted:
        return False
    files = snapshot(where or folder())
    for path in sorted(files, key=files.get, reverse=True):
        if _file_id(_origin(path)) == wanted and subtitles.adopt(row, path):
            logs.info("subtitle: taken from the Downloads folder")
            _note_taken(row, path)
            return True
    return False


def wait_for(row, rows, before, stopped, where=None, wait_s=WAIT_S):
    """The row whose file arrived, or None. Runs on a worker thread.

    He can press Download on any row of the page, so a file that says which
    one it is goes to that row; one that does not goes to the row pressed."""
    where = where or folder()
    until = time.monotonic() + wait_s
    seen, refused = {}, set()
    while time.monotonic() < until and not stopped():
        now = snapshot(where)
        for path, mark in now.items():
            if before.get(path) == mark or (path, mark) in refused:
                continue
            # The same size twice running: whole, not still being written.
            if not mark[1] or seen.get(path) != mark:
                continue
            origin = _origin(path)
            if _from_elsewhere(origin):
                refused.add((path, mark))
                continue
            number = _file_id(origin)
            owner = next((r for r in rows or ()
                          if number and _file_id(r.get("url")) == number), row)
            if stopped():
                return None
            if subtitles.adopt(owner, path):
                logs.info("subtitle: the browser's download was taken in")
                _note_taken(owner, path)
                return owner
            refused.add((path, mark))
            logs.info("subtitle: a new download is not Arabic for this "
                      "episode; still waiting")
        seen = now
        time.sleep(POLL_S)
    return None
