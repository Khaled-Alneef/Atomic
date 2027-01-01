"""What Settings > Data's Export and Import move, by category.

**The owner's ask, 7 December 2026**: *"make the Export shows a page with
options and check boxes for each, the options are supposed to be Movies,
Anime, Manga, Manhua, Games, Websites and so on so that when I export
maybe I only want to move the Websites and the Watchable and Readable!"*

Before this, Back Up Data zipped every `*.json` in the data folder and
Restore Data wrote each one back whole. Measured on his data that day:
**1,530 files, 73MB** - all but a few dozen of them caches (`meta-*`,
`tvmaze-*`, the catalogue index, the discover cache) - against the 23KB
the old docstring was written about.

A category is either a **slice of a shared file** or **whole files**:

- `series.json` holds every watched kind and `tracker.json` every read
  one, told apart by the entry's `type` (the same split web/server's
  SECTIONS reads). Exporting Anime writes a `series.json` holding only
  the anime, and importing it replaces only the anime on this machine -
  never the Series and Movies beside them. That is the whole reason
  Import had to change with Export: the old restore would have written
  that anime-only file over the whole of `series.json`.
- Each slice's predicate partitions its file: Movies takes every watched
  type that is not Anime or Series, Manga every read type that is not
  Manhwa, Manhua or Novel ("Manga" is the one the app files an unknown
  medium under). So all of a file's categories together are the whole
  file and nothing in it is unexportable.
- "Caches & Everything Else" is every other `*.json`, found by exclusion,
  so a file the app grows later is still carried by a full export.

An export carries `MANIFEST` naming its categories. It is not a `.json`,
so a build from before this (which restores every `.json` member) never
writes it into the data folder. A zip with no manifest is an old full
backup and is read as carrying every category its files hold.
"""

import json
import zipfile
from datetime import datetime
from pathlib import Path

from . import custom_lists, logs, storage

WATCH_FILE = "series.json"
READ_FILE = "tracker.json"

MANIFEST = "atomic-export.manifest"
MANIFEST_VERSION = 1

# Nothing Atomic saves is near this (the largest file on his install,
# discover_cache.json, measured 2.4MB on 7 December 2026). It is here so
# a zip claiming a gigabyte-sized member is refused *before* being read
# into memory, since the file is one the user picked off disk and
# nothing guarantees this app wrote it.
MAX_MEMBER_BYTES = 32 * 1024 * 1024


def _type_of(entry):
    return str(entry.get("type") or "") if isinstance(entry, dict) else ""


def _is(*types):
    wanted = set(types)
    return lambda entry: _type_of(entry) in wanted


def _not(*types):
    unwanted = set(types)
    return lambda entry: _type_of(entry) not in unwanted


class Category:
    """One tick box. Either `split` (a predicate over one shared list
    file) or `files` (whole files), never both. `other` marks the
    category found by exclusion."""

    def __init__(self, key, label, group, *, split=None, files=(),
                 other=False, default=True, hint=""):
        self.key = key
        self.label = label
        self.group = group
        self.split = split          # (filename, predicate) or None
        self.files = tuple(files)
        self.other = other
        self.default = default
        self.hint = hint


CATEGORIES = [
    Category("anime", "Anime", "Watch", split=(WATCH_FILE, _is("Anime"))),
    Category("series", "Series", "Watch", split=(WATCH_FILE, _is("Series"))),
    Category("movies", "Movies", "Watch",
             split=(WATCH_FILE, _not("Anime", "Series"))),
    Category("manga", "Manga", "Read",
             split=(READ_FILE, _not("Manhwa", "Manhua", "Novel", "Comic"))),
    Category("manhwa", "Manhwa", "Read", split=(READ_FILE, _is("Manhwa"))),
    Category("manhua", "Manhua", "Read", split=(READ_FILE, _is("Manhua"))),
    Category("novels", "Novels", "Read", split=(READ_FILE, _is("Novel"))),
    Category("comic", "Comics", "Read", split=(READ_FILE, _is("Comic"))),
    Category("lists", "Custom Lists", "Library", files=("custom_lists.json",),
             hint="The lists you made yourself on Saved's Custom tab."),
    Category("comics", "Comics Sites", "Library", files=("comics.json",)),
    Category("games", "Games", "Library", files=("games.json",)),
    Category("apps", "Apps", "Library", files=("apps.json",)),
    Category("websites", "Websites", "Library", files=("websites.json",)),
    Category("history", "Watch & Read History", "Activity",
             files=("history.json",),
             hint="Everything you have opened, with the episode or chapter "
                  "you reached."),
    Category("places", "Resume Positions", "Activity",
             files=("player_state.json", "reading_place.json",
                    "novel_highlights.json"),
             hint="Where you stopped inside an episode, film or chapter, "
                  "and your novel highlights."),
    Category("settings", "Settings", "App", files=("settings.json",),
             hint="Every choice made in this window, including the sidebar "
                  "order and the download folder."),
    Category("sites", "Sites & Addons", "App",
             files=("anime_sites.json", "manga_sites.json",
                    "manga_sites_added.json", "stream_addons.json",
                    "stream_addons_seeded.json"),
             hint="Your reading and video sites and the stream addons."),
    Category("other", "Caches & Everything Else", "App", other=True,
             default=False,
             hint="Looked-up details, catalogue caches and the download "
                  "queue. The app rebuilds these on its own, and they are "
                  "most of the file's size."),
]

BY_KEY = {c.key: c for c in CATEGORIES}
GROUPS = []
for _c in CATEGORIES:
    if _c.group not in GROUPS:
        GROUPS.append(_c.group)

_CLAIMED = ({c.split[0] for c in CATEGORIES if c.split}
            | {f for c in CATEGORIES for f in c.files})


def other_files(names):
    """The names no named category claims - the `other` category's."""
    return sorted(n for n in names if n not in _CLAIMED)


def _data_files(data_dir):
    return sorted(p.name for p in Path(data_dir).glob("*.json") if p.is_file())


def _load_list(source, name):
    data = source.get(name)
    return data if isinstance(data, list) else []


# ----------------------------------------------------------------------
# What is there to export

def describe_local(data_dir=None):
    """{key: (count or None, bytes)} for this machine's data, for the
    export page's labels. Count is entries for a list, None otherwise;
    a category with nothing on disk is (0, 0)."""
    data_dir = Path(data_dir or storage.DATA_DIR)
    names = _data_files(data_dir)
    out = {}
    split_cache = {}
    for cat in CATEGORIES:
        if cat.split:
            fname, pred = cat.split
            if fname not in split_cache:
                split_cache[fname] = storage.load(fname, [])
            rows = split_cache[fname] if isinstance(split_cache[fname], list) else []
            out[cat.key] = (sum(1 for e in rows if pred(e)), 0)
            continue
        files = other_files(names) if cat.other else [f for f in cat.files if f in names]
        size = sum((data_dir / f).stat().st_size for f in files)
        count = None
        if len(files) == 1 and not cat.other:
            data = storage.load(files[0], None)
            if isinstance(data, list):
                count = len(data)
        out[cat.key] = (count if files else 0, size)
    return out


def write_export(path, keys, data_dir=None):
    """Write the chosen categories to a zip at `path`. Returns the number
    of member files written (the manifest not counted). Raises OSError
    on a write the disk refused."""
    data_dir = Path(data_dir or storage.DATA_DIR)
    keys = [k for k in keys if k in BY_KEY]
    names = _data_files(data_dir)
    members = {}            # arcname -> bytes or Path
    for fname in {BY_KEY[k].split[0] for k in keys if BY_KEY[k].split}:
        rows = storage.load(fname, [])
        rows = rows if isinstance(rows, list) else []
        preds = [BY_KEY[k].split[1] for k in keys
                 if BY_KEY[k].split and BY_KEY[k].split[0] == fname]
        kept = [e for e in rows if any(p(e) for p in preds)]
        members[fname] = json.dumps(kept, ensure_ascii=False, indent=2).encode("utf-8")
    for k in keys:
        cat = BY_KEY[k]
        if cat.split:
            continue
        files = other_files(names) if cat.other else [f for f in cat.files if f in names]
        for f in files:
            members[f] = data_dir / f
    manifest = {
        "version": MANIFEST_VERSION,
        "categories": keys,
        "made": datetime.now().isoformat(timespec="seconds"),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, indent=2))
        for arcname, payload in sorted(members.items(), key=lambda kv: kv[0]):
            # arcname is the bare filename on purpose: an import matches
            # members against the data folder by name.
            if isinstance(payload, Path):
                archive.write(payload, arcname)
            else:
                archive.writestr(arcname, payload)
    return len(members)


# ----------------------------------------------------------------------
# Reading an export back

class TransferError(Exception):
    """A file that must not be imported, carrying the reason in words the
    owner can act on. Only ever raised before the first byte is written,
    which is why every message says nothing was changed."""


class ExportFile:
    """A read and validated export: `data` is every member parsed, keyed
    by filename, and `keys` the categories it carries in table order."""

    def __init__(self, data, keys, has_manifest):
        self.data = data
        self.keys = keys
        self.has_manifest = has_manifest

    def count(self, key):
        """Entries this file holds for `key`, or None where that is not a
        list of entries."""
        cat = BY_KEY[key]
        if cat.split:
            fname, pred = cat.split
            return sum(1 for e in _load_list(self.data, fname) if pred(e))
        files = self._files(cat)
        if len(files) == 1 and isinstance(self.data[files[0]], list):
            return len(self.data[files[0]])
        return None

    def _files(self, cat):
        if cat.other:
            return other_files(self.data)
        return [f for f in cat.files if f in self.data]


def read_export(path) -> ExportFile:
    """Every data file in the archive parsed - or TransferError.

    The whole archive is read and parsed here, before anything is
    written. A restore that validated file by file as it went would
    half-overwrite real data on a truncated zip, which is the pre-1.4
    data-loss incident with a wider blast radius. A file is either
    wholly importable or refused.

    Members are read the way `storage.load` reads - utf-8-sig, since a
    BOM is invisible in an editor and once cost a stored setting - and a
    member name has to be a plain filename: a zip is free to carry
    "..\\..\\anything.json", and joining that onto the data folder would
    write outside it."""
    try:
        with zipfile.ZipFile(path) as archive:
            # Checks every member's CRC: a zip that opened cleanly but was
            # truncated or corrupted mid-member.
            damaged = archive.testzip()
            if damaged is not None:
                raise TransferError(
                    f"This file is damaged - {damaged} did not read back "
                    f"correctly. Nothing was changed.")

            manifest = None
            members = []
            for info in archive.infolist():
                if info.is_dir() or info.filename != Path(info.filename).name:
                    continue
                if info.filename == MANIFEST:
                    try:
                        manifest = json.loads(archive.read(info).decode("utf-8-sig"))
                    except Exception:
                        manifest = None
                elif info.filename.lower().endswith(".json"):
                    members.append(info)
            if not members:
                raise TransferError(
                    "There is no Atomic data in this zip. Pick a file made "
                    "with Export Data. Nothing was changed.")

            data = {}
            for info in members:
                if info.file_size > MAX_MEMBER_BYTES:
                    raise TransferError(
                        f"{info.filename} in this file is far too large to "
                        f"be Atomic data. Nothing was changed.")
                try:
                    parsed = json.loads(archive.read(info).decode("utf-8-sig"))
                except (json.JSONDecodeError, UnicodeDecodeError, OSError):
                    raise TransferError(
                        f"{info.filename} in this file is unreadable, so the "
                        f"file can't be trusted. Nothing was changed.")
                if not isinstance(parsed, (list, dict)):
                    # Every file this app writes is a list of entries or an
                    # object. A bare number written into tracker.json would
                    # parse and then break every page that reads it.
                    raise TransferError(
                        f"{info.filename} in this file isn't in Atomic's "
                        f"format. Nothing was changed.")
                data[info.filename] = parsed
    except TransferError:
        raise
    except Exception:
        # Everything, not (BadZipFile, OSError): a zip whose central
        # directory is intact but whose compressed bytes are truncated
        # fails inside zlib, and zlib.error is neither. Measured - a
        # 60%-truncated copy of a real backup raised "invalid distances
        # set" straight out of testzip(), and an exception escaping a Qt
        # slot takes the process with it (pre-1.4 item #5).
        logs.exception(f"Could not read the export at {path}")
        raise TransferError(
            "This file isn't one Atomic can read - it may be damaged or "
            "only partly downloaded. Nothing was changed.")

    listed = manifest.get("categories") if isinstance(manifest, dict) else None
    if isinstance(listed, list):
        wanted = {k for k in listed if k in BY_KEY}
        keys = [c.key for c in CATEGORIES if c.key in wanted
                and (c.split[0] in data if c.split else _has_files(c, data))]
        return ExportFile(data, keys, True)
    # No manifest: a full backup from before 7 December 2026. It carries
    # every category whose file is in it - a series.json in an old
    # backup was the whole file, so all three watched kinds are in it,
    # including a kind it holds none of.
    keys = [c.key for c in CATEGORIES
            if (c.split[0] in data if c.split else _has_files(c, data))]
    return ExportFile(data, keys, False)


def _has_files(cat, data):
    if cat.other:
        return bool(other_files(data))
    return any(f in data for f in cat.files)


REPLACE = "replace"
MERGE = "merge"


def _identities(entry):
    """What makes two saved rows the same thing, for a merge.

    Any one shared identity is a match. The id first (every entry the
    app saves has a uuid), then the other keys the files are keyed on
    (history's `key`, a title's IMDb id, a game's exe path), and last the
    kind plus the title or name - because the same show added on two PCs
    carries two different uuids, and a merge that compared ids alone
    would list it twice, which was the one cost of merging named on 7
    December 2026."""
    if not isinstance(entry, dict):
        return {("raw", json.dumps(entry, sort_keys=True, ensure_ascii=False))}
    out = set()
    for field in ("id", "key", "imdb_id", "path"):
        value = entry.get(field)
        if value:
            out.add((field, str(value)))
    name = entry.get("title") or entry.get("name")
    if name:
        out.add(("name", _type_of(entry), str(name).strip().casefold()))
    return out


def _merge_list(current, incoming):
    """`current` whole and in order, then each incoming row it does not
    already have. A row already here stays as it is here: merge adds,
    it never changes or removes anything."""
    seen = set()
    for entry in current:
        seen |= _identities(entry)
    merged = list(current)
    for entry in incoming:
        ids = _identities(entry)
        if ids & seen:
            continue
        merged.append(entry)
        seen |= ids
    return merged


def _merge_value(current, incoming):
    """Merge one whole file's contents: a list row by row, an object key
    by key (a key this PC already has keeps its value - settings.json's
    choices, a chapter's reading place), anything else left as it is."""
    if isinstance(current, list) and isinstance(incoming, list):
        return _merge_list(current, incoming)
    if isinstance(current, dict) and isinstance(incoming, dict):
        merged = dict(current)
        for key, value in incoming.items():
            merged.setdefault(key, value)
        return merged
    return current


def plan_import(export: ExportFile, keys, mode=REPLACE):
    """{filename: new contents} for importing `keys` out of `export` -
    computed whole before anything is written. Files left unchanged are
    not in the answer.

    REPLACE: a slice replaces only its own entries in the file on this
    machine; whole files replace whole files.
    MERGE (the owner's ask, 7 December 2026: "make the user choose the
    merge or replace"): everything on this machine stays exactly as it
    is, and what the file holds that this machine does not is added."""
    keys = [k for k in keys if k in export.keys]
    out = {}
    for fname in {BY_KEY[k].split[0] for k in keys if BY_KEY[k].split}:
        preds = [BY_KEY[k].split[1] for k in keys
                 if BY_KEY[k].split and BY_KEY[k].split[0] == fname]
        current = storage.load(fname, [])
        current = current if isinstance(current, list) else []
        incoming = [e for e in _load_list(export.data, fname)
                    if any(p(e) for p in preds)]
        if mode == MERGE:
            merged = _merge_list(current, incoming)
            if len(merged) != len(current):
                out[fname] = merged
            continue
        # This machine's entries outside the chosen kinds stay, in the
        # order they were in; the file's entries of those kinds follow.
        kept = [e for e in current if not any(p(e) for p in preds)]
        out[fname] = kept + incoming
    for k in keys:
        cat = BY_KEY[k]
        if cat.split:
            continue
        for f in export._files(cat):
            if mode == MERGE:
                current = storage.load(f, None)
                if current is None:
                    out[f] = export.data[f]
                    continue
                merged = (custom_lists.merged(current, export.data[f])
                          if f == custom_lists.FILE
                          else _merge_value(current, export.data[f]))
                if merged != current:
                    out[f] = merged
                continue
            out[f] = export.data[f]
    return out


def added_counts(export: ExportFile, keys):
    """{key: entries a MERGE of `key` would add}, None where the category
    is not a list of entries - for the confirmation's wording."""
    out = {}
    for k in keys:
        cat = BY_KEY[k]
        if cat.split:
            fname, pred = cat.split
            current = storage.load(fname, [])
            current = current if isinstance(current, list) else []
            incoming = [e for e in _load_list(export.data, fname) if pred(e)]
            out[k] = len(_merge_list(current, incoming)) - len(current)
            continue
        files = export._files(cat)
        if files == [custom_lists.FILE]:
            # Merged title by title, so a count of lists would say "0 new"
            # over a list that gained ten (custom_lists.merged).
            out[k] = None
            continue
        if len(files) == 1 and isinstance(export.data[files[0]], list):
            current = storage.load(files[0], [])
            current = current if isinstance(current, list) else []
            out[k] = len(_merge_list(current, export.data[files[0]])) - len(current)
        else:
            out[k] = None
    return out
