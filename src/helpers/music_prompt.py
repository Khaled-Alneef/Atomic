"""The question a reader asks on its way out: keep the reading music on?

The owner, 17 December 2026: *"make the music when I exit the reader by back
or mouse button or whatever shows me an alert ... with a loading line as timer
decreasing, the alert should say (Do you want to keep the music on?) and a Yes
and No buttons under it"*, then *"when the time is up (10 sec) close the Music,
also make the alert on the bottom right as other alerts but with bigger size to
be noticeable!"*, and after seeing it: *"add a word Closing... to indicate that
the loading bar is going to close the Music, also make the whole alert a bit
smaller!"* (500px wide before), *"make the sentence in the alert on the top
center not top left"*, and *"add a count down for closing on the alert make it
clear how many seconds remaining"*. How long it waits is his (Settings >
Reading, app_settings.get_music_close_seconds).

This file is only the window. What Yes and No do to the music, and when there
is anything to ask about, is windows/reader.leave_music.
"""

import math

from PyQt6.QtCore import QEvent, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QHBoxLayout, QLabel,
                             QVBoxLayout, QWidget)

from . import logs, theme, widgets

QUESTION = "Do you want to keep the music on?"
WIDTH = 430
PAD = 24
MARGIN = 24                 # the toasts' own corner (widgets.Toast)
BUTTON_H = 58
LINE_H = 4
LINE_GAP = 12               # between the countdown and its line
# The app's display face, named here: theme.font and theme.FONT_FAMILY_NAV are
# both replaced at launch (typography_motion_patch) with the body face.
DISPLAY_FACE = "Bahnschrift"
ENTER_MS = 260
LEAVE_MS = 160
ENTER_SLIDE = 24            # no more than MARGIN, so it never leaves the window

_live = None


def _display_font(size) -> QFont:
    font = QFont(DISPLAY_FACE, size)
    font.setWeight(QFont.Weight.DemiBold)
    return font


def _linear(fraction: float) -> float:
    return fraction


class _Choice(QAbstractButton):
    """One answer: the word, and under it what it does. Drawn rather than
    styled, for the smooth corners widgets._SmoothButton is written about."""

    def __init__(self, word, meaning, filled, parent):
        super().__init__(parent)
        self._word, self._meaning, self._filled = word, meaning, filled
        self._hover = 0.0
        self._tween = widgets.SmoothTween(self, self._set_hover, 120)
        self.setText(word)                      # its name for accessibility
        self.setFixedHeight(BUTTON_H)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        widgets.use_hover_cursor(self)

    def _set_hover(self, value):
        self._hover = float(value)
        self.update()

    def enterEvent(self, event):
        self._tween.start(self._hover, 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._tween.start(self._hover, 0.0)
        super().leaveEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        strength = 1.0 if self.isDown() else self._hover
        if self._filled:
            fill = theme.mix(theme.ACCENT, theme.BG, 0.18 * strength)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            word, meaning = theme.ON_ACCENT, theme.mix(theme.ON_ACCENT, theme.ACCENT, 0.32)
        else:
            painter.setPen(QPen(QColor(theme.mix(theme.SURFACE_SHEEN, theme.ACCENT, strength)), 1.0))
            painter.setBrush(QColor(theme.mix(theme.SURFACE, theme.SURFACE_ACTIVE, strength)))
            word, meaning = theme.TEXT, theme.TEXT_MUTED
        painter.drawRoundedRect(rect, theme.RADIUS_CTL, theme.RADIUS_CTL)
        half = self.height() / 2.0
        painter.setFont(_display_font(13))
        painter.setPen(QColor(word))
        painter.drawText(QRectF(0, 7, self.width(), half - 5),
                         Qt.AlignmentFlag.AlignCenter, self._word)
        painter.setFont(theme.font(9))
        painter.setPen(QColor(meaning))
        painter.drawText(QRectF(0, half + 1, self.width(), half - 9),
                         Qt.AlignmentFlag.AlignCenter, self._meaning)
        painter.end()


class MusicPrompt(QWidget):
    """The alert itself. Answers once: `on_keep` for Yes, `on_close` for No
    and for the time running out; `dismiss()` answers nothing."""

    def __init__(self, window, on_keep, on_close, seconds):
        # **A tool window owned by the app**, the shape notification_panel
        # arrived at after a Popup and a native child both failed: the page
        # under this is a WebView2, which paints over any ordinary widget.
        # DoesNotAcceptFocus as well as ShowWithoutActivating, because a
        # press on Yes would otherwise take the keyboard from the page.
        super().__init__(window, Qt.WindowType.Tool
                         | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self._window = window
        self._on_keep, self._on_close = on_keep, on_close
        self._seconds = seconds
        self._answered = False
        self._shown = 0.0               # 0 off, 1 in place
        self._left = 1.0                # of the time
        self._drawn_left = 1.0
        self.setObjectName("Bare")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(QUESTION)

        column = QVBoxLayout(self)
        column.setContentsMargins(PAD, PAD - 4, PAD, PAD - 8)
        column.setSpacing(16)
        question = QLabel(QUESTION)
        question.setStyleSheet(
            f"color: {theme.TEXT}; background: transparent;"
            f' font-family: "{DISPLAY_FACE}", "Segoe UI"; font-size: 16pt; font-weight: 600;')
        question.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(question)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.yes = _Choice("Yes", "Keep Playing", True, self)
        self.no = _Choice("No", "Close the Music", False, self)
        self.yes.clicked.connect(self._keep)
        self.no.clicked.connect(self._refuse)
        row.addWidget(self.yes, 1)
        row.addWidget(self.no, 1)
        column.addLayout(row)
        # What the line beside it is counting down to; the line is painted.
        self._closing = QLabel()
        self._closing.setTextFormat(Qt.TextFormat.RichText)
        self._closing.setStyleSheet(f"color: {theme.TEXT_MUTED}; background: transparent;"
                                    " font-size: 10pt;")
        # As wide as its widest reading, so the line beside it never moves.
        widest = 0
        for number in range(seconds, 0, -1):
            self._closing.setText(self._closing_text(number))
            widest = max(widest, self._closing.sizeHint().width())
        self._said = seconds
        self._closing.setText(self._closing_text(seconds))
        self._closing.setFixedWidth(widest)
        column.addWidget(self._closing, 0, Qt.AlignmentFlag.AlignLeft)
        self.setFixedWidth(WIDTH)
        self.setFixedHeight(self.sizeHint().height())

        # Every tick goes to a method, never a lambda (.claude/rules/ui.md,
        # "A self-running Qt object never calls a lambda"). One clock draws
        # the line and ends the time, so the two cannot disagree.
        self._motion = widgets.SmoothTween(self, self._set_shown, ENTER_MS, self._moved)
        self._clock = widgets.SmoothTween(self, self._set_left, seconds * 1000,
                                          self._time_up, curve=_linear)
        window.installEventFilter(self)

    # ---- where it stands -------------------------------------------------
    def _place(self):
        """The toasts' corner, by the toasts' arithmetic: window.geometry()
        is already global, mapToGlobal is off by the other monitor's scale
        (widgets.Toast._move_to_corner has the measurement)."""
        frame = self._window.geometry()
        x = frame.x() + frame.width() - self.width() - MARGIN
        y = frame.y() + frame.height() - self.height() - MARGIN
        screen = self._window.screen() or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() - self.width() - MARGIN + 1))
            y = max(area.top(), min(y, area.bottom() - self.height() - MARGIN + 1))
        self.move(int(x + (1.0 - self._shown) * ENTER_SLIDE), int(y))

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._place()
        return False

    def open(self):
        self.setWindowOpacity(0.0)
        self._place()
        self.show()
        self._motion.start(0.0, 1.0)
        self._clock.start(1.0, 0.0)

    def _set_shown(self, value):
        self._shown = float(value)
        self.setWindowOpacity(self._shown)
        self._place()

    def _moved(self):
        if self._answered:
            self.close()

    # ---- the time --------------------------------------------------------
    def _line_rect(self) -> QRectF:
        word = self._closing.geometry()
        left = word.x() + word.width() + LINE_GAP
        # One down from the middle: the word's own body sits low in its box.
        return QRectF(left, word.y() + (word.height() - LINE_H) / 2.0 + 1,
                      self.width() - PAD - left, LINE_H)

    @staticmethod
    def _closing_text(seconds) -> str:
        unit = "second" if seconds == 1 else "seconds"
        return (f'Closing in <span style="color: {theme.TEXT}; font-size: 13pt;'
                f' font-weight: 700;">{seconds}</span> {unit}')

    def _set_left(self, value):
        self._left = float(value)
        # Rounded up: "10" for the whole first second, "1" until it closes.
        now = max(1, math.ceil(self._left * self._seconds))
        if now != self._said:
            self._said = now
            self._closing.setText(self._closing_text(now))
        line = self._line_rect()
        # Half a device pixel at a time: the whole of this window is handed
        # to the compositor on every repaint, and 240 of them a second for a
        # line that moves 39px in one would be work nobody can see.
        if (abs(self._left - self._drawn_left) * line.width()
                * self.devicePixelRatioF() >= 0.5):
            self._drawn_left = self._left
            self.update(line.toAlignedRect().adjusted(-1, -1, 1, 1))

    def _time_up(self):
        self._answer(self._on_close, "no answer in time")

    # ---- the answer ------------------------------------------------------
    def _keep(self):
        self._answer(self._on_keep, "Yes", pressed=True)

    def _refuse(self):
        self._answer(self._on_close, "No", pressed=True)

    def _answer(self, act, said, pressed=False):
        if self._answered:
            return
        self._answered = True
        logs.info(f"music prompt: {said}")
        self._clock.stop()
        self.yes.setEnabled(False)
        self.no.setEnabled(False)
        self._motion.start(self._shown, 0.0, LEAVE_MS)
        try:
            act()
        except Exception:
            logs.exception("the music prompt's answer failed")
        if pressed:
            self._hand_mouse_back()

    def _hand_mouse_back(self):
        """A tool window closed by a press left hover dead on the page under
        it until a second press (main._on_notifications_dismissed has the
        trace); the same capture-and-release is asked for here."""
        resync = getattr(self._window, "_resync_mouse", None)
        if callable(resync):
            self._window._resync_tries = 0
            QTimer.singleShot(LEAVE_MS + 50, resync)

    def dismiss(self):
        """Gone at once, with no answer."""
        self._answered = True
        self.close()

    def closeEvent(self, event):
        self._motion.stop()
        self._clock.stop()
        self._window.removeEventFilter(self)
        widgets.release_corner(self)
        super().closeEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        panel = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        # The toasts' white edge, on a panel's corner.
        painter.setPen(QPen(QColor(theme.ACCENT), 1.0))
        painter.setBrush(QColor(theme.SURFACE))
        painter.drawRoundedRect(panel, theme.RADIUS_LG, theme.RADIUS_LG)
        line = self._line_rect()
        radius = LINE_H / 2.0
        track = QPainterPath()
        track.addRoundedRect(line, radius, radius)
        painter.fillPath(track, QColor(theme.SURFACE_ACTIVE))
        if self._left > 0.0:
            # Clipped to the track, so the last few pixels keep its round end.
            painter.setClipPath(track)
            rest = QRectF(line.x(), line.y(), line.width() * self._left, line.height())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawRoundedRect(rest, radius, radius)
        painter.end()


def ask(window, on_keep, on_close, seconds):
    """Put the question up over `window`, replacing one already there."""
    global _live
    dismiss()
    prompt = MusicPrompt(window, on_keep, on_close, seconds)
    widgets.hold_corner(prompt)
    prompt.open()
    _live = prompt
    logs.info(f"music prompt: asked, {seconds}s")
    return prompt


def dismiss() -> bool:
    """Take the question down unanswered. False when none was up."""
    global _live
    prompt, _live = _live, None
    if prompt is None:
        return False
    try:
        if prompt._answered:
            return False            # on its way out already
        prompt.dismiss()
        return True
    except RuntimeError:
        return False                # closed and deleted on the C++ side
