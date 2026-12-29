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
none is trusted), is Arabic and does not name another episode. It is left
where it is: it is his file."""
import os
import re
import time
import urllib.parse

from . import logs, subtitles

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
                return owner
            refused.add((path, mark))
            logs.info("subtitle: a new download is not Arabic for this "
                      "episode; still waiting")
        seen = now
        time.sleep(POLL_S)
    return None
