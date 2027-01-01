"""Home and Discover, rendered and scrolled by Edge rather than by Qt.

**The owner's instruction, 31 August 2026:** these two pages scroll
without Qt, and everything else stays exactly as it is. Two entries in
main.PAGES point here; the sidebar, tracker, details, player, games,
settings and every dialog are untouched.

**Why the white block happened**, measured 1 September 2026 after three
wrong guesses at it. This app rebuilds a page from scratch on every
visit, and opening the details page rebuilds the one behind it too - the
Home page object changed identity across a single card click
(0x1a665a5fb10 before, 0x1a605f85db0 after). So a *second* WebView2 was
being built on top of the first, and a WebView2 with nothing loaded
paints white. It was never a z-order or a repaint problem, which is what
the first three attempts addressed.

The fix is in helpers/webview2_host: a view keeps its window hidden until
its page has actually loaded, so a freshly built one shows nothing at all
rather than a white rectangle. Sharing one view between page instances
was tried first and is *not* here - re-parenting the native child between
rebuilt pages killed the process outright (exit 127, no traceback), and a
crash is worse than anything it was fixing.

The pages themselves are in src/web, served over http://.
"""

import os
import re
import time

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication, QWidget

from helpers import changes, logs, storage, webview2_host
from helpers.widgets import GlassPage
from web import server as web_server

# One server for the whole app, started on first use and left running.
# One per page visit would hand out a new port every time.
_server = None
_base = ""

# **How many overlays are open, for the whole app rather than for one
# page.** This is the crux of the white block, and why three fixes that
# suppressed "this page's view" all failed: clicking a card opens the
# details page *and rebuilds the page behind it*, so the instance that
# was suppressed is thrown away and a brand-new WebView2 is built - after
# the overlay was raised, therefore on top of it.
#
# A new view must know an overlay is up before it shows itself, and only
# something outside the page can tell it. Measured 1 September 2026: the
# Home page object changed identity across a single click
# (0x1a665a5fb10 -> 0x1a605f85db0).
_overlay_depth = 0
_live_pages = []


def overlay_opened(page):
    """Register an overlay so no web page paints over it.

    Once per page: a second registration would count it twice, and
    _overlay_closing's `depth == 1` test would then never put the pages
    back on its close (details.open_details registers for its callers,
    and a caller may still do it too)."""
    global _overlay_depth
    try:
        if getattr(page, "_overlay_registered", False):
            return
        page._overlay_registered = True
    except (AttributeError, RuntimeError):
        pass
    _overlay_depth += 1
    _suppress_all(True)
    try:
        page.destroyed.connect(_overlay_gone)
    except Exception:
        _overlay_gone()          # nothing to wait for; do not get stuck
        return
    # See _overlay_closing: the pages this overlay covers come back before
    # it goes, not a turn of the event loop after.
    closed = getattr(page, "closed", None)
    if getattr(page, "UNCOVER_ON_CLOSE", False) and closed is not None:
        try:
            closed.connect(_overlay_closing)
        except Exception:
            pass


def _overlay_closing(*_args):
    """The last overlay is about to hide: put the web pages back now.

    **Back to Home drew the sidebar over a stale details page.** The
    owner, 21 September 2026, reporting it for the open ("the 1st frames
    looks as image 1") and then "similar issue happens ... when I go back
    from the ep/ch list to the main page". Sampled off the screen at 60Hz
    on the frozen build, back by mouse button 4: one frame 49ms after the
    press with the folded sidebar painted over the details page, then
    Home at +69ms. `leave` hides the overlay, which thaws the sidebar at
    once (widgets._CoveredFreeze), while the view came back only on
    `destroyed` - after deleteLater, a turn of the event loop later - and
    everything under it in that turn was whatever Qt last had there.

    `closed` is emitted before the overlay hides, so showing the views
    here puts the native page over the overlay first (a native child
    paints above it) and the overlay's hide then uncovers only the
    sidebar. Depth is still counted on `destroyed`; this only moves the
    showing earlier, and only when nothing else is open over the page."""
    if _overlay_depth == 1:
        _suppress_all(False)


def cover_with(view, page):
    """Swap a web page's native view for the overlay `page` just opened
    over it, with no frame of neither.

    **The view went down first and the page was built after.** The
    owner's two screenshots, 21 September 2026: a card on Home opened on
    an empty page area beside the folded sidebar, or on the *previous*
    details page with the sidebar drawn over its left edge, for "~200 -
    1000 ms" before the real one. Sampled at 60Hz on the frozen build:
    +17ms blank, details at +73ms (sidebar folded); a stale details frame
    at +828ms then the new one at +867ms (expanded). One cause: the view
    was hidden before `DetailsPage` was constructed, so for the whole
    construction and first paint the screen showed what Qt last had under
    the view - nothing on the first open, the last details page after -
    with the sidebar thawed over it.

    So the caller builds and shows the overlay while the view is still up
    (it is native and paints over it), the overlay's layout is settled
    and its first paint is rendered off screen here, and only then does
    the view go, followed at once by a synchronous repaint: what the
    view uncovers is drawn in the same turn it is uncovered."""
    started = time.perf_counter()
    try:
        QApplication.sendPostedEvents(page, QEvent.Type.LayoutRequest)
        layout = page.layout()
        if layout is not None:
            layout.activate()
        # A render into a throwaway pixmap: the backdrop's scaled copy and
        # every child's polish are paid here, with Home still on screen,
        # not between the view going and the page appearing.
        page.grab()
    except RuntimeError:
        return
    except Exception:
        logs.exception("could not prepare an overlay's first paint")
    prepared = time.perf_counter()
    try:
        view.suppress(True)
        page.repaint()
        # **And the keyboard, in the order it used to happen.** open_details
        # focuses the page while the view is still up, and the card click
        # left Windows' focus inside Edge's window: on the frozen build
        # with only the swap reordered, Esc stopped closing the page 3
        # times in 12 (GetGUIThreadInfo: the keys reached Atomic's window,
        # not the page). The view going down first is what the old order
        # had before this call, so the page takes the focus again after.
        page.setFocus(Qt.FocusReason.OtherFocusReason)
    except RuntimeError:
        pass
    swapped = time.perf_counter()
    logs.info(f"overlay swap: prepared={(prepared - started) * 1000:.0f}ms, "
              f"swapped={(swapped - prepared) * 1000:.0f}ms")


def overlay_over(page):
    """Register an overlay opened by something that is not a web page,
    with the same no-frame-of-neither order as cover_with: the overlay's
    first paint is prepared while the views are still up, then every view
    goes down and the overlay is drawn in the same turn.

    **Back from the reader showed Home for a moment.** The owner, 19
    November 2026: "when I press the back button while reading manga, the
    page shows the main page for few ms first, then the ch list page". His
    log: that chapter list had been opened from the bell, and
    main._open_notification_item called details.open_details and nothing
    else - so the chapter list never counted as an overlay, the reader
    opened over it made the count 1, and the reader's close made it 0.
    Probed on the source tree (the bell's own function, a copy of his
    data): `_suppress_all depth=0` as the reader went, Home's view shown
    over the chapter list at +0ms and put back down by the 150ms
    geometry tick 113ms later. Five of the seven open_details callers
    were like that (the bell, search results, the Qt tracker's three, a
    genre page's card); open_details now registers here for all of them.
    """
    try:
        QApplication.sendPostedEvents(page, QEvent.Type.LayoutRequest)
        layout = page.layout()
        if layout is not None:
            layout.activate()
        page.grab()
    except Exception as error:
        # The preparation is only about the first frame; the registration
        # below is the fix, so a failure here never skips it.
        logs.info(f"overlay over: first paint not prepared ({type(error).__name__}: {error})")
    overlay_opened(page)
    logs.info(f"overlay over: {type(page).__name__} registered, depth={_overlay_depth}")
    try:
        page.repaint()
    except RuntimeError:
        pass


def _overlay_gone(*_args):
    global _overlay_depth
    _overlay_depth = max(0, _overlay_depth - 1)
    if _overlay_depth == 0:
        _suppress_all(False)


def overlay_open() -> bool:
    return _overlay_depth > 0


def _suppress_all(on):
    for page in list(_live_pages):
        try:
            page.view.suppress(on or not page.isVisible())
        except RuntimeError:
            _live_pages.remove(page)     # that page is gone


# **Which route the next web page built should open on.** Set by
# main._show_page immediately before it constructs the page, consumed by
# the first _WebPage built after it, and cleared either way.
#
# It exists because the route is known before the page is and the view
# is created inside __init__: without it a page whose route names a
# section loaded its class default first (`series` for Watch, `manga`
# for Read) and was then pointed at the real route by
# set_active_section - two document loads for Movies, Anime, Manhwa and
# Manhua, one for Series and Manga. PyQt refuses an instance attribute
# assigned before QWidget.__init__ has run (windows/web_reader carries
# the same note), which is why this is not simply passed in.
_START_ROUTE = None


def start_at(route):
    global _START_ROUTE
    _START_ROUTE = str(route or "") or None


_READY_FROM = 0


def ready_from(direction):
    """Build the next page already held at the sweep's start (app.js reads
    `sweepready` off its URL): it is shown under the old page's fade before
    its document has loaded, and `tell` cannot reach a page that has not
    loaded yet - measured, it answers False. Consumed by the next _WebPage
    built, like start_at."""
    global _READY_FROM
    try:
        _READY_FROM = 1 if int(direction) > 0 else (-1 if int(direction) < 0 else 0)
    except (TypeError, ValueError):
        _READY_FROM = 0


def _take_ready_from():
    global _READY_FROM
    direction, _READY_FROM = _READY_FROM, 0
    return direction


def _take_start_route():
    global _START_ROUTE
    route, _START_ROUTE = _START_ROUTE, None
    return route


def base_url():
    global _server, _base
    if _server is None:
        _base, _server = web_server.start()
        logs.info(f"web pages serving at {_base}")
    return _base


def available() -> bool:
    # ATOMIC_WEB_PAGES=0 puts the Qt Home and Discover back without a
    # rebuild - the same insurance the web reader carries.
    if os.environ.get("ATOMIC_WEB_PAGES") == "0":
        return False
    return webview2_host.available()




def _menu_danger_button(text, menu):
    """A QMenu row that reads in DANGER: flat, left-aligned with the status
    words above it (an item's padding plus the checkbox column), and lit on
    hover the way the items are."""
    from PyQt6.QtWidgets import QPushButton
    from helpers import theme
    from helpers.widgets import use_hover_cursor
    button = QPushButton(text, menu)
    button.setObjectName("MenuDanger")
    button.setStyleSheet(
        "QPushButton#MenuDanger {"
        f" color: {theme.DANGER}; background: transparent; border: none;"
        " border-radius: 6px; text-align: left; padding: 8px 14px 8px 38px;"
        " font-weight: 600; }"
        f"QPushButton#MenuDanger:hover {{ background: {theme.mix(theme.DANGER, theme.SURFACE, 0.84)}; }}")
    use_hover_cursor(button)
    return button

class _WebPage(GlassPage):
    ROUTE = "home"
    # Laid out on every step of the sidebar fold, exactly like HomePage:
    # the view is a native child window that resizes with the widget, so
    # there is nothing to photograph and blit.
    FOLD_LIVE = True

    def sweep_out(self, direction, incoming=None):
        """Slide this page out on its own compositor (app.js `m.sweepout`),
        above `incoming`, which loads and draws underneath until the window
        hides this one. True when the page could be told; False sends main
        back to letting it go at once.

        **Stacked as pages, not as web views.** Each page is a native
        window holding its own host and Edge window, so the order that
        counts is between the two pages - read off the window tree, the
        old page's host and Edge window sat under 7998610 and the new
        page's under 4853036. Raising the old host, stacking the new host
        under it, or Qt's stackUnder on the pages changed nothing visible:
        filmed, the old page vanished at once and the band sat on bare
        ground for 280ms."""
        try:
            if not direction:
                return False
            # Qt's stackUnder does not move native windows (its platform
            # half only repaints - measured: the old page stayed visible
            # and placed, form and all, and the screen showed the new one's
            # ground). raise_() does reach the native window, and the new
            # page is put directly under this one by Windows itself.
            self.raise_()
            if incoming is not None:
                import ctypes
                user32 = ctypes.WinDLL("user32")
                user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                                ctypes.c_int, ctypes.c_int,
                                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
                # SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                user32.SetWindowPos(int(incoming.winId()), int(self.winId()),
                                    0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
            return bool(self.view.tell({"sweepout": 1 if int(direction) > 0 else -1}))
        except Exception:
            return False

    def sweep_now(self, direction):
        """Sweep in now that the window has shown this page (app.js
        `m.sweepnow`) - the incoming half of a page change; widgets.PageFade
        swept the old page out the other way. Never raises."""
        try:
            if direction:
                self.view.tell({"sweepnow": 1 if int(direction) > 0 else -1})
        except Exception:
            pass

    def __init__(self, app):
        super().__init__(parent=None)
        self.app = app
        # The route this page is being opened for, if the window named
        # one - see start_at. Honoured only when this class actually
        # serves that section, so a handoff meant for a tracker page
        # cannot point Home at #movies.
        wanted = _take_start_route()
        if wanted:
            try:
                from helpers.nav_config import route_section
                section = route_section(wanted)
                # getattr, because only WebTrackerPage has sections -
                # Home, Discover and the shelves simply ignore a handoff
                # that is not theirs.
                route = getattr(self, "SECTION_ROUTES", {}).get(
                    str(section or ""), "")
                if route:
                    self.ROUTE = route
            except Exception:
                logs.exception("could not open a web page on its own route")
        # **Geometry, not a layout.** Measured 1 September 2026: on the
        # animated page swap the page itself came out (0, 0, 1714, 1001)
        # while the view inside it stayed 94x29 - main grabs a pixmap of
        # each page to slide (see navigate_to), and the layout on a page
        # built that way never activated. Home only worked because the
        # first page skips the animation entirely. The document was
        # complete the whole time; the window showing it was a postage
        # stamp, which is why the page read as blank.
        ready = _take_ready_from()
        self.view = webview2_host.WebView2Page(
            url=(f"{base_url()}?embed=1" + (f"&sweepready={ready}" if ready else "")
                 + f"#{self.ROUTE}"), parent=self)
        self.view.message.connect(self._from_page)
        # Edge's form reaches under the sidebar (webview2_host `detach`,
        # _fill), so a fold never moves it. Before _ready adopts it.
        self.view.detach = True
        self.view.setGeometry(self.rect())
        # The rail inset last told to the page (_tell_rail) - None until
        # done, so the first fill does it.
        self._told_rail = None
        _live_pages.append(self)
        if overlay_open():
            # Built while an overlay is up - stay down until it closes.
            self.view.suppress(True)

        # **And checked, not merely told.** Every event-based version of
        # this failed: the overlay's own lifetime is not a reliable
        # signal (the details page can be destroyed and rebuilt straight
        # away, which fired the "closed" handler while it was still on
        # screen), and this page is itself rebuilt while an overlay
        # opens. So the question is asked directly a few times a second:
        # is anything actually covering me? Cheap - a handful of
        # geometry comparisons - and it cannot be fooled by whatever
        # order Qt happens to destroy and rebuild things in.
        # What the files looked like when this page was drawn - see
        # _check_covered.
        self._data_stamp_at = self._data_stamp()
        self._watch = QTimer(self)
        self._watch.timeout.connect(self._check_covered)
        self._watch.start(150)

    # **Only history.json, and only Home.** A mark written by the
    # reader, the player or the details page lands there
    # (history.set_watched), which is the whole of what he asked to see
    # appear without changing pages.
    #
    # Watching the other five was a mistake with teeth: the tracker's
    # background lookups write `next_release_checked_at` onto entries in
    # series.json and tracker.json while a page is simply being looked
    # at, so the stamp moved every few seconds, and every move reloaded
    # the page - throwing away every row the scroll had loaded and
    # putting the view back at the top. That is "the watch and read
    # pages do not load when scrolling down", 2 September 2026, and it
    # was this timer undoing the load rather than the load failing.
    # **The three shelf files are here for Home's sake.** The owner, 4
    # September 2026: "make the apps and games in the main pages when
    # opened become the first in sort in the main page after ~1.5 sec".
    # Launching writes `last_played`/`last_used` and Home now orders by
    # it (server._recent_first); this is the half that makes the page
    # notice, at the 150ms tick below. Still only Home redraws - the
    # shelves override both of these with their own file and route, and
    # every other page ignores them.
    _WATCHED_FILES = ("history.json", "games.json", "apps.json",
                      "websites.json")
    # **What a card's *look* depends on, which is more than the marks.**
    # The numbers come from history.json; the accent on a catalogue
    # card's meta line comes from series.json/tracker.json (is this
    # title in the library). Both are patched in place by the page, so
    # unlike _WATCHED_FILES - which triggers a full redraw and therefore
    # may only be history.json, see the note above it - watching these
    # two costs nothing when a background lookup touches them: the page
    # re-reads /api/progress, finds the same stamp, and stops.
    _LIVE_FILES = ("history.json", "series.json", "tracker.json")
    # Which pages redraw themselves on a mark. Home is the one he named,
    # and the one with nothing to lose from a redraw - a catalogue page
    # holds pages of scrolled-in rows and a shelf holds a sort and a
    # selection.
    _WATCH_DATA_ROUTES = ("home",)
    # Pages that are lists of what is saved or done, and so redraw on a
    # user change (helpers/changes); every other route holds scrolled
    # rows and is patched in place instead.
    # **Not Discover.** The owner, 6 September 2026: "when I press the
    # add to save btn in the discover banner it reloads the page do not
    # make it reload!!!!!" A save from the banner bumps the counter like
    # any other write, and Discover reloading on it threw the banner,
    # the strips and the scroll away for a change that touched one
    # word. Its rows are the catalogue and never change on a save; the
    # banner relabels itself on the press (app.js heroFor) and the
    # cards' saved colour is patched in place by the `marks` push below
    # (progressInto), which is all a save changes on that page.
    _RELOAD_ON_CHANGE = ("home", "saved", "history", "schedule")

    def _data_stamp(self, files=None):
        """A cheap fingerprint of the files named."""
        marks = []
        for name in (files or self._WATCHED_FILES):
            try:
                marks.append(int((storage.DATA_DIR / name).stat().st_mtime_ns))
            except OSError:
                marks.append(0)
        return tuple(marks)

    def _check_covered(self):
        try:
            self._fill()
            # **Redraw when the data under the page has changed.** The
            # owner, 2 September 2026: "when I read/mark as read/unread
            # or watch or mark as watch/unwatch make it show immediately
            # on the home page, not when I change pages then come back".
            #
            # A web page is fetched once and then it is a document; the
            # marks are written by the reader, the player and the details
            # page, all of which are overlays over this one, and none of
            # them has any way to reach in here. Rather than wire each
            # writer to each page - four writers by six pages, and the
            # next one forgotten - the page watches the files it drew
            # from and re-reads when their timestamps move.
            #
            # Only while it is on screen and uncovered: reloading a page
            # underneath the reader would throw away the scroll position
            # he comes back to, and the check is six stat() calls, which
            # is nothing against the 150ms it already spends here.
            covered = (not self.isVisible() or overlay_open()
                       or _covered(self))
            # **Told once whenever this page comes back into view, not
            # only when a timestamp moved.** The owner, 3 September
            # 2026: "number 9 is not showing live directly when I
            # change". The stamp comparison alone cannot see it - this
            # app *rebuilds the page behind an overlay* (the note at the
            # top of this module measured the Home object changing
            # identity across one card click), so the page that was
            # watching when the reader wrote a mark is gone, and the one
            # that replaces it takes its first stamp **after** the write
            # and therefore sees no change at all.
            #
            # A push costs a fetch of /api/progress and, when nothing
            # moved, one string comparison in the page (app.js
            # progressInto returns on an unchanged stamp). So the edge
            # into view is enough on its own.
            was = getattr(self, "_was_covered", True)
            self._was_covered = covered
            # **A change the user made shows at once - the owner's rule
            # of 6 September 2026 (helpers/changes).** The counter moves
            # on every user write; this page acts on it the first tick
            # it is on screen and uncovered: a list page redraws, a
            # catalogue grid patches its numbers and saved marks in
            # place, and a page behind an overlay does it the moment
            # the overlay closes. The background lookups never bump it,
            # so this cannot become the redraw storm the file watch did.
            changed = changes.version()
            if changed != getattr(self, "_change_seen", None):
                if getattr(self, "_change_seen", None) is not None:
                    self._change_pending = True
                self._change_seen = changed
            if not covered and getattr(self, "_change_pending", False):
                self._change_pending = False
                if str(self.ROUTE).split("/")[0] in self._RELOAD_ON_CHANGE:
                    self._data_stamp_at = self._data_stamp()
                    self._live_stamp_at = self._data_stamp(self._LIVE_FILES)
                    self.reload()
                    return
                self._live_stamp_at = self._data_stamp(self._LIVE_FILES)
                self.view.tell({"marks": 1})
            if not covered and was:
                # The live stamp is taken here so the push below does
                # not immediately fire a second time. `_data_stamp_at`
                # is deliberately *not* touched: Home still redraws for
                # a mark written while it was covered, which is what
                # changes which titles it lists and in what order.
                self._live_stamp_at = self._data_stamp(self._LIVE_FILES)
                self.view.tell({"marks": 1})
            if not covered:
                live = self._data_stamp(self._LIVE_FILES)
                if live != getattr(self, "_live_stamp_at", None):
                    self._live_stamp_at = live
                    self.view.tell({"marks": 1})
                stamp = self._data_stamp()
                if stamp != self._data_stamp_at:
                    self._data_stamp_at = stamp
                    if str(self.ROUTE) in self._WATCH_DATA_ROUTES:
                        self.reload()
                    else:
                        # **Every other page moves its numbers without
                        # being redrawn.** The owner, 3 September 2026:
                        # "make the ep and season / ch numbers change
                        # immediately when marked as watched/unwatched
                        # in home page, and saved and all pages that
                        # shows progress."
                        #
                        # A redraw is what Home gets and what a
                        # catalogue page must not get: it holds hundreds
                        # of rows paged in a batch at a time and a shelf
                        # holds a sort and a selection, and the note
                        # above records what throwing those away looked
                        # like. So the page is told the marks moved and
                        # patches the four places a number is drawn
                        # (app.js progressInto) - the scroll, the rows
                        # and the selection all stay exactly as they
                        # are.
                        self.view.tell({"marks": 1})
            # **overlay_open() as well as the geometry test.** This tick
            # runs every 150ms and used to decide on its own, so an
            # overlay that registered with overlay_opened() was undone a
            # sixth of a second later - the player put the web pages
            # down, and this put them straight back up over the video.
            # The owner photographed the result twice: his episode
            # playing behind a full copy of Home.
            self.view.suppress(covered)
        except RuntimeError:
            pass                 # this page is on its way out

    def _fill(self):
        """Keep the view exactly over this page.

        The 150ms check above calls this too, because the page swap
        animates a *pixmap* of each page and only sets the real geometry
        when it lands - so a page can be the right size while the view
        inside it is still the wrong one, and no single event marks the
        moment that stops being true. That tick is also what puts the
        full-screen strip back when the state changes.
        """
        try:
            rect = self._fold_rect() or self.rect()
            top = self._reserved_top()
            # **Edge reaches from the folded rail's edge, whatever the
            # rail is doing** (main._rail_inset, which has the
            # measurement): the view is exactly this page, as it always
            # was, but its detached form (webview2_host's `detach`) reaches
            # `inset` further left, under the rail, and is clipped back to
            # the view. So Edge's place on screen never changes during a
            # fold - the page moves its own content (app.js goFold) - while
            # nothing Qt owns ever sits over the rail. The lead is set
            # *before* the view moves, so the fit the move triggers keeps
            # the form where it was.
            inset = self._rail_inset()
            self.view.set_lead(inset)
            want = rect.adjusted(0, top, 0, 0)
            # **During a fold the view may shrink, never grow** - the
            # owner, 29 October 2026: "the folding still has issues!!!!
            # just make it same as unfolding". An unfold only ever shrinks
            # the view, and was smooth; a fold grew it on every step,
            # under a page Edge's form already covers. So a growing view
            # waits for the fold to land (main._settle_fold fills again):
            # each direction now takes the unfold's path.
            grows = want.width() > self.view.geometry().width()
            if self.view.geometry() != want and not (grows and self._folding()):
                self.view.setGeometry(want)
            self.view.refit()
            self._tell_rail(inset)
        except RuntimeError:
            pass

    def _folding(self):
        try:
            return bool(self.window()._web_fold_running())
        except (AttributeError, RuntimeError):
            return False

    def _rail_inset(self):
        try:
            return max(0, int(self.window()._rail_inset()))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return 0

    def _tell_rail(self, inset):
        """The page's left edge (app.css `--qtrail`), in the page's own
        CSS px - its pixel is not Qt's (offer_fold has the measurement).
        Not while a fold runs: the page is moving that edge itself, and
        main._settle_fold fills once more before telling it the fold is
        over. A view that could not be told (still loading) is asked
        again on the next fill; a page that loads fresh asks for it
        (`{"action": "rail"}`)."""
        if self._folding():
            return
        # The width Edge has too - the view and the lead under the rail -
        # since the page scales by innerWidth / view: a page built hidden
        # behind the cross-fade answered its first one at a width it did
        # not keep, and Discover and Movies drew their first column under
        # the rail until something re-told them.
        key = (int(inset), max(1, int(round(self.view.width()
                                            + self.view.lead_logical()))))
        if self._told_rail == key:
            return
        told = self.view.tell({"rail": {"px": key[0], "view": key[1]}})
        self._told_rail = key if told else None
        if told:
            logs.info(f"rail: told {self.ROUTE} inset={key[0]} view={key[1]}")

    def _fold_rect(self):
        """The width to hold while the sidebar animates, or None.

        **One re-flow per fold, not one per frame, and at the width the
        page finishes at.** main publishes that rect on the window for
        the whole animation (see main._toggle_sidebar, which carries the
        reasoning and the two versions this replaced). A web page cannot
        be photographed and blitted the way a Qt page is - the view is a
        native child and Qt excludes its rectangle from the top-level's
        painting - so pinning is the whole of its half of the freeze.

        Both directions, unlike the version before it: an unfold pinned
        to the *widest* rect held the outgoing layout and then snapped,
        and a snap at the end of a fold is exactly as visible as one
        during it.
        """
        try:
            target = getattr(self.window(), "_fold_target", None)
            if target is None:
                return None
            rect = self.rect()
            rect.setWidth(target.width())
            return rect
        except (AttributeError, RuntimeError):
            return None

    # ---- the sidebar fold ------------------------------------------
    # The three calls main._toggle_sidebar makes on a live page while
    # the rail animates. Measured before them, 2 September 2026, on the
    # Watch page (scratchpad driver.py/analyze.py, screen band across
    # the poster row at 240Hz): the cards stood dead still for every one
    # of the 43 samples inside the 180ms rail motion, then moved 198
    # device pixels in a single sample at 196ms and re-flowed 53px in the
    # next - because Qt never moves a native child for an ancestor's
    # layout move (webview2_host.sync_position), and the page was pinned
    # so its own geometry never changed until the fold landed.

    def follow_fold(self):
        """One animation step: the view follows its page as it always did,
        while Edge's form stays where it is on screen and only its clip
        follows the rail (_fill, webview2_host `detach`). It used to move
        Edge itself (`sync_position`), which is the half of the old fold
        that stepped - see main._toggle_sidebar."""
        self._fill()

    def offer_fold(self, to_width, ms, on_ack, on_sized=None):
        """Tell the page the width it will be laid out at, so it can
        carry its cards there itself (app.js hostFold). `on_ack` runs
        when the page says it has, `on_sized` when it has drawn itself
        at the size the window then gives it; False if it could not be
        told.

        `view` is the view's width in Qt's logical pixels beside `to`,
        because the page's CSS pixel is not Qt's: measured 3 September
        2026, a 2266-device-pixel child was 1700 to Qt and 1813.6 to the
        page (Qt 1.3333, Chromium 1.25), and a grid laid out at Qt's
        number snapped 145 device pixels wider when the fold landed. The
        page scales `to` by innerWidth / view and is right at any ratio.
        """
        self._fold_seq = getattr(self, "_fold_seq", 0) + 1
        self._fold_ack = on_ack
        self._fold_sized = on_sized
        told = self.view.tell({"fold": {
            "seq": self._fold_seq, "to": int(to_width), "ms": int(ms),
            # The width Edge has - the view *and* the lead under the rail
            # (webview2_host `detach`) - since the page scales `to` by
            # innerWidth / view. The view alone made the scale wrong by
            # the lead's share whenever a fold started with the rail open
            # - every fold, never an unfold, where the lead is 0: the page
            # aimed at the wrong width, hit innerWidth early and snapped
            # at the end, his "clear size changing steps" on fold only.
            "view": max(1, int(round(self.view.width()
                                     + self.view.lead_logical()))),
            # widgets.ease_out_cubic, as CSS spells it - the rail and
            # the cards run the same curve for the same time.
            "curve": "cubic-bezier(0.215, 0.61, 0.355, 1)"}})
        if not told:
            self._fold_ack = self._fold_sized = None
        else:
            # The answer arrives on WinForms' queue; turn it fast for the
            # moment the rail is waiting on it.
            webview2_host.pump_burst(60)
        return told

    def go_fold(self, started_ms):
        """The rail has started, at `started_ms` on the wall clock
        (time.time() * 1000): the page runs its cards from that instant
        - Date.now() reads the same clock - so a late ack costs nothing
        but the frames already gone, never a lag for the rest."""
        try:
            self.view.tell({"fold": {"go": 1, "seq": self._fold_seq,
                                     "at": float(started_ms)}})
        except RuntimeError:
            pass

    def fold_done(self):
        """The fold has landed (or was cut short): the page drops the
        widths it held for it."""
        self._fold_ack = self._fold_sized = None
        try:
            self.view.tell({"fold": {"done": 1}})
        except RuntimeError:
            pass

    def _reserved_top(self):
        """How much of the page the window's bar needs to itself.

        **Full screen puts the bar over the page, and a native child
        cannot be overlaid.** main._apply_fullscreen_chrome re-parents
        the bar onto the page's own header row as a transparent overlay,
        which worked while every page was Qt. This view is a native child
        window, and on Windows a native child paints above every
        non-native sibling whatever raise_() was told - the same trap
        .claude/rules/ui.md records for the player's loading logo, which
        had never once been visible. Measured 1 September 2026 on Home in
        full screen: Qt reported the bar shown at (345, 29, 1010, 48) and
        the screenshot has nothing there at all, so the owner had no
        search field and no Saved/Schedule/History.

        Rather than promote the bar to a native window of its own - which
        then needs the DWM alpha route player._set_window_alpha exists
        for, because a native child paints its own opaque background -
        the view simply starts below it. Windowed the bar is a strip in
        the layout above this page, so nothing is reserved.
        """
        try:
            window = self.window()
            bar = getattr(window, "title_bar", None)
            if (bar is None or not window.isFullScreen()
                    or not bar.isVisible()):
                return 0
            bottom = bar.mapTo(window, bar.rect().bottomLeft()).y()
            mine = self.mapTo(window, self.rect().topLeft()).y()
            return max(0, min(bottom - mine + 6, self.height() // 3))
        except (AttributeError, RuntimeError):
            return 0

    def showEvent(self, event):
        super().showEvent(event)
        self._fill()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fill()

    def hideEvent(self, event):
        super().hideEvent(event)
        # A native child is not hidden with its Qt parent, and would go
        # on painting over whatever replaced this page.
        try:
            self.view.suppress(True)
        except RuntimeError:
            pass

    def event(self, event):
        # **The view dies with the page, and before it.** main._show_page
        # deleteLater()s the outgoing page; the DeferredDelete arrives
        # here first, while this widget and its native window still
        # exist, which is when WebView2 wants its controller closed. The
        # alternative - nothing - left Edge's document running behind
        # every page ever visited (helpers/webview2_host._open).
        try:
            if event.type() == QEvent.Type.DeferredDelete:
                self.view.dispose()
        except Exception:
            pass
        return super().event(event)

    # ---- what the page asks the app to do ---------------------------
    def reload(self):
        """Draw this page again, after Qt has changed what it reads.

        **A message, not a navigation, and that was the bug.** The
        owner, 3 September 2026: *"in the history make it when I clear
        the history it immediately clears not when I change pages or
        tabs then come back!"*

        This used to be `show_url(<the url the view is already on>)`,
        and a URL identical to the current one - fragment included - is
        a *same-document* navigation: Chromium fires no `hashchange`,
        app.js's router never runs, and the document keeps every row it
        already drew. So `history.clear()` emptied the file and the page
        went on showing the list until something else changed the hash,
        which is exactly "when I change pages or tabs then come back".
        The same silence swallowed every other reload here - a shelf
        after an add, a download folder change - whenever the route had
        not moved.

        `{"redraw": 1}` is answered by app.js's hostMessage with
        `go(currentRoute())`, which re-fetches and redraws whatever is
        showing. show_url stays as the fallback for a view that has not
        finished starting, where `tell` cannot land.
        """
        self._data_stamp_at = self._data_stamp()
        try:
            if self.view.tell({"redraw": 1}):
                return
            self.view.show_url(f"{base_url()}?embed=1#{self.ROUTE}")
        except RuntimeError:
            pass

    def _from_page(self, body):
        """A click in the page.

        The kind is decided by the server, where the row's source file is
        known - a game launches, an app or website opens its targets, a
        title opens the details page. Working it out from the row's own
        fields at this end is what sent a clicked game to another title's
        episode list.
        """
        if not isinstance(body, dict):
            return
        if body.get("action") == "fold":
            # The page has taken the fold (offer_fold); the window may
            # now start the rail. Only the fold it was asked about - an
            # answer to an earlier, superseded offer is dropped.
            if body.get("seq") != getattr(self, "_fold_seq", 0):
                return
            if body.get("sized"):
                sized, self._fold_sized = getattr(self, "_fold_sized", None), None
                if sized is not None:
                    sized()
                return
            ack = getattr(self, "_fold_ack", None)
            if ack is not None and body.get("ok"):
                self._fold_ack = None
                # **The fold's own numbers, on his machine.** The page
                # already measures them (app.js hostFold: how many cards
                # it holds, how many it will slide, and what preparing
                # the slide cost) and they were being dropped here. "The
                # cards transition is a bit delayed" is a claim about
                # exactly this, and a page that has been scrolled deep
                # carries hundreds of cards - so the count belongs in
                # the log beside the cost rather than only in a rig.
                logs.info(f"fold {self.ROUTE}: cards={body.get('n')} "
                          f"near={body.get('near')} "
                          f"moved={body.get('moved')} "
                          f"prep={body.get('cost')}ms")
                ack()
            return
        if body.get("action") == "rail":
            # A document that has just loaded asks where its left edge
            # is (app.js, at start); the next fill tells it.
            self._told_rail = None
            self._fill()
            return
        if body.get("action") == "key":
            self._app_key(str(body.get("key") or ""))
            return
        if body.get("action") == "pagepress":
            self._leave_search()
            return
        if body.get("action") == "scrolled":
            # The page has crossed its top edge (app.js, PILL_AT_PX): the
            # title bar draws its capsule in or opens it out.
            bar = getattr(self.window(), "title_bar", None)
            if bar is not None and hasattr(bar, "set_compact"):
                bar.set_compact(bool(body.get("on")))
            return
        if body.get("action") == "diag":
            # The page reporting on itself - see app.js sweepLazy.
            logs.info("web page: " + ", ".join(
                f"{k}={v}" for k, v in body.items() if k != "action"))
            return
        if body.get("action") == "history":
            self._history_action(body)
            return
        if body.get("action") == "saved":
            self._saved_action(body)
            return
        if body.get("action") == "list":
            self._list_action(body)
            return
        if body.get("action") == "customlist":
            self._custom_list_action(body)
            return
        if body.get("action") != "open":
            return
        kind = str(body.get("kind") or "title")
        entry_id = str(body.get("id") or "")
        title = str(body.get("title") or "")

        if kind == "person":
            # **A face opens that name's own page**, not a details page
            # it has no entry for - the same page a cast chip on the
            # details page opens (details._open_cast_browse), reached
            # here because Discover, the search results and the search
            # suggestions now carry faces too (the owner, 3 September
            # 2026).
            self._run(lambda: self._open_cast(title))
            return
        if kind == "game":
            entry = _find_in("games.json", entry_id, title)
            if entry is not None:
                self._run(lambda: _launch_game(entry))
            return
        if kind in ("app", "site", "comicsite"):
            name = {"app": "apps.json", "comicsite": "comics.json"}.get(
                kind, "websites.json")
            entry = _find_in(name, entry_id, title)
            if entry is not None:
                self._run(lambda: _open_links(self, entry))
            return

        entry = _find(entry_id, title, body.get("type"), body.get("imdb"),
                      body.get("url"))
        if entry is None:
            # A Discover title is not in the library, so there is nothing
            # to look up - the details page takes the row itself, which
            # carries everything it needs to show a title it has never
            # seen before.
            if title:
                entry = _transient(body)
            else:
                return
        if body.get("mode") == "continue":
            # The ring on the cover resumes; the card body opens the
            # list. Same two targets Home always had, and the same call
            # windows/home._continue_entry makes, so the reader, the
            # player and the site handling are whatever it already does.
            self._run(lambda: _continue(self, entry))
            return
        self._open_overlay(entry)

    def _open_cast(self, name):
        """One cast member's titles, over this page."""
        name = str(name or "").strip()
        if not name:
            return
        from windows import web_reader
        self.view.suppress(True)
        page = web_reader.open_cast_browse(self.window(), name)
        if page is None:
            self.view.suppress(False)
            return
        overlay_opened(page)

    def _list_action(self, body):
        """A page's Save button: Discover's banner, or a collection's page.

        **It asks which list now** - the owner, 1 January 2027: "all save
        buttons in the app when pressed should show 2 options". The menu and
        his own lists are windows/save_menu, which the details page opens
        too; what is here is this page's half, the Watch or Read list.

        **Through details.save_to_library / remove_from_library, not a write
        of our own** (3 September 2026): a saved entry is not just a row. It
        belongs in series.json or tracker.json depending on its medium, and
        needs an id, a status and two stamps before the rest of the app
        counts it as saved.

        The button re-faces itself: every write bumps helpers.changes, the
        page is told, and app.js asks /api/listed (refreshListButtons).
        """
        entry = self._body_entry(body)
        if not entry["title"]:
            return
        try:
            from windows import save_menu
            held, toggle = self._main_list(entry)
            save_menu.open_menu(self, entry, save_menu.at_page(self, body),
                                held, toggle)
        except Exception:
            logs.exception("Saving a title from a page failed")

    @staticmethod
    def _body_entry(body):
        """What a page said about a title, as an entry with no id. Only a
        real picture address is kept: the page's own is a token of this
        run's server."""
        poster = str(body.get("poster") or "")
        entry = {"title": str(body.get("title") or "").strip(),
                 "type": str(body.get("type") or "Series"),
                 "url": str(body.get("url") or ""),
                 "imdb_id": str(body.get("imdb") or ""),
                 "cover_url": poster if poster.startswith("http") else ""}
        if body.get("coll"):
            entry.update(type="Collection", collection=str(body["coll"]))
        return entry

    def _main_list(self, entry):
        """(is it in the Watch or Read list, what toggles that) for a title
        or a collection."""
        from helpers import custom_lists
        from helpers import film_collections as fc
        from helpers.widgets import show_toast
        from windows import details
        name = custom_lists.side(entry) == "watch" and "Watch List" or "Read List"
        title = entry["title"]
        cid = entry.get("collection")
        if cid:
            def toggle_collection():
                if cid in fc.saved():
                    self._unsave_collection(cid)
                elif fc.set_saved(cid, True):
                    show_toast(self.window(), f"'{title}' Added to {name}")
                else:
                    show_toast(self.window(), "Could Not Save That")
            return cid in fc.saved(), toggle_collection
        found = web_server._library_match(entry)

        def toggle_title():
            if found is not None:
                self._remove_saved(found, redraw=False)
            elif details.save_to_library(dict(entry)):
                show_toast(self.window(), f"'{title}' Added to {name}")
            else:
                show_toast(self.window(), "Could Not Save That")
        return found is not None, toggle_title

    def _custom_menu(self, body):
        """Right-click on a row of Saved's Custom tab: every list with a tick
        by those holding it, and Remove for the list on screen."""
        try:
            from windows import save_menu
            entry = self._body_entry(body)
            held, toggle = self._main_list(entry)
            save_menu.open_menu(self, entry, save_menu.at_page(self, body),
                                held, toggle, remove_from=str(body.get("list") or ""))
        except Exception:
            logs.exception("Could not open a custom list row's menu")

    def _custom_list_action(self, body):
        """New List, Rename and Delete on Saved's Custom tab. Deleting asks
        first and still offers the undo - the owner, 1 January 2027: "the
        Delete List button needs confirmation when clicked not directly
        deletes the list!"."""
        from helpers import custom_lists
        from helpers.widgets import confirm, show_toast, show_undo_toast
        from windows import save_menu
        want, list_id = str(body.get("do") or ""), str(body.get("id") or "")
        row = custom_lists.get(list_id)
        try:
            if want == "new":
                name = save_menu.ask_name(self, "New List")
                made = custom_lists.create(name) if name else ""
                if made:
                    # Ahead of the redraw the write causes, which then opens
                    # on the new list.
                    self.view.tell({"savedsub": made})
            elif want == "rename" and row is not None:
                name = save_menu.ask_name(self, "Rename List", row["name"], list_id)
                if name:
                    custom_lists.rename(list_id, name)
            elif want == "delete" and row is not None:
                held = len(row["items"])
                inside = ("It is empty." if not held else
                          f"The {held} title{'s' if held != 1 else ''} in it stay "
                          "wherever else you saved them.")
                if not confirm(self.window(), "Delete List",
                               f"Delete the list '{row['name']}'? {inside}",
                               yes_text="Delete", no_text="Cancel",
                               danger=True, default_no=True):
                    return
                gone = custom_lists.delete(list_id)
                if gone is None:
                    return

                def undo(place=gone[0], record=gone[1]):
                    if custom_lists.restore(place, record):
                        return f"Restored '{record['name']}'"
                    return "Could Not Restore That"

                show_undo_toast(self, f"Deleted the List '{row['name']}' - Click to Undo",
                                undo)
        except Exception:
            logs.exception(f"custom lists: {want} failed")
            show_toast(self.window(), "Could Not Change That List")

    def _history_action(self, body):
        """Clear History, or forget one title, asked from the page.

        Behind the same confirmation the Qt page used, with the same
        words: the episode and chapter marks live in this file too, so
        emptying it is not only a list of names being forgotten. The
        marks on saved entries are elsewhere and are untouched.
        """
        want = str(body.get("do") or "")
        if want == "forget":
            self._forget_one(body)
            return
        if want != "clear":
            return
        try:
            from helpers import history
            from helpers.widgets import confirm, show_toast
            if not confirm(self.window(), "Clear History",
                           "Forget every title in History? The episode and "
                           "chapter marks stored here go with them. Saved "
                           "entries and their progress are untouched.",
                           yes_text="Clear", danger=True):
                return
            history.clear()
            show_toast(self.window(), "History Cleared")
            self.reload()
        except Exception:
            logs.exception("Could not clear the history")

    def _saved_action(self, body):
        """Remove several titles from the library at once.

        The owner, 4 September 2026: "add a select button in saved to
        select multi then delete!" - the page picks, this writes.

        **Behind a question, unlike History's single row.** Removing a
        saved entry takes its progress, its site and its artwork choices
        with it and there is no undo here, so several at once is asked
        about the way the shelves ask (games._delete_selected). The
        marks in history.json are left alone: they are a record of what
        was watched, not of what is in the library, and History still
        lists the title afterwards as "Not saved".

        Written with storage.save on a *fresh* read rather than a list
        the page is holding - .claude/rules/ui.md's rule, and the reason
        reordering a game once erased freshly imported ones.
        """
        want = str(body.get("do") or "")
        if want == "menu":
            if body.get("list"):
                self._custom_menu(body)
            elif body.get("coll"):
                self._collection_menu(body)
            else:
                self._saved_menu(body)
            return
        if want != "delete":
            return
        ids = {str(i) for i in (body.get("ids") or []) if i}
        if not ids:
            return
        if str(body.get("tab") or "") == "custom":
            self._custom_take_out(str(body.get("sub") or ""), ids)
            return
        name = ("tracker.json" if str(body.get("tab") or "") == "read"
                else "series.json")
        try:
            from helpers import storage
            from helpers.widgets import confirm, show_toast
            from helpers import film_collections as fc
            rows = storage.load(name, [])
            going = [r for r in rows
                     if isinstance(r, dict) and str(r.get("id") or "") in ids]
            # Saved's Collections tab picks collections, which live in
            # collections.json's `saved`, not in series.json.
            colls = [c for c in fc.saved() if c in ids]
            if not going and not colls:
                return
            names = [r.get("title") or "this title" for r in going] + [
                fc.short_name((fc.get(c) or {}).get("name")) or "this collection"
                for c in colls]
            what = names[0] if len(names) == 1 else f"{len(names)} titles"
            if not confirm(self.window(), "Remove From Saved",
                           f"Remove {what} from your library? Their progress "
                           "and settings go with them. History is untouched.",
                           yes_text="Remove", danger=True):
                return
            for cid in colls:
                fc.set_saved(cid, False)
            if going:
                storage.save(name, [r for r in rows
                                    if not (isinstance(r, dict)
                                            and str(r.get("id") or "") in ids)])
            show_toast(self.window(), "Removed From Saved")
            self.reload()
        except Exception:
            logs.exception("Could not remove the picked saved entries")

    def _custom_take_out(self, list_id, ids):
        """Select mode on the Custom tab. No question, unlike the library's:
        no progress goes with these rows, and the undo puts them all back."""
        from helpers import custom_lists
        from windows import save_menu
        try:
            gone = custom_lists.remove_items(list_id, ids)
            if gone:
                what = (f"'{gone[0][1].get('title')}'" if len(gone) == 1
                        else f"{len(gone)} Titles")
                name = (custom_lists.get(list_id) or {}).get("name") or "the List"
                save_menu.offer_back(self, list_id, gone, f"Removed {what} From {name}")
            self.reload()
        except Exception:
            logs.exception("Could not take titles out of a custom list")

    def _saved_menu(self, body):
        """Right-click on a saved card: move it to another status.

        The owner, 4 September 2026: "add some way to change from
        watching to other status like right click on the card in the
        saved page, then change status or something."

        The list is the one for that entry's own type - you watch an
        anime and read a manga, so the wording differs
        (tracker.STATUSES_BY_TYPE). The current one is ticked and does
        nothing when chosen. One field on one entry, so
        storage.update_entry rather than a list written back
        (.claude/rules/ui.md).
        """
        entry_id = str(body.get("id") or "").strip()
        if not entry_id:
            return
        try:
            from PyQt6.QtCore import QPoint
            from PyQt6.QtWidgets import QMenu, QWidgetAction
            from helpers import storage
            from helpers.widgets import show_toast
            from windows.tracker import STATUSES_BY_TYPE, _WATCHING_STATUSES

            found = name = None
            for file_name in ("series.json", "tracker.json"):
                for row in storage.load(file_name, []):
                    if isinstance(row, dict) and str(row.get("id") or "") == entry_id:
                        found, name = row, file_name
                        break
                if found is not None:
                    break
            if found is None:
                return

            statuses = STATUSES_BY_TYPE.get(found.get("type"),
                                            _WATCHING_STATUSES)
            now = str(found.get("status") or "").strip() or statuses[0]
            menu = QMenu(self)
            actions = {}
            for status in statuses:
                act = menu.addAction(status)
                act.setCheckable(True)
                act.setChecked(status == now)
                actions[act] = status
            # **Remove, red, under a thin line** - the owner, 11 December
            # 2026: "on the right click, add a button "Remove" on the bottom
            # of the list in the saved page make it on Red and add small
            # thin separator above it". A stylesheet cannot colour one
            # QMenu item, so it is a widget action; its press is input, not
            # something that fires by itself, so a lambda is safe here
            # (.claude/rules/ui.md, "A self-running Qt object").
            menu.addSeparator()
            removing = []
            remove = _menu_danger_button("Remove", menu)
            remove.clicked.connect(lambda: (removing.append(True), menu.close()))
            holder = QWidgetAction(menu)
            holder.setDefaultWidget(remove)
            menu.addAction(holder)
            # The page's coordinates are its own, so they are offset by
            # where this page sits - never mapToGlobal, which divides by
            # the other screen's factor on a mixed-DPI desktop.
            window = self.window()
            here = self.mapTo(window, self.rect().topLeft())
            frame = window.geometry()
            chosen = menu.exec(QPoint(
                frame.x() + here.x() + int(float(body.get("x") or 0)),
                frame.y() + here.y() + int(float(body.get("y") or 0))))
            if removing:
                self._remove_saved(found)
                return
            picked = actions.get(chosen)
            if not picked or picked == now:
                return
            if storage.update_entry(name, entry_id, {
                    "status": picked, "updated_at": storage.now_iso()}):
                show_toast(self.window(), f"Moved to {picked}")
                self.reload()
        except Exception:
            logs.exception("Could not change a saved entry's status")

    def _collection_menu(self, body):
        """Right-click on a saved collection: its statuses, then Remove in red
        - the title menu's shape.

        The owner, 12 December 2026: "why cant I right click on the
        collection on the saved page", and the same evening Change Status for
        collections. The status ticked is the one Saved shows
        (film_collections.saved_status); a pick is stored beside the saved
        collection. Remove takes it off collections.json's `saved` with the
        same undo toast a title gets, put back at the place it held.
        """
        cid = str(body.get("id") or "").strip()
        if not cid:
            return
        try:
            from PyQt6.QtCore import QPoint
            from PyQt6.QtWidgets import QMenu, QWidgetAction
            from helpers import film_collections as fc
            from helpers.widgets import show_toast
            if cid not in fc.saved():
                return
            row = fc.get(cid) or {}
            now = fc.saved_status(fc.state(row, *fc.marks()), cid)
            menu = QMenu(self)
            actions = {}
            for status in fc.STATUSES:
                act = menu.addAction(status)
                act.setCheckable(True)
                act.setChecked(status == now)
                actions[act] = status
            menu.addSeparator()
            removing = []
            remove = _menu_danger_button("Remove", menu)
            # Input, not something that fires by itself: a lambda is safe
            # (.claude/rules/ui.md, "A self-running Qt object").
            remove.clicked.connect(lambda: (removing.append(True), menu.close()))
            holder = QWidgetAction(menu)
            holder.setDefaultWidget(remove)
            menu.addAction(holder)
            # Offset by where this page sits - never mapToGlobal.
            window = self.window()
            here = self.mapTo(window, self.rect().topLeft())
            frame = window.geometry()
            chosen = menu.exec(QPoint(
                frame.x() + here.x() + int(float(body.get("x") or 0)),
                frame.y() + here.y() + int(float(body.get("y") or 0))))
            if not removing:
                picked = actions.get(chosen)
                if picked and picked != now and fc.set_status([cid], picked):
                    show_toast(self.window(), f"Moved to {picked}")
                    self.reload()
                return
            self._unsave_collection(cid)
            self.reload()
        except Exception:
            logs.exception("Could not remove a saved collection from its menu")

    def _unsave_collection(self, cid):
        """A collection off his list, with the undo offer a title gets."""
        from helpers import film_collections as fc
        from helpers.widgets import show_toast, show_undo_toast
        place = fc.unsave(cid)
        if place is None:
            show_toast(self.window(), "Could Not Remove That")
            return
        name = fc.short_name((fc.get(cid) or {}).get("name")) or "that"

        def undo():
            if not fc.resave(cid, *place):
                return "Could Not Restore That"
            return f"Restored '{name}'"

        show_undo_toast(self, f"Removed '{name}' From Saved - Click to Undo", undo)

    def _remove_saved(self, found, redraw=True):
        """The menu's Remove: one saved title out of the library, with the
        details page's own undo offer rather than a question - one row, put
        back where it was by a click on the toast."""
        try:
            from helpers import changes, history, storage
            from helpers.widgets import show_toast, show_undo_toast
            from windows import details
            data_file, index, removed = details.remove_from_library(dict(found))
            if removed is None:
                if data_file is None:
                    show_toast(self.window(), "Could Not Remove That")
                return
            title = removed.get("title") or "that"

            def undo(record=removed, at=index, name=data_file):
                try:
                    rows = storage.load(name, [])
                    if not any(r.get("id") == record.get("id") for r in rows):
                        rows.insert(min(at, len(rows)), record)
                        storage.save(name, rows)
                    history.link_entry(record)
                    changes.bump()
                except Exception:
                    logs.exception("Saved: could not put a removed title back")
                    return "Could Not Restore That"
                return f"Restored '{record.get('title') or 'that'}'"

            show_undo_toast(self, f"Removed '{title}' From Saved - Click to Undo", undo)
            # Not under a Save button: a catalogue or a banner keeps its
            # place, and changes.bump moves its marks.
            if redraw:
                self.reload()
        except Exception:
            logs.exception("Could not remove a saved entry from its menu")

    def _forget_one(self, body):
        """One title dropped out of History, from its right-click menu.

        The owner, 4 September 2026: "make when I right click on any item
        in the history show a Remove from History button ... and make it
        remove it from history immediately!"

        No confirmation, unlike Clear: one row is undoable by opening the
        title again, and a question in front of a single deletion is what
        he was asking to be rid of. The page has already taken the row
        off screen (app.js histMenu) - this is only the write, and
        `reload` is deliberately *not* called: redrawing here would take
        the list back to the top of a page he is part-way down.
        """
        key = str(body.get("key") or "").strip()
        if not key:
            return
        try:
            from helpers import history
            from helpers.widgets import show_toast
            if history.forget(key):
                self._data_stamp_at = self._data_stamp()   # not a redraw
                show_toast(self.window(), "Removed From History")
            else:
                # Said, not swallowed: the page has already taken the row
                # off screen, and a key History does not hold is how the
                # removed rows came back (11 December 2026).
                logs.info(f"History: nothing to remove for key {key!r} "
                          f"({body.get('title')!r})")
                show_toast(self.window(), "Could Not Remove That")
                self.reload()
        except Exception:
            logs.exception("Could not forget a history row")

    # What each forwarded name is, as Qt. Sent to the window as a real
    # key event rather than each being wired to the method it happens to
    # call today: main.keyPressEvent is where the app's keyboard is
    # defined - Escape leaves the search field before it leaves full
    # screen - and a second copy
    # of that here would be wrong the first time either changed.
    _AS_QT = {
        "F11": (Qt.Key.Key_F11, Qt.KeyboardModifier.NoModifier),
        "Escape": (Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
        "Ctrl+F": (Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier),
        "Ctrl+N": (Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier),
        "Ctrl+Z": (Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier),
        "Ctrl+Y": (Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier),
        "Ctrl+,": (Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier),
        "Alt+Left": (Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier),
        "Alt+Right": (Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier),
    }
    # No Ctrl+1-9 any more (removed at the owner's word, 19 October 2026 -
    # main.keyPressEvent has the note).

    def _app_key(self, name):
        """A key the window owns, forwarded out of the page.

        The web view holds the keyboard while it has focus, so these
        never reached Qt on their own - see webview2_host._accelerator.
        """
        window = self.window()
        if window is None:
            return
        combo = self._AS_QT.get(name)
        # One line per app key out of a page - they are rare, and when
        # one of them does not reach the window this is where the trail
        # stops. Written before the send, so a raise below is visible as
        # a line with no effect rather than as silence.
        logs.info(f"web page key: {name!r} from {self.ROUTE} -> "
                  f"{'the window' if combo else 'nothing (not an app key)'}")
        if combo is None:
            return
        key, modifier = combo
        try:
            # Straight to the window, not posted to whatever has focus:
            # focus is inside the web view, which is exactly why the key
            # had to be forwarded in the first place.
            event = QKeyEvent(QEvent.Type.KeyPress, int(key), modifier)
            QApplication.sendEvent(window, event)
        except Exception:
            logs.exception("Forwarding a key from a web page failed")

    def _leave_search(self):
        """A press on the page leaves the title bar's search field.

        **The owner, 4 September 2026:** *"the global search box, when I
        click anywhere outside it make it leave the search box"*. The
        panel's own filter handles a press on a Qt widget, by way of the
        field's focus (global_search_visual_patch._AnchorFilter) - but a
        page is a WebView2 native child, and Windows hands it the click
        without Qt ever hearing about it, so nothing there moves Qt's
        focus at all. The page therefore says so itself: app.js sends
        `pagepress` on any press that is not on a card.

        Nothing happens unless a panel is actually open, so an ordinary
        click on a page costs one dictionary lookup.
        """
        window = self.window()
        if window is None:
            return
        panel = getattr(window, "_search_panel", None)
        if panel is not None:
            try:
                from helpers import global_search_list_polish_patch as polish
                polish._exit_search_field(panel)
                return
            except Exception:
                try:
                    panel.close()
                except RuntimeError:
                    pass
                return
        # **And with no panel there is still a field to leave.** The
        # owner, 4 September 2026: "the search bar exit only when I click
        # on the upper bar of the app, make it exit when I click anywhere
        # in the whole app in any page!!!". A panel exists only while
        # something is typed, so this returned early for an empty field -
        # and a page is a WebView2 native child, so the application
        # filter that handles the Qt side never sees the press either.
        # The two halves together are why the title bar was the only
        # place that worked.
        try:
            bar = getattr(window, "title_bar", None) or getattr(window, "_title_bar", None)
            field = getattr(bar, "search", None) if bar is not None else None
            if field is None:
                # Whatever the bar is called on this window, the field is
                # the one QLineEdit named TopSearch (window_chrome).
                from PyQt6.QtWidgets import QLineEdit
                for candidate in window.findChildren(QLineEdit):
                    if candidate.objectName() == "TopSearch":
                        field = candidate
                        break
            if field is not None and (field.hasFocus() or field.text()):
                field.clear()
                field.clearFocus()
        except (RuntimeError, AttributeError, ImportError):
            pass

    def _run(self, action):
        try:
            action()
        except Exception:
            logs.exception("Acting on a web page click failed")

    def _open_overlay(self, entry):
        from windows import details
        view = self.view
        try:
            # Built and shown with this page's view still on top of it,
            # then swapped in one step - see cover_with, which is why the
            # view no longer goes down first. This page is rebuilt while
            # the overlay opens, and the rebuilt one's view stays hidden
            # until it has loaded and asks overlay_open() before it shows.
            page = details.open_details(self.app, entry, register=False)
            cover_with(view, page)
            # Registered app-wide, not on this instance: this page is
            # about to be rebuilt, and the rebuilt one has to know. After
            # the swap, because this hides every live view at once.
            overlay_opened(page)
        except Exception:
            logs.exception("Opening a title from a web page failed")
            try:
                view.suppress(False)
            except RuntimeError:
                pass



def _covered(page) -> bool:
    """Is anything sitting over `page` right now?

    Walks the widgets that overlays are opened into - the window's
    overlay host, which is the central widget - and answers yes if any
    visible one that is not this page (nor an ancestor of it) overlaps
    it. That is precisely the condition under which the page's native
    child must not paint, and it is true whether the thing on top is the
    details page, the reader, the player or a dialog.
    """
    window = page.window()
    if window is None:
        return False
    # **Both hosts, not just the overlay one.** The details page opens
    # into overlay_host; the player and the reader take immersive_host,
    # which is the whole window including the app's own bar (see
    # main.immersive_host). Walking only the first meant the one overlay
    # that covers everything was the one this could not see.
    hosts = []
    for name in ("overlay_host", "immersive_host"):
        getter = getattr(window, name, None)
        if callable(getter):
            found = getter()
            if found is not None and found not in hosts:
                hosts.append(found)
    if not hosts and hasattr(window, "centralWidget"):
        central = window.centralWidget()
        if central is not None:
            hosts.append(central)
    if not hosts:
        return False

    mine = set()
    walker = page
    while walker is not None:
        mine.add(id(walker))
        walker = walker.parentWidget()

    rect = page.rect()
    if rect.isEmpty():
        return False
    for host in hosts:
        try:
            area = rect.translated(page.mapTo(host, rect.topLeft()))
        except (RuntimeError, TypeError):
            continue
        for child in host.children():
            if not isinstance(child, QWidget) or id(child) in mine:
                continue
            if not child.isVisible():
                continue
            # **Most of the page, not a sliver.** An overlay covers this
            # page whole; the sidebar merely *overlaps* it for a few
            # frames of a fold, while the page still holds its old width
            # and the rail has already grown. Treating that as "covered"
            # suppressed the view mid-animation and the page went black
            # until the fold landed - the owner's "when I unfold the
            # sidebar the page goes totally black for a moment".
            hit = child.geometry().intersected(area)
            if hit.width() * hit.height() >= area.width() * area.height() * 0.6:
                return True
    return False

READING_MEDIA = ("manga", "manhwa", "manhua", "other", "novel", "comic")


def _place_index(backend, entry_id, items):
    """`(index, on_newest)` from where the reader last stopped, or None.

    **A chapter left half-way is reopened, a finished one is not.** The
    owner, 18 October 2026: "make sure it takes me to the exact place I
    stopped in the ch not the next one! and if I finished the ch make
    sure that it takes me to the next ch". A chapter re-read from an older
    mark is left half-way with no mark to say so, so the reader's place
    decides (web/backend.reading_place): `done` is set once the
    chapter's end came on screen. Not done -> that chapter (the reader
    scrolls back to the page and the spot itself); done -> the one after
    it, which is the lower index, the list running newest first. None
    when there is no place or its chapter is not in this list."""
    try:
        place = backend.reading_place(entry_id) or {}
    except Exception:
        return None
    key = str(place.get("key") or "")
    if not key:
        return None
    at = next((item.get("i") for item in items if item.get("key") == key), None)
    if at is None:
        return None
    if not place.get("done"):
        return at, False
    if at - 1 >= 0:
        return at - 1, False
    return at, True             # finished the newest: check the site


def _next_chapter_index(entry, with_newest=False):
    """Where "continue" should open a reading entry, or None.

    **The chapter list runs newest first** - measured on the owner's
    Kingdom, index 0 is chapter 886 and index 380 is chapter 1 - so the
    chapter *after* the furthest one he has read is at a *lower* index.
    Nothing read at all opens the oldest, which is where a series starts.

    `with_newest` answers `(index, on_newest)` instead: whether the
    furthest chapter read is the newest this list holds, which is the one
    case where the list on disk can be wrong about where to go next.
    """
    try:
        from web import backend
        from windows import web_reader
        # The reader's own resolution, not `entry["id"]`: a Discover or
        # catalogue card for an unsaved title carries no id, and Continue
        # on it answered None here (measured 2 September 2026) while the
        # same entry read fine once the reader registered it.
        entry_id = web_reader._entry_id_for(entry)
        items = backend.chapters(entry_id).get("items") or []
        index, on_newest = None, False
        placed = _place_index(backend, entry_id, items)
        if placed is not None:
            index, on_newest = placed
        elif items:
            marks = set(backend.read_state(entry_id).get("watched") or [])
            read_at = [item["i"] for item in items if item.get("key") in marks]
            if not read_at:
                index = len(items) - 1
            else:
                following = min(read_at) - 1
                on_newest = following < 0
                # Already on the newest: re-open it rather than refusing.
                index = following if following >= 0 else min(read_at)
    except Exception:
        logs.exception("Working out the next chapter failed")
        index, on_newest = None, False
    return (index, on_newest) if with_newest else index


# **Resume on the newest chapter asks the site first.** The owner, 1
# October 2026: "when I press resume button on the cards in main page, it
# does not refresh and check if there is a new ch uploaded, it plays the
# last ch I watched ... ONLY when I enter the ch list page it checks".
# The ring read only the list on disk (backend.chapters: fresh cache, then
# any age), and nothing on that path ever asked a site - the details page
# is what refreshes the list. Measured on a copy of his data: Kingdom
# (WAN) read to 888 with 889 on 3asq; six of his eight lists were 96-623
# hours old, five of them 2-4 chapters behind the site.
#
# Only the newest-chapter case can be answered wrongly - anywhere else
# the next chapter is already in the list, and new ones only add to its
# head - so only that case pays for a request: 0.61-3.97s live over his
# eight titles (One Piece's 511-chapter page the slowest), with a toast
# up at once (rule 7). The same list_chapters call and deadline as the
# details page, so what lands on disk is what the list page would store,
# and the reader's indices read the refreshed list. A list read off the
# site in the last RECHECK_GAP_S - the details page just open, say - is
# trusted as it is.
RECHECK_GAP_S = 120
_checking = set()


class _ChapterCheck(QObject):
    done = pyqtSignal(object)


def _check_chapters_job(signals, entry):
    """The site's chapter list, into the shared cache. Never raises."""
    found = None
    started = time.perf_counter()
    try:
        from helpers import chapter_source, net
        from windows import details
        found = chapter_source.list_chapters(
            entry, deadline=net.deadline_in(details.CHAPTER_LIST_TIMEOUT),
            refresh=True) or []
    except Exception:
        logs.exception("Checking for new chapters failed")
    logs.info(f"resume chapter check: title={entry.get('title')!r} "
              f"ms={int((time.perf_counter() - started) * 1000)} "
              f"found={len(found) if found is not None else 'failed'}")
    try:
        signals.done.emit(found)
    except RuntimeError:
        pass            # the window went first - nothing left to open


def _open_next_chapter(page, window, entry):
    """The reader on the next chapter, or False when it could not open."""
    index = _next_chapter_index(entry)
    if index is None:
        return False
    from windows import web_reader
    return (web_reader.available()
            and web_reader.open_reader(window, entry, index) is not None)


def _continue(page, entry):
    """Resume. For reading that means the *next chapter*, opened.

    The owner, 1 September 2026: "when I press continue or the resume btn
    on the reading make it takes me to the next ch directly, not the ch
    list". open_tracker_entry lands on the list for a reading entry, so
    the reader is opened here instead and that call is the fallback.
    """
    medium = str(entry.get("type") or "").strip().lower()
    if medium in READING_MEDIA:
        window = page.window()
        _index, on_newest = _next_chapter_index(entry, with_newest=True)
        if on_newest and _stale_for_resume(entry):
            _check_then_continue(page, window, entry)
            return
        if _open_next_chapter(page, window, entry):
            return
    _continue_fallback(page, entry)


def _stale_for_resume(entry):
    try:
        from helpers import chapter_source
        at = chapter_source.listed_at(entry)
    except Exception:
        at = None
    return not at or time.time() - at > RECHECK_GAP_S


def _continue_fallback(page, entry):
    from windows.tracker import open_tracker_entry
    if not open_tracker_entry(page, entry, resume=True):
        logs.info(f"nothing to resume for {entry.get('title')!r}")


def _check_then_continue(page, window, entry):
    """Ask the site for the list, then open whatever is next on it."""
    from helpers import lookup_pool
    from helpers.widgets import finish_toast, show_toast
    key = str(entry.get("id") or entry.get("url") or entry.get("title") or "")
    if key in _checking:
        return          # a second press while the first is still asking
    _checking.add(key)
    toast = show_toast(window, "Checking for New Chapters...", duration_ms=None)
    signals = _ChapterCheck(window)

    def landed(found):
        _checking.discard(key)
        signals.deleteLater()
        # Not an index comparison: a new chapter lands at index 0 and
        # pushes the one he read to 1, so "next" is 0 before and after.
        index, still_newest = _next_chapter_index(entry, with_newest=True)
        fresh = bool(found) and index is not None and not still_newest
        finish_toast(toast, window,
                     "New Chapter Found" if fresh else "No New Chapters",
                     duration_ms=1600)
        try:
            if _open_next_chapter(page, window, entry):
                return
        except Exception:
            logs.exception("Opening the next chapter failed")
        if not sip.isdeleted(page):
            _continue_fallback(page, entry)

    signals.done.connect(landed)
    lookup_pool.submit_watched(_check_chapters_job, signals, dict(entry))


def _launch_game(entry):
    from helpers import game_launch
    game_launch.run(entry)


def _open_links(parent, entry):
    from windows import link_grid
    link_grid.open_link_entry(parent, entry)


def _transient(body):
    """A card that is not in the library, as an entry.

    **Carrying its picture.** The owner, 3 September 2026: "when I press
    on a card on the genre and cast pages, it shows me the ep list
    correctly but the bg image and the logo are not loading." This used
    to hardcode `cover_url: ""`, and the details page's ground is a blur
    of the entry's own cover (details._seed_backdrop_from_cover walks
    cover_path, then cover_url/poster) - so every title opened from a
    catalogue, a genre or a cast page opened on flat black. The card the
    user clicked had already downloaded that very file; `poster` is now
    the picture's real address rather than this server's proxy token,
    which is what helpers/images' cache is keyed by (web/server._row).
    """
    art = str((body or {}).get("poster") or "")
    titles = (body or {}).get("titles") or []
    return {"title": str((body or {}).get("title") or ""),
            "type": str((body or {}).get("type") or "Series"),
            "url": str((body or {}).get("url") or ""),
            "imdb_id": str((body or {}).get("imdb") or ""),
            # A schedule row's other names, for the id lookup.
            "alt_titles": [str(t) for t in titles if t] if isinstance(titles, list) else [],
            "cover_url": art if art.startswith("http") else "",
            "cover_path": "" if art.startswith("http") else art}


def _find_in(name, entry_id, title):
    """One entry from one file, by id and then by name."""
    wanted = title.strip().lower()
    rows = [r for r in storage.load(name, []) if isinstance(r, dict)]
    for row in rows:
        if entry_id and str(row.get("id") or "") == entry_id:
            return row
    for row in rows:
        if wanted and str(row.get("title") or row.get("name")
                          or "").strip().lower() == wanted:
            return row
    return None


def entry_side(kind) -> str:
    """'read', 'watch', or '' for a type this app does not file."""
    kind = str(kind or "").strip().lower()
    if kind in READING_MEDIA:
        return "read"
    if kind in ("anime", "series", "movie", "movies"):
        return "watch"
    return ""


def _page_address(url) -> str:
    """A series page's address with what does not name it removed."""
    text = str(url or "").strip().lower()
    return re.sub(r"^https?://(www\.)?", "", text).rstrip("/")


def _find(entry_id, title, kind="", imdb="", url=""):
    """The saved entry behind a clicked card: by id, then by IMDb id,
    then by title.

    **A reading card opens the site it names.** The owner, 5 November 2026:
    "why is the black clover manga only showing few chapters???? in the
    Mangadar site it has 392!!!!!". His History holds Black Clover at
    3asq, whose listing is 18 chapters; a reading row has no IMDb id, so
    every Black Clover card matched that row by title, MangaDar's (399)
    included, and his log read `chapter list: host=3asq.online found=18`.
    A different address is another place to read it, so the card is left to
    open as itself. His marks are kept by title (history.title_key) and
    follow him there.

    **A title match never crosses an IMDb id or a film/series line.**
    The owner, 2 October 2026: *"when I tried to watch series what women
    want, it shows me the movie and in my friends device the movie
    showed him the series ep"*. Three series and eight films carry that
    name; Series and Movie are both the Watch side, so the side rule
    below let a click on the series match the 2000 film in his history
    by its title alone, and the reverse on his friend's. Harnessed
    (scratch `h_find.py`): with the film in history every one of four
    clicks - series tt7848370, film tt0207201, series tt0375497, a
    series card with no id - opened the film, and with the series there
    every one opened the series. The card carries its IMDb id, so a row
    with a different one is another work, and a Movie card never takes a
    series row or the reverse.

    **A title only matches on its own side of the Watch/Read split.**
    Measured 3 September 2026 on the owner's data: the search page's
    Reading row carried the 3asq manga "Kingdom" (no id, type Manga),
    and clicking it opened the *anime* Kingdom's details page - Season
    6, cast, Continue Watching - because history.json holds the anime
    under the same title and this matched the first "kingdom" it saw.
    `kind` is the clicked card's own type; a reading card cannot resolve
    to a video row or the reverse. A card with no type keeps the old
    any-side match, since nothing better is known about it.
    """
    wanted = title.strip().lower()
    side = entry_side(kind)
    imdb = str(imdb or "").strip()
    film = str(kind or "").strip().lower() in ("movie", "movies")
    address = _page_address(url) if side == "read" else ""

    def agrees(row):
        other = entry_side(row.get("type"))
        if side and other and other != side:
            return False
        theirs_at = _page_address(row.get("url"))
        if address and theirs_at and theirs_at != address:
            return False
        theirs = str(row.get("imdb_id") or "").strip()
        if imdb and theirs and theirs != imdb:
            return False
        row_kind = str(row.get("type") or "").strip().lower()
        if kind and row_kind and side == "watch" \
                and film != (row_kind in ("movie", "movies")):
            return False
        return True

    files = ("tracker.json", "series.json", "games.json")
    if imdb:
        for name in files + ("history.json",):
            for row in storage.load(name, []):
                if isinstance(row, dict) and \
                        str(row.get("imdb_id") or "").strip() == imdb:
                    return row
    for name in files:
        rows = storage.load(name, [])
        for row in rows:
            if isinstance(row, dict) and entry_id \
                    and str(row.get("id") or "") == entry_id:
                return row
        if wanted:
            for row in rows:
                if isinstance(row, dict) and agrees(row) and \
                        str(row.get("title") or "").strip().lower() == wanted:
                    return row
    # A history row is a real entry for the details page's purposes - it
    # carries title, type, url and imdb_id - and is what a Watching card
    # points at when the show was never saved.
    for row in storage.load("history.json", []):
        if not isinstance(row, dict):
            continue
        if entry_id and str(row.get("entry_id") or "") == entry_id:
            return row
        if wanted and agrees(row) and \
                str(row.get("title") or "").strip().lower() == wanted:
            return row
    return None


class WebHomePage(_WebPage):
    ROUTE = "home"


class _WebShelfPage(_WebPage):
    """Games, Apps or Websites, drawn by the page and acted on by Qt."""

    SHELF = "games"

    def _qt_shelf(self):
        """The real Qt page for this shelf, built on first use.

        Not built with the web page: GamesPage's constructor migrates
        records and backfills icons and launch commands, which is work
        nobody asked for on a visit that only scrolls.

        **Built, never shown.** The owner, 3 September 2026, with a
        screenshot: *"in the games, apps and websites pages, when I
        click right click on the cards or click refresh or any button in
        the page, the page becomes like duplicated"* - and it was
        literally two pages. This used to `show()` the Qt page under the
        view so its dialogs would land where the Qt page's do, and the
        web view is a native child that only covers `self.rect()` minus
        `_reserved_top()`: in full screen that leaves a strip at the top
        where the Qt page's own header - its "Games" title, its Sort
        row, its refresh and + buttons - painted above the web page's
        identical header. One right-click was enough to build it, and it
        then stayed for the life of the page.
        
        Nothing needs it visible. A QMenu pops at a screen point, a
        modal dialog centres on the window, and a toast is raised on
        `self.window()` - none of them read the parent's visibility. So
        it is parented here (for ownership and for `window()` to
        resolve) and left hidden.
        """
        page = getattr(self, "_qt_page", None)
        if page is not None:
            return page
        # Each lives in its own module - link_grid holds the shared
        # base, not the three pages.
        from windows.apps import AppsPage
        from windows.games import GamesPage
        from windows.comics import ComicsPage
        from windows.websites import WebsitesPage
        builders = {"games": GamesPage, "apps": AppsPage,
                    "websites": WebsitesPage, "comicsites": ComicsPage}
        builder = builders.get(self.SHELF)
        if builder is None:
            return None
        try:
            # **Parented to the window, not to this page.** The owner,
            # 3 September 2026: "the games page shifts when pressing
            # buttons or right click on the cards (only happened once
            # with me then never again)". Building a full Qt page as a
            # child of this one - even hidden - puts a widget with its
            # own layout inside the widget the WebView2 is sized
            # against, and the geometry pass that follows is what moves
            # the view. The window is the right owner anyway: nothing
            # about this page is drawn, only its dialogs and its menu,
            # and both of those resolve their position from the window.
            page = builder(self.app)
            page.setParent(self.window())
            page.hide()          # see the docstring: never shown
        except Exception:
            logs.exception(f"Building the Qt {self.SHELF} page failed")
            return None
        self._qt_page = page
        return page

    def _entries(self):
        return _rows_for(self.SHELF)

    def _entry(self, entry_id):
        for row in self._entries():
            if str(row.get("id") or "") == str(entry_id):
                return row
        return None

    # **No reload of its own.** The owner, 4 September 2026: "in the
    # games app and webs pages when I remove item make it removed
    # immediately not when I switch pages then come back, also when I
    # refresh the games and it added new games make them show
    # immediately".
    #
    # This class carried an override that did `show_url(<the url the
    # view is already on>)` - which is the exact same-document
    # navigation the base class's own docstring records as the bug it
    # was written to fix: a URL identical to the current one, fragment
    # included, fires no hashchange, so app.js's router never runs and
    # the document keeps every card it had. So a delete, an add or an
    # import wrote the file, this "reloaded", and nothing changed until
    # the route moved - "when I switch pages then come back", to the
    # word. The base sends `{"redraw": 1}` instead, which app.js answers
    # by re-drawing the current route, and it keeps the scroll.

    def _from_page(self, body):
        if not isinstance(body, dict):
            return
        action = body.get("action")
        if action in ("add", "import", "menu", "delete", "reorder"):
            self._shelf_action(action, body)
            return
        if action == "sort":
            # The sort picked on this shelf, kept for its next visit -
            # app_settings.get_shelf_sort. Not reloaded: the page has
            # already redrawn itself in the new order.
            sort = str(body.get("sort") or "")
            if sort:
                try:
                    from helpers import app_settings
                    app_settings.set_shelf_sort(self.SHELF, sort)
                except Exception:
                    logs.exception("Saving a shelf's sort failed")
            return
        super()._from_page(body)

    def _shelf_action(self, action, body):
        try:
            if action == "reorder":
                # **Back at his word, 4 September 2026:** "in the games,
                # apps and webs pages allow dragging the cards to sort
                # them, and make the sort type auto change to custom
                # order like in the Qt before!!". Removed earlier the
                # same day and restored with the sort switch the page
                # now makes on the drop (app.js shelfCard).
                #
                # The only shelf action that needs no dialog: storage
                # owns the move, and move_entry re-reads and writes the
                # file itself.
                from helpers import storage
                name = _SHELF_FILES.get(self.SHELF)
                if name and storage.move_entry(name, body.get("moved"),
                                               body.get("target")):
                    self.reload()
                return
            page = self._qt_shelf()
            if page is None:
                return
            if action == "add":
                opener = (getattr(page, "_add_game", None)
                          or getattr(page, "_open_add_form", None))
                if callable(opener):
                    opener()
            elif action == "import":
                opener = getattr(page, "_import_from_launchers", None)
                if callable(opener):
                    opener()
            elif action == "menu":
                entry = self._entry(body.get("id"))
                if entry is not None:
                    self._open_menu(page, entry, body)
            elif action == "delete":
                ids = [str(i) for i in (body.get("ids") or []) if i]
                if ids:
                    # The page's own batch delete: one question, one undo
                    # offer, and the removals applied to a fresh read.
                    page._selected_ids = set(ids)
                    page._delete_selected()
            # Whatever it did, the file may have changed under the page.
            QTimer.singleShot(400, self.reload)
        except Exception:
            logs.exception(f"A {self.SHELF} action failed")

    def _open_menu(self, page, entry, body):
        """The card's right-click menu, at the pointer.

        The Qt menu wants an object with `globalPosition()` - games.py
        already carries that shim for its virtual grid and says why: the
        business logic must not learn which renderer it is being called
        from. The page's coordinates are its own, so they are offset by
        where this page sits, never mapToGlobal (.claude/rules/ui.md).
        """
        from PyQt6.QtCore import QPointF
        window = self.window()
        here = self.mapTo(window, self.rect().topLeft())
        frame = window.geometry()
        point = QPointF(frame.x() + here.x() + float(body.get("x") or 0),
                        frame.y() + here.y() + float(body.get("y") or 0))

        class _Where:
            def globalPosition(self):
                return point

        opener = getattr(page, "_show_context_menu", None)
        if callable(opener):
            opener(_Where(), entry)


_SHELF_FILES = {"games": "games.json", "apps": "apps.json",
                "websites": "websites.json", "comicsites": "comics.json"}


def _rows_for(shelf):
    name = _SHELF_FILES.get(shelf)
    if not name:
        return []
    try:
        return storage.load(name, [])
    except Exception:
        return []


class WebGamesPage(_WebShelfPage):
    ROUTE = "games"
    SHELF = "games"
    _WATCHED_FILES = ("games.json",)
    _WATCH_DATA_ROUTES = ("games",)


class WebAppsPage(_WebShelfPage):
    ROUTE = "apps"
    SHELF = "apps"
    _WATCHED_FILES = ("apps.json",)
    _WATCH_DATA_ROUTES = ("apps",)


class WebSitesPage(_WebShelfPage):
    ROUTE = "websites"
    SHELF = "websites"
    _WATCHED_FILES = ("websites.json",)
    _WATCH_DATA_ROUTES = ("websites",)


class WebComicsPage(_WebShelfPage):
    """The comics to read (helpers/comic_sources), and on its second tab the
    shelf of links to comics sites (helpers/comic_sites)."""

    ROUTE = "comics"
    SHELF = "comicsites"
    _WATCHED_FILES = ("comics.json",)
    _WATCH_DATA_ROUTES = ("comicsites",)


class WebDownloadsPage(_WebPage):
    """The queue. Every button is the queue's own function, called here.

    No Qt page behind this one: helpers/downloads is the whole of what
    DownloadsPage's buttons call, and unlike the shelves none of it opens
    a dialog or offers an undo - a cancelled download cannot be
    un-cancelled, which is why that page asks nothing either.
    """

    ROUTE = "downloads"

    def _from_page(self, body):
        if isinstance(body, dict) and body.get("action") == "dl":
            self._queue_action(str(body.get("do") or ""),
                               str(body.get("id") or ""))
            return
        super()._from_page(body)

    def _queue_action(self, what, job_id):
        try:
            from helpers import downloads as queue
            if what == "pause" and job_id:
                queue.pause(job_id)
            elif what == "resume" and job_id:
                queue.resume(job_id)
            elif what == "cancel" and job_id:
                queue.cancel(job_id)
            elif what == "pause_all":
                queue.pause_all()
            elif what == "resume_all":
                queue.resume_all()
            elif what == "cancel_all":
                from helpers.widgets import confirm
                if confirm(self.window(), "Cancel All Downloads",
                           "Stop every download that is queued, running or "
                           "paused? Finished ones are kept.", danger=True):
                    queue.cancel_all()
            elif what == "clear":
                queue.clear_finished()
            elif what == "folder":
                self._pick_folder()
        except Exception:
            logs.exception("A downloads action failed")

    def _pick_folder(self):
        """Where finished files go - the page's own picker, not Qt's.

        downloads_page.choose_folder both asks and remembers, and it
        passes DontUseNativeDialog, which that module is explicit is "not
        a style choice - it is the fix for the app freezing here".
        """
        try:
            from windows import downloads_page
            if downloads_page.choose_folder(self.window()):
                self.reload()
        except Exception:
            logs.exception("Choosing a download folder failed")

    def reload(self):
        try:
            self.view.show_url(f"{base_url()}?embed=1#{self.ROUTE}")
        except RuntimeError:
            pass


class WebTrackerPage(_WebPage):
    """One of the six catalogue pages, on WebView2.

    nav_config.NAV_GROUPS routes these as `series:cat_movies` and the
    like, so main._apply_route_section hands the section here and the
    view is pointed at that medium. The page half only decides which
    medium the row lands on before a section arrives.
    """

    SECTION_ROUTES = {
        "cat_movies": "movies", "cat_series": "series", "cat_anime": "anime",
        "cat_manga": "manga", "cat_manhwa": "manhwa", "cat_manhua": "manhua",
        "cat_novels": "novels",
        # The window's bar opens these three (main.open_section). Without
        # them set_active_section returned early and left the page on its
        # own ROUTE, which is why every one of them showed Series.
        "saved": "saved", "history": "history", "schedule": "schedule",
    }

    def set_active_section(self, section):
        route = self.SECTION_ROUTES.get(str(section or ""), "")
        if not route:
            return
        # **Already there is not a navigation.** main._show_page hands
        # the route in before this page is built (web_pages.start_at),
        # so the view is loading the right route by the time this is
        # called and there is nothing to re-aim.
        #
        # **This is a simplification, not a measured speed-up, and the
        # measurement said so.** The theory it was written for was that
        # Movies, Anime, Manhwa and Manhua each paid a second document
        # load (the class default first, then their own) while Series
        # and Manga paid one - two of those four being the pages the
        # owner called delayed. A control run of the source tree with
        # the handoff switched off, counting the page's own render line
        # (app.js sayRender), showed **one render per arrival either
        # way**: navigating a view to the URL it is already on is a
        # same-document navigation, so the old shape's second Navigate
        # fired no hashchange and drew nothing. The redundant call is
        # gone and the view is now pointed at the right route from its
        # first byte, which is worth having on its own - but it is not
        # what he is seeing.
        #
        # A later return to the same section from a *different* one
        # still navigates, because ROUTE tracks where the view is.
        if route == self.ROUTE:
            return
        self.ROUTE = route
        self.view.show_url(f"{base_url()}?embed=1#{route}")

    def sweep_from(self, direction):
        """A section change on this page sweeps in the dock's direction
        (app.js `m.sweep`). Told before set_active_section navigates, so the
        hint is usually waiting when the route draws; the page also handles
        it landing just after."""
        try:
            self.view.tell({"sweep": 1 if int(direction) > 0 else -1})
        except Exception:
            pass


class WebWatchPage(WebTrackerPage):
    ROUTE = "series"


class WebReadPage(WebTrackerPage):
    ROUTE = "manga"


class WebDiscoverPage(_WebPage):
    ROUTE = "discover"

    def start_search(self, query):
        """Show `query`'s results here.

        main._search_in_discover navigates to Discover and then calls
        this; a page without it left the user on the ordinary Discover
        with no results, which is what pressing Enter did.
        """
        text = str(query or "").strip()
        if not text:
            return
        import urllib.parse
        route = "search/" + urllib.parse.quote(text, safe="")
        self._searching = True
        self.view.show_url(f"{base_url()}?embed=1#{route}")

    def back_within(self) -> bool:
        """Back from a search lands on Discover, not on the page before
        it. The results are a route inside this page's own view, so the
        window's history back stepped over them to wherever he had come
        from - the Series page, in his report of 7 September 2026 ("when
        I go back from the search page it takes me to series page!!").
        main.navigate_back asks the page first; True means handled."""
        if not getattr(self, "_searching", False):
            return False
        self._searching = False
        try:
            self.view.show_url(f"{base_url()}?embed=1#discover")
        except Exception:
            return False
        return True
