"""Shared base for the Websites and Apps pages: a customizable grid of
icon+name cards (right-click for Edit/Delete, click to open) where each
entry can launch up to 3 targets together at once - URLs for Websites,
executables/shortcuts for Apps (each page is single-purpose via its own
TARGET_KIND, not a per-target Website/App choice)."""

import copy
import subprocess
import threading
import time
import uuid
import webbrowser
from pathlib import Path

from PyQt6.QtCore import QObject, QSize, Qt, QTimer
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFrame, QGraphicsOpacityEffect,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QPushButton, QVBoxLayout, QWidget,
)

from helpers import (app_art, art_paths, child_process, images, lookup_pool,
                     storage, theme)
from helpers.widgets import (
    # CardTextLabel is re-exported: it used to be defined here.
    CardTextLabel,  # noqa: F401
    Card, CardDragReorder, GlassPage, GridSelection, confirm,
    defer_grid_rebuild, frameless_dialog, inform, scroll_area, search_field,
    smooth_combo,
    show_toast, show_undo_toast, use_hover_cursor,
)
# One poster number for the whole app: the Games/Apps tiles are sized
# off the tracker's own POSTER_SIZE (no cycle - tracker imports no
# windows module at load time).
from windows.tracker import POSTER_SIZE as POSTER_ART_SIZE

IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.gif *.webp *.bmp);;All files (*.*)"
EXE_FILTER = "Executable / Shortcut (*.exe *.lnk);;All files (*.*)"
MAX_TARGETS = 3

CARD_WIDTH = 120
THUMB_SIZE = (44, 44)
# Cards per row, which depends on how much of the window the sidebar is
# taking - the folded 68px rail gives back room for one more card. Both
# are the owner's chosen widths (see grid_columns); the grid does not
# measure the available space, so a window narrower than the row needs
# will overflow rather than wrap.
GRID_COLS = 14
GRID_COLS_SIDEBAR_OPEN = 13

# The poster-size tile the Games and Apps grids draw now - the same
# card the Movies & Series page uses (the owner's ask: "make the games
# and apps cards the same size as movies cards").
POSTER_CARD_WIDTH = POSTER_ART_SIZE[0] + 20
# Fewer per row than the 120px tiles above, for the same fixed-count
# reasoning: each of these cards is half again as wide.
POSTER_GRID_COLS = 9
POSTER_GRID_COLS_SIDEBAR_OPEN = 8


def poster_grid_columns(page) -> int:
    """grid_columns' twin for the poster-size grids."""
    window = getattr(page, "app", None)
    return (POSTER_GRID_COLS if getattr(window, "_sidebar_collapsed", False)
            else POSTER_GRID_COLS_SIDEBAR_OPEN)

# Shared by Apps, Websites and Games so the three grids stay identical
# and CARD_TEXT_WIDTH below can't drift out of step with the margins it
# is derived from.
CARD_MARGINS = (8, 10, 8, 10)
# The width a card's text actually gets on screen: the fixed card width
# less the card layout's own left/right margins. The QSS border is not
# subtracted - measured, a 120px card lays its contents out across 104px.
CARD_TEXT_WIDTH = CARD_WIDTH - CARD_MARGINS[0] - CARD_MARGINS[2]

# Same shape as Games' SORT_OPTIONS ("Last Played" here is "Last Used" -
# whenever an entry's targets were last opened, see _open_entry).
SORT_OPTIONS = ["Custom Order", "Name (A-Z)", "Date Added (Newest)", "Last Used"]


def grid_columns(page) -> int:
    """How many cards this page's grid fits on one row right now.

    Read off the window every time rather than stored on the page: the
    sidebar can fold while the page is showing, and the answer has to
    change with it (main._toggle_sidebar re-flows the grid). Via
    `page.app`, not `page.window()` - pages are built with no parent and
    only get one when they are shown, so during __init__ window() is the
    page itself and a folded sidebar would go unnoticed."""
    window = getattr(page, "app", None)
    return GRID_COLS if getattr(window, "_sidebar_collapsed", False) else GRID_COLS_SIDEBAR_OPEN


# CardTextLabel moved to helpers/widgets.py - the Discover cards in
# tracker.py need the same honest wrapped-text height, and a window
# module importing another window module is how import cycles start.
# Re-exported above so every existing `link_grid.CardTextLabel` still
# resolves.


def _stamp_used(entry):
    """Record that this entry was just opened.

    **Here, not in the page that called.** The owner, 4 September 2026:
    *"the apps and websites in the main page when I open one it does not
    come 1st after 1.5 sec!"* - games did and apps and websites did not,
    and the difference was that only `LinkGridPage._open_entry` wrote
    `last_used`. Home is a web page now, and its click goes
    web_pages._open_links -> `open_link_entry` without ever touching
    that method, so nothing was stamped and server._recent_first had
    nothing to sort by.

    So the stamp belongs to the launch itself, which is the one thing
    every caller shares. `web_pages._WATCHED_FILES` already watches
    apps.json and websites.json at 150ms, so writing it here is what
    makes Home re-order inside his ~1.5s.

    One field on one entry through storage.update_entry - never the
    whole list back, which is the defect that once erased freshly
    imported games (rules/ui.md).
    """
    entry_id = entry.get("id")
    if not entry_id:
        return
    kind = ("websites.json"
            if any(str(t.get("type") or "") != "app"
                   for t in (entry.get("targets") or []))
            else "apps.json")
    # The entry may live in either file - an id is unique across both,
    # so writing the wrong one is a no-op rather than a wrong row.
    # Written 1.5s after the click, his ask of 8 October 2026 -
    # game_launch.STAMP_DELAY_S.
    try:
        from helpers import game_launch
        game_launch.stamp_later(
            entry, "last_used",
            (kind, "apps.json" if kind != "apps.json" else "websites.json",
             "comics.json"))
    except Exception:
        pass                # a launch must never fail on bookkeeping


def open_link_entry(parent, entry, label="Links"):
    """Launch every target (site/app) attached to a Websites/Apps entry.
    Shared by LinkGridPage and the Home dashboard's preview lists.

    A target whose program is no longer on disk is skipped rather than
    attempted: `cwd=` below raises `OSError` before the launch is even
    tried, and that used to reach the user as a modal dialog quoting the
    raw OS message - on a card that had just told them, in the app's own
    words, that the program is missing. The check here is
    `missing_app_targets`, the same call the card badge and Home's row
    read, so the click and the badge cannot disagree.

    `label` is the calling page's title. It named the dialog that is now
    a toast, and toasts carry no title; the parameter stays so the two
    call sites (this page's and Home's) don't have to change together.
    """
    _stamp_used(entry)
    missing = set(missing_app_targets(entry))
    launched = 0
    failures = []
    for t in entry.get("targets", []):
        target = t.get("target")
        if not target or target in missing:
            continue
        if t["type"] == "app":
            try:
                subprocess.Popen([target], shell=True,
                                  cwd=str(Path(target).parent),
                                  env=child_process.clean_env(),
                                  creationflags=child_process.flags())
            except OSError as exc:
                failures.append(exc)
                continue
        else:
            webbrowser.open(target)
        launched += 1

    if not missing and not failures:
        return
    # One message for the whole entry, never one per target: toasts all
    # stack in the same corner, so three broken targets would put three
    # boxes on top of each other.
    total = len([t for t in entry.get("targets", []) if t.get("target")])
    if failures:
        # On disk and still refusing to start - a corrupt shortcut, a
        # permissions problem. Nothing the app can do about it, so it is
        # a message rather than a dialog to click away (rules/ui.md).
        reason = getattr(failures[0], "strerror", None) or "It Wouldn't Start"
        text = f"Couldn't Open '{entry['name']}' - {reason}"
    elif launched:
        # Same words as the card's badge, which is what the user just
        # read: an entry that opens three programs and lost one still
        # did something, and saying "can't open" would be wrong.
        text = f"Opened '{entry['name']}' - {len(missing)} of {total} Not Found"
    else:
        text = f"Can't Open '{entry['name']}' - Not Found on This PC"
    show_toast(parent, text, 5000)


# A stat on a local disk is microseconds, but a path on a disconnected
# network share or an unplugged drive can block for seconds - and this
# grid is rebuilt from scratch on every visit, every sort change and
# every debounced search keystroke, so one uninstalled app on a dead
# drive would otherwise be paid for again on each redraw. Answers are
# reused for a few seconds: long enough that typing a query costs one
# check per path instead of one per rebuild, short enough that
# installing or removing a program while Atomic is open shows up on the
# next visit rather than needing a restart.
_EXISTS_TTL = 5.0
_exists_cache = {}


def _target_exists(path: str) -> bool:
    now = time.monotonic()
    cached = _exists_cache.get(path)
    if cached is not None and now - cached[0] < _EXISTS_TTL:
        return cached[1]
    # Path.exists() answers False rather than raising for a path Windows
    # can't even parse (illegal characters, a drive letter that isn't
    # mounted), which is the answer wanted here anyway.
    exists = Path(path).exists()
    _exists_cache[path] = (now, exists)
    return exists


def missing_app_targets(entry) -> list:
    """The entry's app targets whose path no longer exists - an
    uninstalled or moved program.

    App targets only. A "site" target is a URL, and asking the same
    question of one means a network probe with all of probe_site's
    deadline discipline; that is deliberately out of scope (roadmap
    #16), which is also why this needs no per-page special-casing -
    Websites entries carry no "app" target, so they simply never
    match."""
    return [t["target"] for t in entry.get("targets", [])
            if t.get("type") == "app" and t.get("target")
            and not _target_exists(t["target"])]


def _migrate_entry(entry):
    """Older saves stored a single type/target pair directly on the
    entry; fold that into the new `targets` list so existing data keeps
    working. Also backfills added_at/last_used (added once sorting/Move
    Up-Down was added, matching Games) for entries saved before either
    existed.

    Returns True when it actually changed the entry, so the caller can
    tell a real migration (which has to be written) from the ordinary
    case of already-current data (which must not be)."""
    changed = False
    if "targets" not in entry:
        entry["targets"] = [{"type": entry.pop("type", "site"), "target": entry.pop("target", "")}]
        changed = True
    if not entry.get("id"):
        # Entries saved before ids existed have none, and everything that
        # touches one entry rather than the whole list works by id -
        # update_entry, and now drag-to-reorder, which would otherwise
        # match every id-less card against every other one.
        entry["id"] = str(uuid.uuid4())
        changed = True
    if "added_at" not in entry:
        entry["added_at"] = storage.now_iso()
        changed = True
    if "last_used" not in entry:
        entry["last_used"] = None
        changed = True
    return changed


def _migrate_entries(entries):
    """(migrated list, did anything change). Applied to whatever was just
    read off disk - including inside _mutate, because a list re-read there
    can be older than the one this page was built from (Settings > Clear
    Data writes these files too), and an un-migrated entry has no id for
    update_entry or drag-reorder to work by."""
    changed = False
    for entry in entries:
        changed |= _migrate_entry(entry)
    return list(entries), changed


class LinkGridPage(GridSelection, GlassPage):
    """Base for a customizable icon+name grid of sites/apps. Subclasses
    just set DATA_FILE/TITLE/DEFAULT_ENTRIES/TARGET_KIND.

    TARGET_KIND fixes what every target on this page's entries is - "site"
    (a URL, opened in the browser) or "app" (an executable/shortcut,
    launched directly) - so the Add/Edit form doesn't need a per-target
    Website/App choice; Websites only ever adds URLs, Apps only ever adds
    executables.
    """

    DATA_FILE = "links.json"
    TITLE = "Links"
    DEFAULT_ENTRIES = []
    TARGET_KIND = "site"
    # Poster-size tiles with store-quality artwork (the Apps page, the
    # owner's ask) instead of the 120px icon tiles. Websites keep the
    # small tiles: favicons have no high-res source and a wall of
    # poster-sized favicons is worse, not bigger.
    POSTER_CARDS = False
    # What the selection bar and its messages call these - see
    # widgets.GridSelection, shared with the Games page. "entries" rather
    # than the page's own title, because one of these grids holds apps
    # and the other sites and the bar is the same bar.
    SELECTION_NOUN = ("entry", "entries")

    def __init__(self, app):
        super().__init__(parent=None)
        self.app = app
        self._init_selection()

        entries = storage.load(self.DATA_FILE, None)
        fresh = entries is None
        if fresh:
            entries = self.DEFAULT_ENTRIES
        self.entries, migrated = _migrate_entries(entries)
        # Only written when the migration actually changed something, or
        # there was no file yet. This used to write the whole list back on
        # every single visit to the page - a whole-list save off a
        # just-loaded snapshot is harmless in itself, but it meant the one
        # save shape this file is being fixed for ran every time the user
        # clicked Apps or Websites in the sidebar.
        if fresh or migrated:
            storage.save(self.DATA_FILE, self.entries)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)

        panel = QFrame(objectName="Panel")
        outer.addWidget(panel)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(24, 20, 24, 24)
        panel_layout.setSpacing(14)

        # Title only. The subtitle under it ("Sites you open all the time")
        # described what the page obviously was, and no other page carries
        # one - the mechanism goes with it rather than sitting unused.
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_box.addWidget(QLabel(self.TITLE, objectName="PanelTitle"))
        header.addLayout(title_box)
        header.addStretch()
        add_btn = QPushButton("+", objectName="AccentIcon")
        add_btn.setFixedSize(40, 40)
        add_btn.setToolTip("Add")
        add_btn.clicked.connect(self._open_add_form)
        header.addWidget(add_btn, alignment=Qt.AlignmentFlag.AlignTop)
        panel_layout.addLayout(header)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Sort:"))
        self.sort_box = smooth_combo(QComboBox())
        use_hover_cursor(self.sort_box)
        self.sort_box.addItems(SORT_OPTIONS)
        self.sort_box.currentTextChanged.connect(self._refresh_grid)
        top_row.addWidget(self.sort_box)
        # No drag hint here any more: it named a right-click Move Up/Down
        # that no longer exists, and dragging is how every page reorders.
        top_row.addStretch()
        # Debounced rather than filtering on every keystroke: each redraw
        # rebuilds every card from scratch (pages hold no state - see
        # .claude/rules/ui.md), so typing six characters would otherwise
        # rebuild the whole grid six times. Kept now that the field lives
        # in the window's bar - `refresh_filter` starts it.
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._refresh_grid)
        top_row.addWidget(self._build_select_button(
            f"Pick several {self.TITLE.lower()} and delete them at once"))
        panel_layout.addLayout(top_row)

        panel_layout.addWidget(self._build_selection_bar())

        self.grid_body = QWidget()
        self.grid_layout = QGridLayout(self.grid_body)
        self.grid_layout.setSpacing(10)
        # **Centred, not left-hugging - the same thing poster_grid does.**
        # The owner's ask, 28 August 2026: "make the games and apps and
        # webs grid in the mid like the movies". The column count here is
        # a fixed 8 or 9 (link_grid.poster_grid_columns), so on a wide
        # window the row is narrower than the area it sits in and every
        # pixel of the difference used to land on the right, which reads
        # as the page leaning left. poster_grid._left_margin solves the
        # same problem by halving the slack; a QGridLayout does it with
        # the alignment, and the last partial row still fills from the
        # left inside the centred block exactly as the poster grids' does.
        self.grid_layout.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        panel_layout.addWidget(scroll_area(self.grid_body, ground=theme.PANEL_FILL), stretch=1)

        self._drag_reorder = CardDragReorder(
            self.grid_body, self._begin_custom_order, self._drop_reorder)

        # entry id -> the drawn card's art label, so arriving artwork
        # swaps one pixmap instead of rebuilding the grid. Nothing in
        # it outlives the redraw that filled it.
        self._art_labels = {}
        self._art_signals = _ArtSignals()
        self._art_signals.ready.connect(self._on_app_art)

        self._refresh_grid()
        self._backfill_app_art()

    # ------------------------------------------------------------------
    def _backfill_app_art(self):
        """Fetch high-res artwork for every poster-card entry that has
        none (see helpers/app_art). One lookup per entry on the shared
        bounded pool; app_art caches hits and authoritative misses on
        disk, so later loads cost a stat, not a request."""
        if not self.POSTER_CARDS:
            return
        for entry in self.entries:
            if images.resolve_art_path(entry.get("art")):
                continue
            lookup_pool.submit(self._app_art_worker, entry.get("id"),
                               entry.get("name") or "")

    def _app_art_worker(self, entry_id, name):
        # Never raises - an exception here kills the pool worker thread.
        try:
            path = app_art.fetch_art(name)
        except Exception:
            path = None
        if path and entry_id:
            self._art_signals.ready.emit(entry_id, str(path))

    def _on_app_art(self, entry_id, path):
        entry = next((e for e in self.entries if e.get("id") == entry_id), None)
        if entry is None:
            return
        entry["art"] = path
        # One field on one entry - Home holds its own copy of this file
        # (see _mutate for the defect a whole-list write caused).
        storage.update_entry(self.DATA_FILE, entry_id, {"art": path})
        drawn = self._art_labels.get(entry_id)
        if drawn is not None:
            try:
                drawn.setPixmap(images.thumbnail_or_avatar(
                    path, entry.get("name") or "", (POSTER_ART_SIZE[0],
                                                    POSTER_ART_SIZE[0])))
            except RuntimeError:
                pass    # the grid rebuilt; the new card already asked

    # ------------------------------------------------------------------
    def _begin_custom_order(self):
        """A drag has started, so this page is in Custom Order from here
        on - see GamesPage._begin_custom_order, same reasoning: any other
        sort is re-applied on the next redraw and would undo the drop.

        The order on screen is saved as the custom one before the switch,
        so the switch itself moves nothing, and the dropdown is set with
        its signal blocked because a rebuild here would delete the card
        being dragged."""
        if self.sort_box.currentText() == "Custom Order":
            return
        order = [e.get("id") for e in self._sorted_entries()]
        storage.apply_custom_order(self.DATA_FILE, order)
        # In place, not reloaded: the cards on screen hold these dicts.
        storage.order_by_ids(self.entries, order)
        self.sort_box.blockSignals(True)
        self.sort_box.setCurrentText("Custom Order")
        self.sort_box.blockSignals(False)

    def _drop_reorder(self, moved_id, target_id):
        if not storage.move_entry(self.DATA_FILE, moved_id, target_id):
            return
        storage.move_in_list(self.entries, moved_id, target_id)
        defer_grid_rebuild(self._refresh_grid)

    # ------------------------------------------------------------------
    def _sorted_entries(self):
        mode = self.sort_box.currentText()
        if mode == "Name (A-Z)":
            return sorted(self.entries, key=lambda e: e["name"].lower())
        if mode == "Date Added (Newest)":
            return sorted(self.entries, key=lambda e: e.get("added_at") or "", reverse=True)
        if mode == "Last Used":
            return sorted(self.entries, key=lambda e: e.get("last_used") or "", reverse=True)
        return self.entries

    def _search_query(self) -> str:
        """What the one search field in the window's title bar currently
        says, lowercased.

        It used to be this page's own box. There is no page box any more
        (the owner's ask, 25 August 2026: one bar that searches
        everything, and remove the others), so the answer comes from the
        window - `main.MainWindow.page_filter_text`. The seam is
        deliberately this method and nothing else: every grid on the page
        already funnelled through it, so the field moving out of the page
        changed one line rather than every caller."""
        window = self.window()
        getter = getattr(window, "page_filter_text", None)
        if not callable(getter):
            return ""
        return getter()

    def refresh_filter(self):
        """Redraw against the field's current text. Called by the window
        as it is typed into.

        Debounced through the same timer the page's own box used, and
        for the same measured reason: a redraw rebuilds every card from
        scratch, so six characters would otherwise rebuild the grid six
        times."""
        timer = getattr(self, "_search_timer", None)
        if timer is not None:
            timer.start()

    def _visible_entries(self):
        """What the grid draws: the sorted list narrowed by the search box.

        Deliberately not folded into _sorted_entries - that one is what
        _begin_custom_order writes out as the custom order, and it has to
        stay the whole list even if a query were somehow active."""
        query = self._search_query()
        entries = self._sorted_entries()
        if not query:
            return entries
        # Plain case-insensitive substring, not a fuzzy match: same
        # reasoning as the tracker pages - the user is looking for a name
        # they know is there, and near-misses quietly included make a
        # short query look like it failed to filter at all.
        return [e for e in entries if query in (e.get("name") or "").lower()]

    def _refresh_grid(self, *_args):
        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            widget = item.widget()
            if widget:
                # deleteLater() alone leaves the widget visible (just no
                # longer laid out) until Qt gets around to the deferred
                # delete - hide() immediately so a leftover "no entries
                # yet" placeholder doesn't linger behind the first card
                # added right after it.
                widget.hide()
                widget.deleteLater()
        self._clear_selection_cards()
        # Emptied with the cards it names, same reason as the selection
        # map above.
        self._art_labels = {}

        # Dragging is off while a search is narrowing the grid: a drop
        # writes the order that is on screen (see _begin_custom_order),
        # and that isn't the whole order while cards are hidden.
        narrowed = bool(self._search_query())

        entries = self._visible_entries()
        # Before the early return below as well as the draw: a search
        # that matches nothing must still drop the selection it hid.
        self._prune_selection({e.get("id") for e in entries})
        if not entries:
            message = (f"Nothing here matches '{self._search_query()}'."
                       if narrowed
                       else f"No {self.TITLE.lower()} yet - click '+' to create one.")
            self.grid_layout.addWidget(QLabel(message, objectName="Muted"), 0, 0)
            return

        columns = (poster_grid_columns(self) if self.POSTER_CARDS
                   else grid_columns(self))
        for index, entry in enumerate(entries):
            # Dragging is off while selecting as well as while the grid is
            # narrowed: both a drag and a pick want the same left press.
            card = self._build_card(entry, draggable=not narrowed and not self._select_mode)
            self.grid_layout.addWidget(card, index // columns, index % columns)

    def relayout_for_sidebar(self):
        """Re-flow the grid because the sidebar folded or unfolded, which
        changes how many cards fit on a row. Called by main, on whatever
        page is showing - so the row width follows the fold instead of
        waiting for the next visit to this page."""
        self._refresh_grid()

    def _build_card(self, entry, draggable=True):
        # No matte any more: a plain #Card is the frameless tile now
        # (theme.py) - icon and name floating on the ground, box only on
        # hover - the same Harbor language the poster grids and Home use.
        poster = self.POSTER_CARDS
        card = Card(hoverable=True)
        card.setFixedWidth(POSTER_CARD_WIDTH if poster else CARD_WIDTH)
        layout = QVBoxLayout(card)
        layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.setContentsMargins(*CARD_MARGINS)

        missing = missing_app_targets(entry)

        icon = QLabel()
        # Resolved, not read as written: the saved path may name a cache
        # this machine does not have (helpers/art_paths). When neither
        # picture can be found at all, the extracted icon is re-made in
        # the background and written back for the next build.
        art = images.resolve_art_path(entry.get("art"))
        image = images.resolve_art_path(entry.get("image"))
        if not art and not image:
            art_paths.heal_missing_art(entry, self.DATA_FILE)
        if poster:
            # Square, at the poster card's full width: store icons are
            # square originals, and cropping one to the movie tile's
            # portrait would cut the sides off every logo. Falls back to
            # the extracted icon (soft at this size but recognisable),
            # then the letter avatar.
            art_size = (POSTER_ART_SIZE[0], POSTER_ART_SIZE[0])
            icon.setFixedSize(*art_size)
            icon.setPixmap(images.thumbnail_or_avatar(
                art or image, entry["name"], art_size))
            self._art_labels[entry.get("id")] = icon
        else:
            icon.setFixedSize(*THUMB_SIZE)
            icon.setPixmap(images.thumbnail_or_avatar(
                image, entry["name"], THUMB_SIZE))
        if missing:
            # Dimmed rather than swapped for a warning glyph: the icon is
            # how a card is picked out of a grid at a glance, and losing
            # it would make the row harder to read, not clearer. The
            # badge below is what actually states the verdict.
            faded = QGraphicsOpacityEffect(icon)
            faded.setOpacity(0.3)
            icon.setGraphicsEffect(faded)
        layout.addWidget(icon, alignment=Qt.AlignmentFlag.AlignHCenter)

        text_width = (POSTER_CARD_WIDTH - CARD_MARGINS[0] - CARD_MARGINS[2]
                      if poster else CARD_TEXT_WIDTH)
        name = CardTextLabel(entry["name"], width=text_width)
        name.setObjectName("CardTitle")
        layout.addWidget(name)

        if missing:
            total = len([t for t in entry.get("targets", []) if t.get("target")])
            # "Not found" only when nothing on this card can launch; an
            # entry that opens three programs and lost one still works,
            # and saying otherwise would be wrong rather than cautious.
            text = ("Not found" if len(missing) >= total
                    else f"{len(missing)} of {total} not found")
            badge = CardTextLabel(text, width=text_width)
            badge.setStyleSheet(
                f"color: {theme.DANGER}; font-weight: 700; font-size: 8pt; background: transparent;")
            layout.addWidget(badge)
            # The card itself carries the paths - the badge has room for
            # a verdict, not for a path, and "which one?" is the next
            # question on an entry that launches more than one.
            card.setToolTip("No longer on disk:\n" + "\n".join(missing))

        if self._select_mode:
            # After the layout's own widgets, so the mark stacks above
            # them rather than under the icon.
            self._attach_selection_badge(card, entry.get("id"))
            card.clicked.connect(lambda en_id=entry.get("id"): self._toggle_selected(en_id))
        else:
            card.clicked.connect(lambda en=entry: self._open_entry(en))
        card.rightClicked.connect(lambda event, en=entry: self._show_context_menu(event, en))
        if draggable:
            self._drag_reorder.attach(card, entry.get("id"))
        return card

    def _show_context_menu(self, event, entry):
        menu = QMenu(self)
        menu.addAction("Edit", lambda: self._open_edit_form(entry))
        # The second way into selection mode, from the card the user is
        # already pointing at - the toolbar button alone means noticing a
        # word at the far end of the row before knowing to look for it.
        # Same entry point the tracker pages carry.
        if not self._select_mode:
            menu.addAction("Select", lambda: self._set_select_mode(True, entry.get("id")))
        # No Move Up/Move Down: these cards reorder by dragging, same as
        # every other page, and the menu items only appeared under one sort
        # mode - a second, worse way to do the same thing.
        menu.addAction("Delete", lambda: self._remove_entry(entry))
        menu.exec(event.globalPosition().toPoint())

    # ------------------------------------------------------------------
    def _mutate(self, apply_change):
        """Apply a change to the saved list and redraw - GamesPage._mutate,
        same reasoning and same shape.

        Re-reads the file and works on that rather than saving this page's
        own `self.entries`: Home holds its own copy of apps.json and
        websites.json, and Settings > Clear Data can empty either one
        while this page sits open behind the dialog (main.py's
        refresh_current_page names that exact race). Writing back the
        snapshot this page was built from would roll all of that back -
        which is how reordering one game once erased a whole batch of
        freshly imported ones."""
        self.entries, _ = _migrate_entries(storage.load(self.DATA_FILE, []))
        apply_change(self.entries)
        storage.save(self.DATA_FILE, self.entries)
        self._refresh_grid()

    @staticmethod
    def _index_of(entries, entry):
        return next((i for i, e in enumerate(entries) if e.get("id") == entry.get("id")), None)

    def _open_entry(self, entry):
        # The stamp is written by open_link_entry itself now - one field
        # on one entry, so no whole-list write and no redraw of cards
        # the user is still looking at - because Home opens an entry
        # without ever reaching this method (see _stamp_used).
        open_link_entry(self, entry, self.TITLE)
        if self.sort_box.currentText() == "Last Used":
            self._refresh_grid()

    def _remove_entry(self, entry):
        if not confirm(self, "Remove", f"Remove '{entry['name']}'?", danger=True):
            return

        # The whole record, copied before it is dropped: the cards holding
        # this dict are about to be torn down and _mutate re-reads the
        # file into fresh dicts, so nothing else keeps it alive. Deep,
        # because `targets` is a list of dicts and undo has to put back
        # the entry that was removed, not a shell of it.
        removed = copy.deepcopy(entry)
        removed_at = []

        def apply_change(entries):
            idx = self._index_of(entries, entry)
            if idx is not None:
                entries.pop(idx)
                # Where it sat in the saved list, so undo restores its
                # place under Custom Order and not just its existence.
                removed_at.append(idx)

        self._mutate(apply_change)
        show_undo_toast(self, f"Removed '{removed['name']}' - Click to Undo",
                        lambda: self._restore_entry(removed, removed_at),
                        on_redo=lambda: self._delete_ids([removed.get("id")]))

    def _restore_entry(self, entry, removed_at):
        def apply_change(entries):
            # Clamped rather than trusted: the file is re-read here, and
            # another page (or Settings > Clear Data) can have shortened
            # the list since the removal.
            index = removed_at[0] if removed_at else len(entries)
            entries.insert(min(index, len(entries)), entry)

        self._mutate(apply_change)
        return f"Restored '{entry['name']}'"

    def _open_add_form(self):
        EntryForm(self, None, on_save=self._on_form_save)

    def _open_edit_form(self, entry):
        EntryForm(self, entry, on_save=self._on_form_save)

    def _on_form_save(self, entry, is_new):
        if is_new:
            entry["added_at"] = storage.now_iso()
            entry["last_used"] = None
            self._mutate(lambda entries: entries.append(entry))
            return
        # An edit touches only this entry's own fields; update_entry
        # merges them into the file as it stands now. The form has
        # already applied them to the dict the cards hold, so the page
        # only needs the redraw.
        storage.update_entry(self.DATA_FILE, entry.get("id"), {
            "name": entry["name"], "targets": entry["targets"], "image": entry.get("image"),
        })
        self._refresh_grid()


class TargetRow(QWidget):
    """One URL/path field, used up to MAX_TARGETS times per entry. `kind`
    ("site" or "app", fixed by the owning page's TARGET_KIND) decides the
    placeholder text and whether a Browse... button is shown - there's no
    per-row type choice anymore, each page is single-purpose.

    `on_target_changed` (if given) fires with this row's `get()` result
    whenever the target actually changes - used by the first row to
    auto-fetch the entry's icon instead of making the user pick one."""

    def __init__(self, label_text, kind, parent=None, on_target_changed=None):
        super().__init__(parent)
        self.kind = kind
        self._on_target_changed = on_target_changed
        self._last_notified = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(QLabel(label_text, objectName="Muted"))

        row = QHBoxLayout()
        row.setSpacing(6)

        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText(
            "Path to .exe/.lnk" if kind == "app" else "https://example.com"
        )
        self.target_edit.editingFinished.connect(self._notify_change)
        row.addWidget(self.target_edit, stretch=1)

        # **Parented on construction, not by the addWidget below.** `row`
        # is a free-standing QHBoxLayout at this point - it is not
        # attached to a widget until `layout.addLayout(row)` at the end -
        # so adding to it reparents nothing, and the setVisible(True)
        # underneath was landing on a widget with no parent. Qt promotes
        # that to a *window*, and widgets.install_stray_window_guard
        # then suppresses it for good: the owner's log carries "stray
        # window suppressed: QPushButton#Small" and the Apps page had
        # lost its browse-for-an-exe button. Same trap as details.py's
        # Save button; the guard now reconsiders too, but a widget that
        # never becomes a stray needs neither fix.
        self.browse_btn = QPushButton("...", self, objectName="Small")
        self.browse_btn.setFixedWidth(36)
        self.browse_btn.clicked.connect(self._browse)
        self.browse_btn.setVisible(kind == "app")
        row.addWidget(self.browse_btn)

        layout.addLayout(row)

    def _notify_change(self):
        if not self._on_target_changed:
            return
        data = self.get()
        key = data["target"] if data else None
        if key == self._last_notified:
            return
        self._last_notified = key
        self._on_target_changed(data)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select an executable or shortcut", "", EXE_FILTER)
        if path:
            self.target_edit.setText(path)
            self._notify_change()

    def get(self):
        target = self.target_edit.text().strip()
        if not target:
            return None
        return {"type": self.kind, "target": target}

    def set(self, data):
        if not data:
            return
        self.target_edit.setText(data.get("target", ""))


class _IconSignals(QObject):
    ready = Signal(str, str)  # target (identity check), local path ("" = failed)


class _ArtSignals(QObject):
    # entry id -> local high-res artwork path, back from the lookup pool
    # so the storage write and the repaint stay on the UI thread.
    ready = Signal(str, str)


class EntryForm(QDialog):
    def __init__(self, parent, entry, on_save):
        super().__init__(parent)
        self.on_save = on_save
        self.entry = entry
        self.is_new = entry is None
        self.target_kind = getattr(parent, "TARGET_KIND", "site")
        self.image_path = entry.get("image") if entry else None
        # Only auto-fetch an icon while there isn't one yet - once an
        # entry has an image (auto-fetched or manually chosen), further
        # target edits don't silently replace it.
        self.auto_image = self.image_path is None
        self._icon_signals = _IconSignals()
        self._icon_signals.ready.connect(self._on_site_icon_ready)

        self.setWindowTitle("Edit Entry" if entry else "Add Entry")
        # 590 tall, up from the framed 560: the panel carries its own
        # heading now, where the native title bar used to.
        self.setFixedSize(420, 590)

        form = QVBoxLayout(self)
        form.setContentsMargins(24, 20, 24, 16)
        form.setSpacing(4)

        form.addWidget(QLabel("Name"))
        self.name_edit = QLineEdit(entry["name"] if entry else "")
        form.addWidget(self.name_edit)

        kind_label = "apps" if self.target_kind == "app" else "URLs"
        form.addSpacing(10)
        form.addWidget(QLabel(f"Opens (up to {MAX_TARGETS} {kind_label} at once)"))
        existing_targets = entry.get("targets", []) if entry else []
        labels = ["Target 1", "Target 2 (optional)", "Target 3 (optional)"]
        self.rows = []
        for i in range(MAX_TARGETS):
            row = TargetRow(labels[i], self.target_kind,
                             on_target_changed=self._on_primary_target_changed if i == 0 else None)
            if i < len(existing_targets):
                row.set(existing_targets[i])
            form.addWidget(row)
            self.rows.append(row)

        form.addSpacing(10)
        form.addWidget(QLabel("Image (auto-detected from Target 1 - override below if needed)"))
        image_row = QHBoxLayout()
        self.preview_label = QLabel()
        self.preview_label.setFixedSize(56, 56)
        image_row.addWidget(self.preview_label)
        choose_btn = QPushButton("Choose Image...")
        choose_btn.clicked.connect(self._choose_image)
        image_row.addWidget(choose_btn)
        image_row.addStretch()
        form.addLayout(image_row)
        self._refresh_preview()

        form.addStretch()
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = QPushButton("Save", objectName="Accent")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)
        form.addLayout(btn_row)

        frameless_dialog(self, title=self.windowTitle())
        self.exec()

    def _on_primary_target_changed(self, target_data):
        if not self.auto_image or not target_data:
            return
        kind, target = target_data["type"], target_data["target"]
        if kind == "app":
            path = images.extract_app_icon(target)
            if path:
                self.image_path = str(path)
                self._refresh_preview()
        else:
            threading.Thread(target=self._fetch_site_icon_worker, args=(target,), daemon=True).start()

    def _fetch_site_icon_worker(self, target):
        # Must never raise: an uncaught exception here would kill the
        # background thread silently.
        try:
            path = images.fetch_site_icon(target)
        except Exception:
            path = None
        self._icon_signals.ready.emit(target, str(path) if path else "")

    def _on_site_icon_ready(self, target, path):
        current = self.rows[0].get()
        if not self.auto_image or not path or not current or current["target"] != target:
            return  # stale - the target changed again before this returned
        self.image_path = path
        self._refresh_preview()

    def _choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose an image", "", IMAGE_FILTER)
        if path:
            self.image_path = path
            self.auto_image = False
            self._refresh_preview()

    def _refresh_preview(self):
        name = self.name_edit.text() or "?"
        self.preview_label.setPixmap(images.thumbnail_or_avatar(self.image_path, name, (56, 56)))

    def _save(self):
        name = self.name_edit.text().strip()
        targets = [t for t in (row.get() for row in self.rows) if t]
        if not name or not targets:
            # Named for the thing this dialog actually collects - the
            # owner's ask, 24 August 2026: "make it says app in the app
            # adding instead of (URL/app), and in the web adding make it
            # says URL". "URL/app" was one message written to cover both
            # forms, and on either of them half of it is about something
            # the dialog has no field for. `target_kind` is already what
            # decides the field's placeholder and the Browse button
            # (see TargetRow), so it decides the wording too.
            noun = "app" if self.target_kind == "app" else "URL"
            inform(self, "Links", f"Name and at least one {noun} are required.")
            return

        if self.is_new:
            self.entry = {"id": str(uuid.uuid4())}
        self.entry.update(name=name, targets=targets, image=self.image_path)
        self.on_save(self.entry, self.is_new)
        self.accept()
