"""Arabic subtitles for the in-app player: finding them, downloading
them, and turning them into text a player can display.

**What was measured before this file was written**, because the honest
answer is smaller than it looks and the shape of this module follows it.
Every keyless Arabic subtitle source that could be found was probed live:

    OpenSubtitles v3 addon  works - 5 Arabic for a film (Inception),
                            **0 Arabic for both anime episodes tried**
    SubtitleCat             answers, Arabic per title, auto-translated
    AnimeTosho              answers - anime releases, not a subtitle
                            site, but it indexes Arabic-subbed releases
    Podnapisi               DNS failure from here
    SubSource               every documented endpoint 404s (since then it
                            has a keyed API - see _subsource)
    My-Subs                 404
    SubDL addon             DNS failure
    Wizdom                  400
    YifySubtitles           empty body
    wyzie                   401
    OpenSubtitles XML-RPC   401 (deprecated, keyless access removed)

So there is no set of six working Arabic subtitle APIs to wire up; most
of that world is dead, key-gated or behind Cloudflare. Padding the list
with sources that never answer would look like six sources and behave
like one, which is the failure mode this project has already paid for
elsewhere (a lookup that fails soft into silence).

What actually gets Arabic onto an anime episode here, in the order it
will happen in practice:

  1. **Subtitle tracks already inside the file.** Fansub and multi-sub
     releases carry Arabic in the container; mpv lists them and the
     player has a track picker. For this library that is the main path,
     and it costs no network at all.
  2. **A subtitle file the user already has**, via `load_local`.
  3. **The online sources below**, which are genuinely useful for films
     and popular live-action series and thin for seasonal anime.

Everything fails soft: a source that dies returns nothing and the others
still answer.
"""

import concurrent.futures
import gzip
import hashlib
import html
import io
import json
import lzma
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

from . import app_settings, logs, net, storage, title_match

# A long anime's broadcast numbering (see _overall_query); a build where
# it fails to import asks OpenSubtitles by season only, as before.
try:
    from . import episode_order
except Exception:  # pragma: no cover
    episode_order = None

# The strict release-name reader, imported the same defensive way
# streams.py imports it: a build where this fails checks one thing fewer,
# not a subtitle search that will not run.
try:
    from . import indexers
except Exception:  # pragma: no cover
    indexers = None

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")

DEFAULT_TIMEOUT = 8

# The language labels the sources use for Arabic, all of them. `ara` is
# ISO 639-2, `ar` is 639-1, and the scrapers hand back the English word.
ARABIC_CODES = ("ar", "ara", "arabic", "ar-sa", "ara-sa", "arb")

# An extracted subtitle is a text file. Anything past this is not one,
# and unpacking it would be the zip-bomb the cap exists to stop.
MAX_SUBTITLE_BYTES = 8_000_000

# A file he browsed to himself is not a download from a stranger, and a
# typeset fansub is not kilobytes. His report, 27 September 2026: "why
# could not I load the subtitles in my Downloads ???? it is .ass" -
# [ESPADAS-3ASQ] Bleach Sennen Kessen-hen - 48 is **36,361,125 bytes**:
# 110,273 Dialogue lines of drawn effects (31.1M chars of [Events]) and
# 22 embedded fonts (4.9M of [Fonts]). read_file refused it on the 8MB
# cap twenty times in a row, "the file could not be read". mpv itself
# lists and selects it in 0.45s (measured on the app's libmpv), so the
# cap was the whole failure. Still a cap: a picked 2GB video is not a
# subtitle either.
MAX_LOCAL_SUBTITLE_BYTES = 128_000_000


def _headers(referer=None, url="") -> dict:
    headers = {"User-Agent": _UA, "Accept": "*/*"}
    if referer:
        headers["Referer"] = referer
    # SubSource wants the key on the download as well as the search. It is
    # added here, by address, so it never travels in a row - rows are
    # remembered in player_state.json and queued in downloads.json.
    if str(url).startswith(_SS_API + "/"):
        key = app_settings.get_subsource_key()
        if key:
            headers["X-API-Key"] = key
    return headers


def _get_bytes(url, timeout, referer=None, max_bytes=net.MAX_RESPONSE_BYTES):
    request = urllib.request.Request(url, headers=_headers(referer, url))
    deadline = net.deadline_in(timeout)
    with net.urlopen(request, timeout=timeout) as response:
        return net.read_bytes(response, deadline, max_bytes)


def _get_text(url, timeout, referer=None):
    return _get_bytes(url, timeout, referer).decode("utf-8", "replace")


def is_arabic_code(value) -> bool:
    return str(value or "").strip().lower() in ARABIC_CODES


# ------------------------------------------------------------- decoding

# Arabic letters. Counting these is how the right codepage is picked:
# every candidate below "succeeds" at decoding arbitrary bytes, so the
# only real test is whether the result contains Arabic.
_ARABIC_RANGE = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
# Mojibake from reading cp1256 bytes as latin-1/utf-8 lands here.
_SUSPECT_RANGE = re.compile(r"[À-ÿ�]")

# Order matters only as a tie-break; the score below is what decides.
# cp1256 is in here because it is what a large share of Arabic .srt
# files on these sites actually are - reading one as UTF-8 gives a
# screenful of nonsense rather than an error, which is why "it decoded
# fine" is not evidence of anything.
_CODECS = ("utf-8-sig", "utf-8", "cp1256", "iso-8859-6", "cp1252", "latin-1")


def decode(raw: bytes) -> str:
    """Subtitle bytes as text, choosing the encoding correctly.

    **UTF-8 is tried strictly first, and if it succeeds it wins outright.**
    That ordering is not a preference, it is the whole correctness of this
    function, and scoring by "how much Arabic came out" gets it backwards:

      * UTF-8 is self-validating. Real cp1256 Arabic text is a stream of
        high bytes that is almost never a valid UTF-8 sequence, so a
        successful strict decode is strong evidence on its own.
      * The reverse is not true. cp1256 decodes *any* byte, and UTF-8
        Arabic read as cp1256 produces more Arabic-range characters than
        the correct answer does - the two-bytes-per-letter mojibake is
        itself made of Arabic letters.

    Measured, and the reason this was rewritten: a real Arabic .srt from
    OpenSubtitles scored higher as cp1256 under the old heuristic and came
    out as طھط±ط¬ظ…ط© - correct-looking to a scorer, unreadable to a person.

    Only once strict UTF-8 has actually failed is the legacy-codepage
    scoring below reached, which is where a genuine cp1256 file lands."""
    if not raw:
        return ""
    for codec in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(codec)
        except UnicodeDecodeError:
            pass
    best, best_score = "", None
    for codec in _CODECS:
        if codec.startswith("utf-8"):
            continue
        try:
            text = raw.decode(codec)
        except (UnicodeDecodeError, LookupError):
            continue
        score = len(_ARABIC_RANGE.findall(text)) - len(_SUSPECT_RANGE.findall(text))
        if best_score is None or score > best_score:
            best, best_score = text, score
    return best


def _member_for(members, want):
    """The members of a season's zip that are the wanted episode.

    `want` is (season, episode, broadcast number or None). A member's own
    name decides, by the reader the rows are checked with; a bare "08-ar"
    or "01" is read as its number. Empty when none of several says it is
    this episode - the largest file of a season is some other episode, and
    a wrong subtitle is worse than none."""
    if len(members) < 2:
        return members
    season, episode, overall = want
    numbers = {int(episode)} | ({int(overall)} if overall else set())
    picked = []
    for member in members:
        name = os.path.splitext(os.path.basename(member.filename))[0]
        if _names_an_episode(name):
            if not _names_other_episode(name, season, episode, overall):
                picked.append(member)
            continue
        digits = re.findall(r"\d+", name)
        if len(digits) == 1 and int(digits[0]) in numbers:
            picked.append(member)
    return picked


def _unpack(raw: bytes, name_hint: str = "", limit: int = MAX_SUBTITLE_BYTES,
            want=None) -> bytes:
    """The subtitle out of whatever container it arrived in.

    These sources hand back .zip and .gz as often as a bare file, and a
    zip routinely holds a sample video or several releases' subtitles -
    so the largest subtitle-looking member is the one taken, not the
    first. `limit` is read_file's larger cap for a file off this disk.
    `want` names the episode to take out of a season's zip (_member_for);
    nothing comes back when the zip does not hold it."""
    if raw[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw)[:limit]
        except Exception:
            return raw
    # AnimeTosho serves every attachment xz-compressed whatever the
    # extension says - a URL ending in .ass whose first bytes are
    # \xfd7zXZ (measured on a ToonsHub Arabic track). Without this the
    # bytes "decode" into codepage noise and the file is rejected as not
    # being a subtitle.
    if raw[:6] == b"\xfd7zXZ\x00":
        try:
            return lzma.decompress(raw)[:limit]
        except Exception:
            return raw
    if raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                members = [m for m in archive.infolist()
                           if m.filename.lower().endswith((".srt", ".ass", ".ssa", ".vtt", ".sub"))
                           and m.file_size <= limit]
                if not members:
                    return raw
                if want:
                    members = _member_for(members, want)
                    if not members:
                        return b""
                member = max(members, key=lambda m: m.file_size)
                with archive.open(member) as handle:
                    return handle.read(limit)
        except Exception:
            return raw
    return raw


def format_of(name: str, text: str = "") -> str:
    lowered = (name or "").lower()
    if lowered.endswith((".ass", ".ssa")) or "[script info]" in (text or "")[:400].lower():
        return "ass"
    if lowered.endswith(".vtt") or (text or "").lstrip().startswith("WEBVTT"):
        return "vtt"
    return "srt"


# -------------------------------------------------------------- parsing

_TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_VTT_TAG_RE = re.compile(r"</?[cvbi][^>]*>")


def _seconds(hours, minutes, seconds, fraction) -> float:
    fraction = (fraction + "00")[:3]
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(fraction) / 1000.0


def _parse_srt_vtt(text: str) -> list:
    cues = []
    for block in re.split(r"\r?\n\s*\r?\n", text.replace("﻿", "")):
        times = _TIME_RE.findall(block)
        if len(times) < 2:
            continue
        lines = [l for l in block.splitlines() if "-->" not in l]
        # Drop the leading sequence number an .srt block starts with.
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]
        body = _VTT_TAG_RE.sub("", "\n".join(lines)).strip()
        if not body:
            continue
        cues.append({"start": _seconds(*times[0]), "end": _seconds(*times[1]),
                     "text": body})
    return cues


def _parse_ass(text: str) -> list:
    """ASS/SSA dialogue lines.

    Field order is read from the `Format:` line rather than assumed:
    it varies between releases, and a hardcoded index silently reads the
    style column as the subtitle text."""
    cues, fields = [], None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("format:"):
            candidate = [f.strip().lower() for f in stripped.split(":", 1)[1].split(",")]
            # Only the *Events* format line. A real .ass file carries two
            # `Format:` lines and the [V4+ Styles] one comes first, with
            # ~23 style columns - taking it made every Dialogue line look
            # short and parse to zero cues (measured on a Crunchyroll
            # Arabic track: 344 dialogue lines, 0 cues). The Events line
            # is the one that names Start and End.
            if "start" in candidate and "end" in candidate:
                fields = candidate
            continue
        if not stripped.lower().startswith("dialogue:"):
            continue
        if not fields:
            fields = ["layer", "start", "end", "style", "name", "marginl",
                      "marginr", "marginv", "effect", "text"]
        parts = stripped.split(":", 1)[1].split(",", len(fields) - 1)
        if len(parts) < len(fields):
            continue
        row = dict(zip(fields, parts))
        start, end = _TIME_RE.findall(row.get("start", "")), _TIME_RE.findall(row.get("end", ""))
        if not start or not end:
            # ASS times are h:mm:ss.cc - one digit of hours, which the
            # shared regex above does not match.
            start = re.findall(r"(\d+):(\d{2}):(\d{2})[.,](\d{1,3})", row.get("start", ""))
            end = re.findall(r"(\d+):(\d{2}):(\d{2})[.,](\d{1,3})", row.get("end", ""))
        if not start or not end:
            continue
        body = _ASS_TAG_RE.sub("", row.get("text", "")).replace("\\N", "\n").replace("\\n", "\n").strip()
        if body:
            cues.append({"start": _seconds(*start[0]), "end": _seconds(*end[0]),
                         "text": body})
    return cues


def parse(text: str, fmt: str = None) -> list:
    """Subtitle text as [{start, end, text}], seconds.

    Never raises: a malformed file yields the cues that did parse, which
    is what a player should show rather than nothing at all."""
    if not text:
        return []
    fmt = (fmt or format_of("", text)).lower()
    try:
        cues = _parse_ass(text) if fmt in ("ass", "ssa") else _parse_srt_vtt(text)
    except Exception:
        return []
    cues.sort(key=lambda cue: cue["start"])
    return cues


# -------------------------------------------------------------- sources

def _opensubtitles_v3(query, deadline) -> list:
    """The OpenSubtitles Stremio addon - keyless, needs an IMDb id.

    Measured: good Arabic coverage on films, effectively none on the
    seasonal anime in this library. Kept because when it does answer it
    is the best-matched result available, and it costs one request."""
    imdb_id = query.get("imdb_id")
    if not imdb_id:
        return []
    kind = "series" if query.get("episode") else "movie"
    stream_id = imdb_id
    if query.get("episode"):
        stream_id = f"{imdb_id}:{int(query.get('season') or 1)}:{int(query['episode'])}"
    url = (f"https://opensubtitles-v3.strem.io/subtitles/{kind}/"
           f"{urllib.parse.quote(stream_id, safe='')}.json")
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
    if timeout is None:
        return []
    body = json.loads(_get_text(url, timeout))
    results, english = [], []
    for item in (body or {}).get("subtitles") or []:
        lang = str(item.get("lang") or "").lower()
        arabic = is_arabic_code(lang)
        # English rides along as well as Arabic now, deliberately: for
        # seasonal anime the measured Arabic coverage here is zero, and
        # an English track is the raw material the AI translator turns
        # into Arabic (see the player's subtitle worker). Anything else
        # is noise - a Vietnamese track unlocks nothing.
        if not arabic and lang not in ("eng", "en"):
            continue
        row = {
            "source": "OpenSubtitles",
            "name": os.path.basename(str(item.get("url") or "")) or "Subtitle",
            "release": str(item.get("id") or ""),
            "lang": "ar" if arabic else "en",
            "url": item.get("url"),
            "format": "srt",
            "rating": 0,
        }
        (results if arabic else english).append(row)
    return results + english[:4]


# The classic opensubtitles.org REST search - the one VLC's VLSub plugin
# uses. Keyless; it wants an X-User-Agent it knows, and its path segments
# in alphabetical order (episode, imdbid, query, season, sublanguageid).
_OSORG_ROOT = "https://rest.opensubtitles.org/search/"
_OSORG_AGENT = "VLSub 0.10.2"


def _opensubtitles_org(query, deadline) -> list:
    """opensubtitles.org itself, not the Stremio addon in front of it.

    **The owner, 21 September 2026**: *"I am watching Dagashi Kashi and it
    showed me no arabic subtitles at all, then when I opened the
    Opensubtitles website I found these!!!!!"* - three Arabic .ass files
    for S01E02, all imported from Subscene. Measured that evening: every
    source here answered 0 rows for the episode, and the Stremio addon
    (_opensubtitles_v3) has **no** subtitles in any language for the show
    at all - it does not reach what the site carries. This search returned
    his three in 0.4s, and over his library it found Arabic the addon did
    not: Frieren S01E01 5 against 1, Jujutsu Kaisen S01E01 6 against an
    error, Attack on Titan S01E05 16 against 4, Breaking Bad S01E01 13
    against 3; never fewer. Downloaded through `fetch` unchanged - one
    WhisperTeam file came back as 416 Arabic cues.

    By IMDb id where there is one; by title otherwise. Every row states
    its own season and episode, and a row stating another is dropped."""
    imdb_id = str(query.get("imdb_id") or "")
    title = str(query.get("title") or "").strip()
    episode = query.get("episode")
    parts = []
    if episode:
        parts.append(f"episode-{int(episode)}")
    if imdb_id.startswith("tt") and imdb_id[2:].isdigit():
        parts.append(f"imdbid-{int(imdb_id[2:])}")
    elif title:
        parts.append("query-" + urllib.parse.quote(title.lower(), safe=""))
    else:
        return []
    if episode:
        parts.append(f"season-{int(query.get('season') or 1)}")
    parts.append("sublanguageid-ara")
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
    if timeout is None:
        return []
    request = urllib.request.Request(_OSORG_ROOT + "/".join(parts), headers={
        "User-Agent": _OSORG_AGENT, "X-User-Agent": _OSORG_AGENT})
    stop = net.deadline_in(timeout)
    with net.urlopen(request, timeout=timeout) as response:
        body = json.loads(net.read_text(response, stop))
    results = []
    for item in body if isinstance(body, list) else []:
        if not isinstance(item, dict) or not item.get("SubDownloadLink"):
            continue
        if not is_arabic_code(item.get("SubLanguageID") or item.get("ISO639")):
            continue
        if episode:
            try:
                if (int(item.get("SeriesEpisode") or 0) != int(episode)
                        or int(item.get("SeriesSeason") or 0) != int(query.get("season") or 1)):
                    continue
            except (TypeError, ValueError):
                continue
        fmt = str(item.get("SubFormat") or "").lower()
        results.append({
            "source": "OpenSubtitles",
            "name": str(item.get("SubFileName") or "Arabic subtitle")[:120],
            # The encode it was timed against, for _timeline_rank.
            "release": str(item.get("MovieReleaseName") or item.get("SubFileName") or "")[:120],
            "lang": "ar",
            "url": item["SubDownloadLink"],
            "format": "ass" if fmt in ("ssa", "ass") else (fmt or "srt"),
            "rating": int(float(item.get("SubDownloadsCnt") or 0)),
        })
    return results


_SC_RESULT_RE = re.compile(r'href="(subs/[^"]+\.html)"[^>]*>(.*?)</a>', re.S | re.I)
# **The page moved and this source answered nothing for every title.**
# Found 20 December 2026 on I Parry Everything S01E01: the table this used
# to read (<td>Arabic</td> ... href) is now one block per language,
# `<span>Arabic</span> <span><a id="download_ar" ... href="/subs/...">`, so
# the old pattern matched no row on any page. Measured after: Arabic for 11
# of its 12 episodes. A language nobody has asked for yet carries a
# Translate button in place of the link, and is not a file.
_SC_ARABIC_RE = re.compile(r'<a\b[^>]*\bid="download_ar"[^>]*\bhref="([^"]+)"', re.I)
_SC_LANGUAGE_RE = re.compile(r'<(?:a|button)\b[^>]*\bid="(?:download_)?ar"', re.I)
# What a result was translated *from*. One translated from Arabic has a
# person's Arabic as its original - and the site labels some of those
# "Aragonese": episode 2's is Moamen@sub's, the only Arabic it has there.
_SC_ARABIC_ORIGINAL_RE = re.compile(
    r'href="(subs/[^"]+)\.html"[^>]*>[^<]*</a>\s*\(translated from (?:Arabic|Aragonese)\)', re.I)


def _sc_url(href) -> str:
    """An address of the site's, whose links carry raw spaces and
    brackets on one page and escaped ones on another."""
    path = urllib.parse.quote(urllib.parse.unquote(html.unescape(href.strip())))
    return urllib.parse.urljoin("https://www.subtitlecat.com/", path)


_SC_MAX_PAGES = 6


def _is_title(title, name) -> bool:
    try:
        if indexers is not None:
            return bool(indexers.is_same_title(title, name))
    except Exception:
        pass
    return title_match.similarity(title, name) >= 0.30


def _subtitlecat(query, deadline) -> list:
    """SubtitleCat - searchable by title, carries Arabic for a wide
    catalogue because much of it is machine-translated.

    That is worth saying plainly in the UI rather than hiding: an
    auto-translated Arabic line is often serviceable and sometimes
    nonsense, and a user deserves to know which kind they picked. The
    `translated` flag rides along for exactly that."""
    title = query.get("title") or ""
    if not title:
        return []
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
    if timeout is None:
        return []
    search_url = ("https://www.subtitlecat.com/index.php?search="
                  + urllib.parse.quote_plus(_search_terms(query)))
    body = _get_text(search_url, timeout)
    originals = set(_SC_ARABIC_ORIGINAL_RE.findall(body))
    season, episode = int(query.get("season") or 1), query.get("episode")
    picked = []
    for path, label in _SC_RESULT_RE.findall(body):
        name = html.unescape(re.sub(r"<[^>]+>", "", label)).strip()
        # The search is loose (it answers with whatever shares a word), so
        # the name has to carry the title and not state another episode.
        plain = re.sub(r"[._]+", " ", name)
        if not _is_title(title, plain):
            continue
        if episode and (not _names_an_episode(plain)
                        or _names_other_episode(plain, season, episode)):
            continue
        picked.append((path, name))
    picked = picked[:_SC_MAX_PAGES]

    def arabic(row):
        path, name = row
        page_url = _sc_url(path)
        base = {"source": "SubtitleCat", "name": name or "Arabic subtitle",
                "release": name, "lang": "ar", "format": "srt", "rating": 0,
                "referer": page_url}
        step = net.step_timeout(deadline, DEFAULT_TIMEOUT)
        if step is None:
            return None, []
        try:
            stem = path[:-len(".html")]
            if stem in originals:
                # Read before it is offered: the label is the site's guess,
                # and a real Aragonese file is not Arabic.
                url = _sc_url(stem + "-orig.srt")
                text = decode(_get_bytes(url, step, page_url, MAX_SUBTITLE_BYTES))
                if len(_ARABIC_RANGE.findall(text or "")) > 200:
                    return True, [dict(base, url=url)]
                return True, []
            page = _get_text(page_url, step, referer=search_url)
        except Exception:
            return None, []
        link = _SC_ARABIC_RE.search(page)
        if link:
            return True, [dict(base, url=_sc_url(link.group(1)), translated=True)]
        return bool(_SC_LANGUAGE_RE.search(page)), []

    results, readable = [], []
    if picked:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(picked)) as pool:
            for known, rows in pool.map(arabic, picked):
                readable.append(known)
                results.extend(rows)
    # The way this source died the last time: pages that answer and hold
    # no Arabic entry of any kind. Said, so the next time is found.
    if False in readable and True not in readable:
        logs.warning("subtitles: SubtitleCat's pages have no Arabic entry this "
                     "can read - their layout may have changed")
    return results


# **AnimeTosho moved, and this source had been answering nothing.**
# Measured 7 November 2026, after the owner's "ALL arabic are gone" on One
# Piece: `feed.animetosho.org` is NXDOMAIN at Google's and Cloudflare's
# resolvers alike, so every search here raised before its first row - for
# every show, silently, behind run()'s except. `feed.animetosho.xyz`
# 308-redirects to feed.animetosho.net, which answers (20 rows for "one
# piece 1160" in 3.9s). The release pages moved with it, and an attachment
# is now a relative `/download/<id>/subs/file/<n>`, labelled either
# "Arabic [ara, ASS]" (Judas) or "ara [SRT]" (ToonsHub). The old absolute
# `animetosho.org/storage/attach/` shape is still read, in case a page
# carries it.
_AT_FEED = "https://feed.animetosho.net/json?q="
_AT_ATTACH_RE = re.compile(
    r'<a href="([^"]*(?:/storage/attach/|/subs/file/)[^"]*)"[^>]*>'
    r'([^<]{0,90})</a>', re.I)
_AT_LANG_RE = re.compile(r"\[(\w{2,3}),\s*(\w{2,4})\]")
_AT_LANG_BARE_RE = re.compile(r"^\s*(\w{2,3})\s*\[(\w{2,4})\]")

# How many release pages one search is allowed to open, and how many
# results are enough to stop early. Each page is a request; a search
# that opened every one of 47 matches would be most of the wait.
# Raised from 4/3 at the owner's ask for more Arabic on anime: this is
# the one source that actually carries it, so two more page fetches
# here buy more than any new source measured to date.
_AT_MAX_PAGES = 6
_AT_ENOUGH = 5


def _animetosho(query, deadline) -> list:
    """AnimeTosho, for the case the other sources are worst at: anime.

    Not a subtitle site - it indexes anime releases - but every release
    page lists the subtitle tracks *inside* the release as individually
    downloadable attachments, per language. Measured on a real seasonal
    episode (Solo Leveling S02E05): the ToonsHub multi-sub release
    carries 19 attachments including **Arabic [ara, ASS]** - actual
    scanlator-grade Arabic, keyless, for an episode every subtitle site
    measured had nothing for. This is the anime path.

    The first version of this source returned the article *page* URL
    with a `needs_page` flag that nothing ever resolved, so every one of
    its results failed to download - a source that answers and can never
    deliver. The page walk happens here now, bounded, and what comes
    back is the direct attachment URL (xz-compressed - see _unpack)."""
    title = query.get("title") or ""
    episode = query.get("episode")
    if not title or not episode:
        return []
    season = int(query.get("season") or 1)
    episode = int(episode)

    def feed(terms):
        timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
        if timeout is None:
            return []
        try:
            body = json.loads(_get_text(_AT_FEED + urllib.parse.quote_plus(terms), timeout))
        except Exception:
            return []
        return body if isinstance(body, list) else []

    def episode_stated(name, number):
        # "EP1160" (ToonsHub) and "S02E05." as well as "- 05" and "S01E1160".
        return re.search(rf"(?:^|[\s\-_\[(e.]|ep)0?{int(number)}(?:v\d)?(?=[\s\-_\]).]|$)",
                         name, re.I)

    def keep(rows, number, overall_number, season_stated):
        # Not another season's episode of the same number either: once the
        # feed answered again, Frieren S01E05 drew three "S02E05" releases.
        out = []
        for row in rows:
            name = str(row.get("title") or "")
            if (not episode_stated(name, number)
                    or _names_other_episode(name, season, episode, overall_number)
                    or title_match.similarity(title, name) <= 0.2):
                continue
            if season_stated and not (_NAME_SXE_RE.search(name) or season in (
                    {int(s) for s in _NAME_SEASON_RE.findall(name)}
                    | (indexers.stated_seasons(name) if indexers is not None else set()))):
                continue
            out.append(row)
        return out

    # A long-running show is released under its broadcast number: One
    # Piece S23E05 is "One Piece - 1160" in every group's name, and "One
    # Piece 05" is episode 5 of 1999 (episode_order). So where there is
    # such a number it is asked too, beside the season's own - both,
    # because a seasonal show splits between them: Solo Leveling S02E05 is
    # SubsPlease's "- 17" (English only) and PacMan's multi-sub "S02E05".
    # Under the season's number a release must then say which season it
    # is, since a bare "- 05" there is season 1's, or One Piece's of 1999.
    overall = _overall_query(query, deadline)
    number = overall["episode"] if overall else None

    def season_pass():
        # The fansub numbering, not S01E05: these releases write "Title -
        # 05" or "S02E05" under the show's own season, and the plain form
        # matches both (the feed's search is a text search).
        rows = feed(f"{title} {episode:02d}")
        if not rows and season > 1:
            # Nothing under the plain form - the release may be filed only
            # under SxxEyy. One extra request, and only on a miss.
            rows = feed(f"{title} S{season:02d}E{episode:02d}")
        return keep(rows, episode, number, bool(overall))

    if overall:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            broadcast = pool.submit(lambda: keep(feed(f"{title} {number:02d}"),
                                                 number, number, False))
            seasonal = pool.submit(season_pass)
            merged = broadcast.result() + seasonal.result()
    else:
        merged = season_pass()
    candidates, links = [], set()
    for row in merged:
        if row.get("link") and row["link"] not in links:
            links.add(row["link"])
            candidates.append(row)

    # Multi-sub groups first - they are the ones that carry Arabic at
    # all, and page fetches are the budget being spent.
    candidates.sort(key=lambda r: 0 if re.search(
        r"multi|toonshub|erai", str(r.get("title") or ""), re.I) else 1)

    # `link` is the release's AnimeTosho page; `article_url` is now often
    # another site's (nekobt.to), which lists no attachments.
    picked = [row for row in candidates if row.get("link")][:_AT_MAX_PAGES]

    def attachments(row):
        timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
        if timeout is None:
            return []
        try:
            page = _get_text(row["link"], timeout)
        except Exception:
            return []
        release = str(row.get("title") or "")[:110]
        found_rows = []
        for href, label in _AT_ATTACH_RE.findall(page):
            label = label.strip()
            found = _AT_LANG_RE.search(label) or _AT_LANG_BARE_RE.search(label)
            code = (found.group(1).lower() if found else "")
            if not is_arabic_code(code) and "arab" not in label.lower():
                continue
            found_rows.append({
                "source": "AnimeTosho",
                "name": f"{label} — {release}",
                "release": release,
                "lang": "ar",
                "url": urllib.parse.urljoin(row["link"], href),
                "format": (found.group(2).lower() if found else "ass"),
                "rating": int(row.get("seeders") or 0),
            })
        return found_rows

    # The pages together, not in a row: each is 0.5-2s on the new host,
    # and six in a row was most of the budget. Kept in the feed's order.
    results = []
    if picked:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(picked)) as pool:
            for found_rows in pool.map(attachments, picked):
                results.extend(found_rows)
    return results[:_AT_ENOUGH * 2]


def _subdl(query, deadline) -> list:
    """SubDL, once the owner has pasted a key in Settings (API Keys).

    Dark without one on purpose - the key field exists precisely so this
    can light up without a new build. Asked by IMDb id first, which
    cannot match the wrong title the way a name search can."""
    key = app_settings.get_subdl_key()
    if not key:
        return []
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
    if timeout is None:
        return []
    params = {"api_key": key, "languages": "AR", "subs_per_page": "30"}
    if query.get("imdb_id"):
        params["imdb_id"] = query["imdb_id"]
    else:
        params["film_name"] = query.get("title") or ""
    if query.get("episode"):
        params["type"] = "tv"
        params["season_number"] = str(int(query.get("season") or 1))
        params["episode_number"] = str(int(query["episode"]))
    else:
        params["type"] = "movie"
    url = "https://api.subdl.com/api/v1/subtitles?" + urllib.parse.urlencode(params)
    body = json.loads(_get_text(url, timeout))
    if not isinstance(body, dict) or not body.get("status"):
        return []
    results = []
    # **Every row the API returned used to be accepted unchecked**, and
    # that is the owner's "the subtitles fetching from SubDL is not
    # accurate at all!!" (23 August 2026). `lang` and `format` were both
    # hardcoded - so a row in any language was labelled Arabic, and an
    # .ass was labelled .srt - and neither the episode nor the title was
    # ever compared against what was asked for. This was the only one of
    # the four sources checking nothing: AnimeTosho, SubtitleCat and
    # OpenSubtitles each verify something. And because `_rank` sorts by
    # language first and every SubDL row *claimed* Arabic, whatever it
    # returned sorted to the top of the panel and got auto-applied.
    want_season = int(query.get("season") or 0) or None
    want_episode = int(query.get("episode") or 0) or None
    wanted_title = str(query.get("title") or "").strip()
    overall = False         # the broadcast number, asked once on first need
    show_page = _subdl_show_page(body, want_season)
    for item in body.get("subtitles") or []:
        if not isinstance(item, dict):
            continue
        path = str(item.get("url") or "")
        if not path:
            continue
        # The row's *own* language, not the one we asked for. A missing
        # field is trusted (the query said AR), a present-and-wrong one
        # is dropped.
        code = item.get("language") or item.get("lang")
        if code and not is_arabic_code(code):
            continue
        # The row's own episode, where it states one. SubDL answers a
        # season query with the whole season for some releases, and a
        # pack row carries no numbers at all - which stays allowed,
        # because that is a real subtitle for the episode, just not one
        # that says so.
        if want_episode is not None:
            row_ep = item.get("episode")
            if row_ep not in (None, "") and int(row_ep or 0) != want_episode:
                continue
            row_season = item.get("season")
            if want_season and row_season not in (None, "") \
                    and int(row_season or 0) != want_season:
                continue
        name = str(item.get("release_name") or item.get("name") or "Arabic subtitle")
        # The episode the *name* states, for the rows whose fields state
        # none - see _names_other_episode.
        if want_episode is not None:
            if overall is False:
                overall_query = _overall_query(query, deadline)
                overall = overall_query["episode"] if overall_query else None
            if _names_other_episode(name, want_season or 1, want_episode, overall):
                continue
        # A name search (no IMDb id) can answer with a different title
        # entirely - the id search cannot, so it is exempt.
        if not query.get("imdb_id") and wanted_title and indexers is not None:
            try:
                if not indexers.is_same_title(wanted_title, name):
                    continue
            except Exception:
                pass
        link = urllib.parse.urljoin("https://dl.subdl.com/", path)
        # "[1 ~ 27] Complete" is one zip for the season, and with nothing to
        # say which episode was wanted _unpack took its largest file. The
        # fragment is never sent (see _subsource).
        want = None
        if want_episode is not None and _names_a_pack(name):
            want = [want_season or 1, want_episode, overall or None]
            link += f"#S{want[0]:02d}E{want_episode:02d}"
        results.append({
            "source": "SubDL",
            "name": name[:120],
            "release": name[:120],
            "lang": str(code or "ar").lower()[:5],
            # The API hands back a site-relative path; the files live on
            # the dl host, zipped.
            "url": link,
            "want": want,
            # For a browser, when the downloads are used up (adopt).
            "page": _subdl_page(item) or show_page,
            "episode": ([want_season or 1, want_episode, overall or None]
                        if want_episode is not None else None),
            # Read off the row rather than asserted: an .ass handed to
            # mpv named .srt is the bug that silently broke every .ass
            # from every source once already (see _parse_ass).
            "format": (str(item.get("format") or "").lower().lstrip(".")
                       or format_of(name) or "srt"),
            "rating": 0,
        })
    return results


_SUBDL_SITE = "https://subdl.com"
_SEASON_WORDS = ("first", "second", "third", "fourth", "fifth", "sixth",
                 "seventh", "eighth", "ninth", "tenth")


def _subdl_page(item) -> str:
    """The row's own page, when the API names it. The field is not in its
    documentation, so the show's page stands behind it."""
    path = str(item.get("subtitlePage") or "")
    return _SUBDL_SITE + path if path.startswith("/s/") else ""


def _subdl_show_page(body, season) -> str:
    """The show's Arabic list for one season, or the title's own page. Any
    word serves for the name part - the site redirects to the right one -
    but it cannot be left out (404, 29 December 2026)."""
    shows = body.get("results")
    show = shows[0] if isinstance(shows, list) and shows else None
    number = re.sub(r"\D", "", str((show or {}).get("sd_id") or "")) \
        if isinstance(show, dict) else ""
    if not number:
        return ""
    page = f"{_SUBDL_SITE}/subtitle/sd{number}/title"
    if season and 1 <= season <= len(_SEASON_WORDS):
        page += f"/{_SEASON_WORDS[season - 1]}-season/arabic"
    return page


# SubSource - Subscene's successor, and where the Arabic anime translators
# post (medo_ma, Animestarz...).
#
# **The owner, 20 December 2026**: SubDL was all he had for I Parry
# Everything, and it had handed out its downloads for the day (429 until
# midnight UTC). OpenSubtitles holds Arabic for 2 of the 12 episodes and
# AnimeTosho's 86 release pages for none; SubSource lists all 12. Its key is
# free, 60 requests a minute and 7,200 a day, asked for in Settings beside
# SubDL's - the field had been there, feeding nothing.
#
# The API (subsource.net/api-docs) files one entry per *season*, and a
# season's subtitles come back together: the episode is only in each row's
# release names, so a row that states no episode is dropped unless it holds
# several files, and a several-file zip is opened at the episode wanted
# (_member_for).
_SS_API = "https://api.subsource.net/api/v1"
_SS_ENTRIES = {}            # (imdb id or title, season) -> SubSource's id
_SS_KEY_REFUSED = set()     # keys it answered 401 to, so it is said once


def _subsource_json(path, params, deadline):
    """(the answer's rows, how many pages there are) - ([], 0) when there
    is nothing, which a 404 also means."""
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
    url = f"{_SS_API}{path}?{urllib.parse.urlencode(params)}"
    if timeout is None or refused(url):
        return [], 0
    try:
        body = json.loads(_get_text(url, timeout))
    except urllib.error.HTTPError as error:
        if error.code == 429:
            _note_refusal(url, error)
        elif error.code in (401, 403):
            key = app_settings.get_subsource_key()
            if key not in _SS_KEY_REFUSED:
                _SS_KEY_REFUSED.add(key)
                logs.warning(f"subtitles: SubSource refused the key in "
                             f"Settings ({error.code})")
        elif error.code != 404:
            raise
        return [], 0
    body = body if isinstance(body, dict) else {}
    data = body.get("data")
    pages = (body.get("pagination") or {}).get("pages")
    return ([row for row in data if isinstance(row, dict)]
            if isinstance(data, list) else []), int(pages or 1)


# A page is 100 rows at most. One Piece is one season there and its first
# page held nothing for episode 892.
_SS_MAX_PAGES = 8
# The whole season comes back whichever episode is asked for, so the next
# episode reads the same answer: One Piece is 8 requests of the 60 a minute.
_SS_ROWS_TTL_S = 600
_SS_ROWS = {}               # entry id -> (when, rows)


def _subsource_rows(entry, deadline) -> list:
    """Every Arabic row of one entry, the pages after the first together."""
    kept = _SS_ROWS.get(entry)
    if kept and time.monotonic() - kept[0] < _SS_ROWS_TTL_S:
        return kept[1]

    def page(number):
        return _subsource_json("/subtitles", {
            "movieId": entry, "language": "arabic", "limit": 100,
            "page": number}, deadline)

    rows, pages = page(1)
    whole = pages > 0
    rest = range(2, min(pages, _SS_MAX_PAGES) + 1)
    if rest:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for more, answered in pool.map(page, rest):
                rows.extend(more)
                whole = whole and answered > 0
    if whole:                   # a list cut short by a refusal is not kept
        _SS_ROWS[entry] = (time.monotonic(), rows)
    return rows


def _subsource_entry(query, deadline):
    """SubSource's id for this film or this season of the show, or None."""
    season = int(query.get("season") or 1) if query.get("episode") else None
    imdb, title = query.get("imdb_id"), str(query.get("title") or "").strip()
    if not imdb and not title:
        return None
    known = (imdb or title.lower(), season)
    if known in _SS_ENTRIES:
        return _SS_ENTRIES[known]
    params = {"searchType": "imdb", "imdb": imdb} if imdb \
        else {"searchType": "text", "q": title}
    if season:
        params["season"] = season
    elif not imdb and query.get("year"):
        params["year"] = query["year"]
    rows, _pages = _subsource_json("/movies/search", params, deadline)
    if not imdb:
        rows = [r for r in rows if title_match.similarity(
            title, str(r.get("title") or "")) >= 0.85]
    if season:
        # The season it says it is, never a neighbour's.
        rows = [r for r in rows if str(r.get("season") or "") == str(season)]
    found = rows[0].get("movieId") if rows else None
    if found:
        _SS_ENTRIES[known] = found
    return found


def _subsource(query, deadline) -> list:
    """Dark without a key, like _subdl."""
    if not app_settings.get_subsource_key():
        return []
    episode = int(query.get("episode") or 0) or None
    season = int(query.get("season") or 1)
    overall = None
    entry = _subsource_entry(query, deadline)
    by_season = entry is not None
    if episode and season > 1:
        # A long anime may be filed as one season there (_overall_query).
        numbered = _overall_query(query, deadline)
        overall = numbered["episode"] if numbered else None
        if entry is None and numbered:
            entry = _subsource_entry(numbered, deadline)
    if entry is None:
        return []

    def another(name):
        # Filed by season, "S02E10" is season 2's tenth: Breaking Bad's
        # S02E03 is also the tenth ever, and took S02E10's subtitles.
        if by_season and overall and overall != episode and (season, overall) in {
                (int(s), int(e)) for s, e in _NAME_SXE_RE.findall(name)}:
            return True
        return _names_other_episode(name, season, episode, overall)

    playing = str(query.get("release") or "")
    results = []
    for item in _subsource_rows(entry, deadline):
        number, code = item.get("subtitleId"), item.get("language")
        if not number or (code and not is_arabic_code(code)):
            continue
        names = item.get("releaseInfo") or []
        names = [str(n).strip() for n in ([names] if isinstance(names, str) else names)
                 if str(n or "").strip()]
        files = item.get("files")       # blank on rows imported from Subscene
        if episode:
            stated = [n for n in names if _names_an_episode(n)]
            if stated:
                names = [n for n in stated if not another(n)]
                if not names:
                    continue
            elif files == 1 or not files and not any(
                    str(season) in {str(int(s)) for s in _NAME_SEASON_RE.findall(n)}
                    for n in names):
                continue
        # One subtitle can name several releases it fits; the one nearest
        # the file being played is the one to show and rank by.
        name = min(names, key=lambda n: _timeline_rank(n, playing)) \
            if names else "Arabic subtitle"
        url = f"{_SS_API}/subtitles/{number}/download"
        row = {"source": "SubSource", "name": name[:120], "release": name[:120],
               # Known once the zip is open - see fetch.
               "lang": "ar", "url": url, "format": "",
               "rating": int(item.get("downloads") or 0)}
        if episode:
            row["want"] = [season, episode, overall]
            if files != 1:
                # One zip, a different subtitle per episode: the fragment
                # is never sent, and keeps them apart in _FETCHED.
                row["url"] = f"{url}#S{season:02d}E{episode:02d}"
        results.append(row)
    return results


# TheSubtitleDB (api.thesubtitledb.org), no key and no account.
#
# **The owner, 29 December 2026**: "the damn subdl had no more credits,
# find me another site that has Arabic subtitles for the anime I am
# watching". It gives an address 500 downloads an hour where SubDL gives a
# number a day (_REFUSED_UNTIL). Measured that evening: an answer in 0.3s
# (20s twice in about 200), and Arabic for 13 of Mission: Yozakura Family's 51 episodes (S01E01-03 and E10, S02E01,
# E15-17, E19-23), Black Clover S02E13 11, Vikings S01E01 43, Attack on
# Titan S01E05 33. Nothing for Yozakura S01E11-27: SubDL alone had those.
#
# Its terms want its credit where a user can find it: Settings carries it
# under the subtitle keys (TSDB_CREDIT). Do not remove that line.
_TSDB_API = "https://api.thesubtitledb.org"
TSDB_CREDIT = ("This product uses the TSDB API but is not endorsed by or "
               "affiliated with TSDB.")
TSDB_URL = "https://thesubtitledb.org"
_TSDB_MAX_ROWS = 30             # The Dark Knight has 104


def _thesubtitledb_items(imdb_id, season, episode, deadline):
    """Its Arabic rows for a film or an episode, None when it has no such
    episode (a 404)."""
    path = f"/v1/by-imdb/{urllib.parse.quote(imdb_id, safe='')}"
    if episode:
        path += f"/season/{int(season or 1)}/episode/{int(episode)}"
    url = f"{_TSDB_API}{path}?lang=ar&limit=100"
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
    if timeout is None or refused(url):
        return []
    try:
        body = json.loads(_get_text(url, timeout))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        if error.code == 429:
            _note_refusal(url, error)
            return []
        raise
    block = (body if isinstance(body, dict) else {}).get("subtitles")
    items = block.get("items") if isinstance(block, dict) else None
    return [i for i in items or [] if isinstance(i, dict)]


def _thesubtitledb(query, deadline) -> list:
    imdb_id = str(query.get("imdb_id") or "")
    if not imdb_id.startswith("tt"):
        return []
    season = int(query.get("season") or 1)
    episode = int(query.get("episode") or 0) or None
    items = _thesubtitledb_items(imdb_id, season, episode, deadline)
    overall = None
    if episode and season > 1 and items != []:
        # One Piece is one long season there (S21E01 is a 404, S01E892 has
        # ten), and a fansub's name counts the same way inside a season:
        # Black Clover S02E13's rows are all "- 064".
        numbered = _overall_query(query, deadline)
        overall = numbered["episode"] if numbered else None
        if items is None and numbered:
            items = _thesubtitledb_items(imdb_id, 1, overall, deadline)
    playing = str(query.get("release") or "")
    results = []
    for item in items or []:
        url = str(item.get("download_url") or "")
        if not url.startswith(_TSDB_API + "/") \
                or not is_arabic_code(item.get("language")):
            continue
        # A row fitting several releases names one to a line.
        names = [n.strip() for n in str(item.get("release_name") or "").splitlines()
                 if n.strip()] or ["Arabic subtitle"]
        if episode:
            # Vikings S01E01 held a "Vikings.S02E02" among its 43. With no
            # broadcast number to read "- 064" by, only a name stating its
            # season as well can be called another episode.
            names = [n for n in names
                     if not _names_other_episode(n, season, episode, overall)
                     or (season > 1 and not overall and not _NAME_SXE_RE.search(n))]
            if not names:
                continue
        name = min(names, key=lambda n: _timeline_rank(n, playing))[:120]
        row = {"source": "TheSubtitleDB", "name": name, "release": name,
               "lang": "ar", "url": url,
               "format": str(item.get("format") or "").lower().replace("ssa", "ass"),
               "rating": 0}
        # Not folded with OpenSubtitles' copy of the same file: none of 13
        # file numbers known from there is an id here.
        if item.get("ai") or item.get("ai_transcribed"):
            row["translated"] = True
        results.append(row)
    results.sort(key=lambda r: _timeline_rank(r["name"], playing))
    return results[:_TSDB_MAX_ROWS]


# The same episode, numbered the way OpenSubtitles files a long anime.
#
# **The owner, 7 November 2026**: One Piece is seasons here and "one very
# long season" on OpenSubtitles. Measured: opensubtitles.org answers 0
# rows for any One Piece season past the first and files everything as
# S01E<broadcast number>; the Stremio addon the same. episode_order turns
# Cinemeta's S21E01 into 892 (not the 891 that counting Cinemeta's seasons
# gives - see its docstring), and these two ask for S01E892 beside the
# season-numbered question, which still runs as before.
#
# Safe to ask of any show: OpenSubtitles holds an S01E<n> past the end of
# Cinemeta's first season only when it numbers the run continuously, and
# then S01E<n> *is* the n-th episode. Breaking Bad S02E01 asks for S01E08,
# which does not exist; on five shows numbered by season the overall number
# equalled counting the seasons for every episode (episode_order).

def _overall_query(query, deadline):
    """`query` asking for season 1, episode <broadcast number>, or None
    when that would be the question already asked (season 1) or there is
    no number to ask with."""
    try:
        season, episode = int(query.get("season") or 0), int(query.get("episode") or 0)
        if season < 2 or episode < 1 or not query.get("imdb_id") or episode_order is None:
            return None
        timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT)
        if timeout is None:
            return None
        number = episode_order.overall_number(query["imdb_id"], season, episode, timeout)
        if not number or number == episode:
            return None
        return dict(query, season=1, episode=number, overall_of=(season, episode))
    except Exception:
        return None


def _opensubtitles_v3_overall(query, deadline) -> list:
    overall = _overall_query(query, deadline)
    return _opensubtitles_v3(overall, deadline) if overall else []


def _opensubtitles_org_overall(query, deadline) -> list:
    overall = _overall_query(query, deadline)
    return _opensubtitles_org(overall, deadline) if overall else []


# What a subtitle's release name says about its episode. Not indexers'
# reader: that one reads one to three digits ("One Piece - 1143" states
# nothing to it) and takes "[1 ~ 61]" as a pack covering S22E59.
_NAME_SXE_RE = re.compile(r"\bS(\d{1,2})[\s._-]?E(\d{1,4})(?!\d)", re.I)
_NAME_EP_RE = re.compile(
    r"(?:(?<![\w.])-\s*|\bE(?:P|pisode)?[\s._]?)(\d{1,4}(?:\.\d)?)(?:v\d)?(?![\d.]*\d)", re.I)
_NAME_SEASON_RE = re.compile(r"\b(?:S|Season\s?)(\d{1,2})(?![\dE])", re.I)
# "S01E02 - 05", a pack named by its first episode (SubSource's medo_ma row).
# Only with nothing but tags after it: "S01E02 - 99 Problems" is a title.
_NAME_SXE_RANGE_RE = re.compile(
    r"\bS(\d{1,2})[\s._-]?E(\d{1,4})\s*(?:~|-|to)\s*E?(\d{1,4})(?=\s*(?:$|[\[(]))", re.I)
_NAME_RANGE_RE = re.compile(r"(?<![\d.])(\d{1,4})\s*(?:~|-|to)\s*(\d{1,4})(?![\d.]*\d)", re.I)


def _names_a_pack(name) -> bool:
    """True when `name` states a run of episodes: "S01E01-E12", "[1 ~ 27]"."""
    try:
        text = indexers._strip_noise(name) if indexers is not None else name
    except Exception:
        text = name
    pack = _NAME_SXE_RANGE_RE.search(text)
    if pack:
        return int(pack.group(2)) < int(pack.group(3))
    return not _NAME_SXE_RE.search(text) and any(
        int(a) < int(b) for a, b in _NAME_RANGE_RE.findall(text))


def _names_other_episode(name, season, episode, overall=None) -> bool:
    """True when `name` positively states an episode that is not this one.

    **The owner's screenshot, 7 November 2026**: One Piece S22E59, and every
    Arabic row on the panel was SubDL's and none was 1144 - "One Piece -
    1143", "- 1128.5", "- 1122", "- 1121", "- 1120". SubDL answers a season
    question with the season (13 rows here), most of them marked
    `full_season` with no episode, which `_subdl` let through as packs.
    Their names state an episode; it was never read.

    This episode is S<season>E<episode>, or S01E<overall> / a bare <overall>
    where the show has a broadcast number (episode_order) - fansub names
    write One Piece as "- 1144". A range has to cover it: by the broadcast
    number when there is one ("[East Blue Saga][1 ~ 61]" covers 59 but not
    1144), within the season when the name states that season. A name that
    states nothing ("One Piece Arabic") is not contradicting anything, and
    stays."""
    try:
        season, episode = int(season or 1), int(episode)
        overall = int(overall) if overall and int(overall) != episode else None
        text = name
        if indexers is not None:
            try:
                text = indexers._strip_noise(name)       # 1080p, x265, 10bit...
            except Exception:
                text = name
        pack = _NAME_SXE_RANGE_RE.search(text)
        if pack and int(pack.group(2)) < int(pack.group(3)):
            first, last = int(pack.group(2)), int(pack.group(3))
            return not ((int(pack.group(1)) == season and first <= episode <= last)
                        or (overall is not None and first <= overall <= last))
        marked = _NAME_SXE_RE.findall(text)
        if marked:
            return not any((int(s), int(e)) in {(season, episode), (1, overall), (season, overall)}
                           for s, e in marked)
        ranges = [(int(a), int(b)) for a, b in _NAME_RANGE_RE.findall(text) if int(a) < int(b)]
        if ranges:
            # A bare "S21" before the range ("One piece S21 1-100", a SubDL
            # row) is a season indexers.stated_seasons does not read.
            stated = {int(s) for s in _NAME_SEASON_RE.findall(text)}
            if indexers is not None:
                try:
                    stated |= indexers.stated_seasons(name)
                except Exception:
                    pass
            want = overall if (overall and season not in stated) else episode
            return not any(a <= want <= b for a, b in ranges)
        numbers = _NAME_EP_RE.findall(text)
        if numbers:
            # "Sousou no Frieren 2nd Season - 05" is not S01E05 (AnimeTosho
            # offered it for exactly that). A name stating seasons, none of
            # them this one, is another season's episode of that number.
            stated = {int(s) for s in _NAME_SEASON_RE.findall(text)}
            if indexers is not None:
                try:
                    stated |= indexers.stated_seasons(name)
                except Exception:
                    pass
            if stated and season not in stated and not (overall and 1 in stated):
                return True
            return not any(float(n) in (episode, overall) for n in numbers)
        return False
    except Exception:
        return False


def _names_an_episode(name) -> bool:
    """Whether a release name states any episode at all."""
    return _names_other_episode(name, 98, 99999)


def _search_terms(query) -> str:
    """What to type into a search box for this episode."""
    title = query.get("title") or ""
    if query.get("episode"):
        season = int(query.get("season") or 1)
        return f"{title} S{season:02d}E{int(query['episode']):02d}"
    if query.get("year"):
        return f"{title} {query['year']}"
    return title


# Ordered by how well they measured. Each is called inside its own
# try/except: one source failing must never empty the list. SubDL leads
# because it is the one keyed source - a result from it was asked for by
# name, with a pasted credential, and outranks scraping.
_SOURCES = (
    ("SubDL", _subdl),
    ("SubSource", _subsource),
    ("OpenSubtitles", _opensubtitles_v3),
    # The site itself, under the same name its rows carry - the panel
    # groups by it, SOURCE_PRIORITY puts it first, and the download
    # dialog's "prefer" choice matches on it (see _opensubtitles_org).
    ("OpenSubtitles", _opensubtitles_org),
    # The same two, numbered as one long season - see _overall_query.
    ("OpenSubtitles", _opensubtitles_v3_overall),
    ("OpenSubtitles", _opensubtitles_org_overall),
    ("TheSubtitleDB", _thesubtitledb),
    ("SubtitleCat", _subtitlecat),
    ("AnimeTosho", _animetosho),
)


def sources() -> tuple:
    """Source names, for the UI to group results under - each once, as
    two searches answer under OpenSubtitles."""
    return tuple(dict.fromkeys(name for name, _ in _SOURCES))


def testing() -> bool:
    """A test run, which may ask no subtitle site for anything (CLAUDE.md
    rule 15): his sites count what he downloads in a day."""
    return os.environ.get("ATOMIC_NO_SUBTITLES") == "1"


def search(title, *, year=None, season=None, episode=None, imdb_id=None,
           kind="series", deadline=None, on_partial=None, release=None) -> list:
    """Arabic subtitles for this episode or film, best match first.

    The sources run together, not in a row: AnimeTosho now walks release
    pages and SubtitleCat walks result pages, so serially this was the
    sum of every page fetch and the last source regularly fell off the
    deadline. Four short-lived threads, one per source - the same shape
    streams.find_streams uses, and for the same reason.

    Never raises, never returns None."""
    if testing():
        return []
    if deadline is None:
        deadline = net.deadline_in(24)
    # `release` is the *name of the file being played*, and it is only
    # ever used for ranking (see _timeline_rank): a subtitle cut against
    # the same encode is the one that lines up. No source is asked for
    # it, so a caller that does not know it loses nothing.
    query = {"title": title or "", "year": year, "season": season,
             "episode": episode, "imdb_id": imdb_id, "kind": kind,
             "release": release or ""}

    def run(pair):
        name, source = pair
        try:
            return source(query, deadline) or []
        except Exception as error:
            # Its kind only: SubDL's address carries the key. Two sources
            # have died behind this line without a word (AnimeTosho's
            # move, SubtitleCat's).
            logs.info(f"subtitles: {name} did not answer "
                      f"({type(error).__name__}{getattr(error, 'code', '') or ''})")
            return []

    # Reported as each source lands, not once at the end.
    #
    # **Measured 21 August 2026, Frieren S01E05 cold:** OpenSubtitles
    # answered 4 rows in 0.61s, SubDL 0 in 0.00s, SubtitleCat 0 in
    # 3.68s, AnimeTosho 5 in 4.15s. Waiting for all four meant the list
    # sat empty for four seconds while usable Arabic had been in hand
    # after six tenths of one. `on_partial` gets the ranked list so far
    # after every source reports, so the panel fills as answers arrive
    # and the slow ones only ever *add* to it.
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(_SOURCES)) as pool:
        futures = [pool.submit(run, pair) for pair in _SOURCES]
        for future in concurrent.futures.as_completed(futures):
            try:
                results.extend(future.result() or [])
            except Exception:
                continue        # one dead source is not a dead search
            if on_partial is not None and results:
                try:
                    on_partial(_rank(list(results), query))
                except Exception:
                    pass        # a caller that cannot draw must not stop the search
    return _rank(results, query)


# Which source's rows lead, once language has had its say.
#
# **OpenSubtitles first** - the owner's ask, 23 August 2026: "in the
# subtitles list, make Opensubtitles on the top of the list."
#
# This is the only ordering that reaches the screen, and that is worth
# stating because two others look like they should. `_SOURCES` below is
# ASK order and is inert: every source is submitted at once and consumed
# by `as_completed`, so its tuple order changes nothing. The panel then
# groups by source in dict-insertion order, which means group order is
# the order each source's first row appears in *this* ranking. So the
# panel's group order was previously decided by whichever source happened
# to answer fastest - non-deterministic run to run, the same shape as the
# "22 / 10 / 16 rows" defect CLAUDE.md rule 7 records.
#
# **Below the Arabic term, never above it.** At index 0 this would lift
# OpenSubtitles' English rows over real Arabic from SubDL or AnimeTosho,
# which reverses the standing rule that English exists here only as
# feedstock for the translator.
#
# **And above the timeline term, from 5 September 2026** - the owner,
# asking for the second time: "make the Opensubtitle always on the top of
# the list and the auto loaded not the SubDL." It was already at index 0
# here and still did not lead the panel, because `_rank` sorted
# `_timeline_rank` first: a SubDL row whose release name happened to
# share a tag with the file being played scored 0 or 1 against an
# OpenSubtitles row's 2, and won on a term that had had its say before
# the source was ever consulted. "Always" is what he asked for twice, so
# the source now leads and the timeline orders *within* it - which is
# where it still earns its keep, since two OpenSubtitles rows for one
# episode are exactly the case it was written for.
#
# SubtitleCat is last from 20 December 2026. It stood ahead of AnimeTosho
# while it answered nothing at all; now that it answers, most of it is
# machine translation, and that does not go above a release's own Arabic.
#
# TheSubtitleDB stands ahead of SubDL (29 December 2026) because the fit
# pass downloads in this order and stops at three that fit: what it finds
# there is taken from no daily limit, and SubDL's had run out by 18:47.
SOURCE_PRIORITY = {"OpenSubtitles": 0, "TheSubtitleDB": 1, "SubDL": 2,
                   "SubSource": 3, "AnimeTosho": 4, "SubtitleCat": 5}


# The words in a release name that decide whether two files share a
# timeline. A subtitle is cut against *one* encode: a Disney+ WEB-DL and
# a Blu-ray of the same episode differ by the length of a distributor
# logo, and two fansubs of the same source differ by where they trim the
# opening. So these are the tags worth comparing, and nothing else in a
# release name is.
_SOURCE_TAG_RE = re.compile(
    r"\b(dsnp|amzn|nf|hulu|cr|crunchyroll|hidive|bili|iqiyi|adn|"
    r"web-?dl|web-?rip|webrip|bd-?rip|bdrip|blu-?ray|bluray|bd|hdtv|dvd)\b",
    re.I)
# The scanlation/encode group, which is the strongest single signal: the
# same group cutting the same episode times its own subtitles to it.
_GROUP_TAG_RE = re.compile(r"^\s*[\[\(]([^\]\)]{1,32})[\]\)]")


def _timeline_rank(name: str, playing: str) -> int:
    """How likely a subtitle named `name` is to be in sync with the
    release named `playing`. 0 best, 3 worst.

    **The owner, 24 August 2026: "fix the subtitles always do not fit
    the timing".** Nothing in this module has ever compared a subtitle
    against the file it is going to be laid over - `_rank` sorted on
    language, source, episode match and the source's own rating, all of
    which are about whether it is the right *episode* and none of which
    are about whether it is the right *cut*. Two Arabic subtitles for
    the same episode, one timed to a Crunchyroll WEB-DL and one to a
    Blu-ray, sorted purely by which site published them.

    No score at all when the caller does not say what is playing, which
    keeps every existing caller behaving exactly as before."""
    if not playing or not name:
        return 1                # nothing to compare: neither better nor worse
    name, playing = name.lower(), playing.lower()
    group = _GROUP_TAG_RE.search(name)
    playing_group = _GROUP_TAG_RE.search(playing)
    if group and playing_group and group.group(1).strip() == playing_group.group(1).strip():
        return 0                # same group, same cut
    tags = {t.lower() for t in _SOURCE_TAG_RE.findall(name)}
    playing_tags = {t.lower() for t in _SOURCE_TAG_RE.findall(playing)}
    if tags and playing_tags and tags & playing_tags:
        return 1                # same distributor/source
    if tags and playing_tags:
        return 3                # both named a source and they disagree
    return 2                    # one side says nothing


_OPENSUBTITLES_FILE_RE = re.compile(r"opensubtitles\.org/.*?/file/(\d+)|"
                                    r"strem\.io/.*?/file/(\d+)", re.I)


def row_identity(url) -> str:
    """What makes two rows the same subtitle.

    **One OpenSubtitles file arrives twice** (17 November 2026): the
    Stremio addon (`subs5.strem.io/.../file/1955914968`) and the site's
    own search (`dl.opensubtitles.org/.../file/1955914968.gz`) are the
    same file under two urls, so his Silicon Valley S04E08 listed its
    three Arabic subtitles six times. The file id is the identity for
    both; every other url is its own."""
    text = str(url or "")
    match = _OPENSUBTITLES_FILE_RE.search(text)
    if match:
        return "opensubtitles:" + (match.group(1) or match.group(2))
    return text


def _rank(results, query) -> list:
    """Arabic before anything else, then the source, then the release it
    is timed to, then exact episode match, then a real translation over a
    machine one, then whatever the source rated it.

    Language leads because English results exist here only as feedstock
    for the AI translator - useful, but never ahead of actual Arabic.
    The source comes next because the owner asked for it twice and
    "always" admits no tie-breaker above it - see SOURCE_PRIORITY, which
    also records what the old order did to him. The timeline orders the
    rows *within* a source, which is the comparison it was written to
    make - see `_timeline_rank`."""
    wanted = ""
    if query.get("episode"):
        wanted = f"s{int(query.get('season') or 1):02d}e{int(query['episode']):02d}"
    playing = str(query.get("release") or "")

    def key(item):
        name = (item.get("release") or item.get("name") or "").lower()
        return (0 if is_arabic_code(item.get("lang")) else 1,
                SOURCE_PRIORITY.get(item.get("source"), 90),
                _timeline_rank(name, playing),
                0 if wanted and wanted in name else 1,
                1 if item.get("translated") else 0,
                -int(item.get("rating") or 0))

    # The best-ranked of a file's two urls is the one kept: the site's row
    # names its release (the addon's carries a numeric id), so the
    # episode term above puts it first.
    # A kept addon row whose release is only the addon's numeric id takes
    # the name its site twin carries, so the panel can say what it is.
    seen, unique = {}, []
    for item in sorted(results, key=key):
        marker = row_identity(item.get("url"))
        if not marker:
            continue
        kept = seen.get(marker)
        if kept is not None:
            named = str(item.get("release") or "").strip()
            if named and not named.isdigit() and str(kept.get("release") or "").strip().isdigit():
                kept["release"] = item.get("release")
                if item.get("name"):
                    kept["name"] = item.get("name")
            continue
        item = dict(item)
        seen[marker] = item
        unique.append(item)
    return unique


# **Every file fetched is kept for the session, by its identity.** The
# player's fit pass (13 December 2026) downloads Arabic rows to find the
# ones timed for the playing file, and a pick of one of them afterwards
# must not pay - or count against a quota - a second time. 96 files is a
# film's whole list twice over; a subtitle is 50-150KB of text.
_FETCHED_MAX = 96
_FETCHED = {}

# **SubDL hands out a number of downloads a day, and says so with 429.**
# Measured 13 December 2026 after a test pass had fetched every Arabic row
# of one film several times: every dl.subdl.com download answered `429 Too
# Many Requests` with `X-RateLimit-Remaining: 0`, `Retry-After: 33995` and
# `X-RateLimit-Reset` at the next midnight UTC - while all 28 OpenSubtitles
# rows of the same search downloaded. So a refusal is remembered per host
# until its own Retry-After, and a `polite` caller (the fit pass, which
# nobody is watching) does not ask that host again before then. A pick by
# hand still asks: the quota may have been spent elsewhere and reset.
_REFUSED_UNTIL = {}
_RETRY_AFTER_MAX_S = 26 * 3600


def _host(url) -> str:
    try:
        return urllib.parse.urlsplit(str(url)).hostname or ""
    except Exception:
        return ""


def refused(url) -> bool:
    """Whether this url's host has refused downloads and not yet said it
    would take them again."""
    until = _REFUSED_UNTIL.get(_host(url))
    return bool(until) and time.time() < until


# A wait this short is a per-minute throttle (SubSource's 60 a minute), over
# before anybody has read about it, not a limit that is used up.
_LIMIT_WORTH_SAYING_S = 120


def limit_message(entry) -> str:
    """What to tell the viewer when this row's site is out of downloads, or
    "" when that is not why it failed.

    **The owner, 27 December 2026**: "why is the subtitles not working?" -
    SubDL had answered 429 to every row until 3:00 AM, and the player said
    only "That Subtitle Could Not Be Downloaded"."""
    until = _REFUSED_UNTIL.get(_host((entry or {}).get("url")), 0)
    if until - time.time() < _LIMIT_WORTH_SAYING_S:
        return ""
    name = str(entry.get("source") or "This Site")
    limit = "Daily Limit" if name == "SubDL" else "Download Limit"
    # To the nearest whole minute: the reset is midnight UTC, and a second
    # lost on the way must not read as 2:59.
    back = time.strftime("%I:%M %p", time.localtime(round(until / 60) * 60))
    return f"{name}'s {limit} Is Reached, Try Again After {back.lstrip('0')}"


def browser_page(entry) -> str:
    """The page to download this row from by hand, or "" while its site
    still gives it to the app."""
    page = str((entry or {}).get("page") or "")
    return page if page.startswith(_SUBDL_SITE + "/") and limit_message(entry) else ""


def _note_refusal(url, error):
    host = _host(url)
    try:
        wait = float((error.headers or {}).get("Retry-After") or 0)
    except (TypeError, ValueError, AttributeError):
        wait = 0.0
    wait = min(_RETRY_AFTER_MAX_S, max(60.0, wait))
    first = not refused(url)
    _REFUSED_UNTIL[host] = time.time() + wait
    if first:
        logs.warning(f"subtitles: {host} refused downloads (429); not asked "
                     f"again by the fit pass for {wait / 3600:.1f}h")


# **A file downloaded once is kept on this disk.** The owner, 29 December
# 2026: "the damn subdl had no more credits". His log: the Arabic for
# Yozakura S01E24 came down at 18:38, Atomic was reopened at 18:47, and the
# same file was asked for again and refused until 3:00 AM - _FETCHED dies
# with the process and the player's own copy with the page. What is kept is
# what the site sent, before unpacking, so a season's zip bought for one
# episode answers all of them.
#
# **And deleted when the episode is finished** (his word the same evening:
# "make sure that the subtitles are deleted locally when ep is finished, so
# it does not take much size") - forget_files, from the player's watched
# mark. A season's zip stays until the last episode it names. What nobody
# finishes goes after SHELF_DAYS unused, or past SHELF_BYTES.
#
# **And at every close, those of any episode marked watched** (his word, 30
# December 2026: "if it is marked as watched delete its subtitles saved, if
# not watched then keep it ... even if the ep is watched long time ago") -
# drop_watched. The mark alone missed an episode ticked by hand, and one
# watched long ago and opened again. OWNERS_FILE says whose each file is.
SHELF_BYTES = 30 * 1024 * 1024
SHELF_DAYS = 14
_FINISHED = set()       # shelf names let go of, not kept again this session
OWNERS_FILE = "subtitle_episodes.json"  # {shelf name: [title key, mark]}
_OWNERS = {}            # the same for every row listed this session
_SHELF_LOCK = threading.RLock()
_CLOSING = False        # set at exit: nothing is kept from then on


def _shelf(url):
    name = hashlib.sha1(row_identity(url).split("#")[0].encode("utf-8"))
    return storage.DATA_DIR / "subtitle_files" / (name.hexdigest() + ".bin")


def _shelf_load(url) -> bytes:
    try:
        path = _shelf(url)
        raw = path.read_bytes()
        os.utime(path)          # the oldest *used* is what goes first
        return raw
    except OSError:
        return b""


def _shelf_save(url, raw):
    try:
        path = _shelf(url)
        if path.name in _FINISHED:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        # A name of its own: the fit pass saves from several threads.
        fresh = path.with_name(f"{path.stem}.{uuid.uuid4().hex}.tmp")
        with _SHELF_LOCK:
            if _CLOSING:
                return
            fresh.write_bytes(raw)
            os.replace(fresh, path)
            _write_owners()
        total, stale = 0, time.time() - SHELF_DAYS * 86400
        for old in sorted(path.parent.glob("*.bin"),
                          key=lambda p: p.stat().st_mtime, reverse=True):
            total += old.stat().st_size
            if old != path and (total > SHELF_BYTES
                                or old.stat().st_mtime < stale):
                old.unlink()
    except OSError as error:
        logs.warning(f"subtitles: a download could not be kept ({error})")


def _last_of_pack(name) -> int:
    """The last episode a pack's name states."""
    pack = _NAME_SXE_RANGE_RE.search(name)
    if pack:
        return int(pack.group(3))
    return max((int(b) for a, b in _NAME_RANGE_RE.findall(name)
                if int(a) < int(b)), default=0)


def _write_owners():
    """Whose each kept file is, for the ones on disk."""
    with _SHELF_LOCK:
        stored = storage.load(OWNERS_FILE, {})
        stored = stored if isinstance(stored, dict) else {}
        there = {p.name for p in
                 (storage.DATA_DIR / "subtitle_files").glob("*.bin")}
        # A zip still in Downloads is this episode's too (subtitle_inbox).
        from . import subtitle_inbox
        there |= set(subtitle_inbox._taken())
        owners = {n: _OWNERS.get(n) or stored.get(n) for n in there}
        owners = {n: o for n, o in owners.items() if o}
        if owners != stored:
            storage.save(OWNERS_FILE, owners)


def note_episode(rows, entry, season, episode):
    """These rows are this episode's; a season's zip is its last episode's.
    Never raises."""
    try:
        from . import history
        key = history.title_key(entry)
        for row in rows or ():
            if not row.get("url"):
                continue
            mark = (history.episode_key(season, episode) if episode
                    else history.FILM_KEY)
            want = row.get("want")
            name = str(row.get("release") or row.get("name") or "")
            if episode and want and _names_a_pack(name):
                last = _last_of_pack(name)
                if max(int(n or 0) for n in want[1:]) < last:
                    mark = history.episode_key(season, last)
            _OWNERS[_shelf(row["url"]).name] = [key, mark]
        _write_owners()
    except Exception:
        logs.exception("Noting whose the subtitles are failed")


def drop_watched(closing=False):
    """Delete every kept file whose episode is marked watched, however long
    ago and whoever ticked it, with the zip his browser saved for it. One
    that is not watched stays. Never raises."""
    global _CLOSING
    try:
        from . import history, subtitle_inbox
        with _SHELF_LOCK:
            _CLOSING = _CLOSING or closing
            _write_owners()
            marks = {r.get("key"): set(r.get("watched") or ())
                     for r in storage.load(history.HISTORY_FILE, [])
                     if isinstance(r, dict)}
            owners = storage.load(OWNERS_FILE, {})
            names = [n for n, (key, mark) in owners.items()
                     if mark and mark in marks.get(key, ())]
            gone = 0
            for name in names:
                path = storage.DATA_DIR / "subtitle_files" / name
                if path.exists():
                    path.unlink()
                    gone += 1
            if gone:
                logs.info(f"subtitles: {gone} kept file(s) of watched "
                          f"episodes deleted")
        subtitle_inbox.let_go(names, wait=True)
        _write_owners()
    except Exception:
        logs.exception("Deleting the subtitles of watched episodes failed")


def forget_files(rows, watched=True):
    """Delete what is kept for an episode that is finished: every row of its
    list, since the fit pass downloads several. `watched`: the zip his browser
    saved goes too (subtitle_inbox). Never raises."""
    gone, names = 0, []
    for row in rows or ():
        try:
            if not row.get("url"):
                continue
            want = row.get("want")
            name = str(row.get("release") or row.get("name") or "")
            if want and _names_a_pack(name) \
                    and max(int(n or 0) for n in want[1:]) < _last_of_pack(name):
                continue        # the episodes after this one are in it
            path = _shelf(row["url"])
            _FINISHED.add(path.name)
            names.append(path.name)
            if path.exists():
                cached_text(row)    # the rest of this sitting reads it here
                path.unlink()
                gone += 1
        except Exception as error:
            logs.warning(f"subtitles: a kept file could not be deleted ({error})")
    if gone:
        logs.info(f"subtitles: episode finished, {gone} kept file(s) deleted")
    if watched and names:
        try:
            from . import subtitle_inbox
            subtitle_inbox.let_go(names)
        except Exception:
            logs.exception("Letting go of a downloaded subtitle failed")


def _text_of(entry, raw) -> str:
    """The subtitle in what a site sent, or None when there is none."""
    text = decode(_unpack(raw, entry.get("name") or "", want=entry.get("want")))
    # A downloaded HTML error page decodes perfectly and is not a
    # subtitle; parse() would return zero cues and the player would show
    # a blank track with no explanation.
    if not text or (not _TIME_RE.search(text) and "dialogue:" not in text.lower()):
        return None
    return text


def _remember(entry, text) -> str:
    if len(_FETCHED) >= _FETCHED_MAX:
        _FETCHED.pop(next(iter(_FETCHED)))
    _FETCHED[row_identity(entry["url"])] = text
    _note_format(entry, text)
    return text


def cached_text(entry) -> str:
    """The text of a row already downloaded, this session or before, or
    None. Asks no site."""
    if not entry or not entry.get("url"):
        return None
    kept = _FETCHED.get(row_identity(entry["url"]))
    if kept is not None:
        _note_format(entry, kept)
        return kept
    raw = _shelf_load(entry["url"])
    text = _text_of(entry, raw) if raw else None
    # Let go of between the two looks: forget_files leaves it in memory.
    return _remember(entry, text) if text else _FETCHED.get(
        row_identity(entry["url"]))


def fetch(entry: dict, deadline=None, polite=False) -> str:
    """Download one search result and return it as decoded text.

    Returns None rather than raising - the player turns that into "that
    subtitle could not be downloaded" and leaves playback alone.
    `polite`: skip a host that has refused us (see _REFUSED_UNTIL)."""
    if not entry or not entry.get("url"):
        return None
    kept = cached_text(entry)
    if kept is not None:
        return kept
    if entry.get("want") and _shelf_load(entry["url"]):
        return None             # the season's zip is here, without this episode
    if testing():
        return None
    if polite and refused(entry["url"]):
        return None
    if deadline is None:
        deadline = net.deadline_in(20)
    timeout = net.step_timeout(deadline, DEFAULT_TIMEOUT * 2)
    if timeout is None:
        return None
    try:
        raw = _get_bytes(entry["url"], timeout, referer=entry.get("referer"),
                         max_bytes=MAX_SUBTITLE_BYTES)
    except urllib.error.HTTPError as error:
        if error.code == 429:
            _note_refusal(entry["url"], error)
        return None
    except Exception:
        return None
    text = _text_of(entry, raw)
    if not text:
        if entry.get("want") and raw[:2] == b"PK":
            _shelf_save(entry["url"], raw)
            logs.info(f"subtitles: the {entry.get('source')} pack does not "
                      f"name episode {entry['want'][1]}")
        return None
    if entry.get("source") == "TheSubtitleDB" and not _holds_arabic(text):
        logs.info("subtitles: a TheSubtitleDB row filed as Arabic is not")
        return None
    _shelf_save(entry["url"], raw)
    return _remember(entry, text)


def adopt(entry, path) -> bool:
    """Take a file he downloaded himself as this row's own, so the row loads,
    is remembered and is deleted like any other (subtitle_inbox)."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_SUBTITLE_BYTES + 1)
    except OSError:
        return False
    if len(raw) > MAX_SUBTITLE_BYTES:
        return False
    want = entry.get("want") or entry.get("episode")
    if want:
        # A lone file is taken by _unpack whatever it is called.
        names = [os.path.basename(str(path))]
        if raw[:2] == b"PK":
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    names = [os.path.basename(n) for n in archive.namelist()
                             if n.lower().endswith((".srt", ".ass", ".ssa", ".vtt", ".sub"))]
            except Exception:
                return False
        # SubDL's own file numbers ("3411837-8335278") read as a range.
        if len(names) == 1 and _names_other_episode(
                re.sub(r"\d{5,}", " ", names[0]), *want):
            return False
    text = _text_of({"name": os.path.basename(str(path)), "want": want}, raw)
    if not text or not _holds_arabic(text):
        return False
    entry["format"] = format_of("", text)
    # A season's zip is kept whole only for a row that knows to look inside;
    # any other row would open it at its largest file next time.
    _shelf_save(entry["url"], raw if entry.get("want") else text.encode("utf-8"))
    _remember(entry, text)
    return True


def _holds_arabic(text) -> bool:
    """Whether a file filed as Arabic is. Of 33 downloaded from
    TheSubtitleDB two were French and one was letters already ruined (38
    Arabic of 24,934); the smallest real one had 97 of 804."""
    letters = len(_ARABIC_RANGE.findall(text))
    return letters >= 200 or letters * 100 >= len(text)


def _note_format(entry, text):
    """Fill in a format the search could not know (SubSource says nothing
    about what its zips hold). An .ass written out as .srt shows nothing."""
    if not entry.get("format"):
        entry["format"] = format_of("", text)


# The extensions the player's file picker offers, and the ones a browsed
# archive is unpacked for. Kept here rather than in the player so the
# filter and `_unpack`'s member test can never drift apart.
FILE_EXTENSIONS = (".srt", ".ass", ".ssa", ".vtt", ".sub", ".zip", ".gz")


def read_file(path) -> str:
    """One subtitle file off this disk, as decoded text.

    `fetch`'s twin for the file picker the owner asked for on 11
    September 2026 - and deliberately the same three steps, so a file
    browsed to behaves exactly as one downloaded: unpack whatever
    container it arrived in (a .zip of a season's subtitles is what a
    release folder usually holds), decode it with the same
    UTF-8-then-codepage rule an Arabic .srt needs, and refuse anything
    that carries no timings at all.

    Returns None rather than raising - the player turns that into "that
    subtitle could not be read" and leaves playback alone."""
    if not path:
        return None
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_LOCAL_SUBTITLE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_LOCAL_SUBTITLE_BYTES:
        logs.warning(f"subtitle: the file is {len(raw):,} bytes or more - "
                     f"over the {MAX_LOCAL_SUBTITLE_BYTES:,} cap, not a subtitle")
        return None
    raw = _unpack(raw, os.path.basename(str(path)), MAX_LOCAL_SUBTITLE_BYTES)
    text = decode(raw)
    # The same guard fetch uses: a file with no timestamp and no
    # Dialogue line parses to zero cues and would load as a blank track
    # with nothing to say why.
    if not text or (not _TIME_RE.search(text) and "dialogue:" not in text.lower()):
        return None
    return text


