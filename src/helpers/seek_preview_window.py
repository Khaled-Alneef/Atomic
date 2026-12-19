"""The small picture that rides over the player's seek bar.

His ask, 19 December 2026: *"shows a small images from the seeker hovered
seconds, and make it smooth as hell"*. helpers/seek_preview takes the pictures;
this draws them.

**A native child composed per pixel**, like the bars and for their reason
(player_top_bar_live_patch): mpv's picture is a native window, and only
UpdateLayeredWindow puts something with round corners and a soft edge over it.

**Moved and drawn once a refresh**, on the shared vblank ticker, from the last
place the pointer was - not from the mouse's own events, which come at the
mouse's rate. The image and its bitmap are kept for the window's life, so a frame is a
paint of a 290px square, a copy and one call; nothing is allocated. FOLLOW_S takes the mouse's own steps out of the motion and is too
short to be felt as lag.

**The time is always right; the picture may be a moment behind.** With nothing
near enough to show, the last picture stays HOLD_S and then folds away, leaving
the time alone, rather than an empty box over the film.
"""

import ctypes
import math
import time
from collections import OrderedDict

from PyQt6.QtCore import QObject, QRectF, Qt, QTimer, pyqtSignal as Signal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QBrush
from PyQt6.QtWidgets import QWidget

from . import logs, seek_preview, theme, widgets
from . import player_top_bar_live_patch as layered

# Logical pixels.
PICTURE_W = 264
MARGIN = 14                 # room for the shadow
LABEL_GAP = 8
LABEL_H = 26
EDGE_GAP = 12               # kept from the window's sides
ABOVE_BAR = 8               # between the time and the strip
RADIUS = 10.0

FOLLOW_S = 0.016
FADE_IN_S = 0.11
FADE_OUT_S = 0.13
BLEND_S = 0.12
RISE_PX = 8.0
HOLD_S = 0.25

_user32 = layered._user32
_gdi32 = layered._gdi32
_user32.SetWindowPos.restype = ctypes.c_int
_user32.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_uint)
_user32.GetParent.restype = ctypes.c_void_p
_user32.GetParent.argtypes = (ctypes.c_void_p,)
_user32.MapWindowPoints.argtypes = (ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.POINTER(layered._POINT), ctypes.c_uint)
_gdi32.GdiFlush.argtypes = ()
_SWP = 0x0001 | 0x0004 | 0x0010 | 0x0200    # NOSIZE, NOZORDER, NOACTIVATE, NOOWNERZORDER
_WS_EX_TRANSPARENT = 0x20


class _Surface:
    """What Qt paints, and the 32-bit DIB of it UpdateLayeredWindow reads."""

    def __init__(self, width, height, ratio):
        self.size = (width, height)
        self.ratio = ratio
        header = layered._BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(header)
        header.biWidth, header.biHeight = width, -height
        header.biPlanes, header.biBitCount = 1, 32
        header.biCompression = layered.BI_RGB
        screen = _user32.GetDC(None)
        self._dc = _gdi32.CreateCompatibleDC(screen)
        bits = ctypes.c_void_p()
        self._bitmap = _gdi32.CreateDIBSection(
            screen, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        _user32.ReleaseDC(None, screen)
        if not self._bitmap or not bits:
            raise OSError("no bitmap for the seek preview")
        self._old = _gdi32.SelectObject(self._dc, self._bitmap)
        # Copied across in push, not shared: PyQt takes any memory it is given
        # as read-only, so the first paint goes to a copy of its own and the
        # bitmap stays blank with every call answering success (measured with
        # four kinds of pointer).
        self._bits = bits.value
        self.image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        self.image.setDevicePixelRatio(ratio)

    def push(self, hwnd, alpha):
        _gdi32.GdiFlush()
        ctypes.memmove(self._bits, int(self.image.constBits()),
                       self.size[0] * self.size[1] * 4)
        size = layered._SIZE(*self.size)
        origin = layered._POINT(0, 0)
        blend = layered._BLENDFUNCTION(layered.AC_SRC_OVER, 0,
                                       max(0, min(255, int(alpha))),
                                       layered.AC_SRC_ALPHA)
        return bool(_user32.UpdateLayeredWindow(
            hwnd, None, None, ctypes.byref(size), self._dc,
            ctypes.byref(origin), 0, ctypes.byref(blend), layered.ULW_ALPHA))

    def free(self):
        self.image = None
        _gdi32.SelectObject(self._dc, self._old)
        _gdi32.DeleteObject(self._bitmap)
        _gdi32.DeleteDC(self._dc)


def _toward(value, goal, step):
    return min(goal, value + step) if value < goal else max(goal, value - step)


class SeekPreview(QObject):
    """One per player page. `hover` / `leave` from the seek bar, `play` when a
    file is on screen, `reset` when it is being left, `close` with the page."""

    _arrived = Signal()

    def __init__(self, player, page):
        super().__init__(page)
        self._page = page
        self._format = player._format_time
        self.widget = QWidget(page)
        self.widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        player._make_native(self.widget)
        self.widget.hide()
        self._arrived.connect(self._on_picture)
        self._source = None
        self._path = None
        self._surface = None
        self._cards = OrderedDict()     # id(jpeg) -> (jpeg, card)
        self._aspect = 9.0 / 16.0
        self._seconds = 0.0
        self._goal_x = self._x = 0.0
        self._bar_top = 0
        self._hovering = False
        self._alpha = 0.0
        self._card = self._was = None
        self._card_alpha = 0.0
        self._blend = 1.0
        self._missing_since = None
        self._ticker = None
        self._ticked_at = 0.0
        self._frames = []
        self._worst_paint = 0.0
        # Only when the screen's own clock is not to be had.
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._font = QFont("Cascadia Mono")
        self._font.setStyleHint(QFont.StyleHint.Monospace)
        self._font.setPixelSize(14)

    # -- from the player -------------------------------------------------
    def play(self, path):
        """The file mpv is playing now. Asked on every move of the pointer."""
        if path == self._path:
            return
        self._path = path
        spec = seek_preview.source_for(path)
        if spec is not None:
            # Which film or episode it is, for PreviewSource._borrow.
            spec.update(season=getattr(self._page, "season", None),
                        episode=getattr(self._page, "episode", None),
                        title=(getattr(self._page, "entry", None) or {}).get("title"))
        if self._source is None:
            if spec is None:
                return
            self._source = seek_preview.PreviewSource(
                self._arrived.emit, self._playhead, self._buffered)
        self._source.set_source(spec)

    def _playhead(self):
        return float(getattr(self._page, "_position", 0.0) or 0.0)

    def _buffered(self):
        """Seconds of the film mpv holds past the playhead."""
        return float(getattr(self._page, "_buffered_to", 0.0) or 0.0) - self._playhead()

    def reset(self):
        self.leave()
        self._path = None
        self._say_pace()
        self._cards.clear()
        self._card = self._was = None
        self._card_alpha = 0.0
        if self._source is not None:
            self._source.set_source(None)

    def close(self):
        self._hovering = False
        self._stop()
        self._say_pace()
        source, self._source = self._source, None
        if source is not None:
            source.close()
        try:
            self.widget.hide()
        except RuntimeError:
            pass
        if self._surface is not None:
            self._surface.free()
            self._surface = None

    def hover(self, x, bar_top, seconds):
        """The pointer is over the strip at `x` (the page's own logical
        pixels), which is `seconds` into the film."""
        self._goal_x = float(x)
        self._bar_top = int(bar_top)
        self._seconds = float(seconds)
        if not self._hovering:
            self._hovering = True
            if self._alpha <= 0.0:
                self._x = self._goal_x      # appears where the pointer is
        if self._source is not None and self._source.available():
            self._source.want(self._seconds)
        self._choose()
        self._start()

    def leave(self):
        if not self._hovering:
            return
        self._hovering = False
        if self._source is not None:
            self._source.rest()
        self._start()

    def moving(self):
        return self._ticker is not None or self._timer.isActive()

    # -- which picture ---------------------------------------------------
    def _on_picture(self):
        if self._hovering and self._source is not None:
            self._choose()
            self._start()

    def _choose(self):
        jpeg = None
        if self._source is not None and self._source.available():
            jpeg, _right = self._source.pictures.best(self._seconds)
        card = self._card_for(jpeg) if jpeg is not None else None
        if card is None:
            if self._missing_since is None:
                self._missing_since = time.monotonic()
            return
        self._missing_since = None
        if card is self._card:
            return
        # A picture that lands mid-blend starts from the one that was arriving.
        self._was = self._card if self._card_alpha > 0.0 else None
        self._card = card
        self._blend = 0.0 if self._was is not None else 1.0

    def _card_for(self, jpeg):
        """The picture at the size it is drawn, its corners round and its edge
        lit - done once a picture, so a frame only lays it down."""
        held = self._cards.get(id(jpeg))
        if held is not None:
            self._cards.move_to_end(id(jpeg))
            return held[1]
        picture = QImage.fromData(jpeg)
        if picture.isNull():
            return None
        aspect = picture.height() / max(1, picture.width())
        if abs(aspect - self._aspect) > 0.004:
            self._aspect = aspect
            self._cards.clear()
        ratio = self._ratio()
        width, height = PICTURE_W, self._picture_h()
        picture = picture.scaled(
            round(width * ratio), round(height * ratio),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        card = QImage(picture.size(), QImage.Format.Format_ARGB32_Premultiplied)
        card.fill(0)
        painter = QPainter(card)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(picture))
        painter.drawRoundedRect(QRectF(card.rect()), RADIUS * ratio, RADIUS * ratio)
        edge = QColor(theme.TEXT_OVER_MEDIA)
        edge.setAlpha(70)
        painter.setPen(QPen(edge, ratio))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        inset = ratio / 2.0
        painter.drawRoundedRect(
            QRectF(card.rect()).adjusted(inset, inset, -inset, -inset),
            RADIUS * ratio - inset, RADIUS * ratio - inset)
        painter.end()
        card.setDevicePixelRatio(ratio)
        self._cards[id(jpeg)] = (jpeg, card)    # the bytes held, so the id is its own
        while len(self._cards) > 64:
            self._cards.popitem(last=False)
        return card

    # -- the clock -------------------------------------------------------
    def _ratio(self):
        return float(self.widget.devicePixelRatioF() or 1.0)

    def _picture_h(self):
        return round(PICTURE_W * self._aspect)

    def _start(self):
        if self.moving():
            return
        self._ticked_at = 0.0
        ticker = widgets._vblank_ticker_for_use()
        if ticker is None:
            self._timer.start(widgets.screen_tick_ms(self._page))
            return
        self._ticker = ticker
        ticker.tick.connect(self._tick)
        ticker.acquire()

    def _stop(self):
        self._timer.stop()
        ticker, self._ticker = self._ticker, None
        if ticker is not None:
            try:
                ticker.tick.disconnect(self._tick)
            except (TypeError, RuntimeError):
                pass
            ticker.release()

    def _tick(self):
        if not self.moving():
            return          # a tick already queued when the clock was let go
        try:
            self._frame()
        except RuntimeError:
            self._stop()    # the page went away under it

    def _frame(self):
        now = time.monotonic()
        gap = now - self._ticked_at if self._ticked_at else 0.0
        self._ticked_at = now
        step = min(gap, 0.05)
        before = (self._x, self._alpha, self._card_alpha, self._blend)

        self._x += (self._goal_x - self._x) * (1.0 - math.exp(-step / FOLLOW_S))
        if abs(self._goal_x - self._x) < 0.2:
            self._x = self._goal_x
        self._alpha = _toward(self._alpha, 1.0 if self._hovering else 0.0,
                              step / (FADE_IN_S if self._hovering else FADE_OUT_S))
        gone = (self._missing_since is not None
                and now - self._missing_since > HOLD_S)
        self._card_alpha = _toward(
            self._card_alpha, 1.0 if self._card is not None and not gone else 0.0,
            step / BLEND_S)
        self._blend = _toward(self._blend, 1.0, step / BLEND_S)
        if self._blend >= 1.0:
            self._was = None

        if self._alpha <= 0.0 and not self._hovering:
            self._stop()
            self.widget.hide()
            self._card = self._was = None
            self._card_alpha = 0.0
            return
        started = time.perf_counter()
        self._draw()
        self._worst_paint = max(self._worst_paint, time.perf_counter() - started)
        if gap and len(self._frames) < 20000:
            self._frames.append(gap)
        # Never on the clock's first tick, when no time has passed for anything
        # to have moved in.
        if (gap and before == (self._x, self._alpha, self._card_alpha, self._blend)
                and (self._missing_since is None or gone)):
            self._stop()        # at rest; the next move or picture wakes it

    # -- the picture of the picture --------------------------------------
    def _draw(self):
        ratio = self._ratio()
        picture_h = self._picture_h()
        width = PICTURE_W + 2 * MARGIN
        height = MARGIN + picture_h + LABEL_GAP + LABEL_H + MARGIN
        size = (round(width * ratio), round(height * ratio))
        if (self._surface is None or self._surface.size != size
                or self._surface.ratio != ratio):
            if self._surface is not None:
                self._surface.free()
            self._surface = _Surface(*size, ratio)
            self.widget.resize(width, height)
        surface = self._surface

        # Kept inside the window, the picture stops at the edge and the time
        # goes on under the pointer.
        left = self._x - width / 2.0
        kept = max(EDGE_GAP - MARGIN,
                   min(left, self._page.width() - width - EDGE_GAP + MARGIN))
        label_x = width / 2.0 + (left - kept)

        surface.image.fill(0)
        painter = QPainter(surface.image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        shown = self._card_alpha
        if shown > 0.0 and self._card is not None:
            box = QRectF(MARGIN, MARGIN, PICTURE_W, picture_h)
            painter.setPen(Qt.PenStyle.NoPen)
            for grow in range(MARGIN - 2, 0, -3):
                painter.setBrush(QColor(0, 0, 0, round(22 * shown)))
                painter.drawRoundedRect(box.adjusted(-grow, -grow + 2, grow, grow + 2),
                                        RADIUS + grow, RADIUS + grow)
            at = box.topLeft()
            if self._was is not None:
                painter.setOpacity(shown)
                painter.drawImage(at, self._was)
            painter.setOpacity(shown * (self._blend if self._was is not None else 1.0))
            painter.drawImage(at, self._card)
            painter.setOpacity(1.0)

        text = self._format(self._seconds)
        painter.setFont(self._font)
        pill_w = QFontMetricsF(self._font).horizontalAdvance(text) + 20.0
        pill_x = max(MARGIN, min(label_x - pill_w / 2.0, width - MARGIN - pill_w))
        pill = QRectF(pill_x, MARGIN + picture_h + LABEL_GAP, pill_w, LABEL_H)
        painter.setPen(Qt.PenStyle.NoPen)
        ground = QColor(theme.BG)
        ground.setAlpha(190)
        painter.setBrush(ground)
        painter.drawRoundedRect(pill, LABEL_H / 2.0, LABEL_H / 2.0)
        painter.setPen(QColor(theme.TEXT_OVER_MEDIA))
        painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.end()

        eased = 1.0 - (1.0 - self._alpha) ** 3
        y = (self._bar_top - ABOVE_BAR - (height - MARGIN)
             + RISE_PX * (1.0 - eased))
        hwnd = self._window()
        fresh = not self.widget.isVisible()
        if fresh:
            surface.push(hwnd, 0)       # never the last hover's picture
            self.widget.show()
            self.widget.raise_()
        self._place(hwnd, kept * ratio, y * ratio)
        surface.push(hwnd, 255.0 * eased)

    def _window(self):
        hwnd = int(self.widget.winId())
        style = _user32.GetWindowLongW(hwnd, layered.GWL_EXSTYLE)
        wanted = style | layered.WS_EX_LAYERED | _WS_EX_TRANSPARENT
        if style != wanted:
            _user32.SetWindowLongW(hwnd, layered.GWL_EXSTYLE, wanted)
        return hwnd

    def _place(self, hwnd, x, y):
        """In device pixels, because a move in logical ones lands 1, 1, 2 px
        apart on a 125% screen."""
        origin = layered._POINT(0, 0)
        _user32.MapWindowPoints(int(self._page.winId()), _user32.GetParent(hwnd),
                                ctypes.byref(origin), 1)
        _user32.SetWindowPos(hwnd, None, origin.x + round(x), origin.y + round(y),
                             0, 0, _SWP)

    def _say_pace(self):
        """One line a file, so his log can say how it ran on his screen."""
        frames, self._frames = self._frames, []
        worst, self._worst_paint = self._worst_paint, 0.0
        if len(frames) < 30:
            return
        ordered = sorted(frames)
        logs.info(
            f"seek preview: {len(frames)} frames, median gap "
            f"{ordered[len(ordered) // 2] * 1000:.1f}ms, 99th "
            f"{ordered[int(len(ordered) * 0.99)] * 1000:.1f}ms, longest "
            f"{ordered[-1] * 1000:.0f}ms, slowest paint {worst * 1000:.1f}ms")
