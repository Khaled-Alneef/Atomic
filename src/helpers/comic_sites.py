"""The Comics page's built-in sites, and the file they live in.

The owner, 1 January 2027: *"search me for website to add a new page
called Comics, add the page to the bar and link some websites on Arabic
and English, and make sure to add the Marvel comics!"*

A shelf of links like Websites (windows/link_grid), in a file of its own,
so a comics site is not mixed into his websites. Only publishers and
licensed or public-domain sites. What was opened that day, from his
connection, and is not here:

    marvel.com/unlimited          closed in December 2026; its comics moved to
                                  marvelcomicsapp.com, which WEBTOON runs
    marvel.com free issues and    still listed as free, but Read Now lands on
      infinitycomics              "Subscribe to Read" (one issue of each tried)
    dcuniverseinfinite.com        "only available in select countries"
    webtoons.com/ar               the English site
    globalcomix.com/browse/ar     the English list: 99 of its 100 titles
    arabcomics.net                fan scans of other publishers' comics

No licensed Arabic edition of Marvel's comics was found online.
"""

import uuid

from . import storage

FILE = "comics.json"

_ICON = "https://www.google.com/s2/favicons?domain=%s&sz=128"

# GlobalComix's own icon answers the app's picture route with an HTTP error,
# so both its cards were blank. The first test build wrote this address into
# comics.json, his included, so it is put right in the file too (`ensure`).
_DEAD_ART = {"https://globalcomix.com/favicon.ico": _ICON % "globalcomix.com"}

# name, address, the line under the name, picture
SITES = (
    ("Marvel Comics", "https://www.marvelcomicsapp.com/",
     "English · Subscription", _ICON % "www.marvelcomicsapp.com"),
    ("Marvel on WEBTOON", "https://www.webtoons.com/en/disney",
     "English · Free chapters", _ICON % "m.webtoons.com"),
    ("Marvel on GlobalComix", "https://globalcomix.com/browse?q=marvel",
     "English · Free and paid", _ICON % "globalcomix.com"),
    ("GlobalComix", "https://globalcomix.com/",
     "English · Free and paid", _ICON % "globalcomix.com"),
    ("Comic Book Plus", "https://comicbookplus.com/",
     "English · Free classics", _ICON % "comicbookplus.com"),
    ("Internet Archive Comics", "https://archive.org/details/comics",
     "English · Free", "https://archive.org/apple-touch-icon.png"),
    ("مانجا أواسيس", "https://mangaoasis.com/",
     "Arabic · Free", "https://mangaoasis.com/favicon.ico"),
    ("طش فش", "https://toshfesh.com/book.php",
     "Arabic · Catalogue", "https://toshfesh.com/newimg/comics-logo.png"),
    ("مانجا العربية", "https://www.mangaarabia.com/ar",
     "Arabic · Phone app",
     "https://www.mangaarabia.com/themes/custom/landing/favicon/apple-touch-icon.png"),
)


def ensure():
    """Write the built-in sites on a machine that has no comics.json.

    Only then: a list he has emptied is a file holding [], and stays
    empty. The web page is drawn by the server before any Qt page exists,
    so this is called from both (web/server._shelf, windows/comics)."""
    with storage._write_lock:
        rows = storage.load(FILE, None)
        if rows is not None:
            stale = [row for row in rows if isinstance(row, dict)
                     and row.get("art") in _DEAD_ART]
            for row in stale:
                row["art"] = _DEAD_ART[row["art"]]
            if stale:
                storage.save(FILE, rows)
            return
        now = storage.now_iso()
        storage.save(FILE, [
            {"id": str(uuid.uuid4()), "name": name,
             "targets": [{"type": "site", "target": url}],
             "note": note, "art": art, "image": None,
             "added_at": now, "last_used": None}
            for name, url, note, art in SITES])
