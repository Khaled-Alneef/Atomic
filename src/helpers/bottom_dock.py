"""The page menu as a dock along the window's bottom edge - what the
sidebar became.

The owner, 10 December 2026: *"I want to change the whole sidebar to make
it at the bottom like the task bar, and when hovered the buttons show the
name under it and make the icon have the same animations also make the
name of the page appear under the icon when hover"*.

So every row the sidebar had is a button here, in the sidebar's own
blocks and order (nav_config: Home and Discover, then Watch, Read and the
launchers, each in his saved drag order, a hidden page not offered), and
after them the foot the sidebar kept: whichever of Saved, Schedule and
History Preferences puts here, Downloads and Settings. A thin rule
between blocks stands where the sidebar had a row of air.

**The icons are the sidebar's, animated the same way**: rail_anim's
profiles, driven by the same 340ms hover ramp (`main.RAIL_HOVER_MS`), and
the Settings gear the same Segoe glyph turning a whole revolution over
1000ms (`main.ICON_HOVER_MAX_MS`). On hover the icon lifts a few pixels
and the page's name fades in under it; the page on screen has its icon at
full white and a short bar under it, Windows' taskbar mark.

**It is a strip of its own below the pages, never over them.** Every page
is a WebView2 native child, which paints over any non-native sibling
(.claude/rules/ui.md, "Over the video, native or nothing"), so a dock laid
over the page would be drawn under it. Below the body in the window's own
layout, nothing can cover it and the label has room inside it.

Everything that fires on its own (the tweens) calls a bound method, never
a lambda (ui.md, "A self-running Qt object never calls a lambda").
"""

import time

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer, pyqtSignal as Signal
from PyQt6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath
from PyQt6.QtWidgets import QAbstractButton, QHBoxLayout, QWidget

from . import nav_config, rail_anim, theme
from .widgets import SmoothTween, ease_out_cubic, use_hover_cursor

# 62, from 74 - the owner, 10 December 2026: "decrease its height a bit".
DOCK_HEIGHT = 62
BUTTON_WIDTH = 66
ICON = 26
# How far the icon rises to make room for the name under it.
LIFT = 7
LABEL_PX = 11
HOVER_MS = 340.0          # main.RAIL_HOVER_MS - the sidebar's ramp
GEAR_MS = 1000.0          # main.ICON_HOVER_MAX_MS - the gear's whole turn
LABEL_MS = 200.0
# How often a hovered button asks where the pointer really is, in case the
# Leave never came (see DockButton._watch).
WATCH_MS = 120
DIVIDER_GAP = 10
# A page icon's hover is the sidebar row's exactly (main._RailMotion and
# _RailDelegate): linear progress both ways at RAIL_HOVER_MS for the whole
# distance, eased only when drawn - so leaving, the pose drifts back slowly
# first (ease-out is flat near 1) instead of snapping. The owner, 10
# December 2026: "make the games controller icon move slowly to the back
# like before". Apps pulses slower, as it did there (main.ICON_HOVER_SCALE).
ICON_HOVER_SCALE = {"apps": 2.6}
# The page icon's lit colour, the rail's RAIL_ACTIVE_MS.
ACTIVE_MS = 160.0
# **The mark sweeps to the new page** - his ask the same evening: "add a
# sweep animation when changing the page in the icons". The bar under the
# lit icon travels to the next one with its leading edge ahead of its
# trailing edge, so it stretches across the gap and gathers up on arrival.
# Ease-in-out, not ease-out: with ease-out the leading edge covered 58% of
# the way in its first ~60ms (four frames at 60Hz), so the stretch - the
# part that reads as a sweep - was over before it registered.
MARK_LEAD_MS = 300.0
MARK_TRAIL_MS = 480.0
MARK_W = 18.0
# **The sweep's clock advances at most this much per drawn frame.** Measured
# on the frozen build, 10 December 2026, filming the dock's strip from a
# separate process while a dock press changed the page: nothing on screen
# changed for 833ms after the press - the window was building the page - and
# the first frame after it showed the mark already 170px wide and half way
# there, so all he saw was the gathering half ("still not showing the
# sweep!"). Capped, a stall pauses the sweep instead of spending it.
MARK_STEP_S = 0.020
MARK_TICK_MS = 7
MARK_H = 3.0

def _linear(fraction):
    return fraction


def _ease_in_out(fraction):
    f = max(0.0, min(1.0, float(fraction)))
    return 4.0 * f * f * f if f < 0.5 else 1.0 - (-2.0 * f + 2.0) ** 3 / 2.0

# A route's rail_anim profile - the names the sidebar's rows draw with.
ROUTE_PROFILES = {
    "home": "home", "discover": "discover",
    "series:cat_movies": "movies", "series:cat_series": "shows",
    "series:cat_anime": "anime",
    "manga:cat_manga": "manga", "manga:cat_manhwa": "manhwa",
    "manga:cat_manhua": "manhua", "manga:cat_novels": "novels",
    "comics": "comics",
    "games": "games", "apps": "apps", "websites": "websites",
}
SECTIONS = (("saved", "Saved"), ("schedule", "Schedule"), ("history", "History"))


class DockButton(QAbstractButton):
    """One icon with its name under it on hover."""

    def __init__(self, key, label, profile="", glyph="", spin=0.0,
                 duration_ms=HOVER_MS, snap_on_leave=True, rail=False,
                 parent=None):
        super().__init__(parent)
        self.key = key
        self.label = label
        self._profile = profile
        self._glyph = glyph
        self._spin = float(spin)
        self._duration = float(duration_ms)
        self._snap = bool(snap_on_leave)
        # A page row's motion (see ICON_HOVER_SCALE's note); Downloads and
        # Settings keep their own, as they had at the sidebar's foot.
        self._rail = bool(rail)
        if self._rail:
            self._snap = False
            self._duration = HOVER_MS * ICON_HOVER_SCALE.get(profile, 1.0)
        self._hover = 0.0          # the icon's story (rail_anim's input)
        self._lit = 0.0            # the page-on-screen colour, eased
        self._name = 0.0           # the label's fade and the icon's lift
        self._active = False
        self._badge = ""
        self._dot = False
        self._hovering = False
        self._icon_tween = SmoothTween(self, self._set_hover, self._duration,
                                       curve=_linear if self._rail else None)
        self._lit_tween = SmoothTween(self, self._set_lit, ACTIVE_MS)
        self._name_tween = SmoothTween(self, self._set_name, LABEL_MS)
        self._watcher = QTimer(self)
        self._watcher.setInterval(WATCH_MS)
        self._watcher.timeout.connect(self._watch)
        self.setFixedSize(QSize(BUTTON_WIDTH, DOCK_HEIGHT))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip("")
        use_hover_cursor(self)

    def _set_hover(self, value):
        self._hover = float(value)
        self.update()

    def _set_name(self, value):
        self._name = float(value)
        self.update()

    def _set_lit(self, value):
        self._lit = float(value)
        self.update()

    def _icon_to(self, target):
        """Run the icon's story to `target`. A page icon goes at the
        rail's pace for the distance left - a half-way pose takes half the
        ramp back, as main._RailMotion's linear step did."""
        duration = self._duration
        if self._rail:
            duration = max(1.0, abs(target - self._hover) * self._duration)
        self._icon_tween.start(self._hover, target, duration)

    def set_active(self, on, animate=True):
        if bool(on) != self._active:
            self._active = bool(on)
            target = 1.0 if self._active else 0.0
            if animate:
                self._lit_tween.start(self._lit, target, ACTIVE_MS)
            else:
                self._lit_tween.stop()
                self._set_lit(target)

    def set_badge(self, text):
        if str(text or "") != self._badge:
            self._badge = str(text or "")
            self.update()

    def set_dot(self, on):
        if bool(on) != self._dot:
            self._dot = bool(on)
            self.update()

    def enterEvent(self, event):
        self._hovering = True
        self._watcher.start()
        self._icon_to(1.0)
        self._name_tween.start(self._name, 1.0, LABEL_MS)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._hovering:
            self._leave()
        super().leaveEvent(event)

    def _pointer_inside(self) -> bool:
        return self.rect().contains(self.mapFromGlobal(QCursor.pos()))

    def _watch(self):
        """A Leave that never arrives (the pointer leaving the window
        fast, a page opened by this press) would leave the name up for
        good, so a hovered button checks the real pointer every WATCH_MS
        and lets go once it is elsewhere."""
        if self._hovering and not self._pointer_inside():
            self._leave()

    def _leave(self):
        """Ends a hover, once. **Never called per frame**: the first build
        called it from paintEvent on every paint the pointer was outside,
        and each call restarted the fade from where it stood while the
        fade's own tick asked for the next paint - measured on the real
        button, the name sat frozen at 0.236 for 3s in three of three
        trials and never reached 0 (his "gets stuck ... super slow to
        fade")."""
        self._hovering = False
        self._watcher.stop()
        # The sidebar's rule, kept: a story that says "an arrow lands
        # here" snaps on leave; the gear unwinds, or its turn would jump.
        if self._snap:
            self._icon_tween.stop()
            self._set_hover(0.0)
        else:
            self._icon_to(0.0)
        self._name_tween.start(self._name, 0.0, LABEL_MS)

    def paintEvent(self, event):
        # A page opened by this press can take the pointer away without a
        # Leave arriving (ui.md, cursors) - the rail's self-correction, but
        # only while a hover is on: once it has been let go, the fade runs
        # on its own clock (see _leave).
        if self._hovering and not self.underMouse():
            self._leave()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        icon = float(ICON)
        name = self._name

        # The hover wash: a rounded tile under the icon and its name.
        if name > 0.0:
            wash = QColor(theme.SURFACE_HOVER)
            wash.setAlphaF(0.9 * name)
            path = QPainterPath()
            path.addRoundedRect(QRectF(5.0, 4.0, w - 10.0, h - 8.0), 12.0, 12.0)
            painter.fillPath(path, wash)

        lit = max(self._hover, self._lit)
        colour = QColor(theme.mix(theme.TEXT_MUTED, theme.TEXT, lit))
        lift = LIFT * name
        rect = QRectF(0.0, 0.0, icon, icon)
        rect.moveCenter(QRectF(0.0, 0.0, w, h).center())
        rect.translate(0.0, -lift)

        if self._glyph:
            painter.save()
            angle = self._spin * self._hover
            if abs(angle) % 360.0 > 0.05:
                centre = rect.center()
                painter.translate(centre)
                painter.rotate(angle)
                painter.translate(-centre)
            font = theme.icon_font()
            font.setPixelSize(max(8, int(icon - 4)))
            painter.setFont(font)
            painter.setPen(colour)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._glyph)
            painter.restore()
        elif self._profile:
            # Eased here for a page icon, once - its tween is linear, the
            # rail delegate's arrangement; the others' tweens ease already.
            story = ease_out_cubic(self._hover) if self._rail else self._hover
            rail_anim.paint(painter, self._profile, rect, story, colour,
                            int(round(icon)), float(self.devicePixelRatioF() or 1.0))

        if name > 0.0:
            font = QFont(theme.FONT_FAMILY_NAV)
            font.setPixelSize(LABEL_PX)
            font.setWeight(QFont.Weight.DemiBold if self._active else QFont.Weight.Medium)
            painter.setFont(font)
            ink = QColor(theme.TEXT)
            ink.setAlphaF(name)
            painter.setPen(ink)
            top = rect.bottom() + 5.0 + (1.0 - name) * 4.0
            painter.drawText(QRectF(0.0, top, w, LABEL_PX + 5.0),
                             Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                             self.label)

        if self._badge:
            font = QFont(theme.FONT_FAMILY)
            font.setPixelSize(10)
            font.setWeight(QFont.Weight.Bold)
            painter.setFont(font)
            bw = 16.0 if len(self._badge) < 2 else 22.0
            pill = QRectF(rect.right() - 6.0, rect.top() - 6.0, bw, 16.0)
            path = QPainterPath()
            path.addRoundedRect(pill, 8.0, 8.0)
            painter.fillPath(path, QColor(theme.ACCENT))
            painter.setPen(QColor(theme.ON_ACCENT))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, self._badge)
        elif self._dot:
            size = 8.0
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawEllipse(QRectF(rect.right() - size / 2.0, rect.top() - size / 2.0,
                                       size, size))
        painter.end()


class _Divider(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(QSize(1 + 2 * DIVIDER_GAP, DOCK_HEIGHT))

    def paintEvent(self, event):
        painter = QPainter(self)
        colour = QColor(theme.BORDER)
        line = 28.0
        painter.fillRect(QRectF((self.width() - 1) / 2.0, self.height() / 2.0 - line / 2.0,
                                1.0, line), colour)
        painter.end()


class Dock(QWidget):
    """The bar. `navigate` carries a route, `section` Saved / Schedule /
    History's key, `settings` the gear's press."""

    navigate = Signal(str)
    section = Signal(str)
    settings = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Bare")
        self.setFixedHeight(DOCK_HEIGHT)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(12, 0, 12, 0)
        self._row.setSpacing(0)
        self._buttons = {}
        self._sections = []
        self._current = ""
        self._badge = ""
        self._dot = False
        # The sweeping mark's edges, in this widget's x; None until the
        # buttons have been laid out once.
        self._left = None
        self._right = None
        # One run of the sweep: each edge's from, to, duration and progress.
        self._edges = None
        self._mark_at = 0.0
        self._mark_timer = QTimer(self)
        self._mark_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._mark_timer.setInterval(MARK_TICK_MS)
        self._mark_timer.timeout.connect(self._mark_tick)
        self.rebuild()

    def _mark_tick(self):
        """Advance the sweep by the time since the last tick, capped at
        MARK_STEP_S - see its note."""
        if not self._edges:
            self._mark_timer.stop()
            return
        now = time.perf_counter()
        step = min(MARK_STEP_S, max(0.0, now - self._mark_at))
        self._mark_at = now
        done = True
        values = []
        for edge in self._edges:
            edge["p"] = min(1.0, edge["p"] + step / edge["s"])
            done = done and edge["p"] >= 1.0
            values.append(edge["from"] + (edge["to"] - edge["from"])
                          * _ease_in_out(edge["p"]))
        self._left, self._right = values
        self.update()
        if done:
            self._edges = None
            self._mark_timer.stop()

    def _lit_button(self):
        for button in self._buttons.values():
            if button._active:
                return button
        return None

    def _mark_target(self):
        button = self._lit_button()
        if button is None or not button.isVisible() or button.width() <= 1:
            return None
        centre = float(button.geometry().center().x()) + 0.5
        return centre - MARK_W / 2.0, centre + MARK_W / 2.0

    def _sweep(self, animate=True):
        """Send the mark to the lit icon. Moving right the right edge
        leads; moving left the left one - either way it stretches across
        the gap and gathers on arrival. Unanimated before the first layout
        and on a rebuild, where there is nothing to sweep from."""
        target = self._mark_target()
        if target is None:
            return
        left, right = target
        if not animate or self._left is None or self._right is None:
            self._edges = None
            self._mark_timer.stop()
            self._left, self._right = left, right
            self.update()
            return
        if (left, right) == (self._left, self._right):
            return
        # Moving right the right edge leads; moving left, the left one.
        right_way = left >= self._left
        lead_s, trail_s = MARK_LEAD_MS / 1000.0, MARK_TRAIL_MS / 1000.0
        self._edges = [
            {"from": self._left, "to": left, "p": 0.0,
             "s": trail_s if right_way else lead_s},
            {"from": self._right, "to": right, "p": 0.0,
             "s": lead_s if right_way else trail_s},
        ]
        self._mark_at = time.perf_counter()
        self._mark_timer.start()

    def _settle_mark(self):
        self._sweep(animate=False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sweep(animate=False)

    def showEvent(self, event):
        super().showEvent(event)
        self._sweep(animate=False)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.BG))
        painter.fillRect(QRectF(0.0, 0.0, float(self.width()), 1.0), QColor(theme.BORDER))
        # The page mark, under the buttons (which paint nothing there): it
        # gives way to the name while the lit icon is hovered.
        if self._left is not None and self._right is not None:
            lit = self._lit_button()
            fade = 1.0 - (lit._name if lit is not None else 0.0)
            if fade > 0.0:
                mark = QColor(theme.TEXT)
                mark.setAlphaF(fade)
                left, right = sorted((self._left, self._right))
                thick = MARK_H
                y = self.height() / 2.0 + ICON / 2.0 + 7.0
                bar = QPainterPath()
                bar.addRoundedRect(QRectF(left, y, max(thick, right - left), thick),
                                   thick / 2.0, thick / 2.0)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.fillPath(bar, mark)
        painter.end()

    def set_sections(self, keys):
        """Which of Saved, Schedule and History sit here rather than on
        the window's bar (app_settings.get_sidebar_sections)."""
        keys = [k for k, _l in SECTIONS if k in set(keys or ())]
        if keys != self._sections:
            self._sections = keys
            self.rebuild()

    def rebuild(self):
        """From nav_config, every time - his drag order and Settings'
        hidden pages are read fresh, as the sidebar's rows are."""
        while self._row.count():
            item = self._row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._buttons = {}
        blocks = [list(nav_config.visible_pinned_items())]
        blocks += [b for b in nav_config.visible_nav_groups() if b]
        foot = [(k, label, k) for k, label in SECTIONS if k in self._sections]
        self._row.addStretch(1)
        for index, block in enumerate(blocks):
            if index:
                self._row.addWidget(_Divider(self))
            for label, route in block:
                self._add(DockButton(route, label, ROUTE_PROFILES.get(route, ""),
                                     rail=True, parent=self), self._on_route)
        self._row.addWidget(_Divider(self))
        for key, label, profile in foot:
            self._add(DockButton("section:" + key, label, profile, rail=True,
                                 parent=self), self._on_section)
        self._add(DockButton("downloads", "Downloads", "downloads", parent=self),
                  self._on_route)
        self._add(DockButton("settings", "Settings", glyph=theme.SETTINGS_ICON,
                             spin=360.0, duration_ms=GEAR_MS, snap_on_leave=False,
                             parent=self), self._on_settings)
        self._row.addStretch(1)
        self.set_current(self._current, animate=False)
        # The buttons have no places yet; the mark lands once the layout
        # has run (its request is already queued ahead of this).
        self._left = self._right = None
        QTimer.singleShot(0, self._settle_mark)
        self.set_downloads_badge(self._badge)
        self.set_update_dot(self._dot)

    def _add(self, button, handler):
        button.clicked.connect(handler)
        self._row.addWidget(button)
        self._buttons[button.key] = button

    def _on_route(self):
        button = self.sender()
        if button is not None:
            self.navigate.emit(button.key)

    def _on_section(self):
        button = self.sender()
        if button is not None:
            self.section.emit(button.key.split(":", 1)[1])

    def _on_settings(self):
        self.settings.emit()

    def set_current(self, page_name, animate=True):
        """Light the button for the page on screen: its route exactly, or
        Saved / Schedule / History by the route's section - and sweep the
        mark to it."""
        self._current = str(page_name or "")
        section = nav_config.route_section(self._current)
        for key, button in self._buttons.items():
            if key.startswith("section:"):
                on = key.split(":", 1)[1] == section
            else:
                on = key == self._current
            button.set_active(on, animate=animate)
        self._sweep(animate=animate and self.isVisible())

    def set_downloads_badge(self, text):
        self._badge = str(text or "")
        button = self._buttons.get("downloads")
        if button is not None:
            button.set_badge(self._badge)

    def set_update_dot(self, on):
        self._dot = bool(on)
        button = self._buttons.get("settings")
        if button is not None:
            button.set_dot(self._dot)
