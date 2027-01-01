"""Comics to read inside the app: WEBTOON's licensed ones and the classics
that are out of copyright.

The owner, 1 January 2027: *"the comics, take them from other sources and
make them directly readable like the mangas and manhwas and other readable
!!!"*. The shape is helpers/novel_sites': rows, details, chapters, and here
pages of pictures. Asked from his connection that day:

    webtoons.com      Marvel, DC, Star Wars, IDW, BOOM! and Dark Horse, free
                      and put there by their publishers. Marvel is 15 series.
                      The whole episode list is one call of its phone site
                      (62 episodes 1.9s), an episode's page 2.0s for 54
                      pictures. Pictures answer 403 without its Referer.
    archive.org       Fawcett's and Ace's comics of 1940-54, the original
                      Captain Marvel among them: neither publisher renewed
                      its copyrights. SERIES names each one, because the same
                      shelves hold Dennis the Menace, which is still owned,
                      and `collection:comics` is mostly other people's scans.

Not here: comicbookplus.com and digitalcomicmuseum.com (a bot check and a
403), globalcomix.com (its API wants a client key), marvelcomicsapp.com (a
subscription), and sites of scanned new issues. **Nothing in Arabic**: no
publisher offers one to read, and mangaoasis.com is its users' own manga.

Everything fails soft: a source that does not answer is fewer rows.
"""

import concurrent.futures
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import logs, net, storage

TYPE = "Comic"
CACHE_FILE = "comics_cache.json"
DEFAULT_TIMEOUT = 10
BROWSE_BUDGET_S = 12.0
SEARCH_BUDGET_S = 8.0
SEARCH_LIMIT = 40

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/140.0 Safari/537.36")
_WEBTOON = "https://www.webtoons.com"
_ARCHIVE = "https://archive.org"

SITES = (
    {"id": "webtoon", "name": "WEBTOON", "lang": "en", "base": _WEBTOON},
    {"id": "archive", "name": "Internet Archive", "lang": "en", "base": _ARCHIVE},
)
_BY_ID = {site["id"]: site for site in SITES}


def is_comic(entry) -> bool:
    return str((entry or {}).get("type") or "").strip() == TYPE


def _host(url) -> str:
    return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()


def site_for(entry):
    entry = entry or {}
    found = _BY_ID.get(str(entry.get("site_id") or ""))
    if found:
        return found
    host = _host(entry.get("url"))
    if host.endswith("webtoons.com"):
        return _BY_ID["webtoon"]
    return _BY_ID["archive"] if host.endswith("archive.org") else None


def site_name(entry) -> str:
    return str((site_for(entry) or {}).get("name") or "")


def image_headers(url) -> dict:
    """What one of these sources' pictures is fetched with, or {} for any
    other host's - asked by address, since a cover is drawn by pages that
    know nothing but the address. WEBTOON's answer 403 to any Referer but
    its own, and to none."""
    host = _host(url)
    if host.endswith("pstatic.net"):
        return {"User-Agent": _UA, "Referer": _WEBTOON + "/"}
    if host == "archive.org" or host.endswith(".archive.org"):
        return {"User-Agent": _UA}
    return {}


def _get(url, deadline, referer=None) -> str:
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
    if timeout is None:
        raise TimeoutError("no time left for another request")
    headers = {"User-Agent": _UA, "Accept": "*/*", "Accept-Language": "en"}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(net.ascii_url(url), headers=headers)
    with net.urlopen(request, timeout=timeout) as response:
        return net.read_text(response, min(deadline, net.deadline_in(timeout + 5)))


def _text(value) -> str:
    return " ".join(html.unescape(str(value or "")).split())


def _address(value) -> str:
    """An address out of a page. A few of WEBTOON's pictures have a space in
    their file name, which urllib refuses as it stands."""
    return html.unescape(str(value or "")).strip().replace(" ", "%20")


# ---- WEBTOON -----------------------------------------------------------

_CARD_RE = re.compile(
    r'<a href="(https://www\.webtoons\.com/en/([a-z0-9-]+)/[^"/]+/list\?title_no=(\d+))"'
    r'(.*?)</a>', re.S)
# Who a series belongs on this page for. Its two genres hold Korean and
# Japanese series beside these, which are the Manga and Manhwa pages' kind.
_MARVEL_RE = re.compile(r"\bmarvel\b", re.I)
_PUBLISHERS_RE = re.compile(
    r"\bmarvel\b|\bDC\b|lucasfilm|dark horse|\bIDW\b|boom! studios|top cow|archie|"
    r"image comics|skybound|20th century studios|top shelf|\bdisney\b|dynamite|valiant",
    re.I)
# DC's are signed by the people who made them, and so are the American
# superhero series WEBTOON published itself.
_TITLES_RE = re.compile(
    r"^(batman|red hood|vixen|zatanna|superman|harley quinn|nightwing|unordinary$|"
    r"jupiter-men|lavender jack|outrage|supervillainy|the badguys|heroine chic|"
    r"the red hook|backchannel|super awkward man|the purple heart|the brooklynite|"
    r"urban animal|cyko-ko|hand jumper|the fever king)", re.I)
_NOT_COMICS_RE = re.compile(r"fullmetal alchemist|old country bumpkin|the manga$", re.I)
_BROWSE_GENRES = ("graphic_novel", "super_hero")
# Series filed under other genres: Batman is in Slice of Life.
_BROWSE_QUERIES = ("marvel", "star wars", "batman", "zatanna")


def _is_comic_series(slug, title, author) -> bool:
    if _NOT_COMICS_RE.search(title):
        return False
    return (slug == "graphic-novel" or bool(_TITLES_RE.search(title))
            or bool(_PUBLISHERS_RE.search(author)))


def _webtoon_cards(body) -> list:
    out, seen = [], set()
    for url, slug, number, rest in _CARD_RE.findall(body):
        # A search lists readers' own uploads under the licensed ones.
        if slug in ("canvas", "challenge") or number in seen \
                or 'data-webtoon-type="CHALLENGE"' in rest:
            continue
        title = re.search(r'class="title">([^<]+)', rest)
        author = re.search(r'class="author">([^<]*)', rest)
        cover = re.search(r'<img[^>]+src="([^"]+)"', rest)
        title = _text(title.group(1)) if title else ""
        author = _text(author.group(1)) if author else ""
        if not title or not _is_comic_series(slug, title, author):
            continue
        seen.add(number)
        genre = {"graphic-novel": "Graphic Novel", "super-hero": "Super Hero",
                 "sf": "Sci-Fi"}.get(slug, slug.replace("-", " ").title())
        genres = [g for g in ("Marvel" if _MARVEL_RE.search(author) else "", genre) if g]
        out.append({"title": title, "type": TYPE, "url": html.unescape(url),
                    "site_id": "webtoon", "site_name": "WEBTOON",
                    "cover_url": _address(cover.group(1)) if cover else "",
                    "author": author, "genres": genres, "imdb_id": "", "year": ""})
    return out


def _webtoon_search(query, deadline) -> list:
    return _webtoon_cards(_get(
        f"{_WEBTOON}/en/search?keyword={urllib.parse.quote(query)}", deadline))


def _webtoon_genre(genre, deadline) -> list:
    return _webtoon_cards(_get(f"{_WEBTOON}/en/genres/{genre}", deadline))


def _title_no(url) -> str:
    return (urllib.parse.parse_qs(urllib.parse.urlsplit(str(url or "")).query)
            .get("title_no") or [""])[0]


def _webtoon_details(entry, deadline) -> dict:
    body = _get(entry["url"], deadline)
    about = re.search(r'<meta property="og:description" content="([^"]*)"', body)
    author = re.search(r'webtoon:author" content="([^"]*)"', body)
    genre = re.search(r'class="genre [^"]*">([^<]+)', body)
    author = _text(author.group(1)) if author else ""
    genres = [g for g in ("Marvel" if _MARVEL_RE.search(author) else "",
                          _text(genre.group(1)) if genre else "") if g]
    summary = _text(about.group(1)) if about else ""
    if author:
        summary = f"{summary}\n\nBy {author}".strip()
    return {"summary": summary, "genres": genres}


def _webtoon_chapters(entry, deadline) -> list:
    number = _title_no(entry.get("url"))
    if not number.isdigit():
        return []
    # Every episode in one answer; the series page prints nine at a time.
    data = json.loads(_get("https://m.webtoons.com/api/v1/webtoon/"
                           f"{number}/episodes?pageSize=99999", deadline,
                           referer="https://m.webtoons.com/"))
    out = []
    for row in (data.get("result") or {}).get("episodeList") or []:
        no, link = row.get("episodeNo"), str(row.get("viewerLink") or "")
        if not no or not link.startswith("/"):
            continue
        name = _text(row.get("episodeTitle")) or f"Episode {no}"
        try:
            stamp = datetime.fromtimestamp(row["exposureDateMillis"] / 1000,
                                           timezone.utc).isoformat()
        except Exception:
            stamp = ""
        out.append({"id": _WEBTOON + link, "number": no, "label": name,
                    # What the list calls it when he has names hidden.
                    "plain": f"Episode {no}",
                    "title": name, "url": _WEBTOON + link, "source": "comic",
                    "site_id": "webtoon", "published": stamp, "lang": "en"})
    return sorted(out, key=lambda c: c["number"], reverse=True)


def _webtoon_pages(chapter, deadline) -> list:
    body = _get(chapter["url"], deadline, referer=_WEBTOON + "/")
    return [_address(u) for u in
            re.findall(r'class="_images"\s+data-url="([^"]+)"', body)]


# ---- the Internet Archive's classics -------------------------------------

_SHELVES = "collection:(fawcett-comics OR ace-comics OR captainmarveladventures)"

# title, publisher, years, genre, the issue its cover is taken from
SERIES = (
    ("Whiz Comics", "Fawcett", "1940-1953", "Super Hero",
     "fawcett_Whiz_Comics_002_1940-02"),
    ("Captain Marvel Adventures", "Fawcett", "1941-1953", "Super Hero",
     "Captain_Marvel_Adventures_002"),
    ("Marvel Family", "Fawcett", "1945-1954", "Super Hero",
     "fawcett_Marvel_Family_001_1945-12"),
    ("Captain Marvel Jr", "Fawcett", "1942-1953", "Super Hero",
     "fawcett_Captain_Marvel_Jr_001"),
    ("Master Comics", "Fawcett", "1940-1953", "Super Hero",
     "fawcett_Master_Comics_001_1940-03"),
    ("Mary Marvel", "Fawcett", "1945-1948", "Super Hero",
     "fawcett_Mary_Marvel_01"),
    ("Wow Comics", "Fawcett", "1940-1948", "Super Hero",
     "fawcett_Wow_Comics_001_1940"),
    ("Bulletman", "Fawcett", "1941-1946", "Super Hero",
     "bulletman-comics-01"),
    ("Spy Smasher", "Fawcett", "1941-1943", "Super Hero",
     "fawcett_Spy_Smasher_01"),
    ("Captain Midnight", "Fawcett", "1942-1948", "Super Hero",
     "fawcett_Captain_Midnight_001"),
    ("Super Mystery Comics", "Ace", "1940-1949", "Super Hero",
     "super-mystery-comics-v01n02"),
    ("Four Favorites Comics", "Ace", "1941-1947", "Super Hero",
     "four-favorites-comics-05"),
    ("Lightning Comics", "Ace", "1940-1942", "Super Hero",
     "lightning-comics-v01n04"),
    ("America's Greatest Comics", "Fawcett", "1941-1943", "Super Hero",
     "fawcett-americas-greatest-comics-001"),
    ("Nickel Comics", "Fawcett", "1940", "Super Hero",
     "fawcett_Nickel_Comics_001_1940-05_re-edit"),
    ("Slam-Bang Comics", "Fawcett", "1940", "Adventure",
     "fawcett_Slam-Bang_Comics_003_1940-05_68p"),
    ("Ibis the Invincible", "Fawcett", "1942-1948", "Super Hero",
     "fawcett_Ibis_the_Invincible_001_1942"),
    ("Minute Man", "Fawcett", "1941-1942", "Super Hero",
     "fawcett_Minute_Man_001_1941"),
    ("Hoppy the Marvel Bunny", "Fawcett", "1945-1947", "Comedy",
     "fawcett_Hoppy_the_Marvel_Bunny_001_1945-12"),
    ("Web of Mystery", "Ace", "1951-1955", "Horror",
     "webofmystery-comics-01"),
    ("Baffling Mysteries", "Ace", "1951-1955", "Horror",
     "ace-comics-05"),
    ("The Hand of Fate", "Ace", "1951-1954", "Horror",
     "hand-of-fate-08"),
    ("This Magazine Is Haunted", "Fawcett", "1951-1953", "Horror",
     "fawcett_This_Magazine_Is_Haunted_004_1952-04"),
    ("Beware Terror Tales", "Fawcett", "1952-1953", "Horror",
     "fawcett-beware-terror-tales-002"),
    ("Worlds of Fear", "Fawcett", "1951-1953", "Horror",
     "fawcett_Worlds_of_Fear_004_1952-05"),
    ("Strange Suspense Stories", "Fawcett", "1952-1953", "Horror",
     "fawcett_Strange_Suspense_Stories_001"),
    ("Crime Must Pay the Penalty", "Ace", "1948-1956", "Crime",
     "crime-must-pay-ace-03"),
    ("Atomic War", "Ace", "1952-1953", "War",
     "atomic-war-01"),
    ("World War III", "Ace", "1952-1953", "War",
     "world-war-iii-01"),
    ("Space Action", "Ace", "1952", "Sci-Fi",
     "space-action-01"),
)
_BY_TITLE = {row[0]: row for row in SERIES}


def _series_url(title) -> str:
    shelf = ("captainmarveladventures" if title == "Captain Marvel Adventures"
             else "ace-comics" if _BY_TITLE[title][1] == "Ace" else "fawcett-comics")
    return f"{_ARCHIVE}/details/{shelf}?query=" + urllib.parse.quote(f'title:"{title}"')


def _series_row(row) -> dict:
    title, publisher, years, genre, cover = row
    return {"title": title, "type": TYPE, "url": _series_url(title),
            "site_id": "archive", "site_name": "Internet Archive",
            "cover_url": f"{_ARCHIVE}/download/{cover}/page/n0_w400.jpg",
            "author": publisher, "genres": [genre], "imdb_id": "",
            "year": years.split("-")[0]}


def _series_of(entry):
    """The SERIES row behind an entry: by its address, which survives a
    title he has edited."""
    query = urllib.parse.parse_qs(
        urllib.parse.urlsplit(str((entry or {}).get("url") or "")).query)
    found = re.search(r'title:"([^"]+)"', (query.get("query") or [""])[0])
    return _BY_TITLE.get(found.group(1) if found else str((entry or {}).get("title") or ""))


def _plain(text) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()
                           .replace("'", "")).split())


def issue_of(series, title):
    """(volume, number, year) an archive title names, or None when it is not
    a whole issue of `series` - an excerpt, a one-off, another series."""
    said = re.sub(r"^Fawcett Comics:\s*", "", str(title or ""))
    said = re.sub(r"\((?:Fawcett|Ace) Comics\)", " ", said)
    low = said.lower()
    if re.search(r"excerpt|issue unknown|cover collection", low):
        return None
    name, whole = _plain(series), _plain(said)
    if whole != name and not whole.startswith(name + " "):
        return None
    rest = re.sub(r"^\s*comics\b", "", whole[len(name):])
    year = re.search(r"\b(19[3-5]\d)\b", said)
    year = year.group(1) if year else ""
    found = re.match(r"\s*(?:issue|no|number)?\s*v0*(\d+)\s*n0*(\d+)", rest)
    if found:
        return int(found.group(1)), int(found.group(2)), year
    found = re.match(r"\s*(?:issue|no|number)?\s*0*(\d{1,3})[a-z]?\b", rest)
    if found and int(found.group(1)):
        return 0, int(found.group(1)), year
    return None


def _archive_chapters(entry, deadline) -> list:
    row = _series_of(entry)
    if row is None:
        return []
    query = f'{_SHELVES} AND mediatype:texts AND title:"{row[0]}"'
    data = json.loads(_get(
        f"{_ARCHIVE}/advancedsearch.php?output=json&rows=400&fl[]=identifier"
        "&fl[]=title&fl[]=imagecount&q=" + urllib.parse.quote(query), deadline))
    best = {}
    for doc in (data.get("response") or {}).get("docs") or []:
        at = issue_of(row[0], doc.get("title"))
        if at is None or not doc.get("identifier"):
            continue
        # The same issue is there more than once: a reprint, a microfilm
        # copy, a scan with its cover or a page gone. The plainest name wins.
        worse = len(re.findall(r"reprint|fiche|coverless|re-edit|missing|\balt\b|\buk\b",
                               str(doc.get("title")).lower()))
        rank = (worse, -int(doc.get("imagecount") or 0), str(doc["identifier"]))
        if at[:2] not in best or rank < best[at[:2]][0]:
            best[at[:2]] = (rank, at, str(doc["identifier"]))
    issues = [best[key] for key in sorted(best)]
    volumes = any(at[0] for _rank, at, _id in issues)
    out = []
    for place, (_rank, at, ident) in enumerate(issues, start=1):
        label = f"Volume {at[0]}, Issue {at[1]}" if at[0] else f"Issue {at[1]}"
        if at[2]:
            label += f" ({at[2]})"
        out.append({"id": ident, "number": place if volumes else at[1],
                    "label": label, "plain": label, "title": label,
                    "url": f"{_ARCHIVE}/details/{ident}", "source": "comic",
                    "site_id": "archive", "published": "", "lang": "en"})
    return out[::-1]


def _archive_details(entry, _deadline) -> dict:
    row = _series_of(entry)
    if row is None:
        return {}
    return {"genres": [row[3]],
            "summary": f"{row[1]} Comics, {row[2]}. Scans of the original issues, "
                       "out of copyright, kept by the Internet Archive."}


# The width a page is asked for at most: its scans run 1000 to 3500px, and
# the larger ones are made smaller by the archive for each request.
_PAGE_WIDTH_PX = 1600


def _archive_pages(chapter, deadline) -> list:
    """The pages as the archive's own reader lists them. Straight from the
    machine that holds them: 2.0s a page, where the public address, which
    redirects there, took 4-6s."""
    ident = chapter["url"].rstrip("/").rsplit("/", 1)[-1]
    meta = json.loads(_get(f"{_ARCHIVE}/metadata/{ident}", deadline))
    server, folder = str(meta.get("server") or ""), str(meta.get("dir") or "")
    # The pictures are named after the file, which is often not the item's
    # name: without `subPrefix` those answered 400.
    prefix = next((str(f.get("name"))[:-len("_jp2.zip")] for f in meta.get("files") or []
                   if str(f.get("name") or "").endswith("_jp2.zip")), ident)
    if not server.endswith(".archive.org") or not folder:
        return []
    data = json.loads(_get(
        f"https://{server}/BookReader/BookReaderJSIA.php?format=json"
        f"&id={urllib.parse.quote(ident)}&itemPath={urllib.parse.quote(folder)}"
        f"&server={server}&subPrefix={urllib.parse.quote(prefix)}"
        f"&requestUri=/details/{urllib.parse.quote(ident)}", deadline))
    spreads = ((data.get("data") or {}).get("brOptions") or {}).get("data") or []
    out = []
    for leaf in (leaf for spread in spreads for leaf in spread):
        uri = str(leaf.get("uri") or "")
        if uri:
            scale = max(1, round(int(leaf.get("width") or 0) / _PAGE_WIDTH_PX))
            out.append(f"{uri}&scale={scale}&rotate=0")
    return out


# ---- the one shape ---------------------------------------------------------

_OPS = {"webtoon": (_webtoon_details, _webtoon_chapters, _webtoon_pages),
        "archive": (_archive_details, _archive_chapters, _archive_pages)}


def _together(jobs, budget, what) -> list:
    """Each job's rows, all asked at once under one deadline; one that fails
    or runs out of time is an empty list and a log line."""
    deadline = net.deadline_in(budget)

    def one(job):
        try:
            return job[0](*job[1:], deadline) or []
        except Exception as exc:
            logs.info(f"comics: {what} {job[1]} failed: {net.why(exc)}")
            return []

    with concurrent.futures.ThreadPoolExecutor(len(jobs), thread_name_prefix="comics") as pool:
        return list(pool.map(one, jobs))


def _unique(rows) -> list:
    seen, out = set(), []
    for row in rows:
        if row["url"] not in seen:
            seen.add(row["url"])
            out.append(row)
    return out


def _classics(query="") -> list:
    wanted = _plain(query)
    return [_series_row(row) for row in SERIES
            if not wanted or wanted in _plain(row[0])
            or all(word in _plain(row[0]).split() for word in wanted.split())]


def search_all(query, budget=SEARCH_BUDGET_S) -> list:
    query = str(query or "").strip()
    if not query:
        return []
    found = _together([(_webtoon_search, query)], budget, "search")[0]
    # WEBTOON answers by author too, so "captain marvel" brought nine of
    # Marvel's series above the one called that: names come first.
    wanted = _plain(query)
    return sorted(found + _classics(query),
                  key=lambda r: wanted not in _plain(r["title"]))[:SEARCH_LIMIT]


def cached_rows() -> list:
    """The last catalogue, from disk - or the classics, which are named here
    and need nobody. No network."""
    try:
        block = storage.load(CACHE_FILE, {})
    except Exception:
        block = {}
    rows = block.get("rows") if isinstance(block, dict) else None
    return [r for r in rows or [] if isinstance(r, dict) and r.get("title")] or _classics()


def _arranged(series) -> list:
    """Marvel first (*"make sure to add the Marvel comics!"*), then the other
    publishers and the classics in turn."""
    marvel = [r for r in series if _MARVEL_RE.search(r["author"])]
    others = [r for r in series if not _MARVEL_RE.search(r["author"])]
    others.sort(key=lambda r: not (_PUBLISHERS_RE.search(r["author"])
                                   or _TITLES_RE.search(r["title"])))
    classics, rest = _classics(), []
    for i in range(max(len(others), len(classics))):
        rest += others[i:i + 1] + classics[i:i + 1]
    return marvel + rest


def in_genre(name) -> list:
    return [r for r in cached_rows() if name in (r.get("genres") or ())]


def browse(budget=BROWSE_BUDGET_S) -> list:
    """The whole catalogue: one page of it, since neither source pages."""
    lists = _together([(_webtoon_genre, g) for g in _BROWSE_GENRES]
                      + [(_webtoon_search, q) for q in _BROWSE_QUERIES], budget, "browse")
    series = _unique(row for rows in lists for row in rows)
    if not series:
        return cached_rows()
    if not all(lists):
        # One list missed is not a catalogue without its series.
        series = _unique(series + [r for r in cached_rows() if r.get("site_id") == "webtoon"])
    rows = _arranged(series)
    try:
        storage.save(CACHE_FILE, {"at": time.time(), "rows": rows})
    except Exception:
        logs.exception("comics: could not write the catalogue cache")
    return rows


def details(entry, budget=12.0) -> dict:
    """{"summary", "genres", "genre_links"} for one comic, or {}."""
    site = site_for(entry)
    if site is None or not (entry or {}).get("url"):
        return {}
    try:
        found = _OPS[site["id"]][0](dict(entry), net.deadline_in(budget)) or {}
        # The catalogue's names for them where it has the title: the series
        # page says "Superhero" for what the genre list calls Super Hero.
        known = next((r for r in cached_rows() if r.get("url") == entry.get("url")), {})
        found["genres"] = known.get("genres") or found.get("genres") or []
        # Each genre opens the catalogue's comics of it, from both sources
        # (web/server._novel_genre, which takes a name where a novel has an
        # address).
        found["genre_links"] = [{"name": g, "url": g} for g in found.get("genres") or []]
        return found
    except Exception as exc:
        logs.info(f"comics: details on {site['id']} failed: {net.why(exc)}")
        return {}


def chapters(entry, deadline=None) -> list:
    """Chapters newest first, in chapter_source's shape."""
    site = site_for(entry)
    if site is None or not (entry or {}).get("url"):
        return []
    started = time.perf_counter()
    try:
        out = _OPS[site["id"]][1](dict(entry), deadline or net.deadline_in(30)) or []
    except Exception as exc:
        logs.info(f"comics: chapters on {site['id']} failed: {net.why(exc)}")
        return []
    logs.info(f"comics: chapters on {site['id']} "
              f"ms={int((time.perf_counter() - started) * 1000)} found={len(out)}")
    return out


# Page lists read lately, by chapter address - see prefetch. WEBTOON's and the
# archive's addresses are plain files, good for longer than this is kept.
_PAGES_MAX = 24
_pages = {}
_fetching = set()
_lock = threading.Lock()


def pages(chapter, deadline=None) -> tuple:
    """(page addresses, why there are none)."""
    chapter = chapter or {}
    url = str(chapter.get("url") or "")
    site = _BY_ID.get(str(chapter.get("site_id") or "")) or site_for({"url": url})
    if site is None or not url.startswith("http"):
        return [], "empty"
    with _lock:
        kept = _pages.get(url)
    if kept:
        return list(kept), ""
    started = time.perf_counter()
    try:
        found = _OPS[site["id"]][2](chapter, deadline or net.deadline_in(25)) or []
    except Exception as exc:
        logs.info(f"comics: pages on {site['id']} failed: {net.why(exc)}")
        return [], "unreachable"
    logs.info(f"comics: pages on {site['id']} "
              f"ms={int((time.perf_counter() - started) * 1000)} found={len(found)}")
    if found:
        with _lock:
            _pages[url] = list(found)
            while len(_pages) > _PAGES_MAX:
                _pages.pop(next(iter(_pages)), None)
    return found, "" if found else "empty"


def prefetch(chapter):
    """The next chapter's page list, read behind the one on screen, so Next
    does not pay its 2-4s. Never raises."""
    url = str((chapter or {}).get("url") or "")
    with _lock:
        if not url or url in _pages or url in _fetching:
            return
        _fetching.add(url)

    def run():
        try:
            pages(chapter)
        except Exception:
            pass
        finally:
            with _lock:
                _fetching.discard(url)

    threading.Thread(target=run, name="comics-prefetch", daemon=True).start()


WARM_MAX_AGE_S = 6 * 3600


def _warm_covers():
    """The classics' covers, kept before the page is opened. The archive makes
    each to order, 3.1s in the middle and 18.6s for all thirty, and the page
    asks for six pictures at a time: cold, the Sites tab beside them waited
    behind them and drew three cards empty. Three at a time and not in the
    cover pool, which is Home's while the app is starting."""
    from web import backend
    with concurrent.futures.ThreadPoolExecutor(3, thread_name_prefix="comics-cover") as pool:
        for row in _classics():
            token = str(backend.remote_url(row["cover_url"]) or "").rsplit("/", 1)[-1]
            if token:
                pool.submit(backend.fetch_image, token)


def warm_async(max_age_s=WARM_MAX_AGE_S):
    """Fill CACHE_FILE behind the launch when it is missing or old. Never
    raises."""
    try:
        block = storage.load(CACHE_FILE, {})
        at = float(block.get("at") or 0) if isinstance(block, dict) else 0.0
    except Exception:
        at = 0.0
    if time.time() - at < max_age_s:
        return

    def run():
        try:
            browse()
            _warm_covers()
        except Exception:
            logs.exception("comics: the launch warm failed")

    threading.Thread(target=run, name="comics-warm", daemon=True).start()
