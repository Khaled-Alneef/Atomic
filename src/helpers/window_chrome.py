"""The window's own top bar: Back, one search field, and the window
buttons - in the strip Windows used to draw its caption into.

The owner's ask, 25 August 2026: *"make sure that there is no upper bar
like in img 2, make it like img 3"* - img 2 being Windows' native
"Atomic" caption, img 3 an in-app bar - *"do not add 'Harbor'"*.

## The route not taken, and what it cost

The better-looking option is to keep the native frame and only stop
Windows *drawing* the caption: answer **WM_NCCALCSIZE** with the rect
unchanged, and **WM_NCHITTEST** with HTCAPTION over the bar. That keeps
edge-resize, Aero Snap, Snap Layouts and the maximise animation native,
and it is what a C++ app would do.

It was built, and it is not here, because PyQt6 could not carry it. An
overridden `nativeEvent` answering those messages killed the process
while the window was being realised - no traceback, nothing in the log,
no usable exit code, because the fault lands below the level
faulthandler reports from. Narrowed as far as it goes, 25 August 2026:
every construct is fine *in isolation* in six lines of bare Qt (reading
the MSG, answering WM_NCCALCSIZE with `(True, 0)`, answering
WM_NCHITTEST with a hit code); a control with the handler inert built
the window every time; and a message trace showed the fault arriving
*after* the handler had returned cleanly - on PyQt6's side of the call,
not in this file.

One real PyQt6 trap fell out of that dig and is worth keeping even
though the code that found it is gone: **an override must never
`return super().nativeEvent(...)`**. PyQt6 types the result as
`sip.voidptr`, and handing the base class's own tuple back to C++ is an
access violation - reproduced in bare Qt, where an override returning
`(False, 0)` (what the default answers anyway) is fine and one
delegating upward is not.

So this uses Qt's own frameless support, which is what
`widgets._FramelessShell` already does for every dialog in the app:

- `Qt.FramelessWindowHint`, so Windows draws nothing;
- `startSystemMove()` from the bar, which is a *native* drag, so
  Windows is doing the dragging rather than a mouseMoveEvent adding up
  deltas. **That alone is not enough for snapping** - see
  `make_frameless`, which puts back the two style bits Windows checks
  before it will snap a window at all;
- `startSystemResize(edges)` from the perimeter, likewise native, with
  the real resize cursors.

What is genuinely lost: the Snap Layouts flyout that hovering a *native*
maximise button pops, and the frame's drop shadow.

## Why the resize filter is application-wide

Presses on the window's perimeter land on whichever child covers it -
the sidebar down the left, a page on the right and bottom - so a filter
installed on the window alone never sees them. `_MouseNavFilter` in
main.py is app-wide for the same reason and records why it has to be.
This one copies its shape, including one `event.type()` test as the very
first line: main.py also records what an app-wide filter costs when it
asks more than that (13,172 calls across six sidebar folds).
"""

import ctypes
import math
import sys
import time

from PyQt6.QtCore import (QEvent, QObject, QPoint, QPointF, QRect, QRectF,
                          QSize, Qt, QTimer)
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtGui import (QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap,
                         QRegion)
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)

from . import images, logs, rail_anim, theme
from .widgets import SmoothTween, search_field, use_hover_cursor

WINDOWS = sys.platform == "win32"

# ---- The bar's own metrics ----------------------------------------------
# 48px: tall enough for a 34px field with air above and below, short
# enough that it does not read as a second header over a page that has
# one of its own. Windows' caption is 32 at 100% - this is the app's
# bar, not an imitation of that one.
BAR_HEIGHT = theme.TITLE_BAR_HEIGHT

# **The three window buttons are discs**, 28 August 2026 (see
# _window_button). Their diameter and the gap between them, and the flat
# circle each rests on - SURFACE rather than SURFACE_HOVER, which is
# what the *hover* lifts them to, so the two states are a step apart.
WINDOW_BUTTON_SIZE = 34
WINDOW_BUTTON_GAP = 8
WINDOW_BUTTON_FILL = theme.SURFACE

# **The maximise and restore marks are drawn, not typed**, 28 August
# 2026. Segoe's ChromeMaximize (U+E922) hints its own top edge to a
# different weight than its other three at 9pt - the owner: "the
# thickness of the upper line in this button is not the same as other
# lines" - and its ChromeRestore (U+E923) is a hard-cornered pair of
# rectangles that reads as coarse beside the round buttons it now sits
# on ("replace it with smoother one").
#
# A painted pair fixes both for the same reason it fixed the tick: one
# stroke width, set here, and rounded joins the font does not offer.
# Drawn on half-pixel centres, which is what stops a 1.2px line landing
# across two rows of pixels and rendering as a scratchy double edge -
# the same trap widgets.magnifier_icon records.
WINDOW_MARK_PX = 10          # the square's side inside the button
WINDOW_MARK_STROKE = 1.2
WINDOW_MARK_RADIUS = 1.6
# How far the back square of the restore mark sits up and to the right.
WINDOW_MARK_OFFSET = 3.0


def _window_mark_paint(kind: str, colour: str, size: int):
    """One drawn mark at one colour, as a painter function for
    widgets.drawn_icon - drawn at every device ratio, not the primary
    screen's alone (the maximise square was as soft as the search glass
    on the owner's 125% laptop panel, photographed 29 November 2026,
    beside the crisp minimise and close glyphs)."""
    def paint(painter):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(colour))
        pen.setWidthF(WINDOW_MARK_STROKE)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        side = WINDOW_MARK_PX
        # Half a stroke in from the centre, so every edge - the top one
        # included - sits on the same sub-pixel offset and comes out the
        # same weight. Centring the *box* and letting the stroke straddle
        # it is what put one edge on a pixel boundary and the opposite
        # edge between two.
        half = WINDOW_MARK_STROKE / 2.0
        if kind == "restore":
            # Front square low-left, back square up-right, and the back
            # one is drawn first so the front sits over it.
            offset = WINDOW_MARK_OFFSET
            left = (size - side - offset) / 2.0
            top = (size - side - offset) / 2.0
            back = QRectF(left + offset + half, top + half, side, side)
            front = QRectF(left + half, top + offset + half, side, side)
            painter.drawRoundedRect(back, WINDOW_MARK_RADIUS, WINDOW_MARK_RADIUS)
            # The front square is filled with the button's own ground
            # before it is stroked, so the back one does not show through
            # it - two transparent outlines overlapping read as a grid,
            # not as two windows.
            painter.setBrush(QColor(WINDOW_BUTTON_FILL))
            painter.drawRoundedRect(front, WINDOW_MARK_RADIUS, WINDOW_MARK_RADIUS)
        else:
            left = (size - side) / 2.0
            painter.drawRoundedRect(QRectF(left + half, left + half, side, side),
                                    WINDOW_MARK_RADIUS, WINDOW_MARK_RADIUS)
    return paint


def _window_mark_icon(kind: str, colour: str,
                      size: int = WINDOW_BUTTON_SIZE) -> QIcon:
    """One drawn mark, one colour, as an icon."""
    from .widgets import drawn_icon
    return drawn_icon(size, _window_mark_paint(kind, colour, size))


# The field is centred *in the window*, not in the space left over
# between the two side groups - so both groups take the same minimum
# width and the field sits between two equal stretches. Home's header
# already does this with a balancing spacer, for the same reason and
# with the same failure when it is skipped: the field drifts left by
# half the difference between the two sides.
# Wider, at the owner's ask (26 August 2026, with a picture of the bar).
# The stretch either side still centres it, so this only changes how much
# of the room it is allowed to take before the stretches get the rest.
SEARCH_MAX_WIDTH = 760
# Full screen has the whole window to work with and no window
# buttons sharing the row, so the field is allowed more of it
# there (the owner's ask, 26 August 2026).
# **Unused since 28 August 2026** - full screen shares SEARCH_MAX_WIDTH
# now (see set_fullscreen_search_width). Kept as the record of what the
# wider ceiling was, since removing it would lose the number the change
# was measured against.
# How much of the page's width the field takes in full screen,
# before the cap above applies. 0.58 rather than 0.60 so folding
# the rail makes a difference you can see: at 0.60 both widths
# clamped to the cap and nothing moved at all.
FULLSCREEN_SEARCH_SHARE = 0.58
SEARCH_MIN_WIDTH = 320
# With the page menu on the bar's left (set_nav) the field shares the row
# with ~500px of menu; at the 1280px default window 320 overflowed it.
SEARCH_MIN_WIDTH_WITH_NAV = 220
# Below this bar width (logical px) the menu tightens its segments and
# drops the mark - at the window's minimum, ~1045 logical, the menu, the
# field and five buttons did not fit at full padding.
NAV_DENSE_BELOW = 1300
SEARCH_HEIGHT = theme.TOP_SEARCH_HEIGHT

# Segoe Fluent Icons, the faces every other chrome button in this app
# already uses (theme.FONT_FAMILY_ICONS). Monochrome, so they inherit
# the button's colour - which is exactly why this app does not use emoji
# for chrome, as theme.py and rail_icons.py both record.
MINIMISE_GLYPH = ""   # ChromeMinimize


CLOSE_GLYPH = ""      # ChromeClose

# How wide the grab band along each edge is, in logical pixels. 6 rather
# than Windows' own 4: there is no frame drawn to aim at here, so the
# band has to be forgiving enough to hit without hunting for it.
RESIZE_BAND = 6

# **Saved, Schedule and History live up here now** - the owner's ask, 26
# August 2026. They used to be three pills in the header of whichever
# tracker page was showing, which meant two copies of them (one on Watch,
# one on Read) and neither reachable from anywhere else. One set, in the
# window's own bar, and the Watch/Read split moves *inside* the section
# they open (tracker._build_medium_tabs).
SECTION_BUTTONS = (("saved", "Saved"),
                   ("schedule", "Schedule"),
                   ("history", "History"))
SECTION_BUTTON_WIDTH = 44
# 22, up from 17 - the owner's ask, 26 August 2026. The button is
# 44x34, so this is the largest that still leaves a margin either
# side of the glyph rather than butting it against the pill.
SECTION_ICON = 22

_CORNERS = (
    (Qt.Edge.LeftEdge, Qt.Edge.TopEdge, Qt.CursorShape.SizeFDiagCursor),
    (Qt.Edge.RightEdge, Qt.Edge.TopEdge, Qt.CursorShape.SizeBDiagCursor),
    (Qt.Edge.LeftEdge, Qt.Edge.BottomEdge, Qt.CursorShape.SizeBDiagCursor),
    (Qt.Edge.RightEdge, Qt.Edge.BottomEdge, Qt.CursorShape.SizeFDiagCursor),
)


# Window styles. **WS_CAPTION is set, and that note used to say the
# opposite.** "Putting it back is putting the title bar back" was an
# assertion, and it is not what happens: this window answers
# WM_NCCALCSIZE with no non-client area, so measured with the bit on,
# the window rect and the client rect are the same size and nothing is
# drawn for it. What the bit buys is the drag-to-top maximise and the
# Snap Layouts overlay, which Windows gates on a caption and which
# WS_THICKFRAME/WS_MAXIMIZEBOX alone do not give - the owner, 31 August
# 2026, with both of those already set.
GWL_STYLE = -16
SW_MAXIMIZE = 3
SW_RESTORE = 9
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MAXIMIZEBOX = 0x00010000
WS_MINIMIZEBOX = 0x00020000
# **And this one has to come *off*.** Measured 31 August 2026 on the
# running window: style 0x96CF0000 - WS_CAPTION, WS_THICKFRAME,
# WS_MAXIMIZEBOX and WS_MINIMIZEBOX all present exactly as intended, and
# the drag-to-top still did nothing. WS_POPUP was set too, which Qt does
# for a frameless window, and a popup is not an overlapped window:
# Windows will not snap one, will not show the Snap Layouts overlay over
# its maximise button, and ignores every other bit while it is there.
# Adding bits could never have fixed this, which is why two passes of
# adding them did not.
WS_POPUP = 0x80000000
# See ensure_snap_styles: cleared for the length of a style change so
# user32 paints no classic caption, then put straight back.
WS_VISIBLE = 0x10000000


def make_frameless(window):
    """Take Windows' caption off `window`, and keep its snapping.

    **The style bits are not decoration, they are what Aero Snap looks
    for.** Qt.FramelessWindowHint strips the window down to WS_POPUP,
    and Windows decides whether a window may be snapped - dragged to the
    top to maximise, to a side for half the screen, Win+Arrow - by
    asking whether it has WS_THICKFRAME and WS_MAXIMIZEBOX. Without
    them, `startSystemMove()` moves the window and nothing else happens
    at the edges, which is the owner's report of 26 August 2026.

    Adding them back does not bring the caption back: WS_CAPTION is what
    draws that, and it stays off. What they do bring is Windows' own
    resize border, which is why `ResizeFilter` below is now belt and
    braces rather than the only way to resize - it costs nothing and
    still gives the right cursor over the app's own 6px band.

    Everything else is unchanged - taskbar entry, Alt-Tab, minimise, and
    the geometry the app already saves and restores."""
    window.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
    if not WINDOWS:
        return True
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        user = ctypes.windll.user32
        user.GetWindowLongW.restype = ctypes.c_long
        style = user.GetWindowLongW(hwnd, GWL_STYLE)
        # WS_POPUP off in the same call. Qt.FramelessWindowHint sets it,
        # and Windows snaps no popup window - see WS_POPUP's note above.
        # The window stays frameless because it answers WM_NCCALCSIZE
        # with no non-client area, not because of this bit.
        user.SetWindowLongW(hwnd, GWL_STYLE,
                            ctypes.c_long((style | WS_CAPTION | WS_THICKFRAME
                                           | WS_MAXIMIZEBOX | WS_MINIMIZEBOX)
                                          & ~WS_POPUP))
    except Exception:
        # A platform plugin with no real HWND, or a Windows build that
        # refuses the change - the window is still frameless and still
        # draggable, it just will not snap.
        return True
    return True


def ensure_snap_styles(window, leaving_full_screen=False) -> bool:
    """Put back the style bits Windows checks before it will snap a
    window. Returns whether any were missing.

    **Going full screen takes them, and not every way back puts them
    on.** Qt clears WS_THICKFRAME for a full-screen window and restores
    the style it saved when its own `setWindowState` brings the window
    back - so any route that reaches the same end state without going
    through that call leaves them off. `maximise_from_fullscreen` is
    exactly such a route: bypassing Qt's state machinery is what makes
    it skip the restored-size frame.

    Measured 27 August 2026 on a window maximised before it went full
    screen, which is how the owner runs it:

        maximised          style 0x970F0000  WS_THICKFRAME set
        full screen        style 0x96080000  cleared by Qt
        back to maximised  style 0x97080000  still cleared

    and a window without WS_THICKFRAME cannot be snapped to an edge at
    all (see make_frameless, where the same bits are put on for the same
    reason). That is the owner's report: after leaving full screen in the
    player, dragging to the top no longer fills the screen.

    Idempotent, so it is safe on every transition rather than only the
    ones known to need it.

    **Never on a full-screen window.** The owner, 29 November 2026, on
    his laptop: *"when I press F11 the top upper bar that contain the X
    min and max changes to something really bad for a moment"*. Filmed
    on the frozen build at the panel's rate: one frame 56ms after F11
    carrying Windows' *classic* caption - the blue-grey strip, the app
    icon, the old minimise/maximise/close - over the app's own bar.
    keep_snap_styles calls this on every windowStateChanged, and the
    change *into* full screen is one: Qt had just set the full-screen
    style (0x96080000, WS_POPUP, no frame) and this put WS_CAPTION and
    WS_THICKFRAME straight back (0x16CF0000), so Windows drew a caption
    on the full-screen window until the next frame covered it.
    Isolated in a bare window built like the main one, four F11s each:
    without keep_snap_styles 0 caption frames, with it the style above
    every time and the caption caught twice, with this guard 0 and the
    full-screen style intact. Full screen has no edges to snap to, so
    there is nothing these bits would buy there; the way out (main.
    _apply_fullscreen_chrome and the state change it causes) still
    puts them back."""
    if not WINDOWS:
        return False
    try:
        if (window.windowState() & Qt.WindowState.WindowFullScreen
                and not leaving_full_screen):
            return False
    except (AttributeError, RuntimeError):
        pass
    # WS_CAPTION with them: the other two buy edge snapping, and
    # the drag-to-top maximise and the Snap Layouts overlay are
    # gated on the caption bit - measured 31 August 2026 with
    # both of the others set and the drag still doing nothing.
    # Nothing is drawn for it; the frameless window answers
    # WM_NCCALCSIZE with no non-client area.
    wanted = WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX | WS_MINIMIZEBOX
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        user = ctypes.windll.user32
        user.GetWindowLongW.restype = ctypes.c_long
        style = user.GetWindowLongW(hwnd, GWL_STYLE)
        if style & wanted == wanted and not style & WS_POPUP:
            return False
        # WS_POPUP cleared as well as the four set - see its note above.
        # A popup window is not an overlapped one and Windows snaps
        # neither it nor anything else about it.
        fixed = (style | wanted) & ~WS_POPUP
        # **Set while the window is marked not visible, or Windows paints
        # its classic caption for a frame.** Adding WS_CAPTION to a shown
        # window has user32 draw the caption it now owns - the old
        # blue-grey strip with the app icon and min/max/close - before
        # the next paint covers it. Filmed on the frozen build, 29
        # November 2026, leaving full screen from maximised: 2 of 3
        # exits carried that frame at +15ms and +27ms, once the guard
        # above had moved this call from the way in to the way out.
        # Clearing WS_VISIBLE through SetWindowLong (never ShowWindow)
        # hides nothing on screen - DWM keeps the window's last frame -
        # but user32 does not paint an invisible window; Chromium's
        # ScopedRedrawLock does the same for the same caption. The bit
        # goes back on with the style already in place.
        visible = style & WS_VISIBLE
        if visible:
            user.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_long(fixed & ~WS_VISIBLE))
        else:
            user.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_long(fixed))
        # SWP_FRAMECHANGED, or the new style is not read until something
        # else forces a frame recalculation - which on this window may be
        # never, since it draws no frame.
        #
        # **With NOREDRAW and NOACTIVATE.** A frame change asks Windows
        # to recalculate and repaint the whole non-client area, and on a
        # frameless window that is the entire window: it blanks and
        # comes back, which the owner reported as the app reopening when
        # he first entered a watch or read page. The style still takes
        # effect - the recalculation is what FRAMECHANGED is for - and
        # nothing needs repainting, because this window draws no frame
        # to repaint.
        #
        #   SWP_NOSIZE 0x0001  NOMOVE 0x0002  NOZORDER 0x0004
        #   NOREDRAW   0x0008  NOACTIVATE 0x0010  FRAMECHANGED 0x0020
        try:
            user.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                              0x0001 | 0x0002 | 0x0004 | 0x0008 | 0x0010 | 0x0020)
        finally:
            if visible:
                user.SetWindowLongW(hwnd, GWL_STYLE, ctypes.c_long(fixed))
    except Exception:
        return False
    return True


def move_hidden_to_screen(window, screen) -> bool:
    """Put a not-yet-shown window's native window on `screen`, so a
    showFullScreen that follows fills that screen.

    **Qt's own setGeometry cannot do this.** The main window's HWND is
    created early (keep_snap_styles needs it), and setGeometry on a
    hidden window only records the rectangle - the HWND stays where it
    was created, the QWindow's screen stays the primary, and full screen
    fills the primary. Measured 4 October 2026 on a bare QMainWindow:
    native window created first, then setGeometry onto the left monitor
    -> full screen on the primary; QWindow.setScreen, QWidget.setScreen
    and processEvents all the same; SetWindowPos on the hidden HWND ->
    the screen changes at once (no event flush needed) and full screen
    lands on the left monitor.

    Qt keeps a screen's origin in device pixels and scales only its
    size, so the native rectangle is the origin as given and the size
    times the ratio. No SWP_SHOWWINDOW: the window stays hidden."""
    if not WINDOWS or screen is None:
        return False
    try:
        geo = screen.geometry()
        ratio = float(screen.devicePixelRatio() or 1.0)
        hwnd = ctypes.c_void_p(int(window.winId()))
        #   NOZORDER 0x0004  NOACTIVATE 0x0010
        return bool(ctypes.windll.user32.SetWindowPos(
            hwnd, None, geo.x(), geo.y(), int(geo.width() * ratio),
            int(geo.height() * ratio), 0x0004 | 0x0010))
    except Exception:
        return False


def keep_snap_styles(window):
    """Re-apply the snap bits whenever the window changes state.

    **Qt recreates the native window on some transitions**, and manual
    style bits do not survive that - which is why WS_CAPTION measured
    present after make_frameless and the drag-to-top still did nothing
    later in the session. Cheap and idempotent, so it is simply done
    again on every state change rather than reasoned about."""
    if not WINDOWS:
        return

    def again(*_args):
        try:
            ensure_snap_styles(window)
        except Exception:
            pass

    try:
        window.windowHandle().windowStateChanged.connect(again)
        window.windowHandle().visibilityChanged.connect(again)
    except Exception:
        pass
    again()

    # **And again after Qt has finished.** Measured 31 August 2026: with
    # only the calls above, the window settled at style 0x960B0000 -
    # WS_CAPTION and WS_THICKFRAME gone and WS_POPUP back - because Qt
    # applies FramelessWindowHint to the native window after these
    # signals have fired, and that overwrites whatever was set. The
    # state changes alone therefore cannot win, however many of them are
    # connected. Four single shots, idempotent, and done inside three
    # seconds of launch.
    try:
        from PyQt6.QtCore import QTimer
        for delay in (0, 250, 1000, 3000):
            QTimer.singleShot(delay, again)
    except Exception:
        pass


def is_zoomed(window) -> bool:
    """Whether Windows itself considers the window maximised.

    Not the same question as `isMaximized()` - see the note in
    `restore_from_maximised` for the measurement where the two
    disagreed."""
    if not WINDOWS:
        return bool(window.isMaximized())
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        return bool(ctypes.windll.user32.IsZoomed(hwnd))
    except Exception:
        return bool(window.isMaximized())


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", ctypes.c_long * 4),
                ("rcWork", ctypes.c_long * 4), ("dwFlags", ctypes.c_ulong)]


def zoomed_overhang(window):
    """How far a maximised window runs past its monitor's work area, in
    logical pixels (left, top, right, bottom), read from Windows itself -
    or None when the window is not zoomed or the answer is not settled.

    **Windows' rect, not Qt's, because Qt's lags a frame.** Leaving full
    screen (maximise_from_fullscreen) moves the window to its maximised
    rect inside one SetWindowPlacement, and Qt learns the new geometry
    from a queued event - so main._apply_maximised_inset, reading
    `self.geometry()` in the same call, still saw the full-screen rect,
    answered no inset, and the first frame back was drawn 9 device px up
    and left with the bar running off the edges. Filmed 29 November 2026
    on his laptop's 125% panel: the frame 38ms after F11, then the right
    one at 72ms. GetWindowRect is current the moment the call returns.

    Only a rect that starts above and left of the work area counts, the
    same rule `_apply_maximised_inset` keeps for Qt's transient sizes."""
    if not WINDOWS:
        return None
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        user = ctypes.windll.user32
        if not user.IsZoomed(hwnd):
            return None
        rect = _RECT()
        if not user.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        user.MonitorFromWindow.restype = ctypes.c_void_p
        monitor = user.MonitorFromWindow(hwnd, 2)       # NEAREST
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
            return None
        left, top, right, bottom = info.rcWork
        if not (rect.left < left and rect.top < top):
            return None
        ratio = float(window.devicePixelRatioF() or 1.0)
        return tuple(max(0, round(v / ratio)) for v in (
            left - rect.left, top - rect.top,
            rect.right - right, rect.bottom - bottom))
    except Exception:
        return None


def maximise_window(window) -> bool:
    """Fill the screen, including when Qt's own call will not.

    **The mirror of restore_from_maximised, and needed for the same
    reason.** Qt's idea of the window state goes stale the moment
    Windows changes it behind Qt's back, and `showMaximized()` on a
    window Qt already believes is maximized does nothing at all.
    Measured 26 August 2026, driving the real button:

        A normal            1100x700
        B snapped to top    2048x1104
        C pressed restore   1280x840     <- Win32 route, correct
        D pressed maximise  1280x840     <- showMaximized() did nothing
        E pressed restore   1280x840

    D is the owner's "the max and min screen button is not working good
    at all". One press worked and the button was dead from then on,
    because C left Qt still holding the maximized flag."""
    window.showMaximized()
    if is_zoomed(window):
        return False
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        ctypes.windll.user32.ShowWindow(hwnd, SW_MAXIMIZE)
    except Exception:
        return False
    return True


SW_SHOWMAXIMIZED = 3


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint), ("flags", ctypes.c_uint),
                ("showCmd", ctypes.c_uint), ("ptMinPosition", _POINT),
                ("ptMaxPosition", _POINT), ("rcNormalPosition", _RECT)]


def _placement(hwnd):
    wp = _WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(wp)
    if not ctypes.windll.user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
        return None
    return wp


def normal_rect(window):
    """Windows' own restore rectangle for `window`, in physical pixels,
    or None.

    **Read this on the way *into* full screen, not on the way out.**
    Going full screen overwrites `rcNormalPosition` with the full-screen
    rect - measured 27 August 2026, the same window either side of one
    `showFullScreen()`:

        maximised     showCmd=3  rcNormalPosition=(480, 165, 1600, 1050)
        full screen   showCmd=1  rcNormalPosition=(0, 0, 2560, 1440)

    so by the time `maximise_from_fullscreen` runs there is nothing left
    to preserve unless somebody kept a copy."""
    if not WINDOWS:
        return None
    try:
        wp = _placement(ctypes.c_void_p(int(window.winId())))
    except Exception:
        return None
    if wp is None:
        return None
    n = wp.rcNormalPosition
    return (n.left, n.top, n.right - n.left, n.bottom - n.top)


def _win32_api():
    """Private user32/gdi32 handles with pointer-sized signatures, made
    once. Private because ctypes signatures on the shared
    ctypes.windll objects are process-wide (rules/testing.md, "ctypes
    signatures are process-global") and other modules declare these
    functions their own way."""
    api = getattr(_win32_api, "cached", None)
    if api is not None:
        return api
    user = ctypes.WinDLL("user32")
    gdi = ctypes.WinDLL("gdi32")
    vp, i, u32 = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32
    for fn, res, args in (
            (user.GetDC, vp, [vp]),
            (user.ReleaseDC, i, [vp, vp]),
            (user.MonitorFromWindow, vp, [vp, u32]),
            (user.GetMonitorInfoW, i, [vp, vp]),
            (user.CreateWindowExW, vp, [u32, ctypes.c_wchar_p, ctypes.c_wchar_p, u32,
                                        i, i, i, i, vp, vp, vp, vp]),
            (user.SendMessageW, vp, [vp, u32, vp, vp]),
            (user.ShowWindow, i, [vp, i]),
            (user.UpdateWindow, i, [vp]),
            (user.DestroyWindow, i, [vp]),
            (gdi.CreateCompatibleDC, vp, [vp]),
            (gdi.CreateCompatibleBitmap, vp, [vp, i, i]),
            (gdi.SelectObject, vp, [vp, vp]),
            (gdi.BitBlt, i, [vp, i, i, i, i, vp, i, i, u32]),
            (gdi.DeleteObject, i, [vp]),
            (gdi.DeleteDC, i, [vp])):
        fn.restype, fn.argtypes = res, args
    _win32_api.cached = (user, gdi)
    return user, gdi


class ScreenCurtain:
    """A still of the window's monitor, held over it while the window
    rearranges itself underneath - F11 in and out.

    **Why a still, and why its own window.** Every in-window ordering
    tried for F11 left a frame where one part had moved and another had
    not (29 November 2026, filmed at the panel's rate): Edge's page
    windows move the moment they are told and Qt paints a beat later,
    and Windows moves the maximised window 9 device px past every edge
    before Qt has a picture for that rect, which showed as the old
    full-screen picture nudged up and left for a frame on 3 of 5 exits.
    Nothing inside the window can hide that - a native web view paints
    over any Qt child, which is why PageFade cannot do it. A separate
    top-level window can, showing exactly the pixels already on the
    monitor, so putting it up changes nothing and taking it down reveals
    the finished state in one step. Measured with it: 0 frames that were
    neither the old picture nor the new one, in 5 presses each way.

    **A plain Windows window, not a Qt one** - the owner's "make F11
    faster", the same day. The Qt version cost 67-77ms before anything
    moved: QScreen.grabWindow 30-44ms (the screen read plus two
    conversions) and 21-39ms to show a new Qt window and wait an event
    loop round for its expose and first paint - a repaint() before the
    expose drew nothing, and the films showed straight through it. Here
    the monitor is BitBlt'd into a bitmap and handed to a system
    "Static" window (SS_BITMAP), which paints it itself, synchronously,
    on UpdateWindow: no Python callback, no conversion, no wait.

    What the Qt version measured and this keeps:
      * **Owned by the main window** (its hwnd as the owner at creation)
        and **topmost** - owned alone sat under the test rig's topmost
        window (a magenta still covered 0.0% of the monitor), topmost
        alone went under the window the full-screen switch had just
        raised. Never a Qt child: web_pages._covered reads every visible
        Qt child as an overlay and put the pages down (a blank page for
        a frame at +27-41ms, 2 runs of 5).
      * **The whole monitor**, taskbar included: the window covers it
        in full screen, and a still of only the window's rect left that
        strip showing the change early (95.3% covered).
      * No DWM fade in or out, and never activated.
    """

    def __init__(self, hwnd, bitmap, started):
        self._hwnd = hwnd
        self._bitmap = bitmap
        self.started = started
        self.timing = ""

    @classmethod
    def cover(cls, window):
        """Put the still up and wait until Windows has composed it.
        Returns it, or None - every caller then proceeds uncovered, as
        before this existed."""
        if not WINDOWS:
            return None
        user, gdi = _win32_api()
        started = time.perf_counter()
        screen_dc = memory_dc = bitmap = hwnd = None
        try:
            owner = ctypes.c_void_p(int(window.winId()))
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if not user.GetMonitorInfoW(user.MonitorFromWindow(owner, 2),
                                        ctypes.byref(info)):
                return None
            left, top, right, bottom = info.rcMonitor
            width, height = right - left, bottom - top
            if width <= 0 or height <= 0:
                return None
            screen_dc = user.GetDC(None)
            memory_dc = gdi.CreateCompatibleDC(screen_dc)
            bitmap = gdi.CreateCompatibleBitmap(screen_dc, width, height)
            if not bitmap:
                return None
            old = gdi.SelectObject(memory_dc, bitmap)
            if not gdi.BitBlt(memory_dc, 0, 0, width, height,
                              screen_dc, left, top, 0x00CC0020):     # SRCCOPY
                return None
            # Out of the DC before a window takes it: a bitmap selected
            # into a DC cannot be selected into another.
            gdi.SelectObject(memory_dc, old)
            gdi.DeleteDC(memory_dc)
            memory_dc = None
            grabbed = time.perf_counter()
            #   WS_EX_TOOLWINDOW 0x80 | WS_EX_TOPMOST 0x8 | WS_EX_NOACTIVATE
            #   0x08000000;  WS_POPUP 0x80000000 | SS_BITMAP 0xE
            hwnd = user.CreateWindowExW(0x80 | 0x8 | 0x08000000, "Static", None,
                                        0x80000000 | 0x0E, left, top, width, height,
                                        owner, None, None, None)
            if not hwnd:
                return None
            try:
                value = ctypes.c_int(1)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(hwnd), 3,              # TRANSITIONS_FORCEDISABLED
                    ctypes.byref(value), ctypes.sizeof(value))
            except Exception:
                pass
            #   STM_SETIMAGE 0x172, IMAGE_BITMAP 0 - the control draws it
            user.SendMessageW(hwnd, 0x0172, None, bitmap)
            user.ShowWindow(hwnd, 4)                       # SW_SHOWNOACTIVATE
            user.UpdateWindow(hwnd)                        # painted, now
            # **No wait for DWM's next composition.** The still's pixels
            # are in its surface the moment UpdateWindow returns and it is
            # topmost, so whatever composition shows the window moving
            # shows the still over it. DwmFlush here measured 6-34ms of
            # every F11 for nothing the films could see.
            curtain = cls(hwnd, bitmap, started)
            curtain.timing = (f"grab {1000 * (grabbed - started):.0f}ms, "
                              f"show {1000 * (time.perf_counter() - grabbed):.0f}ms")
            hwnd = bitmap = None                            # the curtain owns them
            return curtain
        except Exception:
            logs.exception("screen curtain: could not cover; F11 goes ahead uncovered")
            return None
        finally:
            if hwnd:
                user.DestroyWindow(hwnd)
            if bitmap:
                gdi.DeleteObject(bitmap)
            if memory_dc:
                gdi.DeleteDC(memory_dc)
            if screen_dc:
                user.ReleaseDC(None, screen_dc)

    def lift(self, after_ms, what="F11"):
        """Take it down once the window underneath has had `after_ms` to
        land its new picture."""
        try:
            logs.info(f"screen curtain: {what}, {self.timing}, "
                      f"rearranged at {1000 * (time.perf_counter() - self.started):.0f}ms, "
                      f"lifted {int(after_ms)}ms after")
        except Exception:
            pass

        def gone():
            user, gdi = _win32_api()
            try:
                user.DestroyWindow(self._hwnd)
            finally:
                # A static control does not delete a bitmap it was handed.
                gdi.DeleteObject(self._bitmap)
        QTimer.singleShot(int(after_ms), gone)


def maximise_from_fullscreen(window, saved=None) -> bool:
    """Leave full screen for maximised without the window being drawn at
    its restored size on the way. Returns whether this route ran.

    **The window really was drawn small for a frame, and it was Qt's
    own doing.** Measured 27 August 2026 by polling the HWND's rect from
    a second thread 2ms apart, leaving full screen from a
    Windows-side-maximised window:

        0.0ms   2560x1440              full screen
        52.9ms  1600x1050 at 480,165   <- the restored size, 18-25ms
        71.4ms  2560x1380              maximised

    That is the owner's report of 26 August 2026 - "the window goes
    really small and then goes to its original size". `showMaximized()`
    from full screen makes Qt *restore first and maximise second*, and
    the middle step is a real resize the app pays a full relayout for,
    which is why it lasts long enough to see. A bare window skips
    through it in under 2ms and shows nothing; this one does not.

    Note what the trace rules out: at the middle step Windows'
    `rcNormalPosition` is already the full-screen rect, so the size Qt
    lands on is **its own** saved geometry, not Windows'. An earlier
    attempt that lent the window a full-size restore rect through
    `SetWindowPlacement` could therefore never have worked, and did not
    - it left `isFullScreen()` True and lost the real restore rect.

    So this does not ask Qt to change state at all:

      * `setGeometry` to the maximised rect. Qt drops the full-screen
        flag when geometry is set explicitly, and lands the window
        exactly where it is going in one step - no restore in between.
      * `SetWindowPlacement` with `showCmd` alone changed makes it
        genuinely maximised (`IsZoomed`), which `setGeometry` on its own
        does not - measured leaving `zoomed=False qtMax=False`, so the
        maximise button read wrong and restoring afterwards did nothing.
      * `rcNormalPosition` is put back **after** that, never in the same
        call. Setting it alongside `showCmd` restores the window through
        the small rect first, which is the whole bug again - measured
        1600x1050 reappearing at 54.7ms.

    `ShowWindow(SW_MAXIMIZE)` works here too but blips 60px taller for
    ~2.3ms on two runs in three, so `SetWindowPlacement` does the
    maximising instead. Three runs of this route step straight from
    2560x1440 to 2560x1380 and show nothing else, and end on the same
    state the old path did: zoomed, `isFullScreen()` False, restore rect
    (480, 165, 1600, 1050) intact, and restoring returns there."""
    if not WINDOWS:
        return False
    try:
        screen = window.screen()
        avail = screen.availableGeometry() if screen else None
    except (AttributeError, RuntimeError):
        avail = None
    if avail is None:
        return False
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        user = ctypes.windll.user32
    except Exception:
        return False

    done = []

    def _go():
        window.setGeometry(avail)
        wp = _placement(hwnd)
        if wp is None:
            return
        wp.showCmd = SW_SHOWMAXIMIZED
        user.SetWindowPlacement(hwnd, ctypes.byref(wp))
        if saved:
            left, top, width, height = saved
            wp.rcNormalPosition = _RECT(left, top, left + width, top + height)
            user.SetWindowPlacement(hwnd, ctypes.byref(wp))
        done.append(True)

    # **The wrapper is load-bearing here, not decoration.** Without it
    # the window still skips the restored size, but spends ~2.3ms 60px
    # taller than the work area first - Windows' own maximize animation
    # starting from the full-screen rect. Measured 27 August 2026: three
    # runs in three showed it unwrapped, none of three wrapped.
    try:
        theme.without_window_animation(window, _go)
    except Exception:
        return False
    return bool(done)


def restore_from_maximised(window) -> bool:
    """Bring a window down out of maximised, including when Windows put
    it there rather than Qt. Returns whether the Win32 route was needed.

    **`showNormal()` is not enough**, measured 26 August 2026 on the
    owner's report that the bar's maximise button does nothing after
    dragging the window to the top edge. That drag is Windows' own
    maximise (WM_SYSCOMMAND / SC_MAXIMIZE), and afterwards:

        A  normal                       qtMax=False  WS_MAXIMIZE=False  1100x700
        B  windows-side SC_MAXIMIZE     qtMax=True   WS_MAXIMIZE=True   2048x1104
        C  after showNormal()           qtMax=True   WS_MAXIMIZE=True   2048x1104
        D  after clearing Qt's flag     qtMax=False  WS_MAXIMIZE=True   2048x1104
        E  after ShowWindow(SW_RESTORE) qtMax=False  WS_MAXIMIZE=False  1100x700

    C is the bug: the call returns cleanly and changes nothing. D is why
    the obvious workaround is worse than the bug - Qt then believes the
    window is normal while Windows keeps it zoomed, and every
    setGeometry is ignored for as long as that lasts, which is a window
    that can no longer be resized at all. Only E actually works.

    The previous attempt at this fixed the *detection* (see
    `MainWindow._looks_maximised`, which compares geometry because
    `isMaximized()` alone missed the snapped case) and then called
    `showNormal()` anyway - so the button knew perfectly well it should
    restore, asked to, and was ignored. Detection was never the half
    that was broken."""
    window.showNormal()
    if not is_zoomed(window):
        return False
    try:
        hwnd = ctypes.c_void_p(int(window.winId()))
        ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
    except Exception:
        return False
    return True


# **How far past its own right edge a window has to reach before that
# edge can be scrolled.** Measured 28 August 2026, on the real reader,
# with real pages and a real OS wheel driven through SendInput:
#
#     window's outermost column   0 px of scroll, every time
#     one column in              68 px, every time
#
# In every state - windowed, maximised, full screen - and on the
# scrollbar as well as beside it. Four px because it is comfortably more
# than one and still invisible off the side of the screen.
#
# Three things it is *not*, each ruled out by measurement rather than
# by argument: it is not the screen's last pixel (the same physical
# column scrolls once the window reaches past it), it is not
# `WS_THICKFRAME` (clearing the style changed nothing), and it is not
# the probe (the cursor lands exactly where it is put, inside the
# window, and Qt agrees).
#
# WM_GETMINMAXINFO would have been the clean way to do this - Windows
# would maximise to the larger rect and Qt would keep its state - and it
# is not used because the message never reaches an application-level
# native filter here: instrumented, it was seen 3 times during window
# creation and **0 times** across a maximise.
EDGE_REACH_PX = 4


def apply_edge_reach(window, on: bool):
    """Push the window `EDGE_REACH_PX` past its own right edge, or put it
    back.

    Returns True when the geometry was changed, so the caller knows it
    owes a restore.

    **This costs the maximised state and the restore rect**, which is
    why it is not simply left on: measured, `setGeometry` on a maximised
    window leaves `isMaximized()` False and `showNormal()` then returns
    to the overhang rect rather than to where the window was. So the
    caller remembers both and puts them back - see
    reader.open_reader, the only place that turns this on, and only for
    as long as a chapter is on screen."""
    try:
        if on:
            frame = window.geometry()
            window.setGeometry(frame.x(), frame.y(),
                               frame.width() + EDGE_REACH_PX, frame.height())
            return True
    except Exception:
        pass
    return False


def edges_at(window, pos):
    """Which window edges `pos` (window-local, logical) is within
    grabbing distance of, or None.

    Never while maximised or full screen: there is no edge to drag in
    either state, and a live band there would eat clicks on whatever
    sits under it - the sidebar's first row, in this layout."""
    if window.isMaximized() or window.isFullScreen():
        return None
    # The edge reach clears Qt's maximised flag (see apply_edge_reach),
    # so without this the reader's own perimeter would turn into resize
    # grips the moment it opened over a maximised window.
    if getattr(window, "_edge_reach_on", False):
        return None
    rect = window.rect()
    edges = Qt.Edge(0)
    if pos.x() <= RESIZE_BAND:
        edges |= Qt.Edge.LeftEdge
    elif pos.x() >= rect.width() - RESIZE_BAND:
        edges |= Qt.Edge.RightEdge
    if pos.y() <= RESIZE_BAND:
        edges |= Qt.Edge.TopEdge
    elif pos.y() >= rect.height() - RESIZE_BAND:
        edges |= Qt.Edge.BottomEdge
    return edges or None


def cursor_for(edges):
    """The resize cursor an edge combination should show."""
    if edges is None:
        return None
    for first, second, shape in _CORNERS:
        if edges & first and edges & second:
            return shape
    if edges & Qt.Edge.LeftEdge or edges & Qt.Edge.RightEdge:
        return Qt.CursorShape.SizeHorCursor
    return Qt.CursorShape.SizeVerCursor


class ResizeFilter(QObject):
    """Edge-resize for a frameless window, installed on the application.

    See the module docstring for why this cannot live on the window
    itself, and why its first line is one `event.type()` test."""

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._shaped = False

    def eventFilter(self, obj, event):
        kind = event.type()
        if (kind != QEvent.Type.MouseMove
                and kind != QEvent.Type.MouseButtonPress):
            return False
        window = self._window
        try:
            if (not window.isVisible() or window.isMaximized()
                    or window.isFullScreen()):
                self._unshape()
                return False
            # window.geometry() is already global and already logical.
            # Never mapToGlobal, which on a mixed-DPI pair divides by the
            # *other* screen's scale factor - this app's toasts once
            # landed 200px off that way (.claude/rules/ui.md).
            frame = window.geometry()
            glob = event.globalPosition().toPoint()
            local = QPoint(glob.x() - frame.x(), glob.y() - frame.y())
            if not window.rect().contains(local):
                self._unshape()
                return False
            edges = edges_at(window, local)
        except (AttributeError, RuntimeError):
            return False
        if edges is None:
            self._unshape()
            return False
        if kind == QEvent.Type.MouseMove:
            shape = cursor_for(edges)
            if shape is not None:
                window.setCursor(shape)
                self._shaped = True
            return False
        handle = window.windowHandle()
        if handle is not None:
            handle.startSystemResize(edges)
            return True
        return False

    def _unshape(self):
        """Give the arrow back the moment the pointer leaves the band.

        Not left set: .claude/rules/ui.md - a cursor set and forgotten is
        how the pointing hand once stayed on screen indefinitely, and the
        window owns the plain arrow explicitly for that reason."""
        if self._shaped:
            self._window.setCursor(Qt.CursorShape.ArrowCursor)
            self._shaped = False


class DriftButton(QPushButton):
    """A button whose hover *arrives* instead of switching on.

    The owner's ask, 26 August 2026: *"add a short short animation to
    all buttons when hover like make it smooth and drifty"*.

    **Painted, because a stylesheet cannot do this.** QSS has no
    transitions - `:hover` is a different rule, applied whole the
    instant the pointer crosses the edge - so the only ways to fade one
    are to rewrite the stylesheet every frame (a style recomputation per
    frame, which is what the sidebar rail was explicitly built to avoid)
    or to paint the background here and let QPushButton draw only its
    glyph on top. This does the second: its QSS background is
    transparent, the fill below is ours, and `super().paintEvent` puts
    the text over it.

    The press is a deepening, not a scale: a button that jumps size
    under the pointer moves the thing being clicked.
    """

    HOVER_MS = 140
    PRESS_MS = 90

    def __init__(self, text="", parent=None, radius=0, tint=None,
                 objectName="WindowButton"):
        super().__init__(text, parent, objectName=objectName)
        self._radius = radius
        self._tint = tint or theme.SURFACE_HOVER
        self._hover = 0.0
        self._press = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._hover_tween = SmoothTween(self, self._set_hover, self.HOVER_MS)
        self._press_tween = SmoothTween(self, self._set_press, self.PRESS_MS)

    def _set_hover(self, value):
        self._hover = float(value)
        self.update()

    def _set_press(self, value):
        self._press = float(value)
        self.update()

    # A drawn mark in two colours, swapped by hand on hover.
    #
    # **QIcon's Normal/Active modes are not enough here**, 28 August
    # 2026. Qt only reaches for `QIcon::Active` if the *style* asks for
    # it, and the stylesheet style these buttons are drawn by does not -
    # so the two-mode icon rendered its Normal pixmap whether the
    # pointer was on the button or not, while the minimise and close
    # glyphs beside it lit from the sheet's own `:hover { color }`. The
    # owner, twice: "make the shape in this button light like the min
    # when hover".
    _icon_rest = None
    _icon_hover = None

    def set_hover_icons(self, rest, hover):
        """Two icons for one button: at rest, and under the pointer."""
        self._icon_rest, self._icon_hover = rest, hover
        self.setIcon(self._icon_hover if self.underMouse() else self._icon_rest)

    def _sync_icon(self, hovered):
        if self._icon_rest is None:
            return
        self.setIcon(self._icon_hover if hovered else self._icon_rest)

    def enterEvent(self, event):
        self._hover_tween.start(self._hover, 1.0, self.HOVER_MS)
        self._sync_icon(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_tween.start(self._hover, 0.0, self.HOVER_MS)
        self._press_tween.start(self._press, 0.0, self.PRESS_MS)
        self._sync_icon(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._press_tween.start(self._press, 1.0, self.PRESS_MS)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._press_tween.start(self._press, 0.0, self.PRESS_MS)
        super().mouseReleaseEvent(event)

    # A fill that is there before the pointer is - see _window_button.
    # None keeps the old behaviour (nothing until hover), which is what
    # every other DriftButton in this file wants.
    resting = None

    def paintEvent(self, event):
        if self.resting is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.resting))
            painter.drawRoundedRect(QRectF(self.rect()),
                                    self._radius, self._radius)
            painter.end()
        if self._hover > 0.001 or self._press > 0.001:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            fill = QColor(self._tint)
            # Hover carries the alpha; the press deepens it rather than
            # adding a second layer, so the two never stack into a
            # patch brighter than either state alone.
            alpha = self._hover * (0.78 + 0.22 * self._press)
            fill.setAlphaF(min(1.0, max(0.0, alpha)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            rect = QRectF(self.rect())
            painter.drawRoundedRect(rect, self._radius, self._radius)
            painter.end()
        super().paintEvent(event)


# **Saved / Schedule / History move like the sidebar** - the owner, 19
# October 2026: "add a cool animation to saved history and schedule like
# the sidebar and add the white frame when selected like the sidebar!".
# Two pieces, each the sidebar's own:
#   * the icon tells its story under the pointer - the bookmark commits
#     its tick, the clock's hand winds back, the calendar turns a page -
#     drawn by rail_anim, the same profiles the rail's rows use;
#   * the section on screen sits in a white capsule that slides from
#     button to button, with its icon in black wherever the capsule is
#     (main._RailPill and _RailDelegate do the same down the sidebar).
SECTION_STORY_MS = 520
SECTION_SLIDE_MS = 340
SECTION_FADE_MS = 200


class _SectionButton(DriftButton):
    """A Saved / Schedule / History button whose icon is rail_anim's,
    animated on hover. A key with no profile keeps its flat QIcon."""

    def __init__(self, key, parent=None, **kwargs):
        super().__init__("", parent, **kwargs)
        self.key = key
        self.profile = key if rail_anim.has_profile(key) else ""
        self.story = 0.0
        self._story_tween = SmoothTween(self, self._set_story, SECTION_STORY_MS)

    def _set_story(self, value):
        self.story = float(value)
        self.update()

    def enterEvent(self, event):
        self._story_tween.start(self.story, 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._story_tween.start(self.story, 0.0)
        super().leaveEvent(event)

    def icon_rect(self) -> QRectF:
        rect = QRectF(0, 0, SECTION_ICON, SECTION_ICON)
        rect.moveCenter(QRectF(self.rect()).center())
        return rect

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.profile:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colour = theme.mix(theme.TEXT_MUTED, theme.TEXT, self._hover)
        # SmoothTween has eased the story already; handed over as it is.
        rail_anim.paint(painter, self.profile, self.icon_rect(), self.story,
                        colour, SECTION_ICON, float(self.devicePixelRatioF() or 1.0))
        painter.end()


# **The notifications bell rings** - the owner, 7 November 2026: "add an
# animation to the bell button make it moves right and left like being
# ringed with adding small swoosh effect". It swings on its crown, the
# clapper lagging behind the swing, with short swoosh arcs trailing the side
# it swings away from; the swing decays to rest. Under CLAUDE.md rule 7's
# second (RING_MS). It rings when the pointer arrives, when it is pressed,
# and when something new arrives (main._on_notifications_scanned).
BELL_RING_MS = 900
BELL_RING_DEG = 20.0
BELL_RING_SWINGS = 3.5          # half-periods per ring: left, right, left...
BELL_BADGE = 16
# A tiny bit bigger and heavier than the section icons beside it - his ask
# the same evening, once it was on the bar: 24px against their 22, and a
# 1.85-unit stroke against 1.6.
BELL_ICON = 24
BELL_STROKE = 1.85


def paint_bell(painter, box, colour, angle=0.0, stroke=None, muted=False):
    """The notifications bell in `box` (a square), swung `angle` degrees
    about its crown, with its swooshes while it swings. One drawing for the
    bar's bell and the details page's per-title switch, so the two cannot
    drift apart. `muted` crosses it out - that title's notifications off."""
    stroke = BELL_STROKE if stroke is None else stroke
    unit = box.width() / 24.0           # drawn on a 24-unit grid
    colour = QColor(colour)
    # The swooshes, behind the bell: two short arcs on the side it is
    # swinging away from, as strong as the swing is wide.
    strength = min(1.0, abs(angle) / BELL_RING_DEG) if angle else 0.0
    if strength > 0.05:
        trail = QColor(colour)
        trail.setAlphaF(0.85 * strength)
        pen = QPen(trail, (stroke - 0.2) * unit)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # A positive angle turns the bell clockwise about its crown,
        # so its mouth swings left: the trail is on the right.
        side = 1.0 if angle > 0 else -1.0
        cx = box.center().x()
        for reach, span in ((9.5, 34.0), (12.5, 44.0)):
            arc = QRectF(0, 0, 2 * reach * unit, 2 * reach * unit)
            arc.moveCenter(QPointF(cx, box.top() + 11.0 * unit))
            start = (-span / 2.0) if side > 0 else (180.0 - span / 2.0)
            painter.drawArc(arc, int(start * 16), int(span * 16))

    # The bell, swung about its crown.
    pivot = QPointF(box.center().x(), box.top() + 3.0 * unit)
    painter.save()
    painter.translate(pivot)
    painter.rotate(angle)
    painter.translate(-pivot)
    pen = QPen(colour, stroke * unit)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def at(x, y):
        return QPointF(box.left() + x * unit, box.top() + y * unit)

    body = QPainterPath(at(6.2, 16.0))
    body.lineTo(at(6.2, 10.8))
    body.cubicTo(at(6.2, 7.3), at(8.8, 4.6), at(12.0, 4.6))
    body.cubicTo(at(15.2, 4.6), at(17.8, 7.3), at(17.8, 10.8))
    body.lineTo(at(17.8, 16.0))
    painter.drawPath(body)
    painter.drawLine(at(4.6, 16.6), at(19.4, 16.6))      # the lip
    painter.drawLine(at(12.0, 2.8), at(12.0, 4.6))       # the crown
    # The clapper lags the swing - it hangs from inside the bell and
    # trails it, which is what makes the motion read as a ring.
    painter.save()
    clapper = at(12.0, 16.6)
    painter.translate(clapper)
    painter.rotate(-angle * 0.9)
    painter.translate(-clapper)
    mouth = QRectF(0, 0, 4.4 * unit, 4.4 * unit)
    mouth.moveCenter(at(12.0, 17.8))
    painter.drawArc(mouth, 180 * 16, 180 * 16)
    painter.restore()
    painter.restore()
    if muted:
        # A slash corner to corner across the whole bell.
        pen = QPen(colour, stroke * unit)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(box.left() + 4.0 * unit, box.top() + 3.0 * unit),
                         QPointF(box.left() + 20.0 * unit, box.top() + 21.0 * unit))


class BellButton(DriftButton):
    """The bar's notifications bell, painted so it can swing; the unread
    count rides its bottom-right corner, as the Downloads count does."""

    def __init__(self, parent=None):
        super().__init__("", parent, radius=float(theme.RADIUS_SM),
                         tint=theme.SURFACE, objectName="BarSection")
        self.setFixedSize(QSize(SECTION_BUTTON_WIDTH, 34))
        self.setToolTip("Notifications")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._ring = 1.0            # 0..1 through a ring; 1 is at rest
        self._ring_tween = SmoothTween(self, self._set_ring, BELL_RING_MS,
                                       curve=lambda x: x)
        self.badge = QLabel(self)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setStyleSheet(
            f"background: {theme.ACCENT}; border: 1px solid {theme.BG};"
            f" border-radius: {BELL_BADGE // 2}px; color: {theme.ON_ACCENT};"
            f" font-size: 8pt; font-weight: 700;")
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.badge.hide()
        use_hover_cursor(self)

    def set_count(self, count: int):
        count = max(0, int(count or 0))
        if not count:
            self.badge.hide()
            self.setToolTip("Notifications")
            return
        text = str(count) if count < 100 else "99+"
        width = BELL_BADGE if len(text) == 1 else 22 if len(text) == 2 else 28
        self.badge.setText(text)
        self.badge.setFixedSize(width, BELL_BADGE)
        self.badge.move(self.width() - width, self.height() - BELL_BADGE)
        self.badge.show()
        self.badge.raise_()
        self.setToolTip(f"Notifications - {count} new")

    def ring(self):
        if not self._ring_tween.running:        # a property
            self._ring_tween.start(0.0, 1.0)

    def _set_ring(self, value):
        self._ring = float(value)
        self.update()

    def swing(self) -> float:
        """The bell's angle now, in degrees: a decaying back-and-forth."""
        t = self._ring
        if t >= 1.0:
            return 0.0
        return (BELL_RING_DEG * math.sin(math.pi * BELL_RING_SWINGS * t)
                * (1.0 - t) ** 1.4)

    def enterEvent(self, event):
        self.ring()
        super().enterEvent(event)

    def mousePressEvent(self, event):
        self.ring()
        super().mousePressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        size = float(BELL_ICON)
        box = QRectF(0, 0, size, size)
        box.moveCenter(QRectF(self.rect()).center())
        colour = QColor(theme.mix(theme.TEXT_MUTED, theme.TEXT, self._hover))
        paint_bell(painter, box, colour, self.swing())
        painter.end()


class _SectionPill(QWidget):
    """The white capsule over the section on screen, laid *over* the
    three buttons (it paints their icons again in black, clipped to
    itself), so the ink inverts exactly where the capsule is mid-slide.
    Mouse-transparent; the buttons under it still take every click."""

    def __init__(self, host, buttons):
        super().__init__(host, objectName="Bare")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._host = host
        self._buttons = buttons
        self._key = None
        self._from = None
        self._t = 1.0
        self._alpha = 0.0
        self._slide = SmoothTween(self, self._set_t, SECTION_SLIDE_MS)
        self._fade = SmoothTween(self, self._set_alpha, SECTION_FADE_MS)
        self.setGeometry(host.rect())
        host.installEventFilter(self)
        self.raise_()

    def _target(self):
        button = self._buttons.get(self._key)
        if button is None or not button.isVisible():
            return None
        return QRectF(button.geometry())

    def _rect(self):
        target = self._target()
        if target is None:
            return None
        start = self._from
        if start is None or self._t >= 1.0:
            return target
        t = self._t
        return QRectF(start.x() + (target.x() - start.x()) * t, target.y(),
                      start.width() + (target.width() - start.width()) * t,
                      target.height())

    def move_to(self, key):
        key = key if key in self._buttons else None
        if key == self._key:
            return
        # From wherever the capsule is, even mid-fade-in: a second press
        # inside the first one's 200ms still slides rather than jumps.
        was = self._rect() if self._key is not None else None
        self._key = key
        if key is not None and was is not None and self.isVisible():
            self._from = was
            self._t = 0.0
            self._slide.start(0.0, 1.0)
        else:
            self._slide.stop()
            self._from, self._t = None, 1.0
        target = 1.0 if key is not None else 0.0
        if self.isVisible():
            self._fade.start(self._alpha, target)
        else:
            self._fade.stop()
            self._alpha = target
        self.update()

    def _set_t(self, value):
        self._t = float(value)
        self.update()

    def _set_alpha(self, value):
        self._alpha = float(value)
        self.update()

    def eventFilter(self, obj, event):
        if obj is self._host and event.type() == QEvent.Type.Resize:
            self.setGeometry(self._host.rect())
            self.raise_()
        return False

    def paintEvent(self, _event):
        rect = self._rect()
        if rect is None or self._alpha <= 0.004:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        radius = float(theme.RADIUS_SM)
        fill = QColor(theme.ACCENT)
        fill.setAlphaF(self._alpha)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, radius, radius)
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip)
        dpr = float(self.devicePixelRatioF() or 1.0)
        for button in self._buttons.values():
            box = QRectF(button.geometry())
            if not box.intersects(rect):
                continue
            icon = button.icon_rect().translated(box.topLeft())
            if button.profile:
                rail_anim.paint(painter, button.profile, icon, button.story,
                                theme.ON_ACCENT, SECTION_ICON, dpr)
            else:
                ink = images.tinted_asset(theme.rail_icon(button.key),
                                          theme.ON_ACCENT, SECTION_ICON, dpr)
                if not ink.isNull():
                    painter.drawPixmap(icon.topLeft(), ink)
        painter.end()


def begin_window_drag(widget, event) -> bool:
    """Hand a left-press to Windows as a window move. Returns whether it
    started one.

    **Native, not a mouseMoveEvent adding up deltas**, because Aero Snap,
    Win+Arrow and drag-to-maximise are things Windows does during *its*
    move loop - a hand-rolled drag moves the window and nothing happens
    at the edges, which is the report of 26 August 2026 that
    `make_frameless` exists to answer.

    Shared rather than written twice: the window's own bar is not the
    only surface that should move the window. The player covers the
    whole window (player.immersive_host), so while it is up there is no
    bar on screen at all and a drag has nothing to land on - the owner's
    ask, 27 August 2026, "make the window draggable while playing and
    not in fullscreen mode".

    Full screen is excluded on purpose in both places: there is no frame
    to move there, and dragging one would only smear the picture."""
    if event.button() != Qt.MouseButton.LeftButton:
        return False
    window = widget.window()
    if window is None or _really_fullscreen(window):
        return False
    handle = window.windowHandle()
    if handle is None:
        return False
    handle.startSystemMove()
    return True


def _really_fullscreen(window) -> bool:
    """Full screen as the *screen* shows it, not only as Qt remembers it.

    **Qt's window state goes stale when Windows changes it behind Qt's
    back**, which is not a theory here - it is the measured cause of the
    dead maximise button (see restore_from_maximised, where Qt held the
    maximized flag over a window Windows had already restored).

    A stale full-screen flag is worse than a stale maximized one,
    because this gate reads it: Qt says full screen, the drag is
    refused, and the window then cannot be moved or snapped **on any
    page** until the app is restarted - which is the owner's report of
    27 August 2026, "it do not go full size or half the monitor even if
    I go back to the other pages".

    So the flag has to agree with the geometry. A window that really is
    full screen covers its screen; one that Qt merely believes is full
    screen does not, and that one is safe to drag."""
    if not window.isFullScreen():
        return False
    try:
        screen = window.screen()
        full = screen.geometry() if screen else None
    except (AttributeError, RuntimeError):
        full = None
    if full is None:
        return True         # cannot check - trust Qt rather than guess
    return window.geometry().contains(full)


class DragStrip(QWidget):
    """A bare strip whose empty parts move the window.

    Presses that land on a child - a button, a field - never reach here,
    so the controls keep working and only the gaps between them drag."""

    def mousePressEvent(self, event):
        if begin_window_drag(self, event):
            return
        super().mousePressEvent(event)


# **1367's header pill** - the owner's redesign, 1 October 2026. On 1367
# Studio's site the header is open at the top of a page and draws itself
# into a frosted capsule once the page scrolls (its own transition, read
# off the site: 0.6s on (.65,0,.35,1) for the size, 0.3s for the glass).
# The pages here are native web views, which paint over any Qt sibling,
# so this bar cannot float over the content the way 1367's does; the
# capsule forms *in place*, round the search field and its three
# buttons, and the group draws in by PILL_INSET as it does.
PILL_MS = 420
PILL_INSET = 12          # px the group draws in at full compaction
PILL_FILL_ALPHA = 20     # white over the bar ground, 0-255
PILL_EDGE_ALPHA = 46


class _PillGroup(QWidget):
    """The centred group, with the capsule painted behind it at `amount`
    (0 open, 1 compact). Paint only - the layout's margins are moved by
    TitleBar.set_compact."""

    def __init__(self, parent=None):
        super().__init__(parent, objectName="Bare")
        self.amount = 0.0
        # The two ends the capsule hugs - set by TitleBar. The group also
        # holds an empty balance holder left of the field (it keeps the
        # field centred in the window), and a capsule round the whole
        # group carried three buttons' width of nothing on its left
        # (photographed on the frozen build, 1 October 2026).
        self.first = None
        self.last = None

    def pill_rect(self) -> QRectF:
        """Where the capsule is drawn, in this widget's coordinates."""
        bounds = QRectF(self.rect()).adjusted(1.5, 3.5, -1.5, -3.5)
        box = QRectF(bounds)
        if self.first is not None and self.last is not None:
            pad = 7.0 * self.amount
            # Clamped to the group's own rect: a widget cannot paint
            # outside itself, and the buttons sit flush with its right
            # edge, so `+ pad` there drew a capsule with its end sheared
            # off - the owner's picture, 1 October 2026, "the search bar
            # seems not to be fully shown in the right side".
            box.setLeft(max(bounds.left(), self.first.geometry().left() - pad))
            box.setRight(min(bounds.right(), self.last.geometry().right() + pad))
        return box

    def paintEvent(self, event):
        if self.amount <= 0.001:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box = self.pill_rect()
        # A rounded box round the field and its buttons, not a capsule
        # (theme.RADIUS_CTL's note).
        radius = float(theme.RADIUS_CTL)
        fill = QColor(255, 255, 255, int(PILL_FILL_ALPHA * self.amount))
        edge = QColor(255, 255, 255, int(PILL_EDGE_ALPHA * self.amount))
        painter.setPen(QPen(edge, 1.0))
        painter.setBrush(fill)
        painter.drawRoundedRect(box, radius, radius)
        painter.end()


class TitleBar(QWidget):
    """Back on the left, one search field in the middle, the window
    buttons on the right.

    No wordmark: the owner asked for img 3's shape explicitly *without*
    its "Harbor" lettering, and the app's own mark already sits at the
    top of the sidebar directly below this.

    Owns no state - `back`, `minimise`, `maximise` and `close_window`
    are signals, and the window wires them to what it already had."""

    section = Signal(str)          # "saved" / "schedule" / "history"
    minimise = Signal()
    maximise = Signal()
    close_window = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, objectName="TitleBar")
        self.setFixedHeight(BAR_HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 0, 0)
        row.setSpacing(0)

        # **No Back button** - the owner's ask, 26 August 2026: remove it
        # entirely, full screen included. Going back was never only this
        # button and is not lost with it: Alt+Left, mouse button 4
        # (main._MouseNavFilter), Escape out of an overlay, and each
        # surface's own way out all still do it.
        #
        # The left group stays as empty space of the same width as the
        # window buttons opposite, because that is what centres the
        # field in the *window* rather than in the room left beside it -
        # the balance Home's header uses, and the thing that would
        # silently drift by half the difference if it were dropped.
        # The two side groups are the same width, which is what centres
        # the field in the *window* rather than in the room left beside
        # it - three section buttons on the left against three window
        # buttons on the right.
        side = 3 * WINDOW_BUTTON_SIZE + 4 * WINDOW_BUTTON_GAP
        left = QWidget(objectName="Bare")
        left_row = QHBoxLayout(left)
        left_row.setContentsMargins(0, 0, 0, 0)
        left_row.setSpacing(2)
        self.section_buttons = {}
        for key, label in SECTION_BUTTONS:
            # The same rounded square as the white one that slides over
            # them, so the hover wash and the lit state are one shape (a
            # wash of another shape peeked out behind it on the frozen
            # build). Not a capsule - theme.RADIUS_CTL's note.
            button = _SectionButton(key, radius=float(theme.RADIUS_SM),
                                    tint=theme.SURFACE, objectName="BarSection")
            button.setFixedSize(QSize(SECTION_BUTTON_WIDTH, 34))
            button.setToolTip(label)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            icon = images.tinted_asset(theme.rail_icon(key), theme.TEXT_MUTED,
                                       SECTION_ICON,
                                       float(self.devicePixelRatioF() or 1.0))
            if button.profile:
                pass        # drawn by rail_anim in its paintEvent
            elif not icon.isNull():
                button.setIcon(QIcon(icon))
                button.setIconSize(QSize(SECTION_ICON, SECTION_ICON))
            else:
                button.setText(label[0])
            button.clicked.connect(
                lambda _checked=False, k=key: self.section.emit(k))
            # The hand cursor, same as the window buttons below get.
            # Missed when these three moved up here off the tracker
            # pages, where their old header pills were widgets.Card and
            # got it for free - so the only three buttons in the app
            # that kept an arrow were these (the owner, 26 August 2026).
            use_hover_cursor(button)
            # Not into `left_row`: they live beside the search field in
            # both states now (see set_fullscreen). They are built here,
            # before the centre row exists, so they are collected and
            # placed a few lines below rather than built twice.
            self.section_buttons[key] = button
        left_row.addStretch(1)
        left.setFixedWidth(side)
        row.addWidget(left)
        self._left_group = left
        self._left_row = left_row

        row.addStretch(1)
        # The field and the three section buttons beside it, in both
        # states - see set_fullscreen.
        centre = _PillGroup()
        centre_row = QHBoxLayout(centre)
        centre_row.setContentsMargins(0, 0, 0, 0)
        centre_row.setSpacing(8)
        self._centre_row = centre_row
        # Balances the section buttons that join this row in full
        # screen, so the *field* stays centred in the window rather than
        # the field-plus-buttons group - which would push the field left
        # of centre by half the buttons' width.
        # **A fixed-width holder on each side of the field, the same
        # width.** Letting the buttons sit loose in this row and
        # balancing them with a spacer was measured 36px out: the field
        # hits its own maximum width, the leftover goes to the stretches
        # rather than to the spacer, and the symmetry is lost. Two
        # containers of identical fixed width cannot drift.
        balance_width = 3 * SECTION_BUTTON_WIDTH + 2 * 6
        self._centre_balance = QWidget(objectName="Bare")
        self._centre_balance.setFixedWidth(balance_width)
        centre_row.addWidget(self._centre_balance)
        self.search = search_field("Search everything...")
        self.search.setObjectName("TopSearch")
        # **Nothing automatic may focus this field** - a press on it and
        # Ctrl+F do, both explicitly (main.eventFilter, main's Ctrl+F).
        # When the window activates with no focus widget Qt hands the
        # keyboard to the first tab-focusable widget, and this was it:
        # measured 2 October 2026, it took focus 0.64s after launch. Click
        # focus fixed every launch measured here, and he still saw it on a
        # full-screen start that would not reproduce; NoFocus shuts every
        # automatic route at once, and main logs any focus that arrives
        # some other way so his log names it.
        self.search.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.search.setFixedHeight(SEARCH_HEIGHT)
        self.search.setMinimumWidth(SEARCH_MIN_WIDTH)
        # One maximum, in both states - see set_fullscreen_search_width
        # for the measurement that collapsed the two.
        self.search.setMaximumWidth(SEARCH_MAX_WIDTH)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding,
                                  QSizePolicy.Policy.Fixed)
        centre_row.addWidget(self.search, stretch=3)
        self._centre_buttons = QWidget(objectName="Bare")
        self._centre_buttons.setFixedWidth(balance_width)
        buttons_row = QHBoxLayout(self._centre_buttons)
        buttons_row.setContentsMargins(0, 0, 0, 0)
        buttons_row.setSpacing(6)
        self._centre_buttons_row = buttons_row
        # Where the three of them actually go, in windowed and in full
        # screen alike. set_fullscreen only ever re-adds them, and it
        # runs on a *change* of state - so without this the first frame
        # of a windowed launch would have shown them nowhere at all.
        for button in self.section_buttons.values():
            buttons_row.addWidget(button)
        centre_row.addWidget(self._centre_buttons)
        # The sliding white capsule over whichever of the three is the
        # section on screen (set_active_section).
        self._section_pill = _SectionPill(self._centre_buttons,
                                          self.section_buttons)
        centre.first = self.search
        centre.last = self._centre_buttons
        self._centre_group = centre
        row.addWidget(centre, stretch=3)
        row.addStretch(1)

        right = QWidget(objectName="Bare")
        right_row = QHBoxLayout(right)
        # Breathing room around the discs, the way the reference has it -
        # they were a flush strip and had none. The right margin is what
        # keeps the close button off the window's own edge.
        #
        # **And that has a cost worth writing down**: measured 28 August
        # 2026, the outermost pixel column of a maximised window is not
        # delivered to Qt at all (underMouse False at x=right, True one
        # pixel in), so throwing the pointer into the very corner never
        # reached the old flush button either. This margin does not
        # create that; it does mean the corner is now empty by design
        # rather than by accident.
        right_row.setContentsMargins(0, 0, WINDOW_BUTTON_GAP, 0)
        right_row.setSpacing(WINDOW_BUTTON_GAP)
        right_row.addStretch(1)
        self._min_btn = self._window_button(MINIMISE_GLYPH, "Minimise",
                                            self.minimise.emit)
        self._max_btn = self._window_button("", "Maximise",
                                            self.maximise.emit)
        self._max_btn.setIconSize(QSize(WINDOW_BUTTON_SIZE, WINDOW_BUTTON_SIZE))
        self._apply_max_mark(False)
        self._close_btn = self._window_button(CLOSE_GLYPH, "Close",
                                              self.close_window.emit,
                                              name="WindowClose")
        for button in (self._min_btn, self._max_btn, self._close_btn):
            right_row.addWidget(button)
        right.setMinimumWidth(side)
        row.addWidget(right)
        self._right_group = right
        self._row = row
        # The two flexible gaps either side of the centred group. They
        # are what balances the section buttons against the window
        # buttons when the bar is a full-width strip; in full screen the
        # bar is sized to hug its content and there is nothing left to
        # balance, so they only take width away from the field - the
        # centre had 3/5 of the bar and the field measured 548px of a
        # 1100px allowance because of them.
        self._flex = [i for i in range(row.count())
                      if row.itemAt(i) is not None
                      and row.itemAt(i).spacerItem() is not None]

    def set_fullscreen(self, on: bool):
        """Full screen's arrangement: the field centred with Saved,
        Schedule and History immediately to its right, and the window's
        own buttons gone entirely.

        The owner's ask, 26 August 2026, pointing at Home's header - the
        field sits in the gap between "Good Evening" and the clock, and
        the three buttons follow it. Windowed keeps the design it has
        always had; only this state rearranges.

        Full screen has no use for minimise, maximise or close: there is
        no frame to restore and Escape and F11 both leave. Hiding them
        is what he asked for ("hide these buttons completely only while
        in fullscreen"), and it is also what frees the width the centred
        group needs.

        The buttons are moved between two live layouts rather than being
        duplicated - three widgets carrying tooltips, an event filter
        and a connected signal each, and a second set would double every
        one of those."""
        on = bool(on)
        if on == getattr(self, "_fullscreen", False):
            return
        # The page menu travels with the field: the left group is hidden
        # in full screen, and a full-screen app with no way to change
        # page would be a trap. Moved, not duplicated, for the reason the
        # section buttons below are.
        nav = getattr(self, "_nav", None)
        if nav is not None:
            if on:
                self._left_row.removeWidget(nav)
                self._centre_row.insertWidget(0, nav)
                nav.mark.hide()
            else:
                self._centre_row.removeWidget(nav)
                self._left_row.insertWidget(0, nav)
                nav.mark.setVisible(not getattr(nav, "_dense", False))
            nav.show()
        if not on:
            # Back to being laid out rather than pinned. With the page menu
            # on the bar the field keeps a floor: at 0 it squeezed to "S..."
            # beside the menu (photographed on the frozen build, 19 October
            # 2026, after one trip through full screen).
            self.search.setMinimumWidth(
                SEARCH_MIN_WIDTH_WITH_NAV if getattr(self, "_nav", None) else 0)
            self.search.setMaximumWidth(SEARCH_MAX_WIDTH)
        self._fullscreen = on
        # **The arrangement no longer changes with the state**, 28 August
        # 2026, the owner: "make the search bar and the saved/history/
        # schedule icons while non-fullscreen, exactly the same as if
        # fullscreened". The centred field with the three section buttons
        # immediately to its right was full screen's own layout and
        # windowed kept an older one, so the bar reshuffled itself every
        # time F11 was pressed - two designs to keep in step, and the one
        # you saw depended on a state that has nothing to do with where a
        # search box belongs.
        #
        # What is left as a difference is what full screen genuinely has
        # no use for: minimise, maximise and close, since there is no
        # frame to restore and Escape and F11 both leave. Everything
        # below this line is still keyed on `on` for that reason.
        # Already in that row since __init__ - re-adding them here was for
        # an older windowed layout that kept them elsewhere, and once the
        # row also holds Downloads and Settings (add_utility) a re-add
        # would move the three to its end.
        for button in self.section_buttons.values():
            button.setVisible(button.key in self._sections_on_bar())
        self._centre_balance.setVisible(getattr(self, "_nav", None) is None)
        self._centre_buttons.setVisible(True)
        self.search.setMaximumWidth(SEARCH_MAX_WIDTH)
        # **The stretch still differs, and that is not an arrangement.**
        # Full screen hugs its content (main._position_fullscreen_bar
        # sizes the bar to it, so the empty half stops eating clicks -
        # the measured Watch/Read and Clear Finished bug); windowed sits
        # in a strip of its own and has to fill it, or the field collapses
        # to its size hint. Measured with the stretch removed from both:
        # the first windowed frame gave the field 366px where 812 was
        # right. Same layout, same widths available - only who hands out
        # the leftover.
        for index in self._flex:
            self._row.setStretch(index, 0 if on else 1)
        # **The empty half of the bar stops eating clicks**, and this is
        # not a nicety - it was a bug the owner hit twice.
        #
        # Overlaid, the bar lies across the page's header row, and an
        # invisible widget still hit-tests. Measured with a full-width
        # bar: the Watch/Read tabs on Saved and the Downloads page's
        # Clear Finished button were *0 of 3* reachable, every click
        # landing on TitleBar - his "the watch and read tabs cannot be
        # pressed" and "clear finished cannot be pressed", one cause,
        # full screen only.
        #
        # WA_TransparentForMouseEvents on the bar itself was tried first
        # and is wrong: it takes the bar's *own* children out of hit
        # testing too, and measured the search field and all three
        # section buttons unreachable. So the attribute goes only on the
        # balance spacer, which is genuinely empty, and the real fix is
        # that main._position_fullscreen_bar sizes the bar to hug its
        # content instead of spanning the window.
        if not on:
            self.clearMask()
        self._left_group.setVisible(not on)
        self._right_group.setVisible(not on)
        # Transparent over the page in full screen - it is sitting on
        # the page's own header row there, not in a strip of its own.
        self.setProperty("chrome", "fullscreen" if on else "windowed")
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def set_active_section(self, key):
        """Light Saved, Schedule or History - or none, for any other
        page. The capsule slides from the one lit before."""
        if key not in self._sections_on_bar():
            key = None
        self._section_pill.move_to(key)

    def _sections_on_bar(self) -> set:
        shown = getattr(self, "_sections_shown", None)
        return set(self.section_buttons) if shown is None else set(shown)

    def set_sections_shown(self, shown):
        """Saved / Schedule / History on this bar, or not - Preferences
        can move them to the foot of the sidebar (main.
        apply_sections_placement). The holder beside the field is resized
        to what is left in it and the balance on the other side follows,
        so the field stays centred either way."""
        # The keys still on this bar - each of the three can be moved on
        # its own (app_settings.get_sidebar_sections).
        self._sections_shown = {k for k in shown if k in self.section_buttons}
        for key, button in self.section_buttons.items():
            button.setVisible(key in self._sections_shown)
        self._section_pill.move_to(None)
        row = self._centre_buttons_row
        widgets = [row.itemAt(i).widget() for i in range(row.count())]
        widgets = [w for w in widgets if w is not None and not w.isHidden()]
        width = sum(w.width() for w in widgets) + row.spacing() * max(0, len(widgets) - 1)
        # Never narrower than the bell on the field's other side: with the
        # three gone and nothing else here, the bell alone pushed the field
        # 43px right of the window's centre (measured on the frozen build).
        bell = getattr(self, "bell", None)
        if bell is not None and not bell.isHidden():
            width = max(width, bell.width() + self._centre_row.spacing())
        self._centre_buttons.setFixedWidth(width)
        self._rebalance()

    def set_nav(self, nav):
        """Put the page menu (helpers/top_nav) at the bar's left end -
        the sidebar's replacement, 19 October 2026.

        The left group was an empty holder the width of the window
        buttons, kept only to centre the field in the window. The menu
        takes it, so it stops being fixed-width, and the balance holder
        beside the field goes too: with a menu on the left there is no
        symmetry left to keep, and at the 1280px default window the
        balance alone was the 232px the field needed."""
        self._nav = nav
        left = self._left_group
        left.setMinimumWidth(0)
        left.setMaximumWidth(16777215)
        self._left_row.insertWidget(0, nav)
        self._centre_balance.setVisible(False)
        self.search.setMinimumWidth(SEARCH_MIN_WIDTH_WITH_NAV)

    def add_utility(self, button):
        """Downloads or Settings, after Saved / Schedule / History - they
        lived at the foot of the sidebar, and they are in this row rather
        than by the window buttons because this row survives full screen
        and the window buttons do not."""
        self._centre_buttons_row.addWidget(button)
        grown = self._centre_buttons.width() + button.width() + \
            self._centre_buttons_row.spacing()
        self._centre_buttons.setFixedWidth(grown)
        self._rebalance()

    def add_bell(self, bell):
        """The notifications bell, directly left of the field (the owner's
        ask, 7 November 2026). In the row itself rather than in the empty
        balance holder, because that holder is hidden in full screen and
        the bell has to stay; the holder gives up the bell's width instead
        (_rebalance), so the field does not move."""
        self.bell = bell
        self._centre_row.insertWidget(self._centre_row.indexOf(self.search), bell)
        self._rebalance()

    def set_bell_visible(self, shown: bool):
        bell = getattr(self, "bell", None)
        if bell is None:
            return
        bell.setVisible(bool(shown))
        if getattr(self, "_sections_shown", None) is not None:
            self.set_sections_shown(self._sections_shown)   # floor: the bell's width
        self._rebalance()
        self.apply_fullscreen_mask()

    def _rebalance(self):
        """The left holder matches the buttons on the right, less whatever
        sits left of the field in the row itself - the bell - so the field
        stays centred in the window with or without it."""
        width = self._centre_buttons.width()
        bell = getattr(self, "bell", None)
        if bell is not None and not bell.isHidden():
            width -= bell.width() + self._centre_row.spacing()
        self._centre_balance.setFixedWidth(max(0, width))

    def _remember_search_width(self):
        """Keep the windowed field's width, for full screen to match.

        **Recorded continuously, not when F11 is pressed.** Reading it at
        the moment of the switch is what the first attempt did, and it
        read the wrong number: `set_fullscreen` runs from the window's
        changeEvent, by which point the window is *already* full screen
        and the bar has been re-laid out - measured, it remembered 760
        where the windowed field had been 370. So the last width the bar
        had while it was genuinely windowed is what gets kept."""
        if getattr(self, "_fullscreen", False):
            return
        width = self.search.width()
        if width > 0:
            self._windowed_search_width = width

    def resizeEvent(self, event):
        super().resizeEvent(event)
        nav = getattr(self, "_nav", None)
        if nav is not None:
            nav.set_dense(self.width() < NAV_DENSE_BELOW)
        # Off a zero timer: the field's own width is not settled until
        # the layout has run, and this fires before it.
        QTimer.singleShot(0, self._remember_search_width)

    def _apply_max_mark(self, maximised: bool):
        """Put the right drawn mark on the maximise button.

        Cached per state, because this is called on every maximise and
        restore and each call would otherwise repaint an icon that has
        not changed."""
        key = "restore" if maximised else "maximise"
        cache = getattr(self, "_max_marks", None)
        if cache is None:
            cache = self._max_marks = {}
        if key not in cache:
            cache[key] = (_window_mark_icon(key, theme.TEXT_MUTED),
                          _window_mark_icon(key, theme.TEXT))
        self._max_btn.set_hover_icons(*cache[key])

    def _window_button(self, glyph, tip, slot, name="WindowButton"):
        """One of the three, as a disc rather than a full-height slab.

        The owner's ask, 28 August 2026, with a picture: three separate
        round buttons, each on its own dark circle, rather than the
        edge-to-edge Windows-caption strip they were. They keep
        everything else they had - the drifting hover, the red on close,
        the arrow cursor - only the shape and the resting fill change.

        `radius` is half the size, which is what makes a square a
        circle; the resting fill is what makes it visible before the
        pointer arrives, since the hover fill alone left three invisible
        glyphs floating in the bar."""
        button = DriftButton(glyph, radius=WINDOW_BUTTON_SIZE / 2.0,
                             tint=(theme.DANGER if name == "WindowClose"
                                   else theme.SURFACE_HOVER),
                             objectName=name)
        button.resting = WINDOW_BUTTON_FILL
        # 7pt, from 9: "make the icons inside the buttons smaller" - the
        # owner, 7 September 2026, with a picture of the three.
        button.setFont(theme.icon_font(7))
        button.setFixedSize(QSize(WINDOW_BUTTON_SIZE, WINDOW_BUTTON_SIZE))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        # **No pointing hand on these three**, 28 August 2026, the
        # owner: "make the hoover cursor on the upper bar buttons
        # max/min/X a normal mouse not a finger pointing". Minimise,
        # maximise and close are window *chrome*, not content - every
        # other app on this desktop leaves the arrow over them, and the
        # hand is what this app uses to mark the things a page offers.
        # The three section buttons beside them keep it (see the note
        # where they are built): those open pages.
        return button

    def mousePressEvent(self, event):
        """A press on the bare bar starts a **native** drag, so Aero
        Snap, Win+Arrow and drag-to-maximise all still happen - Windows
        is doing the dragging, not a mouseMoveEvent adding up deltas.

        Presses on the field and the buttons never arrive here: those
        widgets accept their own."""
        if begin_window_drag(self, event):
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        """What a double-click on a caption has always meant - except in
        full screen, where it meant leaving it.

        The owner's ask, 26 August 2026: "do not make the double click
        exit the fullscreen mode". There is no caption to restore there,
        and the maximise this emitted went on to call showMaximized,
        which drops the window straight out of full screen."""
        if (event.button() == Qt.MouseButton.LeftButton
                and not self.window().isFullScreen()):
            self.maximise.emit()
            return
        super().mouseDoubleClickEvent(event)

    def apply_fullscreen_mask(self):
        """Let clicks through every part of the overlaid bar except the
        field and the three buttons.

        **A mask, because the two obvious answers both fail**, and both
        were measured on the way here:

          * Sizing the bar to hug its content is not enough once the
            field is allowed 1100px - the bar is then 1428 wide, its
            left edge lands on the page's own header row, and the Read
            tab underneath it measured unreachable.
          * WA_TransparentForMouseEvents on the bar takes its *own*
            children out of hit testing with it - Qt does not descend
            into a transparent widget - and measured 0 of 4 for the
            field and the three buttons.

        A mask sets the input region as well as the painted one, so the
        gaps stop existing as far as the mouse is concerned while the
        controls keep working normally. Re-applied on every reposition,
        because the rects move with the window."""
        if not getattr(self, "_fullscreen", False):
            self.clearMask()
            return
        layout = self.layout()
        if layout is not None:
            layout.activate()
        region = QRegion()
        for widget in (self.search, self._centre_buttons,
                       getattr(self, "_nav", None), getattr(self, "bell", None)):
            if widget is None or not widget.isVisible():
                continue
            top_left = widget.mapTo(self, QPoint(0, 0))
            rect = QRect(top_left, widget.size())
            # A couple of pixels of slack, so a click on the very edge
            # of the field is not lost to rounding.
            region = region.united(QRegion(rect.adjusted(-2, -2, 2, 2)))
        # **The capsule is part of the bar while it shows.** The owner, 1
        # October 2026, with a picture of full screen: "the search bar in
        # FS is still separated". The mask also clips *painting*, so the
        # capsule showed only inside the field's and the buttons' own
        # rects - a boxed field with its end cut square, and a capsule
        # round the buttons alone. One rounded rect covering both, from
        # the capsule's own geometry, joins them.
        group = getattr(self, "_centre_group", None)
        if group is not None and getattr(group, "amount", 0.0) > 0.001:
            pill = group.pill_rect().toAlignedRect()
            pill.translate(group.mapTo(self, QPoint(0, 0)))
            region = region.united(QRegion(pill.adjusted(-1, -1, 1, 1)))
        if region.isEmpty():
            self.clearMask()
        else:
            self.setMask(region)

    def set_fullscreen_search_width(self, room: int) -> int:
        """Give the field a share of the room the page actually has.

        The owner's ask, 26 August 2026: unfolding the sidebar should
        take a little off it. The page loses 148px when the rail opens,
        and a field pinned at its maximum ignored that entirely - it
        stayed the same width in a narrower page. A share of the room
        instead, floored at the windowed width so it can never come out
        narrower there than it is when not full screen.

        **Capped at the windowed maximum, 28 August 2026**, the owner:
        "make the search bar size in the Fullscreen same size as in the
        non-Fullscreen". It used to be capped at
        SEARCH_MAX_WIDTH_FULLSCREEN, which is half as wide again, and
        measured on this machine that is exactly the jump he is
        describing:

            windowed 1400px window   field  370px
            windowed 2000px window   field  730px
            full screen              field 1060px

        The windowed field grows with the window and tops out at
        SEARCH_MAX_WIDTH; sharing the same ceiling is what makes the two
        states land on the same field rather than on two designs. The
        share arithmetic stays, so unfolding the rail still takes a
        little off it."""
        # **And then pinned to the width the windowed bar actually had.**
        # Sharing the ceiling was not enough: windowed is laid out by the
        # row's stretch and full screen by this share, so on a 2048px
        # screen they still landed 682 against 760. The remembered
        # number is the only thing that makes them the *same* rather
        # than merely similar - it is literally the field the user was
        # looking at a moment before pressing F11.
        wanted = max(SEARCH_MAX_WIDTH,
                     min(SEARCH_MAX_WIDTH, int(room * FULLSCREEN_SEARCH_SHARE)))
        remembered = getattr(self, "_windowed_search_width", 0)
        if remembered:
            wanted = remembered
        if wanted != self.search.maximumWidth():
            self.search.setMaximumWidth(wanted)
        self.search.setFixedWidth(wanted)
        return wanted

    def set_compact(self, on: bool):
        """Draw the capsule in (the page has scrolled) or open it out
        (back at the top). Retargets from wherever it is, so a page that
        crosses the line twice in a second does not queue two runs."""
        target = 1.0 if on else 0.0
        if getattr(self, "_compact_to", 0.0) == target:
            return
        self._compact_to = target
        tween = getattr(self, "_pill_tween", None)
        if tween is None:
            tween = SmoothTween(self, self._apply_compact, PILL_MS)
            self._pill_tween = tween
        tween.start(self._centre_group.amount, target)

    def _apply_compact(self, amount):
        amount = max(0.0, min(1.0, float(amount)))
        self._centre_group.amount = amount
        # The field drops its own box halfway in, and takes it back
        # halfway out (theme, TopSearch[compact]). Once per crossing - a
        # re-polish is a style pass, not something to do every frame.
        boxed = amount < 0.5
        if boxed != getattr(self, "_search_boxed", True):
            self._search_boxed = boxed
            self.search.setProperty("compact", not boxed)
            self.search.style().unpolish(self.search)
            self.search.style().polish(self.search)
            self.search.update()
        # Full screen pins the field to a width (set_fullscreen_search_
        # width), so drawing the group in there only squeezed the field
        # against the buttons; the capsule alone does the work.
        inset = 0 if getattr(self, "_fullscreen", False)             else int(round(PILL_INSET * amount))
        self._centre_row.setContentsMargins(inset, 0, inset, 0)
        self._centre_group.update()
        if getattr(self, "_fullscreen", False):
            self.apply_fullscreen_mask()

    def fullscreen_width(self) -> int:
        """How wide the bar needs to be when it is overlaying a page -
        the centred group and nothing more, so everything either side of
        it belongs to the page underneath.

        Read off the field's *current* maximum, not the constant: it
        follows the page width now (see set_fullscreen_search_width) and
        a bar sized from the cap would leave a dead margin whenever the
        field is under it."""
        nav = getattr(self, "_nav", None)
        if nav is not None:
            balance = nav.sizeHint().width()
        else:
            balance = self._centre_balance.width() or SECTION_BUTTON_WIDTH * 3 + 12
        bell = getattr(self, "bell", None)
        if bell is not None and not bell.isHidden():
            # The balance gave up this much to the bell (_rebalance).
            balance += bell.width() + self._centre_row.spacing()
        return (balance
                + self.search.maximumWidth()
                + self._centre_buttons.width()
                + self._centre_row.spacing() * 2
                + 24)

    def set_maximised(self, maximised: bool):
        """Swap the middle glyph. Restore and maximise are different
        shapes in the icon font, and a bar still showing "maximise" on a
        maximised window is the piece of this people notice first."""
        self._apply_max_mark(maximised)
        self._max_btn.setToolTip("Restore" if maximised else "Maximise")
