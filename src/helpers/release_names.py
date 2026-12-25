"""Is a release an add-on listed really a release of *this* title?

His report, 25 December 2026: *"why is the anime I am watching has wrong
timing subtitles"* on Mission: Yozakura Family S01E01. The subtitles were
right and the video was another show: TorrentsDB files "[Yozakura] Botan
Kamiina Fully Blossoms When Drunk - S01E01" under tt31131310 - "Yozakura"
there is the release group - and with 84 seeders it won the race. The
by-title indexers check the name (indexers.is_same_title); an add-on's
answer was only ever checked for its season (streams._drop_wrong_season).

**The English title alone cannot be the test**: "Yozakura-san Chi no
Daisakusen" carries one word of "Mission: Yozakura Family". So a release is
compared with every name the title goes by - TMDB's alternative titles and
translations, two requests, kept a month in `title_names/`.

Measured the same day over 72 titles of his library, 5,893 add-on rows at
S01E01. With all the names, what fails is another show (King of the Hill
under Kingdom, Mushoku Tensei under Secrets of the Silent Witch, a Russian
"Pobeg" under Prison Break), except three kinds, each handled here:

  * a name with no Latin letters ("我独自升级") - compared as it is written;
  * a name run together ("MyHeroAcademia_S1") - compared without spaces;
  * a title TMDB has no names for: Bleach TYBW would have lost 122 of 281
    rows, "Bleach: Sennen Kessen Hen" among them. With no names only the
    certain case is dropped: the title's words in the group tag and nowhere
    else (`_only_in_tag`)."""

import json
import os
import re
import threading
import time
import unicodedata

from . import artwork, indexers, logs, storage

_TTL = 30 * 24 * 3600.0
_TIMEOUT = 6
# How long an add-on's answer waits for names not on disk yet. The lookup
# starts with the fan-out, so it has been running as long as the add-on has.
NAMES_WAIT_S = 2.5
# A source whose every row fails is believed to know a name TMDB does not,
# once it has this many rows. Below it, a lone wrong row is just wrong.
ALL_WRONG_ROWS = 5
# The shortest run-together name looked for inside another ("Lost" is in
# "TheLostWorld").
MIN_JOINED = 6

_LEADING_TAG_RE = re.compile(r"^\s*(?:\[([^\]]*)\]|【([^】]*)】)\s*")

_memory = {}
_running = {}
_lock = threading.Lock()


# ------------------------------------------------------------ the names

def _path(imdb_id):
    folder = storage.DATA_DIR / "title_names"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{imdb_id}.json"


def _stored(imdb_id):
    with _lock:
        record = _memory.get(imdb_id)
    if record is None:
        try:
            record = json.loads(_path(imdb_id).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict):
            return None
        with _lock:
            _memory[imdb_id] = record
    try:
        if time.time() - float(record.get("checked_at") or 0) < _TTL:
            return [str(n) for n in record.get("names") or []]
    except (TypeError, ValueError):
        pass
    return None


def _fetch(entry):
    """Every name TMDB files this title under. Raises when TMDB could not
    be asked, which is not the same answer as "it has none"."""
    kind = "movie" if entry.get("type") == "Movie" else "tv"
    media, ident = artwork._tmdb_id(entry["imdb_id"], _TIMEOUT,
                                    str(entry.get("title") or ""), kind)
    if not ident:
        return []
    body = artwork.get_json(
        f"{artwork.API}/{media}/{ident}"
        "?append_to_response=alternative_titles,translations", _TIMEOUT) or {}
    found = [body.get(k) for k in ("name", "original_name", "title",
                                   "original_title")]
    other = body.get("alternative_titles") or {}
    found += [row.get("title") for row in
              (other.get("results") or other.get("titles") or [])]
    for row in (body.get("translations") or {}).get("translations") or []:
        data = row.get("data") or {}
        found.append(data.get("name") or data.get("title"))
    return sorted({str(n).strip() for n in found if n and str(n).strip()})


def _resolve(entry, done):
    imdb_id = entry["imdb_id"]
    try:
        names = _fetch(entry)
        record = {"checked_at": time.time(), "names": names}
        with _lock:
            _memory[imdb_id] = record
        path = _path(imdb_id)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except Exception as error:
        logs.info(f"release names: none for {entry.get('title')} - "
                  f"{type(error).__name__}")
    finally:
        with _lock:
            _running.pop(imdb_id, None)
        done.set()


def prepare(entry):
    """Start the names' lookup, unless they are here or on their way."""
    imdb_id = (entry or {}).get("imdb_id")
    if not imdb_id or not artwork.available() or _stored(imdb_id) is not None:
        return
    with _lock:
        if imdb_id in _running:
            return
        done = _running[imdb_id] = threading.Event()
    threading.Thread(target=_resolve, args=(dict(entry), done), daemon=True,
                     name="atomic-release-names").start()


def names_of(entry, wait=0.0) -> list:
    """The names known for this title besides its own, or []."""
    imdb_id = (entry or {}).get("imdb_id")
    if not imdb_id:
        return []
    names = _stored(imdb_id)
    if names is None and wait > 0:
        with _lock:
            done = _running.get(imdb_id)
        if done is not None:
            done.wait(wait)
        names = _stored(imdb_id)
    return names or []


# ------------------------------------------------------------- the test

def _joined(text) -> str:
    """Letters and digits only, in any script, accents folded."""
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    return "".join(c for c in text if c.isalnum())


def _parts(text):
    """`(tag, rest)` for each file or folder name in a release's text."""
    for line in re.split(r"[\n/\\|]", str(text or "")):
        match = _LEADING_TAG_RE.match(line)
        if match:
            yield (match.group(1) or match.group(2) or ""), line[match.end():]
        elif line.strip():
            yield "", line


def _carries(name, text) -> bool:
    if indexers.is_same_title(name, text):
        return True
    joined = _joined(name)
    # A script written without spaces says a lot in two characters.
    least = MIN_JOINED if joined.isascii() else 2
    return len(joined) >= least and joined in _joined(text)


def _only_in_tag(title, parts) -> bool:
    words = set(indexers._words(title))
    tags = {w for tag, _rest in parts for w in indexers._words(tag)}
    rest = {w for _tag, body in parts for w in indexers._words(body)}
    return bool(words & tags) and not words & rest


def is_release_of(entry, text, names):
    """False when the release's own name says it is another title, True when
    it carries one of this title's names, None when nothing can be told."""
    title = str((entry or {}).get("title") or "")
    parts = list(_parts(text))
    if not indexers._words(title) or not any(_joined(r) for _t, r in parts):
        return None         # "Up", "24"; or a name that is all tag
    known = [title] + list(names or [])
    for tag, rest in parts:
        # "[Kill Blue][01][1080p]": here the leading bracket is the title,
        # so a tag that is a whole name counts. A group's never is one.
        if any(_carries(name, rest) or (tag and _joined(name) == _joined(tag))
               for name in known):
            return True
    # And once whole: "Fate/stay night" is a name with a slash in it.
    whole = " ".join(rest for _tag, rest in parts)
    if any(_carries(name, whole) for name in known):
        return True
    if names or _only_in_tag(title, parts):
        return False
    return None


def keep_same_title(entry, rows, texts, source="") -> list:
    """`rows` without those whose `texts` name another title. Never raises:
    a check that broke must not empty the source list."""
    if not rows or not (entry or {}).get("title"):
        return rows
    try:
        names = names_of(entry, NAMES_WAIT_S)
        verdicts = [is_release_of(entry, text, names) if text else None
                    for text in texts]
        wrong = [t for t, v in zip(texts, verdicts) if v is False]
        if not wrong:
            return rows
        if len(wrong) == len(rows) >= ALL_WRONG_ROWS:
            logs.info(f"release names: all {len(rows)} rows of {source} fail for "
                      f"{entry.get('title')} ({len(names)} names) - kept")
            return rows
        logs.info(f"release names: {len(wrong)} of {len(rows)} rows of {source} "
                  f"are not {entry.get('title')} ({len(names)} names): "
                  + " | ".join(" ".join(str(t).split())[:70] for t in wrong[:3]))
        return [row for row, v in zip(rows, verdicts) if v is not False]
    except Exception:
        logs.exception("release names: the check failed")
        return rows
