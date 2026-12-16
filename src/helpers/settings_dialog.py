"""Settings window: a category sidebar (mirroring the main app window's
own sidebar) on the left, the selected category's controls on the right.

General: Windows-startup toggle (plus whether that sign-in launch opens
full screen), and which sections show up in the main
sidebar (Anime, Reading, Series, Games, Apps, Websites can each be hidden
without losing their saved data). Watching: the resolution the in-app
player starts on (anime, films and series play inside the app now, so
there is no per-entry "where does this open" list here any more, and the
Stremio account sign-in is gone at the owner's ask - see
_build_anime_page).
Reading: the list of manga/manhwa/manhua reading sites the
Reading page can search and open to, plus an optional music/ambience URL.
Games: each game launcher's install directory, so the Games page can
bulk-import every game it finds there (see helpers.launchers) instead of
adding each one by hand. Data: export the categories you tick (anime,
manhwa, websites, settings...) to a zip and import them again, by
category (helpers.data_transfer), wipe one content category's saved entries at a time,
or uninstall the app entirely (every saved file plus the app itself).
"""

import copy
import json
import threading
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
    QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from . import (
    app_settings, changes, data_transfer, global_search, launchers, logs,
    nav_config, startup, storage, theme, uninstall, updater,
)
from .widgets import (confirm, finish_toast, frameless_dialog, inform,
                      show_toast, smooth_buttons, smooth_combo, use_hover_cursor)

# "Watching", not "Anime & Series": that name predates films being tracked,
# and the page's settings serve all three media. The
# literal "Anime, Movies & Series" was measured against this
# sidebar and does not fit - it needs 192px of the list's 182px and elides
# to "Anime, Movies & Seri..." (Segoe UI 10.5 at 125% scaling; "Anime,
# Films & Series" clears it by 3px, which is no margin at all on a
# different font or scale factor). "Watching" needs 104px, cannot read as
# excluding films, and pairs with "Reading" one row below - the two things
# the tracker does.
CATEGORIES = ["General", "Preferences", "Notifications", "Watching", "Reading",
              "Games", "API Keys", "Data", "Keybinds", "Uninstall"]

# Uninstall is a category rather than a section at the bottom of Data,
# and it is the one row drawn in the danger colour: it deletes every
# saved file and removes the app, and it should not sit one careless
# scroll below the buttons that wipe a single category.
DANGER_CATEGORY = "Uninstall"

# Width of the key-combination column under Keybinds, so every
# description starts at the same x rather than stepping with the
# combination's length. Measured, not guessed, and re-measured whenever
# a row is added - a fixed width narrower than its content clips rather
# than wraps.
#
#   92   the keys as one plain string
#   124  each key in its own frame; longest was "Ctrl+1-9" at 111px
#   184  the player and reader rows, 28 August 2026; longest is
#        "Backspace / PageUp" at 180px
#   308  the same row, re-measured properly the same day
#
# **The 184 and the 180 in it were measured wrong, and the row was
# clipped on screen because of it.** They were taken from a `_key_caps`
# holder built in a QApplication that had never been given
# theme.apply_theme, so the caps carried no #KeyCap padding, border or
# 600 weight at all - the number was the bare text. Under the real
# stylesheet that same row is 296px, and 308px once the caps became
# pills (the owner's fully-rounded frame, +3px of padding a side, over
# two caps and two sides). Caught by a screenshot: "Backspace" and
# "PageDown" were being cut off square at the column edge.
#
# Re-measure with `theme.apply_theme(app)` called first, or the number
# will be wrong again in the same direction.
#
# Every row was measured by building _key_caps for it and reading the
# sizeHint, which is also what caught "Alt+Left / Alt+Right" at 247px -
# now two rows, because widening the column to fit one entry leaves
# every other row with a hand's width of gap before its description.
KEYBIND_COLUMN_WIDTH = 308

# The API-key page's two fixed columns, so every field starts and ends at
# the same x rather than stepping with the service's name. Sized off the
# longest label in app_settings.API_KEYS ("TMDB (The Movie Database)")
# and off "Not set", both with room for a wider font or scale factor.
API_KEY_LABEL_WIDTH = 190
API_KEY_STATE_WIDTH = 56

# Slack added to the measured height of the category rows: the selected
# row's QSS border draws at the very edge of its box, and without a few
# pixels spare the list clips its own bottom border off - the same margin
# main.NavListWidget keeps, for the same reason.
CATEGORY_LIST_PADDING = 12

# How each stored resolution reads in the Watching page's dropdown. Same
# order as app_settings.RESOLUTION_CHOICES, which is the order the player
# ranks in - highest first, "best" last because it is not a resolution
# but an instruction. "2160p" is spelled out as 4K as well: the sources
# are labelled 2160p and the person choosing thinks in 4K.
RESOLUTION_LABELS = {
    "2160p": "4K (2160p)",
    "1080p": "1080p (recommended)",
    "720p": "720p",
    "480p": "480p",
    "best": "Best available",
}

# (display name, data file, predicate). A predicate of None means "clear
# the whole file" (Series/Games/Apps/Websites each hold only their own
# entries) - Anime and Reading share tracker.json, so those two instead
# filter out just the matching type(s) and keep the rest. Mirrors
# windows.tracker.MANGA_TYPES, duplicated here rather than imported to
# avoid a helpers -> windows dependency for one 3-value tuple.
# **Rebuilt 21 August 2026 to match where the app actually keeps things.**
# It had drifted, and silently: "Anime" cleared `tracker.json` for
# entries typed Anime, but anime moved into `series.json` when the two
# watch pages merged (main._merge_anime_into_series) - so ticking Anime
# cleared *nothing at all* (measured: 0 entries), while ticking "Series"
# wiped every anime with it (measured: all 6). A destructive control
# that does nothing, beside one that does more than it says, is the
# worst pair of the two.
#
# So the three watch kinds are named separately and keyed off the type
# they are really stored under, reading is the whole of tracker.json
# (which holds nothing else since the merge), and the three files the
# app has grown since - history, downloads and the catalogue cache - are
# offered instead of being unclearable.
# **"Saved" leads every entry category** - the owner's ask, 23 August
# 2026. "Anime" beside "Watch & Read History" reads as though it clears
# anime *itself*; what it actually clears is the anime he has saved. The
# three rows below the entry categories keep their own names, because
# they are not saved entries and prefixing them would be a lie.
CLEAR_CATEGORIES = [
    ("Saved Anime", "series.json", lambda e: e.get("type") == "Anime"),
    ("Saved Series", "series.json", lambda e: e.get("type") == "Series"),
    ("Saved Movies", "series.json", lambda e: e.get("type") == "Movie"),
    ("Saved Reading", "tracker.json", None),
    ("Saved Games", "games.json", None),
    ("Saved Apps", "apps.json", None),
    ("Saved Websites", "websites.json", None),
    # Not entries, but the three other things this app accumulates and
    # that someone clearing data plainly means to include.
    ("Watch & Read History", "history.json", None),
    ("Download Queue", "downloads.json", None),
    ("Cached Discover Results", "discover_cache.json", None),
]


# The Stremio account sign-in that used to live on the Watching page is
# gone entirely, at the owner's ask. A session saved before the removal
# keeps working - app_settings still holds and serves the auth key and
# the tracker still syncs with it - there is simply no UI here to add or
# replace one any more.


def _key_caps(keys: str) -> QWidget:
    """"Ctrl+K" as two framed keys with a plus between them.

    Split on "+" rather than parsed: every combination in SHORTCUTS is
    plus-separated, so a parser would be code with nothing to decide.
    "Ctrl+," survives it - the comma is the second half - and "Ctrl+1-9"
    keeps its range on one cap, which is what it is: one key, any of
    nine. A lone "+" is guarded below, because the reader binds one.

    **" / " separates alternatives**, added 28 August 2026 with the
    player and reader rows: "Left / Right" and "Space / PageDown" are two
    keys that do related things, and giving each its own row would say
    the list is twice as long as the thing it describes. The slash is
    drawn between the two runs of caps, so each side still reads as
    keys. Split on " / " with the spaces, so the reader's "+ / -" zoom
    row survives - a bare "/" would cut "Ctrl+/" in half if one is ever
    added.
    """
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    for alt_index, alternative in enumerate(keys.split(" / ")):
        if alt_index:
            row.addWidget(QLabel("/", objectName="KeyPlus"))
        # **A lone "+" is a key, not a separator.** The reader's zoom row
        # is "+ / -", and splitting that on "+" gave two empty caps with a
        # plus between them - visible in the very first render of this
        # page. The old docstring's "no key in it is itself a plus" was
        # true until the reader rows were added.
        parts = [alternative] if alternative == "+" else alternative.split("+")
        for index, key in enumerate(parts):
            if index:
                row.addWidget(QLabel("+", objectName="KeyPlus"))
            row.addWidget(QLabel(key, objectName="KeyCap"))
    # Left-aligned in a fixed-width column: without this the caps spread
    # across the whole column and stop lining up with the row above.
    row.addStretch()
    return holder


def add_spoiler_controls(form, owner=None):
    """The two spoiler controls, appended to `form`.

    One function rather than two copies because they are drawn in two
    places now - Settings > Preferences and the first-run wizard's
    Preferences step (the owner's ask, 28 August 2026: "make sure to
    show the preferences page in the set up configuration"). A second
    hand-written copy is a second thing to forget when the wording
    changes.

    `owner` is only used to keep the checkboxes reachable by name, which
    is what the existing tests drive them through; passing None is fine
    for a caller that has no need of them.

    Both write straight through on toggle, like every other control in
    Settings. Nothing here is undone by Cancel except through the
    snapshot SettingsDialog.reject restores."""
    form.addWidget(QLabel("Spoilers", objectName="SectionTitle"))
    spoilers_hint = QLabel(
        "What episode and chapter rows are allowed to give away before "
        "you get there.", objectName="Muted")
    spoilers_hint.setWordWrap(True)
    form.addWidget(spoilers_hint)

    blur_check = QCheckBox("Blur episode images")
    blur_check.setChecked(app_settings.get_blur_episode_stills())
    blur_check.toggled.connect(app_settings.set_blur_episode_stills)
    form.addWidget(blur_check)
    blur_hint = QLabel(
        "Episode rows show a picture of the episode. Turn this on to "
        "soften them, so a still cannot give away what happens. Takes "
        "effect the next time a title's page is opened.",
        objectName="Muted")
    blur_hint.setWordWrap(True)
    form.addWidget(blur_hint)

    names_check = QCheckBox("Show episode and chapter numbers only")
    names_check.setChecked(app_settings.get_hide_entry_names())
    names_check.toggled.connect(app_settings.set_hide_entry_names)
    form.addWidget(names_check)
    names_hint = QLabel(
        "Leaves the title off every episode and chapter row, so a name "
        "cannot give away what happens before you get there. The number "
        "stays. Takes effect the next time a title's page is opened.",
        objectName="Muted")
    names_hint.setWordWrap(True)
    form.addWidget(names_hint)

    if owner is not None:
        owner.blur_stills_check = blur_check
        owner.hide_names_check = names_check
    return blur_check, names_check


class _LauncherImportSignals(QObject):
    done = Signal(str, int)  # launcher key, number of games added


class _UpdateSignals(QObject):
    # The check and the download both run off the UI thread; these carry
    # their results back onto it.
    checked = Signal(object, str)      # update dict (or None), error message
    progress = Signal(int, int)        # bytes received, total
    downloaded = Signal(object, str)   # downloaded Path (or None), error message


class _NoScrollList(QListWidget):
    """The settings sidebar, which does not scroll at all.

    Every category fits - the list is sized to hold all of them (see
    where its height is set) - so there is nothing below the fold to
    reach, and the ways it could still move were all bugs. Selecting a
    row used to slide the list (fixed once with setAutoScroll(False),
    the owner's "when I click Uninstall the list scrolls down!!"), and
    the wheel could still shift it a few pixels with the scrollbars
    hidden, which leaves rows off the top with no way back.

    The wheel is ignored rather than consumed, so the gesture is simply
    not this widget's - nothing behind it scrolls either, and that is
    the intent (the owner, 26 August 2026: remove it completely).
    """

    def wheelEvent(self, event):
        event.ignore()

    def scrollContentsBy(self, dx, dy):
        # Belt and braces: anything that asks the view to scroll - a
        # keyboard move, an ensureVisible from deep inside Qt - is
        # answered by not moving.
        return


def _plain_scroller(body: QWidget) -> QScrollArea:
    """A Settings page that scrolls exactly the way Windows does.

    **The owner's ask, 1 September 2026: "make scrolling in the settings
    100% normal with no edits on notches".** So this is deliberately not
    widgets.scroll_area, which installs the app's smooth-wheel model -
    the per-notch distance, the glide and the pacing that the pages
    want. A dialog is not a page: it is short, it is read rather than
    browsed, and every one of those behaviours is felt as the settings
    "not scrolling like everything else on the computer".

    What is kept from that scroller is the one thing that was never
    about notches: an **opaque** viewport. A transparent scroll body
    denies Qt its blit path and makes it repaint every visible widget
    every frame - measured on Home at 29.4ms per frame, 100% of them
    over a 16.7ms budget, against 4.6ms and none once it had a ground.
    That is a paint cost, not a wheel behaviour, and dropping it would
    trade one complaint for a worse one.
    """
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(body)
    area.setStyleSheet(f"QScrollArea {{ background: {theme.BG}; border: 0; }}")
    body.setAutoFillBackground(True)
    palette = body.palette()
    palette.setColor(body.backgroundRole(), QColor(theme.BG))
    body.setPalette(palette)
    area.viewport().setAutoFillBackground(True)
    area.viewport().setPalette(palette)
    return area


def _pointing_hands(page):
    """The pointing hand over everything on `page` that can be pressed -
    the owner, 1 October 2026: "in the settings change the mouse cursor
    hover, to finger pointing". Only a few buttons here had asked for it
    one by one; a page is swept once, when it is first built, and a
    control that already has the hand is left alone."""
    for widget in page.findChildren((QPushButton, QCheckBox, QComboBox)):
        if widget.property("pointingHand"):
            continue
        widget.setProperty("pointingHand", True)
        use_hover_cursor(widget)


def _round_save(button):
    """The white pill Save. Its own sheet, which outranks both the app's
    #Accent rule and a dialog's: through the dialog alone it kept square
    corners (photographed, 1 October 2026)."""
    button.setStyleSheet(
        f"QPushButton#Accent {{ background: {theme.ACCENT_HOVER};"
        f" color: {theme.ON_ACCENT}; border: none; border-radius: {theme.RADIUS_SM}px;"
        f" padding: 7px 22px; font-weight: 700; }}"
        f"QPushButton#Accent:hover {{ background: {theme.rgba(theme.ACCENT_HOVER, 205)}; }}")
    return button


def _size_text(size):
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.0f} MB"
    return f"{max(1, round(size / 1024))} KB"


class _ExportJob(QObject):
    """One export on a worker thread, reporting back through `done`.

    Parented to the main window, not to Settings: the window may be
    closed while the zip is still being written, and the toast that
    says "Exporting..." has to be told how it ended either way. The slot
    is a method, never a lambda (ui.md, "A self-running Qt object never
    calls a lambda")."""

    done = Signal(object, int)   # error (None on success), files written

    def __init__(self, anchor, toast, path, keys):
        super().__init__(anchor)
        self._anchor = anchor
        self._toast = toast
        self._path = path
        self._keys = keys
        self.done.connect(self._finish)

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        # A background thread must never raise (integrations.md): the
        # toast would say "Exporting..." until it timed out.
        try:
            written = data_transfer.write_export(self._path, self._keys)
            self.done.emit(None, written)
        except Exception as exc:
            logs.exception(f"Could not write an export to {self._path}")
            self.done.emit(exc, 0)

    def _finish(self, error, written):
        keys = self._keys
        if error is None:
            logs.info(f"export: {', '.join(keys)} -> {written} files")
            finish_toast(self._toast, self._anchor,
                         f"Exported {len(keys)} "
                         f"{'Category' if len(keys) == 1 else 'Categories'}")
        else:
            finish_toast(self._toast, self._anchor, "Export Failed")
            # A dialog as well as the toast: an export the user believes
            # they have and doesn't is the failure this feature exists
            # to prevent.
            inform(self._anchor, "Export Data",
                   "Could not write the file there. Try another folder - a "
                   "system folder or a full drive will refuse.")
        self.deleteLater()


class _TransferDialog(QDialog):
    """The page Export and Import open: one tick box per category in
    data_transfer.CATEGORIES, grouped Watch / Read / Library / Activity /
    App, each carrying how much it holds.

    Export (`local` given) lists every category, ticked by default except
    the caches; one with nothing saved is greyed, because exporting an
    empty Anime would wipe the anime of whoever imports it. Import
    (`export` given) lists only what the file carries, ticked, except a
    kind the file holds none of - an old full backup's series.json
    carries all three watched kinds even when one of them is empty, and
    importing that one would only clear it here."""

    COLUMNS = 3

    def __init__(self, parent, title, action_text, *, local=None, export=None):
        super().__init__(parent)
        self._checks = {}
        body = QVBoxLayout(self)
        body.setContentsMargins(24, 20, 24, 18)
        body.setSpacing(8)

        hint = QLabel(
            "Tick what goes into the file." if export is None else
            "This is what the file holds. Untick anything you want to keep "
            "as it is on this PC.", objectName="Muted")
        hint.setWordWrap(True)
        body.addWidget(hint)

        self._select_all = QCheckBox("Select All")
        self._select_all.toggled.connect(self._toggle_all)
        body.addWidget(self._select_all)

        for group in data_transfer.GROUPS:
            cats = [c for c in data_transfer.CATEGORIES if c.group == group
                    and (export is None or c.key in export.keys)]
            if not cats:
                continue
            body.addSpacing(6)
            body.addWidget(QLabel(group, objectName="SectionTitle"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(6)
            for column in range(self.COLUMNS):
                grid.setColumnMinimumWidth(column, 170)
            for index, cat in enumerate(cats):
                if export is None:
                    count, size = local.get(cat.key, (0, 0))
                    empty = not count and not size
                else:
                    count, size = export.count(cat.key), 0
                    empty = count == 0
                if count is not None:
                    text = f"{cat.label} ({count})"
                elif size:
                    text = f"{cat.label} ({_size_text(size)})"
                else:
                    text = cat.label
                # `&&`: a single ampersand is a mnemonic to Qt and is
                # swallowed ("Watch  Read History" - the Clear Data list
                # paid for this first).
                cb = QCheckBox(text.replace("&", "&&"))
                if cat.hint:
                    cb.setToolTip(cat.hint)
                if export is None and empty:
                    cb.setEnabled(False)
                    cb.setToolTip("Nothing of this kind is saved on this PC.")
                else:
                    cb.setChecked((cat.default if export is None else True)
                                  and not empty)
                cb.toggled.connect(self._sync)
                grid.addWidget(cb, index // self.COLUMNS, index % self.COLUMNS)
                self._checks[cat.key] = cb
            body.addLayout(grid)

        # Import only: how the ticked kinds meet what is saved here. The
        # owner's ask, 7 December 2026: "make the user choose the merge or
        # replace!". Two of the app's own tick boxes, exclusive: no
        # QRadioButton is styled anywhere in this app, and an unstyled one
        # is the platform's white circle on this ground (ui.md's
        # accent-color note is the same lesson on the web side). Merge
        # starts chosen because it cannot lose anything.
        self._merge = self._replace = None
        if export is not None:
            body.addSpacing(6)
            body.addWidget(QLabel("How", objectName="SectionTitle"))
            self._mode_group = QButtonGroup(self)
            self._mode_group.setExclusive(True)
            for attr, text, detail in (
                    ("_merge", "Merge",
                     "Adds what this PC doesn't have yet. Nothing saved here "
                     "is changed or removed."),
                    ("_replace", "Replace",
                     "The ticked kinds on this PC become exactly what the "
                     "file holds. Anything of those kinds that is only on "
                     "this PC is removed.")):
                cb = QCheckBox(text)
                self._mode_group.addButton(cb)
                body.addWidget(cb)
                note = QLabel(detail, objectName="Muted")
                note.setWordWrap(True)
                note.setContentsMargins(28, 0, 0, 4)
                body.addWidget(note)
                setattr(self, attr, cb)
            self._merge.setChecked(True)

        body.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        use_hover_cursor(cancel)
        row.addWidget(cancel)
        self._action = QPushButton(action_text, objectName="Accent")
        self._action.clicked.connect(self.accept)
        use_hover_cursor(self._action)
        row.addWidget(self._action)
        body.addLayout(row)
        self._action.setDefault(True)

        self.setMinimumWidth(620)
        frameless_dialog(self, title=title)
        if getattr(parent, "SMOOTH_BUTTONS", False):
            smooth_buttons(self)
        self._sync()

    def mode(self):
        """data_transfer.MERGE or REPLACE - import only."""
        if self._replace is not None and self._replace.isChecked():
            return data_transfer.REPLACE
        return data_transfer.MERGE

    def chosen(self):
        """The ticked categories' keys, in table order."""
        return [key for key, cb in self._checks.items()
                if cb.isEnabled() and cb.isChecked()]

    def _toggle_all(self, checked):
        for cb in self._checks.values():
            if cb.isEnabled():
                cb.blockSignals(True)
                cb.setChecked(checked)
                cb.blockSignals(False)
        self._sync()

    def _sync(self, *_):
        live = [cb for cb in self._checks.values() if cb.isEnabled()]
        self._select_all.blockSignals(True)
        self._select_all.setChecked(bool(live) and all(cb.isChecked() for cb in live))
        self._select_all.blockSignals(False)
        self._action.setEnabled(bool(self.chosen()))


class SettingsDialog(QDialog):
    SMOOTH_BUTTONS = True   # widgets._message_dialog asks

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(920, 640)
        self.setMinimumSize(760, 560)

        # Taken before a single page is built, so it is what the user
        # walked in with - see the Cancel button below. copy.deepcopy
        # rather than the dict itself: nested values (nav_order, the
        # launcher dirs) would otherwise be the very lists a setter
        # mutates in place.
        self._settings_snapshot = copy.deepcopy(
            storage.load(app_settings.SETTINGS_FILE, {}))
        self._startup_snapshot = self._read_startup_state()

        outer = QVBoxLayout(self)
        # 1px, not 0: the dialog is a frameless rounded panel now and
        # paints its own 1px border at the window edge - a flush child
        # (the sidebar) would sit on top of that line.
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, stretch=1)

        body.addWidget(self._build_category_sidebar())

        content_col = QVBoxLayout()
        content_col.setContentsMargins(28, 24, 28, 20)
        content_col.setSpacing(14)
        content_col.addWidget(QLabel("Settings", objectName="PanelTitle"))

        self._launcher_import_signals = _LauncherImportSignals()
        self._launcher_import_signals.done.connect(self._on_launcher_import_done)
        # The "Scanning..." toast each in-progress launcher import is
        # waiting to report into, keyed by launcher.
        self._scan_toasts = {}

        # The update found by the last check, kept so the same button can
        # go on to install it without checking again.
        self._pending_update = None
        self._update_signals = _UpdateSignals()
        self._update_signals.checked.connect(self._on_update_checked)
        self._update_signals.progress.connect(self._on_update_progress)
        self._update_signals.downloaded.connect(self._on_update_downloaded)

        self.stack = QStackedWidget()
        # Same order as CATEGORIES - the stack is indexed by the
        # sidebar's row, so the two lists are one list in two places.
        #
        # **Built on first visit, not all nine up front** (22 August 2026,
        # the owner: "the settings btn takes ~1 sec to show the settings
        # window, make it < 200 ms"). Measured against the real main
        # window over the owner's own data, click to the dialog's first
        # paint: 355-376ms, and nothing in it was one slow call. Every
        # cost was simply *proportional to how many widgets existed*, so
        # the same 300ms was being paid nine times over for eight pages
        # nobody was looking at:
        #
        #     scroll_area x9                     60ms
        #     stack.addWidget x9                 54ms
        #     content_wrap.setLayout             47ms   (reparents the lot)
        #     frameless_dialog                   50ms   (setWindowFlag)
        #     the nine _build_* methods          40ms
        #
        # The last line is the only one that looks like page building;
        # the rest is Qt walking the tree those pages made - an empty
        # frameless QDialog of this size builds in **0.2ms**, which is
        # what says the cost is the tree and not the dialog.
        #
        # After: **44-57ms** click to first paint, three consecutive
        # opens, same harness. A category's first visit then costs
        # 9-59ms (worst: API Keys, 41 widgets), measured in both
        # directions through the list so a per-tab cost could be told
        # from a first-switch one; a second visit costs nothing.
        self._page_builders = [
            self._build_general_page,
            self._build_preferences_page,
            self._build_notifications_page,
            self._build_anime_page,
            self._build_reading_page,
            self._build_games_page,
            self._build_api_keys_page,
            self._build_data_page,
            self._build_keybinds_page,
            self._build_uninstall_page,
        ]
        self._built_pages = set()
        for _ in self._page_builders:
            # #Bare, so an unbuilt slot paints nothing: the app
            # stylesheet's plain QWidget rule is an opaque BG fill, and
            # these stand where a transparent QScrollArea used to.
            holder = QWidget(objectName="Bare")
            slot = QVBoxLayout(holder)
            slot.setContentsMargins(0, 0, 0, 0)
            self.stack.addWidget(holder)
        content_col.addWidget(self.stack, stretch=1)
        # Builds row 0 on the way through _on_category_changed, so the
        # page that is about to be on screen is the one page that exists.
        self.category_list.setCurrentRow(0)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        # **Cancel and Save, not Close** (the owner's ask, 28 August
        # 2026). Every control on every page still writes the moment it
        # is touched - that is what makes a toggle land on the sidebar
        # behind the dialog while it is open, and unpicking it into a
        # staged model would touch all nine pages. So Cancel is an
        # *undo*: `_settings_snapshot` is the whole of settings.json as
        # it stood when the dialog opened, and Cancel writes it back and
        # redraws. Save is simply "keep what is there", which is why it
        # does nothing but close.
        #
        # What Cancel does **not** undo, deliberately, is an action
        # rather than a setting: a data restore, a launcher import, a
        # cleared category, an installed update. Those are their own
        # confirmed operations and pretending a dialog button could roll
        # them back would be the dangerous kind of wrong.
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = _round_save(QPushButton("Save", objectName="Accent"))
        save_btn.clicked.connect(self.accept)
        save_btn.setDefault(True)
        btn_row.addWidget(save_btn)
        for button in (cancel_btn, save_btn):
            use_hover_cursor(button)
        content_col.addLayout(btn_row)

        # Bare, or the app stylesheet's opaque QWidget fill paints this
        # wrapper's square corners over the frameless panel's rounded
        # right edge (measured: both right corners came back alpha 255).
        content_wrap = QWidget(objectName="Bare")
        content_wrap.setLayout(content_col)
        body.addWidget(content_wrap, stretch=1)

        # The sites list used to be filled here. It is filled by
        # _build_reading_page instead now - that page may not exist yet,
        # and a list nobody has built has nothing to fill.

        # **The redesign's Settings** - the owner, 1 October 2026: "change
        # the settings window design, it seems old and not good". One
        # sheet scoped to this dialog, written with selectors so it
        # cascades nowhere else: the display face for the title, quiet
        # rows in the category list, hairline fields, pill buttons with
        # Save white on black - the language of the rest of the app.
        self.setStyleSheet(
            f'QLabel#PanelTitle {{ font-family: "Bahnschrift", "Segoe UI";'
            f" font-size: 24pt; font-weight: 300; color: {theme.TEXT}; }}"
            f"QLabel#SectionTitle {{ font-size: 12pt; font-weight: 600;"
            f" color: {theme.TEXT}; padding-top: 14px; }}"
            f"QLabel#Muted {{ color: {theme.TEXT_DIM}; font-size: 9.5pt; }}"
            f"QWidget#Sidebar {{ background: {theme.SIDEBAR};"
            f" border-right: 1px solid {theme.rgba(theme.TEXT, 18)}; }}"
            f"QListWidget#SettingsNav::item {{ padding: 9px 12px; border-radius: 10px; }}"
            f"QListWidget#SettingsNav::item:hover {{ background: {theme.rgba(theme.TEXT, 12)}; }}"
            # border: none - the app-wide rule draws a left accent bar on
            # the selected row, which the rounding here bent into a hook.
            f"QListWidget#SettingsNav::item:selected {{ background: {theme.rgba(theme.TEXT, 22)};"
            f" color: {theme.TEXT}; border: none; }}"
            f"QLineEdit {{ background: {theme.rgba(theme.TEXT, 10)};"
            f" border: 1px solid {theme.rgba(theme.TEXT, 30)}; border-radius: 10px;"
            f" padding: 7px 12px; }}"
            f"QLineEdit:focus {{ border: 1px solid {theme.TEXT}; }}"
            f"QPushButton {{ border-radius: {theme.RADIUS_SM}px; padding: 7px 20px;"
            f" background: transparent; border: 1px solid {theme.rgba(theme.TEXT, 60)}; }}"
            f"QPushButton:hover {{ border: 1px solid {theme.TEXT}; }}"
            # The radius again on #Accent: the app-wide #Accent rule is the
            # more specific one and kept its square corners (photographed).
            f"QPushButton#Accent {{ background: {theme.ACCENT_HOVER}; color: {theme.ON_ACCENT};"
            f" border: none; border-radius: {theme.RADIUS_SM}px; font-weight: 700; }}"
            f"QPushButton#Accent:hover {{ background: {theme.rgba(theme.ACCENT_HOVER, 205)}; }}"
            f"QPushButton#Danger {{ color: {theme.DANGER}; border: 1px solid {theme.DANGER}; }}")
        # No title heading: the content column already opens with its
        # own "Settings" PanelTitle.
        frameless_dialog(self)
        # Cancel, Save and the first page; each later page does its own as
        # it is built (_ensure_page).
        smooth_buttons(self)
        self.exec()

    # ------------------------------------------------------------------
    @staticmethod
    def _read_startup_state():
        """Whether "Launch on Windows startup" is on, or None when that
        could not be read. None means Cancel leaves it alone rather than
        guessing - the setting lives in the Windows registry, not in
        settings.json, so a failed read is not a value."""
        try:
            return bool(startup.is_enabled())
        except Exception:
            return None

    def reject(self):
        """Cancel: put settings.json back the way it was, then close.

        The redraw afterwards is not cosmetic - section visibility, the
        sidebar order and Home's contents are all read from this file by
        the window behind the dialog, and they were re-applied live as
        the user toggled them."""
        try:
            storage.save(app_settings.SETTINGS_FILE, self._settings_snapshot)
            if self._startup_snapshot is not None:
                if self._read_startup_state() != self._startup_snapshot:
                    startup.set_enabled(self._startup_snapshot)
        except Exception:
            logs.exception("Could not undo the settings changes")
        try:
            self._apply_section_visibility()
        except Exception:
            logs.exception("Could not redraw after cancelling settings")
        super().reject()

    def _build_category_sidebar(self):
        sidebar = QWidget(objectName="Sidebar")
        sidebar.setFixedWidth(210)
        # The shared #Sidebar rule is square (in the main window its left
        # edge is the screen edge). Here the left edge is the dialog's
        # rounded corner, and the sidebar's square corners would paint
        # over the transparent rounding - so this copy rounds its left
        # corners. Merged property-by-property with the app rule, so the
        # colour and the right border stay.
        sidebar.setStyleSheet(
            f"QWidget#Sidebar {{"
            f" border-top-left-radius: {theme.RADIUS_LG}px;"
            f" border-bottom-left-radius: {theme.RADIUS_LG}px; }}")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 20, 14, 16)
        layout.setSpacing(4)

        self.category_list = _NoScrollList(objectName="SettingsNav")
        self.category_list.setFrameShape(QFrame.Shape.NoFrame)
        self.category_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.category_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.category_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # **No auto-scroll to the clicked row** - the owner's ask, 23
        # August 2026: "when I click in the sidebar of the settings on
        # Uninstall the list scrolls down!! do not make it do that!
        # (there is no need for scroll in the settings sidebar)".
        #
        # Hiding the scrollbars does not stop a QListWidget scrolling:
        # selecting a row calls scrollTo(EnsureVisible) on it, so if the
        # viewport is even a pixel short of the last row - which is
        # exactly the bottom row, Uninstall - clicking it slides the
        # whole list up to reveal it, and with no scrollbar there is no
        # way back down. The list is already sized to hold every row
        # (below), so there is nothing it should ever need to scroll to.
        self.category_list.setAutoScroll(False)
        self.category_list.setSpacing(2)
        for name in CATEGORIES:
            item = QListWidgetItem(f"  {name}")
            # **Coloured through the model, not through a child widget.**
            # The danger row used to be a QLabel dropped onto the item
            # with setItemWidget, because a stylesheet `color` on ::item
            # beats the model's ForegroundRole - true, and the cure was
            # worse: an item widget brings its own geometry, so that row
            # ignored the padding every other row gets and the selection
            # pill was drawn behind a label that did not line up with it.
            # The owner's screenshot, 26 August 2026: the highlight
            # clipped, and the word sitting at a different x from the
            # eight above it.
            #
            # #SettingsNav sets no `color` at all now (see theme.py), so
            # the model wins for every row and each one is the same
            # shape - one plain item, one padding, one pill.
            item.setForeground(QColor(theme.DANGER if name == DANGER_CATEGORY
                                      else theme.TEXT_MUTED))
            self.category_list.addItem(item)
        self.category_list.currentRowChanged.connect(self._on_category_changed)
        # Tall enough for every row, measured rather than left to Qt.
        # QListWidget's own sizeHint is bounded however many items it
        # holds - it asked for 192px while eight rows needed 453 - and
        # this list has its scrollbars switched off, so the rows past the
        # end were not merely out of view but unreachable. There is
        # nothing to scroll: the sidebar has the room, it just was not
        # being given to the list.
        rows = self.category_list.count()
        row_height = self.category_list.sizeHintForRow(0) if rows else 0
        spacing = self.category_list.spacing()
        # **Spacing wraps every item, not the gaps between them.** Qt
        # gives each row a margin of `spacing` on all four sides, so N
        # rows occupy N * (height + 2 * spacing) - the old arithmetic
        # counted spacing * (N + 1), which at nine rows is 16px short.
        # The list has its scrollbars off, so those 16px do not scroll:
        # they come off the bottom row, and the bottom row is Uninstall.
        # That is the owner's report of 26 August 2026 - its highlight
        # "not showing completely" while the eight above it were fine.
        frame = self.category_list.frameWidth() * 2
        self.category_list.setFixedHeight(
            rows * (row_height + spacing * 2) + frame + CATEGORY_LIST_PADDING)
        layout.addWidget(self.category_list)
        layout.addStretch()
        # The rows are pressable, so the pointer says so over them.
        use_hover_cursor(self.category_list.viewport())

        return sidebar

    def _on_category_changed(self, row):
        if row >= 0:
            self._ensure_page(row)
            self.stack.setCurrentIndex(row)

    def _ensure_page(self, row):
        """Build one category's page, the first time it is asked for.

        Before setCurrentIndex, deliberately: the page is added while its
        holder is still the hidden one, so Qt lays it out once rather
        than laying out and then showing. A row is recorded as built
        before the builder runs, so a builder that raises leaves an empty
        page rather than being retried on every click."""
        if row in self._built_pages:
            return
        self._built_pages.add(row)
        page = self._page_builders[row]()
        self.stack.widget(row).layout().addWidget(_plain_scroller(page))
        _pointing_hands(page)
        smooth_buttons(page)

    # ------------------------------------------------------------------
    def _build_general_page(self):
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        form.addWidget(QLabel("Version", objectName="SectionTitle"))
        version_row = QHBoxLayout()
        version_row.addWidget(QLabel(f"Atomic {updater.APP_VERSION}"))
        self.update_btn = QPushButton("Check for Updates")
        self.update_btn.clicked.connect(self._on_update_clicked)
        version_row.addWidget(self.update_btn)
        version_row.addStretch()
        form.addLayout(version_row)

        self.update_status = QLabel(
            "Downloads and replaces the app itself. Your entries are left "
            "alone.",
            objectName="Muted",
        )
        self.update_status.setWordWrap(True)
        form.addWidget(self.update_status)

        form.addSpacing(24)
        form.addWidget(QLabel("Startup", objectName="SectionTitle"))
        self.startup_check = QCheckBox("Launch on Windows startup")
        self.startup_check.setChecked(startup.is_enabled())
        self.startup_check.toggled.connect(self._toggle_startup)
        form.addWidget(self.startup_check)

        hint = QLabel("Starts Atomic automatically when you sign in to Windows.", objectName="Muted")
        hint.setWordWrap(True)
        form.addWidget(hint)

        self.fullscreen_startup_check = QCheckBox("Fullscreen mode when launch on startup")
        self.fullscreen_startup_check.setChecked(app_settings.get_fullscreen_on_startup())
        self.fullscreen_startup_check.toggled.connect(self._toggle_fullscreen_on_startup)
        form.addWidget(self.fullscreen_startup_check)

        fullscreen_hint = QLabel(
            "Only that sign-in launch. F11 leaves full screen either way.",
            objectName="Muted",
        )
        fullscreen_hint.setWordWrap(True)
        form.addWidget(fullscreen_hint)
        self._sync_fullscreen_startup_check()

        form.addStretch()
        return page

    def _build_preferences_page(self):
        """How the app is laid out for this person - which sections exist
        and whether Home mirrors that. Split out of General, which had
        become "everything that is not a website list"."""
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        form.addWidget(QLabel("Sections", objectName="SectionTitle"))
        sections_hint = QLabel(
            "Which sections show in the sidebar. Hidden ones keep their entries.",
            objectName="Muted",
        )
        sections_hint.setWordWrap(True)
        form.addWidget(sections_hint)

        hidden = set(app_settings.get_hidden_sections())
        self.section_checks = {}
        for name, page_name in nav_config.ordered_nav_items():
            # "&&", not the name as stored: QCheckBox reads a single "&"
            # as a mnemonic marker and swallows it, so "Movies & Series"
            # drew as "Movies  Series" with a hole where the ampersand
            # should be. Doubling it escapes it, and is undone on screen.
            cb = QCheckBox(name.replace("&", "&&"))
            cb.setChecked(page_name not in hidden)
            cb.toggled.connect(lambda checked, p=page_name: self._toggle_section_visibility(p, checked))
            form.addWidget(cb)
            self.section_checks[page_name] = cb

        form.addSpacing(12)
        self.hide_from_home_check = QCheckBox("Hide them from the Home page too")
        self.hide_from_home_check.setChecked(app_settings.get_hide_sections_from_home())
        self.hide_from_home_check.toggled.connect(self._toggle_hide_from_home)
        form.addWidget(self.hide_from_home_check)

        home_hint = QLabel(
            "Also keeps hidden sections off the Home page.",
            objectName="Muted",
        )
        home_hint.setWordWrap(True)
        form.addWidget(home_hint)

        form.addSpacing(8)
        self.hide_from_discover_check = QCheckBox("Hide them from Discover page too")
        self.hide_from_discover_check.setChecked(
            app_settings.get_hide_sections_from_discover())
        self.hide_from_discover_check.toggled.connect(self._toggle_hide_from_discover)
        form.addWidget(self.hide_from_discover_check)

        discover_hint = QLabel(
            "Also keeps hidden sections' titles off the Discover page.",
            objectName="Muted",
        )
        discover_hint.setWordWrap(True)
        form.addWidget(discover_hint)

        # The owner, 10 December 2026: "add on the settings an option on
        # Preferences to move the upper buttons (Saved, schedule, history)
        # to the sidebar on the bottom!" - main.apply_sections_placement.
        # Each on its own - his next word the same evening: "separate the
        # saved history and schedule to be shown individually on the sidebar
        # or not!" (app_settings.get_sidebar_sections).
        # The dock or the sidebar - the owner, 10 December 2026: "change the
        # whole sidebar to make it at the bottom like the task bar"
        # (helpers/bottom_dock). On by default; this is the way back.
        form.addSpacing(12)
        self.dock_check = QCheckBox("Show the pages in a bar at the bottom")
        self.dock_check.setChecked(app_settings.get_dock_nav())
        self.dock_check.toggled.connect(self._toggle_dock_nav)
        form.addWidget(self.dock_check)
        dock_hint = QLabel("Like the taskbar, instead of the sidebar on the left.",
                           objectName="Muted")
        dock_hint.setWordWrap(True)
        form.addWidget(dock_hint)

        form.addSpacing(12)
        in_sidebar = set(app_settings.get_sidebar_sections())
        self.sections_sidebar_checks = {}
        for key, label in (("saved", "Saved"), ("schedule", "Schedule"),
                           ("history", "History")):
            check = QCheckBox(f"Show {label} with the pages")
            check.setChecked(key in in_sidebar)
            check.toggled.connect(
                lambda on, k=key: self._toggle_section_in_sidebar(k, on))
            form.addWidget(check)
            self.sections_sidebar_checks[key] = check
        sections_where = QLabel(
            "Each one ticked moves from beside the search field to the page "
            "bar, beside Downloads.", objectName="Muted")
        sections_where.setWordWrap(True)
        form.addWidget(sections_where)

        form.addSpacing(24)
        add_spoiler_controls(form, self)

        form.addStretch()
        return page

    def _build_notifications_page(self):
        """The bell left of the search field (helpers/notifications) - the
        owner's ask, 7 November 2026: the new episodes and chapters on or
        off, and new versions on or off. The bell itself shows while either
        is on and goes when both are off (his follow-up the same evening,
        which replaced a third "show the button" switch). Each switch takes
        effect at once, on the window behind."""
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        form.addWidget(QLabel("Notifications", objectName="SectionTitle"))
        self.notify_check = QCheckBox("Show new episodes and chapters")
        self.notify_check.setChecked(app_settings.get_notifications_enabled())
        self.notify_check.toggled.connect(
            lambda on: self._set_notification_option(app_settings.set_notifications_enabled, on))
        form.addWidget(self.notify_check)
        hint = QLabel("New releases of the shows and readings you saved.",
                      objectName="Muted")
        hint.setWordWrap(True)
        form.addWidget(hint)

        form.addSpacing(8)
        self.update_notify_check = QCheckBox("Show new update notifications")
        self.update_notify_check.setChecked(app_settings.get_update_notifications())
        self.update_notify_check.toggled.connect(
            lambda on: self._set_notification_option(app_settings.set_update_notifications, on))
        form.addWidget(self.update_notify_check)
        hint = QLabel("A new version of Atomic, listed under the bell. With both "
                      "off, the bell leaves the bar.", objectName="Muted")
        hint.setWordWrap(True)
        form.addWidget(hint)

        form.addStretch()
        return page

    def _set_notification_option(self, setter, on):
        setter(bool(on))
        window = self.parent()
        apply = getattr(window, "apply_notification_settings", None)
        if apply is not None:
            try:
                apply()
            except Exception:
                logs.exception("Could not apply the notification settings")

    def _build_keybinds_page(self):
        """The keyboard map. Read-only - these are fixed, and saying so
        is cheaper than a rebinding UI nobody asked for."""
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        form.addWidget(QLabel("Keybinds", objectName="SectionTitle"))
        keys_hint = QLabel("What the keyboard does. These are fixed.",
                           objectName="Muted")
        keys_hint.setWordWrap(True)
        form.addWidget(keys_hint)
        # Grouped by where the keys apply - see global_search.SHORTCUTS.
        # A flat list said "these are the shortcuts" while describing only
        # the window's, which is how Ctrl+F came to be documented as
        # something it had stopped doing.
        for heading, rows in global_search.SHORTCUTS:
            form.addSpacing(14)
            form.addWidget(QLabel(heading, objectName="SectionTitle"))
            for keys, what in rows:
                row = QHBoxLayout()
                row.setSpacing(8)
                # Fixed width so the descriptions line up in a column
                # instead of stepping in and out with the length of each
                # combination.
                caps = _key_caps(keys)
                caps.setFixedWidth(KEYBIND_COLUMN_WIDTH)
                row.addWidget(caps)
                row.addWidget(QLabel(what, objectName="Muted"), stretch=1)
                form.addLayout(row)

        form.addStretch()
        return page

    # ---- Updates ------------------------------------------------------
    def _on_update_clicked(self):
        """One button for the whole flow: check, then - once something has
        been found - download and install it."""
        if self._pending_update is not None:
            self._start_update_download()
            return
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Checking...")
        self.update_status.setText("Asking GitHub for the latest release...")
        threading.Thread(target=self._check_update_worker, daemon=True).start()

    def _check_update_worker(self):
        try:
            found = updater.check_for_update()
            error = ""
        except updater.UpdateError as exc:
            found, error = None, str(exc)
        except Exception as exc:                      # never kill the thread
            found, error = None, f"Couldn't check for updates: {exc}"
        self._update_signals.checked.emit(found, error)

    def _on_update_checked(self, found, error):
        self.update_btn.setEnabled(True)
        if error:
            self.update_btn.setText("Check for Updates")
            self.update_status.setText(error)
            return
        if not found:
            self.update_btn.setText("Check for Updates")
            self.update_status.setText(
                f"Atomic {updater.APP_VERSION} is the latest version.")
            return

        self._pending_update = found
        size_mb = (found.get("size") or 0) / (1024 * 1024)
        self.update_btn.setText(f"Install {found['tag']}")
        self.update_status.setText(
            f"Version {found['version']} is available ({size_mb:.0f} MB). "
            "Installing closes Atomic and reopens it on the new version; "
            "your saved entries are untouched.")

    def _start_update_download(self):
        if not updater.is_frozen():
            self.update_status.setText(
                "This is running from source, so there is no executable to "
                "replace - use git to update instead.")
            return
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Downloading...")
        threading.Thread(target=self._download_update_worker, daemon=True).start()

    def _download_update_worker(self):
        try:
            path = updater.download_update(
                self._pending_update,
                progress=lambda done, total: self._update_signals.progress.emit(done, total))
            error = ""
        except updater.UpdateError as exc:
            path, error = None, str(exc)
        except Exception as exc:
            path, error = None, f"Couldn't download the update: {exc}"
        self._update_signals.downloaded.emit(path, error)

    def _on_update_progress(self, received, total):
        if total:
            self.update_status.setText(
                f"Downloading... {received / (1024 * 1024):.0f} of "
                f"{total / (1024 * 1024):.0f} MB")
        else:
            self.update_status.setText(
                f"Downloading... {received / (1024 * 1024):.0f} MB")

    def _on_update_downloaded(self, path, error):
        if error or path is None:
            self.update_btn.setEnabled(True)
            self.update_btn.setText(f"Install {self._pending_update['tag']}")
            self.update_status.setText(error or "The download failed.")
            return

        self.update_status.setText("Verified. Restarting into the new version...")
        # Recorded before the swap is handed off, because this build is
        # the only one that knows what version it is - the replacement
        # starts with no memory of what it replaced, and reads this to
        # show what changed (helpers.whats_new). Written even though the
        # swap might still fail: a leftover marker only costs one
        # summary that lists nothing and is discarded unread, whereas
        # writing it after apply_update risks the process being gone.
        try:
            app_settings.set_updated_from(updater.APP_VERSION)
        except Exception:
            pass
        try:
            updater.apply_update(path)
        except updater.UpdateError as exc:
            self.update_btn.setEnabled(True)
            self.update_btn.setText(f"Install {self._pending_update['tag']}")
            self.update_status.setText(str(exc))
            return
        # The swap only happens once this process lets go of the exe, so
        # closing is part of installing rather than something after it.
        QApplication.quit()

    def _toggle_section_visibility(self, page_name, visible):
        hidden = set(app_settings.get_hidden_sections())
        if visible:
            hidden.discard(page_name)
        else:
            hidden.add(page_name)
        app_settings.set_hidden_sections(hidden)
        self._apply_section_visibility()

    def _toggle_hide_from_home(self, enabled):
        app_settings.set_hide_sections_from_home(enabled)
        self._apply_section_visibility()

    def _toggle_dock_nav(self, enabled):
        app_settings.set_dock_nav(enabled)
        apply = getattr(self.parent(), "apply_nav_layout", None)
        if apply is not None:
            apply()

    def _toggle_section_in_sidebar(self, key, enabled):
        app_settings.set_sidebar_section(key, enabled)
        main_window = self.parent()
        apply = getattr(main_window, "apply_sections_placement", None)
        if apply is not None:
            apply()

    def _toggle_hide_from_discover(self, enabled):
        app_settings.set_hide_sections_from_discover(enabled)
        self._apply_section_visibility()

    def _apply_section_visibility(self):
        """Rebuild the sidebar and the page behind this dialog, so a
        toggle lands immediately rather than on the next restart. The
        page is redrawn as well as the sidebar because the toggle can
        now change what Home shows, and Home is very often what's
        sitting behind Settings when this gets changed."""
        main_window = self.parent()
        if main_window is None:
            return
        if hasattr(main_window, "_refresh_nav_list"):
            main_window._refresh_nav_list()
        if hasattr(main_window, "refresh_current_page"):
            main_window.refresh_current_page()

    # ------------------------------------------------------------------
    # The "Watching" category (see CATEGORIES) - the method keeps its
    # older name because the page it builds is unchanged; what it holds
    # always served films and series as well as anime.
    def _build_anime_page(self):
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        # No Video Websites list here any more - no Stremio/Netflix/
        # Crunchyroll to choose between, and nothing to add to the choice.
        # Video plays inside Atomic now, so where an entry "opens" stopped
        # being a setting. The saved sites file and every entry's site_id
        # are untouched: anime_sites.streaming_provider still reads them
        # to tell the player that a Netflix or Crunchyroll entry is DRM
        # and cannot be played. This is a removal from the interface, not
        # from the data.

        form.addWidget(QLabel("Playback", objectName="SectionTitle"))
        resolution_row = QHBoxLayout()
        resolution_row.addWidget(QLabel("Default resolution"))
        self.resolution_combo = smooth_combo(QComboBox())
        for value in app_settings.RESOLUTION_CHOICES:
            self.resolution_combo.addItem(RESOLUTION_LABELS.get(value, value), value)
        current = app_settings.get_preferred_resolution()
        index = self.resolution_combo.findData(current)
        if index >= 0:
            self.resolution_combo.setCurrentIndex(index)
        # currentIndexChanged, not activated: the two behave the same for
        # a click, and this one also fires for a keyboard change, which
        # `activated` misses.
        self.resolution_combo.currentIndexChanged.connect(self._save_resolution)
        resolution_row.addWidget(self.resolution_combo)
        resolution_row.addStretch()
        form.addLayout(resolution_row)

        resolution_hint = QLabel(
            "Which quality the player starts on when a title offers several. "
            "It falls back to the nearest available one.",
            objectName="Muted",
        )
        resolution_hint.setWordWrap(True)
        # The detail that does not fit two lines - and the reason the
        # default is not "best".
        resolution_hint.setToolTip(
            "4K is picked from a much smaller swarm and moves far larger "
            "pieces: one measured here advertised 313 seeders and served "
            "nothing at all inside a minute, while 1080p started instantly.")
        form.addWidget(resolution_hint)

        form.addSpacing(10)
        self.auto_pick_check = QCheckBox("Auto choose source to play")
        self.auto_pick_check.setChecked(app_settings.get_auto_pick_source())
        self.auto_pick_check.toggled.connect(app_settings.set_auto_pick_source)
        form.addWidget(self.auto_pick_check)
        auto_pick_hint = QLabel(
            "Pressing an episode starts the best source at your preferred "
            "resolution right away. Turn off to pick from the source list "
            "each time - the source and resolution can still be changed "
            "inside the player either way.",
            objectName="Muted",
        )
        auto_pick_hint.setWordWrap(True)
        form.addWidget(auto_pick_hint)

        form.addSpacing(20)
        form.addWidget(QLabel("Picture", objectName="SectionTitle"))
        motion_row = QHBoxLayout()
        motion_row.addWidget(QLabel("Smooth motion"))
        self.smooth_motion_combo = smooth_combo(QComboBox())
        self.smooth_motion_combo.addItem("On", True)
        self.smooth_motion_combo.addItem("Off", False)
        self.smooth_motion_combo.setCurrentIndex(
            0 if app_settings.get_smooth_motion() else 1)
        self.smooth_motion_combo.currentIndexChanged.connect(
            self._save_smooth_motion)
        motion_row.addWidget(self.smooth_motion_combo)
        motion_row.addStretch()
        form.addLayout(motion_row)
        motion_hint = QLabel(
            "On makes camera moves and credits glide at your screen's refresh "
            "rate instead of stepping 24 times a second, and leaves people as "
            "they were filmed. Off is the video exactly as it was made.",
            objectName="Muted",
        )
        motion_hint.setWordWrap(True)
        form.addWidget(motion_hint)

        # The "Episode List" block that used to sit here - "Blur episode
        # images" and "Show episode and chapter numbers only" - moved to
        # the Preferences page on 28 August 2026, at the owner's ask.
        # Both are spoiler controls and both already applied to chapter
        # rows as well as episode ones, so filing them under Watching
        # was describing half of what they do. They are one block,
        # built by `_spoiler_controls`, so the wizard shows the same
        # pair rather than a second copy that can drift.

        form.addSpacing(24)
        # The Stremio Account sign-in that lived here (email/password,
        # Sign In/Disconnect) is removed entirely at the owner's ask -
        # see the module-level note on the Stremio sign-in. The progress
        # note below survives it: it describes the in-app player, which
        # is the only thing recording progress now.
        progress_note = QLabel(
            "Playing an episode here records it on the entry by itself. "
            "Progress only ever moves forward - rewatching an old episode "
            "leaves the number where it is.",
            objectName="Muted",
        )
        progress_note.setWordWrap(True)
        form.addWidget(progress_note)

        form.addStretch()
        return page

    # ------------------------------------------------------------------
    def _build_reading_page(self):
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        # **No Reading Websites list.** The owner, 8 October 2026: "remove
        # the websites section entirely from the settings I do not want the
        # user to edit or add or remove any sites!" - the list, Add, Edit,
        # Check, Check All, Remove, the verdict legend and the Add/Edit
        # form went with it. The sites themselves are untouched: they are
        # manga_sites' saved list, which every search and reader reads.
        form.addWidget(QLabel("Reading Music URL", objectName="SectionTitle"))
        self.manga_music_edit = QLineEdit(app_settings.get_manga_music_url())
        self.manga_music_edit.setPlaceholderText("https://example.com/lofi-playlist")
        self.manga_music_edit.editingFinished.connect(self._save_manga_music_url)
        form.addWidget(self.manga_music_edit)

        manga_music_hint = QLabel(
            "Opens alongside a reading entry, for music while you read. "
            "Leave blank to skip.",
            objectName="Muted",
        )
        manga_music_hint.setWordWrap(True)
        form.addWidget(manga_music_hint)

        form.addSpacing(10)
        close_row = QHBoxLayout()
        close_row.addWidget(QLabel("Music auto close countdown duration"))
        self.music_close_combo = smooth_combo(QComboBox())
        # Thirteen rows scroll, and the bar takes its width out of them: at
        # the list's own width every one read "10 ...nds".
        self.music_close_combo.setMinimumWidth(150)
        for seconds in app_settings.MUSIC_CLOSE_CHOICES:
            self.music_close_combo.addItem(f"{seconds} seconds", seconds)
        self.music_close_combo.setCurrentIndex(
            self.music_close_combo.findData(app_settings.get_music_close_seconds()))
        self.music_close_combo.currentIndexChanged.connect(self._save_music_close)
        close_row.addWidget(self.music_close_combo)
        close_row.addStretch(1)
        form.addLayout(close_row)
        close_hint = QLabel(
            "When you leave a chapter you are asked whether to keep the music "
            "on. With no answer it closes after this long. 0 seconds closes "
            "it directly, without asking.",
            objectName="Muted",
        )
        close_hint.setWordWrap(True)
        form.addWidget(close_hint)

        form.addStretch()
        return page

    # ------------------------------------------------------------------
    def _build_games_page(self):
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        form.addWidget(QLabel("Game Launcher Directories", objectName="SectionTitle"))
        hint = QLabel(
            "Point at each launcher's folder - Steam's is the one with steamapps.",
            objectName="Muted",
        )
        hint.setWordWrap(True)
        # The detail that no longer fits the two-line hint: it imports
        # on the spot, and re-checking later is safe.
        hint.setToolTip("Every game found there is added to the Games page as soon as you "
                        "set this. Games already listed are matched by path and never "
                        "added twice, so it is safe to set again after installing more.")
        form.addWidget(hint)

        self.launcher_dir_edits = {}
        saved_dirs = app_settings.get_launcher_dirs()
        for key, label, _subpath in launchers.LAUNCHERS:
            form.addSpacing(12)
            form.addWidget(QLabel(label))
            row = QHBoxLayout()
            edit = QLineEdit(saved_dirs.get(key, ""))
            edit.setPlaceholderText(f"e.g. G:\\{label}")
            edit.editingFinished.connect(lambda k=key, e=edit: self._save_and_import_launcher_dir(k, e.text().strip()))
            row.addWidget(edit, stretch=1)
            browse_btn = QPushButton("Browse...")
            browse_btn.clicked.connect(lambda checked=False, k=key, e=edit: self._browse_launcher_dir(k, e))
            row.addWidget(browse_btn)
            form.addLayout(row)
            self.launcher_dir_edits[key] = edit

        form.addStretch()
        return page

    def _browse_launcher_dir(self, key, edit):
        path = QFileDialog.getExistingDirectory(self, "Select install directory")
        if path:
            edit.setText(path)
            self._save_and_import_launcher_dir(key, path)

    def _save_and_import_launcher_dir(self, key, path):
        app_settings.set_launcher_dir(key, path)
        if not path:
            return
        self._scan_toasts[key] = show_toast(self, "Scanning...", duration_ms=None)
        threading.Thread(target=self._import_launcher_worker, args=(key, path), daemon=True).start()

    def _import_launcher_worker(self, key, path):
        label, subpath = next(((l, s) for k, l, s in launchers.LAUNCHERS if k == key), (None, None))
        try:
            found = [{**g, "launcher": key} for g in launchers.scan_launcher(path, subpath, label, key)]
            added = launchers.import_scanned_games(found)
        except Exception:
            added = 0
        self._launcher_import_signals.done.emit(key, added)

    def _on_launcher_import_done(self, key, added):
        main_window = self.parent()
        if main_window is not None and hasattr(main_window, "refresh_current_page"):
            main_window.refresh_current_page()
        label = next((l for k, l, _s in launchers.LAUNCHERS if k == key), key)
        # Same wording as the Games page's own Import button, prefixed
        # with which launcher this was - several can be scanning at once
        # here, one per directory the user fills in.
        finish_toast(self._scan_toasts.pop(key, None), self,
                     f"{label}: {launchers.import_result_message(added)}")

    # ------------------------------------------------------------------
    def _build_api_keys_page(self):
        """One field per key in app_settings.API_KEYS.

        Its own category rather than a section tacked onto Watching:
        these keys serve three different features (artwork, subtitle
        sources, translation) and there was previously **nowhere at all**
        to put them - the table existed, every reader of it existed, and
        the only way to set one was to hand-edit settings.json.

        Drawn from the table, not written out by hand, so adding a source
        is a row in app_settings and nothing here."""
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        intro = QLabel(
            "Keys are stored on this machine only, in settings.json, and are "
            "never sent anywhere except to the service they belong to. "
            "Anything without a key stays off and says so rather than "
            "failing quietly.",
            objectName="Muted",
        )
        intro.setWordWrap(True)
        form.addWidget(intro)

        self.api_key_edits = {}
        self.api_key_states = {}
        for heading, names in app_settings.API_KEY_GROUPS:
            form.addSpacing(18)
            form.addWidget(QLabel(heading, objectName="SectionTitle"))
            for name in names:
                label, unlocks = app_settings.API_KEYS.get(name, (name, ""))
                row = QHBoxLayout()
                caption = QLabel(label)
                caption.setFixedWidth(API_KEY_LABEL_WIDTH)
                row.addWidget(caption)

                edit = QLineEdit(app_settings.get_api_key(name))
                # Password echo by default: this dialog gets opened with
                # somebody watching often enough, and a key on screen is
                # a key on screen. The Show tick below reveals all of
                # them at once for the one job that needs it - checking
                # a paste went in whole.
                edit.setEchoMode(QLineEdit.EchoMode.Password)
                edit.setPlaceholderText(f"Paste your {label} key")
                edit.editingFinished.connect(
                    lambda n=name: self._save_api_key(n))
                row.addWidget(edit, stretch=1)

                state = QLabel("", objectName="Muted")
                state.setFixedWidth(API_KEY_STATE_WIDTH)
                row.addWidget(state)
                form.addLayout(row)

                hint_text = (f"{unlocks} · "
                             f"{app_settings.API_KEY_HELP.get(name, '')}")
                # The same "Get a key" link the first-run wizard carries,
                # from the same URL table, so the two never drift apart.
                url = app_settings.API_KEY_URLS.get(name, "")
                if url:
                    hint_text = (f'<a href="{url}" style="color: '
                                 f'{theme.ACCENT};">Get a key ↗</a>'
                                 f" · {hint_text}")
                hint = QLabel(hint_text, objectName="Muted")
                hint.setWordWrap(True)
                if url:
                    hint.setOpenExternalLinks(True)
                    hint.setTextInteractionFlags(
                        Qt.TextInteractionFlag.TextBrowserInteraction)
                hint.setContentsMargins(API_KEY_LABEL_WIDTH + 8, 0, 0, 4)
                form.addWidget(hint)

                self.api_key_edits[name] = edit
                self.api_key_states[name] = state

        form.addSpacing(18)
        show_keys = QCheckBox("Show keys")
        show_keys.toggled.connect(self._toggle_api_key_echo)
        form.addWidget(show_keys)

        # No debrid line here any more - the row is gone from
        # app_settings.API_KEYS at the owner's ask and every build uses the
        # bundled token, so describing a field that no longer exists would
        # be the only place in the app still advertising the choice.
        note = QLabel(
            "TMDB already has a key built into this build - only paste one "
            "here if logos stop loading. Subtitles need at least one source "
            "key; AI translation is what covers a title nobody has published "
            "Arabic for, and one AI key is enough.",
            objectName="Muted",
        )
        note.setWordWrap(True)
        form.addWidget(note)

        self._refresh_api_key_states()
        form.addStretch()
        return page

    def _toggle_api_key_echo(self, shown):
        mode = (QLineEdit.EchoMode.Normal if shown
                else QLineEdit.EchoMode.Password)
        for edit in self.api_key_edits.values():
            edit.setEchoMode(mode)

    def _save_api_key(self, name):
        edit = self.api_key_edits.get(name)
        if edit is None:
            return
        app_settings.set_api_key(name, edit.text().strip())
        self._refresh_api_key_states()

    def _refresh_api_key_states(self):
        for name, state in self.api_key_states.items():
            configured = bool(app_settings.get_api_key(name))
            state.setText("Set" if configured else "Not set")
            state.setStyleSheet(
                f"color: {theme.SUCCESS if configured else theme.TEXT_DIM};"
                f" background: transparent;")

    # ------------------------------------------------------------------
    def _build_data_page(self):
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        # First on the page, ahead of the two destructive sections: taking
        # a copy is the thing to do *before* clearing something, and
        # restoring is what you look for after clearing the wrong one.
        form.addWidget(QLabel("Export & Import", objectName="SectionTitle"))
        backup_hint = QLabel(
            "Saves what you choose - your anime, readings, websites and so "
            "on - to one zip file, to keep or to move to another PC.",
            objectName="Muted",
        )
        backup_hint.setWordWrap(True)
        form.addWidget(backup_hint)

        backup_btn_row = QHBoxLayout()
        backup_btn = QPushButton("Export Data...")
        backup_btn.clicked.connect(self._backup_data)
        backup_btn_row.addWidget(backup_btn)
        restore_btn = QPushButton("Import Data...")
        restore_btn.setToolTip(
            "Shows what the file holds and lets you choose what to bring in. "
            "You are asked to confirm first, and a file that won't read is "
            "refused before anything is changed.")
        restore_btn.clicked.connect(self._restore_data)
        backup_btn_row.addWidget(restore_btn)
        backup_btn_row.addStretch()
        form.addLayout(backup_btn_row)

        restore_hint = QLabel(
            "Importing lets you merge the file into what is saved here, or "
            "replace only the kinds you tick - never anything else.",
            objectName="Muted",
        )
        restore_hint.setWordWrap(True)
        form.addWidget(restore_hint)

        form.addSpacing(28)
        form.addWidget(QLabel("Clear Data", objectName="SectionTitle"))
        clear_hint = QLabel(
            "Wipes the ticked categories' entries. This cannot be undone.",
            objectName="Muted",
        )
        clear_hint.setWordWrap(True)
        form.addWidget(clear_hint)

        self.clear_select_all = QCheckBox("Select All")
        self.clear_select_all.toggled.connect(self._toggle_all_clear_checks)
        form.addWidget(self.clear_select_all)
        form.addSpacing(4)

        self.clear_checks = []
        for name, _file, _predicate in CLEAR_CATEGORIES:
            # `&&`, not `&`: Qt reads a single ampersand in a button or
            # checkbox label as a mnemonic accelerator and swallows it,
            # so "Watch & Read History" was drawn as "Watch  Read
            # History" with a hole where the ampersand should be - the
            # owner's screenshot. The table keeps the real string,
            # because it is also printed in the "... cleared." toast,
            # where an escaped one would show through.
            cb = QCheckBox(name.replace("&", "&&"))
            cb.toggled.connect(self._sync_clear_select_all)
            form.addWidget(cb)
            self.clear_checks.append(cb)

        clear_btn = QPushButton("Clear Selected", objectName="Danger")
        clear_btn.clicked.connect(self._clear_checked_categories)
        form.addWidget(clear_btn)

        form.addStretch()
        return page

    def _backup_data(self):
        """Export: the categories ticked on the options page, to a zip the
        user picks (data_transfer.write_export), written off the UI thread.

        Threaded because of what it measured on his data, 7 December
        2026: the default ticks write 15 files, 86KB, in 125ms, but with
        "Caches & Everything Else" it is the whole data folder - 1,530
        files, 73MB of JSON into a 12MB zip - in 2.9s and 3.2s over two
        runs, which on this thread is a frozen window (rule 7). The old
        Back Up Data zipped all of it, every time, here."""
        try:
            local = data_transfer.describe_local()
        except Exception:
            logs.exception("Could not read the data folder for an export")
            local = {}
        dialog = _TransferDialog(self, "Export Data", "Export...", local=local)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        keys = dialog.chosen()

        suggested = str(Path.home() / f"Atomic Export {datetime.now():%Y-%m-%d}.zip")
        path, _selected_filter = QFileDialog.getSaveFileName(
            self, "Export Data", suggested, "Zip archive (*.zip)")
        if not path:
            return

        anchor = self.parent() or self
        toast = show_toast(anchor, "Exporting...", duration_ms=None)
        _ExportJob(anchor, toast, path, keys).start()

    def _restore_data(self):
        """Import: read the whole file first (data_transfer.read_export),
        let the user choose among the categories it carries, confirm,
        then write - all of it or none of it.

        A slice of a shared file replaces only its own kind
        (data_transfer.plan_import), so importing an anime-only file
        leaves this machine's series and films where they are. Each file
        goes through storage.save, so each one leaves the .bak the rest
        of the app relies on."""
        path, _selected_filter = QFileDialog.getOpenFileName(
            self, "Import Data", str(Path.home()), "Zip archive (*.zip)")
        if not path:
            return

        try:
            export = data_transfer.read_export(Path(path))
        except data_transfer.TransferError as exc:
            inform(self, "Import Data", str(exc))
            return
        if not export.keys:
            inform(self, "Import Data",
                   "There is nothing in this file Atomic can import. "
                   "Nothing was changed.")
            return

        dialog = _TransferDialog(self, "Import Data", "Import...", export=export)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        keys = dialog.chosen()
        mode = dialog.mode()
        labels = [data_transfer.BY_KEY[k].label for k in keys]

        if mode == data_transfer.MERGE:
            # Not a danger question: a merge only adds. It still asks,
            # because it says how much is about to arrive.
            added = data_transfer.added_counts(export, keys)
            lines = "\n".join(
                f"{label}: {added[k]} new" if added[k] is not None else label
                for k, label in zip(keys, labels))
            if not confirm(
                    self, "Import Data",
                    f"Add what this PC doesn't have from the file?\n\n"
                    f"{lines}\n\nNothing saved here is changed or removed.",
                    yes_text="Merge", no_text="Cancel"):
                return
        # Defaulting to No, like Uninstall and unlike Clear Data: a
        # replace overwrites saved data, and the accidental Return
        # keypress must not be the one that does it.
        elif not confirm(
                self, "Import Data",
                f"Replace what is saved now with this file's?\n\n"
                f"{', '.join(labels)}\n\n"
                f"Only these are replaced - everything else stays as it is. "
                f"This cannot be undone.",
                yes_text="Replace", no_text="Cancel",
                danger=True, default_no=True):
            return

        planned = data_transfer.plan_import(export, keys, mode)
        for name, data in sorted(planned.items()):
            storage.save(name, data)
        logs.info(f"import ({mode}): {', '.join(keys)} -> {len(planned)} files")
        # Every page showing a list redraws (CLAUDE.md rule 13).
        changes.bump()

        main_window = self.parent()
        # Sidebar and page first - an imported settings.json can change
        # which sections exist, and an imported series.json changes what
        # the page behind this dialog is showing.
        self._apply_section_visibility()
        # Anchored to the main window, not to this dialog: the dialog is
        # closing on the next line and its toast would go with it.
        verb = "Merged" if mode == data_transfer.MERGE else "Replaced"
        show_toast(main_window or self, f"{verb} {len(keys)} "
                   f"{'Category' if len(keys) == 1 else 'Categories'}")
        # Closing is part of importing. Every control in this dialog was
        # built from the settings.json that may just have been replaced,
        # so leaving it open means the next toggle writes a pre-import
        # value straight back. The dialog is rebuilt on every open anyway.
        self.accept()

    def _build_uninstall_page(self):
        """On its own, at the bottom, in red. It was a section under Clear
        Data - one scroll below the buttons that wipe a single category,
        which is too close for the one control that removes everything
        including the app."""
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(4, 4, 12, 4)
        form.setSpacing(6)

        form.addWidget(QLabel("Uninstall", objectName="SectionTitle"))
        uninstall_hint = QLabel(
            "Deletes every entry, site list and setting, then removes the "
            "app. This cannot be undone.",
            objectName="Muted",
        )
        uninstall_hint.setWordWrap(True)
        form.addWidget(uninstall_hint)
        uninstall_btn = QPushButton("Uninstall", objectName="Danger")
        uninstall_btn.clicked.connect(self._uninstall)
        form.addWidget(uninstall_btn)

        form.addStretch()
        return page

    def _toggle_all_clear_checks(self, checked):
        for cb in self.clear_checks:
            cb.blockSignals(True)
            cb.setChecked(checked)
            cb.blockSignals(False)

    def _sync_clear_select_all(self, _checked):
        # Keep "Select All" reflecting reality when the user (un)checks
        # categories by hand, instead of it silently going stale.
        all_checked = all(cb.isChecked() for cb in self.clear_checks)
        self.clear_select_all.blockSignals(True)
        self.clear_select_all.setChecked(all_checked)
        self.clear_select_all.blockSignals(False)

    def _clear_checked_categories(self):
        checked = [CLEAR_CATEGORIES[i] for i, cb in enumerate(self.clear_checks) if cb.isChecked()]
        if not checked:
            inform(self, "Clear Data", "Check at least one category first.")
            return
        names = ", ".join(name for name, _file, _predicate in checked)
        if not confirm(self, "Clear Data",
                       f"Clear all {names} entries? This cannot be undone."):
            return

        # The three watch kinds share series.json - load/save it once for
        # all of them instead of the second clear stomping the first's
        # result.
        by_file = {}
        for name, data_file, predicate in checked:
            by_file.setdefault(data_file, []).append(predicate)

        for data_file, predicates in by_file.items():
            if any(p is None for p in predicates):
                storage.save(data_file, [])
                continue
            entries = storage.load(data_file, [])
            storage.save(data_file, [e for e in entries if not any(p(e) for p in predicates)])

        for cb in self.clear_checks:
            cb.setChecked(False)

        main_window = self.parent()
        if main_window is not None and hasattr(main_window, "refresh_current_page"):
            main_window.refresh_current_page()
        inform(self, "Clear Data", f"{names} cleared.")

    def _uninstall(self):
        if not confirm(
                self, "Uninstall Atomic",
                "This permanently deletes every saved Atomic file on this PC "
                "(all Anime/Series/Movies/Reading/Games/Apps/Websites entries, "
                "your watch and read history, the download queue, site "
                "lists, and settings) and removes the app itself. This cannot "
                "be undone.\n\nThe app will close immediately. Continue?",
                danger=True, default_no=True):
            return
        uninstall.run()
        QApplication.instance().quit()

    def _toggle_startup(self, checked):
        try:
            startup.set_enabled(checked)
        except OSError as exc:
            self.startup_check.blockSignals(True)
            self.startup_check.setChecked(not checked)
            self.startup_check.blockSignals(False)
            inform(self, "Settings", f"Couldn't update startup setting:\n{exc}")
        # Whichever way that went, the fullscreen option follows the
        # checkbox's *actual* state - including the rolled-back one above.
        self._sync_fullscreen_startup_check()

    def _sync_fullscreen_startup_check(self):
        """"Fullscreen mode when launch on startup" only means anything
        while there *is* a startup launch, so it greys out with the
        toggle above it rather than sitting there ticked and inert.

        Its saved value is left alone when it greys out: turning startup
        off and back on shouldn't quietly lose the choice, and nothing
        reads the setting unless the app was started by Windows anyway
        (see main.main)."""
        enabled = self.startup_check.isChecked()
        self.fullscreen_startup_check.setEnabled(enabled)
        self.fullscreen_startup_check.setToolTip(
            "" if enabled else "Turn on \"Launch on Windows startup\" first.")

    def _toggle_fullscreen_on_startup(self, checked):
        app_settings.set_fullscreen_on_startup(checked)

    def _save_smooth_motion(self, index):
        on = bool(self.smooth_motion_combo.itemData(index))
        app_settings.set_smooth_motion(on)
        if on:
            # Not prepared at launch while it was off.
            from . import motion
            motion.warm()

    def _save_resolution(self, index):
        value = self.resolution_combo.itemData(index)
        if value:
            app_settings.set_preferred_resolution(value)

    def _save_music_close(self, index):
        app_settings.set_music_close_seconds(self.music_close_combo.itemData(index))

    def _save_manga_music_url(self):
        app_settings.set_manga_music_url(self.manga_music_edit.text().strip())
