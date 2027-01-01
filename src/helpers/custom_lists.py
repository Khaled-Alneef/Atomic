"""His own lists: as many as he names, each holding anything he watches or
reads side by side.

The owner, 1 January 2027: *"add on the saved page, add next to Read and
Watch tabs a new tab called Custom that the user can add any read or watch
to the same list if they want, and all save buttons in the app when pressed
should show 2 options ... (Read List or Custom List names) ... (watch List
or Custom Lists names) and also make the custom lists can be more than one
list!"*

**A list holds its own record of a title, not a pointer into the library.**
A title can be put in a custom list and never in the Watch or Read list, so
each item carries what it takes to draw and open it: title, type, address,
IMDb id, picture. Status and progress are not copied here; they belong to
the library entry or to History, and Saved reads them from there
(server._custom_rows) so one title never shows two numbers.

**Which title is which is `same()`, and it never goes by title alone.** What
Women Want is a film and three series, and One Piece is an anime and a manga
(web_pages._find has both reports), so a match needs the same side, the same
film-or-series, and no disagreement on the IMDb id.

Every write bumps helpers.changes at the write itself (CLAUDE.md rule 13).
"""

import threading
import uuid

from . import logs, storage

FILE = "custom_lists.json"
NAME_MAX = 40

_FILMS = ("movie", "movies")
_WATCH = ("anime", "series") + _FILMS
_lock = threading.RLock()


def _bump():
    try:
        from . import changes
        changes.bump()
    except Exception:
        pass


def _load() -> list:
    rows = storage.load(FILE, [])
    out = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("id"):
            if not isinstance(row.get("items"), list):
                row["items"] = []
            out.append(row)
    return out


def _save(rows):
    storage.save(FILE, rows)
    _bump()


def _pick(rows, list_id):
    return next((r for r in rows if str(r["id"]) == str(list_id or "")), None)


def _kind(entry) -> str:
    return str((entry or {}).get("type") or "").strip().lower()


def side(entry) -> str:
    """"watch" or "read". A film collection is watched; a reading entry may
    carry no type at all (server._side_rows)."""
    if (entry or {}).get("collection"):
        return "watch"
    return "watch" if _kind(entry) in _WATCH else "read"


def same(a, b) -> bool:
    """Whether two records are one title."""
    a, b = a or {}, b or {}
    if a.get("collection") or b.get("collection"):
        return bool(a.get("collection")) and a.get("collection") == b.get("collection")
    if side(a) != side(b):
        return False
    if side(a) == "watch":
        if (_kind(a) in _FILMS) != (_kind(b) in _FILMS):
            return False
        mine, theirs = str(a.get("imdb_id") or ""), str(b.get("imdb_id") or "")
        if mine and theirs:
            return mine == theirs
    elif any((_kind(a) == kind) != (_kind(b) == kind) for kind in ("novel", "comic")):
        return False            # a novel and its manga share a name
    name = str(a.get("title") or "").strip().casefold()
    return bool(name) and name == str(b.get("title") or "").strip().casefold()


# ---- reading ----------------------------------------------------------

def all_lists() -> list:
    """Every list whole, in the order he made them."""
    with _lock:
        return _load()


def get(list_id):
    with _lock:
        return _pick(_load(), list_id)


def holding(entry) -> set:
    """The ids of the lists this title is in."""
    with _lock:
        return {str(row["id"]) for row in _load()
                if any(same(item, entry) for item in row["items"])}


def titles(which) -> set:
    """Lowercased titles on one side across every list, for the marks that
    say a card is saved (server._saved_titles)."""
    with _lock:
        return {str(item.get("title") or "").strip().lower()
                for row in _load() for item in row["items"]
                if isinstance(item, dict) and item.get("title")
                and not item.get("collection") and side(item) == which}


# ---- the lists themselves ----------------------------------------------

def clean_name(name) -> str:
    return " ".join(str(name or "").split())[:NAME_MAX].strip()


def name_error(name, besides=None) -> str:
    """Why a list cannot be called that, or "". Two lists of one name
    could not be told apart in the Save menu."""
    name = clean_name(name)
    if not name:
        return "Give the list a name"
    if name.casefold() in ("watch list", "read list"):
        return f"'{name}' is already the name of your main list"
    if any(str(r.get("name") or "").casefold() == name.casefold()
           and str(r["id"]) != str(besides or "") for r in all_lists()):
        return "You already have a list called that"
    return ""


def create(name) -> str:
    """Make an empty list; its id, or "" when the name will not do."""
    with _lock:
        if name_error(name):
            return ""
        rows = _load()
        row = {"id": str(uuid.uuid4()), "name": clean_name(name),
               "created_at": storage.now_iso(), "items": []}
        rows.append(row)
        _save(rows)
        return row["id"]


def rename(list_id, name) -> bool:
    with _lock:
        if name_error(name, besides=list_id):
            return False
        rows = _load()
        row = _pick(rows, list_id)
        if row is None:
            return False
        row["name"] = clean_name(name)
        _save(rows)
        return True


def delete(list_id):
    """Take a whole list away: (place, the list) for `restore`, or None.
    The titles in it stay wherever else they are saved."""
    with _lock:
        rows = _load()
        row = _pick(rows, list_id)
        if row is None:
            return None
        place = rows.index(row)
        rows.remove(row)
        _save(rows)
        return place, row


def restore(place, row) -> bool:
    with _lock:
        rows = _load()
        if _pick(rows, row.get("id")) is not None:
            return False
        rows.insert(min(int(place), len(rows)), row)
        _save(rows)
        return True


# ---- what is in them ---------------------------------------------------

def _item(entry) -> dict:
    item = {"id": str(uuid.uuid4()), "added_at": storage.now_iso()}
    for field in ("collection", "title", "type", "url", "imdb_id", "cover_path"):
        if entry.get(field):
            item[field] = str(entry[field])
    # Only a real address: a page's card carries this server's own /img/
    # token, which means nothing after a restart.
    for field in ("cover_url", "poster"):
        value = str(entry.get(field) or "")
        if value.startswith("http"):
            item["cover_url"] = value
            break
    return item


def add(list_id, entry) -> bool:
    """Put a title at the bottom of a list, as a save does on the others."""
    if not (entry or {}).get("title") and not (entry or {}).get("collection"):
        return False
    with _lock:
        rows = _load()
        row = _pick(rows, list_id)
        if row is None or any(same(i, entry) for i in row["items"]):
            return False
        row["items"].append(_item(entry))
        _save(rows)
        return True


def _take(list_id, wanted):
    with _lock:
        rows = _load()
        row = _pick(rows, list_id)
        if row is None:
            return []
        gone = [(i, item) for i, item in enumerate(row["items"]) if wanted(item)]
        if gone:
            row["items"] = [i for i in row["items"] if not wanted(i)]
            _save(rows)
        return gone


def remove(list_id, entry) -> list:
    """Take a title out of a list: [(place, item)] for `put_back`."""
    return _take(list_id, lambda item: same(item, entry))


def remove_items(list_id, item_ids) -> list:
    """The same, by the items' own ids - Saved's Select mode."""
    ids = {str(i) for i in item_ids}
    return _take(list_id, lambda item: str(item.get("id")) in ids)


def put_back(list_id, gone) -> bool:
    """The undo of a removal: each item at the place it held."""
    with _lock:
        rows = _load()
        row = _pick(rows, list_id)
        if row is None:
            return False
        for place, item in sorted(gone, key=lambda pair: pair[0]):
            if not any(same(i, item) for i in row["items"]):
                row["items"].insert(min(place, len(row["items"])), item)
        _save(rows)
        return True


def move(list_id, moved, target) -> bool:
    """A drag inside one list, by storage.move_in_list's "onto" rule."""
    with _lock:
        rows = _load()
        row = _pick(rows, list_id)
        if row is None or not storage.move_in_list(row["items"], moved, target):
            return False
        _save(rows)
        return True


def merged(current, incoming) -> list:
    """An imported file's lists added to this machine's (data_transfer's
    Merge): a list of the same name takes the titles it lacks. Merging them
    as whole rows would drop the other machine's titles without a word."""
    out = [dict(r, items=list(r.get("items") or [])) for r in current
           if isinstance(r, dict)]
    for row in incoming if isinstance(incoming, list) else []:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        name = str(row.get("name") or "").casefold()
        mine = next((r for r in out if r.get("id") == row["id"]
                     or str(r.get("name") or "").casefold() == name), None)
        if mine is None:
            out.append(row)
            continue
        for item in row.get("items") or []:
            if isinstance(item, dict) and not any(same(i, item) for i in mine["items"]):
                mine["items"].append(item)
    return out
