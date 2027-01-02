"""The in-app video player: one full-window page over the whole app.

What is here and what is deliberately elsewhere:

  * `helpers/video_backend.py` owns libmpv - loading it, the option set,
    and tearing an instance down. This module never imports `mpv`.
  * `helpers/streams.py` finds something playable for an entry, and
    `helpers/subtitles.py` finds and decodes subtitle files. Both are
    imported softly (see below): a build without them still opens this
    page and still plays a url it was handed.

Three things about embedding mpv that are not obvious and each cost a
session's worth of debugging elsewhere:

  * **The video widget must be a real native window.** mpv is handed an
    HWND and renders into it directly. `WA_NativeWindow` has to be set
    (with `WA_DontCreateNativeAncestors`, or Qt promotes every ancestor
    up to the window and the page's own painting changes underneath us)
    and `winId()` read *after* that, or mpv gets a handle Qt later
    replaces and the video opens in a detached window of its own.
  * **A native child window is composited by Windows on top of
    everything Qt paints into the top-level.** Ordinary sibling widgets
    raised over the video are simply not visible - the overlay controls
    have to be native windows too, and their stacking then follows
    `raise_()`.
  * **Qt cannot alpha-blend those overlays, but Windows can.** This is
    what the bars being an opaque slab used to be about, and it was only
    half true: Qt's own translucency (WA_TranslucentBackground, an alpha
    in the QSS colour) is composited inside the top-level's surface and
    so blends against Qt's backdrop, not against mpv's separately
    composited swapchain. What *does* work is DWM's own per-window
    blend - `WS_EX_LAYERED` plus `SetLayeredWindowAttributes`, supported
    on child windows since Windows 8. DWM composites the layered child
    over whatever is already in the frame at that point, video included.
    See `_set_window_alpha`. Measured rather than assumed: with a frame
    on screen, sampling one screen pixel inside the controls bar with the
    layer on and again with it off gave two different colours, which is
    only possible if something behind the bar is reaching the pixel.
  * **mpv's callbacks arrive on mpv's own thread.** Every one of them
    does nothing but emit a signal on `_MpvBridge`; touching a widget
    from there is a hard crash, exactly as it is from the tracker's
    lookup threads.
  * **mpv also eats every mouse event over the video**, not just the
    moves the pointer poll already works around: its child window is not
    Qt's, so no press ever reaches a Qt widget. Click-to-pause is
    therefore polled from the same place and in the same way - see
    `_poll_mouse`.
"""

import ctypes
import ctypes.wintypes as wintypes
import inspect
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from PyQt6.QtCore import (QEasingCurve, QEvent, QObject, QPoint, QPointF,
                          QRect, QRectF, QRegularExpression, Qt, QTimer,
                          QVariantAnimation)
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QImage,
                         QLinearGradient, QPainter, QPen, QPixmap,
                         QPolygonF, QRegion, QRegularExpressionValidator)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMenu,
    QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from helpers import (skiptimes, app_settings, artwork, downloads, logs,
                     mkv_subs, motion, moving_text, net, storage, sub_sync, theme, video_backend,
                     watch_marks, window_chrome)
from helpers import drawn_icons
from helpers.widgets import (Card, GlassPage, GlyphButton, LogoProgress,
                             PickCombo,
                             confirm, finish_toast, freeze_covered,
                             scroll_area, show_toast,
                             use_hover_cursor)

# Soft imports. These two modules are written alongside this page and a
# tree without them must still import `windows.player` - main.py imports
# every page at startup, so an ImportError here would be a black app
# rather than a missing feature.
try:
    from helpers import streams as streams_module
except ImportError:                                     # pragma: no cover
    streams_module = None
try:
    from helpers import subtitle_inbox
    from helpers import subtitles as subtitles_module
except ImportError:                                     # pragma: no cover
    subtitles_module = None
try:
    from helpers import ai_translate
except ImportError:                                     # pragma: no cover
    ai_translate = None


# Where a resume point lives. Its own file, not tracker.json: this is
# written every few seconds while something plays, and tracker.json is
# read-modify-written by four lookup workers at the same time.
RESUME_FILE = "player_state.json"

# How long the controls linger after the last pointer movement before
# hiding. 0.5s at the owner's request (3.2s -> 1.5s -> 500ms; each step
# was still "too slow to clear"). This is safe to make this short only
# because of the guard in _hide_controls: the pointer resting anywhere on
# the bar re-arms the timer instead of hiding, so a half-second delay
# never pulls a button out from under the hand reaching for it. The
# pointer poll runs every 180ms, so the bar is back within a tick of the
# mouse moving again.
CONTROLS_HIDE_MS = 500
# The pointer is polled rather than watched for MouseMove events: mpv
# creates its own child window inside ours and eats the moves that
# happen over the video, so the only reliable "the user is still there"
# signal is the global cursor position changing. Same approach as
# main.py's cursor watchdog, and no coordinate mapping is involved.
POINTER_POLL_MS = 180
# The mouse *button* is polled far faster than the pointer, for the same
# reason and by the same route: a click that goes down and up between two
# 180ms ticks would simply not exist. A real click measures 50-100ms, so
# 40ms sees the button held on at least one tick; the "pressed since the
# last call" bit of GetAsyncKeyState catches the ones shorter than that.
MOUSE_POLL_MS = 40
# A press and release this far apart is a drag (or a slipped hand), not a
# click, and must not toggle playback.
CLICK_MOVE_TOLERANCE_PX = 6
POSITION_SAVE_MS = 5000
# **When display-resample is not holding** - see _watch_cadence. A
# display rate that moves more than this between samples is a panel
# changing refresh under the player (a laptop's power management), and
# this many frames delayed or dropped inside one 5s sample is the
# picture visibly breaking up. Two samples in a row, so one hiccup
# while a source settles is not enough to change the mode.
CADENCE_FPS_DRIFT = 0.05
CADENCE_LOST_FRAMES = 12
CADENCE_BAD_SAMPLES = 2
# **A picture that runs away from its sound** - see _watch_runaway. 0.5s
# is mpv's own threshold for "Audio/Video desynchronisation detected",
# and a runaway grows past it inside the first second (measured 1.9s of
# gap a second with presents unpaced); the gap must be above it and
# still widening on this many samples in a row, so the transient a seek
# leaves - which closes - never counts. The early samples are ms after
# the first frame, so the picture is put right in about two seconds
# rather than at the first 5s save tick.
RUNAWAY_AVSYNC_S = 0.5
RUNAWAY_SAMPLES = 2
RUNAWAY_EARLY_MS = (1000, 2000)
# **The first-frame probe** - see _begin_smooth_sync. mpv's display
# estimate answered 52-53ms after the switch on an unpaced display and
# 84-85ms on a paced one, so 15ms polls see it within a frame of its
# arrival; a second is the limit, after which the runaway watch above is
# what is left. A paced estimate read 240.0-240.1Hz against 240, an
# unpaced one 4,763-5,411Hz; the band is wide enough for a laptop's panel
# and far inside any runaway. Back in audio, a gap under RESEAT_GAP_S is
# left for mpv to hold the picture through (the probe's was 87-127ms);
# over it the picture is re-seated at the sound - held 3.8s, it froze 4s.
#
# **The estimate alone missed the machine this was written for.** His
# test-2.12.2 log: display 180Hz estimated against 180Hz (60 against 60
# on his other screen) - the band passed - while the picture ran away
# anyway and the avsync watch caught it 1.7s in. What was wrong there:
# vsync-ratio 68-82 at 180Hz and 27.5 at 60Hz for 23.976fps video, whose
# right answer is 7.5 and 2.5 (9-11x), and mpv's own desync warning
# (a gap over 0.5s) 0.03-0.38s after the first frame on every open. So
# the probe watches the whole second, not just the estimate's arrival:
#   * the picture-to-sound gap (time-pos - audio-pts): a paced display
#     held -30..+61ms through the switch; an unpaced one 306-527ms by
#     83ms. SYNC_PROBE_GAP_S sits four times over the paced worst.
#   * vsync-ratio against display-fps / container-fps: a paced display
#     reads 15.5-16 against 10.01 when the estimate arrives and settles
#     to 11.4 by 390ms (a running average from the switch), so only a
#     ratio over SYNC_PROBE_RATIO_MAX times its right answer counts -
#     1.6x paced worst, 2.7-4.4x unpaced, 9-11x his.
SYNC_PROBE_MS = 15
SYNC_PROBE_LIMIT_S = 1.0
SYNC_PROBE_BAND = (0.8, 1.25)
SYNC_PROBE_GAP_S = 0.25
SYNC_PROBE_RATIO_MAX = 2.5
# What "running" is (_picture_runs): the picture over RUNAWAY_RATE times the
# clock for SYNC_PROBE_WINDOW_S. Read off whole frames of 42ms, a right picture
# can look 1.28x over that window; the slowest runaway seen was 2x. The save
# tick's watch reads over seconds, where 1.3 is already clear. No real picture
# moves PICTURE_STEP_MAX times the clock between two looks: that is a seek.
RUNAWAY_RATE = 1.6
RUNAWAY_RATE_SLOW = 1.3
SYNC_PROBE_WINDOW_S = 0.15
PICTURE_STEP_MAX = 40.0
# **A gap alone is not a runaway** (13 December
# 2026). His machine's verdict, written 1 October and read on every open
# since: "picture +1327202ms from its sound 60ms into display-resample,
# display 0Hz estimated". 1327s is a resume seat (22:07): for the first
# frames after `start=` mpv's audio-pts still names where the sound was
# before the seek, so time-pos - audio-pts is the seat itself, not a
# picture running fast. An unpaced display measured 306-527ms of gap by
# 83ms - about six times the elapsed time - and the friend's runaway 20.8s
# of gap in 10s. (Judged by the size of the gap until 15 December, when a
# second false one got under it - see _picture_runs, which replaced it.)
# That one false sample kept his 240Hz panel in
# video-sync=audio for ten weeks - 13-15% of 23.976fps frames held 9 or
# 11 refreshes instead of 10 (video_backend's count), which is his
# "the motion is causing me dizziness" on Family Guy S13E09. The verdict
# itself is retired on read (video_backend._false_verdict).
RESEAT_GAP_S = 0.3

SEEK_STEP_S = 5
VOLUME_STEP = 5
# 100% sits at the centre of the slider and the track boosts to 200%.
# mpv's `volume` property accepts 0-200 (soft gain above 100), but only
# once `volume-max` is lifted from its default 130 - done in _start.
VOLUME_MAX = 200
VOLUME_DEFAULT = 100
# The speed panel: mpv's range clamped to something watchable, the
# preset stops matching the owner's sketch. The old click-to-cycle ring
# (SPEEDS) is gone with the cycling itself.
SPEED_MIN, SPEED_MAX = 0.25, 4.0
SPEED_PRESETS = (0.25, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0)
# The speed button: the bar's 40px square while its number fits, wider
# when it does not (_show_speed_label), with this much ground either side.
SPEED_BUTTON_PX = 40
SPEED_BUTTON_PAD_PX = 12

# A press-release-press-release faster than this over the video is a
# double-click (fullscreen), not two single clicks (two pause toggles).
# Windows' own default double-click time is ~500ms; 380ms is a touch
# tighter so a deliberate slow "pause, then pause again" is not eaten.
DOUBLE_CLICK_S = 0.38
# **And within this far of the first click**, which is the half Windows
# itself checks and this did not. The owner, 25 August 2026:
# "sometimes clicking on the vid player screen takes more than one click
# to resume/pause (no windows open!)". Clicking to pause and clicking
# again a moment later to resume is an ordinary thing to do, and with
# time as the only test the second one was read as a double-click: the
# pause was *restored* to where it had been before the first click, so
# the picture carried on exactly as if neither click had happened.
# Windows' own rule is GetDoubleClickTime AND SM_CXDOUBLECLK, and a real
# double-click does not travel - the system default is 4px either way,
# and this is generous against a 2560-wide picture.
DOUBLE_CLICK_PX = 24

# Above RESUME_MAX_FRACTION the episode is effectively finished - offering
# "resume at 99%" is worse than starting over.
#
# **RESUME_MIN_S was 30, and is what stood between his stop and his
# continue for the first half minute.** The owner, 3 November 2026: "make
# it always play at the moment the user stopped". Nothing was saved under
# 30s and nothing under 30s was resumed, so leaving at 0:25 meant 0:00.
# One second is "he watched nothing", not "not worth going back to".
RESUME_MIN_S = 1
RESUME_MAX_FRACTION = 0.97
# How long the player says that a refused subtitle's page was opened.
SUB_PAGE_TOAST_MS = 5000

# How close playback has to get to a pending seek's target before the
# seek counts as *landed* and "Resumed From 9:23" is allowed on screen.
# One second, not zero: mpv's exact seek reports the frame it settled
# on, which is at or just past the request, and a strict >= would hang
# the announcement on a rounding difference. It is deliberately not
# generous either - the whole point is that the message follows the
# picture rather than the intention (see _load_into_mpv).
RESUME_LANDED_TOLERANCE_S = 1.0

# How long a seat (a resume point, or the position carried across a
# source switch) may stay un-landed before the player stops promising it
# and says so - the owner's "the Skipping to X:XX ... keeps loading but
# never takes me there", 22 August 2026, where the wait had no end and
# no message. 45s: the stream layer's own waits are 12s each, and the
# owner's worst observed resume-to-picture wait was ~30s (his earlier
# "it takes ~10-30 sec then the vid plays"), so anything past 45 is a
# seat that is not coming and narrating it further is a lie. Not
# measured against a genuinely dead swarm - those cannot be fabricated
# on demand - but every live landing measured (three real titles,
# 22 August 2026) came in far under it.
SEAT_GIVE_UP_S = 45.0
# How close to the buffered edge a forward seek may land before it is
# treated as "into data we already have". One second of slack, because
# demuxer-cache-time is the *demuxer's* reach and the last of it is not
# always decodable.
SEEK_BUFFER_MARGIN_S = 1.0

# How often the seek strip's light band re-reads what the torrent has on
# disk (PlayerPage._refresh_disk_reach). A second is finer than one
# column of a 2560px strip moves for any real episode, and the read is
# one libtorrent call.
DISK_REACH_POLL_MS = 1000
# How long after the first frame the seek bar's pictures get their process.
SEEK_PREVIEW_DELAY_MS = 500
# The engine's hash, out of the url mpv is given: the engine's own
# http://127.0.0.1:PORT/HASH/N or the atomic:// copy of it.
_ENGINE_URL_HASH = re.compile(r"127\.0\.0\.1:\d+/([0-9a-fA-F]{40})/")

# When an episode counts as watched. Credits and a next-episode teaser
# are routinely the last ~10%, so waiting for the file to actually end
# would mean most finished episodes never got marked.
WATCHED_FRACTION = 0.85

# **A thin letterbox is filled, a wide one is kept.** The owner, 11 December
# 2026, full screen on Whalefall: "why in Fullscreen mode in the player there
# is black on the bottom like the low bar is cutted???????", and after it was
# explained as the film's own letterbox, "the black on the bottom of the
# player while FS is still there". Measured: the file is 1920x1040 (1924x1040
# after its pixel shape, 1.85:1), which on his 2560x1440 panel leaves a 28px
# band under the picture - thinner than the 120px lower bar, so the bar's
# controls sit on the picture and its bottom margin on black, which reads as
# a bar cut short. On a 1920x1080 test window: 22 black rows with panscan 0,
# none with panscan 1 (scratch h_panscan.py). Filling costs the picture's
# sides 1.9% each at 1.85:1 and 3.1% at 1.90:1; past LETTERBOX_FILL_MAX (a
# 2.39:1 film would lose a quarter) the bands stay, and there the whole bar
# sits on black and does not look cut.
LETTERBOX_FILL_MAX = 1.07

# Whether opening an episode ticks it watched by itself. False in this
# app - helpers/player_watch_threshold_patch sets it at startup, and the
# mark is written only once the playhead passes WATCHED_FRACTION.
#
# It is a flag rather than a second open_player because that is what it
# used to be: the patch carried a copy of this module's open_player with
# the tick removed, and the copy silently missed every fix the original
# gained afterwards - the web pages being put down for the player and
# the keyboard being taken back from Edge, both of which had therefore
# never once run (measured 12 September 2026).
MARK_WATCHED_ON_OPEN = True

# Step of 2, not 4 - the owner's ask, 23 August 2026: one press of 4
# jumped past the size he wanted. The buttons print the step
# (add_stepper's step_text), so nothing else encodes this number.
SUB_SIZE_DEFAULT = 55          # mpv's own default for sub-font-size
# The Subtitles panel's Font row (the owner, 2 October 2026: "an option
# to change the subtitles font? especially for arabic"). A curated list
# rather than every family: 79 installed fonts here can draw Arabic and
# most of them are display faces (outlined, striped, LED) nobody reads a
# film in. Readable Windows faces first, then free Arabic families he
# may install; each is offered only where it is installed (QFontDatabase,
# Arabic writing system), so another machine shows its own subset.
# SUB_FONT_DEFAULT is mpv's own: "sans-serif" for text tracks and each
# .ass style's own font - the row's "Default".
SUB_FONT_DEFAULT = "sans-serif"
SUB_FONT_CHOICES = (
    "Segoe UI", "Arial", "Tahoma", "Calibri", "Sakkal Majalla",
    "Simplified Arabic", "Traditional Arabic", "Arabic Typesetting",
    "Andalus", "Aldhabi", "Microsoft Sans Serif", "Times New Roman",
    "Dubai", "Noto Naskh Arabic", "Noto Sans Arabic", "Noto Kufi Arabic",
    "Cairo", "Tajawal", "Almarai", "IBM Plex Sans Arabic", "Amiri",
    "Scheherazade New", "Lateef", "Readex Pro",
)
# **The stepper moves in whole percentage points of that default**, so
# the number on screen really changes by what the button says - the
# owner's ask, 26 August 2026: "make the font +/- in 5% not 4% and make
# sure that the value really increases and decreases by 5%".
#
# It used to be an absolute step of 2 against a default of 55, which is
# 3.64% - displayed as "4%" because the label rounds, and never actually
# 4: pressing + three times from 100% gave 104, 107, 111. Deriving the
# step from the default instead makes 100 -> 105 -> 110 exact, and the
# button's own caption (step_text, below) is computed from the same two
# numbers so it cannot drift from what pressing it does.
#
# The bounds are percentages for the same reason: at 28 and 90 the ends
# were 51% and 164%, which no number of 5% presses lands on.
SUB_SIZE_STEP_PCT = 5
SUB_SIZE_STEP = SUB_SIZE_DEFAULT * SUB_SIZE_STEP_PCT / 100.0
SUB_SIZE_MIN = SUB_SIZE_DEFAULT * 0.50
SUB_SIZE_MAX = SUB_SIZE_DEFAULT * 1.65
SUB_DELAY_STEP = 0.1


def _bare_number(text):
    """A stepper field's text with its unit taken off.

    The three subtitle values are shown with units - "+0.4s", "110%",
    "-12" - and the owner asked for them to be typable. Rather than let
    the validator accept "s" and "%" so the display stays honest (which
    would also let a stray letter through), the unit is stripped here on
    the way in and re-applied by the caller's own _*_text() on the way
    out.
    """
    keep = "".join(c for c in str(text or "") if c.isdigit() or c in "-.")
    # A "+" prefix is display only; a "-" is meaning, so only the minus
    # survives, and only where it belongs.
    if keep.startswith("-"):
        return "-" + keep[1:].replace("-", "")
    return keep.replace("-", "")

# Hold-to-repeat on the +/- steppers. See _stepper_button: a tenth of a
# second per click is unusable for a release seconds out of sync.
STEPPER_REPEAT_DELAY_MS = 350
STEPPER_REPEAT_MS = 120

# Where mpv puts the subtitle line, as a percentage of frame height
# (100 = hard against the bottom, which is mpv's default). The controls
# are a faint veil now, not a slab, but a subtitle *behind* them is
# still unreadable - two layers of text over each other is worse than
# one over video - so the line still steps up out of the way while they
# show. At CONTROLS_HEIGHT 96, 96px of an 800px window is 12%, so 87
# clears it with a little air.
SUB_POS_CLEAR = 100
SUB_POS_ABOVE_CONTROLS = 87

# The owner's own adjustment, added to whichever of the two above is in
# force (see _apply_sub_position). Negative lifts the line off the
# bottom; the pair compose, so subtitles nudged up by hand still step
# further up when the controls appear rather than jumping back down.
#
# -60 is as far as is useful: it puts the line at 40% of frame height,
# which is above the middle of the picture. +10 exists because a release
# with burned-in credits along the very bottom is the one case for
# pushing *down*, and mpv clamps at 100 anyway.
SUB_POS_OFFSET_MIN, SUB_POS_OFFSET_MAX, SUB_POS_OFFSET_STEP = -60, 10, 2

# ---------------------------------------------------------------------
# Skipping the opening, the ending and a recap
#
# Three sources feed this, and they are different kinds of answer rather
# than one with backups (see helpers/skiptimes.py for the other two):
#
#   * the release's **own chapter markers**, read straight out of mpv -
#     free, instant, offline, and exactly right when a fansub included
#     them;
#   * **AniSkip**, keyed by MyAnimeList id - verified live, Demon Slayer
#     ep5 answers op 44.2-134.2s and ed 1290.6-1380.6s;
#   * **TheIntroDB** and **IntroDB**, keyed by IMDb id, asked beside
#     AniSkip; an interval two of them agree on outranks the chapter
#     names, a lone one does not (see _on_skips).
#
# A chapter whose title contains one of these is that kind of chapter.
# Matched on whole words where the word is short ("op", "ed"), or the
# episode's own "Episode" chapter would match "ed".
# "titles"/"theme" are here for **live action**, which AniSkip cannot
# help with at all: it is keyed by MyAnimeList id, and a series like
# House of the Dragon has none (measured - `mal_id` answers None), so a
# release's own chapter markers are the only source it has. Those
# releases name the title sequence "Main Titles", "Title Sequence" or
# "Opening Titles" rather than "OP", and none of those matched.
# **"teaser" is deliberately not here.** A teaser is the scene *before*
# the title sequence - the cold open - so naming it the opening offers to
# skip the first minutes of the story. It was added with the live-action
# words above, where none of the real examples ("Main Titles", "Title
# Sequence", "Opening Titles") needed it. This is half of the owner's
# "it is not accurate at all, you must keep in mind that not all intros
# start from 0:00"; the span check below is the other half.
#
# **"avant" is gone for the same reason, 23 August 2026.** It is the
# Japanese BD chapter name for the avant-title - the cold open *before*
# the OP - and disc rips are chaptered Avant / OP / Part A / Part B / ED.
# With it here, Avant@0:00 and OP@1:30 both classified as openings, so
# "Skip Intro" showed at 0:00, pressing it seeked to 1:30 - the start of
# the real opening - where the second interval showed "Skip Intro" again.
# That is the owner's report, word for word, and it reproduced exactly
# from the unmodified functions. The general form of the same mistake
# (an "Intro" chapter at 0:00 followed by "Opening") is handled in
# _skips_from_chapters, which keeps only the last of two touching
# openings.
_CHAPTER_OPENING = ("opening", "op", "intro", "titles", "title", "theme")
_CHAPTER_ENDING = ("ending", "ed", "outro", "credits", "closing")
# **"prologue" is gone, 24 August 2026 - the third time this exact
# mistake has been paid for.** "teaser" and then "avant" were removed
# for the same reason and it is the same reason again: a prologue is the
# cold open, which is the *story*, not a summary of an earlier episode.
# BD and fansub releases chapter it Prologue / OP / Part A / Part B / ED,
# so with the word here the first chapter of an episode classified as a
# recap and the button said "Skip Recap" over the opening scene. That is
# the owner's "I tested it in AOT 1st ep 1st season and it was showing
# skip recap while it was not a recap". The general rule this keeps
# proving: only words that mean *previously-seen footage* belong here.
_CHAPTER_RECAP = ("recap", "previously")
# "Post-Credits Scene" is story, whatever word it holds: Yozakura S01E11's
# (22:24-24:03) was offering "Next Episode" over the scene (27 December 2026).
_CHAPTER_BESIDE = ("post", "mid", "pre", "after", "before", "scene")


# **A numbered chapter says nothing about what is in it** (28 December 2026,
# his "the intro skip is not good"). EMBER's Mission: Yozakura Family S01E13
# is 'Scene 1' 0-717, 'Scene 2', 'Scene 3', 'Credits': naming its credits made
# it a file that names its sections, so 'Scene 1' was read as story and
# IntroDB's 92-182 was refused, with no other source to offer it. By its
# frames the song runs 94.0-184.0. Its E11 and E12 name an 'Intro' beside the
# same numbers, and there a number is still story.
_CHAPTER_NUMBERED = re.compile(r"(?:(?:scene|chapter)\s*)?\d*", re.I)


def _chapter_words(title) -> set:
    """The words a chapter's title is judged by."""
    words = set(re.findall(r"[a-z]+", str(title or "").lower()))
    if "credits" in words and words & set(_CHAPTER_BESIDE):
        words.discard("credits")
    return words


# A chapter marker is only believed as an opening if it starts within
# this much of the episode - a "Part 2" chapter at 15 minutes is not an
# opening however it is named. Measured 22 August 2026 over 18 real
# AniSkip openings across eight of the owner's titles: median start
# 84.5s, and 17 of 18 under 192s (the outlier is Demon Slayer's
# double-length premiere, whose OP is filed at 1270s). Left at 600
# rather than tightened to match, because the span check below is the
# lever that was actually missing and changing two thresholds at once
# would leave neither measured.
CHAPTER_OPENING_WINDOW_S = 600.0
# **How long an opening or an ending actually runs.** A chapter interval
# ends where the *next chapter starts*, which for a release that marks
# whole acts is minutes away - and the Skip button seeks to that end, so
# an 8-minute "opening" jumps 8 minutes into the story. That is the rest
# of "not accurate at all", and nothing checked it: `skiptimes._clean`
# holds crowd answers to 3-150s, but chapters never went through it.
#
# Measured the same day, same 18 openings and 20 endings: openings run
# 60.0-91.5s (median 90.0), endings 69.8-114.3s (median 90.0). The floor
# is set at 30 rather than 60 because that sample is anime-only and a
# live-action main title can legitimately be half the length; anything
# under 30s is a logo card, which is not worth a button. The ceiling is
# skiptimes.MAX_SPAN_S, comfortably above the longest measured.
CHAPTER_SPAN_MIN_S = 30.0
CHAPTER_SPAN_MAX_S = 150.0
# **A recap is bounded too now.** It used to be exempt from the span
# check entirely, on the reasoning that recaps genuinely vary
# (measured 17.4-90.0s) and that landing on the opening is harmless.
# What that exemption actually allowed is the failure above: a first
# chapter running to the first act break - LOST S06E01's is 0.00 ->
# 434.06s, measured - classified as a recap and offering to throw the
# viewer seven minutes in. The floor is lower than an opening's because
# a real "previously on" can be under half a minute; the ceiling is
# skiptimes.MAX_SPAN_S like everything else.
CHAPTER_RECAP_SPAN_MIN_S = 8.0
CHAPTER_RECAP_SPAN_MAX_S = 150.0
# Below this, a chapter's claim to be the opening loses to AniSkip's -
# see _on_skips. Deliberately near zero rather than at the measured
# minimum start of 27.4s: this only decides which of two sources to
# believe, and a real opening that genuinely does begin in the first few
# seconds should not be thrown away on a distribution's say-so.
CHAPTER_OPENING_MIN_START_S = 5.0

# The button sits above the controls bar, right-aligned - out of the
# subtitles' way and where a remote's "skip" lives on every streaming
# app. Hidden the instant playback leaves the interval.
# How tall the Subtitles panel's two scrolling columns are - enough for
# ~7 rows; the settings column beside them is three steppers and sets
# the panel's natural height.
SUBS_PANEL_COLUMN_H = 380

SKIP_BUTTON_SIZE = (184, 48)
SKIP_BUTTON_MARGIN = 28
# Out of full screen (his ask, 2 October 2026): further in from the edge.
SKIP_BUTTON_MARGIN_WINDOWED = 96
# SkipOfferButton's face (2 October 2026): the details page's Play
# radius, and a solid near-black under a white outline at 70%, which is
# Netflix's translucent skip box made solid.
SKIP_BUTTON_RADIUS = 6
SKIP_BUTTON_GROUND = "#141414"
SKIP_BUTTON_OUTLINE = "#b3b3b3"
SKIP_BUTTON_OUTLINE_W = 1.5
SKIP_NEXT_HOVER = "#d9d9d9"
# How long before the end of the file "Next Episode" appears even with no
# ending interval known - most releases run credits over the last minute.
NEXT_TAIL_S = 60.0
# How far into an episode the *next* episode's top release may be
# created - see _maybe_prewarm_next. This used to be a tail window
# (last 180s of the episode), on the reasoning that only the credits
# were safe; the owner's ask, 22 August 2026, is the opposite end:
# "make the next ep loads after ~100 sec from the current ep started
# playing so that when I go to next it goes smoothly". The judgement
# call, made deliberately: warming this early means the next torrent
# runs beside the playing one for most of the episode, and what makes
# that safe is not this number but the same safety condition the tail
# window had - nothing is warmed until the playing file is *complete*
# (torrent_engine gives it priority 7, so on a live swarm it usually is
# well before 100s), at which point playback reads from disk and the
# connection is idle. An incomplete file keeps the warm waiting, however
# far past 100s the episode is.
PREWARM_AFTER_S = 100.0

# 2x the per-request timeout the site modules use, for the same reason
# they bound a chain rather than each step: several sources tried in
# sequence is not "one timeout".
STREAM_BUDGET_S = 24
SUBTITLE_BUDGET_S = 24

# How a subtitle is named in the list: "<Language> <n> <Provider>" -
# "Arabic 1 OpenSubtitles", "Arabic 2 SubDL", "English 1 SubtitleCat"
# (the owner's ask). The release name it used to show was the raw file
# stem - group tags, resolution and hash - which said nothing about what
# picking it would give you, and two entries from one provider were
# routinely indistinguishable. The count restarts per language *and*
# provider, so the numbering answers "the second Arabic one from SubDL".
SUBTITLE_LANGUAGE_NAMES = {
    "ar": "Arabic", "ara": "Arabic", "en": "English", "eng": "English",
    "fr": "French", "es": "Spanish", "de": "German", "ja": "Japanese",
    "jp": "Japanese", "ko": "Korean", "zh": "Chinese", "tr": "Turkish",
    "ru": "Russian", "pt": "Portuguese", "it": "Italian", "nl": "Dutch",
    "id": "Indonesian", "hi": "Hindi", "fa": "Persian", "he": "Hebrew",
}

# The controls hold two rows now - the seek strip with its end times on
# top, the buttons under it (the owner's reference layout) - so the
# height is both rows plus margins: 22 + 48 + 8 + 10 + 8 spacing = 96.
# Top: 38px icon buttons + 4 + 4 = 46, so 50 leaves 4.
CONTROLS_HEIGHT = 96
TOPBAR_HEIGHT = 50
# The title takes what the top bar has left (_refresh_title_label): never
# under TITLE_MIN_WIDTH, TITLE_SLACK kept clear, and the codec text beside
# the pills given at least TITLE_SOURCE_RESERVE, since it grows after the
# title is fitted ("HEVC - 10-bit - HDR", or "Buffering...").
TITLE_MIN_WIDTH = 220
TITLE_SLACK = 24
TITLE_SOURCE_RESERVE = 170
PANEL_WIDTH = 460
# The launcher's row icons, logical px - Home's list draws its app and
# site icons at 28 (app.css .tart).
LAUNCH_ICON_PX = 28
# app.css .rlaunch's 300px plus the panel's own 16px margins each side.
LAUNCH_PANEL_WIDTH = 332
PANEL_MAX_HEIGHT = 520

# How far the overlay bars' corners are rounded, and the one place the
# number lives: the QSS fill and the window mask that cuts the native
# window to the same shape have to agree, or a hard square corner shows
# through the rounded fill (see _round_overlay).
BAR_RADIUS = 16

# The episode list, down the left. Widened three times at the owner's
# request (250 -> 320 -> 360 -> 400): the rows carry the episode's own
# name, its date and a badge now, like the details page's list, and 360
# elided most names.
EPISODE_BAR_WIDTH = 400

# How many rows to show for a season the entry carries no length for -
# the ones the ‹ › nav reaches that latest_available does not name. A
# guess, deliberately conservative: a row that resolves to nothing is a
# soft "no source", where omitting a real episode is a dead end.
DEFAULT_SEASON_EPISODES = 12

# How see-through the panels are, 0-255. Pushed glassier at the owner's
# request (was 205 / ~80%). 180 is ~70%: a bright frame reads clearly
# through the panel now, and legibility is held up not by opacity but by
# the fill being pushed down toward near-black (see _bar_style) - a
# dark scrim under white text survives a lower alpha where the old mid
# SURFACE fill would have washed out. SetLayeredWindowAttributes applies
# one uniform alpha to the whole window, text included, so the scrim, not
# the alpha, is what has to carry the contrast.
BAR_ALPHA = 180
# The two full-width bars sit under this fainter veil - a soft
# darkening behind the buttons rather than a slab (the owner's
# reference picture). The top bar wore no veil at all for a while (its
# background was colour-keyed to nothing); that ended when the key
# failed on the owner's display and rendered as black boxes around the
# title and buttons - see _build_top_bar.
# **255 - the bars are opaque now.** They carried a 130/255 DWM veil so
# the picture read through them as glass, and the veil dims *everything*
# in the window uniformly: a native child window has one alpha for all
# its pixels (per-pixel alpha is not available to a child; the colour-key
# route was tried and abandoned - see _hard_edge_font), so the buttons,
# the glyphs and the time labels were all at half strength. That is the
# owner's "make the player UI buttons not transparent, only make the
# frame behind them as is (Like stremio)". The glass look is kept by
# painting the *frame* pre-blended instead (_bar_style): the fill is
# darkened by the same 130/255 the veil used to apply, so over the
# letterbox black the bars sit on the frame reads as it always did,
# while everything drawn on it is at full strength - which is exactly
# what Stremio's bar is.
# **230 - "a bit transparent", the owner's own words on seeing 255.**
# The full history in one line each: 130 made every button and label
# half-strength (uniform DWM alpha dims the whole native window, and
# per-pixel alpha is not available to a child window); 255 made the
# buttons right and the frame a slab he then asked to see through
# again. 230 is the split: buttons at ~90% read as solid, the frame
# genuinely shows the picture behind it. The fill colours went back to
# the theme's own the moment the heavy veil left - the pre-darkening
# existed only to fake 130 on an opaque window.
# 200, down from 230 - the owner on the 230 build: "the ui looks
# perfect ... make JUST the frame a bit more transparent". Buttons at
# ~78% still read solid on the near-black fill; below ~180 they start
# going grey again, which is where this journey began.
CONTROLS_VEIL_ALPHA = 200
# The statistics grid's name column, wide enough for "Loaded Time" at
# 10.5pt with room to spare, so the values line up in one column.
STATS_NAME_WIDTH = 104
# **The top bar alone is opaque, and that is the owner's ask, 30 August
# 2026: "make the upper bar while the video playing exactly the same as
# when the video is still loading (logo is showing)."**
#
# Nothing about the bar changes between those two states - it is what is
# *behind* it that does. SetLayeredWindowAttributes applies one uniform
# alpha to the whole window, so at 200 the bar is 78% opaque and 22% of
# whatever sits under it comes through: during loading that is the
# near-black startup backdrop, so the bar reads as a solid dark strip;
# once the picture starts it is the video, so the same bar suddenly
# carries a moving image through it. Two different looks from one
# constant.
#
# The lower controls keep 200 - that value is itself an explicit ask
# ("the ui looks perfect ... make JUST the frame a bit more
# transparent", against a 230 build), and the bar the owner is talking
# about here is the upper one.
TOPBAR_VEIL_ALPHA = 255
# What the panels' scroll viewport paints as its ground - matched to
# the bar gradient's body so rows scroll over a solid, blit-friendly
# fill instead of transparency (see OverlayPanel).
_VEIL_FACTOR = 200 / 255

_GWL_EXSTYLE = -20
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020
_LWA_ALPHA = 0x00000002
_VK_LBUTTON = 0x01
# The two side buttons. Polled with the left one and for the same reason:
# mpv owns the video's own child window, so a press over the picture is
# never delivered to Qt at all (see _poll_mouse and VideoSurface).
_VK_XBUTTON1 = 0x05     # mouse 4 - "back"
_VK_XBUTTON2 = 0x06     # mouse 5 - "forward"

# How long an episode *switch* may wait before the loading frame is
# shown at all - see _show_loading_soon. Under this, a season pack
# that is already downloading hands over the next episode's first
# frame with nothing flashing in between.
LOADING_FLASH_GUARD_MS = 350

# And how long a *mid-playback* stall may last before the same frame goes
# up over the picture - the owner's ask, 22 August 2026: "show the
# loading image while buffering". Longer than the guard above on
# purpose, and the two are not the same decision: that one covers a
# window with nothing in it yet, this one covers a picture that is
# already there, so being wrong costs a black frame over content the
# user was watching. mpv's `paused-for-cache` flips true for stalls of
# every size, including ones that resolve in a few hundred milliseconds,
# and those must show nothing at all. **Not measured against a live
# stall** - there is no way to provoke a real one from a harness here -
# so it is set from the cost of being wrong rather than from a number.
BUFFER_FRAME_GUARD_MS = 700

# The startup gauge's drift: how often it recomputes, how much one silent
# tick may add (0.005 per 250ms = 2% a second), and how far past
# *confirmed* progress the drift may run before it parks and pulses.
# Measured before the ticker existed: across a real 14.7s episode start
# the logo's fraction was written exactly twice - 0.04 when the logo art
# landed, 1.0 at the same instant as the first frame - because mpv's
# cache-buffering-state, the gauge's only input, reports an engine URL
# exactly once, already at 100. Every earlier phase has real numbers of
# its own (_startup_snapshot); the drift only covers the gaps between
# them, and the headroom is what stops it promising a finish the swarm
# has not delivered.
STARTUP_TICK_MS = 250
# How long the startup gauge may stand still before the loading frame
# starts saying why in words as well. Long enough that an ordinary cold
# start - measured at 14.7s end to end, 9.1s of it in one stretch
# between handing mpv the URL and its first buffering report - never
# trips it, short enough that a stalled swarm does not leave a silent
# poster on screen. See PlayerPage._update_startup_status.
STARTUP_SILENT_LIMIT_S = 12.0
STARTUP_CREEP = 0.005
STARTUP_HEADROOM = 0.08

# How long after a panel opens, closes or rebuilds the click-to-pause
# poll ignores clicks - see _click_toggle. The poll samples the mouse
# up to 40ms late, and a panel that changed shape under a click (the
# resolution drill-down replacing a tall list with a short one) made
# the *same press* that chose a row read as a click on the video
# behind where the row used to be, which dismissed the drill-down the
# press had just opened (the owner's "clicking 4K closes the window").
#
# **This was 0.45s and that is what "I need to click 2 times on the
# screen to close it" was.** A wall-clock window cannot tell the press
# that caused the change from the next, genuine one, so every dismissal
# inside 450ms of the panel opening - or of any *rebuild*, and late
# sources, a track-list update and every Download row all rebuild - was
# swallowed in silence. Measured 22 August 2026 on the real widget with
# real mouse input: a dismiss click 200ms after a rebuild closed the
# panel 0 times out of 4; the same click with no rebuild, 3 of 4. The
# press the change belongs to is now identified rather than timed
# (`_guard_click`), so this is only the backstop for the one case an id
# cannot name - a click so fast that the 40ms poll never saw it go down,
# which can only surface on the very next tick.
PANEL_CLICK_GUARD_S = 0.12

# Segoe Fluent Icons codepoints, same family the sidebar uses (see
# theme.FONT_STACK_ICONS) - monochrome, so they take the button's colour
# instead of an emoji's own.
#
# Every one is written as a \u escape rather than pasted. That is not
# style: these are private-use codepoints, so a pasted one is invisible
# in a diff - which is how a wrong glyph gets reviewed as correct - and
# any tool that re-encodes this file turns it into mojibake. reader.py
# carries the same note, from the same cause.
# Only the episode list's "this one is playing" marker now. The big
# transport disc draws its own play triangle and pause bars (see
# PlayPauseButton) rather than setting a glyph as text: E769, the Fluent
# Pause, spaces its two bars far enough apart that the owner read them as
# two separate marks rather than one control.
ICON_PLAY = "\ue768"
ICON_PREV = "\ue892"
ICON_NEXT = "\ue893"
ICON_VOLUME = "\ue767"
ICON_MUTED = "\ue74f"
ICON_FULLSCREEN = "\ue740"
ICON_EXIT_FULLSCREEN = "\ue73f"
ICON_SUBTITLES = "\uf2b7"   # Translate - this opens the
                            # subtitle search, including the AI
                            # translation rows (the owner's ask).
# Leaving the player, at the far left of the top bar. E72B is Back -
# the plain left arrow, the same glyph the details page's back button
# carries (the owner's ask: a normal back arrow, not E892's
# previous-track arrow, which repeated the transport's previous-episode
# glyph two rows apart and read as the same control twice).
# reader.py's leave button carries the identical glyph, so every
# overlay opens with the same way out.
# The way out of the player. The same single chevron the sidebar folds
# with (main.FOLD_CLOSE_ICON), at the owner's ask: leaving and folding
# both mean "collapse this back to where it came from", and the reader
# and the details page's back button now carry it too, so one shape
# means "back" everywhere.
ICON_EXIT = "\ue76b"
# The episode-list opener, immediately right of the door, is drawn now
# (drawn_icons.paint_episodes, 2 October 2026), not E8FD BulletedList.
# Marks an episode already watched in the episode list. E73E is
# CheckMark - the tick alone, not the boxed E73A, which would read as a
# checkbox waiting to be clicked rather than a state already reached.
ICON_WATCHED = "\ue73e"
ICON_DOWNLOAD = "\ue896"
# A speaker with waves (Fluent Volume3) for the embedded-tracks button.
# It was E8D6, the sound-bars glyph, which the owner read as a *music*
# mark rather than "the audio and subtitle tracks inside this file" -
# a speaker is the symbol asked for. Distinct from the mute button's
# E767 so the two controls never read as the same one twice.
# The audio button and the settings globe are drawn by hand now
# (helpers/drawn_icons): the waveform and the sidebar's globe he asked
# for on 7 September 2026, in place of the E9D9 and E774 glyphs.

# WiFi bars - the owner asked for this button by its icon (24 August
# 2026, with a screenshot of the numbers it should open). An escape
# rather than the bare character, for the reason every glyph in this
# file is one: a re-encoding tool turns them into mojibake.
ICON_STATS = "\ue701"
# AllApps, the grid of squares - the Apps & Websites launcher (29 October
# 2026). The reader's bar carries the same glyph (app.js launcherMenu).
ICON_LAUNCH = "\ue71d"
# ...in the reader's face and size, 14 CSS px - logical pixels in both
# places, so the stylesheet says px (see launch_btn).
LAUNCH_GLYPH_FACE = "Segoe MDL2 Assets"
LAUNCH_GLYPH_PX = 14
ICON_RELOAD = "\ue72c"      # Refresh - the circular arrow, the same
                            # picture every other reload in this app
                            # uses. Not ICON_SYNC (\ue895), which is the
                            # two-arrow "sync with a service" glyph and
                            # would read as talking to a server.

# Two buttons came off the control bar at the owner's request and their
# glyphs went with them: the globe (E774), which opened a little menu of
# Embedded Translation and Sources, and the screen (E7F4), which opened
# the resolution drill-down. Embedded Translation is a row in the
# settings panel now, and the resolution drill-down was already on the
# top bar pill and in Settings - each button was a second door onto a
# room that already had one, which is what made the row crowded.


# A stepper's two buttons. Minus and plus, not the ‹ › arrows they were:
# the owner was explicit that the arrows read as "scroll through a list"
# rather than "make this number smaller / larger", which is what these
# actually do. U+2212 (a real minus, wider and centred) over the ASCII
# hyphen, and both are plain text-font glyphs so they sit on the value's
# own baseline where a Fluent glyph would not.
GLYPH_MINUS = "−"
GLYPH_PLUS = "+"
# A right chevron for a drill-down row (the resolution list). Text-font
# U+203A rather than a Fluent chevron for the baseline reason above.
GLYPH_CHEVRON = "›"
# The season-nav pair beside the episode panel's "Season N" heading.
GLYPH_CHEVRON_LEFT = "‹"
GLYPH_CHEVRON_RIGHT = "›"


# ---------------------------------------------------------------------
# Small helpers


def _canonical_quality(quality) -> str:
    """"4k" and "2160p" name one resolution and must not read as two."""
    quality = str(quality or "").lower()
    return "2160p" if quality == "4k" else quality


def _prime_kwargs(function, seat):
    """Tell `streams.prepare`/`prepare_fastest` that playback is going
    to start part-way in, if this build's copy of them can hear it.

    This is the player's half of the owner's "when the alert 'resumed
    from 9:23' appears it takes ~10-30 sec then the vid plays". The seat
    is known here, seconds before mpv asks to seek to it, and it is
    useless unless the engine gets it in time to prioritise the pieces
    at that offset instead of the head of the file. `start_at` and
    `duration` (both seconds, both straight off the resume record) are
    what streams.py takes; a *fraction* is what it computes from them,
    so passing one without the other says nothing and both go together
    or neither does.

    Filtered against the real signature rather than assumed, because
    this landed while the engine side was still being written and a
    build without it must not raise. Never raises for any other reason
    either: a signature that cannot be read is one that does not take
    it. `seat` is PlayerPage._prime_seat's (seconds, total)."""
    start_at, duration = seat or (None, None)
    if not start_at or not duration:
        return {}
    try:
        params = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return {}
    if "start_at" not in params or "duration" not in params:
        return {}
    return {"start_at": float(start_at), "duration": float(duration)}


def _runtime_kwargs(function, runtime_s) -> dict:
    """`runtime_s=` for streams.prepare_fastest when this build's copy
    takes it - the same signature filter _prime_kwargs applies, for the
    same reason: the race judges a lane against the bitrate the file
    needs, and the runtime is half of that number."""
    try:
        runtime_s = float(runtime_s or 0.0)
    except (TypeError, ValueError):
        return {}
    if runtime_s <= 0:
        return {}
    try:
        params = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return {}
    if "runtime_s" not in params:
        return {}
    return {"runtime_s": runtime_s}


def _format_time(seconds) -> str:
    if seconds is None:
        return "--:--"
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def entry_identities(entry) -> list:
    """Every string this title's resume records could be filed under,
    best first.

    **A title played from Discover has no `id` at all**, and that was the
    owner's "when I played LOST series 1st ep it took me to 7:14!!!". An
    entry only gets a uuid when it is *saved* to the library
    (details.py mints one in `_save`; the Save button is shown exactly
    while `entry["id"]` is empty), so every unsaved title reached
    `_resume_key` with `entry_id=None` and every one of them filed under
    the same `"None|s1e1"`. Measured 22 August 2026 against the owner's
    own player_state.json: seven live records keyed `None|s1e1`,
    `None|s1e2`, `None|s3e2`... shared by every unsaved series he had
    opened, and a fresh LOST S01E01 loaded whatever the last of them
    held - 7:14 in his case, reproduced exactly in the harness.

    So identity falls back: the saved uuid, then the IMDb id (stable,
    global, and what every source here is keyed by), then the title
    itself. Several are returned rather than one because the IMDb id is
    resolved in the background (`details._on_resolved_id`) and can be
    absent on one visit and present on the next - saving under the best
    available and *reading* every candidate means a late resolve costs
    nothing, where a single key would silently lose the seat.

    An entry with none of the three gets an empty list, and nothing is
    saved or loaded for it - which is the honest answer, and is what
    stops "no identity" from becoming a shared bucket again."""
    entry = entry or {}
    identities = []
    saved = str(entry.get("id") or "").strip()
    if saved:
        identities.append(saved)
    imdb = str(entry.get("imdb_id") or "").strip().lower()
    if imdb:
        identities.append(f"imdb:{imdb}")
    # Punctuation and case only, deliberately: this is a fallback for a
    # title with no ids at all, and anything cleverer (stripping
    # subtitles, say) would start merging distinct shows.
    title = re.sub(r"[^a-z0-9]+", "", str(entry.get("title") or "").lower())
    if title:
        identities.append(f"title:{title}")
    return identities


def _resume_key(identity, season, episode) -> str:
    """One id per *episode*, not per entry - a series resumed at E4 must
    not hand its position to E5. `identity` is one of
    entry_identities()'s, never a raw `entry.get("id")`."""
    if episode:
        return f"{identity}|s{int(season or 0)}e{int(episode)}"
    return f"{identity}|film"


def _imdb_of(entry) -> str:
    return str((entry or {}).get("imdb_id") or "").strip().lower()


def _same_work(record, entry, season, episode) -> bool:
    """This record belongs to this episode of this title by IMDb id, under
    whatever key it was filed.

    **A title taken off the list keeps its place.** Records are filed under
    the best identity going, which for a saved title is its uuid - and a
    title removed from the list has no uuid, only the IMDb id on its History
    row, so nothing could find them. Measured 3 November 2026 on his data:
    38 records across 10 titles under a uuid no library file holds; Bleach:
    TYBW, 21:54 into S04E10, Continue opened S04E01 at 0:00. The IMDb id is
    stored on the record from now on. Those 38 carry nothing to tell whose
    they are, and they stay where they are."""
    imdb = _imdb_of(entry)
    return bool(imdb) and str(record.get("imdb_id") or "").lower() == imdb and (
        record.get("season") == season and record.get("episode") == episode)


def _resume_keys(entry, season, episode) -> list:
    return [_resume_key(identity, season, episode)
            for identity in entry_identities(entry)]


def load_resume(entry, season, episode):
    """The saved position for this episode, or None.

    Every identity is tried, not just the best one - see
    entry_identities for why a title can be filed under two."""
    keys = _resume_keys(entry, season, episode)
    if not keys:
        return None
    records = storage.load(RESUME_FILE, [])
    for key in keys:
        for record in records:
            if record.get("id") == key:
                return record
    for record in records:
        if _same_work(record, entry, season, episode):
            return record
    return None


def save_resume(entry, season, episode, position, duration, release=None):
    """Remember where this episode got to, **and what it was playing**.

    `release` is the owner's ask of 25 August 2026: "make sure to use
    the same source I used before, when I continue watching". Without it
    the record held a position and nothing about where that position
    came from, so continuing re-ran the whole race and very often landed
    on a different release - a different encode, different audio and
    subtitle tracks, and a seat measured against a runtime that was no
    longer the same file's.

    update_entry first, because it re-reads the file and touches exactly
    one record - writing a whole list back from a page is what erased a
    batch of imported games once (see storage.update_entry). The append
    below is the one case it cannot serve, there being nothing to update
    yet; it is safe here specifically because this file has a single
    writer - one player page, on the UI thread - unlike tracker.json."""
    keys = _resume_keys(entry, season, episode)
    if not keys:
        return          # no id, no imdb id, no title: nothing to key by
    _put_record(keys[0], {
        "entry_id": entry_identities(entry)[0],
        "imdb_id": _imdb_of(entry),
        "season": season, "episode": episode,
        "position": float(position or 0.0),
        "duration": float(duration or 0.0),
        # Left alone when this call does not know it, rather than
        # written as None: a save from a path with no stream in hand
        # would otherwise erase the release the last one recorded.
        **({"release": release} if release else {}),
        "updated_at": storage.now_iso()})


def _put_record(key, fields):
    """Write one record into the player's own file, updating in place
    when it is already there.

    update_entry first, because it re-reads the file and touches exactly
    one record - writing a whole list back from a page is what erased a
    batch of imported games once (see storage.update_entry). The append
    below is the one case it cannot serve, there being nothing to update
    yet; it is safe here specifically because this file has a single
    writer - one player page, on the UI thread - unlike tracker.json."""
    if storage.update_entry(RESUME_FILE, key, fields):
        return
    records = storage.load(RESUME_FILE, [])
    records.append({"id": key, **fields})
    storage.save(RESUME_FILE, records)


# The three subtitle levers that are remembered per *episode* - delay,
# size and vertical offset. The owner's ask, 28 August 2026: "make the
# last delay value and font size used in the same ep autoload when play
# the same ep also the vertical position".
#
# Per episode rather than per title, deliberately: a delay corrects one
# *release's* muxing, and the next episode is very often a different
# release with a different offset - carrying yesterday's correction onto
# it would be worse than starting from zero. Size and position are more
# personal than that and would arguably travel, but they ride in the
# same record because splitting them would mean two stores answering the
# same question at two scopes, and one of them being wrong.
#
# Filed in the resume record, which is already keyed by exactly this
# (entry, season, episode) and already has a single writer on the UI
# thread. That is also why this can write without the position guard
# `_save_position` applies: a lever moved five seconds into an episode
# is a real preference even though the position is not yet worth
# resuming to.
SUB_PREF_FIELD = "sub_prefs"


def save_sub_prefs(entry, season, episode, delay, size, pos_offset,
                   choice=None, synced=False):
    """Remember the levers for one episode, and optionally which
    subtitle was showing. Never raises.

    `choice` is the same recipe `save_subtitle_choice` files per title -
    language, source, provider, label - and it is stored here as well,
    per episode, at the owner's ask of 28 August 2026 ("make the used
    subtitle stored with the font size, delay and others"). The two are
    not in competition: see `_restore_sub_prefs` for which wins.

    Merged rather than overwritten, so a delay nudge does not erase the
    subtitle this episode was watched with and picking a subtitle does
    not reset the delay."""
    try:
        keys = _resume_keys(entry, season, episode)
        if not keys:
            return
        stored = dict(load_sub_prefs(entry, season, episode) or {})
        stored.update({"delay": round(float(delay or 0.0), 2),
                       "size": int(size or 0),
                       "pos_offset": int(pos_offset or 0)})
        if choice:
            stored["choice"] = dict(choice)
        if synced:
            # The delay the sync set, so a later open can tell it from one
            # he set by hand (PlayerPage._keeps_own_delay).
            stored["sync_delay"] = stored["delay"]
        _put_record(keys[0], {
            "entry_id": entry_identities(entry)[0],
            "season": season, "episode": episode,
            SUB_PREF_FIELD: stored,
            "updated_at": storage.now_iso()})
    except Exception:
        logs.exception("Could not save the subtitle preferences")


def load_sub_prefs(entry, season, episode):
    """The three levers for one episode, or None when it has none.

    Read defensively - a record written by an older build has no such
    field, and a hand-edited one can hold anything."""
    try:
        record = load_resume(entry, season, episode) or {}
        found = record.get(SUB_PREF_FIELD)
        return found if isinstance(found, dict) else None
    except Exception:
        return None


def _subtitle_pref_keys(entry) -> list:
    """Where this title's remembered subtitle choice is filed.

    Per *entry*, not per episode: picking Arabic once should carry into
    the next episode and into the next session, which is the whole ask.
    Same identities as the resume records (see entry_identities), so a
    title with no id of its own is still remembered."""
    return [f"{identity}|subs" for identity in entry_identities(entry)]


def load_subtitle_choice(entry):
    """The remembered subtitle choice for this title, or None.

    A *recipe*, never a file: the url a subtitle came from is a
    per-session temporary on most of these providers and will not exist
    next time, so what is stored is the language, the source and the AI
    provider that produced it - enough to find the equivalent row in a
    fresh search (see PlayerPage._match_subtitle_choice)."""
    keys = _subtitle_pref_keys(entry)
    if not keys:
        return None
    records = storage.load(RESUME_FILE, [])
    for key in keys:
        for record in records:
            if record.get("id") == key:
                return record
    return None


def save_subtitle_choice(entry, lang, source, provider, label,
                         url="", release=""):
    """File the title-level choice. `url`/`release` name the individual
    row - see PlayerPage._remember_subtitle_choice for why the source is
    not enough on its own."""
    keys = _subtitle_pref_keys(entry)
    if not keys:
        return
    # No "entry_id" on purpose: resume_point scans the same file by that
    # field, and a subtitle record answering it would be read as a
    # half-watched episode with no season and no position.
    _put_record(keys[0], {"lang": lang, "source": source,
                          "provider": provider, "label": label,
                          "url": url, "release": release,
                          "updated_at": storage.now_iso()})


def forget_subtitle_choice(entry):
    keys = set(_subtitle_pref_keys(entry))
    if not keys:
        return
    records = storage.load(RESUME_FILE, [])
    kept = [r for r in records if r.get("id") not in keys]
    if len(kept) != len(records):
        storage.save(RESUME_FILE, kept)


def forget_untethered_resume():
    """Drop the records the old title-blind key left behind.

    They are `"None|s1e1"` and friends - one bucket shared by every
    unsaved title, so each one holds the position of whichever show
    wrote to it last and can only ever be wrong (see entry_identities).
    The new keys can never read or write them, so this is tidying rather
    than a fix, but leaving seven records that mean nothing in a file
    this small is how the next reader gets misled."""
    try:
        records = storage.load(RESUME_FILE, [])
        kept = [r for r in records
                if not str(r.get("id") or "").startswith("None|")]
        if len(kept) != len(records):
            storage.save(RESUME_FILE, kept)
    except Exception:
        logs.exception("Could not prune the untethered resume records")


def resume_point(entry):
    """The (season, episode) this entry was last left part-way through,
    or None when there is nothing to go back to.

    What the round continue button on a watching card opens - the same
    idea the reading cards already have, and the same distinction: the
    body of the card plays the *next* episode (see _starting_episode),
    the button goes back to the one that was actually interrupted.

    The two guards are the ones PlayerPage._prime_seat already
    applies, and for the same reasons: under RESUME_MIN_S there is
    nothing worth going back to, and past RESUME_MAX_FRACTION the
    episode is finished and "continue" would mean its credits. An
    episode failing them is simply not offered, which leaves the button
    doing what the card body does.

    Newest first, by the timestamp already stored on each record: a
    series can hold a stale half-watched episode from months ago behind
    the one paused ten minutes back."""
    identities = set(entry_identities(entry))
    if not identities:
        return None
    best, best_at = None, ""
    for record in storage.load(RESUME_FILE, []):
        if (record.get("entry_id") not in identities
                and f"imdb:{record.get('imdb_id')}" not in identities):
            continue
        position = float(record.get("position") or 0.0)
        duration = float(record.get("duration") or 0.0)
        # **The episode last opened counts from its first second.** The
        # owner, 18 October 2026: "when I go next ep then leave and then
        # hit continue, it takes me to the previous ep, it seems that it
        # needs ~30 sec then it will catch where I stopped in the new
        # ep". It was exactly RESUME_MIN_S: _save_position writes nothing
        # under 30s, so E06 had no record and E05's half-watched one was
        # the newest. `opened_at` (mark_opened, stamped when the file
        # loads) answers for an episode under 30s; it is cleared with
        # the position when the episode is finished or progress is
        # corrected, so a finished episode still steps to the next.
        #
        # **And the newest record decides, finished or not.** E05 left
        # half-way, then E06 watched to the end: E06's record is the
        # newest and offers nothing, and skipping it handed Continue
        # E05's old one - the previous episode again. A finished newest
        # record answers None, which plays the episode after progress.
        opened = str(record.get("opened_at") or "")
        resumable = (position >= RESUME_MIN_S
                     and not (duration and position > duration * RESUME_MAX_FRACTION))
        just_opened = bool(opened) and position < RESUME_MIN_S
        at = max(str(record.get("updated_at") or ""), opened)
        if best is None or at > best_at:
            best, best_at = (record if (resumable or just_opened) else {}), at
    if not best:
        return None
    return best.get("season"), best.get("episode")


def mark_opened(entry, season, episode):
    """Stamp this episode as the one last opened - see resume_point.
    The position, release and subtitle settings on the record are left
    as they are. Never raises."""
    try:
        keys = _resume_keys(entry, season, episode)
        if not keys:
            return
        _put_record(keys[0], {"entry_id": entry_identities(entry)[0],
                              "imdb_id": _imdb_of(entry),
                              "season": season, "episode": episode,
                              "opened_at": storage.now_iso()})
    except Exception:
        logs.exception("Could not mark the episode opened")


def clear_resume(entry, season, episode):
    """Drop the resume *point* once the episode is finished, so the next
    visit starts clean instead of offering the credits.

    **The release is kept.** The owner's ask, 26 August 2026: *"make
    when I play an ep that I already played before make it choose the
    same source as always"* - which the record already knew how to do
    (see _hoist_remembered_release) and then threw away the moment the
    episode finished, because the release was stored on the same record
    as the position and this deleted the record whole. So watching an
    episode to the end was the one thing that guaranteed the next play
    of it re-ran the whole race.

    Position and duration go to 0, which is what "start clean" means -
    `resume_point` and the Continue offer both read the position, and a
    record sitting at 0 offers nothing. What survives is which release
    it was, which is not a resume point and was never the reason this
    function existed.

    Every identity, not only the best one: an episode filed under a
    title before its IMDb id resolved would otherwise survive being
    watched to the end and offer its credits on the next visit."""
    keys = set(_resume_keys(entry, season, episode))
    if not keys:
        return
    records = storage.load(RESUME_FILE, [])
    changed = False
    kept = []
    for record in records:
        if (record.get("id") not in keys
                and not _same_work(record, entry, season, episode)):
            kept.append(record)
            continue
        # **The subtitle preferences are worth keeping too.** The owner,
        # 4 September 2026: "I want you to save the subtitles selected
        # and delay and font size and position of the same ep so that
        # when I enter the ep all loads auto as I set before" - which
        # save_sub_prefs has done since 28 August, onto this very
        # record. Finishing the episode then deleted it whole whenever
        # there was no release to keep - a debrid or direct play has
        # none - so the one thing that guaranteed the settings were lost
        # was watching the episode to the end.
        # **Kept even when it holds nothing else** (18 October 2026):
        # a finished episode's zeroed record is what tells resume_point
        # it was the last one watched. Dropped, an older half-watched
        # episode became the newest record and Continue went back to it.
        trimmed = dict(record)
        trimmed["position"] = 0.0
        trimmed["duration"] = 0.0
        trimmed["opened_at"] = ""       # finished: Continue steps on
        trimmed["updated_at"] = storage.now_iso()
        kept.append(trimmed)
        changed = True
    if changed:
        storage.save(RESUME_FILE, kept)


def clear_entry_resume(entry):
    """Forget every resume *position* this title holds, keeping releases.

    Called when a person deliberately sets watch progress - the details
    page's Mark as Watched/Unwatched, the player's own episode menu, a
    typed correction. A half-watched position recorded before that
    declaration now contradicts it: the owner marked episode 5 unwatched,
    pressed Continue, and was taken back into the episode he *last
    opened*, because resume_point reads only these records and orders
    them by timestamp - it has no idea progress was just corrected.
    After a correction, Continue must follow the declared progress, so
    every stored position for the title is zeroed (same trim as
    clear_resume: the remembered release survives, the position does
    not).

    Filtered on `entry_id`, which the subtitle-preference records in the
    same file deliberately do not carry - see save_subtitle_choice."""
    identities = set(entry_identities(entry))
    if not identities:
        return
    try:
        records = storage.load(RESUME_FILE, [])
    except Exception:
        return
    changed = False
    kept = []
    for record in records:
        if record.get("entry_id") not in identities:
            kept.append(record)
            continue
        if (not float(record.get("position") or 0.0)
                and not record.get("opened_at")):
            kept.append(record)     # already offers nothing - no churn
            continue
        # Same as clear_resume: this record may be the only place this
        # episode's subtitle delay, size, position and chosen track are
        # written, and a progress correction is not a reason to forget
        # how the person likes to read it.
        release = record.get("release")
        if not release and not record.get(SUB_PREF_FIELD):
            changed = True
            continue                # nothing worth keeping - drop whole
        trimmed = dict(record)
        trimmed["position"] = 0.0
        trimmed["duration"] = 0.0
        trimmed["opened_at"] = ""
        trimmed["updated_at"] = storage.now_iso()
        kept.append(trimmed)
        changed = True
    if changed:
        try:
            storage.save(RESUME_FILE, kept)
        except Exception:
            logs.exception("Could not clear the resume positions")


def _mark_watched(entry, season, episode):
    """Write this episode onto the tracker entry.

    tracker is imported here rather than at module scope on purpose: the
    tracker page is what will open this player, so a top-level import
    each way is a cycle. This direction is the lazy one because it runs
    once per episode, where the tracker's call runs on a click.

    Everything that decides whether the number may move now lives in
    `tracker.record_progress` - forward-only ordering, which file the
    entry belongs to, and the types that carry no episode at all. This
    used to gate on `last_watched_is_editable` as well, and that gate is
    exactly why nothing was ever recorded: it is False for a
    Stremio-backed entry, and with the Video Website choice gone every
    new video entry has no site at all, so the old rule refused
    essentially every anime. Stremio no longer overwrites a higher
    number either, so there is nothing left to protect against."""
    try:
        from windows import tracker
    except ImportError:                                 # pragma: no cover
        return False
    return tracker.record_progress(entry, season=season, episode=episode)


def _name_subtitles(found) -> list:
    """Stamp every result with its display name - see
    SUBTITLE_LANGUAGE_NAMES.

    Done once, here, rather than in the panel: the same string names the
    row, marks which row is selected, and labels the track after it
    loads, and deriving it three times is three chances to disagree.
    Sorted stably by (language, provider) first so the numbering reads
    in the order the rows are drawn."""
    rows = [dict(item) for item in found if isinstance(item, dict)]
    counts = {}
    for item in rows:
        code = str(item.get("lang") or "").strip().lower()
        language = SUBTITLE_LANGUAGE_NAMES.get(
            code, SUBTITLE_LANGUAGE_NAMES.get(code[:2], code.upper() or "Unknown"))
        provider = str(item.get("source") or "Unknown").strip()
        key = (language, provider)
        counts[key] = counts.get(key, 0) + 1
        item["language_name"] = language
        item["display_name"] = f"{language} {counts[key]} {provider}"
    return rows


# GetWindow's "the sibling above this one in z-order". NULL means the
# window is already at the top of its siblings - see _raise_native.
_GW_HWNDPREV = 3
# ShowWindow's two commands, for mpv's own window - see _set_video_shown.
_SW_HIDE = 0
_SW_SHOWNA = 8


def _mpv_hwnd(page):
    """mpv's own window handle, or 0.

    **It is a sibling, not a child of the video surface, and that is the
    whole of the owner's "the picture holds its last frame for ~3
    seconds during the reload".** VideoSurface's docstring says mpv
    renders into it, and mpv is given `wid` - but the core lives in its
    own process now (helpers/mpv_proxy), and probing the real window
    tree on 4 September 2026 while a reload ran puts `mpv` and the Qt
    surface next to each other at z99/z100 under the *top level*. So
    `surface.hide()` takes the Qt window away and leaves mpv's picture
    exactly where it was - measured, that is precisely what happened.

    Nor can it be covered: the loading backdrop sits at **z2**, above
    mpv's z99, full-window, with an opaque fill as the first line of its
    paintEvent - and the screenshots through the wait are plain video.
    A hardware-composited swapchain is presented by DWM above sibling
    child windows whatever SetWindowPos was told, which is why every
    attempt to raise something over it measured as doing nothing.

    Found by class name, which is mpv's own and stable, and cached on
    the page: a reload does not recreate the window (the same handle
    comes back), and a run that cannot find it simply does nothing.
    """
    cached = getattr(page, "_mpv_hwnd_cache", None)
    if cached and ctypes.windll.user32.IsWindow(cached):
        return cached
    try:
        top = page.window()
        parent = int(top.winId()) if top is not None else 0
    except (RuntimeError, AttributeError):
        return 0
    if not parent:
        return 0
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def visit(child, _param):
        name = ctypes.create_unicode_buffer(64)
        ctypes.windll.user32.GetClassNameW(child, name, 64)
        if name.value == "mpv":
            found.append(child)
            return False
        ctypes.windll.user32.EnumChildWindows(child, visit, 0)
        return True

    try:
        ctypes.windll.user32.EnumChildWindows(parent, visit, 0)
    except Exception:
        return 0
    handle = found[0] if found else 0
    page._mpv_hwnd_cache = handle
    return handle


def _set_video_shown(page, shown):
    """Show or hide mpv's picture without touching Qt's own windows.

    SW_SHOWNA rather than SW_SHOW on the way back: this must not take
    activation off whatever the user is on, and mpv's window has never
    been a focus target here.
    """
    handle = _mpv_hwnd(page)
    if not handle:
        return
    try:
        ctypes.windll.user32.ShowWindow(handle, _SW_SHOWNA if shown else _SW_HIDE)
    except Exception:
        pass


def _native_hwnd(widget) -> int:
    """`widget`'s HWND when it already has one of its own, else 0 - and
    never one made by asking.

    **This replaced `internalWinId()`, which PyQt6 does not have.** The
    call raised AttributeError inside _raise_native's own `try`, so the
    "only when something is above it" test below never ran in this build
    and every call was a real SetWindowPos - found 29 October 2026 when
    the smooth corners' pieces depended on that test (a test window: 10
    pointer ticks, 10 raises). `winId()` on a widget whose native window
    is already created only reads the handle; the two attributes are
    what make sure that is the case."""
    try:
        if (widget.testAttribute(Qt.WidgetAttribute.WA_WState_Created)
                and widget.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)):
            return int(widget.winId())
    except (RuntimeError, AttributeError):
        pass
    return 0


def _raise_native(widget) -> None:
    """`raise_()`, but only when something is actually above it.

    **A raise that changes nothing is not free here, it destroys
    clicks.** Qt's raise_ is an unconditional SetWindowPos, and every
    overlay in this player is a native child window over mpv's own (see
    the module docstring). A SetWindowPos landing a few tens of
    milliseconds either side of a press on that window makes Windows drop
    the press outright - Qt never delivers a mousePressEvent at all, so
    the row under the pointer simply does not react. That is the owner's
    "in the download list I need to click 2 times to choose one".

    Measured 22 August 2026 against the real widget, real mouse input
    walking onto the row the way a hand does, 8 picks per run:

        restacking flowing (the shipped code)        1/8
        the panel's own raise removed                8/8
        pointer parked instead of moving             8/8
        the click poll disabled                      0/8   (not the poll)

    Nearly every raise here is fired by a tick or a property update
    rather than by the order having actually changed - `_wake_controls`
    up to 5.5 times a second while the pointer moves, `_refresh_skip_button`
    on every offer change, `_show_backdrop` on every buffer stall - so
    almost all of that was cost with no effect. Asking first is one
    GetWindow call and turns the storm into nothing, while leaving every
    genuine restack exactly as it was.

    Falls through to a plain raise_ on anything unexpected: being wrong
    about the z-order costs a bar behind the video, and this must not be
    the thing that raises."""
    try:
        if os.name == "nt" and widget.isVisible():
            # Never a bare winId: winId *creates* the native
            # window if there is not one, and promoting a widget that was
            # meant to stay a plain child tears down and rebuilds windows
            # under a running video. Measured the hard way - it took the
            # process out at the first call. 0 means "not native", which
            # is not this function's business, so fall through.
            hwnd = _native_hwnd(widget)
            if hwnd:
                # Its own smooth corners sit just above it on purpose
                # (_SmoothCorners); they are not something covering it.
                # Counted as covering, they made every pointer tick raise
                # the panel and then its corners again - the flicker the
                # owner reported on 29 October 2026.
                corners = getattr(widget, "_atomic_corners", None)
                own = corners.piece_hwnds() if corners is not None else set()
                above = ctypes.windll.user32.GetWindow(hwnd, _GW_HWNDPREV)
                while above and int(above) in own:
                    above = ctypes.windll.user32.GetWindow(above, _GW_HWNDPREV)
                if not above:
                    return      # already top of its siblings
    except Exception:
        pass
    try:
        widget.raise_()
    except RuntimeError:
        pass                    # torn down under us
    corners = getattr(widget, "_atomic_corners", None)
    if corners is not None:
        corners.raise_pieces()


def _left_button_down() -> bool:
    """Is the left button down for the message being handled right now?

    `GetKeyState`, deliberately, and not `GetAsyncKeyState`: the async
    call's 0x0001 "pressed since you last asked" bit is *cleared by
    reading it*, and that latch is `_poll_mouse`'s only way of catching a
    click that began and ended between two 40ms ticks. Asking here would
    consume it. GetKeyState answers for the message this thread is
    processing, which inside a row's mousePressEvent is exactly the press
    `_guard_click` is trying to name."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.user32.GetKeyState(_VK_LBUTTON) & 0x8000)
    except Exception:
        return False


# **A diagnostic that leaves nothing over the video but mpv.** The
# owner's ask, 27 August 2026: prove whether Atomic's native layered
# overlays are what the remaining pan judder is made of, before anyone
# rewrites a renderer that has already been shown to be correct.
#
# `ATOMIC_MPV_ONLY=1` in the environment. Every other surface in the
# player is a *native child window* blended by DWM (see _set_window_alpha
# for why they have to be), so making them transparent proves nothing -
# a layered window at alpha 0 is still composited every frame. They are
# hidden outright here, which is what takes them out of composition.
#
# Temporary, and deliberately environment-driven rather than a setting:
# it must leave no UI behind when the question is answered.
# **A harder floor than MPV_ONLY.** The owner's ask, 27 August 2026,
# after MPV-only still stuttered with nothing composed over the video:
# take Atomic out of the picture entirely and see whether mpv alone is
# smooth. ATOMIC_BARE_PLAYER=1 implies everything MPV_ONLY does - no
# overlay is composed - and additionally stops every timer the player
# owns that mpv does not need: the 40ms mouse poll, the 180ms pointer
# poll, the control auto-hide, the position save, the seat watchdog, the
# startup gauge, the loading and buffer guards, the episode search
# debounce and the stats refresh. Nothing of mpv's own is touched.
#
# It also turns on the GUI-stall watchdog below, because the question it
# exists to answer is whether Atomic's thread is blocking at the moment
# the picture hitches.
BARE_PLAYER = bool(os.environ.get("ATOMIC_BARE_PLAYER"))
MPV_ONLY = BARE_PLAYER or bool(os.environ.get("ATOMIC_MPV_ONLY"))

# **And which layers may come back, one at a time.** The owner's ask, 27
# August 2026: with nothing over the video as the floor, add the top bar,
# then the controls, then the backdrop, then the rest, testing each -
# "find the exact layer or combination that introduces the stutter. DO
# NOT guess."
#
#   ATOMIC_MPV_ONLY=1                                nothing but mpv
#   ATOMIC_MPV_ONLY=1 ATOMIC_LAYERS=topbar           + the top bar
#   ATOMIC_MPV_ONLY=1 ATOMIC_LAYERS=topbar,controls
#   ATOMIC_MPV_ONLY=1 ATOMIC_LAYERS=topbar,controls,backdrop
#   ATOMIC_MPV_ONLY=1 ATOMIC_LAYERS=all              everything
#
# Grouped by the surface a viewer would name rather than by widget: the
# seek bar is part of the controls, the logo is part of the backdrop.
MPV_ONLY_LAYERS = {
    "topbar": ("top_bar",),
    "controls": ("controls", "seek_bar"),
    "backdrop": ("backdrop", "logo"),
    "status": ("status",),
    "skip": ("skip_btn",),
    "panels": ("_panel", "_episode_bar"),
}
_ASKED = {n.strip().lower()
          for n in os.environ.get("ATOMIC_LAYERS", "").split(",") if n.strip()}
MPV_ONLY_ALLOWED = (set() if BARE_PLAYER
                    else set(MPV_ONLY_LAYERS) if "all" in _ASKED
                    else _ASKED & set(MPV_ONLY_LAYERS))

# The timers the player owns that playback does not need. Named rather
# than discovered, so stopping them is a decision that can be read.
BARE_PLAYER_TIMERS = ("_idle_timer", "_pointer_timer", "_mouse_timer",
                      "_save_timer", "_seat_timer", "_startup_ticker",
                      "_loading_delay", "_buffer_delay",
                      "_episode_search_timer")


def _make_native(widget):
    """Turn `widget` into a real native window so Windows composites it
    above the video's own native window.

    WA_DontCreateNativeAncestors matters as much as WA_NativeWindow:
    without it Qt promotes the page and everything above it too, and the
    page's radial-gradient backdrop stops being painted where the
    overlay sits."""
    widget.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
    widget.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
    return widget


def _set_window_alpha(widget, alpha, follow_corners=True) -> bool:
    """Let DWM blend this native child window over whatever is under it.

    This is the one route to translucency that works here (see the module
    docstring). Qt's own translucency does not: the overlay is a native
    child window, mpv's video is a separately composited swapchain, and
    Qt never has both in one surface to blend. `WS_EX_LAYERED` moves the
    blend to DWM, which composites the children in z-order and so has the
    video already in the frame when it reaches the bar.

    Returns whether it took. Every caller treats False as "stay opaque"
    rather than as an error: a bar that cannot be seen through is a
    cosmetic loss, and a player that refuses to open over it is not."""
    if os.name != "nt":
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
        if not style & _WS_EX_LAYERED:
            user32.SetWindowLongW(hwnd, _GWL_EXSTYLE, style | _WS_EX_LAYERED)
        # The BOOL from this call, not the one above: SetWindowLongW
        # returns the *previous* style, and 0 is a legitimate previous
        # value, so it cannot be tested for success without clearing
        # GetLastError first.
        took = bool(user32.SetLayeredWindowAttributes(
            hwnd, 0, int(max(0, min(255, alpha))), _LWA_ALPHA))
        # Its smooth corners blend at the same alpha (_SmoothCorners) -
        # except for _reveal_veiled's momentary 0, which must not re-cut
        # the window for a translucency it will never be shown at.
        corners = getattr(widget, "_atomic_corners", None)
        if took and follow_corners and corners is not None:
            corners.set_alpha(alpha)
        return took
    except Exception:
        logs.exception("Could not make the player bar translucent")
        return False


def _reveal_veiled(widget, alpha):
    """Show a veiled window (a panel, the episode list, the message box)
    already painted and with its smooth corners on, all in one go.

    **The owner, 5 November 2026, after the corners were made to match:
    "the first moment when I open the window shows the old issue, then
    it shows perfectly good".** Sampled at the screen's rate on the
    frozen build, opening Statistics over the loading frame: one frame
    of a **white** box (the native window shown before Qt had painted
    it), then 12ms of the painted body with its four corners still the
    bare squares _round_overlay cut out - the backdrop showing through
    them, which is the old issue exactly - and only then the corner
    pieces, which _SmoothCorners draws one event-loop turn after a Show.

    So a window that was not already up is shown at DWM alpha 0, painted
    there (repaint is synchronous), cut and given its corners for the
    alpha it is about to have, and only then lifted to it. That ended the
    white frame; the bare squares it could not end by ordering alone -
    the pieces always land a composition or more after the window - and
    _smooth_cut is what does that, for a solid window. A window already
    on screen (a panel being refilled) just takes the alpha, as before -
    dropping it to 0 would blink it."""
    try:
        fresh = not widget.isVisible()
    except RuntimeError:
        return
    corners = getattr(widget, "_atomic_corners", None)
    if fresh:
        _set_window_alpha(widget, 0, follow_corners=False)
        if corners is not None:
            # Cut for the final alpha *before* the paint: Qt paints only
            # inside the window's region, so a disc added after it stays
            # unpainted for a frame - which the sampler caught as the
            # same bare corner (81,38,38 at 8px in, for 5ms).
            corners.alpha = int(max(0, min(255, alpha)))
            corners.cut()
    widget.show()
    _raise_native(widget)
    if fresh:
        try:
            widget.repaint()
        except RuntimeError:
            return
        if corners is not None:
            # Drawn while the window is still at 0, so set_alpha below
            # has nothing left to do.
            corners.refresh()
    _set_window_alpha(widget, alpha)


def _hard_edge_font(point_size, bold=False) -> QFont:
    """The top bar's label font. Plain antialiased text now: the
    NoAntialias strategy this carried existed only for the colour-keyed
    era (blended glyph edges stopped matching the key and rode every
    letter as a dark halo), and with the bars alpha-veiled instead
    there is nothing for smoothing to break. The name and the split -
    size in QSS, rendering traits here - stay, because the QSS font
    rules still win the resolve and the eliding metrics still have to
    match what is painted.

    (Historical note, kept because it was photographed twice: with a
    key, antialiased edges blended toward the key colour, stopped
    matching it exactly, and DWM kept them - a near-black halo on every
    letter over a bright frame.)"""
    font = QFont()
    font.setPointSizeF(point_size)
    if bold:
        font.setWeight(QFont.Weight.Bold)
    return font


def _icon_button_style(font_pt, family=None, unit="pt"):
    """The bar button's look: no ground until hovered, no border.

    padding:0 - the app-wide QPushButton rule is `padding: 8px 16px`,
    which on a fixed 44px button leaves 12px of content width for a
    glyph whose ink is ~28px across, so it renders sliced. That is
    what "the exit icon looks scratched" was: not a missing glyph
    (U+F3B1 measures 233 ink px, bbox 28x26, in a real window) but
    a clipped one. `family` is for a button carrying text rather than
    a glyph (the speed button's "1x"), which the icon face has no
    letters for."""
    face = f'"{family}"' if family else theme.FONT_STACK_ICONS
    return (f"QPushButton {{ background: transparent; border: none; padding: 0px;"
            f" color: {theme.TEXT}; font-family: {face};"
            f" font-size: {font_pt}{unit}; border-radius: {theme.RADIUS_SM}px; }}"
            f"QPushButton:hover {{ background: {_GLASS_HOVER}; }}"
            f"QPushButton:pressed {{ background: {_GLASS_PRESSED}; }}"
            f"QPushButton:disabled {{ color: {theme.TEXT_DIM}; }}")


# **A hover is white let through, never a grey box** - the owner, 29
# October 2026: "the buttons and hover inside the video player seems old,
# make them match the rest of the app design!". The bars are composed per
# pixel over the picture (player_top_bar_live_patch._compose renders the
# children over transparency), so the old SURFACE_HOVER fill landed as an
# opaque #1f1f1f square on the video - the Harbor look the redesign of 1
# October 2026 retired everywhere else. A translucent white is glass over
# the frame, the same "white let through" the web pages' hovers are.
_GLASS_HOVER = theme.rgba(theme.TEXT_OVER_MEDIA, 38)
_GLASS_PRESSED = theme.rgba(theme.TEXT_OVER_MEDIA, 64)


def _tab_style(chosen, padding="5px 14px"):
    """The launcher's tab button, number for number with app.css
    .rlaunch-tab: an 8px-cornered outline in the border grey, white with
    black ink when chosen, the outline brightening under the pointer.
    The speed presets wear it too."""
    return (f"QPushButton {{ background: {theme.ACCENT if chosen else 'transparent'};"
            f" color: {theme.ON_ACCENT if chosen else theme.TEXT};"
            f" border: 1px solid {theme.ACCENT if chosen else theme.BORDER};"
            f" padding: {padding}; font-size: 12px; font-weight: 700;"
            f" border-radius: {theme.RADIUS_SM}px; }}"
            f"QPushButton:hover {{ border: 1px solid"
            f" {theme.ACCENT if chosen else theme.rgba(theme.TEXT, 107)}; }}")


def _chip_style(font_pt=10.5, padding="5px 14px", rest=None):
    """The redesign's chip (details._chip_button): a hairline outline on
    a rounded square - never a pill (theme.RADIUS_CTL's note) - that turns
    white with black ink under the pointer. `rest` is the ground at rest;
    over the video it is a dark glass so the words hold over a bright
    frame."""
    ground = rest or "transparent"
    return (f"QPushButton {{ background: {ground}; color: {theme.TEXT_OVER_MEDIA};"
            f" border: 1px solid {theme.rgba(theme.TEXT, 70)};"
            f" padding: {padding}; font-size: {font_pt}pt; font-weight: 600;"
            f" border-radius: {theme.RADIUS_SM}px; }}"
            f"QPushButton:hover {{ background: {theme.ACCENT_HOVER};"
            f" color: {theme.ON_ACCENT}; border: 1px solid {theme.ACCENT_HOVER}; }}"
            f"QPushButton:pressed {{ background: {theme.rgba(theme.ACCENT_HOVER, 200)};"
            f" color: {theme.ON_ACCENT}; }}"
            f"QPushButton:disabled {{ color: {theme.TEXT_DIM};"
            f" background: transparent; border: 1px solid {theme.BORDER}; }}")


def _icon_button(glyph, tooltip, size=44, font_pt=16, family=None, unit="pt"):
    button = QPushButton(glyph)
    button.setObjectName("Flat")
    button.setToolTip(tooltip)
    button.setFixedSize(size, size)
    # Every clickable shows the hand - the owner's ask, 24 August 2026,
    # and this factory is where most of the player's buttons come from.
    use_hover_cursor(button)
    button.setStyleSheet(_icon_button_style(font_pt, family, unit))
    return button


def _drawn_button(paint, tooltip, size=40, icon_px=24):
    """A bar button whose picture `paint` draws (helpers/drawn_icons) on
    the same ground as _icon_button's. A QIcon on the button came out
    soft and clipped at the edges on the owner's 125% panel ("the Audio
    is blurred ... it seems truncated", 7 September 2026); painting in
    the button's own paintEvent is crisp at any ratio."""
    button = drawn_icons.IconButton(paint, icon_px)
    button.setObjectName("Flat")
    button.setToolTip(tooltip)
    button.setFixedSize(size, size)
    button.setStyleSheet(_icon_button_style(14))
    use_hover_cursor(button)
    return button


def _text_button(text, tooltip=""):
    button = QPushButton(text)
    button.setToolTip(tooltip)
    button.setStyleSheet(_chip_style(11, "7px 13px"))
    use_hover_cursor(button)
    return button


def _pill_button(text, tooltip=""):
    """A small rounded chip in the top bar - the resolution and audio
    pills. Clickable (each opens the panel it names), so a button rather
    than a label, but styled to read as a status pill, not a control."""
    button = QPushButton(text)
    button.setToolTip(tooltip)
    # A rounded square now, not the stadium it was (RADIUS_LG on a 26px
    # chip) - the owner's no-pills rule of 19 October 2026 had missed it.
    button.setStyleSheet(_chip_style(10, "3px 12px",
                                     rest=theme.rgba(theme.BG, 150)))
    use_hover_cursor(button)
    return button


def _round_overlay(widget, radius=BAR_RADIUS, square=(), smooth=True):
    """Cut `widget`'s window to a rounded rectangle.

    Every bar on this page is a *native* child window (see the module
    docstring), and a native window is a hard rectangle no matter what
    its stylesheet draws: a border-radius alone leaves the corner pixels
    outside the rounded fill unpainted rather than transparent, so the
    bar still ends in a square corner over the video. Masking the window
    is what actually removes them.

    `square` names corners to leave alone - "tl", "tr", "bl", "br". The
    two full-width bars keep the pair that sits against the window's own
    edge: rounding a corner there would notch the window frame rather
    than the bar.

    Built out of two rectangles and four ellipses because QRegion has no
    rounded-rect constructor: an ellipse region is what gives the corner
    its curve, where a QPainterPath would have to be flattened to a
    polygon first.

    **`smooth` (the default) cuts the rounded corners out square and
    lays an anti-aliased corner over each** (_SmoothCorners) - the
    owner, 29 October 2026, with a close-up of a panel's corner: "they
    do not have smooth curve". A window region is all-or-nothing per
    pixel, so the ellipse above can only ever be a staircase; and
    Windows 11's own rounded corners are for top-level windows, not
    children. Per-pixel alpha is the one smooth edge a native child
    can have, which is what the bars already use.
    """
    w, h = widget.width(), widget.height()
    if w <= 0 or h <= 0:
        return
    radius = max(0, min(radius, w // 2, h // 2))
    if radius == 0:
        return
    rect_kind = QRegion.RegionType.Rectangle
    if smooth and os.name == "nt":
        corners = _SmoothCorners.attach(widget, radius, square)
        # Every layout pass lands here, and a SetWindowRgn that changes
        # nothing still repaints the window.
        corners.cut()
        corners.refresh()
        return
    ellipse = QRegion.RegionType.Ellipse
    region = QRegion(0, radius, w, h - 2 * radius, rect_kind)
    region = region.united(QRegion(radius, 0, w - 2 * radius, h, rect_kind))
    span = 2 * radius
    # (disc box, square box) per corner: the disc is a full 2r circle
    # anchored in the corner, of which the mask only ever shows a
    # quarter; the square box is the r x r patch that fills that quarter
    # back in for a corner that is meant to stay sharp.
    corners = {
        "tl": ((0, 0), (0, 0)),
        "tr": ((w - span, 0), (w - radius, 0)),
        "bl": ((0, h - span), (0, h - radius)),
        "br": ((w - span, h - span), (w - radius, h - radius)),
    }
    for name, (disc, box) in corners.items():
        if name in square:
            region = region.united(QRegion(box[0], box[1], radius, radius, rect_kind))
        else:
            region = region.united(QRegion(disc[0], disc[1], span, span, ellipse))
    widget.setMask(region)


def _corner_boxes(body, radius, dpr):
    """Each corner's square in the overlay's own real pixels, by name:
    (left, top, side). The hole (_smooth_cut) and the piece that fills it
    (_SmoothCorners.refresh) both come from here, so they cannot differ."""
    wide, tall = body[2], body[3]
    side = max(1, min(int(radius * dpr + 0.5), wide // 2, tall // 2))
    return {"tl": (0, 0, side), "tr": (wide - side, 0, side),
            "bl": (0, tall - side, side), "br": (wide - side, tall - side, side)}


def _smooth_cut(hwnd, body, radius, square, solid, dpr):
    """Give a window its region under a set of smooth corners
    (_SmoothCorners), in real pixels.

    **SetWindowRgn, not setMask** (30 December 2026, his picture of Motion
    Smoothing cut at three corners). Qt scales a mask's rectangles one by one,
    position and size rounded apart. Atomic draws the 2K panel at 1.3333
    (screen_scale), a scale the fix of the day before was not tried at: 12 of
    48 panels had a gap or an overlap there, and 1 at 1.25.

    Translucent, each rounded corner's r x r square is cut out whole and
    the corner piece is all there is of it - a piece over the window's
    own body would veil the corner twice.

    **Solid, a disc one pixel inside the curve is left in.** The owner,
    5 November 2026: *"the first moment when I open the window shows the
    old issue, then it shows perfectly good"*. The pieces reach the
    screen at least one composition after the window does - sampled at
    the screen's rate, three openings each: 4ms of bare corners pushing
    them just before the window's alpha, 8ms with a DwmFlush between,
    20-25ms staging them at a ULW constant alpha of 0, 25-30ms staging
    them hidden - and a bare square shows the backdrop through it, which
    is the old issue exactly. With the disc in, that first frame has a
    hard-edged corner of the right colour instead, and the piece then
    only adds the anti-aliased rim: at alpha 255 a piece over the body is
    the body, so nothing changes where they overlap."""
    gdi32 = ctypes.WinDLL("gdi32")
    handle = ctypes.c_void_p
    for make in (gdi32.CreateRectRgn, gdi32.CreateEllipticRgn):
        make.restype = handle
    gdi32.CombineRgn.argtypes = [handle, handle, handle, ctypes.c_int]
    gdi32.DeleteObject.argtypes = [handle]
    both, either, without = 1, 2, 4         # RGN_AND, RGN_OR, RGN_DIFF
    region = gdi32.CreateRectRgn(0, 0, body[2], body[3])
    for name, (x, y, side) in _corner_boxes(body, radius, dpr).items():
        if name in square:
            continue
        box = gdi32.CreateRectRgn(x, y, x + side, y + side)
        gdi32.CombineRgn(region, region, box, without)
        inner = side - max(1, int(dpr + 0.5))
        if solid and inner > 0:
            cx = side if name in ("tl", "bl") else body[2] - side
            cy = side if name in ("tl", "tr") else body[3] - side
            disc = gdi32.CreateEllipticRgn(cx - inner, cy - inner,
                                           cx + inner + 1, cy + inner + 1)
            gdi32.CombineRgn(disc, disc, box, both)
            gdi32.CombineRgn(region, region, disc, either)
            gdi32.DeleteObject(disc)
        gdi32.DeleteObject(box)
    user32 = ctypes.WinDLL("user32")
    user32.SetWindowRgn.argtypes = [handle, handle, wintypes.BOOL]
    # Windows owns the region from here, unless the call failed.
    if not user32.SetWindowRgn(hwnd, region, True):
        gdi32.DeleteObject(region)
        return False
    return True


def _native_box(widget):
    """Where a native child stands in its parent's client area, in real
    pixels: (x, y, width, height), or None."""
    try:
        user32 = ctypes.windll.user32
        user32.GetParent.restype = ctypes.c_void_p
        hwnd = ctypes.c_void_p(int(widget.winId()))
        box = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(box)):
            return None
        # Two points at once: MapWindowPoints takes a RECT as a pair.
        user32.MapWindowPoints(None, ctypes.c_void_p(user32.GetParent(hwnd)),
                               ctypes.byref(box), 2)
        return (box.left, box.top, box.right - box.left, box.bottom - box.top)
    except Exception:
        return None


class _CornerPiece(QWidget):
    """One smooth corner: a native, per-pixel-alpha window the size of
    the square _round_overlay cut out, click-through, so a press in it
    reaches what is under it exactly as the cut-out did.

    Layered windows outlive a hidden parent - DWM keeps presenting them
    (player_top_bar_live_patch.drop_composition has the frames) - so the
    layered bit is cleared on every hide and set again by the next push."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        _make_native(self)

    def hideEvent(self, event):
        _drop_layered(self)
        super().hideEvent(event)


def _drop_layered(widget):
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = int(widget.winId())
        style = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
        if style & _WS_EX_LAYERED:
            user32.SetWindowLongW(hwnd, _GWL_EXSTYLE, style & ~_WS_EX_LAYERED)
    except Exception:
        pass


def _hide_overlay(widget):
    """Hide an overlay and its smooth corners in one step.

    His report, 15 December 2026: "all windows inside the player lose their
    drawn corners when closing them by clicking on their icon again". The
    corners are windows of their own, and the box under them outlived them.
    Sampled every 4ms on the frozen app over a playing episode: the box
    without its corners for 12, 66, 12 and 149ms, four closes of four; hidden
    here one after the other instead, a corner was left alone for a sample in
    2 of 8. DeferWindowPos takes them all off together; Qt's own hide() then
    only catches up with what Windows has done."""
    corners = getattr(widget, "_atomic_corners", None)
    if os.name == "nt" and corners is not None and widget.isVisible():
        try:
            user32 = ctypes.windll.user32
            user32.BeginDeferWindowPos.restype = ctypes.c_void_p
            user32.DeferWindowPos.restype = ctypes.c_void_p
            user32.EndDeferWindowPos.argtypes = [ctypes.c_void_p]
            # NOSIZE | NOMOVE | NOZORDER | NOACTIVATE | HIDEWINDOW
            flags = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0080
            every = [int(widget.winId()), *corners.piece_hwnds()]
            batch = user32.BeginDeferWindowPos(len(every))
            for hwnd in every:
                if not batch:
                    break
                batch = user32.DeferWindowPos(
                    ctypes.c_void_p(batch), ctypes.c_void_p(hwnd), None,
                    0, 0, 0, 0, flags)
            if batch:
                user32.EndDeferWindowPos(batch)
        except Exception:
            logs.exception("An overlay and its corners could not be hidden together")
    widget.hide()


class _SmoothCorners(QObject):
    """The anti-aliased corners of one masked overlay (_round_overlay).

    Each piece is rendered from the owner itself - its own ground and
    border at that corner, so a panel's gradient, the episode list's fill
    and the message box's flat ground all come out right without knowing
    which is which - and multiplied by a rounded rectangle drawn with
    antialiasing, which is the curve. The owner's DWM alpha
    (_set_window_alpha: 180 playing, 255 paused) rides on the pieces'
    own alpha so the corner and the panel blend the same.

    Rendered on placement, show and alpha change only: the corners of
    every window here hold nothing but ground and border (the panels'
    content sits 14-16px in, inside the 16px radius), so a hover or a
    scroll never needs them again.

    **Not from the corner itself.** Qt clips a widget's own rendering to
    its window mask, and the mask is exactly what cut these squares out -
    measured, a render of the panel's top-left square came back with an
    alpha sum of 0 of 112,455, which is why the first build drew square
    notches. The ground is read from the one-pixel column just beside
    the square instead (inside the mask, same rows, so the same gradient
    and the same top and bottom border), stretched across the corner,
    cut to the rounded outline by an antialiased mask image, and the
    side border stroked along the curve in the colour the column's top
    pixel carries."""

    @classmethod
    def attach(cls, owner, radius, square):
        found = getattr(owner, "_atomic_corners", None)
        if found is None:
            found = cls(owner)
            owner._atomic_corners = found
        found.radius = radius
        found.square = set(square)
        return found

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.radius = BAR_RADIUS
        self.square = set()
        self.alpha = 255
        self.pieces = {}
        self.released = False       # release(): the owner is being retired
        self._drawn = None          # what the pieces were last pushed for
        self._cut = None            # what the window was last cut for
        owner.installEventFilter(self)
        owner.destroyed.connect(self._drop)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Show:
            QTimer.singleShot(0, self.refresh)
        elif kind == QEvent.Type.Hide:
            self._uncover()
            for piece in self.pieces.values():
                try:
                    piece.hide()
                except RuntimeError:
                    pass
        return False

    def _uncover(self):
        """Take the hidden owner's pixels off the screen, now.

        Windows keeps a hidden child's pixels up until what is under them
        paints again. Measured (a real panel over a still surface, the UI
        thread held): on screen 98ms after hide(), gone at the first sample
        with this. See _hide_overlay for what it looked like."""
        try:
            parent = self.owner.parentWidget()
            if parent is not None and parent.isVisible():
                parent.repaint(self.owner.geometry())
        except RuntimeError:
            pass

    def release(self):
        """Take the pieces down now, for an owner being retired.

        **`destroyed` alone was not enough, and the owner photographed
        what that costs**, 15 November 2026: four dark corners left on
        the video after picking a source in Resolution & Source - *"why
        are the corners stuck?????"*. The pieces are siblings of the
        panel, not children (the panel's window region would clip them),
        so nothing Qt does to the panel takes them with it: the only
        thing that ever did was `destroyed -> _drop`. PyQt holds that
        bound method by weak reference, and once _close_panel drops the
        page's reference the panel's wrapper, its `_atomic_corners` and
        this object form a cycle nothing else points at. If Python's
        collector runs before Qt processes the deleteLater - and a source
        switch does a great deal of work in exactly that gap - the slot
        is gone when `destroyed` fires. Harnessed (h_corners.py, a real
        panel revealed as the player does it): deleteLater alone, `_drop`
        ran and 0 of 4 pieces were left; the same with one gc.collect()
        between, `_drop` never ran and **4 of 4 stayed on screen**.

        So whoever retires an owner calls this while everything is still
        alive (_close_panel), and refresh() never brings the pieces back
        afterwards. The `destroyed` connection stays as the fallback for
        an owner nobody retires by hand."""
        self.released = True
        self._drop()

    def _drop(self, *_args):
        for piece in self.pieces.values():
            try:
                _drop_layered(piece)
                piece.hide()
                piece.deleteLater()
            except RuntimeError:
                pass
        self.pieces = {}

    def set_alpha(self, alpha):
        alpha = int(max(0, min(255, alpha)))
        if alpha != self.alpha:
            self.alpha = alpha      # part of refresh's key, so it redraws
            self.cut()              # solid and translucent cut differently
            self.refresh()

    def cut(self):
        """Give the owner its window region for the current alpha
        (_smooth_cut) - only when it differs, since a SetWindowRgn that
        changes nothing still repaints the window."""
        try:
            owner = self.owner
            w, h = owner.width(), owner.height()
        except RuntimeError:
            return
        if w <= 0 or h <= 0:
            return
        radius = max(0, min(self.radius, w // 2, h // 2))
        if radius == 0:
            return
        try:
            hwnd = int(owner.winId())
            dpr = float(owner.devicePixelRatioF() or 1.0)
            body = _native_box(owner)
            if body is None:
                return
            solid = self.alpha >= 255
            key = (hwnd, body[2:], radius, tuple(sorted(self.square)), solid, dpr)
            if key != self._cut and _smooth_cut(hwnd, body, radius, self.square,
                                                solid, dpr):
                self._cut = key
        except RuntimeError:
            pass
        except Exception:
            logs.exception("An overlay's corners could not be cut")

    def piece_hwnds(self):
        found = set()
        for piece in self.pieces.values():
            try:
                hwnd = _native_hwnd(piece)
            except RuntimeError:
                continue
            if hwnd:
                found.add(hwnd)
        return found

    def raise_pieces(self):
        for piece in self.pieces.values():
            try:
                if piece.isVisible():
                    _raise_native(piece)
            except RuntimeError:
                pass

    def refresh(self):
        if self.released:
            return          # retired: nothing may put a piece back up
        try:
            owner = self.owner
            parent = owner.parentWidget()
            w, h = owner.width(), owner.height()
            visible = owner.isVisible()
        except RuntimeError:
            return
        if parent is None or w <= 0 or h <= 0:
            return
        radius = max(0, min(self.radius, w // 2, h // 2))
        wanted = [name for name in ("tl", "tr", "bl", "br")
                  if name not in self.square]
        for name in list(self.pieces):
            if name not in wanted or radius == 0:
                self.pieces.pop(name).deleteLater()
        if radius == 0:
            return
        if not visible:
            for piece in self.pieces.values():
                piece.hide()
            self._drawn = None
            return
        # **Cut again now that it is on screen.** The owner, 1 January 2027:
        # the episode list stopped short of its own bottom corner. A hidden
        # native child can keep its old size in Windows until it is shown,
        # and both earlier cuts (_round_overlay, _reveal_veiled) run while it
        # is hidden - so the list was cut for the old height and its corners
        # then placed on the new one. Measured at 100, 125 and 133%: region
        # 40px on a 901px window at the first open, 0 wrong with this. Costs
        # nothing when the size has not moved (cut's own key).
        self.cut()
        dpr = float(owner.devicePixelRatioF() or 1.0)
        geometry = owner.geometry()
        key = (geometry.getRect(), radius, tuple(sorted(self.square)),
               self.alpha, dpr)
        if key == self._drawn and all(name in self.pieces
                                      and self.pieces[name].isVisible()
                                      for name in wanted):
            return          # nothing moved: no render, no push, no raise
        # Each piece stands on the real pixels its hole was cut from: a pixel
        # short is a light line over the video, a pixel over is a dark one.
        body = _native_box(owner)
        if body is None:
            return
        boxes = _corner_boxes(body, radius, dpr)
        # The panel as drawn, in its own units: a whole number of real pixels.
        real_w, real_h = body[2] / dpr, body[3] / dpr
        columns = {}
        for name in wanted:
            left, top, side = boxes[name]
            # The ground beside the square, inside the mask (see above).
            col_x = radius if name in ("tl", "bl") else w - radius - 1
            if col_x not in columns:
                column = QImage(max(1, int(round(dpr))),
                                max(1, body[3]),
                                QImage.Format.Format_ARGB32_Premultiplied)
                column.fill(0)
                column.setDevicePixelRatio(dpr)
                painter = QPainter(column)
                # **The owner alone, not its children.** The owner, 5
                # November 2026, circling it: "just remove this line in
                # the right arrow in the ep list inside the player". At
                # his 125% the episode list's season arrow has its top
                # border on the last row of the 20px corner square, and
                # its right part crosses this column - rendered with
                # DrawChildren, that one border pixel was stretched
                # across the corner into a 1px line from the button to
                # the panel's edge (reproduced at QT_SCALE_FACTOR 1.25,
                # row 82 of the window, x 479-498; at 100% the button
                # sits one row lower and it never showed). Every owner
                # here paints its own ground and border, so the column
                # loses nothing by leaving the children out.
                owner.render(painter, QPoint(0, 0), QRegion(col_x, 0, 1, h),
                             QWidget.RenderFlag.DrawWindowBackground)
                painter.end()
                columns[col_x] = column
            column = columns[col_x]
            edge = QColor.fromRgba(column.pixel(0, 0))
            image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(0)
            image.setDevicePixelRatio(dpr)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            painter.translate(-left / dpr, -top / dpr)
            # The column stretched across: every row its own ground.
            painter.drawImage(QRectF(0, 0, real_w, column.height() / dpr), column)
            # The outline's side border, along the curve.
            painter.setBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(edge)
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.drawRoundedRect(QRectF(0.5, 0.5, real_w - 1, real_h - 1),
                                    radius - 0.5, radius - 0.5)
            painter.end()
            # The curve, antialiased, at the owner's DWM alpha: a mask
            # image over the whole piece, so the pixels outside the
            # outline go to nothing too.
            mask = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
            mask.fill(0)
            mask.setDevicePixelRatio(dpr)
            painter = QPainter(mask)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, self.alpha))
            painter.translate(-left / dpr, -top / dpr)
            painter.drawRoundedRect(QRectF(0, 0, real_w, real_h), radius, radius)
            painter.end()
            painter = QPainter(image)
            painter.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.drawImage(0, 0, mask)
            painter.end()
            piece = self.pieces.get(name)
            if piece is None:
                piece = _CornerPiece(parent)
                self.pieces[name] = piece
            piece.setGeometry(geometry.x() + int(left / dpr),
                              geometry.y() + int(top / dpr), radius, radius)
            try:
                hwnd = int(piece.winId())
                user32 = ctypes.windll.user32
                style = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
                user32.SetWindowLongW(hwnd, _GWL_EXSTYLE,
                                      style | _WS_EX_LAYERED | _WS_EX_TRANSPARENT)
                from helpers import player_top_bar_live_patch as live_bar
                # Shown before it is placed: a show puts the piece back on
                # Qt's own rounding (at 1.3333, a pixel off in 12 of 48).
                # Nothing is seen of it until the push below.
                if not piece.isVisible():
                    piece.show()
                # NOZORDER | NOACTIVATE
                user32.SetWindowPos(ctypes.c_void_p(hwnd), None, body[0] + left,
                                    body[1] + top, side, side, 0x0004 | 0x0010)
                live_bar._push_layered(piece, image, side, side)
            except Exception:
                logs.exception("A smooth corner could not be drawn")
                continue
            _raise_native(piece)
        self._drawn = key


class _ChevronButton(QPushButton):
    """A stepper button whose ‹ or › is drawn, not typed.

    The owner, 2 October 2026, of the Font row: *"the arrows are lowered
    more a bit needs to be moved a bit higher to be in the center of the
    button"*. A text ‹ is centred by the font's line box, and the
    guillemet's ink sits below that box's middle, so no amount of
    padding centres it at every ratio. A path is centred on the button
    itself. The stylesheet still draws the disc, its hover and press."""

    def __init__(self, direction, parent=None):
        super().__init__("", parent)
        self._direction = direction

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(theme.TEXT), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx, cy = self.width() / 2, self.height() / 2
        half_w, half_h = 3.2, 6.0
        # The point sits a little past the centre and the arms a little
        # before it, so the chevron's mass - not its bounding box's
        # corner - is what lands on the middle.
        lean = -1 if self._direction == "left" else 1
        tip = QPointF(cx + lean * half_w, cy)
        painter.drawPolyline(QPolygonF([QPointF(cx - lean * half_w, cy - half_h),
                                        tip,
                                        QPointF(cx - lean * half_w, cy + half_h)]))
        painter.end()


_SUB_FONTS_INSTALLED = None


def _installed_sub_fonts():
    """SUB_FONT_CHOICES that this machine has and that draw Arabic, in
    the table's order. Read once a process: QFontDatabase is the system's
    list, which does not change under a running player."""
    global _SUB_FONTS_INSTALLED
    if _SUB_FONTS_INSTALLED is None:
        try:
            from PyQt6.QtGui import QFontDatabase
            have = {family.casefold() for family in
                    QFontDatabase.families(QFontDatabase.WritingSystem.Arabic)}
            _SUB_FONTS_INSTALLED = [name for name in SUB_FONT_CHOICES
                                    if name.casefold() in have]
        except Exception:
            _SUB_FONTS_INSTALLED = []
    return list(_SUB_FONTS_INSTALLED)


class SkipOfferButton(QPushButton):
    """The Skip Intro / Skip Recap / Next Episode offer, painted.

    The owner, 2 October 2026: *"change the design of next ep and skip
    intro or skip recap buttons, it seems old and bad"*. It was the
    pre-redesign accent gradient from regression_fixes_145 and a text
    "→" for an arrow, on a page the 1 October redesign had made Netflix
    monochrome everywhere else (ui.md, "The redesign").

    So it is Netflix's pair, kept solid (his 24 August ask, "make them
    solid, not transparent at all"): a skip is a dark box with a white
    outline and a fast-forward mark that fills white under the pointer,
    and Next Episode is the details page's white Play - white, black ink,
    SKIP_BUTTON_RADIUS - with a skip-to-next mark. The marks are drawn
    paths, not glyphs or a QIcon: a QIcon on a bar button came out soft
    on his 125% panel (ui.md, "Nine more"), a path is sharp at any ratio.

    Painted rather than styled, so nothing a stylesheet patch sets on it
    changes the look; `kind` ("seek" or "next") picks the face. Composed
    with per-pixel alpha - see compose()."""

    def __init__(self, parent=None):
        super().__init__("", parent)
        self._kind = "seek"
        self._hover = False
        self.pressed.connect(self.compose)
        self.released.connect(self.compose)

    def set_kind(self, kind):
        if kind != self._kind:
            self._kind = kind
            self.compose()

    def setText(self, text):
        changed = text != self.text()
        super().setText(text)
        if changed:
            self.compose()

    def enterEvent(self, event):
        self._hover = True
        self.compose()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.compose()
        super().leaveEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        # drop_composition clears the layered bit when a page goes, and
        # a window shown again with nothing pushed would show nothing.
        self.compose()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.compose()

    def compose(self):
        """Push the face through UpdateLayeredWindow with real alpha.

        **Why not a window mask.** The owner's picture, 2 October 2026:
        the corners "are not fully rounded ... it becomes clear when
        hover the button". _round_overlay's mask is one bit per pixel in
        logical coordinates, so at 125% each corner was a staircase, and
        a white face over a dark frame is exactly where a staircase
        shows. The bars have composed per-pixel since 7 September
        (player_top_bar_live_patch); this is the same push, so the
        rounded edge is antialiased into the video. Never mixed with
        _set_window_alpha/_veil on this window - SLWA and ULW are
        exclusive modes of one window (the patch's own note)."""
        if not self.isVisible() or os.name != "nt":
            return
        try:
            from helpers import player_top_bar_live_patch as live
            dpr = float(self.devicePixelRatioF() or 1.0)
            pw = max(1, int(round(self.width() * dpr)))
            ph = max(1, int(round(self.height() * dpr)))
            image = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(dpr)
            # Alpha 0 outside the face: the corners are then
            # click-through as well as see-through, which is right.
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            self._paint_face(painter, QRectF(0, 0, pw / dpr, ph / dpr))
            painter.end()
            live._push_layered(self, image, pw, ph)
        except Exception:
            pass

    def paintEvent(self, _event):
        # A layered window shows only what compose() pushed; this is the
        # face for the moment before the first push.
        painter = QPainter(self)
        self._paint_face(painter, QRectF(self.rect()))
        painter.end()

    def _paint_face(self, painter, rect):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        down = self.isDown()
        if self._kind == "next":
            # The details page's Play: white, black ink; hover lets the
            # white down a step, a press a step further. Not theme.ACCENT
            # for the hover: #f2f2f2 against #ffffff did not read as a
            # change on the frozen build's screenshot.
            fill = QColor(theme.ACCENT_DEEP_ACTIVE if down else
                          (SKIP_NEXT_HOVER if self._hover else "#ffffff"))
            ink, edge = QColor(theme.ON_ACCENT), None
        elif self._hover or down:
            fill = QColor(theme.ACCENT_DEEP_ACTIVE if down else "#ffffff")
            ink, edge = QColor(theme.ON_ACCENT), None
        else:
            fill, ink = QColor(SKIP_BUTTON_GROUND), QColor("#ffffff")
            edge = QColor(SKIP_BUTTON_OUTLINE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, SKIP_BUTTON_RADIUS, SKIP_BUTTON_RADIUS)
        if edge is not None:
            pen = QPen(edge, SKIP_BUTTON_OUTLINE_W)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = SKIP_BUTTON_OUTLINE_W / 2
            painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                                    SKIP_BUTTON_RADIUS - inset,
                                    SKIP_BUTTON_RADIUS - inset)

        font = QFont("Bahnschrift")
        font.setPointSizeF(12.5)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        text = self.text()
        metrics = QFontMetrics(font)
        mark_w, gap = 14.0, 10.0
        text_w = metrics.horizontalAdvance(text)
        left = (rect.width() - (mark_w + gap + text_w)) / 2
        mid = rect.height() / 2
        self._draw_mark(painter, QRectF(left, mid - 7.0, mark_w, 14.0), ink)
        painter.setPen(ink)
        painter.drawText(QRectF(left + mark_w + gap, 0, text_w + 2, rect.height()),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         text)

    def _draw_mark(self, painter, box, ink):
        """A skip's two triangles (fast forward), or Next's triangle and
        bar (skip to next) - the marks a player's own controls use."""
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        x, y, w, h = box.x(), box.y(), box.width(), box.height()
        if self._kind == "next":
            bar = 2.4
            painter.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + w - bar - 1, y + h / 2),
                                           QPointF(x, y + h)]))
            painter.drawRect(QRectF(x + w - bar, y, bar, h))
        else:
            half = w / 2
            for start in (x, x + half):
                painter.drawPolygon(QPolygonF([QPointF(start, y),
                                               QPointF(start + half + 0.5, y + h / 2),
                                               QPointF(start, y + h)]))


def _radius_css(radius=BAR_RADIUS, square=()):
    """The border-radius block matching `_round_overlay`'s mask, so the
    painted fill ends where the window does."""
    names = {"tl": "top-left", "tr": "top-right",
             "bl": "bottom-left", "br": "bottom-right"}
    return "".join(f" border-{names[key]}-radius: {0 if key in square else radius}px;"
                   for key in ("tl", "tr", "bl", "br"))


def _dimmed(color: str, factor: float) -> str:
    """`color` scaled toward black by `factor` - what that colour looked
    like on screen under the old uniform veil, baked into the paint."""
    raw = str(color).lstrip("#")
    r, g, b = (int(raw[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02x}{:02x}{:02x}".format(
        int(r * factor), int(g * factor), int(b * factor))


def _bar_style():
    """The fill behind a bar (top, controls, side panel).

    A top-lit gradient rather than a flat fill, anchored near-black so
    white text holds its contrast under the bars' light veil
    (CONTROLS_VEIL_ALPHA). The faint lift at the top edge is the
    "glass" - a sheen catching light along the bar's lip."""
    return (f"qlineargradient(x1:0, y1:0, x2:0, y2:1,"
            f" stop:0 {theme.SURFACE}, stop:0.5 {theme.BG}, stop:1 {theme.BG})")


# ---------------------------------------------------------------------
# Thread boundaries


class _MpvBridge(QObject):
    """mpv's thread -> Qt. Nothing else crosses."""
    prop = Signal(str, object)      # property name, new value
    ended = Signal(str)             # end-file reason
    loaded = Signal()               # mpv finished opening a file
    host_lost = Signal()            # the video process went away unasked


# How much of the episode a track pulled out of the container has to
# cover before it is offered as a subtitle. Deliberately generous: a
# release whose dialogue stops ten minutes before the credits is normal,
# a track that stops after one line is a file still downloading. See
# _fetch_subtitle_worker for the two measurements that set it.
EMBEDDED_COVERAGE = 0.5


def _subtitle_span(text) -> float:
    """How far into the episode the last cue of `text` runs, in seconds.

    Read off the timestamps rather than the cue count - a hundred cues
    in the first two minutes is still a truncated track."""
    last = 0.0
    for match in re.finditer(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})", str(text or "")):
        hours, minutes, seconds, _fraction = match.groups()
        last = max(last, int(hours) * 3600 + int(minutes) * 60 + int(seconds))
    return last


def _say_sub_failure(result, message):
    """Put a subtitle failure in the log as well as in the toast.

    Every one of these was toast-only, so a pick that fetched nothing
    left `atomic.log` completely silent - which is how "the subtitle I
    choose did not auto load" arrived on 5 September 2026 with the
    auto-apply visibly firing, the row matching, and no way at all to
    tell what happened next. .claude/rules/testing.md: let the log find
    the next bug."""
    try:
        row = result or {}
        logs.warning(f"subtitle: {message} - {row.get('source')} "
                     f"{row.get('lang')} {str(row.get('format') or '')} "
                     f"{str(row.get('release') or '')[:60]}")
    except Exception:
        pass


class _WorkBridge(QObject):
    """Background lookups -> Qt. Every signal carries the run number it
    was fired for, so an answer from a superseded episode cannot be
    counted toward the current one - the same rule the tracker's lookups
    follow."""
    # list | None, run, still-looking. The last flag separates a partial
    # batch from the finished list: only the finished one may say "no
    # playable source was found", and only a partial may be held back
    # waiting for a better resolution.
    streams_ready = Signal(object, int, bool)
    subs_ready = Signal(object, int, bool)  # list, run, final
    # Skip intervals for this episode (AniSkip / TheIntroDB); the
    # file's own chapters need no thread and never come through here.
    skips_ready = Signal(object, int)       # list, run
    opening_widened = Signal(object, object, int)   # old row, new row, run
    chapters_shifted = Signal(float, int)           # seconds, run
    song_found = Signal(str, float, float, int)     # kind, start, end, run
    song_heard = Signal(str, float, float, int)     # the same, by its sound
    sub_file_ready = Signal(str, str, int)  # path, label, run
    logo_ready = Signal(str, int)           # local png path, run
    # Cinemeta's real episode list for this title. No run: it belongs to
    # the entry, which cannot change while the page lives.
    meta_ready = Signal(object)             # videos list
    # What the title *is*, from the same record: {genres, country}. The
    # audio default reads it - see _on_meta_facts.
    meta_facts = Signal(object)
    # TMDB's per-episode ratings for one season. Keyed by (imdb id,
    # season) rather than by a run: a rating belongs to the season, and
    # the panel can be flipped to another one while the fetch is in the
    # air.
    ratings_ready = Signal(object, object)  # (imdb, season), {number: score}
    # The IMDb ratings index finished its first build (helpers/
    # imdb_ratings): refill the panel so the IMDb numbers appear.
    imdb_index_ready = Signal()
    # A torrent stream only becomes playable once the streaming server
    # has been handed its trackers, which takes a round trip (and may
    # start the server first). That cannot happen on the UI thread.
    stream_prepared = Signal(object, int, object, int)  # stream, index, resume, run
    failed = Signal(str, int)
    # Progress notes from a worker that are not failures - the AI
    # translation announces itself through this, since it takes tens of
    # seconds and silence there reads as a hang.
    note = Signal(str, int)
    # A subtitle sync measurement: result dict, run, sync token, the
    # media file it was measured against, delay edits at its start.
    sub_synced = Signal(object, int, int, str, int)
    # A row whose site is out of downloads and has a page to press instead
    # (_on_sub_page), and the row whose file then arrived: row, label, run
    # and, for the second, the wait it belongs to.
    sub_page = Signal(object, object, int)
    sub_arrived = Signal(object, object, int, int)
    # The fit pass over the Arabic rows (PlayerPage._sub_fit_worker):
    # {row identity: fit}, run, fit token, the media it was measured on.
    sub_fit = Signal(object, int, int, str)


# ---------------------------------------------------------------------
# Pieces of the page



def _fit_native_children(widget):
    """Size every direct child window of `widget` to its client area."""
    if os.name != "nt":
        return
    try:
        import ctypes
        import ctypes.wintypes as w
        user = ctypes.WinDLL("user32")
        user.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.RECT)]
        user.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, w.UINT]
        parent = ctypes.c_void_p(int(widget.winId()))
        rect = w.RECT()
        user.GetClientRect(parent, ctypes.byref(rect))
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
        def visit(child, _lparam):
            found.append(child)
            return True

        user.EnumChildWindows(parent, visit, 0)
        for child in found:
            # SWP_NOZORDER|SWP_NOACTIVATE|SWP_DEFERERASE - the same flags
            # the web view's own resize uses, for the same reason: this
            # runs on every frame of a window drag.
            user.SetWindowPos(w.HWND(child), None, 0, 0, width, height,
                              0x0004 | 0x0010 | 0x2000)
    except Exception:
        logs.exception("Could not resize the video window")


class VideoSurface(QWidget):
    """The native window mpv renders into. Paints one flat fill so that
    the moment before the first frame is the app's own background rather
    than whatever was on screen underneath."""

    def __init__(self, parent=None):
        super().__init__(parent)
        _make_native(self)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(self.backgroundRole(), QColor(theme.BG))
        self.setPalette(palette)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def resizeEvent(self, event):
        """Carry the new size to mpv's own window.

        **mpv cannot follow this one on its own any more.** Given `wid`
        it creates its window as a child of ours and tracks the parent by
        subclassing it - which Windows does not allow across a process
        boundary, and since the core moved out of this process (see
        helpers/mpv_proxy) that is exactly what it would have to do. So
        the picture kept whatever size the surface had at the moment the
        core started, and every later resize left it short: the owner's
        "the video is not fitting the screen", with the frame ending part
        way across a maximised window.

        Nothing here knows which child is mpv's, and it does not need to
        - the surface has no other children, so every direct child is
        sized to it.
        """
        super().resizeEvent(event)
        _fit_native_children(self)

    # **A strip along the top edge that drags the window.** The owner,
    # 27 August 2026: "sometimes while in the vid player when I drag the
    # screen it does not respond when I drag to top to make it
    # full-size". Sometimes, because the thing he was reaching for is
    # not always there - _hide_controls takes the top bar away after
    # 500ms of stillness, and with it the only surface in the player
    # that moves the window. What is left under the pointer is this one.
    #
    # A press on the bare video does nothing else (pause is the space
    # bar and the button, never a click on the picture), so this steals
    # no behaviour. Height is set by the player from the bar's own, so
    # the band is exactly where the bar would have been; full screen is
    # refused inside begin_window_drag, where there is no frame to move.
    drag_band = 0

    def mousePressEvent(self, event):
        if (self.drag_band > 0
                and event.position().y() <= self.drag_band
                and window_chrome.begin_window_drag(self, event)):
            return
        super().mousePressEvent(event)

    def native_handle(self) -> int:
        """The HWND to hand mpv. Read after the attributes above, never
        before - see this module's docstring."""
        return int(self.winId())


class StartupBackdrop(QWidget):
    """The frame behind the loading message: this title's own still from
    TMDB, dimmed, with its logo filling over the middle of it.

    **Native, and that is the entire reason this class exists.** mpv
    renders into a native child window (VideoSurface), and on Windows a
    native child paints above every non-native sibling regardless of what
    raise_() was told - so LogoProgress, an ordinary child of the page,
    was being drawn underneath the video surface and had never once been
    visible. Anything that must appear over the video is either native
    itself or a child of something that is. This is native, and it
    carries the logo, so both problems are the same fix.

    Filled with the app's own background when there is no backdrop, so
    it is never a hole: the loading state looks the same as it always
    did for a title TMDB has nothing for, and better for one it does."""

    # The scrim over the still, top to bottom. Heavy enough that a bright
    # daylight backdrop cannot swallow either the logo or the message box
    # that sits on top of it, light enough that the picture is still a
    # picture rather than a texture.
    SCRIM = ((0.0, 14, 12, 9, 190), (0.45, 14, 12, 9, 150), (1.0, 14, 12, 9, 215))

    def __init__(self, parent=None):
        super().__init__(parent)
        _make_native(self)
        self._pixmap = None
        # Mid-playback stall mode (the owner's ask, 23 August 2026:
        # "keep the video with ONLY logo loading"): the widget shrinks
        # to a small badge around the logo and paints bare BG, no
        # backdrop still, no scrim - the frozen video frame stays
        # visible around it. The logo has to stay inside *this* widget
        # either way: it is only ever visible because this window is
        # native and sits over mpv's (see the class docstring), so
        # "logo without the backdrop" is a mode of this surface, not a
        # different widget. Entered/left in _show_buffer_frame and
        # _reset_stall_frame.
        self._stall = False
        # The cover-scaled copy for the current size. Backdrops are
        # full-resolution originals now (see artwork.BACKDROP_SIZE), and
        # smooth-scaling several megapixels on *every* paint - this
        # widget repaints on each buffering tick - is a stutter the
        # loading screen does not need. Rebuilt only when the size or
        # the picture changes.
        self._scaled = None
        self._scaled_size = None
        self.logo = LogoProgress(self)

    def set_backdrop(self, path) -> bool:
        pixmap = QPixmap(path) if path else QPixmap()
        self._pixmap = None if pixmap.isNull() else pixmap
        self._scaled = None
        self._scaled_size = None
        self.update()
        return self._pixmap is not None

    def set_stall(self, stalled: bool):
        if self._stall != bool(stalled):
            self._stall = bool(stalled)
            self.update()

    def stalled(self) -> bool:
        return self._stall

    def paintEvent(self, event):
        painter = QPainter(self)
        rect = self.rect()
        painter.fillRect(rect, QColor(theme.BG))
        if (self._pixmap is not None and not self._stall
                and rect.width() > 0 and rect.height() > 0):
            # **Cut at devicePixelRatio and tagged.** It used to scale to
            # rect.size(), which is *logical*, and Qt then stretched the
            # result up to the device surface - the owner's "the bg image
            # while loading the ep ... is pixeled a bit", seen on his
            # 2560x1440 panel at 125% (DPR 1.25), where a 2048-wide cut
            # was being blown up to 2560. The source is a 3840x2160 TMDB
            # original, so the sharp cut costs nothing but the scale.
            ratio = self.devicePixelRatioF() or 1.0
            if self._scaled is None or self._scaled_size != (rect.size(), ratio):
                # Cover, not fit: a 16:9 still in a 21:9 window would
                # otherwise leave two black columns beside it, which
                # reads as a broken image rather than as a backdrop.
                self._scaled = self._pixmap.scaled(
                    max(1, int(rect.width() * ratio)),
                    max(1, int(rect.height() * ratio)),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation)
                self._scaled.setDevicePixelRatio(ratio)
                self._scaled_size = (rect.size(), ratio)
            scaled = self._scaled
            # Centred on the pixmap's *logical* size - width()/height()
            # are device pixels once it carries a ratio.
            painter.drawPixmap(int((rect.width() - scaled.width() / ratio) / 2),
                               int((rect.height() - scaled.height() / ratio) / 2),
                               scaled)
            gradient = QLinearGradient(0.0, 0.0, 0.0, float(rect.height()))
            for stop, red, green, blue, alpha in self.SCRIM:
                gradient.setColorAt(stop, QColor(red, green, blue, alpha))
            painter.fillRect(rect, gradient)
        painter.end()


class SeekBar(QWidget):
    """Position, buffered-ahead and scrubbing in one strip.

    Buffered is drawn as a separate band rather than left implicit: on a
    stalling HLS source the difference between "the stream is dead" and
    "it is still filling" is the only thing that tells you whether
    switching source is worth doing, and that is precisely when someone
    is staring at this bar."""

    seeked = Signal(float)          # absolute seconds
    # The pointer over the strip: its x in this widget, and the seconds there.
    # What the picture over the bar follows (helpers/seek_preview_window).
    hovered = Signal(float, float)
    unhovered = Signal()

    BAR_HEIGHT = 5
    KNOB_RADIUS = 7
    # How far in from each side the *track* starts, so that the knob - a
    # KNOB_RADIUS disc with a 2px pen, drawn centred on the played
    # position - is fully inside the widget at both extremes. Without it
    # the left half of the dot is cut off at 0% and the right half at
    # 100%, which is what the owner saw: the handle was not moving to the
    # end, it was being clipped by the widget's own edge. Every position
    # maps into this inset span rather than the full width, so the
    # fraction under the pointer and the fraction drawn still agree.
    EDGE = KNOB_RADIUS + 1

    # **Netflix's strip grows under the pointer** - the redesign, 1
    # October 2026. Thin while watching, thicker and with a larger knob
    # while being reached for. Enter and Leave already recompose the live
    # bar in the same frame (player_top_bar_live_patch._Recompose), so
    # the change lands with the pointer rather than on the 150ms timer.
    BAR_HEIGHT_HOVER = 8
    KNOB_RADIUS_HOVER = KNOB_RADIUS + 1          # still inside EDGE

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(self.KNOB_RADIUS * 2 + 6)
        self.setMouseTracking(True)
        use_hover_cursor(self)
        self._duration = 0.0
        self._position = 0.0
        self._buffered = 0.0
        self._dragging = False
        self._hover = False

    def enterEvent(self, event):
        self._hover = True
        self.update()
        self._say_hover(event.position().x())
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        if not self._dragging:
            self.unhovered.emit()
        super().leaveEvent(event)

    def hideEvent(self, event):
        # The bars going away under a still pointer send no Leave of their own.
        self.unhovered.emit()
        super().hideEvent(event)

    def _say_hover(self, x):
        if self._duration > 0:
            left, span = self._track_span()
            fraction = self._fraction_at(x)
            self.hovered.emit(left + span * fraction, fraction * self._duration)

    def set_duration(self, value):
        self._duration = float(value or 0.0)
        self.update()

    def _column_of(self, value) -> int:
        """Which pixel column `value` seconds lands on, or -1 with no
        duration yet. What decides whether a repaint would change
        anything at all."""
        if self._duration <= 0:
            return -1
        left, span = self._track_span()
        share = max(0.0, min(1.0, float(value) / self._duration))
        return int(left + span * share)

    def set_position(self, value):
        """**Repaints only when the bar would actually look different.**

        mpv reports `time-pos` many times a second, and this used to
        call update() on every one of them. This bar is a *native child
        window* over the video surface (see the module docstring), so
        each of those was a native repaint competing with mpv's own
        rendering for the same frames - the owner's "frames drop when a
        video is playing". A progress bar that moves one pixel every
        second or so does not need sixty repaints in that second: on a
        24-minute episode across a 1000px bar the thumb advances one
        column roughly every 1.4s, and that is now exactly how often
        this paints. Nothing on screen changes, because a sub-pixel move
        had nothing to draw."""
        if self._dragging:
            return          # the thumb belongs to the pointer mid-drag
        value = float(value or 0.0)
        moved = self._column_of(value) != self._column_of(self._position)
        self._position = value
        if moved:
            self.update()

    def set_buffered(self, value):
        # Same rule, same reason: the buffered shading is redrawn only
        # when its edge reaches a new column.
        value = float(value or 0.0)
        moved = self._column_of(value) != self._column_of(self._buffered)
        self._buffered = value
        if moved:
            self.update()

    def _track_span(self):
        """(left edge, usable width) of the track - see EDGE."""
        return self.EDGE, max(1, self.width() - 2 * self.EDGE)

    def _fraction_at(self, x):
        left, span = self._track_span()
        return min(1.0, max(0.0, (x - left) / span))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        reached = self._hover or self._dragging
        bar = self.BAR_HEIGHT_HOVER if reached else self.BAR_HEIGHT
        knob = self.KNOB_RADIUS_HOVER if reached else self.KNOB_RADIUS
        top = (self.height() - bar) / 2
        left, span = self._track_span()
        rect = QRectF(left, top, span, bar)
        radius = bar / 2
        painter.setPen(Qt.PenStyle.NoPen)
        # What is not yet played: theme.SEEK_REST, mid grey since the
        # accent turned white (see there) - the owner's ask of 7 September
        # was for light against the near-black it used to be.
        painter.setBrush(QColor(theme.SEEK_REST))
        painter.drawRoundedRect(rect, radius, radius)

        if self._duration > 0:
            buffered = min(1.0, max(0.0, self._buffered / self._duration))
            played = min(1.0, max(0.0, self._position / self._duration))
            if buffered > played:
                painter.setBrush(QColor(theme.SEEK_BUFFERED))
                painter.drawRoundedRect(
                    QRectF(left, top, span * buffered, bar),
                    radius, radius)
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawRoundedRect(
                QRectF(left, top, span * played, bar),
                radius, radius)
            centre = QPoint(int(left + span * played), int(self.height() / 2))
            # A plain white knob with a soft dark edge, so it reads over a
            # bright frame - the white ring it had is invisible on white.
            painter.setBrush(QColor(theme.TEXT_OVER_MEDIA))
            painter.setPen(QPen(QColor(0, 0, 0, 90), 1.5))
            painter.drawEllipse(centre, knob, knob)
        painter.end()       # never left to the return: logs.start_stall_watch

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._duration <= 0:
            return
        self._dragging = True
        self._position = self._fraction_at(event.position().x()) * self._duration
        self.update()

    def mouseMoveEvent(self, event):
        if self._dragging and self._duration > 0:
            self._position = self._fraction_at(event.position().x()) * self._duration
            self.update()
        self._say_hover(event.position().x())

    def mouseReleaseEvent(self, event):
        if not self._dragging:
            return
        self._dragging = False
        self.seeked.emit(self._position)
        if not self.rect().contains(event.position().toPoint()):
            self.unhovered.emit()       # let go of off the strip


class PlayPauseButton(QPushButton):
    """Play/pause, sitting directly in the bar like the buttons around
    it.

    The accent disc it used to be is gone at the owner's ask: no circle
    frame, just the mark, drawn in the same colour as the seek bar's
    position knob (theme.TEXT - the white dot marking the current frame)
    so the two controls that mean "here, now" share one colour. The
    transparent-with-hover-fill treatment is the row's own, so it reads
    as one of the bar's buttons rather than a badge floating over them.

    The mark stays *painted* rather than set as a font glyph, for the
    reason it always was: E769, the Fluent Pause, sets its two bars a
    full bar-width apart, which the owner read as two separate marks,
    and a font glyph offers no way to close that gap. Drawn, the gap is
    a number. State is `set_paused`, not `setText`, so QPushButton's own
    painting contributes nothing but the hover fill.
    """

    def __init__(self, tooltip, size=48):
        super().__init__("")
        self.setToolTip(tooltip)
        self.setFixedSize(size, size)
        self._paused = False
        self.setStyleSheet(
            # padding:0 explicitly - the app-wide QPushButton rule sets
            # 8px 16px, which on a small fixed square eats the whole
            # width (measured: the season arrows vanished under it).
            f"QPushButton {{ background: transparent;"
            f" border: none; padding: 0px; border-radius: {theme.RADIUS_SM}px; }}"
            f"QPushButton:hover {{ background: {_GLASS_HOVER}; }}"
            f"QPushButton:pressed {{ background: {_GLASS_PRESSED}; }}")
        use_hover_cursor(self)

    def set_paused(self, paused):
        paused = bool(paused)
        if paused != self._paused:
            self._paused = paused
            self.update()

    def paintEvent(self, event):
        # super() first, for the QSS hover/pressed fills.
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        # The seek knob's fill (theme.TEXT), the owner's ask - with the
        # disc gone there is no accent ground under it, so the old
        # ON_ACCENT would be near-invisible here.
        painter.setBrush(QColor(theme.TEXT))
        side = float(min(self.width(), self.height()))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self._paused:
            # Play. Shifted right by a tenth of its width: a triangle
            # centred on its bounding box always reads left of centre,
            # because its mass is on the flat side.
            height = side * 0.48
            width = height * 0.86
            nudge = width * 0.10
            painter.drawPolygon(QPolygonF([
                QPointF(cx - width / 2 + nudge, cy - height / 2),
                QPointF(cx - width / 2 + nudge, cy + height / 2),
                QPointF(cx + width / 2 + nudge, cy)]))
        else:
            # Pause. The gap is the whole point of drawing this.
            height = side * 0.46
            width = side * 0.14
            gap = width * 0.62
            radius = width * 0.28
            painter.drawRoundedRect(
                QRectF(cx - gap / 2 - width, cy - height / 2, width, height),
                radius, radius)
            painter.drawRoundedRect(
                QRectF(cx + gap / 2, cy - height / 2, width, height),
                radius, radius)
        painter.end()       # never left to the return: logs.start_stall_watch


# The ±10s SkipButtons that sat either side of play are gone at the
# owner's ask; the keyboard's ←/→ still seek.


def _clear_layout(layout):
    """Take everything out of `layout`, nested layouts included.

    Recursive because the panel's footer holds stepper *layouts*, not
    just widgets, and a takeAt loop that only looks at item.widget()
    leaves those behind - they would stack up on every refill."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            # hide() before the unparent - see details._clear_rows for
            # the whole story: without it a queued show lands on a
            # parentless widget and Qt gives it a desktop window of its
            # own, which is what flashed white during a fetch.
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            _clear_layout(child)
            child.deleteLater()


# app.css .tile, the reader's Apps & Websites row: rest name colour,
# hover ground, how far the row draws right and how long it takes.
TILE_REST_NAME = "#cfcfcf"
TILE_HOVER_GROUND = round(255 * 0.04)
TILE_SHIFT_PX = 6
TILE_MOTION_MS = 350
# The hovered icon's growth, each side, as a share of its width: 110% in
# all, as app.css .tile has it.
TILE_GROW_SIDE = 0.05


def _tile_icon_px(ratio):
    """(rest, hovered) icon sides in **device** pixels at `ratio`.

    The owner, 1 December 2026: "why does the apps and sites images blur
    while hovering??". The hover drew the 28px tile at 110% - 35 device
    pixels stretched to 38.5 on his 125% panel - and a stretched picture
    is a soft one: measured offscreen (scratch h_tileblur.py, gradient
    energy against a single LANCZOS resample to the drawn size), 1.00 at
    rest and **0.61 hovered** at 1.25, 0.74 at 1.0, 0.56 at 1.5. Turning
    the 6px slide off left it at 0.614, so the growth was the whole of it
    here (QPainter already lands the slide on whole pixels). So the hover
    has a picture of its own, cut at a whole number of device pixels and
    grown by the same number on each side so its corner lands on the grid
    too, and drawn 1:1 once the motion settles."""
    rest = max(1, round(LAUNCH_ICON_PX * ratio))
    return rest, rest + 2 * round(rest * TILE_GROW_SIDE)


def _tile_motion(owner, on_step):
    """The tile hover's clock: TILE_MOTION_MS on --ease-out,
    cubic-bezier(0.16, 1, 0.3, 1) - the curve itself, not Qt's OutExpo,
    which is a different shape near the end."""
    anim = QVariantAnimation(owner)
    anim.setDuration(TILE_MOTION_MS)
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0.16, 1.0), QPointF(0.3, 1.0),
                                QPointF(1.0, 1.0))
    anim.setEasingCurve(curve)
    # **The bound method itself, never a lambda around it** - the owner's
    # "the app just crashed when I used the Eng Embedded" (14 November
    # 2026), and the crashes on a source or subtitle change beside it.
    # A pick rebuilds its panel: the old rows are hidden (a Leave, so this
    # animation starts running back), unparented and deleteLater'd. Until
    # that delete runs the C++ row and this animation are alive - but the
    # row's Python side is garbage, and PyQt lets the collector clear a
    # connected lambda along with it. The animation's next frame then
    # called the freed lambda: an access violation at the closure's first
    # instruction (python313 +0x6955b, COPY_FREE_VARS - Windows' record of
    # 4 Nov, 7 Nov and 14 Nov), "<invalid frame>" on the UI thread in the
    # crash record, and inside DispatchMessageW when WinForms' pump was the
    # loop that delivered the frame. Reproduced offscreen under -X dev
    # (scratch h_animfree.py): ticking the animations of six rebuilt rows
    # after one gc.collect() faulted with that same record; with no
    # collection, 6 of 6 ticked. PyQt holds a bound method by weak
    # reference, so once the row's Python side is gone the frame calls
    # nothing. The value arrives as the float the animation runs on.
    anim.valueChanged.connect(on_step)
    return anim


def _tile_mix(rest, lit, t):
    rest, lit = QColor(rest), QColor(lit)
    return QColor(round(rest.red() + (lit.red() - rest.red()) * t),
                  round(rest.green() + (lit.green() - rest.green()) * t),
                  round(rest.blue() + (lit.blue() - rest.blue()) * t))


def _paint_tile_hover(widget, t):
    """The hover's ground and the white rule at the left edge, at
    progress `t`, shifted with the row. Shared by _LaunchTile and
    _TileCard so the launcher and every other panel row move alike."""
    if t <= 0:
        return
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(TILE_SHIFT_PX * t, 0)
    painter.setPen(Qt.PenStyle.NoPen)
    height = widget.height()
    painter.setBrush(QColor(255, 255, 255, round(TILE_HOVER_GROUND * t)))
    painter.drawRoundedRect(QRectF(0.5, 0.5, widget.width() - 1, height - 1), 8, 8)
    # 22% from top and bottom, grown from its middle (.tile::before).
    span = height * 0.56 * t
    painter.setBrush(QColor(255, 255, 255, round(255 * t)))
    painter.drawRoundedRect(QRectF(0, (height - span) / 2, 2, span), 1, 1)
    painter.end()


class _TileCard(Card):
    """A panel row with the launcher's hover - the owner, 29 October
    2026: "apply the apps and websites buttons design to all sub windows
    in the video player like the translation and the playback speed and
    all !!!!". Every row of every panel (OverlayPanel.add_row) and of
    the episode list is one of these.

    The row keeps its own widgets (titles that wrap, a dot, a chevron, a
    badge), so the slide is done by the layout's margins - left grows by
    TILE_SHIFT_PX as right gives the same back, so the content width and
    therefore every wrapped line stays put - and the ground and rule are
    painted over the QSS fill. `light()` hands over a label whose colour
    rides the same clock, from TILE_REST_NAME to white."""

    def __init__(self, hoverable=True):
        super().__init__(hoverable=hoverable, matte=True)
        self._t = 0.0
        self._hoverable = hoverable
        self._follow = None
        self._lit = []
        self._anim = _tile_motion(self, self._step)

    def follow(self, layout):
        """The row's own layout, whose margins carry the slide."""
        margins = layout.contentsMargins()
        self._follow = (layout, margins.left(), margins.top(),
                        margins.right(), margins.bottom())

    def light(self, label, style, rest=TILE_REST_NAME):
        """`label` takes `style` with its colour going rest -> white on
        hover. Replaces any earlier hand-over of the same label, so a
        row repainted for selection does not stack them."""
        self._lit = [entry for entry in self._lit if entry[0] is not label]
        self._lit.append((label, style, rest, None))
        self._paint_lit()

    def _paint_lit(self):
        lit = []
        for label, style, rest, shown in self._lit:
            colour = _tile_mix(rest, theme.TEXT_OVER_MEDIA, self._t).name()
            if colour != shown:
                try:
                    label.setStyleSheet(f"color: {colour}; {style}")
                except RuntimeError:
                    continue
            lit.append((label, style, rest, colour))
        self._lit = lit

    def _step(self, t):
        self._t = t
        if self._follow is not None:
            layout, left, top, right, bottom = self._follow
            shift = round(TILE_SHIFT_PX * t)
            layout.setContentsMargins(left + shift, top,
                                      max(0, right - shift), bottom)
        self._paint_lit()
        self.update()

    def _run_to(self, end):
        if not self._hoverable:
            return
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(float(end))
        self._anim.start()

    def enterEvent(self, event):
        self._run_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._run_to(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)       # the QSS fill: a selected row's band
        _paint_tile_hover(self, self._t)


class _LaunchTile(QWidget):
    """One app or website in the launcher, drawn as the reader's list
    draws it - the owner, 29 October 2026: "still not same as the list of
    apps and websites in the reader view!! make the same animation inside
    the video player".

    app.css `.tile`, number for number: a 28px icon with 6px corners,
    10px to the name, 6px 8px of padding in an 8px-cornered box, the name
    13px in #cfcfcf. And its hover (Home's, 1 October 2026 - 1367's list
    hover): over .35s on 1367's expo-out the row draws 6px to the right,
    a 2px white rule rises at its left edge from the middle, the icon
    grows to 110%, the name goes white and a 4% white ground comes up.
    Painted here rather than styled, because QSS has no transform; one
    QVariantAnimation drives all of it, run forward on Enter and back on
    Leave from wherever it stands."""

    clicked = Signal()

    HEIGHT = 42            # 28 + 6 + 6 + the 1px border each side
    ICON = 28
    PAD_X = 8
    GAP = 10

    def __init__(self, name, icon, note="", parent=None, hover_icon=None):
        super().__init__(parent)
        self._name = name
        self._icon = icon
        # Cut at the hovered size (_tile_icon_px), so the grown icon is
        # drawn from its own pixels instead of the rest one stretched.
        self._hover_icon = hover_icon
        self._note = note
        self._t = 0.0
        self.setFixedHeight(self.HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        use_hover_cursor(self)
        self._anim = _tile_motion(self, self._step)

    def _step(self, value):
        self._t = value
        self.update()

    def _run_to(self, end):
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(float(end))
        self._anim.start()

    def enterEvent(self, event):
        self._run_to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._run_to(0.0)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        t = self._t
        # The whole row draws right, ground and rule included, and is cut
        # at the list's edge - the list's overflow-x: hidden.
        _paint_tile_hover(self, t)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        height = self.height()
        ratio = self.devicePixelRatioF() or 1.0
        painter.translate(round(TILE_SHIFT_PX * t * ratio) / ratio, 0)
        # The icon, grown about its own centre - on the device grid. Its
        # box is worked out in device pixels and rounded, so at rest and
        # once hovered the pixmap is a 1:1 blit; only the frames of the
        # motion between are resampled (_tile_icon_px).
        rest, grown = _tile_icon_px(ratio)
        # **Either picture 1:1, never one scaled into the other** - "there is
        # still blur when the hover finishes!", then "the blur is still
        # there when removing the cursor from it!!!" (the owner, the same
        # day). A side of rest + (grown - rest) * t resampled every frame of
        # the curve's long tail; stepped a device pixel a side, the step
        # between (37 of 35 -> 39 at 125%) was still neither picture, 0.64
        # sharp for four frames each way (scratch h_qtframes.py). Two
        # device pixels a side need no frames between, so the swap is at
        # the curve's middle, as app.css swaps the web tile's.
        hovered = (t >= 0.5 and self._hover_icon is not None
                   and not self._hover_icon.isNull())
        side = grown if hovered else rest
        if not hovered and t > 0 and (self._hover_icon is None
                                       or self._hover_icon.isNull()):
            side = rest + 2 * round((grown - rest) // 2 * t)
        left = round((1 + self.PAD_X) * ratio + (rest - side) / 2)
        top = round((height * ratio - side) / 2)
        icon = self._hover_icon if hovered else self._icon
        if icon is not None and not icon.isNull():
            painter.drawPixmap(
                QRectF(left / ratio, top / ratio, side / ratio, side / ratio),
                icon, QRectF(icon.rect()))
        left = 1 + self.PAD_X + self.ICON + self.GAP
        right = self.width() - 1 - self.PAD_X
        if self._note:
            note_font = QFont(self.font())
            note_font.setPixelSize(11)
            note_font.setWeight(QFont.Weight.Bold)
            painter.setFont(note_font)
            painter.setPen(QColor(theme.DANGER))
            width = QFontMetrics(note_font).horizontalAdvance(self._note)
            painter.drawText(QRectF(right - width, 0, width, height),
                             int(Qt.AlignmentFlag.AlignVCenter), self._note)
            right -= width + self.GAP
        font = QFont(self.font())
        font.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(_tile_mix(TILE_REST_NAME, theme.TEXT_OVER_MEDIA, t))
        text = QFontMetrics(font).elidedText(
            self._name, Qt.TextElideMode.ElideRight, int(max(0, right - left)))
        # **Beside the icon whatever the script** - his picture of
        # "سورة الكهف" at the row's far edge (29 October 2026). Qt mirrors
        # a plain AlignLeft for right-to-left text; AlignAbsolute keeps
        # left meaning left, and the words still run right-to-left.
        painter.drawText(
            QRectF(left, 0, max(0, right - left), height),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute
                | Qt.AlignmentFlag.AlignVCenter),
            text)
        painter.end()


class OverlayPanel(QFrame):
    """The popup the subtitle/track/quality buttons open.

    Native for the same reason the controls are (see module docstring),
    and therefore opaque: it sits over the video, and a native child
    window cannot be blended against another native child window.

    Refilled rather than replaced when its contents change - see
    `reset`, and the flashing it exists to stop."""

    closed = Signal()

    def __init__(self, parent, title):
        super().__init__(parent)
        _make_native(self)
        # Glassy like the bars: _show_panel gives this window the same
        # DWM alpha (BAR_ALPHA), so the dark scrim gradient shows the
        # frame through it instead of reading as an opaque slab.
        self.setStyleSheet(
            f"QFrame {{ background: {_bar_style()}; border: 1px solid {theme.BORDER};"
            f" border-radius: {BAR_RADIUS}px; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        # Kept on self so reset() can retitle a panel it is refilling
        # instead of building a new one.
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(
            f"color: {theme.TEXT}; font-size: 13pt; font-weight: 700;"
            f" background: transparent; border: none;")
        header.addWidget(self.title_label)
        header.addStretch(1)
        close_btn = _icon_button("", "Close", size=30, font_pt=11)
        close_btn.clicked.connect(self.closed.emit)
        header.addWidget(close_btn)
        outer.addLayout(header)

        # Tabs above the list, outside its scroller (add_tabs). Empty -
        # and so taking no room - on every panel that has none.
        self.tabs_layout = QHBoxLayout()
        self.tabs_layout.setSpacing(6)
        outer.addLayout(self.tabs_layout)

        self.body = QWidget()
        self.body.setStyleSheet("background: transparent; border: none;")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(6)
        self.area = scroll_area(self.body)
        self.area.setStyleSheet("background: transparent; border: none;")
        # **A solid viewport, not a transparent one.** With the viewport
        # transparent, a scroll cannot blit: every tick repaints the
        # whole ancestor stack under every row - inside a native child
        # window that is already competing with mpv for present slots,
        # which is the owner's "the windows in the video player like
        # subtitles still has the low fps while scrolling". A solid
        # ground lets QScrollArea move the backing store and repaint
        # only the uncovered band. The colour is the bar gradient's own
        # body, darkened to where the gradient sits mid-panel, so rows
        # scroll over what looks like the same glass.
        self.area.viewport().setStyleSheet(
            f"background: {_dimmed(theme.BG, _VEIL_FACTOR)};")
        outer.addWidget(self.area, stretch=1)

        # Vertical: the footer holds full-width stepper rows now, and two
        # of them side by side left the value column 40px wide.
        self.footer_layout = QVBoxLayout()
        self.footer_layout.setSpacing(6)
        outer.addLayout(self.footer_layout)

    def reset(self, title=None):
        """Empty the body and footer so this panel can be refilled
        without being destroyed.

        **This is what stops the source list "opening several small
        windows".** A redraw used to mean a whole new OverlayPanel, and
        these are *native* child windows over the video: each rebuild
        tore one down and put another up, and a freshly created native
        overlay paints at Qt's default geometry for a frame before
        _show_panel moves it - the same one-frame corner box _show_status
        already documents. At one redraw per lookup that was rare enough
        to miss; progressive stream and subtitle results made it one per
        *batch*, which is several flashes per lookup and exactly what
        the owner reported. Refilling creates no window at all.

        The scroll offset is kept: a list that grows while it is being
        read must not jump back to the top under the pointer."""
        bar = self.area.verticalScrollBar()
        offset = bar.value() if bar is not None else 0
        _clear_layout(self.body_layout)
        _clear_layout(self.footer_layout)
        _clear_layout(self.tabs_layout)
        if title:
            self.title_label.setText(title)
        if bar is not None and offset:
            # **Restored when the range comes back, not on a timer** -
            # the owner's ask, 23 August 2026: "when I chose a subtitle,
            # and it loads, do not make the list reload and take me back
            # to the top so I need to scroll!".
            #
            # The original was a bare `QTimer.singleShot(0, setValue)`,
            # and it did not work: measured in a harness driving the real
            # panel, offset 838 in, **0** out. The event order on that
            # first pass is rangeChanged(0, 0) - the scroll area
            # recomputing against the body this method has just emptied -
            # then the restore fires while maximum is still 0, so the
            # setValue clamps to 0, and only afterwards does the range
            # climb back (0, 1558), (0, 1617), (0, 1676).
            #
            # **The first attempt at this fix failed for a worse reason,
            # and it is worth recording.** It waited on `rangeChanged` -
            # correct - but kept the zero-timer "as a backstop", and that
            # backstop ran first, clamped to 0 exactly as before, and
            # then *disconnected the range handler* on its way out. The
            # fix disabled itself. So: nothing here disconnects or gives
            # up until the value has actually landed, and the backstop
            # is late rather than immediate - it exists only for a refill
            # that ends up shorter than it was, where the old offset is
            # never reachable again and the new bottom is the best answer
            # available.
            state = {"done": False}

            def _restore():
                if state["done"]:
                    return
                try:
                    bar.setValue(offset)
                    landed = bar.value() == offset
                except RuntimeError:
                    state["done"] = True
                    return
                if landed:
                    _finish()

            def _finish():
                state["done"] = True
                try:
                    bar.rangeChanged.disconnect(_on_range)
                except Exception:
                    pass

            def _on_range(_lo, hi):
                if hi >= offset:
                    _restore()

            bar.rangeChanged.connect(_on_range)
            # Long enough that every rangeChanged of a normal refill has
            # been and gone (the measured trace settles inside one event
            # loop pass), short enough that a genuinely shorter list is
            # not left scrolled somewhere arbitrary.
            QTimer.singleShot(250, lambda: (_restore(), _finish()))

    def add_tabs(self, tabs, current, on_pick):
        """A row of tabs over the list - `tabs` is [(key, label)], the
        chosen one white with black on it (the monochrome accent), and a
        press calls on_pick(key). Above the scroller, so a long list
        scrolls under its tabs rather than taking them with it."""
        for key, label in tabs:
            button = QPushButton(label)
            button.setStyleSheet(_tab_style(key == current))
            use_hover_cursor(button)
            button.clicked.connect(lambda _=False, k=key: on_pick(k))
            self.tabs_layout.addWidget(button)
        self.tabs_layout.addStretch(1)

    def add_group(self, name, into=None):
        label = QLabel(name)
        label.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 10pt; font-weight: 700;"
            f" background: transparent; border: none; padding-top: 4px;")
        # `is None`, never truthiness: PyQt layouts implement __len__ as
        # count(), so an **empty column is falsy** - `(into or default)`
        # sent the first widget of every fresh column to the default
        # layout instead. That one expression is the whole of the
        # owner's "the subtitles window is missed up" screenshot: the
        # three group headers stacked in the body and all three steppers
        # in the footer, while the rows (added through the `is not None`
        # branch below) sat in their columns.
        (self.body_layout if into is None else into).addWidget(label)

    def add_row(self, title, subtitle, on_click, selected=False, chevron=False,
                index=None, into=None, dot=False):
        card = _TileCard()

        # The border stays 1px in every state so picking one shifts
        # nothing, and the white edge says "this is the one in use".
        #
        # **The hover rule has to be written here.** A widget's own
        # stylesheet beats the application one for that widget, so the
        # app's `#Card[matte][hoverable]:hover` never reached these rows
        # - measured, a hovered unselected row painted 0 accent pixels,
        # identical to an unhovered one. And since the resting fill was
        # SURFACE_HOVER already, hovering changed nothing at all: the
        # owner's "add a hover when the mouse touch the buttons".
        #
        # Hover deliberately does *not* borrow the edge. Selection is
        # the edge; hover is a lift in the fill alone, so a row under the
        # pointer can never be mistaken for the row in use.
        #
        # **Hairline rows, not boxes** - the owner, 29 October 2026
        # ("make them match the rest of the app design"), and since the
        # same evening the launcher's rows (_TileCard): no box and no
        # hairline at rest, the reader's tile hover under the pointer,
        # and the row in use a lit band with a white edge - so selection
        # is still told from the browse position the dot marks.
        def paint(is_selected):
            if is_selected:
                rest = theme.rgba(theme.TEXT, 30)
                edge = theme.rgba(theme.TEXT, 150)
            else:
                rest = edge = "transparent"
            card.setStyleSheet(
                f"QFrame#Card {{ background: {rest}; border: 1px solid {edge};"
                f" border-radius: {theme.RADIUS_SM}px; }}")
            card.light(head, "font-size: 11pt; font-weight: 600;"
                             " background: transparent; border: none;",
                       rest=(theme.TEXT_OVER_MEDIA if is_selected
                             else TILE_REST_NAME))

        # Handed back on the card so a caller can move the highlight
        # without rebuilding the panel. Rebuilding is what made picking a
        # track stutter: it deleteLater'd four native child windows over
        # a running video and built them again, one frame later.
        card.set_selected = paint
        # Outer row so a drill-down chevron can sit against the right edge
        # while the title/subtitle stack keeps the left. A plain VBox card
        # had no column to pin the chevron to.
        outer = QHBoxLayout(card)
        outer.setContentsMargins(12, 9, 12, 9)
        outer.setSpacing(8)
        card.follow(outer)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        head = QLabel(title)
        head.setWordWrap(True)
        paint(selected)
        column.addWidget(head)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setWordWrap(True)
            sub.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 9.5pt;"
                f" background: transparent; border: none;")
            column.addWidget(sub)
        outer.addLayout(column, stretch=1)
        if dot:
            # The small disc Stremio puts on the active language and the
            # active variant - state, where the ring is the browse
            # position. ACCENT rather than Stremio's green: the dot has
            # to be this app's own accent, not another product's.
            mark = QLabel()
            mark.setFixedSize(10, 10)
            mark.setStyleSheet(
                f"background: {theme.ACCENT}; border: none;"
                f" border-radius: 5px;")
            outer.addWidget(mark, alignment=Qt.AlignmentFlag.AlignVCenter)
        if chevron:
            arrow = QLabel(GLYPH_CHEVRON)
            arrow.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 15pt; font-weight: 700;"
                f" background: transparent; border: none;")
            outer.addWidget(arrow, alignment=Qt.AlignmentFlag.AlignVCenter)
        card.clicked.connect(on_click)
        if into is not None:
            into.addWidget(card)
        elif index is None:
            self.body_layout.addWidget(card)
        else:
            # For callers keeping a live panel in step with changing data
            # (the tracks panel): a row joins its group in place instead
            # of the whole panel being torn down and rebuilt - see
            # PlayerPage._sync_track_rows for why rebuilding is not free.
            self.body_layout.insertWidget(index, card)
        return card

    def add_message(self, text, into=None):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 11pt;"
            f" background: transparent; border: none;")
        (self.body_layout if into is None else into).addWidget(label)
        return label

    def add_stat(self, name, value_text, into=None):
        """One "Peers 17" pair - the label small and muted above nothing,
        the value beside it in the reading weight. The shape the owner
        sketched for the connection panel: three of these on one row,
        no boxes and no chrome around them."""
        block = QWidget()
        block.setStyleSheet("background: transparent; border: none;")
        row = QHBoxLayout(block)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        title = QLabel(name)
        title.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 10.5pt;"
            f" background: transparent; border: none;")
        row.addWidget(title)
        value = QLabel(value_text)
        value.setStyleSheet(
            f"color: {theme.TEXT}; font-size: 11.5pt; font-weight: 700;"
            f" background: transparent; border: none;")
        row.addWidget(value)
        (self.body_layout if into is None else into).addWidget(block)
        return value.setText

    def add_stepper(self, name, value_text, on_left, on_right, step_text="",
                    into=None, on_typed=None, signed=True, chevrons=False):
        """A stepper as the owner sketched it: the name small above, then
        a full-width row of − button, the value centred between them,
        + button.

        `step_text` puts the amount on the buttons themselves ("-0.1" /
        "+0.1"), the owner's ask - a bare +/- said which way but not by
        how much, and the delay button in particular moves in tenths
        where the font one moves in twos.

        Two lines rather than the old single row with the name on the
        left: at the panel's width that layout crowded the value column
        to 84px, and the round buttons read better with the whole row to
        themselves.

        Returns a setter for the value text, so the caller nudges the
        number and hands the new one back without rebuilding the panel
        (which would scroll the subtitle list back to the top under the
        finger that is repeatedly pressing one button)."""
        block = QWidget()
        block.setStyleSheet("background: transparent; border: none;")
        column = QVBoxLayout(block)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)

        title = QLabel(name)
        title.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 10pt;"
            f" background: transparent; border: none;")
        column.addWidget(title)

        row = QHBoxLayout()
        row.setSpacing(8)
        # `chevrons` for a row that steps through a list rather than a
        # number - the Font row - drawn ‹ › instead of − +.
        minus = self._stepper_button(
            f"{GLYPH_MINUS}{step_text}" if step_text else GLYPH_MINUS,
            f"Less {name.lower()}", wide=bool(step_text),
            chevron="left" if chevrons else None)
        minus.clicked.connect(on_left)
        row.addWidget(minus)

        # **Typed as well as stepped.** The owner's ask, 1 September
        # 2026: "make the delay, font size, vertical pos for the
        # subtitles values can be changed by typing ... also, and keep
        # the buttons". So this is the same centred number it always was,
        # in a field - the two round buttons are untouched.
        #
        # "only accepts numbers, no alphabets no symbols no special
        # characters": the validator below refuses every one of those.
        # It does allow a leading minus and a single decimal point on the
        # rows that need them, because a delay of -0.5s and a position
        # offset of -12 are numbers the panel has always been able to
        # hold - a field that could not express them would take function
        # away rather than add it.
        value = QLineEdit(value_text)
        value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        value.setFrame(False)
        pattern = r"-?\d*\.?\d*" if signed else r"\d*\.?\d*"
        value.setValidator(QRegularExpressionValidator(
            QRegularExpression(f"^{pattern}$"), value))
        # Lighter than the panel and framed, so it reads as a field that
        # takes typing - the owner, 7 September 2026: "make the text
        # entry box a lighter colour than the window's colour".
        value.setStyleSheet(
            f"QLineEdit {{ color: {theme.TEXT}; font-size: 12pt; font-weight: 700;"
            f" background: {theme.INPUT_BG}; border: 1px solid {theme.BORDER};"
            f" border-radius: 6px; padding: 2px 6px;"
            f" selection-background-color: {theme.ACCENT}; }}"
            f"QLineEdit:focus {{ border: 1px solid {theme.ACCENT}; }}")
        if on_typed is None:
            value.setReadOnly(True)
        else:
            # The unit ("s", "%") is dropped while the field has the
            # caret and put back when it loses it, so the validator never
            # has to allow a letter to keep the display honest.
            def _focus_in(event, box=value):
                QLineEdit.focusInEvent(box, event)
                box.setText(_bare_number(box.text()))
                box.selectAll()

            def _commit(box=value, handler=on_typed):
                text = _bare_number(box.text())
                try:
                    handler(float(text))
                except (TypeError, ValueError):
                    pass          # left mid-edit or empty - keep the old

            def _focus_out(event, box=value):
                QLineEdit.focusOutEvent(box, event)
                _commit(box)

            value.focusInEvent = _focus_in
            value.focusOutEvent = _focus_out
            value.returnPressed.connect(lambda box=value: box.clearFocus())
        # The value takes the whole middle, so the two buttons sit at the
        # row's ends and never move as the number changes width.
        row.addWidget(value, stretch=1)

        plus = self._stepper_button(
            f"{GLYPH_PLUS}{step_text}" if step_text else GLYPH_PLUS,
            f"More {name.lower()}", wide=bool(step_text),
            chevron="right" if chevrons else None)
        plus.clicked.connect(on_right)
        row.addWidget(plus)
        column.addLayout(row)

        # `is None`, not truthiness - an empty QVBoxLayout is falsy (see
        # add_group).
        (self.footer_layout if into is None else into).addWidget(block)
        return value.setText

    @staticmethod
    def _stepper_button(glyph, tooltip, wide=False, chevron=None):
        """A round, clearly-tappable stepper button - circular because
        that is the owner's sketch, and because a disc reads as "tap me"
        where a square reads as a key. `wide` is the pill variant for a
        button carrying the step amount ("-0.1"), which cannot fit a
        36px disc; the smaller font is for the same reason."""
        button = _ChevronButton(chevron) if chevron else QPushButton(glyph)
        button.setToolTip(tooltip)
        use_hover_cursor(button)
        button.setFixedSize(64 if wide else 36, 36)
        # Hold to repeat. Delay moves in tenths of a second, so a release
        # out of sync by five seconds was fifty separate clicks - which
        # is what "sub-delay has no effect" actually was on the owner's
        # Bleach subtitle. At 120ms a held button covers 0.8s of delay
        # per second held, and 350ms before the first repeat is long
        # enough that a single deliberate tap stays a single step.
        button.setAutoRepeat(True)
        button.setAutoRepeatDelay(STEPPER_REPEAT_DELAY_MS)
        button.setAutoRepeatInterval(STEPPER_REPEAT_MS)
        button.setStyleSheet(
            # padding:0 - see PlayPauseButton; the app-wide 8px 16px padding
            # would otherwise clip a glyph on a button this small.
            f"QPushButton {{ background: transparent; color: {theme.TEXT};"
            f" border: 1px solid {theme.rgba(theme.TEXT, 60)}; padding: 0px;"
            f" font-size: {'11pt' if wide else '15pt'};"
            # A rounded square, the 36px key too - it was a circle until
            # the owner, 29 October 2026: "change any circle button in the app ... into square rounded edges".
            f" font-weight: 700; border-radius: {theme.RADIUS_SM}px; }}"
            # The season arrows' hover (_season_arrow): white, black ink.
            f"QPushButton:hover {{ background: {theme.ACCENT_HOVER};"
            f" color: {theme.ON_ACCENT}; border: 1px solid {theme.ACCENT_HOVER}; }}"
            f"QPushButton:pressed {{ background: {theme.rgba(theme.ACCENT_HOVER, 200)};"
            f" color: {theme.ON_ACCENT}; }}")
        use_hover_cursor(button)
        return button

    def finish(self):
        self.body_layout.addStretch(1)


# ---------------------------------------------------------------------


class _KeyRelay(QObject):
    """Send the keyboard to the player, wherever focus actually is.

    **The player is not one window.** mpv renders into a native child
    (`VideoSurface`), and the bars over it are native children too
    (`_make_native`) - on Windows a native child takes the keyboard when
    it is clicked, and Qt then delivers the key to *that* widget, not to
    the page. So Space did nothing after a click on the control bar, and
    a media key never reached the page at all. Raising or re-focusing
    the page on every click was tried in this file's history and fights
    the click it is answering.

    An application filter is the one place that sees the key whatever
    holds focus. It deliberately does **not** take keys away from
    anything being typed into - the episode filter and the subtitle
    search are QLineEdits inside the player, and "P" belongs to them
    while they have the caret - nor while a modal dialog is up."""

    def __init__(self, page):
        super().__init__(page)
        self._page = page

    @staticmethod
    def _is_typing(widget) -> bool:
        while widget is not None:
            if isinstance(widget, (QLineEdit, QComboBox)):
                return True
            widget = widget.parentWidget()
        return False

    def eventFilter(self, obj, event):
        kind = event.type()
        # Space's release too: holding it plays at 2x until the key comes
        # up (player_top_bar_live_patch, _space_pressed), and that release
        # lands on whatever native child holds the keyboard, as the press
        # does. Only Space - no other key here acts on its release.
        release = (kind == QEvent.Type.KeyRelease
                   and event.key() == Qt.Key.Key_Space)
        if kind != QEvent.Type.KeyPress and not release:
            return False
        page = self._page
        try:
            if page is None or not page.isVisible() or page._closing:
                return False
        except RuntimeError:
            return False        # the page went away under a queued key
        app = QApplication.instance()
        if app is not None and app.activeModalWidget() is not None:
            return False
        if self._is_typing(QApplication.focusWidget()):
            return False
        if release:
            page.keyReleaseEvent(event)
            return True
        page.keyPressEvent(event)
        return event.isAccepted()


_SUB_FOLDERS = set()        # this run's, for drop_subtitle_folders


def drop_subtitle_folders():
    """At exit: the folder of a player still open goes with it."""
    for folder in list(_SUB_FOLDERS):
        shutil.rmtree(folder, ignore_errors=True)


def _sweep_subtitle_folders():
    """The player's subtitle folders an earlier run left behind: one goes with
    its page, so an app that was ended with the player open leaves it. Only
    those a day old, since a second Atomic may be playing."""
    try:
        for folder in Path(tempfile.gettempdir()).glob("atomic-subs-*"):
            if time.time() - folder.stat().st_mtime > 86400:
                shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        pass


class PlayerPage(GlassPage):
    """The player, as a page covering the whole window.

    A page rather than a second top-level window: full screen, the dark
    title bar, the window's own geometry memory and Escape handling all
    already exist on the main window, and a separate window would need
    its own copy of each. It covers the sidebar as well as the content
    area - a 240px navigation column beside a video is not what anyone
    watching wants, and it makes the full-screen toggle a no-op on
    layout rather than a reparent (which would destroy and recreate the
    native window mpv is rendering into)."""

    # Emitted once, from close_player - what lets the page that opened
    # this refresh its cards the moment the player goes away, instead of
    # waiting for the next page visit or a Sync click.
    closed = Signal()

    def __init__(self, parent, entry, season=None, episode=None,
                 streams=None, on_close=None):
        super().__init__(parent=parent)
        self.entry = entry
        self.on_close = on_close
        self._window = parent.window() if parent is not None else None
        self._closing = False
        self._run = 0
        # **What each step of an open costs, written once when the
        # picture arrives.** His report, 11 September 2026: "when I play
        # any video from the resume button in the main page cards, the
        # screen shows some freezed screen from inside the player for
        # ~1sec then it shows the real player page." It does not
        # reproduce here, and the surfaces involved are native child
        # windows over a running video - the kind of thing a screen rig
        # on this machine measures differently from his
        # (.claude/rules/testing.md: where a screen number moves on its
        # own, instrument instead). So the page marks its own milestones
        # and `player open:` names which one took the second.
        self._open_marks = [("start", time.monotonic())]

        # **Cinemeta's list from disk before anything is decided.** The
        # owner, 6 September 2026, twice: "Reacher still shows S01E09".
        # Not the Next button that time: a resume after the season's
        # last episode. _starting_episode ran here with the map still
        # None, took the guess of DEFAULT_SEASON_EPISODES, asked for
        # E09, and when the map arrived _apply_meta_bounds clamped it
        # back to E08 - never forward. The details page has usually
        # written the file already; reading it costs milliseconds.
        self._meta_aired = self._aired_from_disk()
        self._rolled_from = None
        # Set before _starting_episode, which is what raises it: the
        # resume wants an episode nothing yet proves exists, so the
        # start waits for the map instead of guessing (see below).
        self._start_waiting_for_map = False
        self.season, self.episode = self._starting_episode(season, episode)
        self._given_streams = list(streams) if streams else None

        self.handle = None
        self._streams = []
        self._resumed_release_first = False
        self._stream_index = 0
        # Whether _streams is the list playback is already running
        # against. Once it is, later batches from the same lookup may
        # only *add* to it - see _merge_streams for why replacing it
        # would move _stream_index and _dead_sources under themselves.
        self._streams_started = False
        # Set here as well as in _load_into_mpv: mpv's property callbacks
        # start arriving the moment the instance exists, which is before
        # any file is loaded, and reading these from there would be an
        # AttributeError on mpv's own thread - where it kills the event
        # thread silently and the UI then waits forever.
        self._awaiting_first_frame = False
        # A seek asked for before the picture existed, held until it
        # does - see _seek_absolute.
        self._pending_start_seek = None
        self._buffering_percent = 0
        # The in-between pictures while they are being made - see _fit_motion.
        self._motion = None
        self._motion_why = None
        self._motion_shift = 0.0
        # What the presentation has been doing - see _watch_cadence.
        self._cadence_fps = 0.0
        self._cadence_bad = 0
        self._cadence_switched = False
        self._cadence_frames_lost = (0, 0)
        # How far the picture is from its sound - see _watch_runaway.
        self._runaway_gap = 0.0
        self._runaway_bad = 0
        self._sync_probe = None
        self._sync_probe_at = 0.0
        # Sources already proven dead this session, so _try_next_source
        # cannot loop back onto one it has just rejected.
        self._dead_sources = set()
        self._subtitles = []
        # Subtitle files browsed to by hand ("Add Subtitle File..."),
        # in the order they were added. Held apart from `_subtitles`
        # because _on_subtitles replaces that list on every search
        # batch, and his own pick must outlive a source answering late.
        self._file_subs = []
        # Where the file picker opens next time. Per session, not saved:
        # a subtitle usually sits beside the last one that was fetched.
        self._last_sub_folder = ""
        # The subtitle file mpv was given, kept so a reload can re-add
        # it (see _reapply_subtitle).
        self._loaded_sub = None
        self._subtitle_label = "Off"
        # Whether this episode's remembered subtitle has been dealt with
        # - applied, ruled out, or overtaken by a pick the user made.
        # See _auto_apply_subtitle.
        self._sub_auto_done = False
        # Whether this episode's subtitle search has been fired - see
        # _ensure_subtitle_search for when that is allowed to happen.
        self._subs_search_started = False
        # And whether it has reported its *last* batch - the flag
        # _match_subtitle_choice reads before it will accept a source
        # other than the remembered one.
        self._subs_search_done = False
        # Rows an automatic pick has already tried and failed on, so the
        # retry in _on_failed walks forward instead of round in a circle.
        self._sub_auto_failed = set()
        # The url of an automatic pick still in flight - "" for a hand
        # pick, which is never retried behind the user's back.
        self._sub_auto_url = ""
        self._reset_sub_fit()
        # The pick currently in flight, held until mpv confirms it loaded
        # so that only a subtitle that actually worked is remembered.
        self._pending_sub_choice = None
        # The sticky toast a subtitle pick raises, held until that pick
        # finishes - see _pick_subtitle.
        self._sub_toast = None
        self._sub_delay = 0.0
        # Said once per player, not once per nudge - see _apply_sub_delay.
        self._delay_warned = False
        # Subtitle sync (helpers/sub_sync): which pick a measurement
        # belongs to, whether this pick keeps a delay he set for it
        # before, and how many times he has touched the delay - a
        # measurement that lands after a touch of his is not applied.
        self._sync_token = 0
        self._sync_skip = False
        self._delay_edits = 0
        # The delay the sync last set, while it is still the one showing:
        # it belongs to the subtitle it was measured for (_drop_sync_delay).
        self._sync_set_delay = None
        self._sub_size = SUB_SIZE_DEFAULT
        # The Font row's family, "" for Default - Settings, not the
        # episode record (see app_settings.get_subtitle_font).
        try:
            self._sub_font = app_settings.get_subtitle_font()
        except Exception:
            self._sub_font = ""
        # None, not SUB_POS_CLEAR: the first _set_sub_position must reach
        # mpv even if it asks for what mpv's default already is.
        self._sub_pos = None
        # Where the player wants the line, and the owner's own nudge on
        # top of it - see _apply_sub_position.
        self._sub_pos_base = SUB_POS_CLEAR
        self._sub_pos_offset = 0
        # id(widget) -> (hwnd, alpha) already applied. See _veil.
        self._veiled = {}
        self._tracks = []
        self._duration = 0.0
        self._position = 0.0
        self._paused = False
        self._volume = 100
        self._muted = False
        self._speed = 1.0
        self._marked_watched = False
        # See LETTERBOX_FILL_MAX / _fit_letterbox. None, not 0: the mpv
        # process is pre-started and reused, so the last film's panscan may
        # still be set, and the first check must write it either way.
        self._panscan = None
        # One embedded-Arabic auto-select per episode - see
        # _auto_select_arabic_track.
        self._arabic_track_done = False
        self._remembered_track_done = False
        self._playing_path = ""
        self._embedded_subs_for = None
        self._embedded_subs = []
        self._panel = None
        # What the download panel is currently set to. Held on the page,
        # not in the panel: the panel is rebuilt from scratch on every
        # pick (the same pattern the subtitle panel uses), so anything
        # kept in it would be thrown away by the first choice made.
        # `None` quality means "best available", which is also what an
        # empty stream list has to fall back to.
        self._dl_scope = "episode"
        self._dl_quality = None
        self._dl_quality_set = False
        self._dl_subtitle = None
        # Which audio the queued release should carry - "jp" (original)
        # or "en" (dub) - a soft preference over release names, see
        # downloads._order_by_audio.
        #
        # **Defaulted from the medium, not fixed at Japanese** (the
        # owner's ask, 22 August 2026): anime in Japanese, films and
        # series in English. It was hardcoded "jp", so queueing an
        # episode of a live-action series quietly asked the download
        # ranker to prefer a Japanese track that does not exist. Same
        # answer the *player* opens on, from the same function, so the
        # download and the playback cannot disagree about a title.
        self._anime_hint = None       # Cinemeta's verdict, once it answers
        # **"orig" for everything, 28 August 2026** - it used to be "jp"
        # for anime and "en" for everything else, and that second half
        # was wrong in a way that only showed once the label stopped
        # saying "Japanese": "en" asks the ranker to *prefer a
        # dub-tagged release*, which for an English-original series
        # floats the handful of releases that announce a dub above the
        # ordinary ones. "orig" is the same preference anime always had
        # (prefer the untagged release) and is what "the original audio"
        # means for every language. See downloads._split_by_audio, which
        # treats "orig" and the old "jp" identically.
        self._dl_audio = "orig"
        self._dl_folder = None
        self._temp_dir = None
        self._sub_texts = {}        # path -> text, see _drop_sub_file
        self._sub_file_lock = threading.Lock()
        # Where the seat playback still owes is, from the moment a file
        # is loaded until the picture actually gets there. It exists
        # because "Resumed From 9:23" used to be said at *load* time,
        # over a black screen, 10-30s before the picture arrived (the
        # owner's report); the arrival is announced when it has happened
        # now, and the wait is narrated in the meantime. See
        # _load_into_mpv and _on_property.
        self._resume_target = None
        # When that seat stops being promised - see SEAT_GIVE_UP_S.
        self._seat_deadline = None
        # mpv's first time-pos report after an at-seat open - the seek
        # target echoed back, not a decoded frame. See _on_property.
        self._seat_reported = None
        # Whether mpv is currently playing the file this page last asked
        # for. False from the moment a load is issued until the observed
        # `path` property reports the new url. This is the gate that
        # keeps the property stream honest across a load: mpv keeps
        # emitting the *outgoing* file's time-pos for a few frames after
        # loadfile is issued, and those stale events used to be read as
        # the new source's first frame - which on a source switch
        # satisfied the seat's landed check with the *old* position, so
        # the seek into the new file was never re-issued and "Skipping
        # to X:XX" described a journey nothing was making (the owner's
        # report, 22 August 2026). Ordering makes the gate sound: mpv
        # delivers property changes in emission order through one queued
        # signal, so once `path` names the new file, every later
        # time-pos is genuinely its.
        self._file_ready = False
        self._loading_url = None
        # The one sticky toast the player uses to narrate work that
        # happens over a live picture. Nothing else can: the loading
        # backdrop refuses to cover a running picture and the startup
        # gauge has already stopped. See _say_working.
        self._work_toast = None
        # And the same box just after it has said its last word, while it
        # is still readable - so the next thing to say re-reads it rather
        # than stacking a second toast in the same corner.
        self._spent_toast = None
        # Whether this file has had its default audio track chosen yet -
        # once per load, so a track the user picks by hand is not
        # overruled by the next track-list mpv emits. See _apply_audio_default.
        self._audio_default_done = False
        # Whether the wordless loading state is up (backdrop + pulsing
        # logo, no status box) - _status_visible alone can no longer
        # answer "is the loading screen showing" (see _show_loading).
        self._loading_visible = False
        self._episode_bar = None
        self._episode_rows = {}
        # Which season the episode panel is showing. Starts on the one
        # being played, but the ‹ › arrows move it independently so the
        # user can browse another season without the player leaving this
        # one until they actually pick an episode.
        self._panel_season = self.season
        # The resolution panel is a two-level drill-down: None shows the
        # resolution list, a quality string shows the sources at it.
        self._streams_view = None
        # Click-to-pause state, filled in by _poll_mouse. The press
        # position is kept so a drag can be told from a click.
        self._mouse_down = False
        self._press_pos = None
        self._press_on_video = False
        # Mouse buttons 4 and 5 (28 August 2026). `_side_down` is the
        # held/not-held edge for each, since GetAsyncKeyState is polled;
        # `_side_back` is the one step go_back last took, which is the
        # only thing go_forward can put back - see both methods.
        self._side_down = {}
        self._side_back = None
        # Double-click-to-fullscreen state. The pause state at the first
        # click is remembered so the second click can put it back exactly
        # (toggling it a second time would race mpv's still-in-flight
        # pause callback and could land on the wrong state).
        self._last_click_time = 0.0
        self._pause_before_click = False
        # Where the last click landed, so the next one can be told from a
        # double-click by distance as well as by time - see
        # DOUBLE_CLICK_PX.
        self._last_click_pos = None

        self._bridge = _MpvBridge()
        self._bridge.prop.connect(self._on_property)
        self._bridge.ended.connect(self._on_ended)
        self._bridge.loaded.connect(self._on_file_loaded)
        self._bridge.host_lost.connect(self._on_host_lost)
        # The run whose lost video process was already reloaded once -
        # see _on_host_lost.
        self._host_recovered_run = None
        self._work = _WorkBridge()
        self._work.streams_ready.connect(self._on_streams)
        self._work.subs_ready.connect(self._on_subtitles)
        self._work.skips_ready.connect(self._on_skips)
        self._work.opening_widened.connect(self._on_opening_widened)
        self._work.chapters_shifted.connect(self._on_chapters_shifted)
        self._work.song_found.connect(self._on_song_found)
        self._work.song_heard.connect(self._on_song_heard)
        self._work.sub_file_ready.connect(self._on_subtitle_file)
        self._work.logo_ready.connect(self._on_logo)
        self._work.meta_ready.connect(self._on_meta)
        self._work.meta_facts.connect(self._on_meta_facts)
        self._work.ratings_ready.connect(self._on_episode_ratings)
        self._work.imdb_index_ready.connect(self._on_imdb_index_ready)
        self._work.stream_prepared.connect(self._on_stream_prepared)
        self._work.failed.connect(self._on_failed)
        # Its own slot, not _on_failed: a note is a *step* of the
        # subtitle job, and it belongs in the sticky toast that job is
        # already holding rather than in a 2s box of its own that fades
        # while the translator is still working (see _pick_subtitle).
        self._work.note.connect(self._on_sub_note)
        self._work.sub_page.connect(self._on_sub_page)
        self._work.sub_arrived.connect(self._on_sub_arrived)
        self._sub_page_token = 0
        self._sub_page_owed = None      # see _open_owed_page
        self._work.sub_synced.connect(self._on_sub_synced)
        self._work.sub_fit.connect(self._on_sub_fit)

        # Cinemeta's real season/episode map, once it arrives: what the
        # season list, the prev/next bounds and the wrong-episode guard
        # answer from instead of guessing off latest_available. None
        # until then - the guesses below hold the fort for the first
        # half-second.
        self._meta_aired = getattr(self, "_meta_aired", None)   # seeded above
        self._meta_videos = None      # Cinemeta's raw rows, for the list
        # The episode panel's rating column. Cinemeta rates western live
        # action and almost none of the anime watched here (0 of 89 on
        # Attack on Titan, measured in helpers/ratings), so a season it
        # has not rated is fetched from TMDB once and remembered for as
        # long as the player is open - the details page this was opened
        # from has usually paid for it already, and that cache is on
        # disk, so the common case is no request at all.
        self._tmdb_ratings = {}
        self._tmdb_ratings_key = None
        self._tmdb_ratings_asked = set()
        # Whether Cinemeta has answered at all this run - with or without
        # an episode list. Read by _change_episode: a season end that is
        # unknown because the answer has not landed is waited for; one
        # that is unknown because Cinemeta has no list falls back to the
        # guesses.
        self._meta_answered = False
        # None until Cinemeta has answered; then whether stremio.looks_anime
        # says this title is anime. Read by _audio_language_preference.
        self._anime_hint = None
        # Whether the next episode's sources have been prefetched into
        # streams' cache for this episode's run.
        self._prefetched = False
        # And the next episode's actual *release*, warmed once near the
        # end of this one - see _maybe_prewarm_next. `_prewarmed` is
        # every hash this page has warmed, so close_player can give them
        # all back.
        self._prewarm_hash = None
        self._prewarm_asked = False
        # The metadata-only half of the next-episode warm, which
        # runs on its own (earlier) condition - see
        # _maybe_prewarm_next.
        self._meta_prewarm_asked = False
        self._prewarm_checked = 0.0
        self._prewarmed = set()
        # Skip intervals for this episode: [{"type","start","end",...}].
        # Filled from mpv's own chapters the moment a file loads, and
        # again from AniSkip when that answers. See _refresh_skip_button.
        self._skips = []
        self._story_chapters = []
        self._chapter_spans = []
        # Which file the skip checks belong to; a worker of the last one's
        # answers to a number that has moved. See _forget_skips.
        self._skip_run = 0
        # A resolution the user pinned by hand (see _switch_stream). It
        # holds for the whole episode now, not just until the pick loads.
        self._requested_quality = None
        self._quality_given_up = False
        # What the skip button is currently offering, so a press knows
        # where to seek and the button is not rebuilt every tick.
        self._skip_offer = None
        # Whether this episode has already been asked about.
        self._skips_asked = False
        # Whether the crowd lookup has reported for this episode - see
        # _current_skip, which holds a 0:00 chapter opening until it has.
        self._skips_answered = False

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        # See _KeyRelay: the keys have to arrive even when a native child
        # of this page holds the keyboard.
        self._key_relay = _KeyRelay(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._key_relay)

        self.surface = VideoSurface(self)
        self._build_top_bar()
        self._build_controls()
        self._build_episode_bar()
        # The loading frame: the title's still from TMDB with its logo
        # filling over it as the buffer grows. Both live on one native
        # window - see StartupBackdrop for why the logo cannot simply be
        # a child of this page - and both are silently absent for a title
        # TMDB has nothing for, which is why the status box below still
        # carries the whole message on its own.
        self.backdrop = StartupBackdrop(self)
        self.backdrop.hide()
        # Its show and hide re-alpha the windows over it - see
        # _over_loading_frame.
        self.backdrop.installEventFilter(self)
        self.logo = self.backdrop.logo
        self.logo.hide()

        # Native, for the reason .claude/rules/ui.md states plainly: mpv
        # renders into a native child window, and on Windows a native
        # child paints above every non-native sibling whatever raise_()
        # was told. A plain QPushButton here would be drawn every frame
        # and never once be visible - which is exactly what happened to
        # the loading logo before StartupBackdrop existed.
        self.skip_btn = SkipOfferButton(self)
        _make_native(self.skip_btn)
        self.skip_btn.setFixedSize(*SKIP_BUTTON_SIZE)
        self.skip_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Solid - the owner, 24 August 2026: "make them solid, not
        # transparent at all". The face is painted; see SkipOfferButton.
        self.skip_btn.clicked.connect(self._take_skip_offer)
        self.skip_btn.hide()
        use_hover_cursor(self.skip_btn)

        self.status = QLabel("", self)
        _make_native(self.status)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)
        # The same near-black veil the control bar sits under, blended
        # by DWM alpha in _show_status. This was colour-keyed to bare
        # words for a while, and the key is what the owner's screenshot
        # caught failing: on his display the keyed background rendered
        # as a solid black box around the text instead of vanishing
        # (LWA_COLORKEY is unreliable under HDR/some scaling paths,
        # and its failure mode is exactly a black slab). Uniform alpha
        # has no such mode - it can only ever be a soft veil.
        self.status.setStyleSheet(
            f"background: {theme.BG}; color: {theme.TEXT};"
            f" padding: 10px 16px; font-size: 13.5pt; font-weight: 600;")
        self.status.hide()

        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.timeout.connect(self._hide_controls)
        # The loading frame's grace timer - see _show_loading_soon.
        self._pending_loading_text = ""
        self._loading_delay = QTimer(self)
        self._loading_delay.setSingleShot(True)
        self._loading_delay.setInterval(LOADING_FLASH_GUARD_MS)
        self._loading_delay.timeout.connect(self._pending_loading_show)
        # The same frame, for a stall in the middle of a running picture
        # - see _begin_buffer_frame.
        self._buffer_frame_up = False
        self._buffer_delay = QTimer(self)
        self._buffer_delay.setSingleShot(True)
        self._buffer_delay.setInterval(BUFFER_FRAME_GUARD_MS)
        self._buffer_delay.timeout.connect(self._show_buffer_frame)
        # The startup gauge (see _update_startup_status). The fraction
        # only ever rises within one wait - the race can swap which
        # torrent is being read, and a gauge stepping backwards reads as
        # breakage - and the ticker is what keeps it moving between real
        # readings, because those were measured to arrive twice in 14.7s.
        self._startup_fraction = 0.0
        self._startup_text = ""
        # See _update_startup_status: how long the measured target has
        # been standing still, which is what decides whether the silent
        # logo is still an honest answer.
        self._startup_last_target = 0.0
        self._startup_last_move = time.monotonic()
        self._startup_ticker = QTimer(self)
        self._startup_ticker.setInterval(STARTUP_TICK_MS)
        self._startup_ticker.timeout.connect(self._startup_tick)
        # When a panel last opened, closed or rebuilt - what the click
        # poll holds off for (see _click_toggle / PANEL_CLICK_GUARD_S).
        self._panel_guard = 0.0
        # Which press that hold-off is *about*. Every press the poll sees
        # gets the next number; a panel change records the press it
        # belongs to, and only that one press is swallowed. See
        # _guard_click - a plain stopwatch could not tell the press that
        # opened a panel from the next one meant to close it.
        self._press_seq = 0
        self._guarded_press = -1
        self._pointer_timer = QTimer(self)
        self._pointer_timer.timeout.connect(self._poll_pointer)
        self._last_pointer = QCursor.pos()
        self._mouse_timer = QTimer(self)
        self._mouse_timer.timeout.connect(self._poll_mouse)
        self._save_timer = QTimer(self)
        self._save_timer.timeout.connect(self._save_position)
        # The seat watchdog - its own timer rather than a check inside
        # the time-pos handler, because the case it exists for is
        # exactly the one where time-pos events stop arriving (mpv
        # parked buffering at an offset whose data never comes).
        self._seat_timer = QTimer(self)
        self._seat_timer.setInterval(1000)
        self._seat_timer.timeout.connect(self._seat_tick)
        # What of a torrent's file is on disk ahead of the playhead -
        # the seek strip's light band (see _refresh_disk_reach). Its own
        # tick, because the swarm fills the disk whether or not mpv is
        # sending time-pos events.
        self._disk_reach_s = 0.0
        self._engine_hash = ""
        self._playing_source = ""
        self._reach_timer = QTimer(self)
        self._reach_timer.setInterval(DISK_REACH_POLL_MS)
        self._reach_timer.timeout.connect(self._refresh_disk_reach)
        self._reach_timer.start()

        if parent is not None:
            parent.installEventFilter(self)
            self.setGeometry(parent.rect())

        # The real episode map, asked for once per page. It usually
        # lands inside half a second - well before the stream lookup -
        # which is what lets _apply_meta_bounds catch a request for an
        # episode that does not exist before anything wrong plays.
        # For a film as well now: the same record says whether the title
        # is anime, which is what decides the audio language (the owner's
        # "the KNY Infinity Castle movie was playing in Spanish").
        if self.episode or self.entry.get("imdb_id"):
            self._spawn(self._fetch_meta_worker)

        # **The loading frame, and why it is built in two halves.** The
        # owner, 12 September 2026, with a picture: "when I play any
        # episode this shows for < 1 sec then enters the vid player" -
        # the app's own sidebar and search bar, the page area blank, and
        # the player's seek strip already drawn across the bottom of it.
        # The 11 September report ("some freezed screen from inside the
        # player") is the same frame.
        #
        # Measured on the build he photographed, a copy of his data, the
        # screen sampled at 60Hz through a resume from a Home card: the
        # press, 287ms with nothing on screen changing at all, then the
        # page as a *flat* ground with its two bars and no backdrop and
        # no logo, and only at +502ms the real loading frame. This page
        # is a native window (its video surface, its backdrop and its
        # bars are native, and Qt promotes every ancestor of a native
        # child), so between `show()` and its first paint its HWND
        # carries no pixels of its own and what shows through is
        # whatever was underneath - while the bars, layered native
        # children, compose themselves at once. That is his picture
        # exactly, and it lasted until `_start` - a `singleShot(0)`,
        # therefore one event-loop turn *after* open_player had shown
        # the page - put the loading frame up.
        #
        # The artwork is read here because it is cheap and must be in
        # hand before the first paint; the frame itself is composed by
        # `reveal_loading_frame()`, which open_player calls in the same
        # call as `show()`. Composing it *here*, with the page still
        # hidden, was the first cut and he measured the cost from the
        # other side - "now there is a delay when I click to start the
        # ep it takes ~1.5 sec": the first `_show_loading` of a page is
        # **~450ms while the page is hidden and 2-4ms once it is
        # shown**, every open, not once per session. It is not the
        # artwork (the same 391ms with the picture set after the call)
        # and not Python (the statements inside `_layout_overlays` sum
        # to 1ms under cProfile) - it is Qt realising this page's native
        # children against a parent that is not on screen.
        #
        # What keeps his picture from coming back is the bars: held down
        # until the frame is composed, so the only thing the exposed
        # milliseconds can show is the page he pressed on, unchanged.
        #
        # Measured on the frozen build after, two opens, a copy of his
        # data, the same 60Hz sampling: the press, ~340ms of the page he
        # pressed on, **one 16-18ms frame** with the page area blank and
        # no player chrome in it, the whole loading screen at +353ms and
        # the bars at +373ms. Against the build he photographed - bare
        # player at +287ms standing 215ms, complete at +502ms.
        self._prime_artwork()
        # Not `_mpv_only_strip`'s business and not a style choice: these
        # two are native children that compose themselves the moment the
        # page is mapped, which is before anything has painted a ground
        # under them. `reveal_loading_frame` brings them up a few
        # milliseconds later, with the backdrop already behind them.
        self.top_bar.hide()
        self.controls.hide()
        self._mark_open("page built")
        QTimer.singleShot(0, self._start)

    def _prime_artwork(self):
        """This title's backdrop and logo from disk, before the page is
        shown - so the first frame can be the whole loading screen.

        `artwork.deliver` cannot serve this: it answers on a worker
        thread a couple of hundred milliseconds later, which is the gap
        being closed. `artwork.cached` is three `stat()` calls (0.05ms
        measured) plus the decode (2.5ms for the w780 copy, 37ms for the
        full-resolution original) and answers for any title this machine
        has already drawn - a card, the details page, a previous episode.
        A title it has nothing for shows the flat ground it always
        showed, and `_on_logo` fills it in when the fetch lands, exactly
        as before.

        Never raises: a page that cannot prime its artwork must still
        open."""
        try:
            backdrop, logo = artwork.cached(self.entry)
            if backdrop:
                self.backdrop.set_backdrop(backdrop)
            if logo:
                self.logo.set_logo(logo)
        except Exception:
            logs.exception("the player's artwork could not be read")

    def reveal_loading_frame(self):
        """Compose and paint the loading screen, in open_player's own
        call, immediately after `show()`.

        The order is the whole point: the frame is composed while the
        page is already on screen (2-4ms; ~450ms if this runs while it
        is hidden - see the note in `__init__`), painted synchronously
        so it reaches the screen in this call rather than in the next
        event-loop turn, and only then are the bars allowed up. Until
        that last line the page he pressed on is what is on screen,
        whole - never a bar of the player over it.

        Wordless, for the reason `_start` gives: with text
        `_show_loading` takes the `_show_status` branch, which is a
        centred box over an otherwise bare page.

        Never raises: a frame that cannot be composed must not stop the
        episode."""
        try:
            self._show_loading("")
            # Painted now, not when the event loop next gets a turn.
            # The backdrop is told separately because it is a native
            # child with its own surface - the same reason `_start`
            # repaints it.
            self.repaint()
            self.backdrop.repaint()
            self._wake_controls()
        except Exception:
            logs.exception("the player's first frame could not be composed")

    # ---- setup -------------------------------------------------------
    def _starting_episode(self, season, episode):
        """What to play when the caller did not say.

        Next episode rather than the stored one, but only when the
        stored number is confirmed: an unverified number is the tracker's
        *guess* at the latest episode out (see tracker._progress_display),
        and starting one past a guess would skip an episode nobody has
        watched.

        **And clamped to the season's last existing episode.** Someone
        caught up has a stored number equal to the last one released, so
        "next" is an episode that does not exist yet - measured on the
        owner's Bleach entry, progress S04E04 against a season that ends
        at 4, which asked for S04E05. Nothing downstream refuses that:
        the lookup's numbering fallback used to answer with the same
        episode number out of season 1, so pressing play opened a
        completely different season's episode. That substitution is gone
        now, so the same request fails to "no source" instead - which is
        honest but still not playable. Clamping here is what actually
        makes Play work, and `_clamped_from` is how _start says so out
        loud rather than silently playing something else than asked."""
        self._clamped_from = None
        if episode is not None:
            return season, episode
        try:
            from windows import tracker
        except ImportError:                             # pragma: no cover
            return season, episode
        if not tracker.tracks_progress(self.entry.get("type")):
            return None, None
        stored_season, stored_episode = tracker.parse_episode_progress(
            self.entry.get("progress"))
        # **A title with no id is not on the list, so its progress is no
        # tracker's guess: it is History's, which the player itself wrote.**
        # Unverified, it fell to `stored_season, 1` below - the row reading
        # S04E10 and Continue opening S04E01 (3 November 2026).
        if ((self.entry.get("progress_verified") or not self.entry.get("id"))
                and stored_episode):
            season = stored_season or 1
            wanted = stored_episode + 1
            # **Forward only on a known season end** - the rule
            # _change_episode has followed since 6 September 2026, and
            # this is the caller that was missed. _season_episode_count
            # answers DEFAULT_SEASON_EPISODES while nothing but a guess
            # is available, so a resume after a season's last episode
            # asked for an episode that does not exist. Measured 8
            # September 2026 on his Reacher - progress S01E08 verified,
            # latest_available S04E05, and the meta file not yet written
            # on that machine because the details page had never been
            # opened there: the count came back **12**, Continue asked
            # for **S01E09**, and the honest answer to that is "No
            # playable source was found for this episode", which is what
            # he photographed. The same title played from the episode
            # list because opening it writes the map, after which the
            # same press asks for S02E01.
            end = self._known_season_end(season)
            if end is None and not getattr(self, "_meta_answered", False):
                # Hold rather than guess: _begin_episode says so on
                # screen and _on_meta comes back through here with the
                # map in hand. The stored episode is the placeholder
                # because it is the one episode known to exist - nothing
                # is looked up for it.
                self._start_waiting_for_map = True
                return season, stored_episode
            last = max(1, end if end is not None
                       else self._season_episode_count(season))
            if wanted > last:
                # **Into the next season when the map says there is
                # one.** This used to clamp and never roll, on the
                # reasoning that season+1's episode 1 was a guess at what
                # the user meant; the owner said what he meant, 6
                # September 2026: "it is supposed to show S02E01". Only
                # on the real map (read from disk above): a guessed end
                # must not send a resume into a season that may not
                # exist.
                following = (self._next_season_start(season)
                             if getattr(self, "_meta_aired", None) else None)
                if following is not None:
                    self._rolled_from = season
                    return following
                self._clamped_from = wanted
                return season, last
            return season, wanted
        return stored_season or 1, 1

    def _build_top_bar(self):
        # **A DragStrip, not a plain QWidget** - the owner's ask, 27
        # August 2026: "make the window draggable while playing and not
        # in fullscreen mode". The player takes `immersive_host` and
        # covers the whole window, the app's own bar included, so while
        # an episode is up there is nothing on screen left to drag the
        # window by - a press anywhere just hit the player. This bar is
        # the one strip that is always there and is mostly empty, so its
        # gaps move the window; the title and the buttons in it take
        # their own presses and are unaffected. Full screen is excluded
        # inside begin_window_drag, where the same rule already governs
        # the app's bar.
        self.top_bar = window_chrome.DragStrip(self)
        _make_native(self.top_bar)
        # The same faint near-black veil the control bar wears, blended
        # by DWM alpha (_wake_controls). The colour-keyed bare-text
        # treatment that briefly lived here is gone at the owner's ask
        # ("remove the text and the buttons borders - in black now"):
        # his screenshot shows the key *failing* - the keyed background
        # rendering as solid black boxes around the title and buttons.
        # LWA_COLORKEY is unreliable under HDR and some scaling paths,
        # and that is precisely its failure mode; uniform alpha cannot
        # fail that way, so the veil is what stays.
        self.top_bar.setStyleSheet(f"background: {theme.BG};")
        layout = QHBoxLayout(self.top_bar)
        # 4px above and below, not 6, and 38px buttons rather than the
        # 44px default: the bar is TOPBAR_HEIGHT tall and its tallest
        # child is what sets that, so a thinner bar is these two numbers.
        layout.setContentsMargins(12, 4, 12, 4)
        layout.setSpacing(10)

        # The left edge, and it is deliberately identical to the reader's:
        # the way out, then the list of what else there is to open. Both
        # pages are a full-window take-over reached from a card, so the
        # first two controls answering "how do I get out" and "what else
        # is in this title" in the same place, in the same order, with the
        # same two glyphs is the whole of them reading as one design.
        # A large left arrow now, not the SignOut door (the owner's ask -
        # the same arrow the prev/next episode controls carry), painted
        # rather than set as text, which is what ends the clipped,
        # "scratched" rendering for good (see widgets.GlyphButton; the
        # reader's arrow is the same).
        exit_btn = GlyphButton(ICON_EXIT, "Leave the player (Esc)",
                               size=(38, 38), font_pt=18)
        # The bar's glass hover, not GlyphButton's grey box (see
        # _GLASS_HOVER); it paints its own arrow over whatever QSS fills.
        exit_btn.setStyleSheet(_icon_button_style(18))
        exit_btn.clicked.connect(self.close_player)
        layout.addWidget(exit_btn)
        self.exit_btn = exit_btn

        # Drawn, not the Segoe list glyph (his "it seems old!", 2 October
        # 2026) - drawn_icons.paint_episodes.
        self.episodes_btn = _drawn_button(drawn_icons.paint_episodes, "Episodes",
                                          size=38, icon_px=22)
        self.episodes_btn.clicked.connect(self.toggle_episode_bar)
        self.episodes_btn.setVisible(bool(self.episode))
        layout.addWidget(self.episodes_btn)

        self.title_label = QLabel("")
        # Pure white (the owner's ask), not the palette's warm-tinted
        # TEXT - see theme.TEXT_OVER_MEDIA. The size rides in both
        # places on purpose: QSS font properties win the resolve, so the
        # stylesheet carries size/weight, while NoAntialias - which QSS
        # cannot express and therefore cannot overwrite - rides on the
        # widget font (see _hard_edge_font).
        self.title_label.setFont(_hard_edge_font(13.5, bold=True))
        # The app's display face (Bahnschrift - see app.css --font-serif),
        # semibold so it holds over a bright frame.
        self.title_label.setStyleSheet(
            f"color: {theme.TEXT_OVER_MEDIA}; font-size: 14pt;"
            f' font-family: "Bahnschrift", "Segoe UI";'
            f" font-weight: 600; background: transparent;")
        layout.addWidget(self.title_label)
        self._refresh_title_label()

        # Resolution pill - shows the current resolution and opens the
        # Resolution & Source drill-down. The source-name/buffering text
        # trails it, smaller and muted.
        self.res_pill = _pill_button("AUTO", "Resolution & source")
        self.res_pill.clicked.connect(self._open_streams_root)
        layout.addWidget(self.res_pill)

        # Audio-language pill - the current audio track's language, opens
        # the tracks panel. Hidden until a file with audio tracks loads.
        self.audio_pill = _pill_button("AUDIO", "Audio tracks")
        self.audio_pill.clicked.connect(self._open_tracks_panel)
        self.audio_pill.setVisible(False)
        layout.addWidget(self.audio_pill)

        self.source_label = QLabel("")
        # White like the title (the owner's ask - TEXT_MUTED is a dark
        # muted grey that disappeared into bright frames); smaller size
        # keeps it reading as secondary. Hard-edged for the same reason
        # as the title, size in QSS for the same reason as the title.
        self.source_label.setFont(_hard_edge_font(10.5))
        self.source_label.setStyleSheet(
            f"color: {theme.TEXT_OVER_MEDIA}; font-size: 10.5pt;"
            f" background: transparent;")
        layout.addWidget(self.source_label)
        layout.addStretch(1)

        # Settings is no longer here - it moved to the control bar, where
        # everything else that acts on playback lives. The top bar is now
        # identity only: door, episode list, title, pills.
        #
        # A *second* episode-list button was being built and added here,
        # left behind when settings moved out: it rebound self.episodes_btn
        # to a duplicate, so the bar carried the same control twice and the
        # first copy answered to nothing.
        self.top_bar.installEventFilter(self)

    def _title_parts(self):
        """(the title, "  -  S01E01" or "")."""
        title = self.entry.get("title") or "Playing"
        if self.episode:
            try:
                from windows import tracker
                return title, f"  -  {tracker.format_episode_progress(self.season or 0, self.episode)}"
            except ImportError:                         # pragma: no cover
                pass
        return title, ""

    def _title_text(self):
        return "".join(self._title_parts())

    def _title_font(self):
        """The font the title is drawn in: the stylesheet's (14pt
        Bahnschrift, 600), which is not yet the widget's font before the
        label is first polished - measured with that one, the text came out
        wider than it was cut for."""
        font = QFont(self.title_label.font())
        font.setFamilies(["Bahnschrift", "Segoe UI"])
        font.setPointSizeF(14.0)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _refresh_title_label(self):
        """The title in the room the bar really has, and the season and
        episode always whole.

        A QLabel's minimum is its whole string, so a long episode name
        used to push the resolution and audio pills - the "watching"
        labels - clean off the right of the bar. **Then it was cut at a
        fixed third of the window with the episode at its end** (21
        December 2026, his picture: "I cannot see the full name, nor the ep
        and season numbers!!"): "I Left My A-Rank Party to Help My Former
        Students Reach the Dungeon De..." at 2048px wide, with the bar's
        right half empty and S01E01 behind the ellipsis. Now the room is
        the bar's width less what everything else on it needs (the pills
        and the codec text at their own width, with reserve for a longer
        one), only the title is shortened, and only when it must be.
        Re-run from _layout_overlays and whenever a pill or the codec text
        changes."""
        title, episode = self._title_parts()
        self.title_label.setToolTip(title + episode)
        metrics = QFontMetrics(self._title_font())
        bar = getattr(self, "top_bar", None)
        width = (bar.width() if bar is not None and bar.width() > 0 else self.width())
        layout = bar.layout() if bar is not None else None
        used = 0
        if layout is not None:
            margins = layout.contentsMargins()
            used += margins.left() + margins.right() + layout.spacing() * max(0, layout.count() - 1)
        for name, reserve in (("exit_btn", 0), ("episodes_btn", 0), ("res_pill", 0),
                              ("audio_pill", 0), ("source_label", TITLE_SOURCE_RESERVE)):
            widget = getattr(self, name, None)
            if widget is None or (name != "source_label" and widget.isHidden()):
                continue
            used += max(widget.sizeHint().width(), reserve)
        room = max(TITLE_MIN_WIDTH, width - used - TITLE_SLACK)
        rest = max(0, room - metrics.horizontalAdvance(episode))
        shown = title if metrics.horizontalAdvance(title) <= rest else \
            metrics.elidedText(title, Qt.TextElideMode.ElideRight, rest)
        self.title_label.setText(shown + episode)

    def _build_controls(self):
        self.controls = QWidget(self)
        _make_native(self.controls)
        # A faint full-width veil, not a slab: no border, no rounded
        # corners, near-black fill under a low alpha (see _wake_controls)
        # - the closest a uniformly-blended layered window gets to the
        # soft scrim in the owner's reference picture.
        self.controls.setStyleSheet(f"background: {theme.BG};")
        # Two rows now, per that picture: the seek strip with its end
        # times on top, the buttons underneath.
        outer = QVBoxLayout(self.controls)
        outer.setContentsMargins(20, 8, 20, 10)
        outer.setSpacing(4)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(10)
        self.pos_label = QLabel("--:--")
        self.dur_label = QLabel("--:--")
        # 1367's mono for the times (the redesign, 1 October 2026) - and
        # a mono face is also one where "1:11" and "8:08" are the same
        # width, so the strip beside them stops nudging as they count.
        for label in (self.pos_label, self.dur_label):
            label.setStyleSheet(
                f"color: {theme.TEXT_OVER_MEDIA}; font-size: 10.5pt; font-weight: 400;"
                f' font-family: "Cascadia Mono", Consolas, monospace;'
                f" background: transparent;")
        self.seek_bar = SeekBar()
        self.seek_bar.seeked.connect(self._seek_absolute)
        self._seek_preview = None
        self.seek_bar.hovered.connect(self._seek_hover)
        self.seek_bar.unhovered.connect(self._seek_hover_end)
        seek_row.addWidget(self.pos_label)
        seek_row.addWidget(self.seek_bar, stretch=1)
        seek_row.addWidget(self.dur_label)
        outer.addLayout(seek_row)

        row = QHBoxLayout()
        row.setSpacing(9)

        # Transport, left to right: play, previous, next - no ±10s
        # buttons any more (the owner's ask; ←/→ still seek).
        self.play_btn = PlayPauseButton("Play / Pause (Space)")
        self.play_btn.clicked.connect(self.toggle_pause)
        row.addWidget(self.play_btn)

        self.prev_btn = _icon_button(ICON_PREV, "Previous episode", size=40, font_pt=14)
        self.prev_btn.clicked.connect(lambda: self._change_episode(-1))
        row.addWidget(self.prev_btn)

        self.next_btn = _icon_button(ICON_NEXT, "Next episode", size=40, font_pt=14)
        self.next_btn.clicked.connect(lambda: self._change_episode(1))
        row.addWidget(self.next_btn)

        has_episodes = bool(self.episode)
        self.prev_btn.setEnabled(has_episodes and self.episode > 1)
        # Bounded, not just "does this thing have episodes at all" - the
        # last episode of a season offers a next one only when the next
        # season exists (_next_season_start).
        self.next_btn.setEnabled(
            has_episodes and (int(self.episode or 0)
                              < self._season_episode_count(self.season)
                              or self._next_season_start() is not None))

        self.mute_btn = _icon_button(ICON_VOLUME, "Mute (M)", size=40, font_pt=14)
        self.mute_btn.clicked.connect(self.toggle_mute)
        row.addWidget(self.mute_btn)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        # 0-200 with 100 (the default) landing dead centre: right of
        # centre is soft-gain boost, up to 200%. mpv's volume property
        # takes exactly this range once volume-max is lifted (see _start).
        self.volume_slider.setRange(0, VOLUME_MAX)
        self.volume_slider.setValue(VOLUME_DEFAULT)
        self.volume_slider.setFixedWidth(140)
        # No dark frame behind it, and the groove's rest is the seek
        # strip's light grey - the owner, 7 September 2026.
        self.volume_slider.setStyleSheet(
            f"QSlider {{ background: transparent; border: none; }}"
            f"QSlider::groove:horizontal {{ height: 5px; background: {theme.SEEK_REST};"
            f" border-radius: 2px; }}"
            f"QSlider::sub-page:horizontal {{ background: {theme.ACCENT}; border-radius: 2px; }}"
            f"QSlider::handle:horizontal {{ background: {theme.TEXT}; width: 14px;"
            f" margin: -5px 0; border-radius: 7px; }}")
        use_hover_cursor(self.volume_slider)
        self.volume_slider.valueChanged.connect(self._set_volume)
        row.addWidget(self.volume_slider)

        self.volume_label = QLabel(f"{VOLUME_DEFAULT}%")
        # Fixed width so the row does not shuffle as the number gains a
        # digit (7% -> 100% -> 200%), the same reason the stepper value is
        # fixed. Right-aligned against the slider.
        self.volume_label.setFixedWidth(42)
        self.volume_label.setStyleSheet(
            f"color: {theme.TEXT_OVER_MEDIA}; font-size: 10.5pt; font-weight: 600;"
            f" background: transparent;")
        row.addWidget(self.volume_label)
        # The middle is empty air now that the seek strip has its own
        # row - transport and volume left, everything else right.
        row.addStretch(1)

        # Apps and Websites, first on the right and apart from everything
        # that acts on this episode - the owner, 29 October 2026: "open
        # my apps and websites from inside the video player and reader".
        # The reader's own glyph, face and size (app.css .rglyph: Segoe
        # MDL2 Assets at 14px). His word, 7 November 2026: "the icon of
        # apps websites and games seems really bad and has bottom line that
        # has less thickness than the other lines, make it exactly the same
        # as the icon in the reader". Measured at his 125%: Segoe Fluent
        # Icons at 14pt (23.3 device px) draws AllApps as three rows whose
        # lines sit on a pixel and a half, one half of each grey; MDL2 at
        # 14px (17.5 device px, what the reader draws) is four rows of
        # one-pixel lines, every one solid.
        self.launch_btn = _icon_button(ICON_LAUNCH, "Apps and websites",
                                       size=40, font_pt=LAUNCH_GLYPH_PX,
                                       family=LAUNCH_GLYPH_FACE, unit="px")
        self.launch_btn.clicked.connect(self._open_launch_panel)
        row.addWidget(self.launch_btn)

        # Opens the speed panel (slider + presets) rather than cycling
        # through a fixed ring: cycling meant six clicks past 2x to get
        # back to 1x, and there was no way to land between the stops.
        # No border, and the same 40px ground and 14pt as the icons
        # beside it - the owner, 7 September 2026: "remove the border
        # from the speed button, and make the 1x size exactly the same
        # as other icons in the same bar". The app's own face, because
        # the icon face has no letters.
        self.speed_btn = _icon_button("1x", "Playback speed", size=SPEED_BUTTON_PX,
                                      font_pt=14, family=theme.FONT_FAMILY)
        self.speed_btn.clicked.connect(self._open_speed_panel)
        row.addWidget(self.speed_btn)

        # Motion Smoothing, On or Off (helpers/motion) - the owner, 26
        # December 2026: "make the smoothing in the app can be toggled on
        # and off, from inside the player, add an icon button for it".
        # Beside the speed: the two that change how the picture moves.
        self.motion_btn = _drawn_button(drawn_icons.paint_motion,
                                        "Motion Smoothing")
        self.motion_btn.clicked.connect(self._open_motion_panel)
        self._show_motion_button()
        row.addWidget(self.motion_btn)

        # **Between the speed button and Subtitles**, at the owner's ask,
        # 28 August 2026. Same action the R key has had since that
        # morning (see reload_source): play this episode again from the
        # *same* release, landing back where it was. It is here rather
        # than in the settings panel because what it is for is a stream
        # that has died mid-episode - peers gone, host dropped - and at
        # that moment the user is looking at a stalled picture, not
        # hunting through panels.
        self.reload_btn = _icon_button(ICON_RELOAD, "Reload this source (R)",
                                       size=40, font_pt=14)
        self.reload_btn.clicked.connect(self.reload_source)
        row.addWidget(self.reload_btn)

        self.subs_btn = _icon_button(ICON_SUBTITLES, "Arabic subtitles", size=40, font_pt=14)
        self.subs_btn.clicked.connect(self._open_subtitle_panel)
        row.addWidget(self.subs_btn)

        # Immediately right of the subtitles button, at the owner's ask:
        # the tracks inside the file are the other half of "what text is
        # on screen", so the two doors sit together. This lived as a row
        # in the settings panel for one revision and was impossible to
        # find there.
        # The waveform he sent (drawn_icons.waveform) rather than a font
        # glyph, and the button is "Audio" now - the panel it opens holds
        # the file's audio tracks and nothing else (7 September 2026).
        self.embedded_btn = _drawn_button(drawn_icons.paint_waveform, "Audio")
        self.embedded_btn.clicked.connect(self._open_tracks_panel)
        row.addWidget(self.embedded_btn)

        # The globe and the resolution screen used to sit here - each was
        # a second door onto a room that already had one. Settings moved
        # down here from the top bar: everything else that acts on
        # playback is on this row, and the top bar is now just identity
        # (title, episode, pills).
        # The globe rather than theme.SETTINGS_ICON's gear, at the
        # owner's ask.
        # Connection statistics - peers, speed, how much of the release
        # has arrived. The owner's ask, 24 August 2026, with a
        # screenshot: a WiFi button opening exactly those three numbers.
        self.stats_btn = _icon_button(ICON_STATS, "Connection statistics",
                                      size=40, font_pt=14)
        self.stats_btn.clicked.connect(self._open_stats_panel)
        row.addWidget(self.stats_btn)

        # The sidebar's globe (drawn_icons.globe), the one picture for
        # every globe in the app - his ask, 7 September 2026.
        self.settings_btn = _drawn_button(drawn_icons.paint_globe, "Settings")
        self.settings_btn.clicked.connect(self._open_settings_panel)
        row.addWidget(self.settings_btn)

        # Immediately left of fullscreen, as asked.
        self.download_btn = _icon_button(ICON_DOWNLOAD, "Download this episode",
                                         size=40, font_pt=14)
        self.download_btn.clicked.connect(self._open_download_panel)
        row.addWidget(self.download_btn)

        self.fullscreen_btn = _icon_button(ICON_FULLSCREEN, "Full screen (F)",
                                           size=40, font_pt=14)
        self.fullscreen_btn.clicked.connect(self.toggle_fullscreen)
        row.addWidget(self.fullscreen_btn)

        outer.addLayout(row)
        self.controls.installEventFilter(self)

    # ---- episodes ----------------------------------------------------
    def _episode_count(self) -> int:
        """How many episodes the *playing* season has - what the download
        panel needs (queueing the whole season)."""
        return self._season_episode_count(self.season)

    def _latest_available(self):
        """(season, episode) of how far the release currently goes, or
        (0, 0). Kept by the tracker on the entry."""
        try:
            from windows import tracker
        except ImportError:                             # pragma: no cover
            return 0, 0
        return tracker.parse_episode_progress(self.entry.get("latest_available"))

    def _season_episode_count(self, season) -> int:
        """How many episodes to list for `season`.

        **Cinemeta's real episode list answers once it has arrived**
        (self._meta_aired - the highest *aired* episode per season), and
        everything below is only the holding answer for the first
        half-second before it lands. This is the fix for the reported
        "Season 3 Episode 1" on a two-season show: with only guesses to
        go on, the nav could walk into a season that does not exist and
        offer DEFAULT_SEASON_EPISODES phantom rows there, and playing
        one fell through the absolute-numbering fallback into an old
        episode from season 1.

        Before meta: `latest_available` is how far the release currently
        goes, so it is the honest upper bound - but only for the season
        it actually names. The episode being watched always counts,
        since being able to play it proves it exists."""
        season = int(season or 0)
        # getattr, not plain attribute access: _starting_episode calls
        # this to clamp its answer, and that runs *before* __init__ has
        # assigned self.season/self.episode from what it returns. Reading
        # them directly there is an AttributeError inside the player's
        # constructor - the whole page fails to open.
        playing_season = int(getattr(self, "season", 0) or 0)
        playing_episode = int(getattr(self, "episode", 0) or 0)
        current = playing_episode if season == playing_season else 0
        aired = getattr(self, "_meta_aired", None)
        if aired:
            # A season Cinemeta does not list has no episodes to offer -
            # only what is provably being played counts there.
            return max(int(aired.get(season) or 0), current)
        la_season, la_episode = self._latest_available()
        if la_episode and (not la_season or not season or la_season == season):
            return max(la_episode, current, 1)
        return max(current, DEFAULT_SEASON_EPISODES)

    def _max_season(self) -> int:
        """The highest season worth offering in the ‹ › nav - Cinemeta's
        highest aired season once known, else the one being watched or
        the later one latest_available names."""
        aired = getattr(self, "_meta_aired", None)
        if aired:
            return max(max(aired), int(self.season or 1))
        la_season, _ = self._latest_available()
        return max(int(self.season or 1), int(la_season or 1))

    # ---- the real episode map -----------------------------------------
    def _fetch_meta_worker(self):
        """Cinemeta's episode list for this entry, off the UI thread.
        Never raises; a title it cannot answer for simply keeps the
        latest_available guesses."""
        try:
            from windows import tracker
            imdb_id = tracker._entry_imdb_id(self.entry)
        except Exception:
            imdb_id = self.entry.get("imdb_id")
        if not imdb_id:
            self._meta_answered = True      # nothing to ask; the guesses stand
            self._say_meta_answered([])
            return
        try:
            from helpers import stremio
            # **The disk first.** The details page he just came from
            # writes this very file (meta-series-<id>.json), and this
            # asked the network every time instead - so on a device where
            # Cinemeta was slow or refused, _meta_aired stayed None and
            # the season's length was a guess of DEFAULT_SEASON_EPISODES.
            # The owner, 6 September 2026: "why is Reacher showing me
            # S01E09 while the E08 is the last ep of the season". The
            # file answers in milliseconds; the network only when there
            # is no file.
            meta = stremio.fetch_meta_cached(
                imdb_id, "movie" if self.entry.get("type") == "Movie"
                else "series", tmdb=True)
        except Exception:
            logs.exception("episode-map lookup failed")
            meta = None
        self._meta_answered = True
        if meta and not self._closing:
            self._work.meta_facts.emit({"genres": meta.get("genres") or meta.get("genre") or [],
                                        "country": meta.get("country") or ""})
        # **Always**, empty included. It used to emit only when there
        # were videos, which is fine for bounding an episode number and
        # not fine for releasing a start that is waiting for this answer
        # (see _on_meta): a title Cinemeta has no list for would have
        # left the player on "Checking the season's episode list..."
        # with nothing on its way.
        self._say_meta_answered(list((meta or {}).get("videos") or []))

    def _say_meta_answered(self, videos):
        """Hand the episode list - or the absence of one - to the UI
        thread. A signal, not a direct call: this runs on the worker."""
        if self._closing:
            return
        try:
            self._work.meta_ready.emit(list(videos or []))
        except RuntimeError:
            pass                    # the page went while the request ran

    def _on_meta_facts(self, facts):
        """Cinemeta's genres/country landed: decide the audio language
        again if that changes the answer. `alang` was set at open from
        the entry's type alone, and the first track pick may already have
        happened - so when the verdict moves the preference, the pick is
        made once more, on the same once-per-file rule."""
        if self._closing:
            return
        try:
            from helpers import stremio
            verdict = stremio.looks_anime(facts)
        except Exception:
            verdict = False
        before = self._audio_language_preference()
        self._anime_hint = bool(verdict)
        after = self._audio_language_preference()
        if after == before or self.handle is None:
            return
        try:
            self.handle["alang"] = ",".join(after)
        except Exception:
            pass
        self._audio_default_done = False
        self._apply_audio_default()

    @staticmethod
    def _fold_aired(videos):
        """Cinemeta's rows as {season: highest aired episode}: specials
        stay out, and so does anything not yet aired - dated after now,
        or an undated announcement row (stremio.unaired_episodes: the
        step from Witch Hat Atelier S1E13 into a placeholder S2E1 that
        played the wrong file, 2 October 2026)."""
        from helpers import stremio
        unaired = stremio.unaired_episodes(videos)
        aired = {}
        for video in videos or []:
            if not isinstance(video, dict):
                continue
            season = int(video.get("season") or 0)
            number = int(video.get("number") or video.get("episode") or 0)
            if season < 1 or number < 1:
                continue        # specials stay out of the nav's bounds
            if (season, number) in unaired:
                continue
            aired[season] = max(aired.get(season, 0), number)
        return aired

    def _aired_from_disk(self):
        """The map from the meta file on disk, or None - never a request
        (stremio.cached_meta); the network answer follows in
        _fetch_meta_worker and replaces it."""
        try:
            from helpers import stremio
            try:
                from windows import tracker
                imdb_id = tracker._entry_imdb_id(self.entry)
            except Exception:
                imdb_id = self.entry.get("imdb_id")
            if not imdb_id:
                return None
            meta = stremio.cached_meta(
                imdb_id, "movie" if self.entry.get("type") == "Movie" else "series")
            aired = self._fold_aired((meta or {}).get("videos") or [])
            return aired or None
        except Exception:
            return None

    def _on_meta(self, videos):
        """Fold Cinemeta's list into {season: highest aired episode} and
        correct the current request if it points past what exists.

        **Called even when the answer is empty**, because a start held
        for the map (see _starting_episode) has to be released either
        way - a title Cinemeta cannot answer for must fall back to the
        guess rather than sit on "Checking the season's episode list..."
        for ever."""
        if self._closing:
            return
        aired = self._fold_aired(videos)
        if aired:
            self._meta_aired = aired
            self._meta_videos = [v for v in videos if isinstance(v, dict)]
        started = self._resume_deferred_start()
        if not aired:
            return
        if not started:
            # The deferred start has just decided with this same map;
            # bounding it again would only repeat the work.
            self._apply_meta_bounds()
        self._fill_episode_bar()
        self._sync_episode_buttons()

    def _resume_deferred_start(self) -> bool:
        """Release a start that was waiting for the episode map, and say
        whether it began anything.

        The decision is `_starting_episode` again, with whatever is now
        known: the map if it landed, `latest_available` if it names this
        season, and the old guess only once the map has answered and had
        nothing (`_meta_answered`), which is the same fallback
        _change_episode takes."""
        if not getattr(self, "_start_waiting_for_map", False):
            return False
        self._start_waiting_for_map = False
        self.season, self.episode = self._starting_episode(None, None)
        # _starting_episode cannot ask to wait twice: _meta_answered is
        # set by the worker before it emits, so the branch above is
        # closed by the time this runs. Belt and braces, because a start
        # that never begins is a player stuck on a status line.
        self._start_waiting_for_map = False
        self._panel_season = self.season
        self._given_streams = None
        self._begin_episode()
        # The same sentence _start says when it moves a start itself -
        # one implementation, so the deferred path cannot drift away
        # from the immediate one.
        self._announce_moved_start()
        return True

    def _apply_meta_bounds(self):
        """If the episode being looked for does not exist, move to the
        last one that does - out loud.

        Only while nothing has started playing: once a frame is on
        screen, whatever is playing was findable, and yanking it away on
        a metadata arrival would be worse than the mismatch. The case
        this exists for (measured on Wistoria: two seasons of 12, asked
        for S03E01) is caught long before that - meta answers in ~0.3s,
        the stream race takes seconds."""
        aired = self._meta_aired
        if not aired or not self.episode:
            return
        if self._position > 0 and not self._awaiting_first_frame:
            return
        season = int(self.season or 1)
        episode = int(self.episode or 1)
        top_season = max(aired)
        target = None
        if season not in aired:
            # A season that does not exist at all: the nearest earlier
            # real one, at its last aired episode.
            clamp_season = max((s for s in aired if s <= season),
                               default=top_season)
            target = (clamp_season, aired[clamp_season])
        elif episode > aired[season]:
            # The season exists but this episode is past its end: into
            # the next season's first when there is one (the resume
            # after a season's last episode, asked for before the map
            # arrived), else back to the last that exists. The owner, 6
            # September 2026: "it is supposed to show S02E01".
            if int(aired.get(season + 1) or 0) >= 1:
                target = (season + 1, 1)
            else:
                target = (season, aired[season])
        if target is None or target == (season, episode):
            return
        self.season, self.episode = target
        self._panel_season = self.season
        self._given_streams = None
        show_toast(self._toast_anchor(),
                   (f"Season {season} Watched - Playing "
                    if self.season > season else
                    f"S{season:02d}E{episode:02d} Is Not Out - Playing ")
                   + f"S{self.season:02d}E{self.episode:02d}")
        self._begin_episode()

    def _build_episode_bar(self):
        """The episode list down the left, built once and refilled.

        Hidden until asked for: it covers a quarter of the frame, and a
        list nobody opened is not worth watching a film behind. Only ever
        built for something with episodes at all - a film has one row and
        it is the one already playing.

        Back on the left at the owner's request (it moved to the right for
        one revision and moved straight back), which is also the side the
        button that opens it sits on in the top bar - see
        _layout_overlays, the only place its position lives. Its two
        corners facing the frame are rounded; the pair against the
        window's left edge stays square."""
        if not self.episode:
            return
        bar = QWidget(self)
        _make_native(bar)
        bar.setStyleSheet(
            f"background: {_bar_style()};{_radius_css(square=('tl', 'bl'))}")
        outer = QVBoxLayout(bar)
        # Top and bottom at the corner radius, so nothing sits inside a
        # rounded corner's square: _SmoothCorners' pieces lie over that
        # square, and with 14 here and 10 on the right the Next-season
        # arrow's top-right reached into it - at his 125% its border was
        # streaked into a line to the panel's edge (the owner, 5 November
        # 2026: "just remove this line in the right arrow in the ep
        # list"), and with the streak gone the piece cut a notch in it.
        outer.setContentsMargins(14, BAR_RADIUS, 10, BAR_RADIUS)
        outer.setSpacing(8)

        # Header per the owner's reference: ‹ Prev, a Season dropdown in
        # the middle, Next ›. The dropdown replaces the plain title - a
        # ten-season show should not need ten arrow presses.
        header = QHBoxLayout()
        header.setSpacing(6)
        self.season_prev_btn = self._season_arrow(GLYPH_CHEVRON_LEFT, "Previous season")
        self.season_prev_btn.clicked.connect(lambda: self._change_panel_season(-1))
        header.addWidget(self.season_prev_btn)
        header.addStretch(1)
        # PickCombo, not QComboBox - the same two-click defect the
        # details page's season list had. Qt blocks the first release
        # over a popup for a whole doubleClickInterval and only cancels
        # it on a mouse move that lands on the popup, and the popup
        # takes 166-190ms to appear, so a hand already moving never
        # cancels it. See helpers/widgets.PickCombo.
        self.season_combo = PickCombo()
        self.season_combo.setStyleSheet(
            f"QComboBox {{ background: transparent; color: {theme.TEXT};"
            f" border: 1px solid {theme.rgba(theme.TEXT, 60)}; border-radius: {theme.RADIUS_SM}px;"
            f" padding: 6px 18px; font-weight: 600; font-size: 12pt; }}"
            f"QComboBox:hover {{ border: 1px solid {theme.TEXT}; }}")
        use_hover_cursor(self.season_combo)
        self.season_combo.activated.connect(self._pick_panel_season)
        header.addWidget(self.season_combo)
        header.addStretch(1)
        self.season_next_btn = self._season_arrow(GLYPH_CHEVRON_RIGHT, "Next season")
        self.season_next_btn.clicked.connect(lambda: self._change_panel_season(1))
        header.addWidget(self.season_next_btn)
        outer.addLayout(header)

        self._episode_search = QLineEdit()
        self._episode_search.setPlaceholderText("search episodes")
        self._episode_search.setClearButtonEnabled(True)
        self._episode_search.setStyleSheet(
            f"QLineEdit {{ background: {theme.rgba(theme.TEXT, 12)}; color: {theme.TEXT};"
            f" border: 1px solid {theme.rgba(theme.TEXT, 30)}; border-radius: {theme.RADIUS_SM}px;"
            f" padding: 6px 14px; }}"
            f"QLineEdit:focus {{ border: 1px solid {theme.TEXT}; }}")
        # Debounced like every other search box here: a season list is
        # dozens of rebuilt cards, not something to redo per keystroke.
        self._episode_search_timer = QTimer(self)
        self._episode_search_timer.setSingleShot(True)
        self._episode_search_timer.setInterval(200)
        self._episode_search_timer.timeout.connect(self._fill_episode_bar)
        self._episode_search.textChanged.connect(
            lambda _t: self._episode_search_timer.start())
        outer.addWidget(self._episode_search)

        self._episode_list = QWidget()
        self._episode_list.setStyleSheet("background: transparent;")
        self._episode_list_layout = QVBoxLayout(self._episode_list)
        self._episode_list_layout.setContentsMargins(0, 0, 0, 0)
        self._episode_list_layout.setSpacing(2)
        area = scroll_area(self._episode_list)
        area.setStyleSheet("background: transparent; border: none;")
        area.viewport().setStyleSheet("background: transparent;")
        outer.addWidget(area, stretch=1)

        bar.installEventFilter(self)
        bar.hide()
        self._episode_bar = bar
        self._fill_episode_bar()

    def _fill_episode_bar(self):
        """Rebuild the rows. Called on every episode change so the
        highlight follows what is actually playing - the list is small
        enough that rebuilding it costs less than tracking which row was
        selected last, and a page here rebuilds from scratch anyway
        (.claude/rules/ui.md)."""
        if self._episode_bar is None:
            return
        layout = self._episode_list_layout
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # setParent(None) as well as deleteLater(), and in that
                # order. deleteLater alone leaves the row a visible child
                # of the list with its old geometry until the event loop
                # gets round to it, and taking it out of the layout means
                # nothing moves it - measured: after one refill the list
                # painted a second "Episode 4" card over the rows below,
                # stretched down the panel. Unparenting removes it from
                # the screen on this line rather than eventually.
                # hide() before the unparent - see details._clear_rows:
                # a queued show landing on a parentless widget becomes a
                # framed desktop window, flashing white.
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._episode_rows = {}

        season = int(self._panel_season or self.season or 1)
        self._sync_season_combo(season)
        # Read once per refill, not once per row: it parses the same
        # string every time and a season can run to thirty rows.
        self._watched_mark = self._watched_through()
        self._watched_ticks = self._episode_ticks()
        # Bound the arrows so they cannot walk into a season with no data
        # (below 1, or above the furthest one the release names).
        if hasattr(self, "season_prev_btn"):
            self.season_prev_btn.setEnabled(season > 1)
            self.season_next_btn.setEnabled(season < self._max_season())
        wanted = ""
        if hasattr(self, "_episode_search"):
            wanted = self._episode_search.text().strip().lower()
        # Cinemeta's own rows when they have arrived - name, date and an
        # upcoming flag per episode, like the details page's list (the
        # owner's ask) - and the plain numbered rows before then.
        by_number = {}
        for video in (getattr(self, "_meta_videos", None) or []):
            if int(video.get("season") or 0) != season:
                continue
            number = int(video.get("number") or video.get("episode") or 0)
            if number >= 1:
                by_number[number] = video
        # The season's rating column, read once per refill for the same
        # reason _watched_mark is: this rebuilds on every episode change
        # and every keystroke in the search box, and a season can run to
        # thirty rows.
        self._imdb_scores, self._tmdb_scores = self._season_ratings(
            season, list(by_number.values()))
        count = max(self._season_episode_count(season),
                    max(by_number) if by_number else 0)
        for number in range(1, count + 1):
            row = self._episode_row(number, by_number.get(number))
            if row is None:
                continue
            if wanted:
                # "11" is episode 11, not 110 - details.number_query.
                from windows.details import number_query
                exact = number_query(wanted)
                if exact is not None:
                    if number != exact:
                        continue
                elif wanted not in (row.property("searchText") or ""):
                    continue
            self._episode_rows[number] = row
            layout.addWidget(row)
        layout.addStretch(1)

    def _seasons_for_combo(self):
        aired = getattr(self, "_meta_aired", None)
        if aired:
            return sorted(set(aired) | {int(self.season or 1)})
        return list(range(1, self._max_season() + 1))

    def _sync_season_combo(self, season):
        if not hasattr(self, "season_combo"):
            return
        self.season_combo.blockSignals(True)
        self.season_combo.clear()
        for number in self._seasons_for_combo():
            self.season_combo.addItem(f"Season {number}", number)
        index = self.season_combo.findData(season)
        self.season_combo.setCurrentIndex(max(0, index))
        self.season_combo.blockSignals(False)

    def _pick_panel_season(self, _index):
        target = self.season_combo.currentData()
        if target is None:
            return
        self._panel_season = int(target)
        self._fill_episode_bar()

    def _watched_through(self):
        """(season, episode) the entry's progress has reached, or (0, 0).

        Only a *verified* number - the title page's rule
        (details._progress): an unverified one is the tracker's guess at
        what is out, not at what was watched, and this panel used to
        paint a whole season as seen off that guess."""
        if not self.entry.get("progress_verified"):
            return 0, 0
        try:
            from windows import tracker
        except ImportError:                             # pragma: no cover
            return 0, 0
        season, episode = tracker.parse_episode_progress(
            self.entry.get("progress"))
        return int(season or 0), int(episode or 0)

    def _episode_ticks(self):
        """This title's per-episode History ticks - what the title page's
        list draws DONE from, and so what this panel has to draw from too
        (helpers/watch_marks has what happened while it did not).

        Re-read only when the user has changed something: every tick
        written anywhere bumps helpers/changes (history.set_watched), so
        the counter is the whole invalidation and a refill per keystroke
        in the panel's search box does not re-parse history.json."""
        try:
            from helpers import changes, history
            stamp = changes.version()
            if getattr(self, "_ticks_stamp", None) != stamp:
                self._ticks = history.watched_keys(self.entry)
                self._ticks_stamp = stamp
            return self._ticks
        except Exception:
            logs.exception("could not read the episode ticks")
            return set()

    def _known_episodes(self):
        """Every (season, episode) this panel can name, in playback order -
        what "everything before this one" and "everything after it" mean
        when a row is marked.

        Cinemeta's rows once they have arrived, which is the list the
        title page marks against. Before that (or for a title Cinemeta
        cannot answer for) the aired map from disk, and failing that only
        the season on screen, as long as the panel lists it - never a
        guess at some *other* season's length, which would step progress
        back onto an episode that does not exist."""
        pairs = watch_marks.known_pairs(getattr(self, "_meta_videos", None))
        if pairs:
            return pairs
        aired = getattr(self, "_meta_aired", None) or {}
        pairs = [(int(season), number)
                 for season, top in aired.items() if int(season) > 0
                 for number in range(1, int(top or 0) + 1)]
        if pairs:
            return sorted(pairs)
        season = int(self._panel_season or self.season or 1)
        return [(season, number) for number in
                range(1, self._season_episode_count(season) + 1)]

    def _season_ratings(self, season, rows):
        """({number: IMDb score}, {number: TMDB score}) for the season
        the panel is showing - the title page's answer
        (details.DetailsPage._season_ratings has why both, and why IMDb's
        come from IMDb's datasets and not Cinemeta's `rating`).

        Never opens a socket: the IMDb index is a file stat and one
        indexed read per series, `cached_episode_ratings` reads the TMDB
        disk index the details page usually filled a moment ago, and a
        miss asks the network on a worker - once per (series, season) for
        the life of the page, not once per refill. This runs on every
        episode change and every keystroke in the panel's search box."""
        try:
            from helpers import imdb_ratings
        except Exception:                               # pragma: no cover
            return {}, {}
        imdb = self._entry_imdb_id()
        if not imdb:
            return {}, {}
        # Every refill, with one callable per page - see details: a page
        # open past the daily refresh is redrawn with the new numbers.
        redraw = getattr(self, "_imdb_redraw", None)
        if redraw is None:
            work = self._work
            from windows.details import _emit_quietly
            redraw = self._imdb_redraw = (
                lambda: _emit_quietly(work.imdb_index_ready))
        imdb_ratings.ensure(redraw)
        imdb_map = imdb_ratings.season_ratings(imdb, season,
                                               self._meta_videos or [],
                                               on_ready=redraw)
        return imdb_map, self._tmdb_season_ratings(imdb, season)

    def _on_imdb_index_ready(self):
        if not self._closing:
            self._fill_episode_bar()

    def _tmdb_season_ratings(self, imdb, season):
        """TMDB's ratings for one season: the cached answer at once, and
        a background fetch when that missed or has gone stale."""
        try:
            from helpers import ratings
        except Exception:                               # pragma: no cover
            return {}
        key = (imdb, int(season))
        if self._tmdb_ratings_key == key and self._tmdb_ratings:
            return dict(self._tmdb_ratings)
        tmdb = {}
        try:
            tmdb = ratings.cached_episode_ratings(
                imdb, season, self._meta_videos or []) or {}
        except Exception:
            tmdb = {}
        if tmdb:
            self._tmdb_ratings = tmdb
            self._tmdb_ratings_key = key
            # A stale hit is drawn and re-asked behind it - see
            # ratings.needs_refresh and details._season_ratings.
            if (key not in self._tmdb_ratings_asked
                    and ratings.needs_refresh(imdb, season,
                                              self._meta_videos or [])):
                self._tmdb_ratings_asked.add(key)
                self._spawn(self._ratings_worker, key,
                            list(self._meta_videos or []))
            return dict(tmdb)
        if key not in self._tmdb_ratings_asked:
            self._tmdb_ratings_asked.add(key)
            self._spawn(self._ratings_worker, key, list(self._meta_videos or []))
        # Nothing yet - the fetch fills the column in when it lands.
        return {}

    def _entry_imdb_id(self):
        try:
            from windows import tracker
            return str(tracker._entry_imdb_id(self.entry) or "").strip()
        except Exception:
            return str(self.entry.get("imdb_id") or "").strip()

    def _ratings_worker(self, key, videos):
        """One season's TMDB ratings, off the UI thread.

        Never raises - an exception on a bare thread dies silently, and
        this one only decorates a list, so a failure must cost the column
        and nothing else. `ratings.episode_ratings` already fails soft to
        {}; the wrapper is for everything around it."""
        mapping = {}
        try:
            from helpers import ratings
            mapping = ratings.episode_ratings(key[0], key[1], videos) or {}
        except Exception:
            logs.exception("episode ratings lookup failed")
        if self._closing:
            return
        try:
            self._work.ratings_ready.emit(key, mapping)
        except RuntimeError:
            pass                    # the page went while the request ran

    def _on_episode_ratings(self, key, mapping):
        """A season's ratings landed: keep them, and redraw the panel
        only if it is still showing that season. An empty answer changes
        nothing - the IMDb column and any earlier answer are already
        drawn, and asking again is what the next open is for."""
        if self._closing or not mapping:
            return
        if key == self._tmdb_ratings_key and dict(mapping) == self._tmdb_ratings:
            return                  # a refresh of a hit that changed nothing
        self._tmdb_ratings = dict(mapping)
        self._tmdb_ratings_key = key
        season = int(self._panel_season or self.season or 1)
        if int(key[1]) == season:
            self._fill_episode_bar()

    def _unaired_now(self) -> set:
        """stremio.unaired_episodes over the rows this page holds, worked
        out once per list rather than once per drawn row."""
        videos = getattr(self, "_meta_videos", None) or []
        cached = getattr(self, "_unaired_cache", None)
        if cached is None or cached[0] is not videos:
            from helpers import stremio
            cached = (videos, stremio.unaired_episodes(videos))
            self._unaired_cache = cached
        return cached[1]

    def _episode_row(self, number, video=None):
        """One row: number and name, the air date under it, and a badge -
        the details page's list shape, which is what the owner asked this
        panel to become. `video` is Cinemeta's record when it has
        arrived; without it the row is the plain numbered fallback."""
        from windows.reader import _ElidedLabel
        season = int(self._panel_season or self.season or 1)
        # "Currently playing" only when the panel is showing the season
        # that is actually playing - browsing another season must not
        # light up its episode 5 as though it were the one on screen.
        current = (number == int(self.episode or 0)
                   and season == int(self.season or 0))
        # The same answer the title page's list draws DONE from, and the
        # one _episode_menu picks its verb with - ticks where the title
        # has any, the verified number otherwise (watch_marks.is_watched).
        watched = watch_marks.is_watched(
            getattr(self, "_watched_ticks", None),
            getattr(self, "_watched_mark", (0, 0)), season, number)
        name = str((video or {}).get("name") or (video or {}).get("title")
                   or "").strip()
        # Settings > Watching > "Show episode and chapter numbers only".
        # The title page's list has honoured this since it was added
        # (details._episode_rows); this panel is the same list moved
        # inside the player and never checked it, so the names it exists
        # to hide were printed here anyway - the owner's report, 27
        # August 2026. An episode title is a spoiler for the episode
        # about to be watched, and the player is where that matters most.
        if app_settings.get_hide_entry_names():
            name = ""
        title = name or f"Episode {number}"
        stamp = str((video or {}).get("firstAired")
                    or (video or {}).get("released") or "")
        date_text = ""
        if stamp:
            import datetime as _dt
            try:
                when = _dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                date_text = when.strftime("%b %d, %Y").replace(" 0", " ")
            except ValueError:
                pass
        upcoming = (season, int(number or 0)) in self._unaired_now()
        # An episode that has not aired cannot have been watched, whatever
        # a stale tick says - the title page's list reads it the same way.
        watched = watched and not upcoming

        # **Netflix's episode list, in monochrome** - the owner, 1 October
        # 2026: "change the ep list window in the player it seems old".
        # Rows, not boxes: no resting fill, a hairline under each, a soft
        # fill under the pointer; the episode on screen is the one row
        # with a fill of its own. Watched no longer wears a green ring - it
        # is a quiet tick and a dimmer title, the way the title page's
        # list says it now. UPCOMING keeps its green; that one means
        # something.
        if current:
            fill, text = theme.rgba(theme.TEXT, 30), theme.TEXT_OVER_MEDIA
        elif watched:
            fill, text = "transparent", theme.TEXT_MUTED
        else:
            fill, text = "transparent", theme.TEXT
        # The launcher's row since 29 October 2026 (_TileCard): no
        # hairline, the reader's tile hover under the pointer.
        card = _TileCard(hoverable=not upcoming)
        card.setStyleSheet(
            f"QFrame#Card {{ background: {fill}; border: 1px solid transparent;"
            f" border-radius: 8px; }}")
        card.setProperty("searchText", f"{number} {title}".lower())
        layout = QHBoxLayout(card)
        layout.setContentsMargins(10, 10, 14, 10)
        layout.setSpacing(12)
        card.follow(layout)
        # The episode's number, large and dim at the row's head, as
        # Netflix's list sets it - the title beside it is the name alone.
        numeral = QLabel(str(number))
        numeral.setFixedWidth(34)
        numeral.setAlignment(Qt.AlignmentFlag.AlignCenter)
        numeral.setStyleSheet(
            f"color: {theme.TEXT_OVER_MEDIA if current else theme.TEXT_DIM};"
            f' font-family: "Bahnschrift", "Segoe UI"; font-size: 17pt;'
            f" font-weight: 300; background: transparent; border: none;")
        layout.addWidget(numeral)
        column = QVBoxLayout()
        column.setSpacing(2)
        label = _ElidedLabel(title)
        title_style = (f"font-size: 12pt; font-weight: {700 if current else 500};"
                       f" background: transparent; border: none;")
        if current or watched or upcoming:
            label.setStyleSheet(f"color: {text}; {title_style}")
        else:
            # An ordinary row's name rests at the tile's grey and goes
            # white with the hover, as the launcher's names do.
            card.light(label, title_style)
        column.addWidget(label)
        # The episode's own ratings, beside the date - the same line the
        # title page's list carries (details._fill_episode_rows): IMDb's
        # left of TMDB's (the owner's ask, 5 December 2026), each named,
        # and one with no number left out rather than printed as zero.
        from windows.details import episode_ratings_text
        stars = episode_ratings_text(
            (getattr(self, "_imdb_scores", None) or {}).get(number),
            (getattr(self, "_tmdb_scores", None) or {}).get(number))
        meta_line = date_text or stars
        if date_text and stars:
            meta_line = f"{date_text}   ·   {stars}"
        if meta_line:
            date = QLabel(meta_line)
            date.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 9.5pt;"
                f" background: transparent; border: none;")
            column.addWidget(date)
        layout.addLayout(column, stretch=1)
        if upcoming:
            badge = QLabel("UPCOMING")
            # ON_ACCENT, not a hand-typed dark green: it computes 10.5:1
            # on SUCCESS (25 August 2026), and a literal here is exactly
            # what a re-theme strands.
            badge.setStyleSheet(
                f"color: {theme.ON_ACCENT}; background: {theme.SUCCESS};"
                f" border-radius: {theme.RADIUS_SM}px; padding: 2px 8px;"
                f" font-weight: 700; font-size: 8.5pt;")
            layout.addWidget(badge)
        elif current or watched:
            # A colour alone is not enough of a marker on a list where
            # every row already has a border - the glyph is what makes
            # "which one is playing" and "which ones have I seen"
            # answerable at a glance.
            mark = QLabel(ICON_PLAY if current else ICON_WATCHED)
            mark.setStyleSheet(
                f"color: {theme.TEXT_OVER_MEDIA if current else theme.TEXT_DIM};"
                f" font-family: {theme.FONT_STACK_ICONS};"
                f" font-size: 11.5pt; background: transparent; border: none;")
            layout.addWidget(mark)
        if not upcoming:
            card.clicked.connect(
                lambda checked=False, n=number: self._pick_episode(n))
            # Right-click marks watched/unwatched - on the episode you
            # are actually looking at, rather than a number on a form.
            card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            card.customContextMenuRequested.connect(
                lambda pos, n=number, c=card: self._episode_menu(c, pos, n))
        return card

    def _episode_menu(self, card, pos, number):
        """Mark this episode watched, or unwatched - the title page's
        rule, from the one place it is written (helpers/watch_marks).

        The row clicked is a boundary: "watched" ticks every known
        episode through it, "unwatched" clears it and everything after
        and leaves progress on the episode before - marking 5 unwatched
        leaves the entry on 4, which is what someone means when they say
        they have not seen 5.

        This was its own copy of that decision until 19 September 2026,
        and the copy moved only the progress number. The title page draws
        from the History ticks, so nothing marked here showed there; the
        first episode of a season could not be unmarked at all; and an
        unsaved title, which has no number, could not be marked either.
        watch_marks has the list."""
        try:
            from helpers import history
            from windows import tracker
        except ImportError:                             # pragma: no cover
            return
        season = int(self._panel_season or self.season or 1)
        number = int(number)
        # The verb and the row's tick are one answer, read the same way.
        already = watch_marks.is_watched(
            self._episode_ticks(), self._watched_through(), season, number)

        menu = QMenu(card)
        mark = menu.addAction("Mark as Unwatched" if already else "Mark as Watched")
        menu.addSeparator()
        # The whole season at once - the owner's ask, mirroring the
        # reader's "mark all" pair. "All watched" is this season's last
        # episode; "all unwatched" steps back to the season before it.
        mark_all = menu.addAction("Mark All as Watched")
        clear_all = menu.addAction("Mark All as Unwatched")
        # Positioned from the widget that was clicked, never mapToGlobal
        # on a parent - see .claude/rules/ui.md.
        chosen = menu.exec(card.mapToGlobal(pos))
        if chosen is mark:
            action = watch_marks.MARK
        elif chosen is mark_all:
            action = watch_marks.MARK_ALL
        elif chosen is clear_all:
            action = watch_marks.CLEAR_ALL
        else:
            return

        pairs = self._known_episodes()
        # "All" is what has aired: the panel lists an upcoming row with no
        # menu on it, and an episode nobody could have seen is not ticked.
        aired_top = self._season_episode_count(season)
        aired_rows = ([e for s, e in pairs if s == season and e <= aired_top]
                      or list(range(1, aired_top + 1)))
        watched, affected, target = watch_marks.plan(
            pairs, season, number, action, already, season_episodes=aired_rows)

        # History first, and unconditionally: it is the only store an
        # unsaved title has, and it is what the title page's list reads.
        history.set_watched(
            self.entry, [history.episode_key(s, e) for s, e in affected],
            watched)
        saved = True
        if not self.entry.get("id"):
            # No number to correct - but the mark still outranks a stored
            # half-watched position (details._mark_history does the same;
            # the two writers below do it for a saved title).
            clear_entry_resume(self.entry)
        elif target[0] <= 0 < target[1]:
            pass        # a special never sets the number - see known_pairs
        elif target[1] <= 0:
            saved = tracker.clear_video_progress(self.entry)
        else:
            saved = tracker.correct_progress(
                self.entry, season=target[0], episode=target[1])
        if not saved:
            # The ticks are written and are what the rows draw, so the
            # panel is refreshed either way.
            show_toast(self._toast_anchor(), "Could Not Save That")
        self._fill_episode_bar()
        self._sync_episode_buttons()

    def _season_arrow(self, glyph, tooltip):
        """A small square chevron button for the season selector - the
        text-font glyph, so it sits on the heading's baseline.

        Framed rather than bare at the owner's request: transparent with
        no border, a lone ‹ beside a heading reads as decoration, and the
        only thing saying it was pressable was a hover fill nobody sees
        until they are already hovering it. A filled, bordered square is
        the same shape the stepper's +/- buttons carry, which is the
        panel's existing vocabulary for "small discrete control"."""
        # **The icon font's chevron, not the text's.** The owner, 1 October
        # 2026, with a picture: "why are the arrows going more down?". "‹"
        # and "›" are punctuation and sit on the text's baseline, so in a
        # round button they hung below its middle; Segoe Fluent's
        # ChevronLeft/Right (U+E76B/E76C) are drawn centred in their box.
        icon = {GLYPH_CHEVRON_LEFT: "",
                GLYPH_CHEVRON_RIGHT: ""}.get(glyph, glyph)
        button = QPushButton(icon)
        button.setToolTip(tooltip)
        # 36, up from 30, with the rest of the list (the owner's ask).
        button.setFixedSize(36, 36)
        button.setStyleSheet(
            # padding:0 - see PlayPauseButton; without it the app-wide
            # 8px 16px padding clips the ‹ › glyph to nothing on a small
            # button, which is exactly how the arrows first went missing.
            # Still framed (his ask), the redesign's hairline button that
            # turns white with black ink under the pointer - a rounded
            # square since owner, 29 October 2026: "change any circle button in the app ... into square rounded edges".
            f"QPushButton {{ background: transparent; color: {theme.TEXT};"
            f" border: 1px solid {theme.rgba(theme.TEXT, 60)}; padding: 0px;"
            f" font-family: {theme.FONT_STACK_ICONS}; font-size: 10pt;"
            f" border-radius: {theme.RADIUS_SM}px; }}"
            f"QPushButton:hover {{ background: {theme.ACCENT_HOVER};"
            f" color: {theme.ON_ACCENT}; border: 1px solid {theme.ACCENT_HOVER}; }}"
            f"QPushButton:pressed {{ background: {theme.SURFACE_ACTIVE}; }}"
            f"QPushButton:disabled {{ color: {theme.TEXT_DIM};"
            f" background: transparent; border: 1px solid {theme.BORDER}; }}")
        use_hover_cursor(button)
        return button

    def _change_panel_season(self, delta):
        """Move the panel to another season without touching playback.
        Nothing plays until an episode row is actually chosen."""
        target = int(self._panel_season or self.season or 1) + delta
        if target < 1 or target > self._max_season():
            return
        self._panel_season = target
        self._fill_episode_bar()

    def _pick_episode(self, number):
        target_season = int(self._panel_season or self.season or 1)
        if (not self.episode or (int(number) == int(self.episode)
                                 and target_season == int(self.season or 0))):
            self.toggle_episode_bar()
            return
        # The same instant reset Next gets - this path used to leave the
        # outgoing episode playing under the lookup too, and it did not
        # even hand its torrent back. See _leave_playback.
        self._leave_playback("Loading the episode...")
        self.season = target_season
        self.episode = int(number)
        self.prev_btn.setEnabled(self.episode > 1)
        self._given_streams = None      # the handed-in list was for the old episode
        self._fill_episode_bar()
        self._begin_episode()

    def toggle_episode_bar(self):
        if self._episode_bar is None:
            return
        if self._episode_bar.isVisible():
            _hide_overlay(self._episode_bar)
            self._wake_controls()
            return
        # Open on the season actually playing, wherever the panel was left.
        self._panel_season = self.season
        self._fill_episode_bar()
        self._layout_overlays()         # geometry first - see _show_status
        # Painted and cornered before it appears - see _reveal_veiled.
        _reveal_veiled(self._episode_bar, self._list_alpha())
        # It went through alpha 0 behind _veil's back, so _veil's record
        # of what it last set is no longer a promise.
        getattr(self, "_veiled", {}).pop(id(self._episode_bar), None)
        self._wake_controls()

    # ---- start-up ----------------------------------------------------
    def _start(self):
        if not video_backend.available():
            self._show_status(
                f"{video_backend.unavailable_reason()}\n\n"
                "Run this from the project folder and reopen the player:\n"
                "python packaging/fetch_libmpv.py")
            self.controls.hide()
            return
        # **The loading frame first, because the next step blocks the
        # paint.** Measured on the frozen build, 11 September 2026,
        # sampling the screen at 40Hz through a resume from a Home card
        # and reading the page's own `player open:` line for the same
        # open: page built 58ms, mpv core 340ms (282ms of it with the
        # main thread inside _create_handle), loading frame 382ms - and
        # the screen agreed, showing the page underneath for the whole
        # 0.38s. Wordless on purpose: with a text `_show_loading` takes
        # the `_show_status` branch until the logo art has loaded, and
        # that is a centred box which leaves every other pixel showing
        # the page beneath. `_begin_episode` puts the real wording up a
        # moment later exactly as it always did.
        self._show_loading("")
        # Painted now, not when the event loop next gets a turn: showing
        # a widget only queues its paint and a `singleShot(0)` fires
        # ahead of a queued paint. A plain call in a timer slot - not
        # inside a show or paint handler, where repaint() is not safe -
        # and it is the backdrop that has to be told, being native.
        try:
            self.backdrop.repaint()
        except Exception:
            logs.exception("the loading frame could not be painted early")
        QTimer.singleShot(0, self._start_core)

    def _start_core(self):
        """The rest of `_start`, once the loading frame has painted."""
        if self._closing:
            return
        if not self._create_handle():
            return

        self._pointer_timer.start(POINTER_POLL_MS)
        self._mouse_timer.start(MOUSE_POLL_MS)
        self._save_timer.start(POSITION_SAVE_MS)
        self._wake_controls()
        self.setFocus()
        self._begin_episode()
        self._announce_moved_start()

    def _announce_moved_start(self):
        """Said out loud, not swallowed: the player was asked for the
        episode after the last one watched and that one is not out, so it
        is playing something other than what Play meant.

        Called after _begin_episode so it lands over the source lookup
        rather than being replaced by it - from _start, and from
        _resume_deferred_start, which is where the decision is made when
        the start waited for the episode map."""
        if getattr(self, "_clamped_from", None):
            show_toast(self._toast_anchor(),
                       f"Episode {self._clamped_from} Is Not Out Yet - "
                       f"Playing Episode {self.episode}")
            self._clamped_from = None
        if getattr(self, "_rolled_from", None):
            show_toast(self._toast_anchor(),
                       f"Season {self._rolled_from} Watched - Playing "
                       f"S{int(self.season or 1):02d}E{int(self.episode or 1):02d}")
            self._rolled_from = None

    def _handle_dead(self) -> bool:
        """A handle whose video process has gone. Only the proxy knows
        this about itself (RemoteMPV.alive); an in-process core has no
        such state and is never dead by this test."""
        handle = self.handle
        if handle is None:
            return False
        if not isinstance(getattr(type(handle), "alive", None), property):
            return False
        return not handle.alive

    def _create_handle(self) -> bool:
        """The mpv handle, configured the way every file expects it.

        **One path, used at start and again after the video process is
        lost.** It was the top of `_start` and nothing else could run
        it, so when the child died mid-episode (helpers/mpv_proxy.serve
        has the 20s idle death, measured 2 September 2026) the page kept
        a handle that answered None to everything: R "reloaded" into
        it, `_play_stream` fed it a URL, and nothing on screen changed.
        Now a dead handle is replaced through here, with the same
        observers, event callback, subtitle preferences and volume
        ceiling a fresh page gets - the state the old core held is lost
        with its process, and re-applying it is what makes the reloaded
        picture come back the way it was.

        False, with the failure already on screen, when there is no
        handle to be had."""
        old, self.handle = self.handle, None
        if old is not None:
            video_backend.shutdown(old)     # reaps on a thread, never here
        try:
            self.handle = video_backend.create(
                self.surface.native_handle(),
                **video_backend.subtitle_language_options(self._wanted_slang()))
        except video_backend.PlayerError as error:
            logs.exception("Could not create the mpv instance")
            self._show_status(f"The player could not start.\n\n{error}")
            self.controls.hide()
            return False

        self._mark_open("mpv core")
        for name in ("time-pos", "duration", "pause", "demuxer-cache-time",
                     "track-list", "volume", "mute", "speed", "core-idle",
                     "paused-for-cache", "cache-buffering-state", "path",
                     "video-out-params", "osd-dimensions",
                     "sub-text/ass-full"):
            self.handle.observe_property(name, self._mpv_property)
        self._scroll_frames = False         # a new core has no filter
        self._motion = None                 # nor this one (_fit_motion)
        self._motion_why = None
        # Shown one source frame late, so the sound waits for it - and before
        # the file is opened: moved at the first frame, mpv took 33s to bring
        # the two together again (16 December 2026).
        self._shift_for_motion(
            1.0 / 23.976 if motion.mode() == "on" and motion.ready() else 0.0)
        self.handle.register_event_callback(self._mpv_event)
        # **Whatever this episode was left set to, before any of the
        # three are pushed at mpv** - the owner's ask, 28 August 2026.
        # Read here rather than in __init__ because the season and
        # episode are settled by now and the record is keyed by them.
        self._restore_sub_prefs()
        # Both levers, and the delay too - an .ass needs sub-scale
        # rather than sub-font-size (see _apply_sub_style), and the
        # delay used not to be applied at all until the first nudge.
        self._apply_sub_style()
        self._apply_sub_delay()
        # And the height, for the same reason the delay is here: a track
        # loaded after the owner nudged it must come up where they put
        # it, not back at the bottom.
        self._apply_sub_position()
        # Lift mpv's soft-volume ceiling from its 130 default so the
        # slider's right half can boost to 200% (see the volume slider).
        try:
            self.handle["volume-max"] = VOLUME_MAX
        except Exception:
            logs.exception("Could not raise volume-max")
        # Auto-select an Arabic subtitle track when the file carries one.
        # Multi-sub releases (ToonsHub, Erai-raws) ship Arabic inside the
        # container, and without a language preference mpv picks the
        # default track - almost always English signs - so the Arabic
        # that was already downloaded sat unselected behind a menu. This
        # is the single cheapest source of Arabic there is: no request,
        # no translation, already on screen.
        try:
            self.handle["slang"] = "ar,ara,arb"
        except Exception:
            logs.exception("Could not set the subtitle language preference")
        # And the audio side of the same idea, the owner's ask: anime
        # opens on its Japanese track, films and series on English.
        # Written here rather than in video_backend.default_options
        # because it depends on *this entry's* type, and the player is
        # per-entry. `alang` is a preference list mpv applies at each
        # file open - a release carrying neither language keeps mpv's
        # own choice, so this can only ever improve the guess. The
        # tracks panel overrides it as it always did; see
        # _apply_audio_default for why that override survives.
        try:
            self.handle["alang"] = ",".join(self._audio_language_preference())
        except Exception:
            logs.exception("Could not set the audio language preference")
        return True

    def _on_host_lost(self):
        """The video process went away without being asked to.

        Reached on the UI thread through `_bridge.host_lost`, which
        helpers/mpv_proxy fires from its listener the moment the socket
        closes. Once per episode the source is reloaded from where it
        was - `reload_source` recreates the handle (`_play_stream` does,
        when it finds the old one dead) and lands on `_position`, which
        is the last time-pos the child pushed before it went. A second
        loss in the same episode is said rather than retried: a child
        that keeps dying is something to read the log about, not to
        loop on."""
        if self._closing or self.handle is None:
            return
        logs.info("the video process stopped mid-episode")
        recovered = getattr(self, "_host_recovered_run", None)
        if recovered == self._run or not self._streams:
            self._show_status("The video process stopped - press R to reload")
            return
        self._host_recovered_run = self._run
        self._show_loading_soon("The video process stopped - reloading...")
        self.reload_source()

    def _fetch_logo_worker(self, run):
        """The title's backdrop and logo, off the UI thread.

        The backdrop is fetched first and on its own: it is the one that
        is nearly always there (measured - Wistoria has a backdrop and no
        logo at all), it costs one request against the logo's three to
        five, and it is what turns the source search from an empty box
        into a loading screen. Waiting for the logo to decide whether to
        draw the backdrop would put the cheap one behind the expensive
        one for no reason.

        Never raises: a dead worker here would be invisible, and the
        loading screen simply keeps its text. Both artwork lookups
        already fail soft to None for a missing key, an unknown title, or
        a title TMDB has no artwork for.

        **The logo is fetched beside the backdrop, and the backdrop now
        starts small** - artwork.deliver, which carries the measurement
        and is what every page uses. The owner, 4 September 2026: "the
        loading in the vid player does not show any logo!", from a
        machine whose logo_cache was empty. The two were serial with the
        logo second, behind a 2.5MB "original" backdrop, and a loading
        screen is often over inside that gap - which is why the logo
        never appeared at all rather than appearing late.

        The w780 copy now lands first for the same reason: the loading
        screen wants *a* ground now, and `set_backdrop` takes the
        original when it arrives a moment later."""
        def send(kind, path):
            if path:
                self._work.logo_ready.emit(f"{kind}:{path}", run)

        artwork.deliver(self.entry,
                        on_backdrop=lambda path: send("backdrop", path),
                        on_logo=lambda path: send("logo", path))

    def _on_logo(self, payload, run):
        if run != self._run or self._closing:
            return
        kind, _, path = str(payload).partition(":")
        loading = self._status_visible() or self._loading_visible
        if kind == "backdrop":
            if self.backdrop.set_backdrop(path) and loading:
                self._show_backdrop()
            return
        if self.logo.set_logo(path):
            if loading:
                self._show_backdrop()
            self._update_startup_status()

    def _begin_episode(self):
        """Everything that has to happen for one episode: find something
        to play, and look for subtitles for it."""
        if getattr(self, "_start_waiting_for_map", False):
            # The resume wants the episode after the last one watched
            # and nothing here proves that episode exists yet - see
            # _starting_episode. Nothing is looked up until the map
            # answers; _on_meta comes back to _resume_deferred_start,
            # which decides and calls this again. The request is already
            # in flight (spawned in __init__), so this only says so.
            self._show_status("Checking the season's episode list...")
            return
        # Bring the torrent session and DHT up while the addon lookup is
        # still running. Bootstrapping costs several seconds and is pure
        # dead time if it only starts once a source has been chosen -
        # measured as most of the gap between the first play of a
        # session and every later one.
        try:
            from helpers import torrent_engine
            torrent_engine.prewarm()
        except Exception:
            pass
        # **And the video process, for the same reason and a bigger
        # number.** helpers/mpv_proxy.prewarm exists to pay the child's
        # startup while the source lookup is still running, and its own
        # docstring carries the measurement: **3.03s** for the frozen
        # build, because the onefile bootloader unpacks ~200MB before
        # any of its code runs. Nothing called it - measured 2 September
        # 2026 by searching the tree - so every play paid that inside
        # the wait the owner is looking at ("make the connecting to
        # source stage faster").
        #
        # Here rather than at launch: it costs a resident process, and
        # this is the earliest moment we know one is actually wanted.
        # The lookup that follows is 3-7s of network, so the whole of it
        # lands in that gap.
        try:
            from helpers import mpv_proxy
            mpv_proxy.prewarm()
        except Exception:
            pass
        self._run += 1
        # The previous episode's subtitle toast goes with it. It is
        # sticky on purpose (a translation is minutes, not moments - see
        # _pick_subtitle), and everything that would have finished it is
        # guarded on the run number that just moved - so a translation
        # abandoned by pressing Next left "Translating to Arabic..." on
        # screen until the whole page closed.
        self._drop_sub_toast()
        # A new episode gets the remembered subtitle applied again -
        # its own search is what _auto_apply_subtitle matches against.
        self._sub_auto_done = False
        self._pending_sub_choice = None
        self._sub_page_owed = None
        self._sub_page_token += 1       # nor a wait for the last one's file
        # And its own search, deferred to the first frame - see
        # _ensure_subtitle_search.
        self._subs_search_started = False
        self._subs_search_done = False
        self._sub_auto_failed = set()
        self._sub_auto_url = ""
        self._reset_sub_fit()
        # Fetched per episode rather than once per page: it is cached on
        # disk by title after the first call, so this costs nothing
        # after the first episode and still works when the page was
        # opened straight onto a later one.
        # Spawned *after* the run number moves, never before. It used to
        # be handed the outgoing run, so _on_logo compared it against the
        # new one and dropped every backdrop and logo ever fetched - the
        # loading frame had silently been text-only since the run guard
        # was added, which is what "the TMDB images still aren't working"
        # was.
        self._spawn(self._fetch_logo_worker, self._run)
        self._marked_watched = False
        self._arabic_track_done = False
        self._remembered_track_done = False
        self._playing_path = ""
        self._embedded_subs_for = None
        self._embedded_subs = []
        self._prefetched = False
        # The warm-up done for *this* episode has served its purpose (or
        # not); either way the next one owns the question now. Nothing is
        # released here - the release just warmed is very likely the one
        # this episode is about to play, and _load_into_mpv drops it if
        # it turns out not to be.
        self._prewarm_hash = None
        self._prewarm_asked = False
        # The metadata-only half of the next-episode warm, which
        # runs on its own (earlier) condition - see
        # _maybe_prewarm_next.
        self._meta_prewarm_asked = False
        self._prewarm_checked = 0.0
        # A new episode has its own opening, its own chapters and its own
        # AniSkip row - keeping the last one's would offer to skip into
        # the middle of this one.
        self._forget_skips()
        # A resolution the user pinned by hand. Cleared *here*, at an
        # episode boundary, and nowhere else on the success path - see
        # _on_stream_prepared for the report that made that the rule.
        self._requested_quality = None
        # Whether this episode has already had to leave that resolution
        # because nothing at it would start (see _try_next_source).
        self._quality_given_up = False
        self._skip_offer = None
        # The previous episode's switch or seek is over whatever its
        # outcome was; a sticky toast about it would otherwise narrate
        # the old episode over the new one.
        self._clear_seat()
        self._finish_working()
        try:
            self.skip_btn.hide()
        except (AttributeError, RuntimeError):
            pass
        self._duration = 0.0
        self._position = 0.0
        # Owed a fresh first frame from here on - set at the switch, not
        # only when mpv loads, so the delayed loading frame can ask "has
        # it arrived yet" across the whole lookup as well (see
        # _show_loading_soon).
        self._awaiting_first_frame = True
        # A new wait starts with no seek owed - a target left
        # over from the last episode must never land on this one.
        self._pending_start_seek = None
        self.seek_bar.set_duration(0)
        self.seek_bar.set_position(0)
        self._disk_reach_s = 0.0
        self._buffered_to = 0.0
        self._engine_hash = ""
        self._playing_source = ""
        self.seek_bar.set_buffered(0)
        self._refresh_title_label()
        self._fill_episode_bar()
        # The outgoing episode's sources, and everything that indexes
        # into them. Cleared here rather than in _on_streams because
        # that now arrives several times per episode (partial batches),
        # so it can no longer be the thing that starts a fresh list.
        # _dead_sources especially: an index proven dead in the previous
        # episode would otherwise skip a live source in this one.
        self._streams = []
        self._streams_started = False
        self._stream_index = 0
        self._dead_sources = set()
        # Info hashes a race has already proved dead this episode. The
        # indices in _dead_sources cannot carry this: one race tries
        # many releases and reports one index (see _try_next_source).
        self._dead_hashes = set()
        self._streams_view = None
        self._subtitles = []
        # A file browsed to for the *previous* episode is not this
        # one's - a subtitle is cut against one episode's timing, and
        # offering it here would be offering a wrong one.
        self._file_subs = []
        # And no subtitle is loaded for it yet - see _reapply_subtitle,
        # which is what a *reload* of the same episode goes through.
        self._loaded_sub = None
        self._set_subtitle_count(None)

        if self._given_streams is not None:
            # A finished list handed in by the details page's picker -
            # there is no lookup behind it, so nothing more is coming.
            self._on_streams(self._given_streams, self._run, False)
        elif streams_module is None:
            self._show_status("No stream sources are available in this build.")
        else:
            self._show_loading_soon("Looking for a source...")
            self._spawn(self._find_streams_worker, self._run)
        # Deliberately no subtitle search here any more - it used to
        # start beside the source lookup and competed with it for the
        # connection while the owner was staring at the loading frame
        # ("make the auto subtitles load after the source loading
        # end"). _ensure_subtitle_search runs it at the first frame
        # instead, and on demand the moment either panel that lists
        # subtitles is opened - so picking by hand never waits on the
        # deferral.

    # ---- background work ---------------------------------------------
    def _spawn(self, target, *args):
        thread = threading.Thread(target=target, args=args, daemon=True)
        thread.start()

    def _find_streams_worker(self, run):
        """Never raises: an exception here would kill the thread silently
        and the page would sit on "Looking for a source..." forever.

        Each source's releases are handed over as they land, not once
        the whole fan-out is done - measured on the owner's entries, the
        first addon answers in 0.3-0.8s while the slowest source finishes
        1.9-2.6s later, and up to the whole budget when one hangs. Every
        batch is the full ranked list so far, so _on_streams either
        starts on it or folds it into the list already playing."""
        def partial(found):
            if not self._closing and run == self._run:
                self._work.streams_ready.emit(list(found or []), run, True)

        try:
            found = streams_module.find_streams(
                self.entry, season=self.season, episode=self.episode,
                deadline=net.deadline_in(STREAM_BUDGET_S),
                on_partial=partial)
            self._work.streams_ready.emit(list(found or []), run, False)
        except Exception:
            logs.exception("Stream lookup failed")
            self._work.streams_ready.emit([], run, False)

    def _ensure_subtitle_search(self):
        """Start this episode's subtitle search, once.

        Called from the first frame (the earliest moment the search can
        no longer slow the path to picture) and from the subtitle and
        download panels (the two places that show its results), so a
        panel opened before the source has loaded still gets a search
        under way immediately."""
        if self._subs_search_started or self._closing:
            return
        self._subs_search_started = True
        self._search_subtitles()

    def _search_subtitles(self):
        if subtitles_module is None:
            return
        self._spawn(self._subtitles_worker, self._run)

    def _subtitles_worker(self, run):
        try:
            from windows import tracker
            imdb_id = tracker._entry_imdb_id(self.entry)
            kind = "series" if self.episode else "movie"
        except Exception:
            imdb_id, kind = self.entry.get("imdb_id"), "movie"
        def partial(found):
            # Each source's answers as they land, so the panel fills in
            # under a second instead of after four (see subtitles.search
            # for the measurement). Every batch is the full ranked list
            # so far, so the panel just redraws.
            if not self._closing and run == self._run:
                self._work.subs_ready.emit(list(found or []), run, False)

        try:
            found = subtitles_module.search(
                self.entry.get("title") or "", year=self.entry.get("year"),
                season=self.season, episode=self.episode, imdb_id=imdb_id,
                kind=kind, deadline=net.deadline_in(SUBTITLE_BUDGET_S),
                on_partial=partial, release=self._playing_release())
            self._work.subs_ready.emit(list(found or []), run, True)
        except Exception:
            logs.exception("Subtitle search failed")
            self._work.subs_ready.emit([], run, True)

    def _release_record(self):
        """What is playing, in the shape the resume file stores - see
        save_resume. Info hash and stream_key both, because the key is
        derived from the row's title and the same release listed by two
        addons can word it differently."""
        try:
            stream = self._streams[self._stream_index] or {}
        except Exception:
            return None
        key = ""
        if streams_module is not None:
            try:
                key = streams_module.stream_key(stream)
            except Exception:
                key = ""
        info_hash = (stream.get("info_hash") or "").lower()
        if not key and not info_hash:
            return None
        return {"key": key, "info_hash": info_hash,
                "file_index": stream.get("file_index"),
                "title": (stream.get("title") or "")[:160]}

    def _hoist_remembered_release(self, playable) -> bool:
        """Put the release this episode was last watched with first.

        Returns whether it was found, because that also decides *how* it
        is started: found means play it alone (the same road a hand pick
        takes), not race it against five others that would otherwise be
        free to win. A release that is genuinely dead still costs only
        SOLO_METADATA_TIMEOUT + SOLO_DATA_WAIT before _try_next_source
        races the rest, so continuing on a swarm that has since died is
        eight seconds slower and then behaves exactly as before."""
        if streams_module is None:
            return False
        try:
            record = load_resume(self.entry, self.season, self.episode) or {}
        except Exception:
            return False
        release = record.get("release") or {}
        info_hash = (release.get("info_hash") or "").lower()
        key = release.get("key") or ""
        if not info_hash and not key:
            return False
        for position, stream in enumerate(playable):
            same_hash = bool(info_hash) and (
                (stream.get("info_hash") or "").lower() == info_hash)
            same_key = False
            if key and not same_hash:
                try:
                    same_key = streams_module.stream_key(stream) == key
                except Exception:
                    same_key = False
            if same_hash or same_key:
                if not self._remembered_is_wanted(stream, playable):
                    return False
                if position:
                    playable.insert(0, playable.pop(position))
                return True
        return False

    def _remembered_is_wanted(self, remembered, playable) -> bool:
        """Whether the release this episode was last watched with is
        still the one to play.

        **The owner, 31 August 2026: "when I play an ep by pressing
        continue, it plays in 720p while the preferred playing resolution
        in the settings is 1080P".** This is where that came from. The
        hoist above matched on info hash alone, so whatever was watched
        once became what Continue played for ever - and _on_streams'
        guard could not catch it, because that one asks whether the
        *batch* carries the preferred resolution, not whether the row
        about to be played is it. A batch holding 1080p passed the guard
        and then started the remembered 720p sitting at index 0.

        So the memory is honoured only while it agrees with the setting.
        A remembered release at the preferred resolution still leads -
        which is what keeps a replay on the file already downloaded, and
        with it the instant path (streams._prepare_with_own_engine). One
        at any other resolution stands aside and the ordinary ranking
        picks, which puts the preferred resolution first by definition.

        Two cases deliberately keep the memory: "best" as a preference,
        which names no particular resolution to prefer it over, and a
        list carrying nothing at the preferred resolution at all - there
        the remembered release is no worse than anything else on offer
        and it is the one that is known to work.
        """
        try:
            preferred = app_settings.get_preferred_resolution()
        except Exception:
            preferred = "1080p"
        if not preferred or preferred == "best":
            return True

        def normalised(stream):
            quality = str((stream or {}).get("quality") or "").lower()
            return "2160p" if quality == "4k" else quality

        if normalised(remembered) == preferred.lower():
            return True
        available = {normalised(s) for s in playable or ()
                     if s.get("kind") != "drm"}
        # Nothing better exists - keep the release that is known to play.
        return preferred.lower() not in available

    def _playing_release(self) -> str:
        """The name of the release currently loaded, or "".

        Handed to `subtitles.search` so a subtitle cut against this same
        encode outranks one cut against a different distributor - see
        subtitles._timeline_rank for the owner's report this answers.
        Read at search time rather than remembered: the search can start
        after a source switch, and the release that matters is the one
        actually playing."""
        try:
            stream = self._streams[self._stream_index]
        except (IndexError, TypeError, AttributeError):
            return ""
        title = stream.get("title") or stream.get("name") or ""
        # The first line only: an addon's title carries seeders, size and
        # the language list under the release name, and none of those say
        # anything about which cut this is.
        return str(title).splitlines()[0].strip() if str(title).strip() else ""

    def _fetch_subtitle_worker(self, result, run, provider=None, label=None):
        """Fetch, then write UTF-8 to a temp file and hand mpv the path.

        mpv is never given the url. Many of these hosts need the same
        Referer the stream did, and an Arabic .srt is very often
        Windows-1256 - helpers/subtitles.fetch has already decoded it,
        and re-encoding as UTF-8 here means libass reads real text
        instead of one long line of mojibake.

        **A translation happens only when the picked row promised one.**
        The rule used to be "any non-Arabic pick goes through the
        translator", with the provider chosen here from
        `default_provider()`. Two things were wrong with that: a row
        filed under "Other Languages" came back in Arabic, and the
        provider was never the user's to choose. Now the row carries the
        provider or carries none, and this only does what it was told.

        **If the Arabic never arrives, nothing is loaded.** The measured
        bug behind this (Bleach TYBW S04E01, 21 August 2026): all four of
        the owner's providers refused - three out of credit, Gemini out
        of free-tier quota - the failure was emitted as a note, and then
        this method carried straight on and loaded the *untranslated
        English*, whereupon _on_subtitle_file overwrote the note with
        "Subtitle Loaded". The owner's words were "it shows Subtitles
        loaded then changes the Subtitles to the EN Opensource". A pick
        that asked for Arabic and produced none must fail and say why;
        the English row is one line further down the panel for anyone
        who wants it, and whatever track was already up is left alone."""
        try:
            track = int(result.get("embedded_track") or 0)
            local = str(result.get("local_path") or "")
            if local:
                # A file he browsed to (_browse_subtitle_file). Read
                # rather than fetched, but through the same unpack and
                # decode steps a download gets - so a .zip off a release
                # folder and a cp1256 Arabic .srt both work, and a
                # non-Arabic one can still be fed to the translator
                # below like any other row.
                text = subtitles_module.read_file(local)
                if not text:
                    _say_sub_failure(result, "the file could not be read")
                    self._work.failed.emit(
                        "That Subtitle File Could Not Be Read", run)
                    return
            elif track:
                # **Already here, so it is read rather than fetched.**
                # helpers/mkv_subs walks the file's clusters for this one
                # track - measured 6.2s over a 1.78GB episode, against a
                # search plus a download for text the release carries.
                text = mkv_subs.extract_srt(self._local_media_path(), track)
                if not text:
                    _say_sub_failure(result, "the track could not be read from the file")
                    self._work.failed.emit(
                        "That Track Could Not Be Read From The File", run)
                    return
                # **A half-downloaded release answers with a stub, fast,
                # and that is worse than answering nothing.** Measured
                # 11 September 2026 over his own stream cache: the walk
                # stops at the first hole, so a 1.7GB release still
                # filling in gave `extract_srt` **0 characters** on one
                # episode and **193 - a single cue** on another, both in
                # under 0.05s. Loaded, that is a subtitle that shows one
                # line and then nothing for the rest of the episode, with
                # nothing on screen to say why; translated, it is one
                # line of Arabic and an AI bill. So what came back is
                # measured against the runtime and refused when it plainly
                # does not cover it.
                covered = _subtitle_span(text)
                runtime = float(getattr(self, "_duration", 0.0) or 0.0)
                if runtime > 60 and covered < runtime * EMBEDDED_COVERAGE:
                    _say_sub_failure(
                        result, f"the track only covers {covered:.0f}s of a "
                                f"{runtime:.0f}s episode - the file is still "
                                f"downloading")
                    self._work.failed.emit(
                        "That Track Is Not All Downloaded Yet", run)
                    return
            else:
                text = subtitles_module.fetch(
                    result, net.deadline_in(SUBTITLE_BUDGET_S))
                if not text and subtitles_module.browser_page(result):
                    if subtitle_inbox.already_here(result):
                        text = subtitles_module.cached_text(result)
                    else:
                        self._work.sub_page.emit(result, label, run)
                        return
            if not text:
                _say_sub_failure(result, "nothing came back from the download")
                self._work.failed.emit(
                    subtitles_module.limit_message(result)
                    or "That Subtitle Could Not Be Downloaded", run)
                return
            fmt = result.get("format") or "srt"
            # The same name the row carried (see _name_subtitles), so
            # the loaded track and the list agree on what was picked.
            label = (label or result.get("display_name")
                     or result.get("release") or "Subtitle")
            if provider:
                if ai_translate is None:
                    self._work.failed.emit(
                        "AI Translation Is Not Available In This Build", run)
                    return
                name = ai_translate.label(provider)
                if not app_settings.get_api_key(provider):
                    # The key went away between the panel being drawn and
                    # the row being pressed. Say that rather than quietly
                    # handing over the source language.
                    self._work.failed.emit(
                        f"AI Translation Failed - No {name} Key Is Configured",
                        run)
                    return
                self._work.note.emit(f"Translating to Arabic With {name}...",
                                     run)
                cues = subtitles_module.parse(text, fmt)
                if not cues:
                    # Zero cues is the one failure that looks like
                    # success: translate() has nothing to do, returns
                    # None, and the untranslated file used to sail
                    # through. See subtitles._parse_ass for how a real
                    # file parses to nothing.
                    _say_sub_failure(result, "no readable lines to translate")
                    self._work.failed.emit(
                        "That Subtitle Had No Readable Lines To Translate", run)
                    return
                translated = None
                try:
                    # **Say how far along it is.** A full episode is
                    # hundreds of cues in batches, which is minutes; the
                    # owner saw the "Translating..." line, then nothing,
                    # and reasonably read a long silence as a failure.
                    # `progress` has always been on translate() and was
                    # simply never passed. Emitted through the note
                    # signal, so the worker thread never touches a
                    # widget (rules/integrations.md).
                    def told(done, total):
                        self._work.note.emit(
                            f"Translating to Arabic With {name}... "
                            f"{done}/{total}", run)

                    # fallback=False: the row named this provider, so a
                    # different one answering would make the label a lie.
                    translated = ai_translate.translate(
                        cues, provider=provider, fallback=False, progress=told,
                        cancelled=lambda: self._closing or run != self._run)
                except ai_translate.TranslationFailed as failure:
                    # **Say which provider said no, and what it said.**
                    # This used to be a bare "Translation Failed" for
                    # every cause, which is how four pasted keys - three
                    # accounts out of credit, one naming a model Google
                    # had retired - looked like a dead feature instead of
                    # four different billing problems.
                    logs.warning(f"AI translation failed: {failure.reason}")
                    self._work.failed.emit(
                        f"AI Translation Failed - {failure.reason}", run)
                    return
                if not translated:
                    # translate() returns None for a cancelled job - the
                    # episode was left, and _on_subtitle_file would drop
                    # the file anyway. Nothing to load, nothing to say.
                    return
                text, fmt = ai_translate.to_srt(translated), "srt"
            path = self._write_subtitle(text, fmt)
            self._work.sub_file_ready.emit(path, label, run)
        except Exception:
            logs.exception("Subtitle download failed")
            _say_sub_failure(result, "the download raised")
            self._work.failed.emit("That Subtitle Could Not Be Downloaded", run)

    def _write_subtitle(self, text, fmt):
        with self._sub_file_lock:
            if self._temp_dir is None:
                _sweep_subtitle_folders()
                self._temp_dir = tempfile.mkdtemp(prefix="atomic-subs-")
                _SUB_FOLDERS.add(self._temp_dir)
            suffix = "ass" if str(fmt).lower() in ("ass", "ssa") else "srt"
            path = os.path.join(self._temp_dir, f"{uuid.uuid4().hex}.{suffix}")
            self._put_sub_file(path, text)
            self._sub_texts[path] = text
        return path

    def _put_sub_file(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def _drop_sub_file(self, path):
        """Delete the file mpv was handed, now that mpv has it.

        **The owner, 30 December 2026**: "remove the one that the app is auto
        reading it from in the Atomic folders, because I do not want it to
        take space". It stayed for as long as the player was open, watched or
        not. mpv reads a text subtitle whole when it is added: with the file
        gone, far seeks, off and on, delay and size all still drew the right
        line, .srt and .ass. The text is kept here, for a reload
        (_restore_sub_file) and the sync. Only what _write_subtitle wrote: a
        file he browsed to is his."""
        if path not in self._sub_texts:
            return
        with self._sub_file_lock:
            try:
                os.unlink(path)
                os.rmdir(os.path.dirname(path))
            except OSError:
                pass        # still open, or another beside it: goes at close

    def _restore_sub_file(self, path) -> bool:
        """Whether there is a file to hand mpv, writing it again if needed."""
        if os.path.isfile(path):
            return True
        text = self._sub_texts.get(path)
        if text is None:
            return False
        try:
            with self._sub_file_lock:
                self._put_sub_file(path, text)
            return True
        except OSError:
            logs.exception("A subtitle's file could not be written again")
            return False

    # ---- results back on the UI thread -------------------------------
    def _on_streams(self, found, run, looking=False):
        """One batch of sources - a partial one, or the finished list.

        `find_streams` reports every source as it answers, so this runs
        several times per episode. Three cases: playback has already
        started and the batch only adds to the list; nothing has started
        and the batch is worth starting on; or nothing has started and it
        is not, in which case it is held and the next batch is awaited.
        An empty list is always the final answer - the fan-out never
        reports a batch it does not have."""
        if self._closing or run != self._run:
            return
        incoming = list(found or [])
        if self._streams_started:
            self._merge_streams(incoming)
            return
        if not incoming and looking:
            return              # the fan-out never reports an empty batch
        if not incoming:
            self._show_status(
                "No playable source was found for this episode.\n"
                "Try again, or open it on its site.")
            return
        drm = [s for s in incoming if s.get("kind") == "drm"]
        playable = [s for s in incoming if s.get("kind") != "drm"]
        # Before the list is published, so index 0 is the remembered
        # release and every index _play_stream/_dead_sources uses is
        # taken from the final order.
        self._resumed_release_first = self._hoist_remembered_release(playable)
        self._streams = playable + drm
        if not playable:
            # DRM only. The DRM row is put in before the fan-out starts,
            # so a batch holding nothing else means that source answered
            # nothing yet - a later one still might, so only the
            # finished list is allowed to say so out loud.
            if not looking:
                self._show_drm(drm[0])
            return
        # A partial that does not yet carry the preferred resolution is
        # held rather than played: starting on the first batch to arrive
        # would start 720p while the 1080p the user asked for was two
        # tenths of a second behind it, and that plays for the whole
        # episode. See streams.has_preferred_resolution.
        if (looking and streams_module is not None
                and not streams_module.has_preferred_resolution(playable)):
            self._refresh_streams_panel()
            return
        self._streams_started = True
        # A list handed in by the details page is a source the user
        # picked by hand, with their choice at index 0 - start that
        # one alone rather than racing five others against it.
        # Only that is *his* pick for the purpose of saying so when it is
        # replaced (_why_replaced); a remembered release is Atomic's.
        self._hand_pick_index = 0 if self._given_streams is not None else None
        self._replaced_pick = None
        self._play_stream(0, solo=(self._given_streams is not None
                                   or self._resumed_release_first))

    def _merge_streams(self, incoming):
        """Fold a later batch into the list playback is already using.

        Replacing the list is the obvious move and it is wrong:
        `_stream_index` points into it, `_dead_sources` holds its
        indices, and `_on_stream_prepared` writes the prepared stream
        back *by index*. A re-ranked list moves all three under them, so
        a late source answering would silently switch which release is
        playing. New rows go on the end instead, ahead of the DRM rows
        that have to stay last - every existing playable index is
        untouched by that."""
        if streams_module is None:
            return          # nothing can have produced a second batch
        known = {streams_module.stream_key(s) for s in self._streams}
        # **Also by info hash, not only by stream_key.** `stream_key`
        # prefers a row's `url`, and `_on_stream_prepared` writes the
        # *prepared* stream (which has one) back over the row it started
        # from - so from that moment the release actually playing has a
        # different key than the row a later partial batch carries for
        # the same release, and it was re-added here as a fresh,
        # unselected row. Picking that row is a switch to the file
        # already open, which is exactly the identical-path hang
        # _switch_stream documents. Same release, same hash, one row.
        known_hashes = {(s.get("info_hash") or "").lower()
                        for s in self._streams if s.get("info_hash")}
        added = [s for s in incoming
                 if s.get("kind") != "drm"
                 and streams_module.stream_key(s) not in known
                 and (s.get("info_hash") or "").lower() not in known_hashes]
        if not added:
            return
        cut = len(self._streams)
        while cut and self._streams[cut - 1].get("kind") == "drm":
            cut -= 1
        self._streams[cut:cut] = added
        self._refresh_streams_panel()

    def _refresh_streams_panel(self):
        """Redraw the Resolution & Source panel in place if it is open,
        so a source that answers late appears in a list already being
        read. rebuild=True for the reason _drill_streams gives - without
        it the reopen hits the same-kind toggle and closes the panel."""
        if self._panel is not None and getattr(self._panel, "kind", "") == "streams":
            self._open_streams_panel(rebuild=True)

    def _on_subtitles(self, found, run, final=False):
        if self._closing or run != self._run:
            return
        self._subtitles = _name_subtitles(found or [])
        self._renumber_arabic()
        self._subs_search_done = bool(final)
        self._set_subtitle_count(len([s for s in self._subtitles
                                      if str(s.get("lang", "")).lower().startswith("ar")]))
        if self._panel is not None and getattr(self._panel, "kind", "") == "subs":
            self._open_subtitle_panel(rebuild=True)   # in place, with the results
        # **Finished before its list came** (30 December 2026, "why is it not
        # deleted after watched?"): Yozakura S01E25 opened at 93% was finished
        # on the first tick, with no rows to forget yet, and the file the fit
        # pass fetched two seconds later stayed.
        if self._marked_watched:
            subtitles_module.forget_files(self._subtitles)
        subtitles_module.note_episode(self._subtitles, self.entry,
                                      self.season, self.episode)
        self._auto_apply_subtitle()
        if final:
            self._maybe_start_fit()
            self._open_owed_page()

    def _auto_apply_subtitle(self):
        """Load the subtitle this title was last watched with.

        The owner's ask, 22 August 2026: "when I select a translation and
        I close the app then re-open it later, make it remember which
        translation I selected and auto load it."

        Runs on every batch of results (subtitles.search reports
        progressively), and gives up the moment it finds a match or the
        user picks anything by hand - `_sub_auto_done` is set by
        _pick_subtitle and _subtitles_off as well, so an automatic pick
        can never land on top of a deliberate one a beat later.

        Fails soft in every direction: no stored choice, nothing in this
        episode's results that matches it, or a translator whose key has
        since been removed - all of them simply leave playback alone,
        which is the behaviour every episode had before this existed."""
        if self._sub_auto_done or self._closing or not self._subtitles:
            return
        try:
            # **This episode's own choice first, the title's second.**
            # The title-level record is deliberately broad - picking
            # Arabic once carries into every later episode - but it is
            # also whatever was picked *most recently anywhere in the
            # series*, which is the wrong answer for re-opening an
            # episode that was watched with something else. The episode's
            # own record answers that exactly; the title's is the
            # fallback for an episode that has none, which is every
            # episode the first time it is played.
            stored = (load_sub_prefs(self.entry, self.season,
                                     self.episode) or {}).get("choice")
            if not stored:
                stored = load_subtitle_choice(self.entry)
        except Exception:
            logs.exception("Could not read the remembered subtitle")
            return
        if not stored:
            self._sub_auto_done = True      # nothing to wait for
            return
        match = self._match_subtitle_choice(stored)
        if match is None:
            return          # a later batch may still carry it
        result, provider, label = match
        self._sub_auto_done = True
        same_row = (
            (stored.get("url") and subtitles_module.row_identity(stored.get("url"))
             == subtitles_module.row_identity(result.get("url")))
            or str(result.get("release") or "").strip().lower()
            == str(stored.get("release") or "").strip().lower())
        logs.info(
            f"subtitle: auto-applying the remembered pick "
            f"({stored.get('source') or 'embedded'} {stored.get('lang') or '?'} "
            f"{stored.get('release') or stored.get('label') or '?'}) as "
            f"{result.get('source')} {result.get('lang')} "
            f"{result.get('release') or result.get('name') or '?'}"
            f"{'' if not stored.get('release') else (' - SAME ROW' if same_row else ' - A DIFFERENT ROW')}")
        if same_row:
            self._sub_kept_id = subtitles_module.row_identity(result.get("url"))
        self._pick_subtitle(result, provider=provider, label=label,
                            automatic=True)

    def _match_subtitle_choice(self, stored):
        """`(result, provider, label)` for a remembered choice, or None.

        Matched on language and source, never on the row's name or its
        url: `_name_subtitles` numbers rows by their position in *this*
        search ("Arabic 2 SubDL"), so the same subtitle is called
        something different whenever a source answers in a different
        order, and the urls are temporaries.

        **A source other than the remembered one is only ever accepted
        once the search is finished, and that is the whole of the
        owner's report of 5 September 2026** - "when I select a subtitle
        then close the app and reopen the same ep it is supposed to load
        the same subtitle but it does not", sent together with "make the
        Opensubtitle ... the auto loaded not the SubDL".

        `subtitles.search` reports each source as it lands
        (`on_partial`), so this runs several times per episode with a
        growing list, and the fallback below - "any row in the right
        language" - used to fire on the *first* batch that carried one.
        Measured cold on his own titles: the four sources answer between
        0.15s and 4.2s apart, so which one is in that first batch is a
        race. Whichever won it was taken, `_sub_auto_done` was set in the
        same breath, and the subtitle he had actually chosen - still in
        flight - could never be applied afterwards. Both halves of his
        report are that one line: the remembered pick was not loaded,
        and what was loaded was whoever answered first.

        Waiting costs nothing here. Returning None simply lets the next
        batch ask again, and the last batch always arrives (the worker
        emits a final one even when the search raises), so the fallback
        is reached in every case it used to be - just against the whole
        list rather than a fifth of it, and the whole list is ordered
        with OpenSubtitles at its head (subtitles.SOURCE_PRIORITY)."""
        final = bool(getattr(self, "_subs_search_done", False))
        dead = getattr(self, "_sub_auto_failed", set())
        rows = [s for s in self._subtitles
                if str(s.get("url") or "") not in dead]
        want_lang = str(stored.get("lang") or "").lower()
        want_source = str(stored.get("source") or "").lower()
        provider = stored.get("provider") or None

        if provider:
            # An AI-translated row: the stored provider names the
            # translator and the *source* names what it was translated
            # from. Only offered while that key is still configured -
            # _fetch_subtitle_worker would otherwise fail on every
            # episode with a message the user cannot act on from here.
            try:
                if ai_translate is None or provider not in ai_translate.providers_available():
                    self._sub_auto_done = True
                    return None
            except Exception:
                self._sub_auto_done = True
                return None
            feedstock = [s for s in rows
                         if not str(s.get("lang", "")).lower().startswith("ar")]
            best = next((s for s in feedstock
                         if str(s.get("source") or "").lower() == want_source),
                        None)
            if best is None and final:
                best = feedstock[0] if feedstock else None
            if best is None:
                return None
            translator = ai_translate.label(provider)
            index = feedstock.index(best) + 1
            # The same string the panel builds for this row, so the
            # highlight lands back on it (see _open_subtitle_panel).
            return best, provider, f"Arabic (AI) {index} {translator}"

        same_lang = [s for s in rows
                     if str(s.get("lang") or "").lower() == want_lang]
        if not same_lang:
            return None

        # **Which row, then which source, in that order.** A source
        # answers with several subtitles for one episode - his Reacher
        # S01E03 has three Arabic OpenSubtitles rows - so matching on the
        # source alone always took the first of them, whichever one he
        # had actually chosen. Measured over two searches a minute apart:
        # all three came back with identical urls and identical release
        # ids in identical order, so the row has a stable name and the
        # only reason it was not being used is that it was never stored.
        #
        # Four rungs, most specific first, and the bottom two are exactly
        # what this did before - so a record written by an older build
        # (no url, no release) behaves as it always has.
        want_url = str(stored.get("url") or "")
        want_release = str(stored.get("release") or "").strip().lower()
        same_source = [s for s in same_lang
                       if str(s.get("source") or "").lower() == want_source]

        best = None
        if want_url:
            # By the file, not the url: subtitles._rank now folds an
            # OpenSubtitles file's addon and site urls into one row, so a
            # pick remembered by its addon url is found under the site's.
            want_id = subtitles_module.row_identity(want_url)
            best = next((s for s in same_lang
                         if subtitles_module.row_identity(s.get("url")) == want_id),
                        None)
        if best is None and want_release:
            best = next((s for s in same_source
                         if str(s.get("release") or s.get("name") or "")
                         .strip().lower() == want_release), None)
        if best is None and (want_url or want_release) and not final:
            # The exact row is worth waiting the rest of the search for;
            # settling for a sibling is what produced the wrong subtitle.
            return None
        if best is None:
            best = same_source[0] if same_source else None
        if best is None:
            if not final:
                return None     # the remembered source may still answer
            best = same_lang[0]
        return best, None, (best.get("display_name") or best.get("release")
                            or "Subtitle")

    def _on_subtitle_file(self, path, label, run, quiet=False):
        if self._closing or run != self._run or self.handle is None:
            return
        try:
            # **Asynchronous, like every other track change.** `sub_add`
            # is a synchronous command through mpv's core, and the core
            # can be parked in a demuxer read on a torrent-backed stream
            # - so a subtitle pick could hold the UI thread, and with it
            # every paint, for as long as the swarm took. The visibility
            # write goes the same way. The style and delay setters are
            # property writes of their own and stay as they were: the
            # Map of 23 August 2026 measured a synchronous libmpv get
            # never exceeding 100ms even mid-stall.
            if hasattr(self.handle, "command_async"):
                self.handle.command_async("sub-add", str(path), "select")
                self.handle.command_async("set", "sub-visibility", "yes")
            else:                                   # pragma: no cover
                self.handle.sub_add(path, "select")
                self.handle["sub-visibility"] = True
            # Re-applied after the add, not before: a freshly selected
            # track starts from mpv's defaults, and an .ass needs the
            # scale lever rather than the font-size one.
            self._apply_sub_style()
            self._apply_sub_delay()
        except Exception:
            logs.exception("sub-add failed")
            self._finish_sub_toast("Subtitle Could Not Be Loaded")
            return
        # mpv accepts sub_add and then quietly leaves the old track
        # primary if it could not parse the file. Without this the panel
        # said "Subtitle Loaded", moved its highlight, and the picture
        # kept showing whatever was there before - which from the chair
        # reads as "the delay does nothing on this one".
        #
        # **Asked a moment later, not in the same breath.** Both commands
        # above are `command_async`, so this used to read the track list
        # in the microsecond after posting them - before mpv could
        # possibly have published the new track - and its own "a track
        # list mpv has not published yet is treated as success" default
        # then reported every load as loaded. Measured 5 September 2026
        # against his own cached Reacher S01E03 with a seek in flight:
        # the external track appears immediately but is `selected` only
        # by +0.2s, so the answer this gave was whichever side of that
        # gap it happened to land on - a coin flip standing in for a
        # check. `_confirm_subtitle_loaded` polls instead, and re-issues
        # the add once before giving up, so "it did not load" becomes
        # either a subtitle or a sentence saying why.
        # The row's name as the list now calls it: the Arabic rows are
        # renumbered when the fit pass reorders them (_renumber_arabic),
        # possibly while this one was downloading under its old number.
        row, provider = getattr(self, "_sub_row", None) or (None, None)
        if row is not None and not provider and row.get("display_name") \
                and not row.get("local_path"):
            label = row["display_name"]
        self._subtitle_label = label
        # **Kept so a reload can put it back.** His ask, 11 September
        # 2026: "when I reload the ep, make sure to re-load the subtitles
        # were used". R re-opens the file in the same mpv core
        # (reload_source -> _play_stream -> _load_into_mpv), and a
        # `loadfile` drops every externally added track - so the
        # subtitle that was on screen a second ago was simply gone, with
        # `_sub_auto_done` already set so nothing would bring it back.
        # Filed against the episode it belongs to, because the next
        # episode's subtitle is a different file (see _reapply_subtitle).
        self._loaded_sub = {"path": path, "label": label,
                            "season": self.season, "episode": self.episode}
        self._confirm_subtitle_loaded(path, label, run, quiet=quiet)
        return

    def _reapply_subtitle(self):
        """Put the loaded subtitle back after the file was re-opened.

        Runs at the first frame of every load. Does nothing on a fresh
        episode (nothing has been loaded yet), nothing when mpv already
        has the track (the ordinary case - this is not a reload), and
        nothing when its text has gone. What is left is exactly the
        case his report names: the same episode, re-opened, with a
        subtitle that was showing before and is not now.

        `_on_subtitle_file` is the whole re-add - sub-add, the style,
        the delay, and `_confirm_subtitle_loaded` polling until mpv has
        actually taken it - so the reload uses the identical path the
        first load did rather than a second copy of it."""
        record = getattr(self, "_loaded_sub", None)
        if not record or self.handle is None or self._closing:
            return
        if (record.get("season"), record.get("episode")) != (self.season, self.episode):
            return              # it belonged to a different episode
        path = str(record.get("path") or "")
        if self._external_sub_state(path) is True:
            return              # still loaded; this was not a reload
        if not path or not self._restore_sub_file(path):
            self._loaded_sub = None
            return
        logs.info(f"subtitle: re-adding {record.get('label')!r} after a reload")
        self._on_subtitle_file(path, record.get("label") or "Subtitle",
                               self._run, quiet=True)

    # How long mpv is given to publish a freshly added subtitle track,
    # and how often it is asked. 2.0s is eight times the 0.2s measured
    # above, which leaves room for a core parked on a torrent read.
    SUB_CONFIRM_MS = 120
    SUB_CONFIRM_S = 2.0

    def _confirm_subtitle_loaded(self, path, label, run, retried=False,
                                 quiet=False):
        """Watch for mpv to actually take the file, then say so.

        Runs on a timer rather than in line: the answer does not exist
        yet at the moment sub-add is posted (see _on_subtitle_file), and
        blocking the UI thread to wait for it is exactly what the async
        commands were introduced to avoid."""
        deadline = time.monotonic() + self.SUB_CONFIRM_S

        def check():
            if self._closing or run != self._run or self.handle is None:
                timer.stop()
                return
            state = self._external_sub_state(path)
            if state is True:
                timer.stop()
                self._drop_sub_file(path)
                # **Silent when nobody asked.** `quiet` is the automatic
                # re-add after a reload (_reapply_subtitle): the subtitle
                # was already on screen a second ago, and finish_toast
                # raises a *fresh* box when there is no live one to
                # finish - so every R press would have popped "Subtitle
                # Loaded" in the corner for something the user did not
                # do. A failure below still says so.
                if not quiet:
                    self._finish_sub_toast("Subtitle Loaded")
                    # A fresh load, not the re-add after a reload: that
                    # one keeps the delay it already has.
                    self._start_sub_sync(path, run)
                self._remember_subtitle_choice()
                self._open_owed_page()      # a machine's took a person's place
                if self._panel is not None                         and getattr(self._panel, "kind", "") == "subs":
                    self._open_subtitle_panel(rebuild=True)
                return
            if time.monotonic() < deadline:
                return                  # not published yet; ask again
            timer.stop()
            if not retried:
                # One more go. mpv refuses a sub-add outright while its
                # core is mid-reconfigure, and that is precisely when
                # this fires - the seat's seek lands 0.3s earlier (see
                # his log of 5 September 2026).
                logs.warning("subtitle: mpv had not taken the track after "
                             f"{self.SUB_CONFIRM_S:.0f}s; adding it again")
                try:
                    self.handle.command_async("sub-add", str(path), "select")
                    self.handle.command_async("set", "sub-visibility", "yes")
                    self._apply_sub_style()
                    self._apply_sub_delay()
                except Exception:
                    logs.exception("the second sub-add failed")
                self._confirm_subtitle_loaded(path, label, run, retried=True,
                                              quiet=quiet)
                return
            logs.warning(f"subtitle: mpv would not select {os.path.basename(path)} "
                         f"({label})")
            self._finish_sub_toast("That Subtitle Could Not Be Read")

        timer = QTimer(self)
        timer.setInterval(self.SUB_CONFIRM_MS)
        timer.timeout.connect(check)
        timer.start()
        self._sub_confirm_timer = timer


    def _remember_subtitle_choice(self):
        """File the pick that just loaded, so the next episode and the
        next session open on it (see load_subtitle_choice)."""
        choice, self._pending_sub_choice = self._pending_sub_choice, None
        if not choice:
            return
        result, provider, label = choice
        local = str((result or {}).get("local_path") or "")
        if local:
            # **A browsed file is this episode's alone.** It is cut
            # against one episode's timing, so it is filed against the
            # episode and deliberately *not* against the title: the
            # title-level record is what carries a choice forward to
            # the next episode, and carrying a file there would offer a
            # subtitle for the wrong one. `kind` is what
            # _apply_remembered_track dispatches on, the same field
            # _remember_embedded_sub writes.
            try:
                save_sub_prefs(self.entry, self.season, self.episode,
                               self._sub_delay, self._sub_size,
                               self._sub_pos_offset,
                               choice={"kind": "file", "path": local,
                                       "lang": "", "source": "This device",
                                       "provider": None, "label": label})
            except Exception:
                logs.exception("Could not remember the subtitle file")
            return
        try:
            # **The row, not just its source.** `source` alone was the
            # whole identity, and a source answers with several rows: his
            # Reacher S01E03 has *three* Arabic OpenSubtitles subtitles,
            # so picking the second or the third and re-opening the
            # episode loaded the first - "still loads the wrong
            # subtitle", 5 September 2026.
            #
            # `url` and `release` are both stored because they fail
            # differently. Measured over two searches the same minute,
            # OpenSubtitles' three rows came back with identical urls
            # (`.../src-api/file/1957535672`) and identical release ids
            # in identical order - so for that source the url *is* a
            # stable name, contrary to the assumption written into
            # load_subtitle_choice. It is not for all of them, which is
            # why the release name is kept beside it and why
            # _match_subtitle_choice still falls back to the source.
            recipe = {"lang": str((result or {}).get("lang") or "").lower(),
                      "source": str((result or {}).get("source") or ""),
                      "url": str((result or {}).get("url") or ""),
                      "release": str((result or {}).get("release")
                                     or (result or {}).get("name") or ""),
                      "provider": provider, "label": label}
            save_subtitle_choice(self.entry, **recipe)   # url/release ride along
            # **And against this episode**, beside its delay, size and
            # position. The title-level record above is what carries a
            # choice *forward* to the next episode; this one is what
            # brings back exactly what was watched when the same episode
            # is opened again - a different question, and the one the
            # owner asked on 28 August 2026.
            save_sub_prefs(self.entry, self.season, self.episode,
                           self._sub_delay, self._sub_size,
                           self._sub_pos_offset, choice=recipe)
        except Exception:
            # Never fatal: the subtitle is loaded and playing either way.
            logs.exception("Could not remember the subtitle choice")

    # ---- subtitle sync (helpers/sub_sync) ---------------------------
    #
    # His Silicon Valley S04E08, 17 November 2026: the Arabic he picked
    # was 50.2s late on his MAX WEB-DL, and the only cure was typing
    # -50.2 into Delay. Each fresh outside subtitle is now measured
    # against the file's own text tracks and the delay set from that.
    # How long the measurement keeps asking while the file's index is not
    # on disk yet. The engine fetches the index before playback
    # (_index_pieces), so this is a backstop, not the usual wait.
    SUB_SYNC_WAIT_S = 120.0
    SUB_SYNC_POLL_S = 4.0
    # A stored delay at least this long, with no mark saying the sync set
    # it, is taken as the sync's (_keeps_own_delay). The longest real
    # shift measured is Silicon Valley S04E08's 50.2s; his own nudges are
    # tenths of a second.
    HAND_DELAY_MAX_S = 60.0

    def _keeps_own_delay(self, result):
        """Whether this pick is the one this episode was last watched
        with *and* he set a delay for it himself (a sync's own is measured
        again - see the note below).
        That delay stands; measuring again would overwrite a correction
        he may have made by hand on top of the sync."""
        try:
            stored = load_sub_prefs(self.entry, self.season, self.episode) or {}
            delay = float(stored.get("delay") or 0.0)
            if abs(delay) < 0.05:
                return False
            # **Only his own delay stands** (14 December 2026). The sync
            # applied -242.00s to Taisho Otome Fairy Tale 09 against a
            # signs track (sub_sync._spoken), saved it, and this check then
            # kept it on every later open as "a delay already set for this
            # subtitle" - the wrong answer frozen in. A delay the sync set
            # and he has not touched since is measured again; a record from
            # before the marker counts as the sync's when it is minutes
            # long, which no press of a 0.1s stepper reaches.
            synced = stored.get("sync_delay")
            if synced is not None:
                if abs(delay - float(synced)) < 0.05:
                    return False
            elif abs(delay) >= self.HAND_DELAY_MAX_S:
                return False
            choice = stored.get("choice") or {}
            local = str((result or {}).get("local_path") or "")
            if local:
                return local == str(choice.get("path") or "")
            want = subtitles_module.row_identity(choice.get("url"))
            return bool(want) and want == subtitles_module.row_identity(
                (result or {}).get("url"))
        except Exception:
            return False

    def _start_sub_sync(self, path, run):
        # A delay already set for this pick is still measured: one delay
        # cannot be right for a subtitle cut for a broadcast (sub_sync.
        # segments - his E08 +4.0s by hand was 3.4s early for its first
        # seven minutes), so only that answer may replace it
        # (_on_sub_synced).
        media = self._sync_media()
        if not media:
            logs.info("subtitle sync: no file on this disk or link to measure against")
            return
        playing = str(getattr(self, "_playing_path", "") or "")
        finished = bool(playing) and "://" not in playing
        # What the voice check (helpers/speech_sync) needs, read here on
        # the UI thread: the runtime, and whether there is a centre
        # channel to listen to.
        self._sync_voice = (float(getattr(self, "_duration", 0.0) or 0.0),
                            int(self._mpv_number("audio-params/channel-count") or 0),
                            bool(self._sync_skip))
        self._spawn(self._sub_sync_worker, str(path), media, finished, run,
                    self._sync_token, self._delay_edits)

    def _sync_media(self):
        """What the sync measures against: the file on this disk, or the
        link mpv is playing when that is somebody else's server.

        A debrid link used to be "no file on this disk" and the end of
        it - 18 of the 25 subtitles his log of 11-13 December left
        unmeasured. helpers/remote_file reads its head and index by
        ranged GETs instead (sub_sync.reference_starts)."""
        local = self._local_media_path()
        if local:
            return local
        playing = str(getattr(self, "_playing_path", "") or "")
        return playing if sub_sync.is_remote(playing) else ""

    def _sub_sync_worker(self, path, media, finished, run, token, edits):
        """Never raises; always reports, so a measurement is never lost
        silently (integrations.md: a thread must emit something)."""
        result = text = None
        try:
            text = self._sub_texts.get(path) or (
                subtitles_module.read_file(path) if subtitles_module else None)
            # Whole lines, start and end: the sync scores how much of each
            # line's time on screen the file's own lines cover.
            cues = subtitles_module.parse(text or "")
            stop = time.monotonic() + self.SUB_SYNC_WAIT_S
            began = time.monotonic()
            while True:
                result = sub_sync.measure(cues, media, finished=finished)
                # A link's index is all there from the first read; only a
                # file still arriving can gain one by asking again.
                waiting = (result.get("verdict") == "no-reference"
                           and result.get("reason") == "no text track indexed"
                           and not finished and not sub_sync.is_remote(media))
                if not waiting or time.monotonic() >= stop:
                    break
                if self._closing or run != self._run or token != self._sync_token:
                    return
                time.sleep(self.SUB_SYNC_POLL_S)
            result["waited_s"] = round(time.monotonic() - began, 1)
            if result.get("verdict") == "segments":
                # The retimed copy is written here, off the UI thread, in
                # the subtitle's own format (sub_sync.retime_text keeps
                # styling and numbering); mpv is handed it on the UI side.
                fixed = sub_sync.retime_text(text, result["parts"])
                suffix = "ass" if str(path).lower().endswith(".ass") else "srt"
                result["retimed_path"] = self._write_subtitle(fixed, suffix)
                result["source_path"] = str(path)
        except Exception:
            logs.exception("subtitle sync: the worker failed")
            result = {"verdict": "no-reference", "reason": "error"}
        self._work.sub_synced.emit(result, run, token, media, edits)
        self._voice_check(result, text if result else None, media, finished,
                          run, token, edits)

    def _voice_check(self, result, text, media, finished, run, token, edits):
        """The second step: is the subtitle, as it is now timed, with the
        voice? (helpers/speech_sync - his Family Guy S13E09: the file's
        own English, and so the Arabic matched to it, ~0.4s early.)

        Runs on the sync worker after the first answer is on screen, and
        reports as one more `sub_synced` with verdict "speech", which
        _on_sub_synced adds to whatever delay is then set. Not for a
        torrent still arriving (its windows are not on disk) or a delay
        he set himself, which stands - unless the subtitle was just
        retimed in parts, which put the delay back to 0."""
        try:
            if not text or self._closing or run != self._run \
                    or token != self._sync_token:
                return
            duration, channels, kept = getattr(self, "_sync_voice", (0.0, 0, False))
            verdict = (result or {}).get("verdict")
            if not (finished or sub_sync.is_remote(media)):
                logs.info("speech sync: not on a torrent still arriving")
                return
            from helpers import remote_file, speech_sync
            source = remote_file.unwrap(media)[0] if sub_sync.is_remote(media) else media
            began = time.monotonic()
            if verdict == "segments" or (verdict == "synced" and not kept):
                # **Once per file, against the file's own English.** The
                # subtitle now matches that track, so how far the track is
                # from the voice is the correction - and it is the same for
                # every subtitle matched to it. Measured per pick it took
                # ~30s, and his second pick on Family Guy S13E09 (11:32:56)
                # threw the first one's answer away before it landed.
                cache = self.__dict__.setdefault("_voice_fixes", {})
                key = sub_sync.file_name(media)
                if key not in cache:
                    refs = sub_sync.reference_starts(media, finished=finished)
                    track = (result or {}).get("track")
                    reference = refs.get(track) or (max(refs.values(), key=len)
                                                    if refs else [])
                    cache[key] = (speech_sync.correction(reference, source,
                                                         duration, channels)
                                  if reference else None)
                fix = cache[key]
            elif verdict == "no-reference" and not kept:
                delay = float(getattr(self, "_sub_delay", 0.0) or 0.0)
                shown = [c["start"] + delay for c in subtitles_module.parse(text)]
                fix = speech_sync.correction(shown, source, duration, channels)
            else:
                return
            if fix is None or self._closing or run != self._run \
                    or token != self._sync_token:
                return
            self._work.sub_synced.emit(
                {"verdict": "speech", "shift": fix,
                 "waited_s": round(time.monotonic() - began, 1)},
                run, token, media, edits)
        except Exception:
            logs.exception("speech sync: the worker failed")

    def _on_sub_synced(self, result, run, token, media, edits):
        if self._closing or run != self._run or token != self._sync_token:
            return
        result = result or {}
        logs.info(f"subtitle sync: {sub_sync.describe(result)} on "
                  f"{sub_sync.file_name(media)} after {result.get('waited_s', 0)}s")
        if media != self._sync_media():
            logs.info("subtitle sync: the source changed while measuring; not applied")
            return
        if edits != self._delay_edits:
            logs.info("subtitle sync: the delay was changed by hand meanwhile; not applied")
            return
        verdict = result.get("verdict")
        if verdict == "segments":
            self._apply_sub_segments(result, run)
            return
        if verdict == "speech":
            fix = float(result.get("shift") or 0.0)
            self._sub_delay = round(self._sub_delay + fix, 2)
            self._sync_set_delay = self._sub_delay
            self._apply_sub_delay()
            self._update_stepper("set_delay_text", self._delay_text())
            self._remember_sub_prefs(synced=True)
            show_toast(self._toast_anchor(),
                       f"Subtitle Timing Matched to the Voice ({fix:+.1f}s)")
            return
        if self._sync_skip:
            logs.info("subtitle sync: kept the delay already set for this "
                      f"subtitle ({self._sub_delay:+.2f}s)")
            return
        if verdict != "synced":
            # Whatever the sync set before was measured for another
            # subtitle; nothing says it fits this one.
            self._drop_sync_delay(f"this subtitle measured {verdict}")
        if verdict == "other-cut":
            show_toast(self._toast_anchor(),
                       self.WRONG_SHOW_TEXT if self._maybe_wrong_show()
                       else "This Subtitle Is Timed for Another Version")
            return
        if verdict != "synced":
            return
        shift = float(result.get("shift") or 0.0)
        if abs(shift - self._sub_delay) < 0.05:
            return              # already where it belongs
        self._sub_delay = round(shift, 2)
        self._sync_set_delay = self._sub_delay
        self._apply_sub_delay()
        self._update_stepper("set_delay_text", self._delay_text())
        self._remember_sub_prefs(synced=True)
        if shift:
            show_toast(self._toast_anchor(),
                       f"Subtitle Timing Matched to This Video ({shift:+.1f}s)")

    def _drop_sync_delay(self, why):
        """Put a delay the sync set back to 0, unless he has moved it since.

        **A measured delay is that subtitle's, not the episode's** (14
        December 2026). His Taisho Otome Fairy Tale 09: the sync set
        -242.00s for the Athbul-Khayal row, he went back to the
        Crunchyroll row that had been right - measured "another version",
        so nothing was set and the -242s stayed on it - and then to the
        file's own English, which carried it too, and was saved with it.
        The file's own tracks are on the file's clock by definition, and an
        outside subtitle the sync could not place has no measured delay."""
        synced, self._sync_set_delay = self._sync_set_delay, None
        if synced is None or abs(self._sub_delay - synced) >= 0.05 \
                or abs(self._sub_delay) < 0.05:
            return
        logs.info(f"subtitle sync: the {self._sub_delay:+.2f}s it set before "
                  f"is dropped - {why}")
        self._sub_delay = 0.0
        self._apply_sub_delay()
        self._update_stepper("set_delay_text", self._delay_text())
        self._remember_sub_prefs()

    def _apply_sub_segments(self, result, run):
        """Swap the loaded subtitle for its retimed copy and zero the
        delay: the times in the file are now this video's, part by part.

        The copy is loaded with quiet=True, so it is not measured again
        and says nothing of its own; the old track is removed so the
        panel does not list the same subtitle twice. The pick stays the
        same row - only the file under it changed - so a reopen fetches
        the original again and measures it again (the delay stored is 0,
        so _keeps_own_delay does not stand in the way)."""
        new_path = str(result.get("retimed_path") or "")
        old_path = str(result.get("source_path") or "")
        if not new_path or not os.path.isfile(new_path):
            return
        try:
            for track in list(self.handle.track_list or []):
                name = track.get("external-filename")
                if (track.get("type") == "sub" and name and old_path and
                        os.path.normcase(os.path.abspath(str(name)))
                        == os.path.normcase(os.path.abspath(old_path))):
                    self.handle.command_async("sub-remove", str(track.get("id")))
        except Exception:
            logs.exception("subtitle sync: could not remove the untimed copy")
        self._sub_delay = 0.0
        self._sync_set_delay = None
        self._on_subtitle_file(new_path, getattr(self, "_subtitle_label", "")
                               or "Subtitle", run, quiet=True)
        self._update_stepper("set_delay_text", self._delay_text())
        self._remember_sub_prefs()
        parts = result.get("parts") or []
        logs.info(f"subtitle sync: retimed in {len(parts)} parts "
                  f"({sub_sync.describe_parts(result)}) and loaded with delay 0")
        show_toast(self._toast_anchor(),
                   f"Subtitle Timing Matched to This Video ({len(parts)} Parts)")

    # ---- the rows made for this file (13 December 2026) ---------------
    #
    # His "why is only Opensubtitles 7 timed correctly?? on the Hobbit!",
    # then "auto pick also list first! both!". His file is the EXTENDED
    # cut, and of the film's 58 Arabic rows the ones timed for it cannot be
    # told by name (sub_sync.fit's note). So once the search has finished,
    # the Arabic rows are downloaded and measured against the file's own
    # text track; the ones timed for it are listed first and the best of
    # them is loaded - unless he picked something himself, turned
    # subtitles off, or the file carries Arabic of its own.
    #
    # What it costs, measured on the Hobbit: a download is ~1.1s from
    # OpenSubtitles and sub_sync.fit 0.03s a row. The rows come in the
    # search's order (OpenSubtitles first, then the release-name rank), so
    # its four extended rows are among the first twelve and the pass stops
    # there (FIT_ENOUGH) - about four seconds on three workers. SubDL
    # gives out a number of downloads a day (subtitles._REFUSED_UNTIL), so
    # it is asked for FIT_SOURCE_CAP rows at most, and every file fetched
    # is kept for the pick that follows (subtitles._FETCHED).
    FIT_WORKERS = 3
    FIT_MAX_ROWS = 20
    FIT_ENOUGH = 3
    FIT_SOURCE_CAP = {"SubDL": 3}
    # How long a torrent still arriving may take to bring its index in
    # before the pass gives up and the first row is loaded as before.
    FIT_REF_WAIT_S = 20.0
    FIT_BUDGET_S = 40.0
    # A loaded row that fits stays unless another fits this much better.
    FIT_BETTER = 0.1

    def _reset_sub_fit(self):
        """A new episode: nothing measured, nothing picked."""
        self._fit_token = getattr(self, "_fit_token", 0) + 1
        self._sub_fit = {}
        self._fit_media = ""
        self._fit_done = False
        self._fit_pick_url = ""
        self._sub_hand_pick = False
        self._sub_row = None
        # The file this episode was last watched with, once it is back on.
        self._sub_kept_id = ""

    def _fit_of(self, item):
        """The fit pass's verdict on one row, or None if not measured."""
        if subtitles_module is None or not self._sub_fit:
            return None
        return self._sub_fit.get(
            subtitles_module.row_identity((item or {}).get("url")))

    def _fit_sorted(self, items):
        """The rows made for this file first (best first), then the rows
        not measured, then those timed for another version - each group
        in the search's own order.

        A machine translation is timed off the English it was made from,
        so it fits as well as anything (SubtitleCat, 20 December 2026):
        among the rows that fit, a person's translation leads it."""
        def key(pair):
            index, item = pair
            verdict = self._fit_of(item)
            if verdict is None:
                return (1, 0, 0.0, index)
            if verdict.get("fits"):
                return (0, 1 if item.get("translated") else 0,
                        -float(verdict.get("share") or 0.0), index)
            return (2, 0, 0.0, index)
        return [item for _index, item in sorted(enumerate(items), key=key)]

    def _renumber_arabic(self):
        """Name the Arabic rows 1, 2, 3... in the order the list draws
        them, across sources ("Arabic 1 OpenSubtitles", "Arabic 2 SubDL").

        His ask, 13 December 2026, once the rows made for the file went
        to the top: "make them appear named as from 1 not from their
        original numbers, to make it clear!" - the list read Arabic 8,
        11, 7, 10, 12. Other languages keep _name_subtitles' numbering.

        The name is the row's identity on screen (the highlight compares
        it with _subtitle_label), so the row that is loaded or loading
        keeps its highlight under its new number: matched by its file
        (row_identity), never by its old name."""
        if subtitles_module is None:
            return
        rows = self._fit_sorted([s for s in self._subtitles
                                 if subtitles_module.is_arabic_code(s.get("lang"))])
        row, provider = getattr(self, "_sub_row", None) or (None, None)
        mine = subtitles_module.row_identity((row or {}).get("url")) \
            if row is not None and not provider else ""
        for number, item in enumerate(rows, start=1):
            old = item.get("display_name")
            item["display_name"] = (f"{item.get('language_name') or 'Arabic'} "
                                    f"{number} {item.get('source') or 'Unknown'}")
            if mine and subtitles_module.row_identity(item.get("url")) == mine:
                if self._subtitle_label in (old, row.get("display_name")):
                    self._subtitle_label = item["display_name"]
                row["display_name"] = item["display_name"]

    def _maybe_start_fit(self):
        """Measure this episode's Arabic rows against the file on screen,
        once per file. Asked when the search finishes and when the source
        changes; does nothing until both a search and a file are there."""
        if self._closing or subtitles_module is None \
                or not self._subs_search_done:
            return
        media = self._sync_media()
        if not media or media == self._fit_media:
            return
        rows = [s for s in self._subtitles
                if subtitles_module.is_arabic_code(s.get("lang"))]
        if not rows:
            return
        self._fit_token += 1
        self._fit_media = media
        measured, self._sub_fit = bool(self._sub_fit), {}
        self._fit_done = False
        # The last file's order went with its verdicts, and its numbers have
        # to go too: after a source change the list read Arabic 4, 5, 6, 7, 3
        # until the pass ended, 9-16s later (2 January 2027).
        if measured:
            self._renumber_arabic()
            if self._panel is not None \
                    and getattr(self._panel, "kind", "") == "subs":
                self._open_subtitle_panel(rebuild=True)
        playing = str(getattr(self, "_playing_path", "") or "")
        finished = bool(playing) and "://" not in playing
        current = (self._sub_row or (None, None))[0]
        self._spawn(self._sub_fit_worker, rows, current, media, finished,
                    self._run, self._fit_token)

    def _fit_order(self, rows, current):
        """Which rows to measure, in order: the one on screen first (so it
        is known whether it fits), then the search's order, within the
        caps."""
        # By the file, not the dict: the row on screen was picked from an
        # earlier batch of the search, so it is an equal copy, not the
        # list's own object. Kept apart by `is`, it was measured twice and
        # counted twice towards FIT_ENOUGH - the frozen build's pass on
        # the Hobbit stopped at 9 rows and never measured rows 10 and 11,
        # both made for that cut (13 December 2026).
        mine = subtitles_module.row_identity((current or {}).get("url")) \
            if current is not None else None
        ordered = sorted(rows, key=lambda r: subtitles_module.row_identity(
            r.get("url")) != mine)
        picked, per_source = [], {}
        for row in ordered:
            if len(picked) >= self.FIT_MAX_ROWS:
                break
            cached = subtitles_module.cached_text(row) is not None
            if not cached and subtitles_module.refused(row.get("url")):
                continue
            source = str(row.get("source") or "")
            cap = self.FIT_SOURCE_CAP.get(source)
            if cap is not None and not cached:
                if per_source.get(source, 0) >= cap:
                    continue
                per_source[source] = per_source.get(source, 0) + 1
            picked.append(row)
        return picked

    def _fit_stale(self, run, token):
        return self._closing or run != self._run or token != self._fit_token

    def _sub_fit_worker(self, rows, current, media, finished, run, token):
        """Never raises; always reports - an empty answer when there is
        nothing to measure against - so the auto pick is never left
        waiting on a pass that died."""
        results = {}
        began = time.monotonic()
        measured = 0
        try:
            stop = began + self.FIT_REF_WAIT_S
            while True:
                refs = sub_sync.reference_lines(media, finished=finished)
                if refs or finished or sub_sync.is_remote(media) \
                        or time.monotonic() >= stop:
                    break
                if self._fit_stale(run, token):
                    return
                time.sleep(self.SUB_SYNC_POLL_S)
            prepared = sub_sync.prepare(refs)
            if prepared:
                order = self._fit_order(rows, current)

                def one(row):
                    try:
                        text = subtitles_module.fetch(
                            row, net.deadline_in(SUBTITLE_BUDGET_S), polite=True)
                        if not text:
                            return row, None
                        return row, sub_sync.fit(subtitles_module.parse(text),
                                                 prepared)
                    except Exception:
                        logs.exception("subtitle fit: one row failed")
                        return row, None

                fits = 0
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(self.FIT_WORKERS) as pool:
                    for start in range(0, len(order), self.FIT_WORKERS):
                        if self._fit_stale(run, token):
                            return
                        if fits >= self.FIT_ENOUGH \
                                or time.monotonic() - began > self.FIT_BUDGET_S:
                            break
                        batch = order[start:start + self.FIT_WORKERS]
                        for row, verdict in pool.map(one, batch):
                            key = subtitles_module.row_identity(row.get("url"))
                            if verdict is None or key in results:
                                continue
                            measured += 1
                            fits += bool(verdict.get("fits"))
                            verdict["name"] = (row.get("display_name")
                                               or row.get("release") or "?")
                            results[key] = verdict
            made = sorted((v for v in results.values() if v.get("fits")),
                          key=lambda v: -v["share"])
            logs.info(
                f"subtitle fit: {measured} of {len(rows)} Arabic rows measured "
                f"on {sub_sync.file_name(media)} in "
                f"{time.monotonic() - began:.1f}s - "
                + (f"{len(made)} made for it ("
                   + ", ".join(f"{v['name']} {v['share']:.0%}" for v in made[:5])
                   + ")" if made else
                   "none made for it" if prepared else "no text track to measure by"))
        except Exception:
            logs.exception("subtitle fit: the worker failed")
        if not self._fit_stale(run, token):
            self._work.sub_fit.emit(results, run, token, media)

    # His Mission: Yozakura Family S01E01, 25 December 2026: six Arabic
    # files measured, none fitting, and each pick said "Another Version"
    # while the video was another anime.
    WRONG_SHOW_TEXT = "No Subtitle Fits - This May Be the Wrong Show, Try Another Source"
    WRONG_SHOW_ROWS = 3

    def _maybe_wrong_show(self):
        """Whether the video itself is the likelier mistake: several
        subtitles measured, none made for it, and nothing in the release's
        name says it is this title. A release that does carry the name is
        an ordinary other cut, and is not accused."""
        verdicts = list(self._sub_fit.values())
        if not self._fit_done or len(verdicts) < self.WRONG_SHOW_ROWS \
                or any(v.get("fits") for v in verdicts):
            return False
        try:
            from helpers import release_names
            texts = [sub_sync.file_name(self._sync_media())]
            if 0 <= self._stream_index < len(self._streams):
                stream = self._streams[self._stream_index] or {}
                texts.append(streams_module._release_name(
                    str(stream.get("title") or "")))
            names = release_names.names_of(self.entry)
            return not any(release_names.is_release_of(self.entry, text, names)
                           for text in texts)
        except Exception:
            logs.exception("subtitle fit: the wrong-show check failed")
            return False

    def _on_sub_fit(self, results, run, token, media):
        if self._fit_stale(run, token) or media != self._sync_media():
            return
        self._sub_fit = dict(results or {})
        self._fit_done = True
        self._renumber_arabic()
        if self._panel is not None and getattr(self._panel, "kind", "") == "subs":
            self._open_subtitle_panel(rebuild=True)
        if self._maybe_wrong_show():
            logs.info("subtitle fit: nothing fits and the release does not name "
                      f"this title - {sub_sync.file_name(media)}")
            show_toast(self._toast_anchor(), self.WRONG_SHOW_TEXT)
        if not self._auto_fit_pick():
            self._open_owed_page()

    def _auto_fit_pick(self):
        """Load the row made for this file, when nothing of his stands in
        the way. True when a pick was started.

        Stands aside for: a pick of his own or Off (this episode), any
        track inside the file being on (his remembered embedded pick, or
        the file's own Arabic, which _auto_select_arabic_track takes), an
        AI translation, a file off his disk. A row already loaded stays
        when it fits too. With nothing loaded and nothing measured to fit,
        the list's first Arabic row is loaded - his first ask of this
        pass: Arabic when the file has none of its own."""
        if self._closing or self._sub_hand_pick or not self._fit_done \
                or subtitles_module is None:
            return False
        muxed = self._muxed_subs()
        if any(t.get("selected") for t in muxed) or any(
                subtitles_module.is_arabic_code(t.get("lang")) for t in muxed):
            return False
        current, provider = self._sub_row or (None, None)
        if provider or (current or {}).get("local_path"):
            return False
        dead = getattr(self, "_sub_auto_failed", set())
        ranked = self._fit_sorted(
            [s for s in self._subtitles
             if subtitles_module.is_arabic_code(s.get("lang"))
             and str(s.get("url") or "") not in dead])
        if not ranked:
            return False
        best = ranked[0] if (self._fit_of(ranked[0]) or {}).get("fits") else None
        if current is not None:
            if best is None:
                return False            # nothing known to be better
            if subtitles_module.row_identity(current.get("url")) == \
                    subtitles_module.row_identity(best.get("url")):
                return False
            mine = self._fit_of(current) or {}
            # A machine translation gives way to a person's that fits -
            # unless it is the one this episode was last watched with,
            # which may have been his choice (the record does not say).
            machine = (current.get("translated") and not best.get("translated")
                       and subtitles_module.row_identity(current.get("url"))
                       != getattr(self, "_sub_kept_id", ""))
            if mine.get("fits") and not machine and mine.get("share", 0.0) >= \
                    self._fit_of(best)["share"] - self.FIT_BETTER:
                return False
        target = best or ranked[0]
        verdict = self._fit_of(target) or {}
        name = target.get("display_name") or target.get("release") or "Subtitle"
        was = (current or {}).get("display_name") or "nothing"
        logs.info(f"subtitle fit: auto-picking {name} "
                  + (f"(made for this video, {verdict['share']:.0%})" if best
                     else "(nothing measured to fit; the list's first)")
                  + f" - was {was}")
        self._fit_pick_url = str(target.get("url") or "")
        self._pick_subtitle(
            target, label=name, automatic=True,
            toast_text=("Switching to a Subtitle Made for This Video..."
                        if current is not None and best else "Loading Subtitle..."))
        return True

    def _external_sub_state(self, path):
        """Has mpv taken the file handed to sub-add?

        Three answers, not two, and that is the point: True (it is in the
        track list and selected), False (listed but not selected - mpv
        parsed nothing usable), and **None for "it has not said yet"**,
        which is the state that used to be reported as success.

        `_external_sub_selected` returned a bare bool and treated an
        unpublished track list as loaded, on the reasoning that refusing
        on a race would be a false alarm on every fast machine. That is
        true, and the fix is to ask again rather than to guess - see
        _confirm_subtitle_loaded, which is the only caller."""
        try:
            tracks = list(self.handle.track_list or [])
        except Exception:
            return None
        subs = [t for t in tracks if t.get("type") == "sub"]
        target = os.path.normcase(os.path.abspath(str(path)))
        for track in subs:
            name = track.get("external-filename")
            if not name:
                continue
            if os.path.normcase(os.path.abspath(str(name))) == target:
                return bool(track.get("selected"))
        return None                 # not in the list yet

    def _on_failed(self, message, run):
        if self._closing or run != self._run:
            return
        # **An automatic pick that failed must not end the episode's
        # subtitles.** `_pick_subtitle` sets `_sub_auto_done` before the
        # row is known to work, so one unfetchable row - a url a source
        # has since expired, a host refusing this connection - left the
        # episode with no subtitle at all and nothing to retry it, which
        # is indistinguishable from the auto-apply never having run. The
        # row is written off, the door re-opens, and the next best match
        # in the same search is tried; when there is none, this settles
        # exactly where it used to.
        failed_url, self._sub_auto_url = getattr(self, "_sub_auto_url", ""), ""
        if failed_url:
            self._sub_auto_failed.add(failed_url)
            self._sub_auto_done = False
            self._pending_sub_choice = None
            logs.warning(f"subtitle: the remembered pick failed ({message}); "
                         f"trying the next match")
            self._sub_row = None
            # A row the fit pass chose: the next row made for this file
            # before the remembered one (which may be timed for another).
            if failed_url == self._fit_pick_url and self._auto_fit_pick():
                return
            self._auto_apply_subtitle()
            # By the row, not _sub_auto_done: that is set as well when there
            # is no remembered pick at all, and "Loading Subtitle..." was
            # then left up with nothing loading.
            if self._sub_row is not None:
                return      # a replacement is loading; its toast owns the box
            if self._open_owed_page():
                return
            # Nothing left to try. A site out of downloads is the reason
            # worth giving, whichever row happened to fail last.
            message = next(filter(None, (
                subtitles_module.limit_message(row)
                for row in (self._subtitles or [])
                if row.get("url") in self._sub_auto_failed)), message)
        # A subtitle pick's sticky toast is the one box the user is
        # already watching, so a failure goes *into* it rather than
        # beside it - otherwise "Loading Subtitle..." sits there for its
        # full two minutes with the reason in a box that has faded.
        if getattr(self, "_sub_toast", None) is not None:
            self._finish_sub_toast(message)
            return
        show_toast(self._toast_anchor(), message)

    def _set_subtitle_count(self, count):
        # The subtitles button is icon-only now, so the count rides in the
        # tooltip rather than in the label it no longer has. The panel
        # itself still shows the full list; this is only the at-a-glance
        # "are there any" hint on hover.
        if count is None:
            self.subs_btn.setToolTip("Arabic subtitles")
        else:
            self.subs_btn.setToolTip(f"Arabic subtitles ({count} found)")

    def _update_source_display(self, stream=None):
        """Refresh the resolution pill and the trailing source name.

        The pill carries the resolution (opening the drill-down); the
        muted label beside it carries which addon/site the stream came
        from. Split so the buffering note can borrow the label without
        clobbering the resolution."""
        if stream is None and 0 <= self._stream_index < len(self._streams):
            stream = self._streams[self._stream_index]
        stream = stream or {}
        quality = (stream.get("quality") or "").strip()
        self.res_pill.setText(quality.upper() if quality else "AUTO")
        # **What is playing, not who listed it** - the owner's ask, 23
        # August 2026: no provider or addon name anywhere in the UI. This
        # printed "Torrentio"/"Anime Tosho", which says nothing about the
        # picture on screen; it now says what the file is (codec, bit
        # depth, dynamic range), read off the release name. The `source`
        # field is untouched on the stream dict - _switch_stream still
        # matches on it to keep a hand-picked provider across episodes.
        from windows.details import _codec_label
        self.source_label.setText(_codec_label(
            stream.get("source"), quality, stream.get("title")))
        self._refresh_title_label()

    def _audio_language_preference(self):
        """Which audio language this entry should open on.

        The owner's ask, 22 August 2026: anime in Japanese, films and
        series in English. It is a *preference*, never a requirement -
        a release carrying neither keeps whatever mpv chose, which is
        the same behaviour every episode had before this existed.

        Both spellings of each, because releases disagree: ISO 639-2
        ("jpn", "eng") is what mkvmerge writes and what AnimeTosho's
        multi-sub groups ship, while 639-1 ("ja", "en") turns up on
        direct-URL sources and web rips."""
        kind = str((self.entry or {}).get("type") or "").strip().lower()
        if kind == "anime":
            return ("jpn", "ja", "jp", "jpa")
        # **A film or series that *is* anime opens in Japanese too.** The
        # type alone said English for Demon Slayer: Infinity Castle (a
        # Movie), so alang asked for a track the release did not have and
        # mpv kept the Spanish one it opened on - the owner's report, 24
        # August 2026. Cinemeta's genres and country decide (see
        # stremio.looks_anime): carried on the entry by the details page
        # when it has them, else learned by this page's own meta fetch.
        # getattr, because __init__ asks this before every field exists
        # (the download panel's default audio is chosen early) - measured
        # 24 August 2026: the anime branch above returned first, so
        # Frieren played while every Movie and Series raised
        # AttributeError here and the player never opened.
        hint = getattr(self, "_anime_hint", None)
        if hint is None:
            try:
                from helpers import stremio
                entry = self.entry or {}
                if entry.get("genres") or entry.get("country"):
                    hint = stremio.looks_anime(entry)
            except Exception:
                hint = None
        if hint:
            return ("jpn", "ja", "jp", "jpa")
        return ("eng", "en")

    # Title words that mark an audio track as a language when its `lang`
    # tag is absent or wrong - dual-audio rips routinely name the track
    # ("AAC English", "ITA 5.1") without tagging it, and mpv's `alang`
    # only ever reads the tag. Keyed by the preference tuple's first
    # element (_audio_language_preference).
    _AUDIO_TITLE_WORDS = {
        "eng": ("english", "eng"),
        "jpn": ("japanese", "jpn", "jap"),
    }
    # And words that mark a track as the one *not* to auto-pick even in
    # the right language - a commentary or described-video mix. Never a
    # hard exclusion: when it is the only match it still beats a track
    # in the wrong language.
    _AUDIO_AVOID_WORDS = ("commentary", "description", "descriptive",
                          "narration")

    def _apply_remembered_track(self):
        """Re-select the muxed subtitle track - or re-load the subtitle
        file - this episode was watched with, the moment the file lists
        its tracks.

        The owner, 4 September 2026: "when I close the app it saves the
        position delay and the size but does not load the subtitle was
        selected!". _apply_remembered_subtitle answers the same question
        for a *downloaded* subtitle and cannot answer this one - it
        returns immediately when there are no search results, and an
        embedded track needs none.

        Matched on language and title rather than on the stored `sid`:
        mpv numbers tracks per file, so the id means nothing if the next
        play of this episode picks a different release. A release with
        two Arabic tracks (signs and full) is told apart by the title,
        which is why _remember_embedded_sub carries it; with no title to
        go on, the first track of that language is the answer.

        Once per file, and never over a hand pick made in the meantime.
        """
        if self._closing or self._sub_auto_done or self._remembered_track_done:
            return
        if not self._tracks:
            return
        self._remembered_track_done = True
        try:
            stored = (load_sub_prefs(self.entry, self.season,
                                     self.episode) or {}).get("choice") or {}
        except Exception:
            return
        kind = str(stored.get("kind") or "")
        if kind == "file":
            # A file he browsed to last time (_browse_subtitle_file).
            # Re-offered only while it is still where he left it - a
            # path into a folder that has since been cleared out must
            # fail quietly and leave this episode's own search to
            # answer, not raise a box at him mid-open.
            path = str(stored.get("path") or "")
            if not path or not os.path.isfile(path):
                # Nothing claimed this episode, so the search's own
                # auto-apply still gets to answer (_sub_auto_done is
                # deliberately left alone).
                return
            row = self._file_sub_row(path)
            logs.info(f"subtitle: re-loading the file {row['display_name']}")
            # automatic=True so that a file which has since become
            # unreadable is written off and the door re-opens for the
            # search's own best match - see _on_failed.
            self._pick_subtitle(row, label=row["display_name"], automatic=True)
            return
        if kind != "embedded":
            return
        want_lang = str(stored.get("lang") or "").lower()
        want_title = str(stored.get("title") or "").strip().lower()
        subs = self._muxed_subs()       # never a file this app loaded
        same_lang = [t for t in subs
                     if str(t.get("lang") or "").lower() == want_lang]
        track = None
        if want_title:
            track = next((t for t in same_lang
                          if str(t.get("title") or "").strip().lower()
                          == want_title), None)
        track = track or (same_lang[0] if same_lang else None)
        if track is None:
            return          # this release does not carry it - leave it alone
        if track.get("selected"):
            self._sub_auto_done = True
            return
        self._sub_auto_done = True
        self._pick_track("sid", track)

    def _local_media_path(self) -> str:
        """The real file behind what is playing, or "".

        mpv's own `path` when that is a file on this disk, and otherwise
        the file the torrent engine is writing for the release on
        screen - a stream URL names no bytes, but the engine's store
        does, and everything that wants to read *inside* the container
        (the muxed subtitle tracks) needs the file, not the URL.

        Empty for a debrid link or any other direct HTTPS source: those
        are somebody else's server and there is no local copy at all.
        Never raises - every caller treats "" as "nothing to offer"."""
        path = str(getattr(self, "_playing_path", "") or "")
        if path and "://" not in path:
            return path
        info_hash = self._playing_info_hash()
        if not info_hash:
            return ""
        try:
            from helpers import torrent_engine
            return str(torrent_engine.playing_file_path(info_hash) or "")
        except Exception:
            return ""

    def _embedded_feedstock(self):
        """Text subtitle tracks inside the playing file the AI can
        translate from.

        The owner, 4 September 2026: "if there is En embedded then add it
        as an option so that AI can translate from, not just
        Opensubtitles!" - a release that already carries English should
        not send the app out to a search for text it is already holding.

        Only a local file, and only text codecs: helpers/mkv_subs says
        why on both counts. Arabic tracks are left out - they are the
        answer, not the feedstock, and the Arabic column already lists
        them.

        Read once per file and kept: the track list is 4ms on a 1.78GB
        file (measured) but this is asked on every panel rebuild.

        **And a streamed release counts, which is the whole of his ask
        of 11 September 2026** - "make the Make Arabic (AI) also
        translate from the embedded not just the Opensubtitles". It
        never did for him, and the reason was one line: `_playing_path`
        is mpv's `path`, which for every torrent play is
        `http://127.0.0.1:PORT/...`, and `mkv_subs.usable` correctly
        refuses a URL. But the engine is writing that release to a real
        file as it goes, and the Tracks element is at the head of a
        Matroska, so the list is free whatever the rest of the file is
        doing - measured on his own store the same day, seven subtitle
        tracks including English off a 1.7GB ToonsHub release in
        **0.00s**. Whether the *blocks* are all there is a different
        question, and it is asked at the moment one is picked rather
        than here (see _fetch_subtitle_worker).
        """
        path = self._local_media_path()
        if not path or not mkv_subs.usable(path):
            return []
        if getattr(self, "_embedded_subs_for", None) == path:
            return self._embedded_subs
        rows = []
        try:
            for track in mkv_subs.list_tracks(path):
                lang = str(track.get("lang") or "").lower()
                if (subtitles_module is not None
                        and subtitles_module.is_arabic_code(lang)):
                    continue
                name = (track.get("title") or lang or "Subtitle").strip()
                rows.append({"source": "In this file", "lang": lang,
                             "embedded_track": int(track.get("number") or 0),
                             "format": "srt",
                             "display_name": f"{name} (in this file)",
                             "release": name})
        except Exception:
            logs.exception("Could not list the file's subtitle tracks")
            rows = []
        # English first: it is the language the translator reads best
        # and the one he named. The rest keep the file's own order.
        rows.sort(key=lambda r: 0 if str(r["lang"]).startswith("en") else 1)
        self._embedded_subs_for = path
        self._embedded_subs = rows
        return rows

    def _mark_open(self, name):
        """Note a milestone of this page's first open. Never raises and
        never grows past the handful of names below."""
        marks = getattr(self, "_open_marks", None)
        if marks is None or len(marks) > 12:
            return
        marks.append((str(name), time.monotonic()))

    def _say_open_marks(self):
        """One line saying what the open cost, then stop measuring.

        Milliseconds from the page being constructed, so the number
        beside a name is when that thing happened rather than how long
        it took - which is what names a gap. Written once per page."""
        marks, self._open_marks = getattr(self, "_open_marks", None), None
        if not marks or len(marks) < 2:
            return
        base = marks[0][1]
        try:
            logs.info("player open: " + ", ".join(
                f"{name}={1000 * (when - base):.0f}ms"
                for name, when in marks[1:]))
        except Exception:
            pass

    def _wanted_slang(self) -> str:
        """The muxed subtitle language to open the file with, or "".

        Read **before** the mpv core exists, because that is the whole
        point: a track selected at open costs nothing and the same track
        selected a minute later freezes a streamed picture for tens of
        seconds (video_backend.subtitle_language_options has the
        numbers).

        The answer is exactly what `_auto_select_arabic_track` and
        `_apply_remembered_track` would have arrived at afterwards, so
        the behaviour is unchanged and only its timing moves:

          * a remembered **embedded** pick names its own language;
          * a remembered *downloaded* pick (or an AI translation) owns
            the episode instead - it is fetched and `sub-add`ed, which
            never refresh-seeks - so nothing muxed is asked for;
          * with nothing remembered at all, Arabic, which is the
            standing rule ("when loading the source that has ar in
            embedded translations, make it auto select and load it").

        Fails soft to "" - the file then opens with `sid: no` exactly as
        every version before this did."""
        try:
            stored = ((load_sub_prefs(self.entry, self.season,
                                      self.episode) or {}).get("choice")
                      or load_subtitle_choice(self.entry))
        except Exception:
            return ""
        if stored:
            if str(stored.get("kind") or "") != "embedded":
                return ""       # a downloaded file answers this episode
            return str(stored.get("lang") or "").strip().lower()
        return "ara"

    def _auto_select_arabic_track(self):
        """Select an embedded Arabic subtitle track the moment the file
        lists one - the owner, 24 August 2026: "when loading the source
        that has ar in embedded translations, make it auto select and
        load it when I play directly" (and the pick now *prefers*
        releases that carry one - streams.arabic_rank).

        This deliberately narrows the standing "no embedded track is
        auto-selected, ever" rule (video_backend's `sid: no`) to
        everything that is not Arabic: that rule existed because English
        and Chinese tracks kept burning themselves over the picture,
        and an Arabic track is the one the whole subtitle apparatus
        exists to find. A remembered choice still outranks it: whatever
        the owner picked last time (_auto_apply_subtitle) or picks now
        (_pick_subtitle / _subtitles_off sets _sub_auto_done) is never
        overridden - this fills the silence before either speaks, and
        only once per episode."""
        if self._closing or self._arabic_track_done:
            return
        try:
            # **This episode's record as well as the title's.** They can
            # disagree: `_subtitles_off` deletes the title-level record
            # (Off has to stick for the *next* episode) and leaves the
            # episode's own `choice` where it is. Reading only the title
            # then let an embedded Arabic track claim the episode -
            # `_sub_auto_done` - seconds before the subtitle search that
            # would have restored the remembered pick had even started,
            # since track-list arrives long before the first frame.
            stored = ((load_sub_prefs(self.entry, self.season,
                                      self.episode) or {}).get("choice")
                      or load_subtitle_choice(self.entry))
        except Exception:
            stored = None
        if stored:
            return          # the remembered pick owns this episode
        track = next(
            (t for t in self._muxed_subs()
             if subtitles_module is not None
             and subtitles_module.is_arabic_code(t.get("lang"))), None)
        if track is None or track.get("selected"):
            if track is not None:
                self._arabic_track_done = True
            return
        self._arabic_track_done = True
        self._sub_auto_done = True      # embedded Arabic is the answer
        self._pick_track("sid", track)

    def _apply_audio_default(self):
        """Move to the preferred audio language, once per loaded file.

        mpv's own `alang` (set in _start) does this at open time and is
        the mechanism that matters; this is the second half, for the
        releases it cannot help with - a track whose `lang` mpv did not
        match but whose own metadata names the language, and the case
        where alang was applied before a later track joined the list.

        **Once per file, and that is not an optimisation.** mpv re-emits
        `track-list` on every `sub_add` and on every track change,
        including the ones the user makes in the tracks panel - so a
        version of this that ran on each emission would silently drag an
        English pick back to Japanese a beat after it was made."""
        if self._audio_default_done or self.handle is None:
            return
        audio = [t for t in self._tracks if t.get("type") == "audio"]
        if not audio:
            return          # nothing published yet; a later emission has it
        current = next((t for t in audio if t.get("selected")), None)
        if current is None:
            return          # mpv has not settled on one yet
        self._audio_default_done = True
        pick = self._preferred_audio_track(audio, current)
        if pick is not None and pick is not current:
            self._pick_track("aid", pick)

    def _preferred_audio_track(self, audio, current):
        """The track playback should move to, or None to keep `current`.

        The owner's report this exists for, 23 August 2026: House of the
        Dragon S01E03 auto-played in Italian. The file that did it is
        readable in his own stream cache (S01E03 "Secondo del suo nome"
        ITA.ENG WEB-DLMux, MeM.GP - 434MB pulled, so it genuinely
        played) and its track table, read straight off those bytes, is:
        audio 1 `ita`, flagged default; audio 2 **no language tag, no
        title at all** - the English track. `alang=eng,en` matches
        nothing there, mpv's default-flag choice (Italian) stood, and
        the old exact `lang == "eng"` walk here also found nothing. Its
        swarm was dead when re-tried (nothing in 60s), so the failure
        and the fix were both proven through the real player on a
        fabricated container of exactly that shape, plus a variant
        whose English track is titled "AAC English" - Italian under
        the shipped logic, English under this one, same files.

        Hence three layers, in trust order: the lang tag as written,
        the tag's base ("en-US" is English), then the track's own
        *title* ("AAC English", "ENG") - and when nothing names the
        language at all, a track carrying *no* language information
        beats a selection explicitly tagged with the wrong one, which
        is precisely the MeM.GP case. A commentary/described mix loses
        to a clean one even when both match."""
        wanted = self._audio_language_preference()
        title_words = self._AUDIO_TITLE_WORDS.get(wanted[0], ())

        def lang_of(track):
            return str(track.get("lang") or "").strip().lower()

        def tag_match(track):
            raw = lang_of(track)
            if not raw:
                return False
            # Exact first, then the base of a BCP-47-ish tag: releases
            # write "en-US", "en_GB", even "eng-Atmos".
            return raw in wanted or re.split(r"[-_]", raw, 1)[0] in wanted

        def title_match(track):
            title = str(track.get("title") or "").lower()
            return any(re.search(r"\b" + word + r"\b", title)
                       for word in title_words)

        def avoid(track):
            title = str(track.get("title") or "").lower()
            return any(word in title for word in self._AUDIO_AVOID_WORDS)

        def matches(track):
            return tag_match(track) or title_match(track)

        # The pick already speaks the language and is not a commentary:
        # nothing to do. (A matching commentary is only left when no
        # clean match exists - checked below.)
        if matches(current) and not avoid(current):
            return None
        candidates = [t for t in audio if matches(t)]
        if candidates:
            # Clean mixes before commentary, a real tag before a title
            # guess, the container's default flag before container order.
            candidates.sort(key=lambda t: (avoid(t), not tag_match(t),
                                           not t.get("default"),
                                           t.get("id") or 0))
            return None if candidates[0] is current else candidates[0]
        # Nothing names the language at all. If mpv's own pick is
        # explicitly tagged some *other* language, a track with no
        # language information ("Track 2") is the better guess for an
        # entry whose type says what the owner watches it in - a known
        # miss loses to an unknown. An untagged current stays: there is
        # nothing that says any other track beats it.
        cur = lang_of(current)
        if cur and cur not in ("und", "mul", "zxx", "unknown"):
            unknown = [t for t in audio
                       if lang_of(t) in ("", "und", "unknown")]
            clean = [t for t in unknown if not avoid(t)]
            unknown = clean or unknown
            if unknown:
                unknown.sort(key=lambda t: (not t.get("default"),
                                            t.get("id") or 0))
                return unknown[0]
        return None     # nothing better than what mpv chose

    def _update_audio_pill(self):
        """The audio-language pill follows the selected audio track."""
        audio = [t for t in self._tracks if t.get("type") == "audio"]
        selected = next((t for t in audio if t.get("selected")), None)
        lang = str((selected or {}).get("lang") or "").strip()
        self.audio_pill.setText(lang.upper() if lang else "AUDIO")
        self.audio_pill.setVisible(bool(audio))
        self._refresh_title_label()

    # ---- playback ----------------------------------------------------
    def _play_stream(self, index, resume_at=None, solo=False):
        if self.handle is None or not self._streams:
            return
        # A handle whose process has died is replaced here rather than
        # loaded into - see _create_handle. Here and not only in
        # reload_source because the Sources panel and _try_next_source
        # arrive by this path too.
        if self._handle_dead() and not self._create_handle():
            return
        index = max(0, min(index, len(self._streams) - 1))
        stream = self._streams[index]
        if stream.get("kind") == "drm":
            self._show_drm(stream)
            return
        self._stream_index = index
        # Only over a running picture. During startup this used to run
        # unconditionally, and _hide_status drops the loading backdrop -
        # measured live (Demon Slayer, Next pressed, 23 August 2026):
        # the reset put the frame up instantly, the prefetched source
        # list answered ~0.2s later, this hide tore the frame down, and
        # _show_loading_soon's 350ms grace left the window blank at
        # +0.35s. While the first frame is still owed, the frame stays;
        # a stale dead-end box is repainted into the loading state
        # instead of everything going dark.
        if not self._awaiting_first_frame:
            self._hide_status()
        elif self._status_visible() and not self._loading_visible:
            self._show_loading()
        self._update_source_display(stream)

        # A torrent arrives without a url on purpose: the streaming
        # server has to be given the release's trackers before it can
        # serve anything, and doing that for all thirty-odd results at
        # lookup time would announce to every tracker for things nobody
        # is going to watch. So it happens here, for the one chosen
        # stream - off the UI thread, because it can also have to start
        # the server.
        if self._needs_preparing(stream) and streams_module:
            self._show_loading_soon("Connecting to the source...")
            # Worked out here, on the UI thread, and *before* the
            # release is created - see _prime_seat.
            self._spawn(self._prepare_stream_worker, index, resume_at,
                        self._run, solo, self._prime_seat(resume_at))
            return

        self._load_into_mpv(stream, resume_at)

    def _needs_preparing(self, stream) -> bool:
        """Whether this release has to be handed to the engine before it
        can be played.

        **A url on the stream is not proof it still works, and that is
        the owner's "changing the source inside the vid playing does not
        work gets stuck, but if I go back to the ep list and choose the
        source it loads".** The two paths differ in exactly one way: the
        episode list builds a fresh list out of `find_streams`, whose
        rows carry no url, while the player *writes the prepared stream
        back* into `self._streams[index]` (see _on_stream_prepared). So
        the second time a release is picked from the panel it already
        has one - and `_switch_stream` has meanwhile called
        `_release_playing_torrent`, which takes that very torrent out of
        the session. `torrent_engine.stream_url` then serves nothing at
        that address (it answers None for a hash it no longer holds),
        mpv opens a route with no torrent behind it, and the page waits
        for a first frame that cannot arrive.

        So a *local engine* url is only trusted while the engine still
        has the torrent. A direct link - a debrid download, an http
        source - does not depend on the session at all and is left
        alone; re-preparing one would spend a debrid round trip to be
        handed back the same address."""
        url = stream.get("url") or ""
        info_hash = stream.get("info_hash")
        if not url:
            return bool(info_hash)
        if not info_hash or "127.0.0.1" not in url:
            return False
        try:
            from helpers import torrent_engine
            return torrent_engine.stream_url(info_hash) is None
        except Exception:
            return False

    # How long an episode or a film runs when nothing has said: what the
    # race divides a release's size by to know the rate playback needs
    # (streams.playable_rate). Anime episodes are 24 minutes; a live-
    # action series episode 45; a film about 105. Over-estimating the
    # runtime under-estimates the bitrate and lets a too-slow lane win,
    # so each is on the short side of its kind.
    RUNTIME_GUESS_S = {"anime": 24 * 60, "series": 45 * 60, "movie": 105 * 60}

    def _runtime_hint(self, prime=(None, None)):
        """Seconds this title runs, best known: the file already open
        (a switch mid-episode), the resume record's duration, or the
        kind's usual length."""
        try:
            if float(self._duration or 0.0) > 0:
                return float(self._duration)
        except (TypeError, ValueError):
            pass
        try:
            total = float((prime or (None, None))[1] or 0.0)
            if total > 0:
                return total
        except (TypeError, ValueError, IndexError):
            pass
        kind = str((self.entry or {}).get("type") or "").strip().lower()
        if kind == "movie":
            return float(self.RUNTIME_GUESS_S["movie"])
        if kind == "anime":
            return float(self.RUNTIME_GUESS_S["anime"])
        return float(self.RUNTIME_GUESS_S["series"])

    def _prime_seat(self, resume_at):
        """`(seconds, total)` the engine should fetch first, or
        `(None, None)`.

        Where playback is actually going to *begin*, which is not always
        what the caller asked for. A fresh episode is played with
        `resume_at=None` and only discovers its saved seat inside
        `_load_into_mpv`, by which time the torrent has already been
        created and has spent its first seconds pulling the head of the
        file - the head being precisely the part that is not going to be
        shown. That is the owner's "it takes ~10-30 sec then the vid
        plays", and telling the engine afterwards is worth nothing, so
        the record is read here instead.

        These are also the guards that decide whether the file *opens*
        at the seat at all now (_load_into_mpv reads its answer from
        here), which is what keeps the engine and mpv pointed at the
        same offset by construction - the engine must never be sent to
        prioritise an offset playback is then not going to start at."""
        if resume_at:
            return float(resume_at), float(self._duration or 0.0)
        try:
            record = load_resume(self.entry, self.season,
                                 self.episode) or {}
        except Exception:
            return None, None
        position = float(record.get("position") or 0.0)
        duration = float(record.get("duration") or 0.0)
        if position < RESUME_MIN_S:
            return None, None
        if duration and position > duration * RESUME_MAX_FRACTION:
            return None, None
        return position, duration

    def _prepare_stream_worker(self, index, resume_at, run, solo=False,
                               prime=(None, None)):
        """Never raises - a dead worker here leaves the page on
        "Connecting..." with nothing coming.

        Starts the chosen source *and* the untried ones behind it
        together, playing whichever delivers data first. A release's
        advertised seeder count says nothing about whether its swarm
        answers: one measured film claimed 2081 seeders and never
        completed a piece, and discovering that serially cost 45s before
        the next was even started. Raced, the healthy one arrives while
        the dead one is still failing. Measured end to end: 79.5s to
        12.8s on that film, 31.8s to 6.2s on an episode.

        Everything of the chosen resolution is handed over, not the next
        two: streams.prepare_fastest rolls through the list as attempts
        fail rather than waiting on a fixed batch, so a longer list
        costs nothing and is the difference between the race finding a
        live release and reporting that none of the first three were.

        Nothing is re-prepared afterwards. There used to be a serial
        `prepare(chosen)` behind the race for the case where it returned
        None - which is the case where that exact release had *just*
        failed, so it re-ran the whole wait to fail again.

        **`solo` turns the race off, and a deliberate pick sets it.**
        Racing is right when Atomic chose the source itself: a swarm's
        advertised seeders say nothing about whether it answers, and
        finding that out serially cost 45s. It is wrong when the *user*
        picked a release out of the source list, for two reasons
        measured on House of the Dragon S02E05: the six releases start
        together and split one connection, so the 1876-seeder release
        the owner deliberately chose downloaded at a sixth of the rate
        it could - "it takes ages to load" - and whichever of the six
        answered first is what played, quietly overriding the choice
        that `_play_stream_choice` promises not to re-rank. A solo pick
        that genuinely fails still falls through to _try_next_source,
        which races the rest as before."""
        # Every release this race proves dead, so the *next* attempt
        # does not walk them again - see _dead_hashes.
        failed = []
        try:
            chosen = self._streams[index]
            others = [] if solo else self._untried_first([
                s for i, s in enumerate(self._streams)
                if i != index and i not in self._dead_sources
                and s.get("kind") != "drm"
                and _canonical_quality(s.get("quality"))
                == _canonical_quality(chosen.get("quality"))])
            wanted_title = (self.entry or {}).get("title") or ""
            if solo:
                # **A hand-picked release is played, not raced.** It used
                # to go in as candidate 0 of a full race, on the measured
                # grounds that a dead pick otherwise cost 23s. That trade
                # is off: the owner, 23 August 2026 - "I changed the
                # source it reloaded and resumed correctly but with the
                # same video was playing in the 1st source ... the source
                # is not really changing". It was changing; the race was
                # handing back whichever release won, which for a second
                # pick is very often the same one that won the first
                # time. A pick the app can silently override is not a
                # pick.
                #
                # What makes this affordable now is that the reason for
                # racing it has largely gone: the debrid lane resolves a
                # cached release in about a second, and a dead pick is
                # bounded by the engine's own verdict (dead in ~3.5s,
                # connected-but-silent at data_wait_max, delivering up
                # to DELIVERING_CAP_S) before _try_next_source races
                # the rest of the list anyway. Not by SOLO_METADATA_
                # TIMEOUT + SOLO_DATA_WAIT: streams.prepare used to give
                # up on that sum (8s) while its engine arm was still
                # legitimately waiting, and the hand pick was replaced
                # by whatever the race behind it found - the owner's
                # Obsession report, 5 September 2026.
                stream = streams_module.prepare(
                    chosen, season=self.season, episode=self.episode,
                    title=wanted_title,
                    metadata_timeout=streams_module.SOLO_METADATA_TIMEOUT,
                    data_wait=streams_module.SOLO_DATA_WAIT,
                    # The soft extension the race lanes already have.
                    # The 4s+4s bound above was priced when metadata
                    # took seconds of its own and the swarm connected
                    # during it; the .torrent fast path now hands
                    # metadata over instantly, so the whole peer
                    # handshake has to fit inside the 4s data window -
                    # and an in-player source switch started answering
                    # "That Source Had No Peers" for swarms that were
                    # merely still connecting (the owner, 30 August
                    # 2026: switching inside the player fails where the
                    # same source from the episode list works). A lane
                    # that is actually receiving bytes at the soft
                    # deadline keeps it, up to the ordinary wait.
                    data_wait_max=streams_module.DATA_WAIT,
                    **_prime_kwargs(streams_module.prepare, prime))
            elif others and hasattr(streams_module, "prepare_fastest"):
                stream = streams_module.prepare_fastest(
                    [chosen] + others, season=self.season, episode=self.episode,
                    title=wanted_title, failed=failed,
                    **_prime_kwargs(streams_module.prepare_fastest, prime),
                    **_runtime_kwargs(streams_module.prepare_fastest,
                                      self._runtime_hint(prime)))
            else:
                # The last candidate, alone, on the same bounded budget.
                stream = streams_module.prepare(
                    chosen, season=self.season, episode=self.episode,
                    title=wanted_title,
                    metadata_timeout=streams_module.SOLO_METADATA_TIMEOUT,
                    data_wait=streams_module.SOLO_DATA_WAIT,
                    **_prime_kwargs(streams_module.prepare, prime))
            # Written before the emit, never after: a queued connection
            # delivers this to the UI thread only once the slot runs, so
            # the set is complete by the time _try_next_source reads it.
            self._dead_hashes.update(h for h in failed if h)
            self._work.stream_prepared.emit(stream, index, resume_at, run)
        except Exception:
            logs.exception("Preparing the stream failed")
            self._dead_hashes.update(h for h in failed if h)
            self._work.stream_prepared.emit(None, index, resume_at, run)

    def _on_stream_prepared(self, stream, index, resume_at, run):
        if run != self._run or self.handle is None:
            return
        if not stream or not stream.get("url"):
            reason = (stream or {}).get("reason") or ""
            # Said in the log: the owner's "connecting to source takes a
            # while, then buffering, then connecting to source again" (5
            # September 2026) arrived with nothing at all between the
            # hand-pick's pick_file line and the race that replaced it.
            try:
                failed = self._streams[index] if 0 <= index < len(self._streams) else {}
                logs.info(f"source {index} did not start ({reason or 'no reason'}): "
                          f"{str(failed.get('title') or '')[:90]!r}")
            except Exception:
                pass
            if reason == "no-engine":
                # Not a dead swarm and not worth walking the list for:
                # this build has no torrent engine at all, so every
                # source after it fails identically.
                self._finish_working("This Build Has No Torrent Engine")
                self._show_status(
                    "This build has no torrent engine, so torrent sources "
                    "can't be played.\nRebuild Atomic with libtorrent "
                    "installed, or pick a direct source from the list.")
                return
            # A dead swarm is common and is not worth showing the user:
            # a release can advertise hundreds of seeders and connect to
            # none (measured - 632 claimed, zero reached), while the next
            # one down starts in under a second. Walking the list is what
            # a person would do by hand, so do it for them rather than
            # stopping on the first dud.
            if self._try_next_source(index, resume_at=resume_at, reason=reason):
                return
            self._finish_working("No Source Would Start")
            self._show_status(
                "None of the sources for this would start.\n"
                "Try again in a moment, or pick one from the list.")
            return
        self._streams[index] = stream
        # **Only over a running picture** - the same guard _play_stream
        # carries 200 lines above, and for the same measured reason:
        # `_hide_status` drops the loading backdrop, and here it was
        # dropping it in the gap between "the source is ready" and "mpv
        # has decoded a frame of it".
        #
        # That gap is the whole of the owner's report of 4 September
        # 2026, "the player still hangs when reloading, in Qt before it
        # was perfect!". Photographed on the frozen build: pressing R
        # left the last frame on screen, unchanged, for ~3 seconds with
        # nothing saying anything - frames half a second apart are
        # pixel-identical - and then playback resumed correctly. The
        # loading frame reload_source asks for was going up and being
        # taken down again here, before the picture it was covering for
        # had arrived.
        #
        # Nothing is left stuck: _on_property calls _hide_status the
        # moment the first frame lands, which is what ends the wait
        # honestly rather than early.
        if not self._awaiting_first_frame:
            self._hide_status()
        # **The pinned resolution is *not* cleared here, and that is the
        # owner's "when I choose the 4K from inside the player, it loads
        # and plays then after sometime it auto loads the 1080P again".**
        # It used to be dropped the instant the pick loaded, on the
        # reasoning that the switch was over. It is not: a torrent that
        # stalls twenty minutes in re-enters _try_next_source, which with
        # no constraint walks from index 0 - the top-ranked source, which
        # is the preferred 1080p - so the 4K the user asked for was
        # quietly traded back for the resolution he had just left. A
        # resolution chosen by hand is a choice about the *episode*, so
        # it now holds until the episode changes (_begin_episode clears
        # it) or until nothing at that resolution will start at all, and
        # _try_next_source says so out loud before it crosses over.
        # _seat_now, not resume_at: the old source went on playing for
        # the whole peer hunt, so the position captured when the panel
        # row was clicked is behind where the user actually is.
        self._load_into_mpv(stream, self._seat_now(resume_at))

    # How many dead sources to walk past before giving up and saying so.
    # Bounded rather than open-ended: each attempt costs a create call
    # and a peer wait, and a title where the first several are all dead
    # is a title with a real problem, not one more retry away.
    MAX_SOURCE_ATTEMPTS = 5

    def _release_streams(self):
        """Give back every torrent this page added. Never raises - it
        runs from close_player, where an exception would leave the page
        half torn down."""
        try:
            from helpers import torrent_engine
        except Exception:
            return
        hashes = {s.get("info_hash") for s in (self._streams or [])
                  if s.get("info_hash")}
        hashes.update(getattr(self, "_dead_hashes", ()) or ())
        # Including anything warmed for an episode that will now never be
        # played - see _maybe_prewarm_next.
        hashes.update(getattr(self, "_prewarmed", ()) or ())
        for info_hash in hashes:
            try:
                torrent_engine.release(info_hash)
            except Exception:
                pass

    def _is_dead_hash(self, stream) -> bool:
        """Whether this release has already failed a race this episode -
        see _dead_hashes."""
        info_hash = (stream or {}).get("info_hash")
        return bool(info_hash) and info_hash in getattr(self, "_dead_hashes", ())

    def _untried_first(self, streams):
        """`streams`, with everything an earlier race already failed on
        moved to the back.

        **Moved, not dropped**, and that is deliberate. Dropping them was
        tried: a race tries up to RACE_WIDTH releases at once and rolls
        through more as they fail, and only the *index* it was asked for
        was being remembered, so the next attempt started another race
        over the same twenty dead releases at up to twelve seconds each
        (measured 22 August 2026 on House of the Dragon S02E06 - 52.6s
        across two attempts, the second re-walking the first's
        failures). But a failure here is not proof: six lanes share one
        connection, and a release that missed its data wait under that
        contention can very well answer when it is the only thing
        running. So it goes last rather than away, and the order is
        otherwise the ranking's."""
        fresh = [s for s in streams if not self._is_dead_hash(s)]
        stale = [s for s in streams if self._is_dead_hash(s)]
        return fresh + stale

    # What the player says a source did, by the engine's verdict on it -
    # see _why_replaced. (sentence for the loading frame, Title Case for
    # a toast.) The keys are streams.prepare's `reason` values plus the
    # seat watchdog's "stalled".
    _WHY_WORDS = {
        "no-peers": ("had no peers", "Had No Peers"),
        "no-metadata": ("never answered", "Never Answered"),
        "timeout": ("took too long to start", "Took Too Long To Start"),
        "wrong-episode": ("did not hold this episode",
                          "Did Not Hold This Episode"),
        "tiny-file": ("was not a real file", "Was Not A Real File"),
        "engine-failed": ("could not be served", "Could Not Be Served"),
        "stalled": ("stalled before its first frame",
                    "Stalled Before Its First Frame"),
    }

    def _why_replaced(self, failed_index, reason):
        """`(sentence, title)` saying whose source failed and how.

        The owner, 5 September 2026: "say why in the player when a hand
        pick was replaced or a source dropped" - his Obsession report
        ("the source I select did not play, instead played some 6 seeds
        source") was a hand pick walked past with one line in the log
        and nothing on screen. The verdict is the engine's own reason
        (streams.prepare), the subject is whether the row was his
        (_hand_pick_index, set by _switch_stream and a details-page
        pick) or Atomic's."""
        mine = (failed_index is not None
                and failed_index == getattr(self, "_hand_pick_index", None))
        who = ("Your pick", "Your Pick") if mine else ("That source", "That Source")
        what = self._WHY_WORDS.get(str(reason or ""),
                                   ("did not start", "Did Not Start"))
        return f"{who[0]} {what[0]}", f"{who[1]} {what[1]}"

    def _try_next_source(self, failed_index, resume_at=None, reason=None) -> bool:
        """Move to the next untried source after one failed to start.

        **`resume_at` is carried, and dropping it was the owner's "when
        I change from 1080P to 4K it starts from 0:00 not where I
        stopped".** The seat was never lost where anyone was looking for
        it: measured 22 August 2026 against the real widget and real
        mpv, `_switch_stream` captured 10.10s and handed it to the
        prepare worker intact. But a 4K pick whose swarm does not answer
        lands here, and this called `_play_stream(index)` with no
        resume - so the release it moved on to opened with
        `resume_at=None` and its first six time-pos readings were
        0.0, 0.1, 0.2, 0.3, 0.4, 0.5. The saved resume record cannot
        cover for it either: it lags by up to
        POSITION_SAVE_MS and does not exist at all in the first seconds
        of an episode.

        **Everything an earlier race already failed on goes last.** A
        race tries up to RACE_WIDTH releases at once and rolls through
        more as they fail, but only the *index* it was asked for was
        being recorded - so the next attempt started another race over
        the same twenty dead releases, at up to twelve seconds each
        (measured 22 August 2026 on House of the Dragon S02E06: 52.6s to
        a playable url across two attempts, the second re-walking the
        first's failures). They are still tried, once nothing untried is
        left - see _untried_first for why a failure under six-way
        contention is not proof that a release is dead.

        Returns False once there is nothing left worth trying, which is
        when the page finally says so out loud."""
        self._dead_sources.add(failed_index)
        if len(self._dead_sources) >= self.MAX_SOURCE_ATTEMPTS:
            return False
        # **A resolution the user chose by hand is a constraint, not a
        # preference.** Without it the walk starts at index 0 - the
        # top-ranked source, normally the preferred 1080p - so a failed
        # 4K pick quietly resumed the release that was already playing
        # and the switch looked like it had done nothing (see
        # _switch_stream).
        wanted = getattr(self, "_requested_quality", None)
        why = self._why_replaced(failed_index, reason)
        if failed_index == getattr(self, "_hand_pick_index", None):
            # Said again when the replacement's first frame lands, so
            # the answer to "what am I watching now?" is on screen at the
            # moment the question is asked - see _on_property.
            self._replaced_pick = why[1]
        if self._start_next_at(wanted, resume_at, why=why):
            return True
        if wanted is None or self._quality_given_up:
            return False
        # **Every release at the pinned resolution is dead, so cross over
        # - once, and say so.** Silently dropping to another resolution
        # is what the pin exists to stop; but the pin now survives a
        # successful load (see _on_stream_prepared), so "nothing at this
        # resolution will start" is no longer only a startup verdict - it
        # can arrive an hour in, and the alternative to crossing over is
        # a picture that stops for good. Saying which resolution went and
        # why is what makes it a report rather than the silent swap the
        # owner caught. Once per episode: _quality_given_up stops this
        # from re-announcing on every later stall.
        self._quality_given_up = True
        self._requested_quality = None
        return self._start_next_at(
            None, resume_at,
            note=f"No {'4K' if wanted == '2160p' else wanted.upper()} Source "
                 f"Would Start - Trying Another Resolution")

    def _start_next_at(self, wanted, resume_at, note=None, why=None) -> bool:
        """Start the best untried source, optionally held to one
        resolution. The walk itself; see _try_next_source for the policy
        around it.

        `note` replaces the usual "had no peers" line and is said whether
        or not a toast is already up - it carries news the user has to
        have (his chosen resolution is gone), not a progress note.

        `why` is `(sentence, title)` from _why_replaced: what the source
        being walked past actually did, and whose it was. It used to say
        "had no peers" for every reason there is, and only on the loading
        frame - which a running picture hides - so a hand pick replaced
        mid-episode was replaced in silence."""
        retry = []
        fallback = False
        order = list(range(len(self._streams)))
        if wanted is not None:
            order = [i for i in order
                     if _canonical_quality(self._streams[i].get("quality"))
                     == wanted]
        for index in order + [None]:
            if index is None:
                # Nothing untried left; take the best of what has
                # already failed once rather than giving up on an
                # episode whose swarms may simply have been busy.
                if not retry:
                    return False
                fallback = True
                index = retry[0]
            if index in self._dead_sources:
                continue
            if self._streams[index].get("kind") == "drm":
                continue
            if self._is_dead_hash(self._streams[index]) and not fallback:
                # Passed over on the first sweep, taken on the second -
                # see _untried_first for why a failed release is worth
                # one more try rather than being written off.
                retry.append(index)
                continue
            sentence, title = why or ("That source had no peers",
                                      "That Source Had No Peers")
            self._show_loading(f"{sentence}. Trying the next one...")
            # Said in the toast as well, not only through _show_loading:
            # over a running picture the loading frame is suppressed on
            # purpose (_show_backdrop), so on a switch this line was
            # written to a surface nobody could see. Whenever a picture
            # is up, then, not only when a switch toast already is.
            if note is not None:
                self._say_working(note)
            elif self._work_toast is not None or not self._awaiting_first_frame:
                self._say_working(f"{title} - Trying The Next One")
            try:
                logs.info(f"{sentence}; trying source {index}: "
                          f"{str(self._streams[index].get('title') or '')[:90]!r}")
            except Exception:
                pass
            self._play_stream(index, resume_at=self._seat_now(resume_at))
            return True
        return False

    def _seat_now(self, resume_at):
        """Where a switch should pick up, given what it asked for and
        where playback has since got to.

        The larger of the two, and that is not pedantry: a torrent switch
        spends seconds finding peers *while the old source keeps
        playing*, so the position captured at the moment the panel row
        was clicked is already behind by the time the new file is handed
        to mpv - resuming to it replays what was just watched. The old
        position is only trusted while a picture is actually up
        (`_awaiting_first_frame` false); mid-startup it is a leftover.

        Returns None rather than 0.0 for "nothing to resume to", because
        that is what `_load_into_mpv` reads as "ask the saved record"."""
        asked = float(resume_at or 0.0)
        live = 0.0 if self._awaiting_first_frame else float(self._position or 0.0)
        return max(asked, live) or None

    def _update_startup_status(self, creep=False):
        """Move the startup gauge to wherever startup actually is.

        Runs from three places: the ticker (with `creep`), mpv's
        cache-buffering-state events, and one-off moments (logo arrival,
        a file handed to mpv). It used to run *only* on the mpv events,
        and for an engine URL there is exactly one of those, already at
        100 - measured across a real 14.7s episode start, the fraction
        was written twice: 0.04 at logo arrival, 1.0 at the first frame.
        The owner read that (correctly) as the progress not working. The
        phases before mpv have real numbers of their own; the snapshot
        below reads them, and the ticker keeps the gauge visibly alive
        between readings."""
        if not self._awaiting_first_frame or self._closing:
            return
        # A dead-end message outranks progress: the ticker must never
        # paint the loading frame back over "no source would start".
        # _show_loading's no-logo fallback is the one _show_status whose
        # box is *itself* the loading state; it re-arms _loading_visible.
        if self._status_visible() and not self._loading_visible:
            return
        target, text = self._startup_snapshot()
        fraction = max(self._startup_fraction, target)
        if creep:
            # Between real readings the gauge still inches forward - a
            # bar parked on a milestone reads as hung even while the
            # phase behind it is genuinely working - but never more than
            # the headroom past what has actually been measured.
            fraction = min(fraction + STARTUP_CREEP,
                           target + STARTUP_HEADROOM)
        fraction = max(self._startup_fraction, min(fraction, 1.0))
        self._startup_fraction = fraction

        frame_up = (self.backdrop.isVisible()
                    or self._loading_delay.isActive())
        # **Unless the wait has stopped moving, in which case the logo
        # is no longer telling the truth.** The owner, 27 August 2026,
        # over a House of the Dragon screenshot: "the statistics seems
        # good but the vid is not playing". The stats in that shot said
        # exactly why - Speed "-", Buffer 0.0s, 8.88% complete off 21
        # peers - but the screen itself was a full-window poster with
        # nothing on it at all. Measured in a real player against a
        # source that never delivered: at 6s the text read "Looking for
        # a source...", and by 16s the frame was still up with the
        # status box hidden and no words anywhere.
        #
        # A silent logo is the right answer while the wait is *working*,
        # which is the ask this honours below. It is the wrong answer
        # once nothing is arriving, because then the fill has frozen and
        # the silence is all there is. So the words come back when the
        # measured target - not the creeping fraction, which always
        # inches - has not moved for STARTUP_SILENT_LIMIT_S.
        if target > self._startup_last_target + 0.001:
            self._startup_last_target = target
            self._startup_last_move = time.monotonic()
        stalled = (time.monotonic() - self._startup_last_move
                   > STARTUP_SILENT_LIMIT_S)
        if self.logo.has_logo() and not stalled:
            self.logo.set_fraction(fraction)
            # Drop the words the moment the logo can carry the message;
            # otherwise only put the frame up when it is not already -
            # _show_loading re-lays-out and re-raises native windows,
            # and doing that four times a second is its own flicker.
            if self._status_visible() or not frame_up:
                self._show_loading()
        elif text != self._startup_text or not frame_up:
            self._startup_text = text
            self._show_loading(text)

    def _startup_tick(self):
        self._update_startup_status(creep=True)

    def _startup_snapshot(self):
        """(target fraction, status text) for the phase startup is in.

        Real numbers first, in the order the phases happen: sources
        still being looked for; the torrent created but without metadata
        yet; peers found; the head of the file arriving - bytes against
        the engine's HEAD_BYTES, which is the window mpv's open is
        actually waiting on (measured: the longest stretch of a cold
        start, 9.1 of 14.7s, sits between handing mpv the URL and its
        one buffering report). mpv's own cache percent caps the scale;
        for an engine URL it was measured to arrive once, at 100, so it
        is the finisher, never the driver. A phase with nothing to
        measure returns a flat target and lets the drift say "alive"."""
        # A pending seat outranks the byte counters, because it is what
        # the wait is actually *for*. The owner watched a black screen
        # for 10-30s under a toast claiming it had resumed; a torrent
        # has to fetch the pieces at that offset before the picture can
        # come back, and saying so is the difference between "working"
        # and "broken".
        seat = self._resume_target
        if seat:
            return 0.55, f"Skipping to {_format_time(seat)}..."
        percent = getattr(self, "_buffering_percent", 0)
        # **Under 100 only.** At 100 mpv's cache is full and is not what
        # the wait is for: his 18 November report, "it says Buffering
        # 100% and stuck there for some time", was the engine stream's
        # reader blocked on a piece the swarm never sent (0.00MB/s), with
        # mpv's own cache reading 100 throughout. So a full cache hands
        # the words to the source's own numbers below.
        if 0 < percent < 100:
            return (0.92 + 0.08 * percent / 100.0,
                    f"Buffering... {int(percent)}%")
        if not self._streams_started:
            return 0.05, "Looking for a source..."
        try:
            stream = self._streams[self._stream_index] or {}
        except Exception:
            stream = {}
        # The hash of what is being started right now: _play_stream sets
        # _stream_index before it shows "Connecting...", and a race that
        # ends on a different release writes the winner back to this
        # same index before mpv is handed anything.
        info_hash = str(stream.get("info_hash") or "").strip().lower()
        engine_stream = (str(stream.get("kind") or "").lower() == "torrent"
                         and str(stream.get("engine") or "").lower() == "atomic")
        if percent >= 100:
            if not engine_stream:
                return 0.98, "Starting playback..."
            # What a full cache is still waiting on is the swarm, so say
            # how fast it is actually sending - "0.0 MB/s" is the truth
            # the old "100%" was hiding, and the stall watchdog walks to
            # the next source when it stays there.
            try:
                from helpers import torrent_engine
                rate = torrent_engine.payload_rate(info_hash) / 1e6
                peers = int((torrent_engine.stats(info_hash) or {})
                            .get("peers") or 0)
            except Exception:
                rate, peers = 0.0, 0
            return (0.92, f"Waiting for the source... {rate:.1f} MB/s"
                          f" from {peers} peer{'s' if peers != 1 else ''}")
        if not info_hash:
            # A direct URL: mpv is opening it and reports nothing until
            # its cache does. Park high enough that the drift stays shy
            # of the percent-driven band above.
            return 0.60, "Connecting to the source..."
        engine = None
        try:
            from helpers import torrent_engine
            if torrent_engine.available():
                engine = torrent_engine
        except Exception:
            engine = None
        if engine is None:
            return 0.20, "Connecting to the source..."
        try:
            progress = engine.file_progress(info_hash) or {}
        except Exception:
            progress = {}
        if progress:
            # Metadata is in (file_progress answers only past that
            # point), so the bytes of the chosen file are the truth.
            done = int(progress.get("done") or 0)
            if done > 0:
                head = float(getattr(engine, "HEAD_BYTES", 0)
                             or 12 * 1024 * 1024)
                # **Of the head, and said so.** This is how much of the
                # first HEAD_BYTES is in - not of the file - so a source
                # that had 12MB of a 3GB episode read "Buffering... 99%"
                # beside a download sitting at 16%, which is the owner's
                # report. Two different denominators wearing one label.
                #
                # The clamp is why it stuck at 99: min(99, ...) can never
                # say 100, so once the head was complete the number
                # froze there and the message never changed, however long
                # the wait after it ran. Now it counts to 100 and then
                # says what it is actually waiting for.
                share = min(1.0, done / head)
                if share >= 1.0:
                    return (0.90, "Starting playback...")
                return (0.42 + 0.48 * share,
                        f"Buffering the first seconds... {int(100 * share)}%")
            return ((0.40 if progress.get("peers") else 0.36),
                    "Finding peers for this source...\n"
                    "The first few seconds take longest.")
        try:
            # stats() answers before metadata does; keys are stored
            # lowercased and stats() does not lower its argument.
            peers = int((engine.stats(info_hash) or {}).get("peers") or 0)
        except Exception:
            peers = 0
        return ((0.30 if peers else 0.22), "Connecting to the source...")


    def _load_into_mpv(self, stream, resume_at=None):
        # A warmed release that is neither what is about to play nor the
        # warm-up for the episode after it is now dead weight competing
        # for the connection - hand it back before the picture starts.
        # This is the only place that can tell, because it is the only
        # place that knows which release actually won. (The one about to
        # play is protected inside _release_prewarmed.)
        self._release_prewarmed(keep=(self._prewarm_hash,))
        self._awaiting_first_frame = True
        if self._seek_preview is not None:
            self._seek_preview.reset()      # the old file's pictures
        # A new wait starts with no seek owed - a target left
        # over from the last episode must never land on this one.
        self._pending_start_seek = None
        self._buffering_percent = 0
        # A fresh file gets a fresh audio pick - see _apply_audio_default.
        self._audio_default_done = False
        self._mark_open("file handed to mpv")
        self._clear_seat()
        # **And a fresh muxed-subtitle language, before the file opens.**
        # The core outlives an episode, so `slang` set when the core was
        # made is the previous episode's answer - and this is the one
        # moment at which selecting a muxed track is free (see
        # video_backend.subtitle_language_options for the 19.2s it costs
        # a second later). Written every load, including "" for a title
        # whose answer is a downloaded file, so a stale language can
        # never carry into the next episode.
        if self.handle is not None:
            try:
                wanted = self._wanted_slang()
                for name, value in (
                        video_backend.subtitle_language_options(wanted)
                        or {"slang": "", "sid": "no"}).items():
                    self.handle[name.replace("_", "-")] = value
            except Exception:
                logs.exception("Could not set the subtitle language")
        self._update_startup_status()

        # Where this file should open: what the caller carried across a
        # switch, else the saved resume record (same guards as ever -
        # under RESUME_MIN_S there is nothing worth going back to, past
        # RESUME_MAX_FRACTION the episode is effectively finished; see
        # _prime_seat, the one place those guards live now). There used
        # to be a "Resume from 12:34?" bar with Resume and Start Over on
        # it; it is gone on purpose - the answer was Resume every single
        # time, and ignoring the question for twelve seconds meant
        # starting over, so the default was the option nobody wanted.
        seat = self._prime_seat(resume_at)[0]
        # This episode is now the one Continue goes back to, from its
        # first second rather than its thirtieth - see resume_point.
        mark_opened(self.entry, self.season, self.episode)

        # Headers before the load, not after: many of these hosts answer
        # 403 to a request without the Referer the page carried, and mpv
        # reads these options when it opens the url.
        headers = stream.get("headers") or {}
        url = stream.get("url") or ""
        try:
            fields = [f"{name}: {value}" for name, value in headers.items()
                      if name.lower() != "user-agent"]
            self.handle["http-header-fields"] = fields
            agent = next((v for k, v in headers.items() if k.lower() == "user-agent"), None)
            if agent:
                self.handle["user-agent"] = agent
            # **There used to be a stop here, and it was the hang.**
            # Re-loading a URL mpv already has open produces no `path`
            # *change*, so the gate below could not reopen - and the fix
            # for that was to stop first, driving `path` to None. But
            # `_stop_playback` is `command_async` and `loadfile` is
            # synchronous, and a synchronous command executes in mpv's
            # core ahead of an async one already queued: the stop landed
            # *after* the load and unloaded the file it had just opened,
            # leaving `path` None for good. That is the owner's "I
            # changed the source from inside the player and it got
            # stuck" (25 August 2026) - see `_on_file_loaded`, which now
            # opens the gate on mpv's own file-loaded event and makes
            # the identical-URL reload an ordinary case rather than one
            # needing a trick.
            #
            # `loadfile(..., "replace")` already replaces whatever is
            # playing, so nothing about mpv needed the stop either.
            #
            # The gate closes before the load is issued and reopens on
            # file-loaded, or when the observed `path` names this url -
            # see _file_ready.
            self._file_ready = False
            self._loading_url = url
            # Which torrent the engine is serving *this* file from, read
            # off the url itself (http://127.0.0.1:PORT/HASH/N, or the
            # atomic:// copy of it). Not the source row's info_hash: a
            # debrid play keeps the hash for identity and is not served
            # out of the piece store (integrations.md).
            match = _ENGINE_URL_HASH.search(url)
            self._engine_hash = match.group(1).lower() if match else ""
            self._disk_reach_s = 0.0
            # And what kind of thing mpv is reading, for the statistics
            # panel's Source rows - see _source_kind.
            if self._engine_hash:
                self._playing_source = "torrent"
            elif stream.get("local_file"):
                self._playing_source = "disk"
            elif str(stream.get("engine") or "").lower() == "debrid":
                self._playing_source = "debrid"
            else:
                self._playing_source = "direct"
            if seat:
                # **The file is opened at the seat, not played from the
                # head and seeked after.** The old shape - load, wait
                # for the first time-pos>0, then seek - was a race the
                # owner lost ("the Skipping to X:XX after changing the
                # source ... keeps loading but never takes me there"):
                # a stale time-pos from the outgoing file could trigger
                # the seek while the new file was still opening, mpv
                # refused it, nothing re-issued it, and the new source
                # played from 0:00 under a skip message that could not
                # come true. A per-file start= has no such window, and
                # it is exact, not keyframe-quantised: measured 22
                # August 2026 against a deliberately slow (2.5s/request)
                # http source with keyframes ~10.4s apart, start=8.05
                # opened at time-pos 8.050 (a keyframe-only start would
                # have landed at 0.0). It also asks the demuxer for the
                # head and the seat's neighbourhood only - exactly the
                # window _prime_seat already told the torrent engine to
                # fetch first.
                self.handle.loadfile(url, "replace", start=f"{float(seat):.3f}")
            else:
                self.handle.play(url)
            self.handle["pause"] = False
            self._paused_at_seek = False    # a fresh file is meant to play
        except Exception:
            logs.exception("Starting playback failed")
            self._show_status("That source could not be opened. Try another one.")
            return

        if seat:
            # **Announced when it has happened, not when it was
            # decided** (the owner's earlier "resumed from 9:23 ... it
            # takes ~10-30 sec then the vid plays"): _resume_target is
            # only the promise; _on_property says "Resumed From" when
            # the picture is actually at the seat, the startup gauge
            # narrates the wait ("Skipping to 9:23..."), and the
            # watchdog is what keeps the promise from outliving its
            # truth - see _seat_tick.
            self._resume_target = float(seat)
            self._seat_deadline = time.monotonic() + SEAT_GIVE_UP_S
            self._seat_timer.start()
            if self._work_toast is not None:
                # A switch has a toast up already ("Loading Source...");
                # re-word it to what the wait is actually for. A fresh
                # open has the loading frame instead, and the gauge
                # carries the message there.
                self._say_working(f"Skipping To {_format_time(seat)}...")

    def _clear_seat(self):
        """Withdraw the seat promise - landed, superseded or given up."""
        self._resume_target = None
        self._seat_deadline = None
        self._seat_reported = None
        if self._seat_timer.isActive():
            self._seat_timer.stop()

    def _seat_tick(self):
        """Give up on a seat that is not landing, out loud.

        Runs on its own timer because the stuck case is precisely the
        one with no time-pos events to hang a check on: mpv parked
        buffering at an offset whose data never arrives. Playback is
        left wherever it is - stopping it too would turn a failed skip
        into a failed episode."""
        if self._closing or self._resume_target is None:
            self._clear_seat()
            return
        if self._seat_deadline and time.monotonic() > self._seat_deadline:
            seat = self._resume_target
            self._clear_seat()
            if self._awaiting_first_frame:
                # Not one frame arrived from this source: its head
                # answered prepare, but the swarm never delivered the
                # seat's window - measured live (Demon Slayer switch to
                # an Anime Tosho release, 23 August 2026: 45s at 0:34
                # with the position frozen and hwdec never engaged).
                # "Playing From Here" would narrate a black stall, so
                # walk to the next release instead, seat kept - the
                # same move a failed prepare already makes.
                self._say_working("That Source Stalled - Trying Another...")
                if self._try_next_source(self._stream_index, resume_at=seat,
                                         reason="stalled"):
                    return
                self._finish_working()
                self._show_status(
                    "None of the sources for this would start.\n"
                    "Try again in a moment, or pick one from the list.")
            elif self._work_toast is not None:
                self._finish_working(f"Could Not Skip To {_format_time(seat)}"
                                     " - Playing From Here")
            else:
                show_toast(self._toast_anchor(),
                           f"Could Not Skip To {_format_time(seat)}"
                           " - Playing From Here")

    def _show_drm(self, stream):
        """The one case with no spinner and no retry: Widevine content is
        not decodable here and never will be, so the page says exactly
        that and offers the only thing that does work."""
        source = stream.get("source") or "This service"
        self.controls.hide()
        self._close_panel()
        self._show_status(
            f"{source} is DRM-protected (Widevine), so Atomic cannot play it.\n"
            f"Open it on {source} instead.")
        button = _text_button(f"Open on {source}")
        button.setParent(self)
        _make_native(button)
        url = stream.get("url") or self.entry.get("url") or ""

        def open_page():
            import webbrowser
            if url:
                webbrowser.open(url)
        button.clicked.connect(open_page)
        self._drm_button = button
        # Geometry before show, like every other native overlay here -
        # see _show_status for what showing one first looks like.
        self._layout_overlays()
        button.show()
        button.raise_()

    # ---- the picture over the seek bar (helpers/seek_preview) ---------
    def _start_seek_preview(self):
        """Point the pictures at the file on screen. Safe to call again: the
        same file changes nothing."""
        if self._closing or self.handle is None or not self._playing_path:
            return
        # A debrid link from the moment it is opened: a large film takes 5-9s to
        # its first frame, and reading its index side by side is ready by then.
        # A torrent's pieces are all the opening's until there is a picture.
        if (self._awaiting_first_frame
                and not self._playing_path.startswith("atomicd://")):
            return
        try:
            if self._seek_preview is None:
                from helpers import seek_preview_window
                self._seek_preview = seek_preview_window.SeekPreview(
                    sys.modules[__name__], self)
                # By this name for player_top_bar_live_patch._layered_children.
                self._seek_preview_window = self._seek_preview.widget
            self._seek_preview.play(self._playing_path)
        except Exception:
            logs.exception("the seek preview could not start")

    def _seek_hover(self, x, seconds):
        self._start_seek_preview()
        if self._seek_preview is None or self._awaiting_first_frame:
            return
        # Not over the loading artwork: a window drawn per pixel is a solid box
        # on anything Qt paints (player_top_bar_live_patch._VolumeOsd).
        if self.backdrop.isVisible() and not self.backdrop.stalled():
            self._seek_preview.leave()
            return
        corner = self.seek_bar.mapTo(self, QPoint(0, 0))
        self._seek_preview.hover(corner.x() + x, corner.y(), seconds)

    def _seek_hover_end(self):
        if self._seek_preview is not None:
            self._seek_preview.leave()

    def _seek_absolute(self, seconds, resuming=False):
        if self.handle is None:
            return
        target = max(0.0, float(seconds))
        # Whether the viewer had playback paused when this seek was
        # asked for - the state a seek must land back in. See
        # _ensure_playing_after_seat, which lifts only the pauses mpv
        # takes by itself on the way there.
        self._paused_at_seek = bool(self._paused)
        # **Nothing has played yet, so this is a start position, not a
        # seek.** The owner, 27 August 2026: "when I use the arrow +/-
        # 10 sec, while it is just started the ep (still loading), it
        # start lagging badly".
        #
        # Every seek moves the torrent engine's read head, and it drops
        # what it was fetching to go and fetch the new offset. During
        # startup the thing it is fetching is the head of the file that
        # mpv's open is waiting on, so each arrow press throws away the
        # progress the last one cost and the episode takes longer to
        # start with every press - which is the lag, and it compounds.
        # `needs_seat` could not catch it either: `self._duration` is
        # still 0 before the file is open, so the branch that would have
        # narrated the wait was skipped and mpv was handed a timestamp
        # whose pieces were never coming.
        #
        # So presses before the first frame accumulate into one target
        # and are applied once, when playback actually begins. The chain
        # arithmetic in _seek_base already sums them; this only stops
        # them reaching mpv and the engine one at a time.
        if not resuming and self._awaiting_first_frame:
            self._seek_target = target
            self._seek_target_at = time.monotonic()
            self._pending_start_seek = target
            self._say_working(f"Starting At {_format_time(target)}...")
            return
        # **A forward seek past the buffer takes a seat.** It used to
        # clear one and ask for nothing, which is the owner's report of
        # 26 August 2026 - stepping forward in Attack on Titan S01E02
        # "changes the video itself". It does not change anything: mpv
        # is told to present a timestamp whose pieces have not arrived,
        # so it decodes from whatever the demuxer can reach and puts
        # torn frames of another part of the episode on screen until the
        # data catches up.
        #
        # The seat is the machinery that already exists for exactly this
        # - it narrates the wait, holds the loading frame over the
        # picture, and gives up honestly after SEAT_GIVE_UP_S with
        # "Playing From Here" rather than sitting on garbage. Backward
        # seeks and short hops inside the buffer take none: that data is
        # in hand, and a toast for a step the user cannot even see land
        # is noise.
        buffered = float(getattr(self, "_buffered_to", 0.0) or 0.0)
        here = float(self._position or 0.0)
        needs_seat = (not resuming and self._duration
                      and target > here + 0.5
                      and target > buffered - SEEK_BUFFER_MARGIN_S)
        # **And any jump into pieces the swarm has not sent yet, the
        # engine being asked rather than the buffer guessed.** The rule
        # above only knows mpv's forward cache, so a jump *back* into a
        # part of the episode never fetched - resumed at 30:00, dragged
        # to 10:00 - took no seat: no narration, nothing primed, torn
        # frames until the pieces arrived. The container's index maps
        # the target to a byte (Cues, or the MP4 sample tables since 5
        # September 2026) and `have()` says whether it is here. Only a
        # definite "no" takes the seat; "cannot tell" keeps the rule
        # above, which is what every seek got before.
        if (not needs_seat and not resuming and self._duration
                and abs(target - here) > SEEK_BUFFER_MARGIN_S
                and self._engine_has_seat(target) is False):
            needs_seat = True
        # **Where the user asked to be, remembered until mpv agrees.**
        # `_position` only moves when mpv reports time-pos, and after a
        # seek that report lags - on a torrent, by seconds, while the
        # pieces at the new offset are still arriving. Anything relative
        # computed from `_position` in that window is computed from a
        # place the video is not, so a second arrow press seeks from the
        # old spot and lands somewhere neither press asked for. That is
        # the "takes me randomly into the vid" the owner reported.
        self._seek_target = target
        self._seek_target_at = time.monotonic()
        if not resuming:
            # A seek the user asked for cancels the seat the player
            # still owed. Without this, dragging the bar (or taking a
            # skip offer) while the seat was still fetching its pieces
            # left "Skipping To 9:23..." on screen describing a journey
            # nobody was on any more.
            if self._resume_target is not None:
                self._clear_seat()
                self._finish_working()
            else:
                self._clear_seat()
        try:
            # precision="exact", not mpv's default "keyframes": measured
            # on a 10s test mp4, a seek to 6.0s landed at 4.7 because
            # that was the nearest keyframe before it - which reads as
            # the seek bar ignoring where it was dropped.
            self.handle.seek(target, reference="absolute",
                             precision="exact")
        except Exception:
            logs.exception("Seek failed")
            return
        if needs_seat:
            self._resume_target = target
            self._seat_deadline = time.monotonic() + SEAT_GIVE_UP_S
            self._seat_timer.start()
            self._say_working(f"Skipping To {_format_time(target)}...")
            # The picture under this is the wrong one until the pieces
            # land, so cover it rather than letting the tearing show.
            self.backdrop.set_stall(True)
            self._prime_engine_for(target)

    def _prime_engine_for(self, target):
        """Tell the torrent engine where the picture is going, now.

        **The owner, 3 September 2026: "the video player still has
        issues fix them especially when I click on the progress bar to
        move forward a lot!!!"**

        A long forward seek on an engine stream had nothing pointing the
        swarm at the new offset. mpv is told to present the timestamp,
        the seat narrates the wait - and the engine only learns where
        the reader has gone when the reader actually asks for those
        bytes, which it cannot do until its own pending read finishes.
        So the first seconds of a big skip were spent finishing a fetch
        for a part of the episode nobody was going to watch.

        `set_start_seconds` + `arm_start_band` are the pair a *resume*
        already uses to prime exactly this - the band around a byte
        offset, at top priority - so this is that machinery pointed at
        the seek target rather than at a saved position. Nothing else
        changes: mpv has already been told to seek, the seat still
        narrates and still gives up honestly.

        A direct URL (debrid, an addon) has no engine and needs none:
        a range request is the whole mechanism there.
        """
        try:
            stream = (self._streams or [])[self._stream_index] or {}
        except (IndexError, TypeError):
            return
        kind = str(stream.get("kind") or "").strip().lower()
        engine = str(stream.get("engine") or "").strip().lower()
        if kind != "torrent" and engine != "atomic":
            return
        info_hash = str(stream.get("info_hash") or "").strip().lower()
        if not info_hash:
            return
        try:
            from helpers import torrent_engine
            torrent_engine.set_start_seconds(info_hash, float(target))
            torrent_engine.arm_start_band(info_hash)
        except Exception:
            logs.exception("could not point the engine at a seek target")

    # **How long one press keeps counting toward the next.** A chain
    # window, not a landing timeout - and the difference is the whole
    # bug this replaces.
    #
    # The first version kept the target until mpv's position came within
    # two seconds of it. That never happens: `precision="exact"` still
    # lands on the following frame and playback carries on running while
    # the seek completes, so the reported position passes the target and
    # keeps going. The gap therefore *grows*, the target is never
    # retired, and every later press compounds from a number minutes
    # old. Measured live on Attack on Titan S01E02, 26 August 2026:
    #
    #     at 26.65s, +5 asked for 29.25   (should be 31.65)
    #     at 36.70s, -5 asked for 29.25   (should be 31.70)
    #
    # which is exactly the owner's "it moves to a random place".
    #
    # What the target is actually for is chaining *rapid* presses, where
    # mpv genuinely has not reported the last one yet. So it lives for
    # about as long as a person keeps tapping, and any press after a
    # pause counts from where the video really is.
    SEEK_CHAIN_S = 0.8

    def _seek_base(self) -> float:
        """Where a relative seek counts from.

        The pending target only while presses are still arriving in a
        chain; mpv's own position otherwise. Without the chain, holding
        the arrow key advances one step in total however many times it
        is pressed - each press reading a position that has not caught
        up. With the chain kept too long, every press compounds from a
        stale target instead, which is worse."""
        target = getattr(self, "_seek_target", None)
        if target is None:
            return float(self._position or 0.0)
        since = time.monotonic() - getattr(self, "_seek_target_at", 0.0)
        if since > self.SEEK_CHAIN_S:
            self._seek_target = None
            return float(self._position or 0.0)
        return target

    def _seek_relative(self, delta):
        self._seek_absolute(self._seek_base() + delta)

    def toggle_pause(self):
        if self.handle is None:
            return
        # When the viewer last asked for a pause, so a pause mpv takes on
        # its own during a seek can be told from a deliberate one - see
        # _ensure_playing_after_seat.
        self._pause_pressed_at = time.monotonic()
        try:
            self.handle["pause"] = not self._paused
        except Exception:
            logs.exception("Pause toggle failed")

    # How long after a deliberate pause a pause is still taken to be
    # the viewer's own. mpv's confirmation arrives a beat after the key;
    # anything later than this during a seek wait is mpv's doing.
    PAUSE_INTENT_S = 1.5

    def _ensure_playing_after_seat(self, why=""):
        """Un-pause a picture mpv stopped on its own while a seek was
        being waited for, so the viewer never has to press play to get
        past a seek. Never overrides a pause the viewer asked for.

        The owner, 5 September 2026: "seeking on the swarm path: make
        sure the user is comfortable and not pressing any buttons to
        play each time". The root cause is fixed where it lived - the
        engine stream handed mpv a false end-of-file whenever the local
        server ended a response early, and under `keep-open=yes` mpv
        pauses at EOF (player_seekable_stream_patch._EngineStream.read
        has the measurement). This is the second lock: a pause that
        arrives from mpv while a seat is owed, or is still in place when
        the seat lands, and that no key of his explains, is lifted, and
        the log says so - so a third cause, if there is one, arrives with
        a line beside it."""
        if self.handle is None or not self._paused:
            return
        if time.monotonic() - getattr(self, "_pause_pressed_at", 0.0) < self.PAUSE_INTENT_S:
            return
        # A viewer who paused and *then* seeked expects to stay paused -
        # mpv keeps a pause across a seek, and so does this.
        if getattr(self, "_paused_at_seek", False):
            return
        logs.info(f"seek: mpv paused on its own {why}; resuming playback")
        try:
            if hasattr(self.handle, "command_async"):
                self.handle.command_async("set", "pause", "no")
            else:
                self.handle["pause"] = False
        except Exception:
            logs.exception("Could not resume after a seek")

    def _engine_stream_hash(self):
        """The playing stream's info hash when the torrent engine serves
        it, else "". `kind`/`engine`, never the hash alone: a debrid
        stream keeps its hash and is not a torrent (integrations.md).
        Not `_engine_hash`: that name is already the string the stream
        URL's hash is kept in (set in _load_into_mpv), and an instance
        attribute shadows a method - the first frozen run raised
        TypeError here at the first frame."""
        try:
            stream = (self._streams or [])[self._stream_index] or {}
        except (IndexError, TypeError):
            return ""
        kind = str(stream.get("kind") or "").strip().lower()
        engine = str(stream.get("engine") or "").strip().lower()
        if kind != "torrent" and engine != "atomic":
            return ""
        return str(stream.get("info_hash") or "").strip().lower()

    def _engine_has_seat(self, target):
        """Whether the bytes a seek to `target` reads are already on
        disk, when this is an engine stream whose index can say - True,
        False, or None for "cannot tell / not an engine stream"."""
        info_hash = self._engine_stream_hash()
        if not info_hash:
            return None
        try:
            from helpers import torrent_engine
            return torrent_engine.seat_on_disk(info_hash, float(target))
        except Exception:
            return None

    def _warm_seek_index(self):
        # Called from the first-frame block, so it must never raise: an
        # exception here skipped everything after it in that block.
        try:
            info_hash = self._engine_stream_hash()
            if info_hash:
                from helpers import torrent_engine
                torrent_engine.warm_seek_index(info_hash)
        except Exception:
            logs.exception("could not warm the seek index")

    def toggle_mute(self):
        if self.handle is None:
            return
        try:
            self.handle["mute"] = not self._muted
        except Exception:
            logs.exception("Mute toggle failed")

    def _set_volume(self, value):
        if self.handle is None:
            return
        try:
            self.handle["volume"] = int(value)
        except Exception:
            logs.exception("Volume change failed")

    def _set_speed(self, speed):
        speed = max(SPEED_MIN, min(SPEED_MAX, round(float(speed), 2)))
        if self.handle is not None:
            try:
                self.handle["speed"] = speed
            except Exception:
                logs.exception("Speed change failed")
            self._speed = speed
            self._fit_motion()
        # Reflected immediately rather than waiting for mpv's property
        # callback, so the panel's number follows the slider under the
        # finger instead of a beat behind it.
        self._speed = speed
        self._show_speed_label()
        self._sync_speed_panel()

    def _show_speed_label(self):
        """The speed on its button, the button as wide as the number.

        The button is a 40px square sized for "1x", the owner's ask to
        match the icons beside it, and "0.25x" at 14pt is wider than
        that - his screenshot, 28 September 2026, read ").25x" on every
        device. So it keeps the square for anything that fits and grows
        sideways for anything that does not; the stretch to its left
        takes the difference, so nothing to its right moves."""
        button = self.speed_btn
        text = f"{self._speed:g}x"
        button.setText(text)
        button.ensurePolished()
        width = QFontMetrics(button.font()).horizontalAdvance(text)
        button.setFixedWidth(max(SPEED_BUTTON_PX, width + SPEED_BUTTON_PAD_PX))

    def _sync_speed_panel(self):
        panel = self._panel
        if panel is None or getattr(panel, "kind", "") != "speed":
            return
        try:
            panel.speed_value.setText(f"{self._speed:g}x")
            panel.speed_slider.blockSignals(True)
            panel.speed_slider.setValue(int(round(self._speed * 100)))
            panel.speed_slider.blockSignals(False)
        except RuntimeError:
            pass          # closed between the click and this call

    def _open_speed_panel(self):
        """The speed control: the current value large, a slider under it,
        and the preset stops in one row - the small window the owner
        sketched, in the app's own theme."""
        panel = self._new_panel("Playback Speed", "speed")
        if panel is None:
            return          # the same button closed it

        value = QLabel(f"{self._speed:g}x")
        value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        value.setStyleSheet(
            f"color: {theme.TEXT}; font-size: 15pt; font-weight: 700;"
            f" background: transparent; border: none;")
        panel.body_layout.addWidget(value)

        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(int(SPEED_MIN * 100), int(SPEED_MAX * 100))
        slider.setValue(int(round(self._speed * 100)))
        # Steps of 5% - fine enough to land anywhere useful, coarse
        # enough that the number stays readable while dragging.
        slider.setSingleStep(5)
        slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ height: 5px; background: {theme.SEEK_REST};"
            f" border-radius: 2px; }}"
            f"QSlider::sub-page:horizontal {{ background: {theme.ACCENT}; border-radius: 2px; }}"
            f"QSlider::handle:horizontal {{ background: {theme.TEXT}; width: 14px;"
            f" margin: -5px 0; border-radius: 7px; }}")
        use_hover_cursor(slider)
        slider.valueChanged.connect(
            lambda v: self._set_speed(round(v / 100.0 / 0.05) * 0.05))
        panel.body_layout.addWidget(slider)

        chips = QHBoxLayout()
        chips.setSpacing(4)
        chip_rows = []

        def paint_chip(chip, current):
            # The launcher's tab buttons (OverlayPanel.add_tabs, app.css
            # .rlaunch-tab) - the owner, 29 October 2026, "the playback
            # speed and all": an outline at rest, white with black ink
            # when chosen. The padding is narrower so six fit the row.
            chip.setStyleSheet(_tab_style(current, padding="5px 8px"))

        def pick_speed(preset):
            # Repainted at the press, not at the next reopen - the
            # owner's "the playback speed buttons do not get highlighted
            # when I choose them until I close the window and reopen".
            # mpv's confirmation still lands through the property
            # observer; this is the same optimistic move-the-highlight
            # rule every panel row follows (_pick_track).
            self._set_speed(preset)
            for other, other_preset in chip_rows:
                paint_chip(other, abs(other_preset - preset) < 1e-6)

        for preset in SPEED_PRESETS:
            chip = QPushButton(f"{preset:g}x")
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            paint_chip(chip, abs(preset - self._speed) < 1e-6)
            use_hover_cursor(chip)
            chip.clicked.connect(lambda checked=False, p=preset: pick_speed(p))
            chip_rows.append((chip, preset))
            chips.addWidget(chip)
        # The slider moves the speed too - keep the chips honest under it.
        slider.valueChanged.connect(
            lambda v: [paint_chip(c, abs(pr - round(v / 100.0 / 0.05) * 0.05) < 1e-6)
                       for c, pr in chip_rows])
        panel.body_layout.addLayout(chips)

        panel.speed_value = value
        panel.speed_slider = slider
        panel.finish()
        self._show_panel(panel)

    def _open_motion_panel(self):
        """Motion Smoothing: ON and OFF side by side, as he drew it."""
        panel = self._new_panel("Motion Smoothing", "motion")
        if panel is None:
            return          # the same button closed it
        # Two buttons and a title: under the usual floor and narrower, or a
        # third of the box is empty.
        panel.least_height = 0
        panel.panel_width = 320
        row = QHBoxLayout()
        row.setSpacing(8)
        panel.motion_choices = []
        for text, wanted in (("ON", True), ("OFF", False)):
            choice = QPushButton(text)
            choice.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            choice.setStyleSheet(
                _tab_style(motion.enabled() == wanted, padding="9px 8px"))
            use_hover_cursor(choice)
            choice.clicked.connect(
                lambda checked=False, on=wanted: self._set_motion(on))
            panel.motion_choices.append((choice, wanted))
            row.addWidget(choice, 1)
        panel.body_layout.addLayout(row)
        panel.finish()
        self._show_panel(panel)

    def _set_motion(self, on):
        """Kept for every title, and applied to the picture on screen now."""
        app_settings.set_motion_smoothing(on)
        if on:
            motion.try_again()
            motion.warm()       # nothing to do once it has been compiled
        self._fit_motion()
        self._show_motion_button()
        panel = self._panel
        if panel is not None and getattr(panel, "kind", "") == "motion":
            for choice, wanted in panel.motion_choices:
                choice.setStyleSheet(_tab_style(on == wanted, padding="9px 8px"))

    def _show_motion_button(self):
        on = motion.enabled()
        self.motion_btn.set_paint(drawn_icons.paint_motion if on
                                  else drawn_icons.paint_motion_off)
        self.motion_btn.setToolTip(f"Motion Smoothing: {'On' if on else 'Off'}")

    def _leave_playback(self, message):
        """Everything leaving the current episode owes, in the order the
        owner sees it: the startup frame up *instantly*, the outgoing
        picture and sound genuinely stopped, its torrent handed back,
        and the position saved for next time.

        The frame used to be refused here and the old episode played on:
        pressing Next only wrote "Loading..." while `_show_backdrop`'s
        running-picture guard (correctly) declined to cover a picture
        that was still running - and mpv was never told to stop, so the
        old episode's audio ran under the whole source lookup (the
        owner's report, 22 August 2026: Next must "immediately stop the
        current playing and show bg image with the logo (like I just
        entered the vid player)"). Setting _awaiting_first_frame before
        the frame is what lets the backdrop cover; the stop is what
        makes it honest.

        Order matters twice over: the frame goes up before anything
        that can touch mpv or libtorrent (either can block the UI
        thread behind a torrent read - see torrent_engine._Torrent.
        wait_for), and _save_position runs before the stop only because
        it reads self._position, which the stop's time-pos=None events
        cannot clobber (None is dropped in _on_property)."""
        self._awaiting_first_frame = True
        # A new wait starts with no seek owed - a target left
        # over from the last episode must never land on this one.
        self._pending_start_seek = None
        self._startup_fraction = 0.0
        self._show_loading(message)
        # Hand the old episode's bandwidth over. Switching away does
        # not stop a torrent by itself: it keeps its priority-7 pieces
        # and its reads, so the episode being started competed with the
        # one being left - and those reads are what the UI thread ends
        # up waiting behind.
        self._release_playing_torrent()
        self._save_position()
        self._stop_playback()

    def _stop_playback(self):
        """Unload whatever mpv is playing, now, without waiting on it.

        command_async, not command: a synchronous stop travels through
        mpv's core, and the core can be parked mid-read on a torrent
        piece that is not there - the exact moment this runs is the
        moment the user is giving up on that source, so the UI thread
        must not queue behind it. The gate closes here too: with no file
        wanted, every property event still in flight is stale by
        definition."""
        self._file_ready = False
        self._loading_url = None
        if self.handle is None:
            return
        try:
            if hasattr(self.handle, "command_async"):
                self.handle.command_async("stop")
            else:                                   # pragma: no cover
                self.handle.command("stop")
        except Exception:
            logs.exception("Could not stop playback")

    def _change_episode(self, delta):
        """Step within this season, and refuse to step off the end of it.

        **This had no upper bound, and the consequence was not a dead
        button - it was playing the wrong thing.** Next on the last
        episode of season 4 asked for S04E05, which does not exist; the
        lookup's numbering fallback then tried the same episode number in
        season 1, found S01E05, and played that. A player that silently
        shows a different episode is worse than one that says no."""
        if not self.episode:
            return
        target = self.episode + delta
        if target < 1:
            return
        # **Forward only on a known season end.** The count below is a
        # guess (DEFAULT_SEASON_EPISODES) until Cinemeta's list lands or
        # latest_available names this season, and stepping past a real
        # season's end on that guess is how S01E08 became "S01E09" on
        # his other device (6 September 2026). While the answer is still
        # on its way the press waits for it, out loud; a title Cinemeta
        # has no list for keeps the guess, as before.
        if delta > 0:
            end = self._known_season_end(self.season)
            if end is None and not getattr(self, "_meta_answered", False):
                self._show_status("Checking the season's episode list...")
                self._spawn(self._fetch_meta_worker)
                return
            if end is None:
                end = self._season_episode_count(self.season)
        else:
            end = self._season_episode_count(self.season)
        if delta > 0 and target > end:
            # Past the season's end: into the next season's first episode
            # when there is one (see _next_season_start), else the
            # honest "not yet".
            following = self._next_season_start()
            if following is None:
                self._show_status(
                    "The episode you are looking for is not released yet.")
                self._sync_episode_buttons()
                return
            self._leave_playback("Loading the next season...")
            self.season, self.episode = following
            self._panel_season = self.season
            self._given_streams = None
            self._sync_episode_buttons()
            self._begin_episode()
            return
        self._leave_playback("Loading the next episode...")
        self.episode = target
        self._panel_season = self.season   # prev/next stay within this season
        self._given_streams = None       # the handed-in list was for the old episode
        self._sync_episode_buttons()
        self._begin_episode()

    def _sync_episode_buttons(self):
        """Enable prev/next only where there is somewhere to go.

        Called on every episode change rather than set once: the season's
        episode count moves as `latest_available` does, so a Next that
        was correctly disabled last week should light up when the next
        episode airs."""
        episode = int(self.episode or 0)
        if not episode:
            return
        self.prev_btn.setEnabled(episode > 1)
        self.next_btn.setEnabled(
            episode < self._season_episode_count(self.season)
            or self._next_season_start() is not None)

    def toggle_fullscreen(self):
        window = self._window
        if window is None or not hasattr(window, "toggle_fullscreen"):
            return
        window.toggle_fullscreen()
        self.fullscreen_btn.setText(
            ICON_EXIT_FULLSCREEN if window.isFullScreen() else ICON_FULLSCREEN)
        self._wake_controls()

    # ---- mpv callbacks (mpv's thread) --------------------------------
    def _mpv_property(self, name, value):
        try:
            self._bridge.prop.emit(name, value)
        except Exception:
            pass        # the page is going away; nothing to report to

    def _mpv_event(self, event):
        """mpv's own events, named the way mpv actually names them.

        **The id does not stringify as a constant, and the check here
        was written as though it did.** Measured 25 August 2026 against
        the vendored libmpv: `str(event.event_id)` reads
        `<MpvEventID 8 file-loaded>` and `<MpvEventID 7 end-file>` -
        lowercase, hyphenated, wrapped. So `endswith("END_FILE")` had
        never once matched, and the end-of-file branch below has been
        dead for as long as it has existed (its only job is marking an
        episode watched at the very end, which the WATCHED_FRACTION
        check on time-pos had been quietly covering).

        Matched on the readable name now, case-folded, so both this and
        the file-loaded gate that `_on_file_loaded` depends on actually
        fire."""
        try:
            # Not mpv's: the proxy's own word for "the child is gone"
            # (helpers/mpv_proxy.HOST_LOST), sent as a plain dict.
            if isinstance(event, dict) and event.get("event") == "atomic-host-lost":
                self._bridge.host_lost.emit()
                return
            # **And out here it is a *string*, not an mpv object.**
            # The owner, 4 September 2026: "the player still hang when
            # refresh". mpv runs in its own process and every event
            # crosses the wire as JSON: mpv_proxy._plain cannot turn an
            # mpv event into a JSON type, so it falls through to
            # `str(value)` and what arrives here is the event's repr.
            # Captured from his own log on 4 September, the two that
            # matter:
            #
            #   <NoneType (8) err=0 p=00.. d={'event': b'file-loaded'}>
            #   <MpvEventEndFile (7) err=0 .. d={'event': b'end-file',
            #                                    'reason': b'stop', ..}>
            #
            # `getattr(str, "event_id", "")` answers the default, so
            # `name` was "" for all 546 events of a play and **neither
            # branch below has ever fired in a frozen build** - not only
            # the id-stringifying problem the note above describes.
            #
            # What that costs is the whole of his report, measured that
            # day. The load gate `_file_ready` then has one way left to
            # open, a *change* of the observed `path` - and R re-loads
            # the same url, so the path never changes. Pressing R at
            # 42:55: mpv's time-pos went on arriving once a second (0.00
            # to 29.45 - the picture was never in trouble) and every one
            # was dropped by `if not self._file_ready`. `_position` sat
            # at **2575.16 for the whole run**, so the clock and the
            # seek bar were frozen over playing video, the seat watchdog
            # bit at 12s and re-opened from the head (losing his place),
            # and the 5-second save kept writing the stale position over
            # his resume point. The control, same build, no reload:
            # 607.6 to 632.6 in 22 seconds.
            #
            # The repr carries the name, so the substring tests below
            # are right as they stand - they were only ever being handed
            # an empty string.
            name = str(event).lower()
            # **end-file deliberately stays as it was: unmatched.** It
            # fires with `reason: b'stop'` on every `loadfile ...
            # replace`, which is exactly what R does - so opening that
            # branch now would tell the page an episode had ended every
            # time the source was reloaded. Its only job is marking an
            # episode watched at the very end and the WATCHED_FRACTION
            # check on time-pos has been covering that for as long as
            # this has been dead (see the note above). Reviving it is a
            # separate change with its own test.
            if "'reason': b'eof'" in name and "end-file" in name:
                self._bridge.ended.emit("eof")
            elif "file-loaded" in name:
                self._bridge.loaded.emit()
        except Exception:
            pass

    def _on_file_loaded(self):
        """mpv has opened a file - the second way the load gate opens.

        **The first way is a `path` property *change*, and a change is
        exactly what re-loading the same URL does not produce.** That is
        the shape behind the owner's "I changed the source from inside
        the player and it got stuck", 25 August 2026, and the trace of
        it reads:

            switch to source 2 -> prepare says wrong-episode
            _try_next_source  -> _play_stream(0)
            prepare_fastest   -> a url, and the race is won by the
                                 release that had just been switched
                                 *away* from, so it is byte-identical to
                                 the one already loaded
            _on_stream_prepared -> _load_into_mpv
            ... path stays None for the rest of the session

        `_load_into_mpv` handled the identical-URL case by issuing a
        stop first, so that `path` would fall to None and rise again -
        but that stop is `command_async` while `loadfile` is
        synchronous, and a synchronous command executes in the core
        ahead of an async one already queued. The stop therefore lands
        *after* the load and unloads the file that was just opened.

        Opening the gate on mpv's own `file-loaded` event removes the
        need for that stop entirely: the event fires whatever the path
        did, so a reload of the same URL is no longer a special case.
        The path check stays as well - the two agree in the ordinary
        case, and the path is the stricter of the two when a superseded
        load answers late."""
        if self._closing or self.handle is None:
            return
        if not self._loading_url:
            return
        self._file_ready = True

    # ---- property updates (Qt thread) --------------------------------
    def _on_property(self, name, value):
        if self._closing:
            return
        if name in ("video-out-params", "osd-dimensions"):
            # A new picture size or a new surface (full screen, a resize).
            self._fit_letterbox()
            return
        if name == "sub-text/ass-full":
            self._on_subtitle_lines(value)
            return
        if name == "time-pos" and value is not None:
            if not self._file_ready:
                # A position from the file being *left*, not the one
                # being loaded - see _file_ready in __init__ for the
                # measured race this gate closes. Dropped whole: acting
                # on it once mis-declared the new source's first frame
                # and settled a seat with the old file's position.
                return
            if self._resume_target is not None and self._seat_reported is None:
                # **The first time-pos of a file opened at a seat is the
                # seek target itself, decoded or not.** Measured live,
                # 23 August 2026, Demon Slayer S01E01 resumed at 22:54
                # over a real swarm: mpv reported 1374.29 the instant
                # the file opened, then sat on exactly that number for
                # 16+ seconds while the pieces at that offset were still
                # downloading - no frame existed, hwdec had not even
                # engaged. Treating that report as playback declared the
                # first frame, said "Resumed From 22:54" over a stalled
                # screen, and disarmed the give-up watchdog. So the
                # report is recorded (the bar may show it) and nothing
                # else below runs until a position *different from it*
                # arrives - and only decoded frames move time-pos, so a
                # change is proof of picture.
                self._seat_reported = self._position = float(value)
                self.seek_bar.set_position(self._position)
                self._update_time_label()
                return
            if (self._resume_target is not None
                    and float(value) == self._seat_reported):
                return          # still the same undecoded report
            if self._awaiting_first_frame and float(value) > 0:
                # The first frame is the only proof that a source has
                # actually started; until it lands, "nothing on screen"
                # and "broken" look identical.
                self._awaiting_first_frame = False
                self._mark_open("first frame")
                self._say_open_marks()
                # A source that cannot seek is the one way left to a
                # picture short of the seat, so his log says which it was.
                if (self._resume_target is not None and float(value)
                        < self._resume_target - RESUME_LANDED_TOLERANCE_S):
                    logs.info(f"seat: first frame at {float(value):.1f}s, short "
                              f"of {self._resume_target:.1f}s - this source "
                              f"did not seek there")
                # The file was just (re)opened; if this episode had a
                # subtitle loaded and mpv no longer has it, put it back.
                self._reapply_subtitle()
                self._hide_status()
                self._runaway_gap = 0.0
                self._runaway_bad = 0
                self._begin_smooth_sync()
                self._fit_motion()
                # The seek index parsed now, off this thread, so the
                # first arrow press does not pay for it - see
                # torrent_engine._cue_table.
                self._warm_seek_index()
                # Its process up before the first hover, and clear of the
                # opening seconds.
                QTimer.singleShot(SEEK_PREVIEW_DELAY_MS, self._start_seek_preview)
                for delay in RUNAWAY_EARLY_MS:
                    QTimer.singleShot(delay, self._watch_runaway)
                if BARE_PLAYER:
                    # Now, not at build: the startup gauge and the
                    # loading guards have work to do until this moment.
                    self._log_bare_player_state()
                # The arrow presses made while this was still loading,
                # as one seek rather than the several that were asked
                # for - see _seek_absolute.
                pending = getattr(self, "_pending_start_seek", None)
                if pending is not None:
                    self._pending_start_seek = None
                    self._seek_absolute(pending)
                # A switch that was announced is now finished - unless
                # it still owes a seat, in which case the toast keeps
                # saying so until the picture is there.
                # **A hand pick that was walked past is named here**, at
                # the moment the replacement is on screen, whether or not
                # a switch toast was up - see _why_replaced.
                replaced = getattr(self, "_replaced_pick", None)
                if replaced and self._resume_target is None:
                    self._replaced_pick = None
                    if self._work_toast is not None:
                        self._finish_working(f"{replaced} - Playing Another Source")
                    else:
                        show_toast(self._toast_anchor(),
                                   f"{replaced} - Playing Another Source")
                elif self._work_toast is not None and self._resume_target is None:
                    self._finish_working("Source Loaded")
                # The picture is up: only now is the connection's slack
                # spent on anything else. The subtitle search used to
                # start beside the source lookup and competed with it
                # for the path to first frame (the owner's "make the
                # auto subtitles load after the source loading end").
                self._ensure_subtitle_search()
                # And idle time on the episode after this one, so Next
                # answers from the cache instead of re-running the whole
                # source fan-out.
                self._prefetch_next_episode()
            self._position = float(value)
            self.seek_bar.set_position(self._position)
            self._update_time_label()
            self._check_watched()
            # Two files of one length: no new duration ever arrives.
            if self._file_ready and self._duration:
                self._ask_skips()
            self._refresh_skip_button()
            self._maybe_prewarm_next()
            if self._resume_target is not None and self._position >= \
                    self._resume_target - RESUME_LANDED_TOLERANCE_S:
                # The seat has landed - the file was opened at it (see
                # _load_into_mpv's start=), so this fires on the first
                # honest position of the new file, not on a promise.
                seat = self._resume_target
                self._clear_seat()
                logs.info(f"seat: landed at {self._position:.1f}s (asked "
                          f"{seat:.1f}s)")
                # The picture is at the seat; if mpv stopped on the way
                # there, it goes again without a press.
                self._ensure_playing_after_seat("when the seat landed")
                if self._work_toast is not None:
                    self._finish_working(f"Resumed From {_format_time(seat)}")
                else:
                    # A fresh open resumes with no switch toast up; the
                    # arrival still deserves its word.
                    show_toast(self._toast_anchor(),
                               f"Resumed From {_format_time(seat)}")
        elif name == "path":
            # The observed path is the load boundary: it names the new
            # file the moment mpv begins it, after the last event the
            # old file will ever emit. Matching against the url this
            # page asked for (rather than "any non-empty path") keeps a
            # superseded load from opening the gate for the one that
            # replaced it.
            self._file_ready = bool(value) and str(value) == \
                str(self._loading_url or "")
            # Kept for helpers/mkv_subs: an embedded track can only
            # be read out of the file mpv is actually playing, and
            # only when that is a local one - _embedded_feedstock.
            # And another file has its own chapters and its own cut. They
            # were read once an episode, so after a change of source the last
            # file's stood: his S02E08 (30 December 2026) had "Intro" at 161s
            # and no button, because the file before it had none to offer.
            if value and str(value) != self._playing_path:
                self._forget_skips()
            self._playing_path = str(value or "")
            # Another source is another cut, maybe: its rows are
            # measured again (a no-op while the search is running, or
            # when the file is the one already measured).
            self._maybe_start_fit()
            self._start_seek_preview()
        elif name == "duration" and value:
            self._duration = float(value)
            self.seek_bar.set_duration(self._duration)
            self._update_time_label()
            # The file is loaded by the time a duration exists, so its
            # chapters are readable now - and AniSkip wants the length,
            # which is what lets it reject an interval belonging to a
            # different cut of the episode. Once per file, not once per
            # duration update.
            self._ask_skips()
        elif name == "demuxer-cache-time" and value is not None:
            # Kept on the page as well as drawn: it is what tells a seek
            # whether its target is data mpv already holds or data the
            # swarm has not sent yet (see _seek_absolute).
            # `_buffered_to` stays mpv's own reach - the seek rule reads
            # it as "data mpv already holds". The *drawing* takes the
            # disk's reach too (see _refresh_disk_reach).
            self._buffered_to = float(value)
            self.seek_bar.set_buffered(
                max(float(value), float(self._disk_reach_s or 0.0)))
        elif name == "pause":
            self._paused = bool(value)
            self.play_btn.set_paused(self._paused)
            self._apply_pause_opacity()
            if self._paused:
                self._wake_controls()
                # A pause mpv took by itself while a seat is still owed
                # is not the viewer's - see _ensure_playing_after_seat.
                if self._resume_target is not None:
                    self._ensure_playing_after_seat("while a seek was pending")
        elif name == "volume" and value is not None:
            self._volume = int(value)
            self.volume_slider.blockSignals(True)
            self.volume_slider.setValue(self._volume)
            self.volume_slider.blockSignals(False)
            self.volume_label.setText(f"{self._volume}%")
        elif name == "mute":
            self._muted = bool(value)
            self.mute_btn.setText(ICON_MUTED if self._muted else ICON_VOLUME)
        elif name == "speed" and value:
            self._speed = float(value)
            self._show_speed_label()
            self._sync_speed_panel()
        elif name == "track-list":
            self._tracks = list(value or [])
            # Before the pill is drawn, so it reads the track that is
            # actually going to be playing rather than the one mpv
            # opened on and is about to be moved off.
            self._apply_audio_default()
            self._apply_remembered_track()
            self._auto_select_arabic_track()
            self._update_audio_pill()
            # An open tracks panel follows mpv's own answer: the pick
            # already moved the highlight optimistically (_pick_track),
            # and this is the confirmation - or the correction, when mpv
            # refused the track - arriving a beat later. Rows are synced
            # and repainted in place, never rebuilt for a joined or lost
            # track: mpv emits track-list on every sub_add too, and
            # tearing four native windows down over the video each time
            # is what the owner saw as the panel flickering. The rebuild
            # remains only for a change the panel structurally cannot
            # absorb (see _sync_track_rows).
            if self._panel is not None and getattr(self._panel, "kind", "") == "tracks":
                if not (self._sync_track_rows() and self._highlight_tracks()):
                    self._open_tracks_panel(rebuild=True)
            elif (self._panel is not None
                    and getattr(self._panel, "kind", "") == "subs"):
                # The same confirmation for the Subtitles panel, and
                # only when mpv's answer differs from what that panel
                # was drawn against: track-list is re-emitted on every
                # sub_add, and refilling the panel on each of those
                # would move a list the user is reading.
                sid = next((t.get("id") for t in self._muxed_subs()
                            if t.get("selected")), None)
                if sid != getattr(self, "_subs_panel_sid", None):
                    self._open_subtitle_panel(rebuild=True)
        elif name == "paused-for-cache":
            # Only ever a note, never an error: a stalled buffer usually
            # recovers, and a dialog for it would fire constantly on a
            # slow source.
            if value and not self._status_visible():
                self.source_label.setText("Buffering...")
                # The label lives in the controls bar, which is hidden
                # most of the time - so the frame carries it as well.
                self._begin_buffer_frame()
            elif not value:
                self._end_buffer_frame()
                if self._streams:
                    self._update_source_display()
        elif name == "cache-buffering-state":
            self._buffering_percent = int(value or 0)
            self._update_startup_status()
            if self._buffer_frame_up:
                # _update_startup_status returns early once the first
                # frame has landed, so the mid-playback frame fills its
                # logo from the same number here.
                self.logo.set_fraction(
                    min(1.0, max(0.0, self._buffering_percent / 100.0)))

    def _on_ended(self, _reason):
        if self._closing:
            return
        self._check_watched(force=True)

    def _prefetch_next_episode(self):
        """Warm streams' result cache for the episode after this one.

        Sources only - nothing is prepared and no torrent is created, so
        no tracker is announced to and no bandwidth is taken from the
        episode actually playing. It just means pressing Next skips the
        several-second fan-out and goes straight to connecting.

        The *release* behind the top source is warmed separately and much
        later - see _maybe_prewarm_next, which has a safety condition
        this one does not need."""
        if self._prefetched or not self.episode or streams_module is None:
            return
        self._prefetched = True
        following = self._next_target()
        if following is None:
            return
        season, target = following

        def worker():
            try:
                streams_module.find_streams(
                    self.entry, season=season, episode=target,
                    deadline=net.deadline_in(STREAM_BUDGET_S))
            except Exception:
                pass        # a failed prefetch is just a cold Next
        self._spawn(worker)

    # ---- warming the next episode's actual release --------------------
    def _maybe_prewarm_next(self):
        """Create the next episode's top torrent early, but only while it
        can cost the picture on screen nothing.

        Press-source-to-picture is ~12s and the owner wants five. Most of
        that is the torrent: metadata over DHT, then the first pieces of
        the file. Both can be paid before Next is pressed - and both are
        dangerous to pay early, because a second swarm downloading at
        full rate is competing with the episode being watched for one
        connection. That is not speculation: a source switch used to
        leave the outgoing torrent running, and the release being
        switched *to* downloaded at a sixth of its rate (see
        _switch_stream).

        So the condition is not "probably fine", it is exact: **the file
        being watched must already be complete.** torrent_engine gives
        the whole chosen file priority 7, so by the tail of an episode it
        usually is; `file_progress(...)["finished"]` says whether it is,
        and until it says so nothing is warmed. A direct-URL source is
        never warmed at all - mpv is still pulling that one over the same
        connection and the engine cannot tell us how much is left.

        Bounded to one release, started no earlier than PREWARM_AFTER_S
        into playback (the owner's "~100 sec from the current ep started
        playing" - it was the last 180s of the episode before that, see
        the constant for the judgement call), released the moment it
        stops being the thing the next episode wants (see _load_into_mpv)
        or the page closes (see _release_streams)."""
        if self._prewarm_asked or self._closing:
            return
        if not self.episode or not self._duration or streams_module is None:
            return
        if self._position < PREWARM_AFTER_S:
            return
        if not self._has_next_episode():
            return
        # Throttled: this is called from every time-pos update, which is
        # several a second, and the check below asks libtorrent for a
        # status.
        now = time.monotonic()
        if now - self._prewarm_checked < 1.0:
            return
        self._prewarm_checked = now
        # **The metadata half is paid at PREWARM_AFTER_S regardless**, and
        # that is the owner's ask ("make the next ep loads after ~100 sec
        # ... so that when I go to next it goes smoothly", 22 August
        # 2026). The completeness gate below is right about *data* and
        # wrong as a gate on everything: measured 23 August 2026, it held
        # the whole prewarm back for an entire live session, because a
        # streamed file is rarely complete before the episode ends - so
        # the owner's Next stayed cold, which is the case this exists for.
        #
        # Metadata is a few hundred KB, asks for no piece data at all
        # (torrent_engine.prefetch_metadata adds in upload mode and gives
        # the swarm straight back), and it is the fixed cost of a cold
        # Next - the part that does not get better with a good swarm. So
        # it is safe to pay while something is playing, and it is most of
        # what "goes smoothly" means.
        following = self._next_target()
        if following is None:
            return
        if not self._meta_prewarm_asked:
            self._meta_prewarm_asked = True
            self._spawn(self._prewarm_metadata_worker, following[0],
                        following[1], self._run)
        if not self._playing_file_complete():
            return
        self._prewarm_asked = True
        self._spawn(self._prewarm_worker, following[0], following[1], self._run)

    def _playing_file_complete(self) -> bool:
        """Whether the episode on screen still needs the connection.

        False for anything that is not a finished torrent file, which
        includes every direct URL - the conservative answer, and the one
        that makes the prewarm safe to have at all."""
        try:
            stream = self._streams[self._stream_index] or {}
        except Exception:
            return False
        info_hash = str(stream.get("info_hash") or "").strip().lower()
        if not info_hash:
            return False
        try:
            from helpers import torrent_engine
            return bool((torrent_engine.file_progress(info_hash)
                         or {}).get("finished"))
        except Exception:
            return False

    def _prewarm_metadata_worker(self, season, episode, run):
        """The next episode's .torrent metadata into the disk cache, so
        pressing Next skips the metadata round trip.

        No piece data is requested (see torrent_engine.prefetch_metadata),
        so unlike `_prewarm_worker` this does not wait for the playing
        file to be complete. Never raises - it is speculation, and a
        failure must be indistinguishable from not having tried."""
        try:
            found = streams_module.find_streams(
                self.entry, season=season, episode=episode,
                deadline=net.deadline_in(STREAM_BUDGET_S))
        except Exception:
            return
        if self._closing or run != self._run:
            return
        candidate = next((s for s in (found or [])
                          if s.get("info_hash") and s.get("kind") != "drm"),
                         None)
        if candidate is None:
            return
        try:
            from helpers import torrent_engine
            if not torrent_engine.available():
                return
            torrent_engine.prefetch_metadata(
                str(candidate.get("info_hash")),
                trackers=candidate.get("trackers") or ())
        except Exception:
            return

    def _prewarm_worker(self, season, episode, run):
        """Never raises - this is pure speculation and a failure here
        must be indistinguishable from not having tried."""
        try:
            found = streams_module.find_streams(
                self.entry, season=season, episode=episode,
                deadline=net.deadline_in(STREAM_BUDGET_S))
        except Exception:
            return
        if self._closing or run != self._run:
            return
        candidate = next((s for s in (found or [])
                          if s.get("info_hash") and s.get("kind") != "drm"),
                         None)
        if candidate is None:
            return
        info_hash = str(candidate.get("info_hash")).strip().lower()
        # Re-asked here, not only before the lookup: find_streams can
        # take seconds, and in that time the episode may have moved on or
        # the picture may have gone back to needing the connection.
        if not self._playing_file_complete():
            return
        try:
            from helpers import torrent_engine
            if not torrent_engine.available():
                return
            # Same trackers rule as streams._prepare_with_own_engine: an
            # indexer that gave none would otherwise be left to find its
            # swarm on DHT alone, which is minutes.
            trackers = list(candidate.get("sources") or [])
            if not trackers:
                trackers = [f"tracker:{url}"
                            for url in streams_module.DEFAULT_TRACKERS]
            # **own=False.** If the next episode lives in the pack that
            # is playing right now - which is the normal case for a
            # season or complete collection - this must not repoint it.
            # See torrent_engine.add for the log that caught it doing so
            # six seconds into an episode.
            added = torrent_engine.add(
                info_hash, trackers=trackers, season=season, episode=episode,
                file_index=candidate.get("file_index"),
                metadata_timeout=streams_module.METADATA_TIMEOUT, own=False)
        except Exception:
            return
        if not added:
            return
        self._prewarmed.add(info_hash)
        if self._closing or run != self._run:
            # Left while this was running: give it straight back rather
            # than leaving a swarm running behind a closed page.
            self._release_prewarmed(keep=())
            return
        self._prewarm_hash = info_hash

    def _release_prewarmed(self, keep=()):
        """Hand back every warmed release except the ones named - and
        never the one on screen, whatever the caller asked for.

        That last guard is not belt-and-braces. `torrent_engine.add`
        returns the *existing* torrent when the hash is already running,
        so a release warmed for the next episode can turn out to be the
        one being watched - press Next while the warm-up is in flight and
        the two are the same object. Releasing it would stop playback
        dead, so the playing hash is protected here rather than at each
        of the three call sites."""
        keep = {h for h in keep if h}
        try:
            playing = str(self._streams[self._stream_index]
                          .get("info_hash") or "").lower()
        except Exception:
            playing = ""
        if playing:
            keep.add(playing)
        try:
            from helpers import torrent_engine
        except Exception:
            return
        for info_hash in list(self._prewarmed - keep):
            self._prewarmed.discard(info_hash)
            try:
                torrent_engine.release(info_hash)
            except Exception:
                pass

    def _update_time_label(self):
        self.pos_label.setText(_format_time(self._position))
        # **What is left, not the whole** - the owner, 7 September 2026:
        # "make the time in the right side of the seek bar show the time
        # remaining, not the total ep time". A leading minus, the way
        # every player that shows it does; dashes until a duration is
        # known.
        remaining = self._duration - self._position
        self.dur_label.setText(f"-{_format_time(max(0.0, remaining))}"
                               if self._duration > 0 else "--:--")

    def _check_watched(self, force=False):
        if self._marked_watched or not self._duration:
            return
        if not force and self._position < self._duration * WATCHED_FRACTION:
            return
        self._marked_watched = True
        if _mark_watched(self.entry, self.season, self.episode):
            show_toast(self._toast_anchor(), "Marked As Watched")
        clear_resume(self.entry, self.season, self.episode)
        # The one on screen is mpv's own copy, so this takes nothing away.
        subtitles_module.forget_files(self._subtitles)

    def _watch_cadence(self):
        """Watch how the picture is actually being presented, and step
        out of display-resample when it stops working.

        The owner, 8 September 2026, watching on his laptop: "the video
        player is super stuttering ... it also goes 2x speed suddenly
        then slows down for a bit and like that", and then "it seems
        more like changing the playback speed randomly while playing".

        `video-sync=display-resample` is the app's default on a
        measurement (video_backend, 4 September 2026) taken on his 240Hz
        desktop panel, where it cut uneven frames from 14.6% to 0.2%.
        It works by presenting on the *display's* clock and resampling
        to it - so it depends on that clock being steady. A laptop's is
        not: Windows moves the panel's refresh rate underneath it for
        power (dynamic refresh), and every move leaves mpv's estimate
        wrong until it re-converges, which is bursts of repeated and
        dropped frames - stutter that reads as the speed changing.
        Nothing here sets `speed`; the only writer is the speed panel,
        which relabels its own button.

        So this measures rather than assumes: mpv's own numbers, every
        save tick. A display rate that moves, or frames being delayed
        and dropped in quantity, switches this session to
        `video-sync=audio` - mpv's default, the mode that needs no
        display clock at all - once, out loud, and never back.

        **Not reproduced here**: this machine's panel is steady, so what
        is proven locally is that the watch reads the numbers and the
        switch applies. The line it writes is what will name the cause
        on his."""
        if self._closing or self.handle is None or self._cadence_switched:
            return
        try:
            fps = self._mpv_number("estimated-display-fps")
            dropped = self._mpv_number("frame-drop-count") or 0
            delayed = self._mpv_number("vo-delayed-frame-count") or 0
            correction = self._mpv_number("video-speed-correction")
        except Exception:
            return
        if not fps or fps <= 0:
            return
        moved = 0.0
        if self._cadence_fps:
            moved = abs(fps - self._cadence_fps) / self._cadence_fps
        else:
            self._cadence_fps = fps
        lost = ((dropped or 0) - self._cadence_frames_lost[0]
                + (delayed or 0) - self._cadence_frames_lost[1])
        self._cadence_frames_lost = (dropped or 0, delayed or 0)
        if getattr(self, "_scroll_frames", False) or self._motion:
            return      # a frame a refresh: one lost is 4-6ms, not 42
        bad = moved > CADENCE_FPS_DRIFT or lost >= CADENCE_LOST_FRAMES
        self._cadence_bad = self._cadence_bad + 1 if bad else 0
        if self._cadence_bad < CADENCE_BAD_SAMPLES:
            return
        self._cadence_switched = True
        logs.info(
            f"player cadence: display {self._cadence_fps:.2f} -> {fps:.2f}Hz "
            f"({moved * 100:.1f}% moved), {lost:.0f} frames lost this sample, "
            f"speed correction {correction or 1:.4f} - display-resample is "
            f"not holding here; switching this session to video-sync=audio")
        try:
            self.handle["video-sync"] = "audio"
        except Exception:
            logs.exception("Could not switch the video sync mode")

    def _on_subtitle_lines(self, lines):
        """Give a line that scrolls across the screen a position for every
        refresh, and take that back when it has gone (helpers/moving_text)."""
        if self.handle is None or self._motion:
            return      # every refresh is drawn already (_fit_motion)
        wanted = moving_text.scrolls(lines, self._mpv_text("sub-ass-extradata", "")) \
            if lines and "\\move(" in str(lines) else False
        if wanted == getattr(self, "_scroll_frames", False):
            return
        try:
            if wanted:
                rate = moving_text.frame_rate(
                    self._mpv_number("display-fps"),
                    self._mpv_number("container-fps"),
                    self._mpv_number("speed") or 1.0)
                if rate is None:
                    return
                self.handle.command_async(
                    "vf", "add", f"@{moving_text.LABEL}:fps={rate:g}")
                logs.info(f"moving text: a line is scrolling at "
                          f"{self._position:.1f}s - drawn {rate:g} times a "
                          f"second, the picture unchanged")
            else:
                self.handle.command_async("vf", "remove", f"@{moving_text.LABEL}")
            self._scroll_frames = wanted
        except Exception:
            logs.exception("Could not change the rate subtitles are drawn at")

    def _shift_for_motion(self, seconds):
        """The sound and the subtitles `seconds` later, with the picture."""
        self._motion_shift = seconds
        try:
            self.handle["audio-delay"] = seconds
        except Exception:
            logs.exception("Could not move the sound with the picture")

    def _fit_motion(self):
        """Make the pictures in between, at the rate this screen shows them
        (helpers/motion) - or not, where there is nothing to gain or the GPU
        cannot. Asked at the first frame of a file, when the speed changes and
        at every save tick, which is what follows the window to a screen of
        another rate and catches a shader that has just been compiled."""
        if self._closing or self.handle is None or self._awaiting_first_frame:
            return
        try:
            display = self._mpv_number("display-fps")
            plan = "switched off" if not motion.enabled() else motion.plan(
                self._mpv_number("video-params/w"),
                self._mpv_number("video-params/h"),
                self._mpv_number("container-fps"), display,
                getattr(self, "_speed", 1.0),
                self._mpv_number("display-height"),
                self._mpv_number("display-width"))
            if isinstance(plan, str):
                if plan != self._motion_why:
                    logs.info(f"motion: off - {plan}")
                self._motion_why = plan
                self._drop_motion()
                return
            was, self._motion_why = self._motion, None
            if was and was["size"] == plan["size"] and \
                    abs(was["rate"] - plan["rate"]) < 0.01 * plan["rate"] and \
                    abs(was["step"] - plan["step"]) < 0.001 * plan["step"]:
                return
            if self._scroll_frames:
                self.handle.command_async("vf", "remove", f"@{moving_text.LABEL}")
                self._scroll_frames = False
            self.handle["glsl-shader-opts"] = motion.step_option(
                plan["step"], begins=not was)
            if not was or was["size"] != plan["size"]:
                self.handle["glsl-shaders"] = motion.shader_file(
                    plan["size"], plan["step"])
            # Only when its rate changed: rebuilding the filter is a hitch of
            # its own, and a 2x hold keeps the 1x rate (motion.plan).
            if not was or abs(was["rate"] - plan["rate"]) >= 0.01 * plan["rate"]:
                self.handle.command_async(
                    "vf", "add", f"@{motion.LABEL}:fps={plan['rate']:.4f}")
            self._motion = dict(plan, display=display)
            if abs(self._motion_shift - plan["frame_s"]) > 0.0005:
                self._shift_for_motion(plan["frame_s"])
                self._apply_sub_delay()
            self._motion_lost = None
            self._motion_bad = 0
            if getattr(self, "_motion_watch", None) is None:
                self._motion_watch = QTimer(self)
                self._motion_watch.setInterval(1000)
                self._motion_watch.timeout.connect(self._watch_motion)
            self._motion_watch.start()
            logs.info(f"motion: on - {plan['size'][0]}x{plan['size'][1]}, "
                      f"{1.0 / plan['step']:.2f} pictures a source frame at "
                      f"{display:.0f}Hz")
        except Exception:
            logs.exception("Could not set up the in-between pictures")

    def _drop_motion(self):
        """Back to the source's own frames."""
        if self._motion_shift:
            self._shift_for_motion(0.0)
            self._apply_sub_delay()
        if not self._motion:
            return
        self._motion = None
        self._motion_watch.stop()
        self.handle.command_async("vf", "remove", f"@{motion.LABEL}")
        self.handle.command_async("change-list", "glsl-shaders", "clr", "")

    def _watch_motion(self):
        """Leave it when the GPU cannot keep up after all (a game open beside
        the player): two seconds running with a sixth of the frames lost."""
        if self._closing or self.handle is None or not self._motion:
            return
        lost = ((self._mpv_number("frame-drop-count") or 0)
                + (self._mpv_number("vo-delayed-frame-count") or 0))
        before, self._motion_lost = self._motion_lost, lost
        if before is None:
            return
        if getattr(self, "_speed", 1.0) > 1.0:
            # Above 1x the filter keeps its 1x rate and mpv drops the pictures
            # the screen cannot show (motion.plan) - ~200 a second at 2x, by
            # design, which this would read as a GPU that cannot keep up.
            self._motion_bad = 0
            return
        bad = lost - before > self._motion["display"] / 6.0
        self._motion_bad = self._motion_bad + 1 if bad else 0
        if self._motion_bad < 2:
            return
        wait = motion.too_slow(self._motion["size"], self._motion["display"])
        # _save_position asks _fit_motion again every few seconds, which is
        # what brings it back once the wait is over.
        logs.info(f"motion: {lost - before:.0f} frames lost in a second, twice "
                  f"running - off for {wait:.0f}s, then tried again")
        self._fit_motion()

    def _picture_runs(self, limit, window, blink=None):
        """Whether the picture is advancing faster than the clock: its rate
        over the last `window` seconds against `speed`, over `limit` times.

        **The thing itself, where the gap to the sound was only a sign of
        it** (15 December 2026). His 240Hz panel was put in video-sync=audio
        for good a second time, two days after the first false verdict was
        retired: "picture +5792ms from its sound 840ms into display-resample,
        display 240Hz estimated against 240Hz". A picture running away opens
        that gap a few hundredths at a time; 5.8s at one look is a jump - a
        press of Right in the first second moves time-pos at once and
        audio-pts a moment later. A jump is not a rate, so it starts the
        window again - and so does a look later than `blink`, where a jump
        and a run could not be told apart."""
        now, shown = time.monotonic(), self._mpv_number("time-pos")
        seen = self.__dict__.setdefault("_picture_seen", [])
        if shown is None:
            return False
        if seen:
            step, took = shown - seen[-1][1], now - seen[-1][0]
            if (step < -0.05 or step > 0.5 + PICTURE_STEP_MAX * took
                    or (blink and took > blink)):
                seen.clear()
        seen.append((now, shown))
        while len(seen) > 2 and now - seen[1][0] >= window:
            seen.pop(0)
        took = now - seen[0][0]
        if took < window:
            return False
        speed = float(getattr(self, "_speed", 1.0) or 1.0)
        return (shown - seen[0][1]) / took > limit * speed

    def _watch_runaway(self):
        """Step out of display-resample when the picture is running away
        from its sound.

        A friend's first run on another machine (Windows 10), 28
        September 2026: "the vid player was always on X2 even if we
        change the playback speed", the sound normal. His log: mpv's
        "Audio/Video desynchronisation detected!" within half a second
        of the first frame on every one of six opens, h264, x265 and AV1
        alike (this machine's log: 4 in 19), and no `player cadence:`
        line - _watch_cadence looks for a display rate that moves and
        frames lost, and a runaway loses none.

        Reproduced here by presenting without waiting for vsync
        (d3d11-sync-interval=0), the state a driver's forced "vertical
        sync off" leaves: over 10s of wall clock the picture advanced
        30.8s, the sound 10.0s, 739 frames shown, avsync -26.6s, mpv's
        display estimate 8,696Hz. display-resample presents one frame per
        counted vsync, so when a present does not wait for one the
        picture runs at whatever rate the presents go - and `speed`
        cannot touch it, which is his "even if we change the playback
        speed". Under video-sync=audio the same unpaced presents gave
        10.01s / 10.00s / 240 frames, avsync 0.000.

        The switch alone froze the picture 4s while the sound caught up
        to where it had run; a seek to the sound's position after it had
        both in step within 0.5s. So the seek is part of the switch."""
        if self._closing or self.handle is None or self._cadence_switched:
            return
        avsync = self._mpv_number("avsync")
        if avsync is None:
            return
        gap = abs(avsync)
        # Strictly widening: paused, the gap stands still and is not a
        # runaway; after a seek it closes.
        running = self._picture_runs(RUNAWAY_RATE_SLOW, SYNC_PROBE_WINDOW_S)
        widening = running and gap > RUNAWAY_AVSYNC_S and gap > self._runaway_gap
        self._runaway_gap = gap
        self._runaway_bad = self._runaway_bad + 1 if widening else 0
        if self._runaway_bad < RUNAWAY_SAMPLES:
            return
        self._fall_back_to_audio_sync(
            f"picture {avsync:+.2f}s from its sound and widening")

    def _begin_smooth_sync(self):
        """Move the core from `audio`, where it starts, to display-
        resample at the first frame - and read the display's answer
        before the picture can run anywhere.

        His word on the runaway watch catching the fast picture after
        two seconds: "make it immediate". It cannot be read in audio
        mode (mpv reports no display timing there, and a paced and an
        unpaced display measured identical), so it is read the moment
        display-resample starts: mpv's estimate arrived at 52-53ms on an
        unpaced display, 4,763-5,411Hz against a 240Hz nominal, the
        picture 87-127ms ahead of its sound - one frame, then held a
        tenth of a second in audio. A machine that has failed it once
        never leaves audio again (video_backend.audio_sync_remembered)."""
        if (self._closing or self.handle is None or self._cadence_switched
                or video_backend.audio_sync_remembered()):
            return
        try:
            self.handle["video-sync"] = video_backend.SMOOTH_SYNC
        except Exception:
            logs.exception("Could not switch the video sync mode")
            return
        if self._sync_probe is None:
            self._sync_probe = QTimer(self)
            self._sync_probe.setInterval(SYNC_PROBE_MS)
            self._sync_probe.timeout.connect(self._probe_smooth_sync)
        self._sync_probe_at = time.monotonic()
        self._picture_seen = []
        self._sync_probe.start()

    def _probe_smooth_sync(self):
        if self._closing or self.handle is None or self._cadence_switched:
            self._sync_probe.stop()
            return
        into = (f"{(time.monotonic() - self._sync_probe_at) * 1000:.0f}ms "
                f"into {video_backend.SMOOTH_SYNC}")
        running = self._picture_runs(RUNAWAY_RATE, SYNC_PROBE_WINDOW_S,
                                     blink=0.1)
        shown = self._mpv_number("time-pos")
        heard = self._mpv_number("audio-pts")
        if shown is not None and heard is not None:
            gap = shown - heard
            if abs(gap) > SYNC_PROBE_GAP_S and not running:
                if not getattr(self, "_sync_probe_stale_said", False):
                    self._sync_probe_stale_said = True
                    logs.info(f"player sync: picture {gap:+.1f}s from its sound "
                              f"{into}, but not running fast - a seek the sound "
                              f"has not caught up with, still listening")
            elif abs(gap) > SYNC_PROBE_GAP_S:
                self._fall_back_to_audio_sync(
                    f"picture {gap * 1000:+.0f}ms from its sound {into}")
                return
        estimate = self._mpv_number("estimated-display-fps")
        nominal = self._mpv_number("display-fps")
        if estimate and nominal:
            low, high = SYNC_PROBE_BAND
            # Only while it is running, like the rest: a skip in the first
            # second read 83Hz of a steady 165 for a moment (15 December 2026).
            if running and not low <= estimate / nominal <= high:
                self._fall_back_to_audio_sync(
                    f"display {estimate:.0f}Hz estimated against "
                    f"{nominal:.0f}Hz {into}")
                return
            ratio = self._mpv_number("vsync-ratio")
            fps = (self._mpv_number("container-fps")
                   or self._mpv_number("estimated-vf-fps"))
            if ratio and fps:
                right = nominal / fps
                if ratio > right * SYNC_PROBE_RATIO_MAX and running:
                    self._fall_back_to_audio_sync(
                        f"vsync-ratio {ratio:.1f} against {right:.1f} {into}")
                    return
        if time.monotonic() - self._sync_probe_at > SYNC_PROBE_LIMIT_S:
            # A whole second in step: this display paces display-resample.
            # (No estimate at all means mpv never engaged display sync, and
            # the avsync watch is what is left to judge it.)
            self._sync_probe.stop()
            # Said, so his log proves the mode he watched in: on 13
            # December 2026 the only evidence the smooth mode was back was
            # the absence of a line.
            logs.info(f"player sync: {self._mpv_text('video-sync', 'N/A')} held "
                      f"- display {estimate or 0:.2f}Hz estimated against "
                      f"{nominal or 0:.0f}Hz, vsync-ratio "
                      f"{self._mpv_text('vsync-ratio', 'N/A')}, video "
                      f"{self._mpv_text('container-fps', 'N/A')}fps")

    def _fall_back_to_audio_sync(self, why):
        """Put this core in video-sync=audio for good, remember it for
        the machine, and bring the picture back to its sound."""
        self._cadence_switched = True
        if self._sync_probe is not None:
            self._sync_probe.stop()
        heard = self._mpv_number("audio-pts")
        shown = self._mpv_number("time-pos")
        gap = abs(shown - heard) if heard is not None and shown is not None else 0.0
        detail = (
            f"{why}, sync {self._mpv_text('video-sync', 'N/A')}, display "
            f"{self._mpv_number('estimated-display-fps') or 0:.0f}Hz "
            f"estimated against {self._mpv_number('display-fps') or 0:.0f}Hz, "
            f"vsync-ratio {self._mpv_text('vsync-ratio', 'N/A')}, "
            f"{self._mpv_text('mistimed-frame-count', 'N/A')} mistimed, "
            f"vo {self._mpv_text('current-vo', 'N/A')}, hwdec "
            f"{self._mpv_text('hwdec-current', 'N/A')}")
        reseat = heard is not None and gap > RESEAT_GAP_S
        logs.info(f"player runaway: {detail} - switching to video-sync=audio "
                  f"for this machine, " + (f"back to {heard:.1f}s" if reseat
                  else f"picture {gap * 1000:.0f}ms ahead, held"))
        try:
            self.handle["video-sync"] = "audio"
        except Exception:
            logs.exception("Could not switch the video sync mode")
            return
        video_backend.remember_audio_sync(detail)
        if reseat:
            self._seek_absolute(heard)

    def _save_position(self):
        self._watch_runaway()
        self._watch_cadence()
        self._fit_motion()
        if self._closing:
            return
        self._store_position()

    def _store_position(self):
        """Write where the picture is to the resume record, unless that
        would lose the place. See close_player for why this is apart from
        the periodic tick."""
        if not self._duration or self._position <= RESUME_MIN_S:
            return
        if self._position > self._duration * RESUME_MAX_FRACTION:
            return
        # **A seat still owed outranks a position short of it.** Measured
        # on the frozen build, 3 November 2026, resuming at 7:21 with the
        # file playing from the head: the record read 441.48, then 30.82
        # and 35.83 for ten seconds until the seek. A stop inside those ten
        # seconds would have left his next Continue at 0:35, with 7:21 gone
        # for good. Nothing plays short of the seat any more, but a source
        # that cannot seek still does, until SEAT_GIVE_UP_S says so.
        seat = self._resume_target
        if seat is not None and self._position < seat - RESUME_LANDED_TOLERANCE_S:
            return
        try:
            save_resume(self.entry, self.season, self.episode,
                        self._position, self._duration,
                        release=self._release_record())
        except Exception:
            logs.exception("Could not save the resume position")

    # ---- panels ------------------------------------------------------
    def _guard_click(self):
        """Swallow the click this panel change belongs to - and only it.

        Called on every open, close and rebuild, and by the skip button.
        The thing being guarded against is one *physical press* whose
        geometry moves under it: the press picks a row, the row rebuilds
        the panel, and the release a hundred milliseconds later lands
        "over the video" where the row used to be. So name that press
        instead of timing it (see PANEL_CLICK_GUARD_S for what timing it
        cost).

        Two orders are possible and both are covered:

        * the 40ms poll already saw the button go down, so `_press_seq`
          *is* this press - guard that number;
        * Qt delivered the row's mousePressEvent first, which is the
          usual order for a Card (it emits on press), so the poll has yet
          to count it - guard the next number.

        And a change with **no press behind it at all** - a late batch of
        sources redrawing the list, mpv's track-list arriving, Escape -
        guards nothing. That case is exactly the owner's second click:
        under the old stopwatch a background rebuild armed a 450ms window
        against a click the user had not made yet."""
        self._panel_guard = time.monotonic()
        if self._mouse_down:
            self._guarded_press = self._press_seq
        elif _left_button_down():
            self._guarded_press = self._press_seq + 1
        else:
            self._guarded_press = -1

    def _close_panel(self):
        # Guarded on every close as well as every show: the click that
        # picked a row can close (or rebuild) the panel mid-press, and
        # the poll's late sample must not read that press as a click on
        # whatever the panel uncovered - see _guard_click.
        self._guard_click()
        panel = self._panel
        if panel is not None:
            self._panel = None
            # Off the screen here, with its corners, rather than when the
            # deleteLater below is reached (_hide_overlay).
            _hide_overlay(panel)
            # Its smooth corners next, while every Python object behind
            # them is still alive - see _SmoothCorners.release for the
            # four corners left stuck on the video without this.
            corners = getattr(panel, "_atomic_corners", None)
            if corners is not None:
                try:
                    corners.release()
                except RuntimeError:
                    pass
            # The statistics panel's poll is a QTimer wired to a nested
            # `refresh` closure - the shape rules/ui.md, "A self-running
            # Qt object never calls a lambda", traced to python313
            # +0x6955b: between this deleteLater and the delete, a
            # collection can free the closure and the timer's next tick
            # calls it. Stopped here, while it is alive (4 December 2026,
            # found reading the panel; the fault was not reproduced on
            # this panel itself).
            stats_timer = getattr(panel, "stats_timer", None)
            if stats_timer is not None:
                try:
                    stats_timer.stop()
                except RuntimeError:
                    pass
            panel.deleteLater()
        self.setFocus()

    def _new_panel(self, title, kind, rebuild=False):
        """A fresh overlay panel, or None when this button just closed
        its own.

        Pressing Sources, Subtitles or any other lower-bar button while
        that button's panel is already up used to tear it down and build
        an identical one - which looks like nothing happening, and left
        no way to dismiss a panel except clicking the video (the owner's
        ask). The same button is now a toggle; a *different* button
        still swaps straight to its own panel.

        Callers must handle None by returning - see every _open_*_panel
        below.

        **Every reopen that is not a bar-button press must pass
        rebuild=True.** The toggle keys on the panel *kind*, so a panel
        redrawing itself - a drill-down, a picked row, a search result
        landing - looks identical to the button being pressed again and
        shuts instead. Shipped in 1.10.12 on both the streams drill-down
        (`_drill_streams`) and every Download row (`_dl_set`). The full
        list of internal reopens: _open_subtitle_panel, _open_tracks_panel,
        _open_streams_panel, _open_download_panel."""
        if (not rebuild and self._panel is not None
                and getattr(self._panel, "kind", "") == kind):
            self._close_panel()
            return None
        if (rebuild and self._panel is not None
                and getattr(self._panel, "kind", "") == kind):
            # Same panel, new contents: refill the native window that is
            # already up instead of destroying it and putting an
            # identical one in its place. See OverlayPanel.reset - with
            # progressive results this path now runs several times per
            # lookup, and each swap was a visible flash.
            try:
                self._panel.reset(title)
                return self._panel
            except RuntimeError:
                pass        # deleted under us; fall through to a new one
        self._close_panel()
        panel = OverlayPanel(self, title)
        panel.kind = kind
        panel.closed.connect(self._close_panel)
        panel.installEventFilter(self)
        self._panel = panel
        return panel

    # Column-1 language names, written the way Stremio writes them - the
    # owner's ask, 24 August 2026, twice, both times with a screenshot of
    # Stremio's panel: three columns, native-script names, a dot on what
    # is active. Codes not named here fall back to the bare code,
    # uppercased.
    _SUB_LANG_NAMES = {
        "ar": "العربية",
        "en": "English", "de": "Deutsch", "id": "Bahasa Indonesia",
        "ja": "日本語", "fr": "Français",
        "es": "Español", "pt": "Português", "it": "Italiano",
        "ru": "Русский",
        "tr": "Türkçe", "zh": "中文",
        "ko": "한국어",
    }

    # The pseudo-language holding the AI translations - a row of its own
    # in column 1, exactly where the owner's Stremio mock puts "Make
    # Arabic". Keeping it out of العربية matters: those are real Arabic
    # files, these are machine output, and the split is what lets a
    # person reach for either knowingly.
    _MAKE_ARABIC = "make-ar"

    # The pseudo-language holding the files he browsed to himself (the
    # "Add Subtitle File..." row). One row for all of them rather than
    # filing each under a guessed language: a subtitle file off a disk
    # very often carries no language anywhere in its name, and a row
    # nobody can find is worse than a row in an obvious place.
    _FROM_FILE = "from-file"

    @staticmethod
    def _sub_lang_key(value) -> str:
        """A language field collapsed to a two-letter key: 'ara', 'ar-sa'
        and 'arabic' are all one column-1 row."""
        code = str(value or "").strip().lower()
        if not code:
            return ""
        if subtitles_module is not None and subtitles_module.is_arabic_code(code):
            return "ar"
        return code[:2]

    def _muxed_subs(self) -> list:
        """The subtitle tracks that are *inside* the playing file.

        `self._tracks` is mpv's own track-list, and mpv lists a file
        handed to `sub-add` as a subtitle track like any other - which
        is every subtitle this app downloads or translates. So "the
        tracks the release carries" is the list without those, and the
        tell is `external-filename`, the same field
        `_external_sub_state` matches a loaded file on.

        Written 11 September 2026, with the highlight fix below: a
        downloaded OpenSubtitles row was being drawn *twice* in the
        variants column - once as itself and once as an `embedded` row
        named "Track 3" - and `_active_sub_key` read the language off
        whichever of the two mpv had selected."""
        return [t for t in self._tracks
                if t.get("type") == "sub" and not t.get("external-filename")]

    def _active_sub_key(self, embedded) -> str:
        """Which column-1 row owns the subtitle actually showing: a
        language key, _MAKE_ARABIC for a loaded AI translation, or ""
        for Off. This is what the dot marks - state, where the
        selection ring marks only where the user is browsing."""
        track = next((t for t in embedded if t.get("selected")), None)
        if track is not None:
            return self._sub_lang_key(track.get("lang"))
        label = self._subtitle_label or "Off"
        if label == "Off":
            return ""
        if label.startswith("Arabic (AI)"):
            return self._MAKE_ARABIC
        # A browsed file is filed under My Files whatever language it
        # turns out to be, so it is asked for first - its `lang` is
        # usually empty, and an empty key is Off's.
        if any((s.get("display_name") or s.get("release")) == label
               for s in self._file_subs):
            return self._FROM_FILE
        match = next((s for s in self._subtitles
                      if (s.get("display_name") or s.get("release")) == label),
                     None)
        return self._sub_lang_key(match.get("lang")) if match else "ar"

    def _open_subtitle_panel(self, rebuild=False):
        """The Subtitles panel, laid out the way Stremio lays its out -
        the owner's ask, 24 August 2026, sent with a screenshot:
        **Languages | Variants | Settings**, title-case headers, a dot
        on the active language and the active variant, and the AI
        translations filed under their own "Make Arabic" language row
        rather than mixed into العربية.

        Which language column 2 shows is `self._subs_panel_lang`, held
        on the page rather than the panel because every pick rebuilds
        the panel (see _new_panel) and the browse position has to
        survive that."""
        # Opening the panel is a request for results, however early it
        # comes - the automatic search waits for the first frame, a
        # person asking must not (see _ensure_subtitle_search).
        self._ensure_subtitle_search()
        panel = self._new_panel("Subtitles", "subs", rebuild)
        if panel is None:
            return          # the same button closed it
        panel.panel_width = 880

        columns = QWidget()
        columns.setStyleSheet("background: transparent; border: none;")
        row = QHBoxLayout(columns)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)
        lang_col, variant_col, settings_col = QVBoxLayout(), QVBoxLayout(), QVBoxLayout()
        for column in (lang_col, variant_col, settings_col):
            # A sliver of right margin on the scrolling two, so a row's
            # selection ring is not shaved off by its own scrollbar.
            column.setContentsMargins(0, 0, 6, 0)
            column.setSpacing(6)

        def scrolling(column):
            # Languages and Variants scroll independently - the owner's
            # ask - so a long variants list never drags the settings
            # column off screen. Settings stays plain: three steppers
            # always fit.
            holder = QWidget()
            holder.setStyleSheet("background: transparent; border: none;")
            holder.setLayout(column)
            area = scroll_area(holder)
            area.setStyleSheet("background: transparent; border: none;")
            area.viewport().setStyleSheet("background: transparent;")
            area.setFixedHeight(SUBS_PANEL_COLUMN_H)
            return area

        row.addWidget(scrolling(lang_col), stretch=3)
        row.addWidget(scrolling(variant_col), stretch=4)
        row.addLayout(settings_col, stretch=3)
        panel.body_layout.addWidget(columns)

        embedded = self._muxed_subs()
        # Files he browsed to first, then the search's rows: his own
        # pick should never be pushed down a list by a source answering
        # late. They are held apart from `self._subtitles` because
        # `_on_subtitles` replaces that list on every batch, and a file
        # added by hand must not be dropped by a search finishing.
        external = list(self._file_subs) + list(self._subtitles)
        arabic = [s for s in external
                  if subtitles_module is not None
                  and subtitles_module.is_arabic_code(s.get("lang"))]
        other = [s for s in external if s not in arabic]
        # **The file's own tracks count towards "is there anything to
        # translate".** The Make Arabic row used to be drawn only when
        # a *search* had returned a non-Arabic row, and the feedstock
        # was added inside the row's own branch - so a release carrying
        # an English track and a search that had found only Arabic (or
        # nothing yet) offered no Make Arabic row at all, whatever was
        # in the container. Read once here and used for both: it is
        # cached per file (_embedded_feedstock).
        feedstock = self._embedded_feedstock()
        # Whether a track inside the file is what is showing. An
        # external row is lit only when none is: mpv's `sid` is one
        # value, so a muxed pick *replaced* whatever file was loaded,
        # and leaving the old row lit on the strength of a stale
        # `_subtitle_label` is exactly his "the previous selected one
        # still highlighted" (11 September 2026).
        muxed_on = any(t.get("selected") for t in embedded)
        # Which muxed track this drawing of the panel was built against,
        # so mpv's own track-list confirmation a beat later can tell
        # "nothing changed" from "mpv chose differently" and only redraw
        # for the second (see the track-list branch of _on_property).
        self._subs_panel_sid = next((t.get("id") for t in embedded
                                     if t.get("selected")), None)
        translators = []
        try:
            if ai_translate is not None:
                translators = list(ai_translate.providers_available())
        except Exception:
            translators = []

        active = self._active_sub_key(embedded)
        browsing = getattr(self, "_subs_panel_lang", "") or (active or "ar")

        def browse(lang):
            self._subs_panel_lang = lang
            self._open_subtitle_panel(rebuild=True)

        # ---- column 1: languages ------------------------------------
        panel.add_group("Subtitles Languages", into=lang_col)
        # The dot says "subtitles are off"; the ring stays the browse
        # position, which OFF is not one of - both ringed at once was
        # the owner's "the off button keeps highlighted even if I
        # choose another".
        panel.add_row("OFF", "", self._subtitles_off,
                      selected=False, dot=active == "", into=lang_col)
        languages = ["ar"]
        for track in embedded:
            key = self._sub_lang_key(track.get("lang"))
            if key and key not in languages:
                languages.append(key)
        for item in other:
            if item in self._file_subs:
                continue        # filed under My Files, whatever it says
            key = self._sub_lang_key(item.get("lang"))
            if key and key not in languages:
                languages.append(key)
        if self._file_subs:
            languages.append(self._FROM_FILE)
        if (other or feedstock) and (translators or ai_translate is not None):
            languages.append(self._MAKE_ARABIC)
        for key in languages:
            name = ("Make Arabic" if key == self._MAKE_ARABIC
                    else "My Files" if key == self._FROM_FILE
                    else self._SUB_LANG_NAMES.get(key, key.upper()))
            panel.add_row(name, "",
                          lambda checked=False, k=key: browse(k),
                          selected=key == browsing, dot=key == active,
                          into=lang_col)
        # The owner's ask, 11 September 2026: "add a button in the
        # subtitles window ... to browse his files then add an external
        # subtitle file to this video". An action, not a language, so it
        # sits under them and wears the drill-down chevron - and it is
        # in column 1 because that column never changes with what is
        # being browsed, so the button is reachable from every state of
        # the panel, including "Searching...".
        panel.add_row("Add Subtitle File...",
                      "from this device",
                      lambda checked=False: self._browse_subtitle_file(),
                      chevron=True, into=lang_col)
        lang_col.addStretch(1)

        # ---- column 2: variants of the browsed language -------------
        panel.add_group("Subtitles Variants", into=variant_col)
        shown = 0
        if browsing != self._MAKE_ARABIC:
            for track in embedded:
                if self._sub_lang_key(track.get("lang")) != browsing:
                    continue
                panel.add_row(self._track_label(track), "embedded",
                              lambda checked=False, t=track:
                                  self._pick_embedded_sub(t),
                              selected=bool(track.get("selected")),
                              dot=bool(track.get("selected")),
                              into=variant_col)
                shown += 1

        def add_external(items):
            nonlocal shown
            for item in items:
                label = (item.get("display_name")
                         or item.get("release") or "Subtitle")
                parts = [str(p) for p in
                         (item.get("source"), item.get("format"),
                          item.get("release")) if p
                         # A browsed file's release name *is* its title,
                         # and the caption repeating the row's own name
                         # reads as two different facts.
                         and str(p) != label]
                # Say so when a line was produced by machine translation
                # rather than written by a person - which one you picked
                # should not be a guess.
                if item.get("translated"):
                    parts.insert(0, "auto-translated")
                # What the fit pass found (_sub_fit_worker): the rows
                # timed for the file on screen say so, and so do the ones
                # timed for another cut - the sync retimes those, but not
                # line for line.
                verdict = self._fit_of(item)
                if verdict is not None:
                    parts.insert(0, "made for this video" if verdict.get("fits")
                                 else "timed for another version")
                on = label == self._subtitle_label and not muxed_on
                panel.add_row(label, " · ".join(parts),
                              lambda checked=False, r=item:
                                  self._pick_subtitle(r),
                              selected=on, dot=on, into=variant_col)
                shown += 1

        if browsing == self._FROM_FILE:
            add_external(self._file_subs)
        elif browsing == "ar":
            add_external(self._fit_sorted(
                [s for s in arabic if s not in self._file_subs]))
        elif browsing == self._MAKE_ARABIC:
            # **Every provider the owner has a key for, not just the
            # first** - four pasted keys once offered exactly one
            # translator; a group per provider makes which model does
            # the work a choice at the moment of picking.
            # **The file's own English counts as feedstock.** The owner,
            # 4 September 2026: "if there is En embedded then add it as
            # an option so that AI can translate from, not just
            # Opensubtitles!". Listed first, because it needs no search
            # and no download - the lines are already on this disk.
            other = list(feedstock) + list(other)
            if translators and other:
                for provider in translators:
                    translator = ai_translate.label(provider)
                    for index, item in enumerate(other, start=1):
                        source_name = (item.get("display_name")
                                       or item.get("release") or "")
                        label = f"Arabic (AI) {index} {translator}"
                        on = label == self._subtitle_label and not muxed_on
                        # r/p/l bound per row - the loop variables are
                        # rebound on the next iteration.
                        panel.add_row(
                            label, f"translated from {source_name}",
                            lambda checked=False, r=item, p=provider, l=label:
                                self._pick_subtitle(r, provider=p, label=l),
                            selected=on, dot=on, into=variant_col)
                        shown += 1
            elif other:
                panel.add_message(
                    "Add an OpenAI, DeepSeek, Gemini or Anthropic key in "
                    "Settings > API Keys to translate the other languages' "
                    "subtitles into Arabic.", into=variant_col)
                shown += 1
        else:
            add_external([item for item in other
                          if item not in self._file_subs
                          and self._sub_lang_key(item.get("lang")) == browsing])

        if not shown:
            if not external and not embedded:
                panel.add_message(
                    "Searching..." if subtitles_module is not None
                    else "Subtitle search is not available in this build.",
                    into=variant_col)
            else:
                panel.add_message("Nothing found for this language yet.",
                                  into=variant_col)
        variant_col.addStretch(1)

        # ---- column 3: settings -------------------------------------
        panel.add_group("Subtitles Settings", into=settings_col)
        set_delay = panel.add_stepper(
            "Delay", self._delay_text(),
            lambda: self._nudge_delay(-SUB_DELAY_STEP),
            lambda: self._nudge_delay(SUB_DELAY_STEP),
            step_text=f"{SUB_DELAY_STEP:g}s", into=settings_col,
            on_typed=self._set_delay)
        set_size = panel.add_stepper(
            "Size", self._sub_size_text(),
            lambda: self._nudge_size(-SUB_SIZE_STEP),
            lambda: self._nudge_size(SUB_SIZE_STEP),
            step_text=f"{round(SUB_SIZE_STEP * 100 / SUB_SIZE_DEFAULT)}%",
            into=settings_col, on_typed=self._set_size_percent, signed=False)
        set_font = panel.add_stepper(
            "Font", self._sub_font_text(),
            lambda: self._cycle_sub_font(-1),
            lambda: self._cycle_sub_font(1),
            into=settings_col,
            chevrons=True)
        # Left raises the line, right lowers it - the arrows point the
        # way the text moves rather than the way mpv's number goes.
        set_pos = panel.add_stepper(
            "Vertical Position", self._sub_pos_text(),
            lambda: self._nudge_sub_pos(SUB_POS_OFFSET_STEP),
            lambda: self._nudge_sub_pos(-SUB_POS_OFFSET_STEP),
            step_text=str(SUB_POS_OFFSET_STEP), into=settings_col,
            on_typed=self._set_sub_pos)
        settings_col.addStretch(1)
        # Held on the panel, not captured in the nudge calls: the panel
        # is rebuilt whenever a subtitle is picked, and a setter
        # belonging to a deleted QLabel would take the process with it.
        panel.set_delay_text = set_delay
        panel.set_size_text = set_size
        panel.set_font_text = set_font
        panel.set_pos_text = set_pos
        panel.finish()
        self._show_panel(panel)

    def _sub_size_text(self):
        """The size as a percentage of the default, not the raw
        sub-font-size - the owner, 24 August 2026: "make the font size a
        percentage (%100) instead of numbers like 50". 55 is mpv's own
        default, so 100% is "what mpv would do untouched" - the same
        anchor `sub-scale` already divides by for .ass tracks
        (_apply_sub_style)."""
        return f"{round(self._sub_size * 100 / SUB_SIZE_DEFAULT)}%"

    def _delay_text(self):
        return f"{self._sub_delay:+.1f}s"

    def _sub_font_text(self):
        return self._sub_font or "Default"

    def _cycle_sub_font(self, step):
        """Step the Font row through "Default" and the installed choices,
        wrapping at either end, and remember it for every title."""
        options = [""] + _installed_sub_fonts()
        try:
            index = options.index(self._sub_font)
        except ValueError:
            index = 0
        self._sub_font = options[(index + step) % len(options)]
        try:
            app_settings.set_subtitle_font(self._sub_font)
        except Exception:
            logs.exception("Could not remember the subtitle font")
        self._apply_sub_font()
        self._update_stepper("set_font_text", self._sub_font_text())

    def _subtitles_off(self):
        if self.handle is not None:
            try:
                # Same async route as _pick_track - the panel's Off row
                # must not hitch behind a parked demuxer either.
                if hasattr(self.handle, "command_async"):
                    self.handle.command_async("set", "sub-visibility", "no")
                    self.handle.command_async("set", "sid", "no")
                else:                               # pragma: no cover
                    self.handle["sub-visibility"] = False
                    self.handle["sid"] = "no"
            except Exception:
                logs.exception("Turning subtitles off failed")
        self._subtitle_label = "Off"
        # Off is a choice too, and it has to stick: without this the
        # remembered pick would be re-applied on the very next episode
        # and the switch would look like it had done nothing.
        self._sub_auto_done = True
        self._sub_hand_pick = True      # Off is his too: nothing auto loads over it
        self._sub_page_token += 1
        self._sub_row = None
        self._pending_sub_choice = None
        try:
            forget_subtitle_choice(self.entry)
        except Exception:
            logs.exception("Could not forget the subtitle choice")
        # Rebuilt, not toggled: this runs from the panel's own "Off" row,
        # and the point is to move the highlight onto it - closing the
        # panel under the press would look like the click missed.
        self._open_subtitle_panel(rebuild=True)

    def _file_sub_row(self, path):
        """One browsed file as a subtitle row, added to `_file_subs`.

        Shaped like a search result so every existing path takes it
        unchanged - the panel's `add_external`, `_pick_subtitle`, the
        translator's feedstock list. `local_path` is what
        `_fetch_subtitle_worker` reads instead of fetching, and `url`
        carries the same string because that field is this row's
        identity everywhere else (`_sub_auto_failed`, the panel's
        de-duplication) and an empty one would make every file the same
        row. `lang` is left empty on purpose: a subtitle file off a disk
        very often says nothing about its language, and a guess that is
        wrong files it under a language he would then not find it in -
        My Files is where it goes instead (_FROM_FILE)."""
        name = os.path.basename(path)
        row = {"source": "This device", "lang": "",
               "format": (subtitles_module.format_of(name)
                          if subtitles_module is not None else "srt"),
               "url": path, "local_path": path,
               "release": name, "display_name": name}
        # Re-picking the same file replaces its row rather than stacking
        # a second identical one.
        self._file_subs = [s for s in self._file_subs
                           if s.get("local_path") != path] + [row]
        return row

    def _browse_subtitle_file(self):
        """Pick a subtitle file off this device and load it.

        The owner's ask, 11 September 2026: "add a button in the
        subtitles window in the vid player to make the user browse his
        files then add an external subtitle file to this video."

        **`DontUseNativeDialog` is not a style choice, it is the fix for
        the app freezing here** - the same one `downloads_page.
        ask_for_folder` carries, and this is the surface it was measured
        on. The native Windows picker runs its own Win32 modal loop, and
        while the player is open mpv owns a native child window in the
        same top-level; the two message loops deadlock. Qt's own dialog
        runs inside Qt's event loop and does not.

        The file is loaded straight away rather than just listed: "add
        an external subtitle file to this video" is one action, and a
        picked file that then had to be found again in a list would be
        two."""
        start = (self._last_sub_folder
                 or os.path.dirname(getattr(self, "_playing_path", "") or "")
                 or os.path.expanduser("~"))
        pattern = " ".join("*" + e for e in subtitles_module.FILE_EXTENSIONS
                           ) if subtitles_module is not None else "*.srt *.ass"
        path, _chosen = QFileDialog.getOpenFileName(
            self, "Add a subtitle file", start,
            f"Subtitles ({pattern});;All files (*)",
            options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        self._last_sub_folder = os.path.dirname(path)
        row = self._file_sub_row(path)
        # Land the panel on My Files, so the row that was just added is
        # the one on screen when it lights up.
        self._subs_panel_lang = self._FROM_FILE
        logs.info(f"subtitle: adding the file {row['display_name']}")
        self._pick_subtitle(row, label=row["display_name"])
        # The row exists now even though nothing has loaded yet, so the
        # panel is redrawn at once rather than at the end of the load -
        # coming back from the dialog to an unchanged panel reads as the
        # pick having missed. It lights when it loads
        # (_confirm_subtitle_loaded rebuilds again).
        if self._panel is not None and getattr(self._panel, "kind", "") == "subs":
            self._open_subtitle_panel(rebuild=True)

    def _pick_subtitle(self, result, provider=None, label=None, automatic=False,
                       toast_text="Loading Subtitle..."):
        """Load one subtitle, saying so until it has actually loaded.

        `provider` names the AI translator the picked row promised, and
        is None for every row that is already the language it says -
        which is what makes "Other Languages" mean it. `label` is the
        row's own text, carried through so the loaded track is named
        the same thing the row was and the highlight lands back on it
        (see _name_subtitles on deriving one string in one place).

        **Sticky, not a 2s toast.** Picking a non-Arabic row runs the
        whole file through the AI translator, which for a 400-cue
        episode is minutes, not moments - and the old transient toast
        said "Translating to Arabic With OpenAI..." and then vanished
        long before anything happened. The owner reported exactly that:
        an alert, and then no subtitle and no explanation. One toast now
        lives for the whole job and is handed each step's wording, so
        the end of it is always visible - loaded, or why not."""
        if subtitles_module is None:
            return
        # Any pick, by hand or automatic, closes the door on this
        # episode's auto-apply - see _auto_apply_subtitle. An automatic
        # one re-opens it if the row turns out not to work (_on_failed).
        self._sub_auto_url = str((result or {}).get("url") or "") if automatic else ""
        self._sub_auto_done = True
        # The row on screen (or on its way), which the fit pass weighs
        # against the rows made for this file; and a pick of his own,
        # which nothing automatic replaces (_auto_fit_pick).
        self._sub_row = (result, provider)
        if not automatic:
            self._sub_hand_pick = True
        # Remembered only once it has actually loaded (_on_subtitle_file):
        # a row that turns out to be unfetchable, unparseable or refused
        # by a translator must not become the thing every future episode
        # of this title tries first.
        self._pending_sub_choice = (result, provider, label)
        self._sub_page_token += 1       # a wait for another row's file ends
        self._sync_token += 1
        self._sync_skip = self._keeps_own_delay(result)
        self._drop_sub_toast()
        self._sub_toast = show_toast(self._toast_anchor(),
                                     toast_text, duration_ms=None)
        self._spawn(self._fetch_subtitle_worker, result, self._run,
                    provider, label)

    def _on_sub_page(self, result, label, run):
        """The site has no downloads left for the app: open the row's page
        and wait for the file he downloads there (helpers/subtitle_inbox).

        At once for a row he pressed. An automatic pick is noted and goes on
        to the next row first; _open_owed_page decides once they have all
        had their turn."""
        if self._closing or run != self._run:
            return
        if self._sub_auto_url:
            if self._sub_page_owed is None:
                self._sub_page_owed = (result, label)
            self._on_failed(subtitles_module.limit_message(result)
                            or "That Subtitle Could Not Be Downloaded", run)
            return
        if not self._sub_row or self._sub_row[0] is not result:
            return              # another row was pressed since
        self._open_sub_page(result, label, run)

    def _open_owed_page(self):
        """Open the page of the row the app wanted by itself and was refused.
        True when it did.

        His report, 30 December 2026: "when pressed next ep, and the SubDL
        could not load, it did not open the site for me!" - "I did not press
        anything". His log, Yozakura S01E25 and E26: every SubDL row refused
        within a second of the first frame, then a machine translation on
        one and nothing on the other, and the page only when he pressed a
        row himself. So it opens when no person's translation is on screen,
        on its way or left to try. Once an episode, never over a pick of his
        own or Off, for the first row refused: the one matching what he
        last watched with."""
        if self._sub_page_owed is None or self._closing \
                or self._sub_hand_pick or not self._subs_search_done \
                or self._pending_sub_choice is not None:
            return False
        result, label = self._sub_page_owed
        current, provider = self._sub_row or (None, None)
        if provider or (current and not current.get("translated")):
            return False
        lang = str(result.get("lang") or "").lower()
        if not self._fit_done and any(
                str(s.get("lang") or "").lower() == lang
                and not s.get("translated")
                and str(s.get("url") or "") not in self._sub_auto_failed
                for s in self._subtitles):
            return False                # the fit pass has still to choose
        if any(subtitles_module.is_arabic_code(t.get("lang"))
               for t in self._muxed_subs()):
            return False
        self._sub_page_owed = None
        if not subtitles_module.browser_page(result):
            return False
        self._open_sub_page(result, label, self._run)
        return True

    def _open_sub_page(self, result, label, run):
        page = subtitles_module.browser_page(result)
        before = subtitle_inbox.snapshot(subtitle_inbox.folder())
        # The browser is about to cover the picture.
        if not self._paused:
            self.toggle_pause()
        try:
            import webbrowser
            opened = webbrowser.open(page)
        except Exception:
            opened = False
        if not opened:
            self._on_failed("The Subtitle's Page Could Not Be Opened", run)
            return
        logs.info(f"subtitle: {result.get('source')} is out of downloads; its "
                  f"page is open and the Downloads folder is watched")
        # Gone after a few seconds, though the wait goes on without it: "the
        # alert should be there for only few seconds, not all the time!!!"
        # (30 December 2026). As a step of the job it stayed for all of it.
        self._finish_sub_toast(f"{result.get('source')}'s Limit Is Reached. "
                               f"Press Download on Its Page and It Loads Here",
                               SUB_PAGE_TOAST_MS)
        self._sub_page_token += 1
        self._spawn(self._sub_page_worker, result, label, run,
                    self._sub_page_token, before)

    def _sub_page_worker(self, result, label, run, token, before):
        def stopped():
            return (self._closing or run != self._run
                    or token != self._sub_page_token)
        try:
            row = subtitle_inbox.wait_for(
                result, list(self._subtitles or []), before, stopped)
            if stopped():
                return
            if row is None:
                self._work.failed.emit("No Subtitle Was Downloaded", run)
            else:
                self._work.sub_arrived.emit(
                    row, label if row is result else row.get("display_name"),
                    run, token)
        except Exception:
            logs.exception("Waiting for a downloaded subtitle failed")

    def _on_sub_arrived(self, row, label, run, token):
        if self._closing or run != self._run or token != self._sub_page_token:
            return
        self._pick_subtitle(row, label=label)

    def _drop_sub_toast(self):
        """Close a subtitle toast still up from an earlier pick, so two
        picks in a row do not stack two sticky boxes in the corner."""
        toast, self._sub_toast = getattr(self, "_sub_toast", None), None
        if toast is None:
            return
        try:
            toast.close()
        except RuntimeError:
            pass        # already gone on the C++ side

    def _finish_sub_toast(self, text, duration_ms=2600):
        """Put `text` into the live subtitle toast and let it fade."""
        toast, self._sub_toast = getattr(self, "_sub_toast", None), None
        finish_toast(toast, self._toast_anchor(), text, duration_ms)

    def _on_sub_note(self, message, run):
        """A step of the subtitle job, into the toast already up.

        Never fades on its own: the job is still running, and the
        translator's own progress lands here too."""
        if self._closing or run != self._run:
            return
        toast = getattr(self, "_sub_toast", None)
        if toast is None:
            self._sub_toast = show_toast(self._toast_anchor(), message,
                                         duration_ms=None)
            return
        try:
            toast.set_text(message, None)
        except RuntimeError:
            self._sub_toast = show_toast(self._toast_anchor(), message,
                                         duration_ms=None)

    def _set_delay(self, seconds):
        """A delay typed into the panel, in seconds."""
        self._delay_edits += 1
        self._sub_delay = round(float(seconds), 2)
        self._apply_sub_delay()
        self._update_stepper("set_delay_text", self._delay_text())
        self._remember_sub_prefs()

    def _set_size_percent(self, percent):
        """A size typed into the panel, as the percentage it displays.

        Clamped to the stepper's own bounds - the field is free text and
        400% would put one word on the screen (the same reasoning
        _restore_sub_prefs records for the saved file)."""
        raw = float(percent) * SUB_SIZE_DEFAULT / 100.0
        self._sub_size = max(SUB_SIZE_MIN, min(SUB_SIZE_MAX, raw))
        self._apply_sub_style()
        self._update_stepper("set_size_text", self._sub_size_text())
        self._remember_sub_prefs()

    def _set_sub_pos(self, offset):
        """A vertical offset typed into the panel."""
        self._sub_pos_offset = max(SUB_POS_OFFSET_MIN,
                                   min(SUB_POS_OFFSET_MAX, float(offset)))
        self._apply_sub_position()
        self._update_stepper("set_pos_text", self._sub_pos_text())
        self._remember_sub_prefs()

    def _nudge_delay(self, delta):
        self._delay_edits += 1
        self._sub_delay = round(self._sub_delay + delta, 2)
        self._apply_sub_delay()
        self._update_stepper("set_delay_text", self._delay_text())
        self._remember_sub_prefs()

    def _nudge_size(self, delta):
        self._sub_size = max(SUB_SIZE_MIN, min(SUB_SIZE_MAX, self._sub_size + delta))
        self._apply_sub_style()
        self._update_stepper("set_size_text", self._sub_size_text())
        self._remember_sub_prefs()

    def _restore_sub_prefs(self):
        """Load this episode's remembered delay, size and position.

        Clamped to the same bounds the steppers enforce - the file is
        editable and a size of 4000 would put one word on the screen.
        Silent when there is nothing stored, which leaves every value at
        the default it already had."""
        stored = load_sub_prefs(self.entry, self.season, self.episode)
        if not stored:
            return
        try:
            self._sub_delay = round(float(stored.get("delay") or 0.0), 2)
            synced = stored.get("sync_delay")
            if (synced is not None and abs(self._sub_delay - float(synced)) < 0.05) \
                    or (synced is None and abs(self._sub_delay) >= self.HAND_DELAY_MAX_S):
                self._sync_set_delay = self._sub_delay   # the sync's, not his
            size = int(stored.get("size") or SUB_SIZE_DEFAULT)
            self._sub_size = max(SUB_SIZE_MIN, min(SUB_SIZE_MAX, size))
            offset = int(stored.get("pos_offset") or 0)
            self._sub_pos_offset = max(SUB_POS_OFFSET_MIN,
                                       min(SUB_POS_OFFSET_MAX, offset))
        except (TypeError, ValueError):
            logs.exception("Stored subtitle preferences were unreadable")

    def _remember_sub_prefs(self, synced=False):
        """Write the three levers onto this episode's record.

        On every nudge rather than on close: the player can be killed,
        the machine can sleep, and a preference that only survives a
        clean exit is one the user will find missing exactly when they
        notice it. One `storage.update_entry` per press is a re-read and
        a write of one small file, which is what the resume position
        already pays every five seconds."""
        if self._closing:
            return
        save_sub_prefs(self.entry, self.season, self.episode,
                       self._sub_delay, self._sub_size, self._sub_pos_offset,
                       synced=synced)

    def _apply_sub_delay(self):
        """Push the delay onto every subtitle mpv is showing.

        The secondary track as well as the primary: a release with a
        muxed signs track and a loaded Arabic one shows both, and moving
        only the primary leaves half the screen out of step.

        **Read back, don't assume.** "The delay does nothing on this
        subtitle" was investigated against real mpv (v0.41): the write is
        accepted and applied for one external .srt, for two, and with a
        secondary track selected - the step being a tenth of a second
        with no hold-to-repeat was the whole story. But a silent write is
        the one thing that would have made that investigation
        unnecessary, so the value is read back now and a disagreement is
        said out loud once rather than logged into nothing."""
        if self.handle is None:
            return
        # What mpv is told is the viewer's delay and the picture's own.
        wanted = self._sub_delay + getattr(self, "_motion_shift", 0.0)
        for prop in ("sub-delay", "secondary-sub-delay"):
            try:
                self.handle[prop] = wanted
            except Exception:
                # secondary-sub-delay does not exist on every mpv; the
                # primary is the one that must not fail quietly.
                if prop == "sub-delay":
                    logs.exception("Subtitle delay change failed")
        try:
            actual = float(self.handle["sub-delay"])
        except Exception:
            return
        if abs(actual - wanted) < 0.001 or self._delay_warned:
            return
        self._delay_warned = True
        logs.warning(f"mpv kept sub-delay at {actual:.2f} after being asked"
                     f" for {wanted:.2f}")
        show_toast(self._toast_anchor(), "This Player Refused the Subtitle Delay")

    def _apply_sub_style(self):
        """Size the subtitles, whichever renderer is drawing them.

        **`sub-font-size` does not touch an .ass** - that is the owner's
        bug report, and it is mpv working as designed: ASS/SSA is drawn
        by libass from the script's own styles, and the `sub-*` font
        options apply to plain text only. `sub-scale` is the one that
        reaches it, because mpv's `sub-ass-override` defaults to
        `scale` (read back from this build's mpv, not assumed), which
        means "the script's styles, multiplied by sub-scale".

        So both are set, from one number: the font size for SRT and the
        equivalent multiplier for ASS. Measured on this build's mpv with
        a generated .ass and .srt - sub-delay already moved both, which
        is why only the size needed a second lever."""
        if self.handle is None:
            return
        try:
            self.handle["sub-font-size"] = self._sub_size
        except Exception:
            logs.exception("Subtitle size change failed")
        try:
            # Relative to mpv's own default, so "55" stays 1.0 and the
            # stepper's numbers keep meaning what they always meant.
            self.handle["sub-scale"] = round(
                self._sub_size / float(SUB_SIZE_DEFAULT), 3)
        except Exception:
            logs.exception("Subtitle scale change failed")
        self._apply_sub_font()

    def _apply_sub_font(self):
        """Draw subtitles in the Font row's family, or in their own.

        Two levers, for the same reason size has two (_apply_sub_style):
        `sub-font` reaches text tracks only, and an .ass - what most
        Arabic fansubs are - is drawn by libass in each style's own font.
        `sub-ass-style-overrides=FontName=...` swaps the styles' font and
        keeps every position. Measured 2 October 2026 on this build's
        libmpv with a generated Arabic .ass (a dialogue line and a pos()
        sign) and .srt: the override changed both lines and the sign kept
        its place; `sub-ass-override=force`, the other way to reach an
        .ass, shrank the dialogue to the text tracks' size and was not
        used. Set live in 1.5ms, and clearing both restores the file's
        own picture exactly (screenshot diff, zero pixels). A sign that
        names its font inline (an fn tag) keeps it; one that only names a
        style takes the chosen font too - the cost of the one lever that
        does not move anything."""
        if self.handle is None:
            return
        family = self._sub_font
        try:
            self.handle["sub-font"] = family or SUB_FONT_DEFAULT
        except Exception:
            logs.exception("Subtitle font change failed")
        try:
            self.handle["sub-ass-style-overrides"] = (
                [f"FontName={family}"] if family else [])
        except Exception:
            logs.exception("Subtitle style font change failed")

    def _update_stepper(self, name, text):
        """Write a new value into a stepper row if that row is still on
        screen. RuntimeError is the case that matters: the panel can be
        closed between a click and this call, and its QLabel is then a
        deleted C++ object behind a live Python name."""
        setter = getattr(self._panel, name, None) if self._panel is not None else None
        if setter is None:
            return
        try:
            setter(text)
        except RuntimeError:
            pass

    def _open_tracks_panel(self, rebuild=False):
        # **Audio only.** The owner, 7 September 2026: "remove the
        # Subtitles in this file section from the embedded translation
        # window since they already appear in the subtitles window, and
        # rename the window as Audio". The file's subtitle tracks are
        # rows of the Subtitles panel (_embedded_feedstock, "in this
        # file"), so this panel held them twice.
        panel = self._new_panel("Audio", "tracks", rebuild)
        if panel is None:
            return          # the same button closed it
        audio = [t for t in self._tracks if t.get("type") == "audio"]
        # Row cards by (property, track id), so a later pick moves the
        # highlight through card.set_selected instead of rebuilding the
        # whole panel - see _sync_track_rows/_highlight_tracks.
        panel.track_rows = {}
        if not audio:
            panel.add_message("This source has no selectable audio tracks.")
        for track in audio:
            panel.track_rows[("aid", track.get("id"))] = panel.add_row(
                self._track_label(track), track.get("codec") or "",
                lambda checked=False, t=track: self._pick_track("aid", t),
                selected=bool(track.get("selected")))
        panel.finish()
        self._show_panel(panel)

    def _sync_track_rows(self) -> bool:
        """Add or remove rows on the open tracks panel so they match
        `self._tracks`, without tearing the panel down.

        mpv re-emits track-list whenever a track joins or leaves - every
        external subtitle load does (sub_add fires mid-playback when a
        download or AI translation lands), and the old answer was
        `_open_tracks_panel(rebuild=True)`: a deleteLater of a native
        child window over the running video, measured as the panel
        visibly stuttering while the user was in it picking a track. A
        joined track is instead inserted at the end of its own group
        (mpv numbers new tracks upward, so that is also id order) and
        the panel re-laid to fit - a geometry change on the live native
        window, not a teardown.

        Returns False when only a rebuild can represent the change: no
        tracks panel is open, a whole group would have to appear (a
        panel built without any subtitles has no SUBTITLES header or Off
        row to insert under), or the cards are already deleted C++
        objects behind live Python names (the panel closed under us)."""
        panel = self._panel
        rows = getattr(panel, "track_rows", None) if panel is not None else None
        if rows is None or getattr(panel, "kind", "") != "tracks":
            return False
        # Audio rows only, since the panel became Audio (7 September
        # 2026): a subtitle track joining or leaving is the Subtitles
        # panel's business and must not rebuild this one.
        current = {("aid", t.get("id")): t
                   for t in self._tracks if t.get("type") == "audio"}
        added = [key for key in current if key not in rows]
        gone = [key for key in rows if key not in current]
        if not added and not gone:
            return True
        try:
            layout = panel.body_layout
            for key in gone:
                card = rows.pop(key)
                card.hide()      # deleteLater is a frame away; hide now
                card.deleteLater()
            for key in sorted(added,
                              key=lambda k: (0 if k[0] == "aid" else 1, k[1])):
                prop, track = key[0], current[key]
                # After the last surviving row of the same group. The Off
                # row anchors an empty subtitle group - it is keyed
                # ("sid", None), so a first external sub lands under it.
                anchor = max((layout.indexOf(card)
                              for k, card in rows.items() if k[0] == prop),
                             default=-1)
                if anchor < 0:
                    return False    # the whole group is new: rebuild
                rows[key] = panel.add_row(
                    self._track_label(track), track.get("codec") or "",
                    lambda checked=False, p=prop, t=track:
                        self._pick_track(p, t),
                    index=anchor + 1)
        except RuntimeError:
            return False
        # Grow (or shrink) the panel to its new content - resizing the
        # live native window is smooth where recreating it is not.
        self._layout_overlays()
        return True

    def _highlight_tracks(self) -> bool:
        """Repaint the open tracks panel's rows from `self._tracks`.

        A pure repaint: `_sync_track_rows` has already made the row set
        match the track list, so every pass covers every row - which is
        what keeps exactly one row lit per group, with Off lit only
        while no sub track is selected. Returns False when there is no
        tracks panel, or its cards are deleted C++ objects (the panel
        closed between the event and this call).

        This exists because rebuilding stutters. `_pick_track` used to
        call `_open_tracks_panel(rebuild=True)`, which deleteLater'd the
        panel - a native child window over a running video - and built a
        fresh one, and mpv's own track-list confirmation a beat later did
        it a second time. Two teardowns per click of a native window
        above the video surface is exactly the flicker the owner saw."""
        panel = self._panel
        rows = getattr(panel, "track_rows", None) if panel is not None else None
        if not rows or getattr(panel, "kind", "") != "tracks":
            return False
        # **Only audio and sub tracks, and that filter is the whole of a
        # shipped bug.** This read `"aid" if type == "audio" else "sid"`
        # over every selected track, so mpv's *video* track - always
        # selected - became ("sid", <video id>). mpv numbers ids per
        # type, so the video track is id 1 and the first subtitle is
        # also id 1: the forged key lit that subtitle whenever a video
        # was playing, while no_sub below correctly lit Off as well.
        # Two rows lit at once in the subtitle group, which is exactly
        # what the owner reported ("it selected both and it is
        # confusing") - and it needed no clicking to appear.
        selected = set()
        for track in self._tracks:
            kind = track.get("type")
            if kind in ("audio", "sub") and track.get("selected"):
                selected.add(("aid" if kind == "audio" else "sid",
                              track.get("id")))
        no_sub = not any(t.get("type") == "sub" and t.get("selected")
                         for t in self._tracks)
        try:
            for key, card in rows.items():
                card.set_selected(
                    no_sub if key == ("sid", None) else key in selected)
        except RuntimeError:
            # The panel was closed between the click and this call; its
            # cards are deleted C++ objects behind live Python names.
            return False
        return True

    @staticmethod
    def _track_label(track):
        parts = [str(track.get("title") or "").strip(),
                 str(track.get("lang") or "").strip()]
        text = " · ".join(p for p in parts if p)
        return text or f"Track {track.get('id')}"

    def _pick_embedded_sub(self, track):
        """Select a muxed subtitle track *and* remember it - the two
        halves of what a person means by picking one."""
        self._sub_auto_done = True      # a hand pick owns this episode
        self._sub_hand_pick = True
        self._sub_page_token += 1
        self._sub_row = None
        # **What was showing is no longer showing.** mpv's `sid` holds
        # one value, so selecting a track inside the file replaces
        # whatever downloaded subtitle was loaded - and `_subtitle_label`
        # is the panel's record of *that*. Left as it was, the old
        # OpenSubtitles row stayed lit beside the new one: his "the
        # previous selected one still highlighted even when I re-open
        # the subtitles window", 11 September 2026.
        self._subtitle_label = self._track_label(track)
        self._pick_track("sid", track)
        self._remember_embedded_sub(track)

    def _remember_embedded_sub(self, track):
        """File an embedded subtitle pick the way an external one is.

        The owner, 4 September 2026: "when I close the app it saves the
        position delay and the size but does not load the subtitle was
        selected!". The three levers are written by _remember_sub_prefs
        on every nudge; the *track* was written only by
        _remember_subtitle_choice, and that runs on one path - after
        `sub_add` succeeds, which is a downloaded file. A track already
        muxed into the release is chosen with `sid` and nothing recorded
        it, so the delay and the size came back on the next open and the
        subtitle did not.

        Filed in the same shape a downloaded one is, with `kind`
        naming which sort it is - see _match_subtitle_choice, which
        selects on that. `title` is carried because a release can hold
        two tracks of one language (signs and full), and the id alone
        is not stable: mpv numbers tracks per file, and the next play of
        this episode may be a different release.
        """
        if track is None:
            return
        try:
            recipe = {"kind": "embedded",
                      "lang": str(track.get("lang") or "").lower(),
                      "title": str(track.get("title") or ""),
                      "sid": int(track.get("id") or 0),
                      "source": "", "provider": None,
                      "label": self._track_label(track)}
            save_subtitle_choice(self.entry, **{
                k: v for k, v in recipe.items()
                if k in ("lang", "source", "provider", "label")})
            save_sub_prefs(self.entry, self.season, self.episode,
                           self._sub_delay, self._sub_size,
                           self._sub_pos_offset, choice=recipe)
        except Exception:
            logs.exception("Could not remember the embedded subtitle")

    def _pick_track(self, prop, track):
        if self.handle is None:
            return
        try:
            # Asynchronous on purpose: mpv applies an embedded track
            # switch on its core thread, and the synchronous property
            # write held this (UI) thread through the decoder
            # reconfigure - felt as the panel hitching right as a row
            # was clicked. The return value was never the feedback
            # anyway; mpv's track-list observation is what confirms or
            # corrects the pick (see _on_property).
            if hasattr(self.handle, "command_async"):
                self.handle.command_async(
                    "set", prop,
                    "no" if track is None else str(int(track.get("id"))))
                if prop == "sid" and track is not None:
                    self.handle.command_async("set", "sub-visibility", "yes")
            else:
                self.handle[prop] = ("no" if track is None
                                     else int(track.get("id")))
                if prop == "sid" and track is not None:
                    self.handle["sub-visibility"] = True
        except Exception:
            logs.exception("Track change failed")
        # The local list's `selected` flags are updated here, before the
        # rebuild, rather than waiting for mpv: the property write above
        # is asynchronous, and the track-list observation confirming it
        # arrives a beat later - so the rebuilt panel used to highlight
        # the *old* row until the panel was closed and reopened (the
        # owner's report). mpv's own answer still lands in _on_property,
        # which refreshes the panel again if it disagrees.
        if prop == "sid" and track is not None and not track.get("external"):
            self._drop_sync_delay("the file's own track is on its clock")
        kind = "audio" if prop == "aid" else "sub"
        picked = None if track is None else track.get("id")
        for entry in self._tracks:
            if entry.get("type") == kind:
                entry["selected"] = (picked is not None
                                     and entry.get("id") == picked)
        if kind == "audio":
            self._update_audio_pill()
        # In place, always: rows are added or removed to match the track
        # list and then repainted. A rebuild is only for a change the
        # panel structurally cannot absorb (see _sync_track_rows).
        #
        # **Only while a tracks panel is actually up.** The owner, 5
        # September 2026: "the player opens with the Audio and Subtitle
        # Tracks panel showing after some picks". `_sync_track_rows`
        # answers False for "no tracks panel is open" as well as for "the
        # open one cannot absorb this", and the rebuild below then built
        # one - `_new_panel(rebuild=True)` creates a panel when there is
        # none. Every *automatic* pick comes through here with no panel
        # up: `_apply_audio_default` moving a film to English,
        # `_apply_remembered_track` restoring last time's muxed subtitle,
        # `_auto_select_arabic_track` taking an Arabic track. Measured
        # offscreen with the real unbound methods on a stub page: all
        # three, and a plain `_pick_track` with no panel, ended with a
        # visible tracks panel; picking a muxed subtitle from the
        # Subtitles panel replaced *that* panel with the tracks one. With
        # this guard every one of them leaves the panels exactly as they
        # were, and the control (tracks panel open, pick a row) still
        # repaints in place. Nothing is lost for the closed case: mpv's
        # own track-list confirmation lands in _on_property, which is
        # already guarded the same way.
        if self._panel is not None and getattr(self._panel, "kind", "") == "tracks":
            if not (self._sync_track_rows() and self._highlight_tracks()):
                self._open_tracks_panel(rebuild=True)
        # **And a Subtitles panel follows a subtitle pick.** The guard
        # above was written for the tracks panel alone (5 September
        # 2026), and a muxed subtitle is picked from *this* panel as
        # well - his "I select the embedded subtitle, it does not get
        # highlighted immediately, I need to close the subtitles window
        # then re-open it". Measured on the real unbound methods, 11
        # September 2026: the panel's rows after the pick were identical
        # to the ones before it, down to the ring on the row he had just
        # moved off. Rebuilt rather than repainted because this panel
        # has no row registry to repaint through - and a rebuild here is
        # `OverlayPanel.reset` refilling the window that is already up,
        # the same route the external pick's confirmation already takes
        # (_confirm_subtitle_loaded), not a native window torn down.
        elif (prop == "sid" and self._panel is not None
                and getattr(self._panel, "kind", "") == "subs"):
            self._open_subtitle_panel(rebuild=True)

    # How often the connection panel re-reads the swarm. The numbers
    # move constantly and nobody reads them faster than this; a second
    # also keeps the libtorrent status call off the frame budget.
    STATS_POLL_MS = 1000

    @staticmethod
    def _rate_text(bytes_per_second) -> str:
        """A download rate the way the owner's screenshot writes it -
        "6.55 MB/s". Decimal MB, matching every other size this app
        prints (release sizes come from the indexers in decimal too)."""
        rate = float(bytes_per_second or 0.0)
        if rate >= 1_000_000:
            return f"{rate / 1_000_000:.2f} MB/s"
        if rate >= 1_000:
            return f"{rate / 1_000:.0f} KB/s"
        return f"{int(rate)} B/s"

    def _refresh_disk_reach(self):
        """Put how much of a torrent's file is on disk ahead of the
        playhead into the seek strip's light band.

        **The band used to be mpv's `demuxer-cache-time` alone**, which
        is what mpv has read into memory - capped by demuxer_max_bytes
        (64MiB) - not what the swarm has put on disk. The owner: "the
        light part of the seeker bar ... only shows ~2 mins ahead".
        Measured 14 November 2026 on the real engine: one unbroken run
        of 196MB on disk ahead of the reader, about three minutes at the
        test's rate, while mpv's cache can only ever hold 64MiB.

        **A byte becomes a time through the file's own seek index**
        (the Cues, or an MP4's sample tables - parsed once at the first
        frame by warm_seek_index, so this reads a table and parses
        nothing). It used to be in proportion to the file, and the
        owner's 23 November 2026 screenshot is what that cost: "why is
        it loading while it says that there is ~60 sec loaded already".
        On his Mythic Quest S02E05 the proportion put the playhead 80MiB
        behind the byte mpv was reading and the next missing piece 63s
        ahead of it, while the stream sat on that very piece for 29.5s -
        nothing was ahead at all (torrent_engine.on_disk has the
        numbers). The proportion stays only for a file without an index.
        The band is the larger of this and mpv's own reach."""
        reach = 0.0
        try:
            torrent_hash = self._engine_hash
            duration = float(self._duration or 0.0)
            if torrent_hash and duration > 0:
                from helpers import torrent_engine
                position = float(self._position or 0.0)
                found = torrent_engine.on_disk(
                    torrent_hash, from_fraction=position / duration,
                    from_seconds=position)
                if found and "reach_seconds" in found:
                    exact = found["reach_seconds"]
                    if exact is None and float(found["reach_fraction"]) >= 1.0:
                        reach = duration
                    elif exact is not None:
                        reach = min(duration, float(exact))
                elif found:
                    reach = min(duration,
                                float(found["reach_fraction"]) * duration)
        except Exception:
            reach = 0.0
        self._disk_reach_s = reach
        try:
            self.seek_bar.set_buffered(max(
                reach, float(getattr(self, "_buffered_to", 0.0) or 0.0)))
        except Exception:
            pass

    # Within this many seconds of the end counts as loaded to the end: a
    # demuxer's reach stops at the last packet's timestamp, which sits a
    # frame or an audio block short of the duration mpv reports.
    LOADED_END_SLACK_S = 1.0

    def _link_loaded_text(self, kind) -> str:
        """The Completed row for a stream with no swarm behind it.

        The owner, 14 November 2026: "if the video is 100% loaded make it
        shows 100% not '-'!!!!" - after this row read "-" for every
        debrid play. A finished file on disk is whole. An HTTPS link has
        no file filling anywhere, so what is "completed" is how far into
        the video mpv has loaded - the end of its demuxer cache, the same
        reach the seek strip's light band draws - over the duration, and
        100% once that reaches the end. Before mpv knows a duration there
        is nothing to divide by, and the row says so with "-"."""
        if kind == "disk":
            return "100.00 %"
        duration = float(self._duration or 0.0)
        if duration <= 0:
            return "-"
        reach = float(getattr(self, "_buffered_to", 0.0) or 0.0)
        if reach >= duration - self.LOADED_END_SLACK_S:
            return "100.00 %"
        return f"{max(0.0, reach) / duration * 100:.2f} %"

    def _playing_info_hash(self):
        """The info hash of the release actually on screen, or "" when
        this episode is not a torrent at all (a direct URL, a debrid
        link). The panel says so rather than showing three zeroes."""
        stream = None
        if 0 <= self._stream_index < len(self._streams):
            stream = self._streams[self._stream_index]
        return str((stream or {}).get("info_hash") or "").lower()

    def _mpv_number(self, name, default=None):
        """One mpv property as a float, or `default`.

        python-mpv raises for a property the current file has no answer
        for - `video-bitrate` before the first frame, `estimated-vf-fps`
        on an audio-only stream - and every one of those is a normal
        state for a panel that opens whenever the user presses the
        button, so each read is guarded rather than the whole refresh."""
        try:
            value = getattr(self.handle, name.replace("-", "_"))
        except Exception:
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _mpv_text(self, name, default=""):
        """One mpv property as a string, or `default` - same guard as
        `_mpv_number`, and the same reason."""
        try:
            value = getattr(self.handle, name.replace("-", "_"))
        except Exception:
            return default
        text = "" if value is None else str(value).strip()
        return text or default

    # How far from a whole number of refreshes still counts as locked.
    # mpv itself absorbs up to 1% by nudging playback speed, so a ratio
    # inside this is one it is already holding steady.
    CADENCE_TOLERANCE = 0.02

    def _cadence_text(self, live) -> str:
        """Whether every frame is being held for the same number of
        refreshes - the number that actually says the pacing is right.

        **Dropped=0 does not mean smooth, and this is the row that says
        so.** Measured 27 August 2026 on this machine, Attack on Titan
        S04E01 (23.976fps) with the panel at 1920x1080 @ 165Hz:

            dropped 0, decoder-dropped 0, delayed 0, mistimed 1
            vsync-ratio  6.88 -> 7.02

        Every counter reads perfect and the picture still judders on a
        pan, because 165 / 23.976 = 6.882 is not a whole number: most
        frames are held for 7 refreshes and roughly three a second for
        6, a 14% jump in how long a frame stays up. Nothing is being
        lost - it is being shown unevenly, which no drop counter can
        report.

        The same panel at 240Hz gives 10.01, and 120 or 144 give 5.005
        and 6.006 - all inside the 1% mpv can absorb by nudging speed,
        so those lock exactly. 165Hz is the awkward one."""
        ratio = live.get("vsync_ratio")
        if not ratio:
            # video-sync=audio has no display clock, so there is no
            # cadence to report rather than a cadence of zero.
            return "N/A"
        # **A starved stream is not a cadence fault, and saying so
        # matters.** The owner, 27 August 2026, over a House of the
        # Dragon screenshot: "the statistics seems good but the vid is
        # not playing". This row read UNEVEN (10.07/frame) and looked
        # like the pacing problem it had just been added to diagnose -
        # but the same panel said Speed "-", Buffer 0.0s and 8.88%
        # complete off 21 peers. With nothing arriving mpv holds the
        # frame it has, which lifts the average refreshes-per-frame
        # above the ratio the display and the file would otherwise give
        # (240 / 23.976 = 10.01). Blaming the refresh rate for an empty
        # cache sends the next investigation to the wrong place.
        buffer_s = live.get("buffer")
        if buffer_s is not None and float(buffer_s) <= 0.05:
            return f"stream starved ({ratio:.2f}/frame)"
        if abs(ratio - round(ratio)) <= self.CADENCE_TOLERANCE:
            return f"even ({round(ratio)}/frame)"
        return f"UNEVEN ({ratio:.2f}/frame)"

    def _fit_letterbox(self):
        """Fill the surface when the picture leaves only a thin band above
        and below it (LETTERBOX_FILL_MAX), keep the bands otherwise. Never
        raises."""
        try:
            params = self.handle["video-out-params"] or {}
            width, height = float(params.get("dw") or 0), float(params.get("dh") or 0)
            surface = self._mpv_surface()
            if not surface or width <= 0 or height <= 0:
                return
            picture_h = surface[0] * height / width
            zoom = surface[1] / picture_h if picture_h < surface[1] else 1.0
            want = 1.0 if 1.0 < zoom <= LETTERBOX_FILL_MAX else 0.0
            if want == self._panscan:
                return
            self.handle["panscan"] = want
            self._panscan = want
            crop = (1 - 1 / zoom) * 50
            logs.info(f"letterbox: picture {width:.0f}x{height:.0f} on "
                      f"{surface[0]}x{surface[1]} - "
                      + (f"filled, {crop:.1f}% off each side" if want
                         else "bands kept"))
        except Exception:
            pass

    def _mpv_surface(self):
        """(width, height) of the surface mpv draws into, in device
        pixels, or None. `osd-dimensions` is a node map - read by
        subscript, which the out-of-process proxy answers whole."""
        try:
            dims = self.handle["osd-dimensions"]
            surface = (int(dims["w"]), int(dims["h"]))
        except Exception:
            return None
        return surface if surface[0] > 0 and surface[1] > 0 else None

    def _mpv_choice(self, name, default="N/A"):
        """A property this binding hands back as an option *description*
        rather than a value.

        `gpu-context` reads as
        `[{'name': 'd3d11', 'enabled': True, 'params': {}}]` and
        `gpu-api` as `[]` - measured against the vendored libmpv, 27
        August 2026. The list is the set of choices with the live one
        flagged, so the answer is the enabled entry's name; an empty
        list means this build will not say, which is `N/A` and not a
        guess."""
        try:
            value = getattr(self.handle, name.replace("-", "_"))
        except Exception:
            return default
        if isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, dict) and item.get("enabled"):
                    return str(item.get("name") or default)
            return default
        text = "" if value is None else str(value).strip()
        return text or default

    def _playback_stats(self) -> dict:
        """What mpv can say about the picture on screen right now.

        Every field is optional: a stream that has not produced a frame
        yet, an audio-only file and a still-loading seek all answer
        nothing for most of these, and "-" is the honest reading rather
        than a zero that looks like a measurement."""
        width = self._mpv_number("width")
        height = self._mpv_number("height")
        # The release's own rate: what comes out of the filters is the screen's
        # while the pictures in between are being made (_fit_motion).
        fps = ((None if self._motion else self._mpv_number("estimated-vf-fps"))
               or self._mpv_number("container-fps"))
        # **Two frame rates, not one, and conflating them cost a bug
        # report.** The owner, 25 August 2026: "the vid player frames are
        # still <60 make them at least 144!!!!" - reading this panel's
        # single "FPS" row, which was the *video's* rate. Measured the
        # same day on his own machine, Attack on Titan S01E01 (AV1
        # 1920x1080, d3d11va):
        #
        #     estimated-vf-fps        23.98   the file's own frame rate
        #     estimated-display-fps  239.99   the panel, driven by mpv
        #     vsync-ratio             10.0    240 / 23.976, exactly
        #     dropped 0, late 0, a/v sync -0.00009
        #
        # 23.976 is what the release contains; no player can turn that
        # into 144 without inventing frames, and the display side was
        # already running at the panel's full rate with nothing dropped.
        # So the row says which number it is, and the display rate sits
        # beside it where the claim can be checked.
        #
        # **And the row is named the right way round now** - the owner,
        # 25 August 2026, reading it at 10.0: "why is it 10 FPR???????".
        # It said "Frames per refresh", which would mean ten frames
        # squeezed into one refresh; mpv's `vsync-ratio` is the
        # reciprocal of that - "for how many vsyncs a frame is displayed
        # on average" - and 10 is exactly 240 / 23.976, one video frame
        # held for ten refreshes of his 240Hz panel. That is the correct
        # and healthy number for 24fps content on a 240Hz display; only
        # the label was wrong.
        display = self._mpv_number("estimated-display-fps")
        vsync = self._mpv_number("vsync-ratio")
        resolution = (f"{int(width)}x{int(height)}"
                      if width and height else "-")
        # **The file's size, and what it is drawn on when that differs**
        # - 4 December 2026, his friend's "showing the video on 1916 x
        # 1080 not 1920" on a 24-inch 1920x1080 panel. This row is mpv's
        # `width`/`height`: the decoded size of the release itself, which
        # no window or display scale can move (measured the same night on
        # a 1920x1080 panel at 125%: mpv's own window 1920x1080 in full
        # screen, the same as the client area windowed). Some web
        # releases are cut to 1916 wide, and the row read as if the app
        # were drawing short. `osd-dimensions` is mpv's surface in device
        # pixels, so naming it beside the file says which number is
        # which.
        surface = self._mpv_surface()
        if resolution != "-" and surface and surface != (int(width), int(height)):
            resolution += f" · shown on {surface[0]}x{surface[1]}"
        return {
            "resolution": resolution,
            "fps": f"{fps:.2f}" if fps else "-",
            "display": f"{display:.0f} Hz" if display else "-",
            # Rounded, because mpv hands this over as a raw double and
            # the panel printed "10.132530120481928" across the owner's
            # screenshot. The digits after the second are display-clock
            # estimation noise, not information: 240/23.976 is 10.01,
            # and what says whether the pacing is healthy is the dropped
            # and late counts underneath, not this ratio's tail.
            "vsync": (f"{vsync:.2f}" if vsync else
                      self._mpv_text("vsync-ratio", "-")),
            # video-format ("h264"), not video-codec - the latter is
            # mpv's prose description and reads "H.264 / AVC / MPEG-4
            # AVC / MPEG-4 part 10" in a panel column a few dozen pixels
            # wide (measured on the real player, Attack on Titan S01E05).
            "video": self._mpv_text("video-format",
                                    self._mpv_text("video-codec", "-")),
            "audio": self._mpv_text("audio-codec-name", "-"),
            # hwdec-current is "no" when mpv fell back to software, and
            # that is worth reading rather than hiding: a 4K release
            # decoding on the CPU is the one case where the picture
            # stutters for a reason the swarm numbers cannot explain.
            "hwdec": self._mpv_text("hwdec-current", "-"),
            "bitrate": self._mpv_number("video-bitrate"),
            "dropped": self._mpv_number("frame-drop-count"),
            "delayed": self._mpv_number("vo-delayed-frame-count"),
            "buffer": self._mpv_number("demuxer-cache-duration"),
            # **The rest of what mpv will say, added 27 August 2026 on
            # the owner's ask.** Dropped=0 does not prove the pacing is
            # right - the number that does is `vsync-ratio`, and it had
            # nowhere to be read from except a row labelled with its
            # own name. Every one of these is guarded: a property this
            # build does not carry reads "N/A" rather than a zero, which
            # would look like a measurement.
            "decoder_dropped": self._mpv_number("decoder-frame-drop-count"),
            "mistimed": self._mpv_number("mistimed-frame-count"),
            "jitter": self._mpv_number("vsync-jitter"),
            "avsync": self._mpv_number("avsync"),
            "video_speed": self._mpv_number("video-speed-correction"),
            "audio_speed": self._mpv_number("audio-speed-correction"),
            "sync_mode": self._mpv_text("video-sync", "N/A"),
            "interpolation": self._mpv_text("interpolation", "N/A"),
            "container_fps": self._mpv_number("container-fps"),
            "vo": self._mpv_text("current-vo", "N/A"),
            "gpu_api": self._mpv_choice("gpu-api"),
            "gpu_context": self._mpv_choice("gpu-context"),
            "vsync_ratio": vsync,
            "display_fps": display,
        }

    def _open_stats_panel(self, rebuild=False):
        """What is arriving, and what is being drawn from it.

        **Two groups now, and the second is the owner's ask, 24 August
        2026: "make the statistics also show information while vid is
        playing".** The panel used to hold the swarm and nothing else -
        peers, speed, completed - so an episode playing from a direct
        URL or a debrid link opened it to a single sentence saying there
        were no peers to report, and a torrent playing badly showed a
        healthy swarm with no way to see that the picture was the
        problem. Everything mpv knows about the frame on screen lives in
        mpv own properties; this reads them beside the swarm numbers.

        Read from `torrent_engine.stats` (libtorrent status for the
        handle this episode streams from) and from the mpv handle, and
        repolled on a timer while the panel is up. The timer is owned by
        the panel and dies with it, so nothing polls a swarm - or a
        player - nobody is looking at."""
        panel = self._new_panel("Statistics", "stats", rebuild)
        if panel is None:
            return          # the same button closed it
        # **Wider than the rest, because its rows are two facts side by
        # side.** At PANEL_WIDTH's 460 the right-hand one was cut off -
        # the owner's screenshot, 2 September 2026, with "Container FPS
        # 24.0" running off the edge. Every other panel here is a list of
        # single items and fits; this one is a table.
        panel.panel_width = 620
        info_hash = self._playing_info_hash()

        setters = {}
        # **While the loading screen is up, this panel used to say
        # nothing at all** - the owner, 25 August 2026: "the statistics
        # are not showing anything while logo loading". Everything below
        # is read from mpv and from a torrent handle, and during startup
        # there is neither: no file open, and often no release chosen
        # yet. So the first thing the panel carries is the same phase
        # the loading gauge is showing, which is the only honest answer
        # to "what is it doing" at that moment - and the one worth
        # having, because it names *which* step is slow.
        # **A grid: one column of names, one of values, two facts a
        # row.** The owner, 7 September 2026, with a picture of "Doing"
        # at one edge and "Playing" adrift in the middle: "there are
        # some weird spaces between the labels ... make it super
        # comfortable to look at it!" add_stat's label-beside-value
        # blocks each sized themselves, so nothing lined up from one row
        # to the next; a QGridLayout with a fixed name column puts every
        # value under the one above it.
        #
        # Two things older revisions learned stay true here. The swarm
        # rows are always built and the hash re-read on every tick (his
        # ask of 28 August 2026: the numbers while sourcing), and two
        # stats must never share a key - "swarm_speed", not "speed", is
        # why the Speed row once sat on "-" for good.
        def group(title):
            panel.add_group(title)
            holder = QWidget()
            holder.setStyleSheet("background: transparent; border: none;")
            grid = QGridLayout(holder)
            grid.setContentsMargins(0, 2, 0, 8)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(9)
            for column in (0, 2):
                grid.setColumnMinimumWidth(column, STATS_NAME_WIDTH)
            grid.setColumnStretch(1, 1)
            grid.setColumnStretch(3, 1)
            panel.body_layout.addWidget(holder)
            return grid

        def stat(grid, row, column, key, label):
            if key in setters:
                logs.warning(f"statistics: duplicate stat key {key!r}")
            name = QLabel(label)
            name.setStyleSheet(
                f"color: {theme.TEXT_MUTED}; font-size: 10.5pt;"
                f" background: transparent; border: none;")
            value = QLabel("-")
            value.setStyleSheet(
                f"color: {theme.TEXT}; font-size: 11.5pt; font-weight: 700;"
                f" background: transparent; border: none;")
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            grid.addWidget(name, row, column * 2, align)
            grid.addWidget(value, row, column * 2 + 1, align)
            setters[key] = value.setText

        startup = group("Startup")
        stat(startup, 0, 0, "startup", "Doing")
        source = group("Source")
        stat(source, 0, 0, "peers", "Peers")
        stat(source, 0, 1, "swarm_speed", "Speed")
        stat(source, 1, 0, "done", "Completed")
        stat(source, 1, 1, "source_note", "Source")
        playback = group("Playback")
        # Six facts - the owner's own list, 7 September 2026 ("remove all
        # and just keep these"). The decode, bitrate, drop, cadence and
        # sync rows are gone from the panel, not from _playback_stats,
        # which the harnesses and the log still read.
        stat(playback, 0, 0, "resolution", "Resolution")
        stat(playback, 0, 1, "fps", "Video FPS")
        stat(playback, 1, 0, "display", "Display")
        stat(playback, 1, 1, "video", "Video")
        stat(playback, 2, 0, "audio", "Audio")
        stat(playback, 2, 1, "buffer", "Loaded Time")

        def refresh():
            if self._awaiting_first_frame:
                try:
                    _fraction, text = self._startup_snapshot()
                except Exception:
                    text = ""
                # One line: the snapshot's second line is the reassuring
                # half ("The first few seconds take longest.") and this
                # is a stats row, not a loading screen.
                setters["startup"](text.splitlines()[0] if text else "Starting...")
            else:
                setters["startup"]("Playing")
            # Asked every tick, not captured when the panel opened - see
            # the note where these rows are built.
            # **What mpv is reading, not what the source row says.** A
            # debrid link keeps its torrent's hash for identity
            # (integrations.md), so asking the engine for the row's hash
            # read "Connecting..." for a whole debrid play - the owner's
            # screenshot, 14 November 2026: Silicon Valley S02E02 playing
            # at 1920x1080 from `race: 3c88f31d won (debrid)`. The row's
            # hash is asked only while nothing has been loaded yet, which
            # is the swarm-while-sourcing view of 28 August.
            kind = self._playing_source
            if kind == "torrent":
                live_hash = self._engine_hash
            elif not kind:
                live_hash = self._playing_info_hash()
            else:
                live_hash = ""
            found = {}
            if live_hash:
                try:
                    from helpers import torrent_engine
                    found = torrent_engine.stats(live_hash) or {}
                except Exception:
                    found = {}
            if found:
                setters["source_note"]("Torrent")
                setters["peers"](str(int(found.get("peers") or 0)))
                setters["swarm_speed"](
                    self._rate_text(found.get("download_rate")))
                # The playing file's own bytes on disk - never
                # `found["progress"]`, which is the share of the pieces
                # wanted right now and rose and fell as the streaming
                # window slid (see torrent_engine.on_disk).
                disk = {}
                try:
                    from helpers import torrent_engine
                    disk = torrent_engine.on_disk(live_hash)
                except Exception:
                    disk = {}
                setters["done"](
                    f"{float(disk['fraction']) * 100:.2f} %" if disk else "-")
            elif kind in ("debrid", "direct", "disk"):
                # No swarm behind it, so no peers; the speed is mpv's own
                # read rate (`cache-speed`), which for an HTTPS link is
                # the download, and a finished file on disk is whole.
                setters["source_note"]({"debrid": "Debrid",
                                        "direct": "Direct link",
                                        "disk": "On disk"}[kind])
                setters["peers"]("-")
                speed = (None if kind == "disk"
                         else self._mpv_number("cache-speed"))
                setters["swarm_speed"](
                    "-" if speed is None else self._rate_text(speed))
                setters["done"](self._link_loaded_text(kind))
            else:
                # Three states share these dashes, and the note is what
                # tells them apart: no release picked yet, a release
                # picked whose handle the engine has not opened (or has
                # reaped), and a title that is not a torrent at all.
                if not live_hash:
                    setters["source_note"](
                        "Looking..." if self._awaiting_first_frame
                        else "Not a torrent")
                else:
                    setters["source_note"]("Connecting...")
                setters["peers"]("-")
                setters["swarm_speed"]("-")
                setters["done"]("-")
            live = self._playback_stats()
            setters["resolution"](live["resolution"])
            setters["fps"](live["fps"])
            setters["display"](live["display"])
            setters["video"](live["video"])
            setters["audio"](live["audio"])
            buffer_s = live["buffer"]
            # The same reach the light band draws: what is on disk ahead
            # of the playhead, when that is more than mpv holds in memory.
            ahead_s = (float(self._disk_reach_s or 0.0)
                       - float(self._position or 0.0))
            if ahead_s > 0 and (buffer_s is None or ahead_s > buffer_s):
                buffer_s = ahead_s
            setters["buffer"]("-" if buffer_s is None else f"{buffer_s:.1f} s")

        refresh()
        timer = QTimer(panel)
        timer.timeout.connect(refresh)
        timer.start(self.STATS_POLL_MS)
        panel.stats_timer = timer
        panel.finish()
        self._show_panel(panel)

    def _open_settings_panel(self):
        """The gear: the controls that do not earn a button of their own
        on the bar, gathered in one place. Each row opens the full panel
        it names.

        Download is deliberately *not* here any more. It has its own
        button on the bar now, and one action reachable twice from two
        controls a hand's width apart is the same crowding that took the
        globe and the resolution screen off the row."""
        panel = self._new_panel("Settings", "settings")
        if panel is None:
            return          # the same button closed it
        panel.add_group("PLAYBACK")
        current = {}
        if 0 <= self._stream_index < len(self._streams):
            current = self._streams[self._stream_index]
        quality = (current.get("quality") or "").strip()
        panel.add_row("Resolution & source",
                      f"Currently {quality.upper()}" if quality
                      else "Choose a source", self._open_streams_root,
                      chevron=True)
        # Embedded translation is not here any more - it has its own
        # button on the bar, beside subtitles, at the owner's ask. The
        # audio pill in the top bar still opens the same panel.
        panel.finish()
        self._show_panel(panel)

    def _open_launch_panel(self, rebuild=False):
        """Apps and Websites, launched without leaving the episode.

        The rows Home lists, in Home's order - most recently opened
        first, never-opened ones in his own order behind them
        (server._recent_first, restated here because importing the web
        server into the player is not worth one sort) - and a press is
        Home's own launch, link_grid.open_link_entry: the same stamp,
        the same "Not Found" toast. Playback is left alone; whatever
        opens comes up in front, and the episode is where it was."""
        panel = self._new_panel("Apps, Websites & Games", "launch",
                                rebuild=rebuild)
        if panel is None:
            return          # the same button closed it
        from helpers import images
        from windows import link_grid
        # **Two tabs, one list each** - the owner, 29 October 2026:
        # "make the Apps and Websites has different tabs not in the same
        # scrollable small window". The tab he was on is kept for the
        # next opening.
        tab = getattr(self, "_launch_tab", "apps")
        # Games beside them - his ask the same evening, "add games tab
        # with the apps and websites in reader and video player".
        panel.add_tabs([("apps", "Apps"), ("websites", "Websites"),
                        ("games", "Games")], tab, self._pick_launch_tab)
        name = f"{tab}.json"
        stamp = "last_played" if tab == "games" else "last_used"
        try:
            entries = [e for e in storage.load(name, [])
                       if isinstance(e, dict)]
        except Exception:
            logs.exception(f"The launcher could not read {name}")
            entries = []
        entries = (sorted((e for e in entries if e.get(stamp)),
                          key=lambda e: str(e[stamp]), reverse=True)
                   + [e for e in entries if not e.get(stamp)])
        # The reader menu's own width and its 2px between rows.
        panel.panel_width = LAUNCH_PANEL_WIDTH
        tiles = QWidget()
        tiles.setStyleSheet("background: transparent; border: none;")
        column = QVBoxLayout(tiles)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        panel.body_layout.addWidget(tiles)
        if not entries:
            panel.add_message("None added yet")
        for entry in entries:
            label = str(entry.get("name") or entry.get("title") or "")
            targets = [t for t in (entry.get("targets") or [])
                       if isinstance(t, dict) and t.get("target")]
            # A game has no link targets; whether it starts is
            # game_launch's to say, at the press (_launch_game).
            missing = ([] if tab == "games"
                       else link_grid.missing_app_targets(entry))
            # link_grid's wording: "Not found" only when nothing on
            # the entry can launch.
            note = ""
            if missing:
                note = ("Not found" if len(missing) >= len(targets)
                        else f"{len(missing)} of {len(targets)} not found")
            # Square art first: a game's poster squeezed into a 28px
            # square reads as nothing, its exe icon reads as the game.
            keys = (("icon", "cover", "art") if tab == "games"
                    else ("art", "image"))
            art = next((found for found in
                        (images.resolve_art_path(entry.get(k)) for k in keys)
                        if found), None)
            icon = images.thumbnail_or_avatar(
                art, label, (LAUNCH_ICON_PX, LAUNCH_ICON_PX))
            # The hovered picture, cut at its own size (_tile_icon_px):
            # its device side over the ratio is the logical size that
            # images.tile_size rounds back to exactly that many pixels.
            hover_side = _tile_icon_px(images.device_ratio())[1] / images.device_ratio()
            hover_icon = images.thumbnail_or_avatar(
                art, label, (hover_side, hover_side))
            tile = _LaunchTile(label, icon, note, hover_icon=hover_icon)
            if missing:
                tile.setToolTip("No longer on disk:\n" + "\n".join(missing))
            if tab == "games":
                tile.clicked.connect(lambda e=entry: self._launch_game(e))
            else:
                tile.clicked.connect(lambda e=entry: self._launch_link(e))
            column.addWidget(tile)
        panel.finish()
        self._show_panel(panel)

    def _pick_launch_tab(self, tab):
        self._launch_tab = tab
        # rebuild=True: a tab is the panel refilling itself, not its
        # button pressed again (_new_panel).
        self._open_launch_panel(rebuild=True)

    def _launch_game(self, entry):
        """A game from the launcher: Home's own launch (game_launch.run,
        which stamps last_played), its OSError said as a toast."""
        self._close_panel()
        try:
            from helpers import game_launch
            game_launch.run(entry)
            logs.info(f"player: launched {entry.get('name')!r} from the launcher")
        except OSError as error:
            reason = getattr(error, "strerror", None) or "It Wouldn't Start"
            show_toast(self, f"Couldn't Open '{entry.get('name') or 'the game'}'"
                             f" - {reason}", 5000)
        except Exception:
            logs.exception("A game launch from the player's launcher failed")

    def _launch_link(self, entry):
        self._close_panel()
        try:
            from windows import link_grid
            link_grid.open_link_entry(self, entry)
            logs.info(f"player: launched {entry.get('name')!r} from the launcher")
        except Exception:
            logs.exception("A launch from the player's launcher failed")

    def _open_streams_root(self):
        """Open the resolution panel at its top level (the pill / gear).

        No `rebuild`: this is the *button* path, so pressing the pill
        while the resolution panel is already up toggles it shut, which
        is what every other bar button does."""
        self._streams_view = None
        self._open_streams_panel()

    def _open_streams_panel(self, rebuild=False):
        """Resolution & Source, as a drill-down.

        A real lookup comes back with thirty-odd streams and listing them
        flat makes picking 1080p a hunt through near-identical rows. What
        someone wants first is a resolution, so the top level is just the
        resolutions present - each a row with a chevron - and choosing one
        opens the individual sources at it (`streams.matching_quality`).
        `self._streams_view` holds which level is on screen: None for the
        resolution list, a quality string for the sources under it."""
        panel = self._new_panel("Resolution & Source", "streams", rebuild)
        if panel is None:
            return          # the same button closed it
        if not self._streams:
            panel.add_message("No sources were found.")
            panel.finish()
            self._show_panel(panel)
            return

        available = streams_module.qualities(self._streams) if streams_module else []
        # Streams whose resolution could not be parsed still have to be
        # reachable; they live under an "Other" bucket at the top level.
        has_unlabelled = any(not (s.get("quality") or "") for s in self._streams)

        if self._streams_view is None:
            self._fill_streams_root(panel, available, has_unlabelled)
        else:
            self._fill_streams_sources(panel, self._streams_view)
        panel.finish()
        self._show_panel(panel)

    def _fill_streams_root(self, panel, available, has_unlabelled):
        current = {}
        if 0 <= self._stream_index < len(self._streams):
            current = self._streams[self._stream_index]
        current_quality = _canonical_quality(current.get("quality"))

        panel.add_message("Choose a resolution")
        for quality in available:
            matches = streams_module.matching_quality(self._streams, quality)
            if not matches:
                continue
            # The most any release at this resolution has, not the first
            # row's - _rank caps seeders at 200 outside the preferred
            # resolution, so "up to N" read off matches[0] was regularly
            # not the largest number in the group it claimed to describe.
            seeders = max((int(m.get("seeders") or 0) for m in matches),
                          default=0)
            label = "4K (2160p)" if quality == "2160p" else quality
            panel.add_row(
                label,
                f"{len(matches)} source{'s' if len(matches) != 1 else ''}"
                + (f" · up to {seeders} seeders" if seeders else ""),
                lambda checked=False, q=quality: self._drill_streams(q),
                selected=quality == current_quality,
                chevron=True)
        if has_unlabelled:
            others = [s for s in self._streams if not (s.get("quality") or "")]
            panel.add_row(
                "Other",
                f"{len(others)} source{'s' if len(others) != 1 else ''}"
                " of unlabelled resolution",
                lambda: self._drill_streams(""),
                selected=not current_quality and self._stream_index >= 0
                and not (current.get("quality") or ""),
                chevron=True)

    def _fill_streams_sources(self, panel, quality):
        # A back row first, so the drill-down has a way out that is not
        # closing the whole panel.
        label = ("4K (2160p)" if quality == "2160p"
                 else (quality or "Other").upper() if quality else "Other")
        panel.add_row(f"{GLYPH_CHEVRON_LEFT}  All resolutions", "",
                      lambda: self._drill_streams(None))
        panel.add_message(f"Sources · {label}")
        if quality:
            sources = (streams_module.matching_quality(self._streams, quality)
                       if streams_module else [])
        else:
            sources = [s for s in self._streams if not (s.get("quality") or "")]
        # Most seeders first. The list is in _rank order, which caps
        # seeders at 200 outside the preferred resolution and now also
        # carries late-arriving sources appended on the end - so without
        # this the counts printed down the panel run in no order. Same
        # rule as the details page's source list (streams.list_sort_key)
        # so the two cannot disagree about what "best" means.
        if streams_module is not None:
            sources = sorted(sources, key=streams_module.list_sort_key)
        # **One row per release.** Two addons carrying the same torrent
        # answer with two equal dicts, and the panel listed both - the
        # owner's screenshot, 26 August 2026, showing the same 487-seeder
        # 561MB ToonsHub release twice, both highlighted. Keyed on the
        # info hash where there is one, because that *is* the identity of
        # a torrent; on title and size otherwise.
        seen, unique = set(), []
        for stream in sources:
            digest = (stream.get("info_hash") or "").strip().lower()
            key = digest or ((stream.get("title") or "").strip().lower(),
                             stream.get("size_bytes"))
            if key in seen:
                continue
            seen.add(key)
            unique.append(stream)
        sources = unique
        # **Identity, not equality.** self._streams.index(stream) returns
        # the position of the first *equal* dict, so before the dedupe
        # above both copies resolved to the same index: both drew as
        # selected, and choosing the second switched to the first. The
        # dedupe hides that, this fixes it - a list that ever holds two
        # equal-but-distinct entries would bring it straight back.
        positions = {id(entry): i for i, entry in enumerate(self._streams)}
        for stream in sources:
            index = positions.get(id(stream), -1)
            seeders = int(stream.get("seeders") or 0)
            meta = stream.get("reason") or ""
            if not meta:
                release = (stream.get("title") or "").strip()
                size = (streams_module.format_size(stream.get("size_bytes"))
                        if streams_module else "")
                parts = [f"{seeders} seeders" if seeders else "",
                         size,       # the file's size, the owner's ask
                         release[:64] if release else (stream.get("kind") or "")]
                meta = " · ".join(p for p in parts if p)
            title = " · ".join(str(p) for p in
                               (stream.get("quality"), stream.get("source")) if p)
            panel.add_row(title or stream.get("title") or "Source", meta,
                          lambda checked=False, i=index: self._switch_stream(i),
                          selected=index == self._stream_index)

    def _drill_streams(self, view):
        """Move between the resolution list (None) and one resolution's
        sources (a quality), rebuilding the panel in place.

        **rebuild=True is the whole point of this call.** Without it the
        reopen lands on `_new_panel`'s same-kind toggle and the panel
        that was drilling *closes* instead - the 1.10.12 regression the
        owner reported as "clicking 4K shuts the panel". Every internal
        reopen carries it; only a bar button leaves it False."""
        self._streams_view = view
        self._open_streams_panel(rebuild=True)

    # ---- downloading -------------------------------------------------
    def _download_folder(self):
        """Where this player's downloads go - the last folder used
        anywhere in the app until the user changes it here."""
        if self._dl_folder is None:
            from windows import downloads_page
            self._dl_folder = downloads_page.saved_folder()
        return self._dl_folder

    def _dl_available_qualities(self):
        if streams_module is None:
            return []
        return streams_module.qualities(self._streams)

    def _dl_default_quality(self):
        """The preferred resolution when the swarm actually has it.

        Falling back to "best available" rather than to the preference
        itself: a preference for 1080p on a release that only exists in
        720p would otherwise queue a job whose quality filter matches
        nothing, and the honest offer is the resolutions that are there.
        Computed once per player, so a pick made here is not silently
        reset when the stream list is refreshed mid-panel."""
        if self._dl_quality_set:
            return self._dl_quality
        self._dl_quality_set = True
        preferred = app_settings.get_preferred_resolution()
        available = self._dl_available_qualities()
        self._dl_quality = preferred if preferred in available else None
        return self._dl_quality

    def _open_download_panel(self, rebuild=False):
        """Scope, resolution and subtitle in one panel, then Download.

        An OverlayPanel rather than a QDialog, like every other choice in
        the player: these controls are native child windows over the
        video (see the module docstring), and a modal dialog in the
        middle of a film is a heavier interruption than the panel the
        same buttons beside it already open."""
        # The subtitle rows below no longer come from a search - they are
        # a language and a source, the same list the episode list's
        # dialog offers (see _dl_subtitle_choices). The search is still
        # started here because a person who has opened Download is one
        # press from opening Subtitles, and starting it now is what makes
        # that panel answer immediately (_ensure_subtitle_search).
        self._ensure_subtitle_search()
        panel = self._new_panel("Download", "download", rebuild)
        if panel is None:
            return          # the same button closed it
        self._dl_default_quality()

        if self.episode:
            count = self._episode_count()
            panel.add_group("WHAT TO SAVE")
            panel.add_row(
                "This episode",
                f"Season {int(self.season or 1)}, episode {int(self.episode)}",
                lambda: self._dl_set("scope", "episode"),
                selected=self._dl_scope == "episode")
            # **A range, the owner's ask of 11 September 2026** - "in the
            # download window inside the vid player make sure to add a
            # range of ep option". The details page's dialog has had one
            # since 28 August; this panel only had "this episode" and
            # "the whole season", so queueing E03-E07 from inside the
            # player meant queueing all twenty-four and cancelling
            # seventeen. Two steppers rather than the dialog's two
            # drop-downs, because this is an OverlayPanel over a running
            # film and a stepper is what every other number in it uses.
            low, high = self._dl_range()
            panel.add_row(
                "A range of episodes",
                f"Episodes {low} to {high} of season {int(self.season or 1)}",
                lambda: self._dl_set("scope", "range"),
                selected=self._dl_scope == "range")
            panel.add_row(
                "The whole season",
                f"Season {int(self.season or 1)} - "
                f"{count} episode{'s' if count != 1 else ''}",
                lambda: self._dl_set("scope", "season"),
                selected=self._dl_scope == "season")
            if self._dl_scope == "range":
                # Only while the range is the chosen scope: two steppers
                # under "this episode" would be two numbers with nothing
                # to do with what is about to be queued.
                # `into=` explicitly: add_stepper with no column puts its
                # block in the *footer*, beside Folder and Download,
                # which is nowhere near the rows it belongs to.
                panel.add_stepper(
                    "From episode", str(low),
                    lambda: self._dl_nudge_range("from", -1),
                    lambda: self._dl_nudge_range("from", 1),
                    step_text="1", into=panel.body_layout,
                    on_typed=lambda value: self._dl_type_range("from", value),
                    signed=False)
                panel.add_stepper(
                    "To episode", str(high),
                    lambda: self._dl_nudge_range("to", -1),
                    lambda: self._dl_nudge_range("to", 1),
                    step_text="1", into=panel.body_layout,
                    on_typed=lambda value: self._dl_type_range("to", value),
                    signed=False)
                picked = len(self._dl_numbers())
                panel.add_message(
                    f"{picked} episode{'s' if picked != 1 else ''} will be "
                    f"queued, oldest first.")
        else:
            self._dl_scope = "episode"

        panel.add_group("RESOLUTION")
        available = self._dl_available_qualities()
        panel.add_row("Best available",
                      "Whatever the fastest source is offering",
                      lambda: self._dl_set("quality", None),
                      selected=self._dl_quality is None)
        for quality in available:
            label = "4K (2160p)" if quality == "2160p" else quality
            matches = (streams_module.matching_quality(self._streams, quality)
                       if streams_module else [])
            panel.add_row(
                label,
                f"{len(matches)} source{'s' if len(matches) != 1 else ''}",
                lambda checked=False, q=quality: self._dl_set("quality", q),
                selected=self._dl_quality == quality)
        if not available:
            panel.add_message("Sources are still being looked up - "
                              "best available is what will be saved.")

        # **The audio group is drawn for anime and for nothing else** -
        # 28 August 2026, the same ask that took it out of the details
        # page's download dialog, and the same reasoning: for a series or
        # a film there is no second audio worth choosing between, and the
        # two rows here named languages ("Japanese", "English") that a
        # Spanish drama has nothing to do with. Non-anime keeps the
        # "orig" preference _dl_audio is initialised to; it simply is not
        # asked about.
        from helpers import stremio as _stremio
        if _stremio.is_anime_entry(self.entry or {}):
            panel.add_group("AUDIO")
            panel.add_row("Japanese (original)",
                          "The ordinary fansub releases",
                          lambda: self._dl_set("audio", "orig"),
                          selected=self._dl_audio != "en")
            panel.add_row("English dub",
                          "Prefers dual-audio releases when one exists",
                          lambda: self._dl_set("audio", "en"),
                          selected=self._dl_audio == "en")

        # **The same list the episode list's dialog offers**, his ask of
        # 11 September 2026: "make the subtitles list in the download
        # window inside the player same as the one in the ep list page
        # download window". It used to be this episode's *found rows* -
        # which is a different kind of thing entirely: it is empty until
        # a search has answered, it names releases rather than sources,
        # and for a range or a season it is the wrong file beside every
        # episode but one. A language and a preferred source is what
        # travels with each job instead (downloads._wanted_subtitle),
        # and each job searches for its own episode.
        panel.add_group("SUBTITLE TO SAVE ALONGSIDE")
        want = self._dl_subtitle_want()
        for label, note, value in self._dl_subtitle_choices():
            panel.add_row(label, note,
                          lambda checked=False, v=value:
                              self._dl_set("subtitle", v),
                          # By value, not identity - a rebuild makes a
                          # fresh dict for every row.
                          selected=want == value)
        panel.finish()

        folder_btn = _text_button(os.path.basename(self._download_folder())
                                  or self._download_folder(),
                                  f"Saving to {self._download_folder()}")
        folder_btn.clicked.connect(self._dl_pick_folder)
        panel.footer_layout.addWidget(self._dl_footer_row("Folder", folder_btn))


        start = _text_button("Download", "Add this to the download queue")
        start.setStyleSheet(
            start.styleSheet()
            + f"QPushButton {{ background: {theme.ACCENT_BUTTON_GRADIENT};"
              f" color: {theme.ON_ACCENT_DEEP};"
              f" border: 1px solid {theme.ACCENT_DEEP_LIP}; font-weight: 700; }}"
              f"QPushButton:hover {{ background: {theme.ACCENT_BUTTON_GRADIENT_HOVER}; }}")
        start.clicked.connect(self._dl_start)
        panel.footer_layout.addWidget(start)
        self._show_panel(panel)

    @staticmethod
    def _dl_footer_row(name, button):
        row = QWidget()
        row.setStyleSheet("background: transparent; border: none;")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        title = QLabel(name)
        title.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: 11pt;"
            f" background: transparent; border: none;")
        layout.addWidget(title)
        layout.addStretch(1)
        # Elided by fixing the width rather than the text: the button
        # carries the full path in its tooltip, and a folder name is what
        # is worth reading at a glance.
        button.setFixedWidth(170)
        layout.addWidget(button)
        return row

    @staticmethod
    def _dl_subtitle_choices():
        """The rows of the SUBTITLE TO SAVE ALONGSIDE group, in the same
        order and with the same meanings as the episode list's dialog -
        `(label, note, want)`, where a want is what each queued job
        searches for (helpers/downloads._wanted_subtitle)."""
        rows = [("None", "Video only", None),
                ("Arabic", "The best source that answers", {"lang": "ar", "source": ""})]
        try:
            if subtitles_module is not None:
                for name in subtitles_module.sources():
                    rows.append((f"Arabic - {name}", f"Prefer {name}",
                                 {"lang": "ar", "source": name}))
        except Exception:
            pass
        rows.append(("English", "The best source that answers",
                     {"lang": "en", "source": ""}))
        return rows

    def _dl_subtitle_want(self):
        """What the Download panel is set to fetch, or None.

        A *want* - a language and a preferred source - rather than one
        found row: a row belongs to one episode, and a language and a
        source belong to the title, which is the only shape that can be
        right for a range. See helpers/downloads._wanted_subtitle.

        Reads whatever `_dl_subtitle` holds, including a row left over
        from an older build's panel, so a saved pick is never a crash."""
        row = self._dl_subtitle
        if not row:
            return None
        return {"lang": str(row.get("lang") or "ar"),
                "source": str(row.get("source") or "")}

    def _dl_range(self):
        """The chosen range, clamped to the season, as (from, to).

        Defaults to the episode on screen for both ends, so opening the
        range and pressing Download with nothing else touched queues
        exactly what "this episode" would have."""
        here = int(self.episode or 1)
        count = max(1, self._episode_count())
        low = int(getattr(self, "_dl_from", 0) or here)
        high = int(getattr(self, "_dl_to", 0) or here)
        low = max(1, min(low, count))
        high = max(1, min(high, count))
        return min(low, high), max(low, high)

    def _dl_numbers(self):
        """The episode numbers the current scope names."""
        if not self.episode:
            return []
        if self._dl_scope == "season":
            return list(range(1, self._episode_count() + 1))
        if self._dl_scope == "range":
            low, high = self._dl_range()
            return list(range(low, high + 1))
        return [int(self.episode)]

    def _dl_nudge_range(self, end, step):
        low, high = self._dl_range()
        value = (low if end == "from" else high) + int(step)
        self._dl_type_range(end, str(value))

    def _dl_type_range(self, end, typed):
        # A number, however it arrives: add_stepper's `on_typed` hands
        # back a float (it strips the unit and calls float()), the nudge
        # buttons hand back a string. `int("6.0")` raises, which is how
        # a typed episode number would have been silently dropped.
        text = str(typed).strip()
        if not text:
            return          # left mid-edit; keep the range it had
        try:
            value = int(float(text))
        except ValueError:
            return
        count = max(1, self._episode_count())
        value = max(1, min(value, count))
        low, high = self._dl_range()
        if end == "from":
            self._dl_from = value
            # The far end follows rather than crossing over - a "from"
            # dragged past "to" would otherwise read as an empty range.
            self._dl_to = max(value, high)
        else:
            self._dl_to = value
            self._dl_from = min(value, low)
        self._open_download_panel(rebuild=True)

    def _dl_set(self, field, value):
        setattr(self, f"_dl_{field}", value)
        if field == "quality":
            self._dl_quality_set = True
        # rebuild=True, same reason as _drill_streams: an internal reopen
        # of the panel's own kind would otherwise hit the toggle and shut
        # it, so every scope/quality/audio/subtitle pick closed the
        # Download panel instead of moving its highlight.
        self._open_download_panel(rebuild=True)

    def _dl_pick_folder(self):
        from windows import downloads_page
        picked = downloads_page.choose_folder(self, self._download_folder())
        if not picked:
            return
        self._dl_folder = picked
        self._open_download_panel(rebuild=True)

    def _dl_start(self):
        folder = self._download_folder()
        # **A want everywhere, never a found row.** The panel offers a
        # language and a preferred source now (the episode list's own
        # list, his ask of 11 September 2026), and every job searches
        # for its own episode - which is also the only shape that can be
        # right for a range: one row saved beside eight episodes is
        # seven wrong files.
        try:
            numbers = self._dl_numbers()
            if self._dl_scope in ("season", "range") and len(numbers) > 1:
                whole = self._dl_scope == "season"
                if not confirm(
                        self, "Download Season" if whole else "Download Episodes",
                        (f"Queue all {len(numbers)} episodes of season "
                         f"{int(self.season or 1)} for download?") if whole else
                        (f"Queue episodes {numbers[0]} to {numbers[-1]} of "
                         f"season {int(self.season or 1)} for download?")):
                    return
                downloads.queue_season(
                    self.entry, season=self.season, episodes=numbers,
                    quality=self._dl_quality,
                    subtitle_want=self._dl_subtitle_want(),
                    audio=self._dl_audio, folder=folder)
                message = f"Queued {len(numbers)} Episodes"
            elif self._dl_scope == "range" and numbers:
                downloads.queue_episode(
                    self.entry, season=self.season, episode=numbers[0],
                    quality=self._dl_quality,
                    subtitle_want=self._dl_subtitle_want(),
                    audio=self._dl_audio, folder=folder)
                message = "Queued for Download"
            else:
                downloads.queue_episode(
                    self.entry, season=self.season, episode=self.episode,
                    quality=self._dl_quality,
                    subtitle_want=self._dl_subtitle_want(),
                    audio=self._dl_audio, folder=folder)
                message = "Queued for Download"
        except Exception:
            # Queueing writes a file and starts a thread; neither is
            # allowed to take the player down mid-playback.
            logs.exception("Could not queue a download")
            show_toast(self._toast_anchor(), "Could Not Queue That Download")
            return
        self._close_panel()
        show_toast(self._toast_anchor(), message)

    def _switch_stream(self, index):
        """Swap source without losing the seat - a stalling source is
        exactly when this gets used, and restarting from zero would make
        it useless.

        **The resolution asked for is remembered, and that is the fix
        for "I change 1080p to 4K and it keeps playing the same
        thing".** When the picked release failed, `_try_next_source`
        walked the list from index 0 - which is the top-ranked source,
        normally the preferred 1080p - so a failed 4K pick landed
        silently back on the release that was already playing. Nothing
        said so, because from the code's point of view a source had been
        found. See _try_next_source, which now stays inside this
        resolution.

        The torrent being left behind is released too. It is not paused
        by switching away from it: it keeps its priority-7 pieces and
        goes on pulling at full rate, so the release being switched *to*
        was competing with the one being abandoned for the same
        connection - which is most of why a switch felt like it never
        happened.

        **And it says so out loud, because otherwise it says nothing at
        all.** Measured 22 August 2026 on the real widget, a switch made
        while a picture is running: the status box stays hidden, the
        loading backdrop refuses to cover a running picture (correctly -
        see _show_backdrop), and `_show_loading_soon`'s 350ms guard is
        the *most* that could ever have appeared. Probed at +0, +150,
        +400, +1000 and +2000ms after the pick, nothing whatsoever was
        on screen while the old source went on playing. A toast is the
        right instrument here for the same reason the backdrop is not:
        it is a window of its own, so it sits over the video without
        blacking it out."""
        self._close_panel()
        try:
            chosen = self._streams[index]
        except (IndexError, TypeError):
            return
        self._requested_quality = _canonical_quality(chosen.get("quality"))
        # A fresh pick by hand is a fresh answer to "which resolution",
        # so an earlier episode-long cross-over does not bind it.
        self._quality_given_up = False
        # Read before anything below can disturb it - the stop emits
        # time-pos events, and this seat is where the switch has to land.
        seat = self._position
        quality = (chosen.get("quality") or "").strip().upper()

        # **The old file is stopped, not left running.** This is the
        # owner's "it keeps loading forever, and sometimes only the audio
        # plays from the old source", 23 August 2026, and it is the same
        # defect `_leave_playback` was given on 22 August for Next - which
        # this path never received. Three things were wrong at once and
        # the stop fixes all three:
        #
        #  1. mpv was never told to unload, so for the whole prepare
        #     (up to RACE_TIMEOUT) it went on decoding the outgoing file -
        #     which is the audio the owner hears - while the release
        #     underneath it had already been handed back one line later.
        #  2. `_release_playing_torrent` removed that torrent from the
        #     session while mpv still had a read open on its URL, so the
        #     picture froze and only the already-demuxed audio survived.
        #     Releasing now happens *after* the stop, in that order.
        #  3. The forever-loading half: `_file_ready` reopens only on an
        #     mpv `path` property **change** (_on_property), and
        #     torrent_engine.stream_url is a pure function of the info
        #     hash - so switching to a release that resolves to the URL
        #     already loaded handed mpv a byte-identical path, `path`
        #     never changed, the gate stayed shut, every time-pos was
        #     dropped, `_awaiting_first_frame` never cleared and the
        #     "Skipping to X:XX..." frame painted forever over a file
        #     that was in fact playing. A stop drives `path` to None
        #     first, so the reload is always a change.
        self._awaiting_first_frame = True
        # A new wait starts with no seek owed - a target left
        # over from the last episode must never land on this one.
        self._pending_start_seek = None
        self._startup_fraction = 0.0
        self._show_loading(
            f"Loading Source{f' ({quality})' if quality else ''}...")
        self._save_position()
        self._stop_playback()
        self._release_playing_torrent(keep=chosen.get("info_hash"))
        self._say_working(f"Loading Source{f' ({quality})' if quality else ''}...")
        # Picked by hand from the sources panel - same rule as a
        # pick off the details page (see _prepare_stream_worker).
        # Remembered as *his* pick, so if it is walked past the player
        # can say "Your Pick ..." rather than "That Source ..." - see
        # _why_replaced.
        self._hand_pick_index = index
        self._replaced_pick = None
        self._play_stream(index, resume_at=seat, solo=True)

    # ---- what the player says while it is busy over a live picture ----
    def _say_working(self, text):
        """Raise or re-word the one sticky toast the player uses to
        narrate work that happens *while a picture is already up*.

        A toast rather than the loading frame, and that is the whole
        reason this exists: `_show_backdrop` refuses to cover a running
        picture (rightly), and `_hide_status` has already stopped the
        startup gauge by the time these waits begin - so a source switch
        and a resume seek were both narrated to surfaces that could not
        be shown. A toast is a window of its own and sits over the video
        without blacking it out.

        Sticky (`duration_ms=None`) rather than a 2s box: the wait it
        describes is a torrent finding peers or fetching the pieces at a
        seek target, which is seconds to tens of seconds, and a message
        that fades before the thing it describes has happened is worse
        than none.

        **One box, re-read.** A toast that has already reported its
        result is reused while it is still on screen, rather than a
        second one being raised beside it: every toast in this app is
        anchored to the same bottom-right corner, so two at once overlap
        - measured in the smoke pass, where "Skipping To 6:40..." went up
        under a "Resumed From 2:00" that still had 1.2s of its dwell
        left. Hence _finish_working keeps the reference."""
        for candidate in (self._work_toast, self._spent_toast):
            if candidate is None:
                continue
            try:
                candidate.set_text(text, None)
            except RuntimeError:
                continue        # closed and deleted on the C++ side
            self._work_toast, self._spent_toast = candidate, None
            return
        self._work_toast = show_toast(self._toast_anchor(), text, None)
        self._spent_toast = None

    def _finish_working(self, text=None):
        """Close out that toast, with a last word or without one.

        Called from every end the work can have: the first frame of the
        new source, the seek landing, the page giving up on the
        resolution, and a fresh episode - a sticky toast left behind
        would otherwise sit over the next thing the user did.

        A box given a last word is kept in `_spent_toast` for the couple
        of seconds it is still readable, so more work starting in that
        window re-reads it instead of stacking a second one in the same
        corner (see _say_working)."""
        toast, self._work_toast = self._work_toast, None
        self._spent_toast = None
        if toast is None:
            return
        try:
            if text:
                finish_toast(toast, self._toast_anchor(), text)
                self._spent_toast = toast
            else:
                toast.close()
        except RuntimeError:
            pass

    def _release_playing_torrent(self, keep=None):
        """Give back the torrent that is playing right now.

        Called when the user switches away from it deliberately. Never
        raises and never touches a pinned torrent - a download owns its
        own (see torrent_engine.pin)."""
        try:
            current = self._streams[self._stream_index]
        except (IndexError, TypeError):
            return
        info_hash = current.get("info_hash")
        if not info_hash or info_hash == keep:
            return
        try:
            from helpers import torrent_engine
            torrent_engine.release(info_hash)
        except Exception:
            pass

    def _show_panel(self, panel):
        if self._mpv_only_strip(only=("panels",)):
            return
        self._guard_click()
        # Geometry first - see _show_status.
        self._layout_overlays()
        # Raised inside, with _raise_native for the same reason as the
        # rest: this runs on every *rebuild* too, and stream results
        # arrive progressively - so a list being read is restacked
        # several times per lookup, under the pointer that is about to
        # press a row. A first show is painted and cornered before it
        # appears (_reveal_veiled).
        _reveal_veiled(panel, self._list_alpha())
        self._wake_controls()

    # ---- status ------------------------------------------------------
    def _show_status(self, text):
        """Put the centred message box up.

        `_layout_overlays` runs *before* `show()`, and that order is the
        whole point. These overlays are native child windows, which
        Windows composites itself; a freshly created one has Qt's default
        widget geometry, so showing it first painted a small box in the
        top-left corner of the frame for one frame before this method
        moved it to the middle. That one-frame box in the corner is the
        "window flashing open and closed" - it is not a window of its
        own, and every overlay here now gets its geometry before it is
        allowed on screen."""
        if self._mpv_only_strip(only=("status", "backdrop")):
            return
        # A message on screen outranks a loading frame still waiting on
        # its delay - firing after this would paint the frame over the
        # words (see _show_loading_soon).
        self._loading_delay.stop()
        # And it outranks the gauge: a centred message is a dead end
        # ("no source would start"), so the ticker stops and the
        # loading flag drops - which is what _update_startup_status
        # checks before it may paint the frame back up. _show_loading's
        # no-logo fallback, the one caller for which this box is the
        # loading state itself, re-arms both right after this returns.
        self._startup_ticker.stop()
        self._loading_visible = False
        self.status.setText(text)
        # _layout_overlays sizes the box whether or not it is showing -
        # it used to skip a hidden one, which is exactly the case that
        # needed positioning.
        self._layout_overlays()
        self._show_backdrop()
        # The bars' own veil - see the status stylesheet for why this
        # stopped being colour-keyed. Solid over the loading frame, where
        # the veil cannot see through and its rounded corners can
        # (_over_loading_frame). Painted and cornered before it appears
        # (_reveal_veiled); _layout_overlays above has already cut it.
        _reveal_veiled(self.status, self._status_alpha())
        _round_overlay(self.status)

    def _status_alpha(self) -> int:
        """The message box's DWM alpha: the bars' veil over a running
        picture, solid over the loading frame (_over_loading_frame)."""
        return 255 if self._over_loading_frame() else BAR_ALPHA

    def _show_loading_soon(self, text=""):
        """The loading frame, only once the wait proves real.

        Switching to another episode while the season's source is
        already active gets a first frame in well under the guard, and
        the full-window loading frame blinking up for those few frames
        is the "opens a small window and closes it fast" the owner
        reported from the episode list. So a switch arms a short timer
        instead of showing anything, and _pending_loading_show puts the
        frame up only if the new episode's first frame still has not
        arrived - a fast switch shows nothing at all, and a slow one
        loses 350ms of spinner nobody needed. The first episode of a
        page skips the delay: nothing is on screen yet, and a blank
        page saying nothing reads as hung."""
        if self._mpv_only_strip(only=("status", "backdrop")):
            return
        if not self._streams_started:
            # A fresh episode's wait starts the gauge over. Not on the
            # "Connecting..." a retry or a source switch raises:
            # progress already made - sources found, a swarm answering -
            # is still made, and a gauge that snaps back reads as
            # breakage rather than as a phase change.
            self._startup_fraction = 0.0
        if self._run <= 1:
            self._show_loading(text)
            return
        self._pending_loading_text = text
        self._loading_delay.start()

    def _pending_loading_show(self):
        if self._closing or not self._awaiting_first_frame:
            return
        if self._status_visible():
            return    # a real message (an error) outranks the frame
        self._show_loading(self._pending_loading_text)

    def _show_loading(self, text=""):
        """The loading state, wordless (the owner's ask): the title's
        backdrop with its logo pulsing and filling over the middle, and
        no message box at all. _show_status is now only for dead ends -
        things that stopped and need saying - never for progress.

        The one exception is a title with no logo (TMDB has none, or no
        key is set): there the words were the only thing on screen
        saying "working, not hung", so `text` is shown for exactly that
        case and dropped the moment a logo exists."""
        if self._mpv_only_strip(only=("status", "backdrop")):
            return
        # While a switch's grace timer runs, every caller lands here
        # eventually - _update_startup_status included, which mpv's
        # buffering callbacks fire straight away on a load. Deferring
        # them all in this one place is what keeps a fast episode
        # switch from flashing the frame through a side door; the timer
        # slot shows whatever text arrived last.
        if self._loading_delay.isActive():
            self._pending_loading_text = text
            return
        self._loading_visible = True
        self._mark_open("loading frame")
        if self.logo.has_logo() or not text:
            _hide_overlay(self.status)
            self._layout_overlays()
            self._show_backdrop()
        else:
            self._show_status(text)
            # _show_status marks a dead end - clears the flag, stops the
            # gauge - but this caller is the no-logo loading fallback,
            # where the box *is* the loading state. Undo both.
            self._loading_visible = True
        # What keeps the gauge moving while the phases underneath are
        # silent - see _update_startup_status. Runs only while a wait
        # is on screen; _hide_status and a dead-end _show_status stop it.
        self._startup_ticker.start()

    def _show_backdrop(self, force=False):
        if self._mpv_only_strip(only=("backdrop",)):
            return
        """Put the loading frame up behind whatever the status box says.

        Raised over the video surface and then left there while the
        message is up - the bars raise themselves over it in turn
        (_wake_controls), and the order between native children is real
        window z-order, so each raise_ has to happen after the thing it
        must sit above.

        **Never over a running picture.** The status box is also how the
        player says things mid-episode ("that episode is not out yet"),
        and this covers the whole window - putting it up then would
        black out the video behind a one-line notice. A frame on screen
        (`_position` past zero with nothing being waited for) is the
        test, not which message it is.

        `force` is the one exception, and it has exactly one caller:
        _show_buffer_frame, where the picture is *not* running - mpv has
        stopped it dead on an empty cache - and what goes up there is
        the stall *badge* (logo over the frozen frame, no backdrop
        image - see _show_buffer_frame), not this full frame. Nothing
        else may pass it."""
        if self._closing:
            return
        if not force and self._position > 0 and not self._awaiting_first_frame:
            return
        if not force:
            # A full-frame caller (a cold open, Next's instant reset via
            # _leave_playback). If the stall badge is still up from a
            # stall the moment before, put the widget back into its
            # full-window shape first - after the guard above, so a
            # status box shown over a *running* picture can never flip
            # the badge into a full frame over the video.
            self._reset_stall_frame()
            # **And take the stale picture off the screen.** The owner,
            # 4 September 2026: "the picture holds its last frame for ~3
            # seconds during the reload - fix that 3 sec".
            #
            # This frame was already going up for the whole wait and
            # being seen by nobody. Traced on the running app: R at
            # 44:45, `_show_backdrop` at +0.06s, `_hide_status` at
            # +3.7s, and every screenshot between them plain frozen
            # video. The window is not the problem - probing the native
            # z-order during the wait puts this widget at **z2** with
            # mpv's own window at **z100**, so it is above it and
            # full-window, and paintEvent's first line is an opaque
            # fill. mpv simply goes on *presenting* the last decoded
            # frame of the file being replaced, and a presented
            # swapchain is not something a sibling's z-order settles.
            #
            # So the picture is removed rather than covered: mpv's window
            # is a child of `surface` (VideoSurface's docstring), so
            # hiding that hides the stale frame with it, and _hide_status
            # brings it back the moment a real frame exists. Which is
            # also simply honest - during a reload there is no picture,
            # and what was on screen belonged to a file that is gone.
            #
            # Deliberately not on the `force` path: that is the buffer
            # stall badge, where keeping the frozen frame visible around
            # the logo is the owner's own ask of 23 August 2026.
            _set_video_shown(self, False)
        self.backdrop.show()
        _raise_native(self.backdrop)
        self.logo.setVisible(self.logo.has_logo())
        for overlay in (self._episode_bar, self._panel, self.controls,
                        self.top_bar):
            if overlay is not None and overlay.isVisible():
                # _raise_native, not raise_: a buffer stall calls this on
                # every `paused-for-cache` flip, and restacking the panel
                # beside a press on it loses that press (see _raise_native).
                _raise_native(overlay)

    def _hide_status(self):
        # The wait is over, so the picture comes back - see
        # _show_backdrop for why it went away.
        _set_video_shown(self, True)
        self._loading_delay.stop()
        self._startup_ticker.stop()
        self._startup_text = ""
        self._loading_visible = False
        _hide_overlay(self.status)
        # The loading frame goes with it: it covers the whole window, so
        # leaving it up would hide the first frame it was waiting for.
        self.backdrop.hide()
        # And the buffering frame is that same widget, so its flag has to
        # go too or _end_buffer_frame would think it is still up - and
        # its badge shape with it, or the next cold open would show a
        # tiny rounded backdrop.
        self._buffer_delay.stop()
        self._buffer_frame_up = False
        self._reset_stall_frame()

    # ---- the loading frame during a mid-playback stall ----------------
    def _begin_buffer_frame(self):
        """Arm the stall badge for a stall that is still going in
        BUFFER_FRAME_GUARD_MS.

        Two owner asks, one day apart. 22 August: show the loading
        image while buffering - before that, a stall mid-episode only
        wrote "Buffering..." into the source label in the controls bar,
        which is hidden whenever the controls are, so most stalls said
        nothing whatsoever. 23 August, after seeing it: "make it just
        shows the logo not the bg image (keep the video with ONLY logo
        loading)" - the full backdrop belongs to a cold open, not to a
        picture that was just there. So what goes up now is the badge
        (see _show_buffer_frame), not the frame.

        Only over a *running* picture. During startup the ordinary
        loading frame is already up doing this job, and arming a second
        path to show it would fight _show_loading_soon's own guard."""
        if self._closing or self._awaiting_first_frame or self._position <= 0:
            return
        # A stall is a stall, whoever caused it. The suppression that
        # sat here for a track switch's own reconfigure existed only to
        # hide the badge's box; the badge is clipped to the logo now
        # (_layout_overlays), and the owner's next report was the exact
        # case it hid - "when I change the embedded subtitles it freezes
        # for ~5-10 sec (no loading logo)". So the logo shows for every
        # wait past BUFFER_FRAME_GUARD_MS, a subtitle switch included.
        if self._buffer_frame_up or self._buffer_delay.isActive():
            return
        self._buffer_delay.start()

    def _show_buffer_frame(self):
        if self._closing or self._awaiting_first_frame:
            return
        if self._status_visible():
            return          # a dead-end message outranks it, as ever
        if not self.logo.has_logo():
            # No logo, nothing to badge. The full frame is not shown
            # instead - the owner's ask, 23 August 2026, is exactly that
            # a stall must not cover the picture with the backdrop image
            # - so this rare case (no TMDB art) falls back to what
            # stalls did before 22 August: the "Buffering..." note in
            # the controls' source label.
            return
        self._buffer_frame_up = True
        # **The full startup frame, exactly - the owner, 24 August 2026:
        # "remove it entirely, then readd it as the 1st loading logo
        # exactly!!".** This is the third design for a mid-play stall
        # and it supersedes the other two, both his own earlier asks:
        # the 23 August "keep the video with ONLY logo loading" badge,
        # and today's silhouette-clipped variant of it. The badge could
        # never be made identical to the startup logo, because it is a
        # native child window blended whole by DWM - the startup logo
        # sits on an opaque backdrop and needs no blending at all. So a
        # stall now raises the very same surface startup uses: the
        # backdrop still, the scrim, the logo filling with the buffer.
        # set_stall stays False; StartupBackdrop's badge mode and the
        # silhouette clip in _layout_overlays are dead branches kept for
        # the history recorded on them.
        self.backdrop.set_stall(False)
        # Geometry before show, for the reason _show_status gives: these
        # are native child windows, and one shown before it is placed
        # paints in the window's top-left corner for a frame.
        self._layout_overlays()
        self._show_backdrop(force=True)
        _set_window_alpha(self.backdrop, 255)
        self.logo.set_fraction(
            min(1.0, max(0.0, getattr(self, "_buffering_percent", 0) / 100.0)))

    def _end_buffer_frame(self):
        """The cache filled (or the episode moved on); give the picture
        back."""
        self._buffer_delay.stop()
        if not self._buffer_frame_up:
            return
        self._buffer_frame_up = False
        if self._closing:
            return
        # Not _hide_status: that also stops the startup gauge and clears
        # its text, and during a mid-playback stall neither is running.
        self.backdrop.hide()
        self._reset_stall_frame()

    def _reset_stall_frame(self):
        """Put the backdrop back into its full-window shape after the
        stall badge (see _show_buffer_frame): full opacity, no rounded
        window region, full geometry. Safe to call at any time; a
        backdrop that is not in stall mode is left alone."""
        if not self.backdrop.stalled():
            return
        self.backdrop.set_stall(False)
        _set_window_alpha(self.backdrop, 255)
        self._layout_overlays()

    def _status_visible(self):
        return self.status.isVisible()

    def _toast_anchor(self):
        return self._window or self

    # ---- controls visibility -----------------------------------------
    def _list_alpha(self) -> int:
        """The panels' and the episode list's DWM alpha: glass while the
        picture moves, solid while it is paused - the owner, 29 October
        2026: "make the windows ... inside the video player goes full
        opacity when paused". The windows only; the two bars stay bare
        over the frame either way (he had the bars made solid too, for
        one build, and asked for that back).

        Solid over the loading frame as well - see _over_loading_frame."""
        if getattr(self, "_paused", False) or self._over_loading_frame():
            return 255
        return BAR_ALPHA

    def _over_loading_frame(self) -> bool:
        """Whether the full-window loading frame (the backdrop still, at
        startup or in a stall) is what the windows sit over.

        **Glass does not work over it, and the corners gave that away.**
        The owner, 5 November 2026: *"when the video is loading the
        corners seems to have different color or opacity than the window
        it self"*. A window's DWM alpha (SetLayeredWindowAttributes)
        blends it against the page under it, never against the backdrop,
        which is another native child (OverlayPanel's docstring says the
        same of the video): measured on the frozen build, a panel at 180
        over the Brooklyn Nine-Nine still read a flat 20-21 across its
        whole body while the picture behind it ran 40-105. Its smooth
        corners are per-pixel layered windows (_SmoothCorners), and those
        *do* blend with the backdrop - so each 16px square showed the
        picture through at 70% (40,36,34 beside the body's 21,21,21): a
        lighter, tinted box at every corner. Solid is the one alpha at
        which the body and its corners are the same pixels whatever is
        under them, and there is no moving picture here to be seen
        through anyway - which is the pause rule's own reason."""
        backdrop = getattr(self, "backdrop", None)
        try:
            return bool(backdrop is not None and backdrop.isVisible()
                        and not backdrop.stalled())
        except RuntimeError:
            return False

    def _apply_pause_opacity(self):
        """Re-alpha whatever window is up the moment pause flips - an
        open panel and the episode list otherwise keep the alpha they
        were shown with. The loading frame coming and going calls it too
        (eventFilter), and the message box rides along on that one."""
        status = getattr(self, "status", None)
        if status is not None:
            try:
                if status.isVisible():
                    _set_window_alpha(status, self._status_alpha())
            except RuntimeError:
                pass
        if self._panel is not None:
            try:
                _set_window_alpha(self._panel, self._list_alpha())
            except RuntimeError:
                pass
        bar = getattr(self, "_episode_bar", None)
        if bar is not None:
            try:
                if bar.isVisible():
                    self._veil(bar, self._list_alpha())
            except RuntimeError:
                pass

    def _veil(self, widget, alpha):
        """Give `widget` its DWM alpha, but only when that is actually
        needed.

        The reapplication exists because Qt destroys and recreates a
        native child window on a reparent or a screen change, and the
        recreated one has none of the extended style, so the bar silently
        goes back to opaque. That means the trigger is the *handle*
        changing, not the passing of a tick - so the handle is what is
        remembered. Measured at 0.41ms a pair of calls, which was being
        paid 5.5 times a second for as long as the pointer kept moving."""
        try:
            hwnd = int(widget.winId())
        except RuntimeError:
            return
        if self._veiled.get(id(widget)) == (hwnd, alpha):
            return
        if _set_window_alpha(widget, alpha):
            self._veiled[id(widget)] = (hwnd, alpha)

    def _wake_controls(self):
        if self._mpv_only_strip(only=("topbar", "controls")):
            return
        was_hidden = not self.controls.isVisible()
        if was_hidden:
            # Same order as _show_status, for the same reason: a native
            # child window that is shown before it is placed paints once
            # where it used to be. Only on the way back from hidden - this
            # runs on every pointer tick, and setting geometry on four
            # native windows 5x a second is its own flicker.
            self._layout_overlays()
        self.controls.show()
        self.top_bar.show()
        # One of these two may be suppressed while the other is not -
        # the bisection asks for the top bar alone before it asks for
        # the controls - and this is the one place that shows both. The
        # entry guard can only stop when *both* are suppressed, so the
        # odd one out is taken back down here.
        self._mpv_only_strip()
        if was_hidden:
            # Same reasoning as the veil above: a raise_ is a
            # SetWindowPos on a native window sitting over the video, and
            # nothing can have got above these two while they were
            # already up - everything that raises itself over them
            # (_show_backdrop, the episode bar, a panel) re-raises them
            # itself, or is raised again below.
            self.controls.raise_()
            self.top_bar.raise_()
            # **And repaint it, or after a reload it shows video.** The
            # owner, 4 September 2026: "the player still hang when
            # refresh and the upper bar hides!!".
            #
            # Measured that day on the frozen build and again from
            # source, pressing R mid-episode: the bar's HWND comes back
            # `visible=True` at the right geometry, with no mask, and
            # every one of its six children reporting isVisibleTo(bar)
            # True and a sane rect - and the strip on screen is the
            # picture. A control run of the same build without the
            # reload has the bar drawing normally, so this is the
            # reload's doing and nothing else's.
            #
            # What R changes is that mpv's surface is recreated under a
            # native sibling that has nothing animating in it. The lower
            # controls survive because the seek bar redraws several
            # times a second and each redraw refreshes that HWND; the
            # top bar has no clock in it, so Qt has nothing to send it
            # and its window keeps whatever the compositor left there.
            # `repaint()` rather than `update()`: update only schedules,
            # and the schedule is exactly what is not arriving.
            #
            # Once per wake from hidden, not per pointer tick - the
            # branch above is already `if was_hidden` - so this is one
            # synchronous paint of a 50px strip, not the churn
            # _poll_pointer's note warns about.
            self.top_bar.repaint()
        # Still unconditional, and still correct - but through
        # _raise_native, which does nothing when the window is already on
        # top. This ran up to 5.5 times a second for as long as the
        # pointer kept moving, and a SetWindowPos on the panel next to a
        # press on that same panel is what loses the press ("I need to
        # click 2 times to choose one"). See _raise_native for the
        # numbers; the order these produce is unchanged.
        if self._episode_bar is not None and self._episode_bar.isVisible():
            _raise_native(self._episode_bar)
            self._veil(self._episode_bar, self._list_alpha())
        if self._panel is not None:
            _raise_native(self._panel)
        # The lower controls wear the low-alpha near-black veil; the top
        # bar is opaque so it looks the same over a playing picture as it
        # does over the loading backdrop - see TOPBAR_VEIL_ALPHA.
        self._veil(self.controls, CONTROLS_VEIL_ALPHA)
        self._veil(self.top_bar, TOPBAR_VEIL_ALPHA)
        # Deliberate, and reversed on every path that hides them again:
        # this is not the sticky-hand-cursor trap in .claude/rules/ui.md,
        # which is about a widget keeping a cursor it no longer earns.
        # A blank cursor over a playing video is the point.
        self.surface.unsetCursor()
        self._set_sub_position(SUB_POS_ABOVE_CONTROLS)
        self._idle_timer.start(CONTROLS_HIDE_MS)

    def _set_sub_position(self, value):
        """Where the *player* wants the line - bottom, or lifted clear of
        the controls. The owner's own offset is added on top."""
        self._sub_pos_base = value
        self._apply_sub_position()

    def _apply_sub_position(self):
        """Push base + the owner's offset onto mpv.

        **One property covers every kind of subtitle this app shows.**
        `sub-pos` moves plain text (.srt), libass scripts (.ass, and the
        embedded tracks in a release's own container) and bitmap tracks
        alike - unlike the size lever, which needed `sub-scale` beside
        `sub-font-size` because the `sub-font-*` options never reach an
        .ass. Verified on this build's mpv against a generated .srt and
        .ass and against a real embedded track: the property reads back
        as written in all three cases.

        Written only when it changes: this is called from every wake of
        the controls, and a property write costs mpv a subtitle
        re-render. Remembered rather than read back, because the read is
        the same round trip as the write."""
        if self.handle is None:
            return
        value = max(0, min(100, self._sub_pos_base + self._sub_pos_offset))
        if value == self._sub_pos:
            return
        try:
            self.handle["sub-pos"] = value
            self._sub_pos = value
        except Exception:
            logs.exception("Subtitle position change failed")

    def _nudge_sub_pos(self, delta):
        """The panel's Position stepper. `delta` negative moves the line
        up the frame, which is the direction anyone actually wants -
        away from burned-in signs and the controls."""
        self._sub_pos_offset = max(SUB_POS_OFFSET_MIN,
                                   min(SUB_POS_OFFSET_MAX,
                                       self._sub_pos_offset + delta))
        self._apply_sub_position()
        self._update_stepper("set_pos_text", self._sub_pos_text())
        self._remember_sub_prefs()

    def _sub_pos_text(self):
        """Said as height off the bottom rather than as mpv's number:
        mpv counts *down* from the top, so its 100 is the bottom and a
        bigger number means lower - which reads backwards on a control
        whose whole job is "move it up"."""
        return f"{-self._sub_pos_offset:+d}" if self._sub_pos_offset else "0"

    def _hide_controls(self):
        if self._closing or self._paused:
            return
        if self._panel is not None:
            return
        # The episode list is opened deliberately and dismissed the same
        # way, so nothing auto-hides while it is up - having the list
        # vanish mid-scroll is what would make it useless.
        if self._episode_bar is not None and self._episode_bar.isVisible():
            return
        if self._status_visible():
            return
        if self._pointer_in(self.controls) or self._pointer_in(self.top_bar):
            # The pointer resting on the controls is not idleness - it is
            # someone about to press something. Re-armed rather than
            # dropped, so it hides once they move off.
            self._idle_timer.start(CONTROLS_HIDE_MS)
            return
        self.controls.hide()
        self.top_bar.hide()
        self.surface.setCursor(Qt.CursorShape.BlankCursor)
        self._set_sub_position(SUB_POS_CLEAR)

    def _pointer_in(self, widget):
        """Is the pointer really over `widget`?

        Not `underMouse()`, which was the first attempt and is wrong
        here: measured with the pointer sitting on the controls bar, it
        answered False, because it depends on an Enter having been
        delivered and this window is not always the active one. The bar
        then hid itself out from under the pointer.

        The rect is built from `window().geometry()`, which is already in
        global coordinates, plus `mapTo(window, ...)`, which is plain
        widget-local arithmetic inside one window. Deliberately not
        mapToGlobal: on two monitors at different scale factors it
        divides by the wrong screen's factor (see .claude/rules/ui.md)."""
        try:
            if not widget.isVisible():
                return False
            window = self.window()
            if window is None:
                return False
            origin = window.geometry().topLeft() + widget.mapTo(window, QPoint(0, 0))
            return QRect(origin, widget.size()).contains(QCursor.pos())
        except RuntimeError:
            return False

    def _poll_pointer(self):
        """Wake the controls when the pointer moves *on this player*.

        The window test is the fix for "it starts glitching when the
        cursor is on other apps or desktop". This used to wake on any
        movement anywhere on screen, so working in another application
        held the bars up over the video indefinitely - the idle timer was
        re-armed 5.5 times a second (measured, POINTER_POLL_MS 180) and
        never got to fire - and each of those wakes paid two raise_ calls
        and two SetLayeredWindowAttributes on native windows sitting over
        the video surface.

        For the record, because it was the first suspect and it is
        wrong: that per-tick work is not itself expensive. Measured
        against a real 1080p60 gpu-vo render - 2x raise_ 1.02ms median,
        2x SetLayeredWindowAttributes 0.41ms, sub-pos write 0.14ms, and
        over 3 alternated 10s runs mpv dropped 0 frames and a 16ms
        heartbeat timer ran 0 late frames either way. What the churn
        actually costs is the bars never going away."""
        position = QCursor.pos()
        if position == self._last_pointer:
            return
        self._last_pointer = position
        if not self._widget_rect(self).contains(position):
            return
        self._wake_controls()

    # ---- click to play/pause -----------------------------------------
    def _over_video(self, position) -> bool:
        """Is this screen point on the video and on nothing else?

        Same global-rect arithmetic as `_pointer_in` and for the same
        reason (never mapToGlobal - see .claude/rules/ui.md). Everything
        the player draws over the video is subtracted, so a press on the
        controls, the episode list, a panel or the status box is not a
        press on the video.

        **The skip button belongs in that list, and its absence is the
        owner's "after skip intro btn do not pause the player".**
        Measured 22 August 2026 on the real widget: a press at the Skip
        Intro button's centre answered True here, so `_poll_mouse`
        stored `_press_on_video` and the release wrote `pause=True` at
        mpv - while the button's own `clicked` seeked to 380.0. One
        press, two actions, and the second one was never asked for."""
        try:
            window = self.window()
            if window is None:
                return False
            origin = window.geometry().topLeft() + self.mapTo(window, QPoint(0, 0))
            if not QRect(origin, self.size()).contains(position):
                return False
        except RuntimeError:
            return False
        overlays = [self.controls, self.top_bar, self.status, self.skip_btn,
                    self._panel, self._episode_bar,
                    getattr(self, "_drm_button", None)]
        return not any(w is not None and self._widget_rect(w).contains(position)
                       for w in overlays)

    def _widget_rect(self, widget) -> QRect:
        try:
            if not widget.isVisible():
                return QRect()
            window = self.window()
            if window is None:
                return QRect()
            origin = window.geometry().topLeft() + widget.mapTo(window, QPoint(0, 0))
            return QRect(origin, widget.size())
        except RuntimeError:
            return QRect()

    def _poll_mouse(self):
        """Click anywhere on the video to play/pause.

        Polled, not handled as a Qt event, for exactly the reason the
        pointer is polled: mpv renders into a native child window of its
        own, so a press over the video is delivered to mpv's window and
        no Qt widget ever sees it. There is no filter to install - the
        window does not belong to Qt.

        GetAsyncKeyState is read twice per state: 0x8000 is "held right
        now", which a 40ms tick sees for any normal click, and 0x0001 is
        "was pressed since this thread last asked", which catches a click
        that began and ended entirely between two ticks. The second is
        only ever a fallback; it cannot fire without a real press having
        happened."""
        if self._closing or os.name != "nt":
            return
        # **Nothing in here while a modal dialog is up.** This poll reads
        # the physical button, not a Qt event, so it cannot tell a click
        # inside the subtitle file picker from a click on the picture
        # behind it - and both of the things it then does are wrong:
        # dismiss the Subtitles panel the picker was opened from, or
        # pause the film. The same test the key handler already makes
        # (KeyHandler.eventFilter), for the same reason.
        app = QApplication.instance()
        if app is not None and app.activeModalWidget() is not None:
            self._mouse_down = False
            self._press_on_video = False
            return
        try:
            state = ctypes.windll.user32.GetAsyncKeyState(_VK_LBUTTON)
        except Exception:
            return
        down = bool(state & 0x8000)
        pressed_since = bool(state & 0x0001)
        position = QCursor.pos()
        self._poll_side_buttons(position)

        if down and not self._mouse_down:
            self._mouse_down = True
            # Every press gets a number, and _guard_click names one of
            # them - so "this click opened the panel" is a fact rather
            # than a stopwatch reading.
            self._press_seq += 1
            self._press_pos = position
            # Decided at press time, not at release: the window being
            # active is what separates "clicked the video" from "clicked
            # some other app that happens to be over this one", and a
            # click that only raises this window must not also pause it.
            self._press_on_video = (self._is_active() and self._over_video(position))
            return
        if down:
            return
        if self._mouse_down:
            self._mouse_down = False
            if self._press_on_video and self._is_click(position):
                self._click_toggle(position)
            self._press_on_video = False
            self._press_pos = None
        elif pressed_since:
            # A whole click between two ticks. It is still a press and
            # still gets a number, before the gates below - a panel that
            # guarded "the next press" (Qt saw it first) has to be able to
            # match it here.
            self._press_seq += 1
            if self._is_active() and self._over_video(position):
                self._click_toggle(position)

    def _is_active(self) -> bool:
        """Is this app the one in front?

        **Qt's answer alone was losing clicks.** `isActiveWindow()` is a
        cached flag updated when Qt processes the activation message, and
        the mouse here is read from a 40ms poll of the OS - so a press
        that arrives in the same breath as the activation is judged
        against a flag that has not caught up, `_press_on_video` stays
        False, and the click does nothing. The user presses again and it
        works, which is the owner's "takes more than one click".

        So the OS is asked as well, and either answer counts. What this
        does *not* change is the rule the flag was there for: when
        another application really is in front, both answers are False
        and a click that only raises this window still does not pause
        it."""
        try:
            window = self.window()
            if window is None:
                return False
            if window.isActiveWindow():
                return True
        except RuntimeError:
            return False
        if os.name != "nt":
            return False
        try:
            import ctypes
            front = ctypes.windll.user32.GetForegroundWindow()
            return bool(front) and int(front) == int(window.winId())
        except Exception:
            return False

    def _is_click(self, position) -> bool:
        if self._press_pos is None:
            return True
        moved = ((position.x() - self._press_pos.x()) ** 2
                 + (position.y() - self._press_pos.y()) ** 2)
        return moved <= CLICK_MOVE_TOLERANCE_PX ** 2

    def _click_toggle(self, position):
        """A click landed on the video. Single click toggles play/pause;
        a double-click toggles full screen instead.

        Nothing plays yet while the status box is up (looking for a
        source, buffering), and toggling pause on a file that has not
        loaded only makes the play button lie about what is happening.

        The double-click is disambiguated without delaying the single
        click (which must stay instant): the first click toggles pause
        immediately, and if a second lands inside DOUBLE_CLICK_S the pause
        is put back to exactly where it was and full screen toggles
        instead - so a double-click never leaves playback paused or
        played, and the second click is otherwise swallowed. Pause is
        *restored to a remembered value* rather than toggled again,
        because mpv's pause callback may not have arrived yet and a blind
        second toggle would race it onto the wrong state.

        A click while a sub-panel is open dismisses it and does nothing
        else, at the owner's request: clicking off an open menu is how a
        menu is closed everywhere, and pausing the film as well meant
        every dismissal had to be undone with a second click. The panel
        and the episode list are already excluded from `_over_video`, so
        this only ever fires for a click on the picture itself."""
        if not self._over_video(position):
            return
        # The press a panel opening, closing or rebuilding belongs to is
        # that interaction's own press, whatever the geometry says now:
        # the resolution drill-down replaces a tall panel with a short one
        # under the pointer mid-click, so the release lands "over the
        # video" where the row just was and dismissed the very view the
        # click had opened (the reported "clicking 4K closes the window").
        # Matched by identity, so a *later* click - the one meant to
        # dismiss - is never mistaken for it however soon it comes.
        if self._press_seq == self._guarded_press:
            return
        if time.monotonic() - self._panel_guard < PANEL_CLICK_GUARD_S:
            return
        if self._panel is not None:
            self._close_panel()
            self._wake_controls()
            return
        if self._episode_bar is not None and self._episode_bar.isVisible():
            self.toggle_episode_bar()
            return
        if self.handle is None or self._status_visible():
            return
        now = time.monotonic()
        near = True
        if self._last_click_pos is not None:
            moved = ((position.x() - self._last_click_pos.x()) ** 2
                     + (position.y() - self._last_click_pos.y()) ** 2)
            near = moved <= DOUBLE_CLICK_PX ** 2
        if now - self._last_click_time <= DOUBLE_CLICK_S and near:
            self._last_click_time = 0.0
            self._last_click_pos = None
            try:
                self.handle["pause"] = self._pause_before_click
            except Exception:
                logs.exception("Restoring pause on double-click failed")
            self.toggle_fullscreen()
            return
        self._last_click_time = now
        self._last_click_pos = position
        self._pause_before_click = self._paused
        self._wake_controls()
        self.toggle_pause()

    # ---- skipping the opening / ending -------------------------------
    def _forget_skips(self):
        """Another file, or another episode: nothing known of the last one's
        openings and endings applies, nor anything still being worked out."""
        self._skip_run += 1
        self._skips = []
        self._story_chapters = []
        self._chapter_spans = []
        self._chapter_starts = []
        self._numbered_chapters = set()
        self._skips_asked = False
        # Whether the crowd lookup has reported for this file - see
        # _current_skip, which holds a 0:00 chapter opening until it has.
        self._skips_answered = False

    def _ask_skips(self):
        """This file's chapters, and the databases, once."""
        if self._skips_asked:
            return
        self._skips_asked = True
        self._skips = self._skips_from_chapters()
        self._refresh_skip_button()
        self._check_chapter_times()
        self._load_skip_times()

    def _skips_from_chapters(self):
        """Skip intervals taken from the file's own chapter markers.

        The best source there is when it exists: no network, no id to
        match, no crowd data to be wrong - the person who encoded the
        release said where the opening was. mpv exposes them as
        `chapter-list`, each with a title and a start; the end of one is
        the start of the next."""
        if self.handle is None:
            return []
        try:
            chapters = list(self.handle.chapter_list or [])
        except Exception:
            return []
        rows = []
        # Written down whatever happens next: "the skip intro is not
        # showing" for a live-action title (House of the Dragon, the
        # owner, 24 August 2026) is unanswerable without knowing what
        # the release actually carried. AniSkip cannot know live action
        # (it is keyed by MAL id), TheIntroDB is dead from here, so the
        # file's own markers are the *only* source - and most WEB rips
        # ship either none or bare "Chapter N" names, which correctly
        # classify as nothing. One line per episode makes the next
        # report diagnosable from the log instead of from a guess.
        try:
            logs.info("chapter markers: " + (", ".join(
                f"{str(c.get('title') or '')!r}@{float(c.get('time') or 0.0):.1f}"
                for c in chapters) or "none"))
        except Exception:
            pass
        # **Where the release says the story is.** A chapter that names
        # no section ("Main EP", "Part A", "Episode") is story - but only
        # in a file that names its sections at all; a release chaptered
        # "Chapter 1..12" has said nothing about where its opening is.
        # _on_skips refuses a lone crowd interval that sits inside one.
        named = []
        for index, chapter in enumerate(chapters):
            words = _chapter_words(chapter.get("title"))
            start = float(chapter.get("time") or 0.0)
            end = (float(chapters[index + 1].get("time") or 0.0)
                   if index + 1 < len(chapters) else float(self._duration or 0.0))
            named.append((bool(words & set(_CHAPTER_OPENING + _CHAPTER_ENDING
                                           + _CHAPTER_RECAP)), start, end))
        self._story_chapters = ([(start, end) for section, start, end in named
                                 if not section and end > start]
                                if any(section for section, _s, _e in named) else [])
        # Nor may a numbered one refuse an opening, in a file that names none.
        opening_named = any(_chapter_words(c.get("title")) & set(_CHAPTER_OPENING)
                            for c in chapters)
        self._numbered_chapters = set() if opening_named else {
            (start, end) for chapter, (_n, start, end) in zip(chapters, named)
            if _CHAPTER_NUMBERED.fullmatch(str(chapter.get("title") or "").strip())}
        self._chapter_starts = [start for _n, start, _e in named]
        # What an opening's end may be read off - skiptimes.snap_to_chapters.
        self._chapter_spans = [(start, end) for _n, start, end in named
                               if (start, end) not in self._story_chapters]
        for index, chapter in enumerate(chapters):
            title = str(chapter.get("title") or "").strip().lower()
            if not title:
                continue
            words = _chapter_words(title)
            if words & set(_CHAPTER_OPENING):
                kind = skiptimes.OPENING
            elif words & set(_CHAPTER_ENDING):
                kind = skiptimes.ENDING
            elif words & set(_CHAPTER_RECAP):
                # Nothing precedes the first episode of a series, so a
                # chapter calling itself a recap there is naming the cold
                # open. See skiptimes.first_episode.
                if skiptimes.first_episode(self.season, self.episode):
                    continue
                kind = skiptimes.RECAP
            else:
                continue
            start = float(chapter.get("time") or 0.0)
            if index + 1 < len(chapters):
                end = float(chapters[index + 1].get("time") or 0.0)
            else:
                end = self._duration or (start + 90.0)
            # A marker named like an opening but sitting fifteen minutes
            # in is a scene break, not an opening.
            if kind == skiptimes.OPENING and start > CHAPTER_OPENING_WINDOW_S:
                continue
            # And one named like an ending but sitting at the head of the
            # file is not the credits - the same position rule the crowd
            # data goes through (skiptimes.ENDING_MIN_POSITION), applied
            # here because the player offers "Next Episode" over an
            # ending and being wrong about that ends the episode.
            if (kind == skiptimes.ENDING and self._duration
                    and start < self._duration * skiptimes.ENDING_MIN_POSITION):
                continue
            if end <= start:
                continue
            # **And one whose interval is the wrong length is not an
            # opening either, whatever it is called.** The end here is
            # the next chapter's start, so a release that marks acts
            # rather than sections gives an "Intro" chapter that runs
            # until the first act break - and the button seeks to that
            # end. Measured on the owner's own download of LOST S06E01:
            # twelve chapters, all named "Chapter N" (so nothing matched
            # and the classifier stayed silent, correctly), but the first
            # interval is 0.00 -> 434.06s. Had that chapter been called
            # "Intro" - and plenty of live-action releases do call it
            # that - "Skip Intro" would have thrown the viewer 7:14 into
            # the episode. A recap is exempt: recaps genuinely vary
            # (measured 17.4-90.0s) and skipping one lands on the
            # opening rather than inside the story.
            span = end - start
            floor, ceiling = ((CHAPTER_RECAP_SPAN_MIN_S, CHAPTER_RECAP_SPAN_MAX_S)
                              if kind == skiptimes.RECAP
                              else (CHAPTER_SPAN_MIN_S, CHAPTER_SPAN_MAX_S))
            if not floor <= span <= ceiling:
                continue
            rows.append({"type": kind, "start": start, "end": end,
                         "source": "chapters"})
        # **Two openings that touch are a cold open and the real OP.** A
        # chaptered release can name its first scene "Intro" (or, until
        # today, "Avant") and its title sequence "Opening" right after it;
        # both pass the window and span checks above, and the pair is
        # precisely the owner's "Skip Intro at 0:00 takes me to the start
        # of the intro, where there is a Skip Intro again". The later one
        # is the title sequence, so it is the one kept. This runs here
        # rather than relying on _on_skips' AniSkip-backed rule, because
        # that rule only fires when AniSkip answers - and AniSkip is
        # reached through an AniList id, which 403s for hours at a time.
        openings = [r for r in rows if r["type"] == skiptimes.OPENING]
        if len(openings) >= 2:
            openings.sort(key=lambda r: r["start"])
            dropped = set()
            for earlier, later in zip(openings, openings[1:]):
                if abs(float(later["start"]) - float(earlier["end"])) <= 1.0:
                    dropped.add(id(earlier))
            rows = [r for r in rows if id(r) not in dropped]
        return rows

    def _load_skip_times(self):
        """Ask AniSkip for this episode, off the UI thread.

        Chapters are read separately and immediately (they cost nothing);
        this is only the network half, and it never raises - no skip data
        means no button, which is the same as every episode before this
        feature existed."""
        if skiptimes is None or not self.episode:
            return
        title = (self.entry or {}).get("title") or ""
        season, episode, run = self.season, self.episode, self._skip_run
        spans = list(getattr(self, "_chapter_spans", None) or [])
        try:
            from windows import tracker
            imdb = tracker._entry_imdb_id(self.entry) or _imdb_of(self.entry)
        except Exception:
            imdb = _imdb_of(self.entry)

        def worker():
            try:
                found = skiptimes.fetch(title, season=season, episode=episode,
                                        episode_length=self._duration or 0.0,
                                        imdb=imdb or "")
                # Family Guy S14E01: two databases, both half the intro.
                # The file's chapter is asked first, it costs nothing.
                found = skiptimes.season_length(
                    skiptimes.snap_to_chapters(found, spans),
                    imdb, season, episode)
            except Exception:
                found = []
            # **Emitted even when it found nothing, and that is the
            # fix.** `_on_skips` is what sets `_skips_answered`, and
            # until that flag is set the offer holds back any *chapter*
            # opening starting inside the first five seconds - a rule
            # that exists because a marker at zero is usually a cold
            # open. Guarding the emit on `found` meant an episode
            # AniSkip has nothing for never set it, so that chapter
            # opening was suppressed for the whole episode rather than
            # for the second or two the rule intends.
            #
            # Measured from the owner's log, 26 August 2026, Attack on
            # Titan S01E03: chapters `'Opening', 'Part A', ...` - the
            # opening is the *first* chapter, at 0.00 - and AniSkip
            # answered with nothing at all for ep=3. Episode 2 was fine
            # because its chapters are `'Prologue', 'Opening', ...`, so
            # its opening starts late enough to be offered without
            # waiting for anybody.
            #
            # An empty list is a real answer: it means the crowd has
            # nothing, so the file's own chapters are all there is and
            # they should be trusted.
            if not self._closing and run == self._skip_run:
                self._work.skips_ready.emit(list(found or []), run)

        self._spawn(worker)

    @staticmethod
    def _overlaps(left, right) -> bool:
        """Whether two skip intervals cover any of the same seconds.

        Used to decide whether a chapter marker and a crowd entry are
        describing the same title sequence - see _on_skips. Any overlap
        at all counts: the two sources cut at different frames, and
        "within a second of each other" is a tuning knob nothing here
        has a measurement for."""
        try:
            return (float(left.get("start") or 0.0) < float(right.get("end") or 0.0)
                    and float(right.get("start") or 0.0) < float(left.get("end") or 0.0))
        except (TypeError, ValueError):
            return False

    def _on_skips(self, found, run):
        if self._closing or run != self._skip_run:
            return
        # The crowd has now spoken, whatever it said - see _current_skip
        # for what was being held back until it did.
        self._skips_answered = True
        # Chapters win where both have an interval of the same kind: the
        # release's own markers are about *this* cut of the episode,
        # while a crowd entry may be about another release entirely.
        #
        # **Except an opening the chapters put at 0:00.** Measured 22
        # August 2026 over 18 real AniSkip openings across eight of the
        # owner's titles, not one starts before 27.4s (median 84.5s);
        # every interval at or near zero in that data is a *recap*. So a
        # chapter marker claiming the opening begins at 0:00 is, on the
        # evidence, a cold open or a title card that happens to carry an
        # opening-ish word - and where AniSkip has a real answer, that
        # answer is better. This is the rest of the owner's "not all
        # intros start from 0:00": with the chapter marker winning, the
        # button appeared over the cold open and AniSkip's correct
        # interval was thrown away unseen. Nothing changes for live
        # action, where AniSkip is silent and the chapter stands.
        #
        # **And more generally: where both sources name the opening,
        # they have to be talking about the same stretch of the file.**
        # The owner, 24 August 2026, with a screenshot: "the skip intro
        # is not accurate at all ... it is showing while there is not
        # intro" - The Angel Next Door Spoils Me Rotten S01E07, the
        # button up at **3:10** of a 23:41 episode. Measured live that
        # day, AniSkip (mal 50739) answers exactly one opening for that
        # episode, **0.00 -> 90.00**, and one ending at 1325. So
        # whatever was offering to skip at 190s was a chapter marker
        # naming a stretch the crowd data says is not the opening at
        # all.
        #
        # Two independent sources disagreeing about *where* the opening
        # is is different from one source being silent. A chapter is
        # authoritative about this cut of the file; it is not
        # authoritative about which scene is the title sequence, and a
        # release that marks acts will happily call one of them
        # something opening-shaped. So when AniSkip has an opening for
        # this episode, a chapter opening is kept only if the two
        # overlap - and dropped, not merged, when they do not.
        #
        # Live action is untouched: AniSkip is keyed by MyAnimeList id
        # and answers nothing at all there, so `crowd` is empty and
        # every chapter marker stands exactly as before.
        # **The release's chapters can refuse a lone crowd interval**
        # (19 December 2026). His Studio Apartment S01E01, EMBER, chapters
        # Intro 0-126 / Main EP 126-1325 / ED / PV: AniSkip's one
        # submission put the opening at 200.97-290.97 - inside "Main EP",
        # over Towa and Shintaro's first conversation - and it was the only
        # source that answered, so "Skip Intro" went up over the story.
        # A release that names its sections has said where the story is;
        # an interval only one database knows, lying mostly inside a story
        # chapter, is that database being wrong about this episode. Two
        # sources agreeing outrank the chapter names (`sources`), and a
        # file with no section names refuses nothing.
        filed = [dict(row) for row in found]
        refused = []
        story = list(getattr(self, "_story_chapters", None) or [])
        if self._duration:
            found = skiptimes._clean(found, self._duration, resolve=False)
        if story:
            numbered = getattr(self, "_numbered_chapters", None) or set()
            judged = []
            for row in found:
                start, end = float(row.get("start") or 0.0), float(row.get("end") or 0.0)
                opening = row.get("type") == skiptimes.OPENING
                inside = sum(max(0.0, min(end, b) - max(start, a)) for a, b in story
                             if not (opening and (a, b) in numbered))
                if (len(row.get("sources") or []) < 2 and end > start
                        and inside > (end - start) * 0.5):
                    refused.append(row)
                    continue
                judged.append(row)
            found = judged
        # Counted here, not before: a row just refused as story has no say in
        # whether the file's own "Opening" chapter stands. It had one until
        # 30 December 2026 - chapter 6-96 right, database 161-251 refused,
        # and no button at all. A chapter at 0:00 still loses to either:
        # Studio Apartment's "Intro" is two spoken minutes.
        crowd_kinds = {row.get("type") for row in found}
        filed_kinds = {row.get("type") for row in filed}
        crowd_openings = [row for row in found
                          if row.get("type") == skiptimes.OPENING]
        kept = []
        for row in self._skips:
            if (row.get("source") == "chapters"
                    and row.get("type") == skiptimes.OPENING
                    and skiptimes.OPENING in filed_kinds):
                if float(row.get("start") or 0.0) < CHAPTER_OPENING_MIN_START_S:
                    continue
                if skiptimes.OPENING in crowd_kinds and not any(self._overlaps(row, other) for other in crowd_openings):
                    continue
            kept.append(row)
        have = {row.get("type") for row in kept
                if row.get("source") == "chapters"}
        kept.extend(row for row in found if row.get("type") not in have)
        # **Sorted, and one interval per kind per stretch.** Before this,
        # the merged list was in whatever order the two sources arrived,
        # and `_current_skip` returns the *first* row that contains the
        # position - so which offer appeared depended on arrival order
        # rather than on where playback was. The overlap resolver is the
        # same one AniSkip's own contradictory submissions go through;
        # see skiptimes._resolve_overlaps for the measured pairs.
        self._skips = skiptimes._resolve_overlaps(
            sorted(kept, key=lambda row: float(row.get("start") or 0.0)))
        try:
            logs.info("skip offer: " + skiptimes.describe(self._skips)
                      + (" (refused as story: " + skiptimes.describe(refused) + ")"
                         if refused else ""))
        except Exception:
            pass
        # What the crowd gave, and what survived being merged with the
        # file's own chapters - the two halves of "why was there no Skip
        # Intro". See skiptimes._aniskip for the raw answer.
        self._refresh_skip_button()
        self._widen_short_opening(crowd_openings)
        self._find_songs(filed)
        self._listen_for_songs()

    # How often an arriving file is asked again for the stretch a song is in.
    SONG_POLL_S = 4.0
    SONG_SETTLE_S = 20.0

    def _find_songs(self, filed):
        """An anime's opening and ending looked for in the file itself, near
        every start a source gave, off the UI thread - skiptimes.song_at has
        the why. A chapter naming the opening is left to _check_chapter_times."""
        wanted = {}
        for row in self._skips:
            kind = row.get("type")
            if kind == skiptimes.ENDING or (
                    kind == skiptimes.OPENING and row.get("source") != "chapters"):
                starts = {float(row["start"])}
                for other in filed:
                    if other.get("type") == kind:
                        starts.update(other.get("starts") or [float(other["start"])])
                wanted[kind] = sorted(starts)
        media = self._local_media_path()
        if not wanted or not media or sub_sync is None or not self._is_anime():
            return
        playing = str(getattr(self, "_playing_path", "") or "")
        finished = bool(playing) and "://" not in playing
        run = self._skip_run

        def worker():
            try:
                lines = {}
                while wanted and not self._closing and run == self._skip_run:
                    lines = lines or sub_sync.reference_lines(media, finished=finished)
                    for kind, starts in list(wanted.items()) if lines else ():
                        spans = [s for start in starts
                                 for s in skiptimes.song_spans(start)]
                        sizes = mkv_subs.frame_sizes(media, spans)
                        song = skiptimes.song_at(starts, {
                            start: (sizes[2 * i], sizes[2 * i + 1])
                            for i, start in enumerate(starts)}, lines)
                        # Not settled on some of the stretches alone while
                        # there is time: the right one may be still to come.
                        due = (song[0] - self.SONG_SETTLE_S if song
                               else max(starts) + skiptimes.SONG_MAX_S)
                        if None in sizes and not finished and self._position < due:
                            continue
                        del wanted[kind]
                        if song:
                            self._work.song_found.emit(kind, song[0], song[1], run)
                        else:
                            logs.info(f"song cuts: none near the {kind} filed at "
                                      + ", ".join(f"{s:.1f}" for s in starts))
                    if finished:
                        break
                    if wanted:
                        time.sleep(self.SONG_POLL_S)
            except Exception:
                logs.exception("song cuts: the check failed")

        self._spawn(worker)

    def _on_song_found(self, kind, start, end, run):
        if self._closing or run != self._skip_run:
            return
        rows = []
        for row in self._skips:
            if (row.get("type") == kind and float(row["start"]) < end
                    and start < float(row["end"])):
                # An ending keeps its own end: the preview after the song is
                # still a place to offer the next episode.
                last = max(end, float(row["end"])) if kind == skiptimes.ENDING else end
                row = dict(row, start=start, end=last, snapped="cuts")
            rows.append(row)
        self._skips = skiptimes._resolve_overlaps(
            sorted(rows, key=lambda r: float(r.get("start") or 0.0)))
        logs.info("skip offer: " + skiptimes.describe(self._skips))
        self._refresh_skip_button()

    def _listen_for_songs(self):
        """The songs no source has a time for, found by their sound from
        another episode of the season, and the ones with a time kept for the
        next - helpers/song_match has the why. Off the UI thread, for as long
        as this episode's file is still arriving."""
        if sub_sync is None or not self.episode:
            return
        run = self._skip_run
        entry, season, episode = dict(self.entry or {}), self.season, self.episode
        try:
            from windows import tracker
            imdb = tracker._entry_imdb_id(self.entry) or _imdb_of(self.entry)
        except Exception:
            imdb = _imdb_of(self.entry)

        def worker():
            try:
                from helpers import song_match
                session = song_match.Session(entry, imdb, season, episode)
                while not self._closing and run == self._skip_run and not session.done:
                    media = self._sync_media()
                    remote = sub_sync.is_remote(media)
                    playing = str(getattr(self, "_playing_path", "") or "")
                    for kind, start, end in session.step(
                            media, remote, bool(playing) and "://" not in playing,
                            float(self._duration or 0.0),
                            float(self._position or 0.0), list(self._skips)):
                        self._work.song_heard.emit(kind, start, end, run)
                    time.sleep(self.SONG_POLL_S)
            except Exception:
                logs.exception("song print: the check failed")

        self._spawn(worker)

    def _on_song_heard(self, kind, start, end, run):
        if self._closing or run != self._skip_run \
                or any(row.get("type") == kind for row in self._skips):
            return
        self._skips = skiptimes._resolve_overlaps(sorted(
            self._skips + [{"type": kind, "start": start, "end": end,
                            "source": "sound", "sources": ["sound"]}],
            key=lambda row: float(row.get("start") or 0.0)))
        logs.info("skip offer: " + skiptimes.describe(self._skips))
        self._refresh_skip_button()

    def _is_anime(self) -> bool:
        entry = self.entry or {}
        try:
            from helpers import anime_kind
            return bool(anime_kind.is_anime(entry, default=entry.get("type") == "Anime"))
        except Exception:
            return entry.get("type") == "Anime"

    # How long the check below waits for an arriving file's subtitle index.
    OPENING_LINES_WAIT_S = 45.0

    def _widen_short_opening(self, crowd):
        """An anime's short opening checked against the file's own subtitle
        lines, off the UI thread - skiptimes.whole_opening has the why."""
        row = next((r for r in self._skips if skiptimes.short_opening(r)
                    or (r.get("type") == skiptimes.OPENING
                        and r.get("source") != "chapters"
                        and len(r.get("sources") or []) < 2)), None)
        if row is None or sub_sync is None:
            return
        media = self._sync_media()
        if not media or not self._is_anime():
            return
        playing = str(getattr(self, "_playing_path", "") or "")
        finished = bool(playing) and "://" not in playing
        run, crowd = self._skip_run, [dict(c) for c in crowd]

        def worker():
            try:
                stop = time.monotonic() + self.OPENING_LINES_WAIT_S
                while True:
                    lines = sub_sync.reference_lines(media, finished=finished)
                    if lines or finished or sub_sync.is_remote(media) \
                            or time.monotonic() >= stop:
                        break
                    time.sleep(self.SUB_SYNC_POLL_S)
                    if self._closing or run != self._skip_run:
                        return
                wide = skiptimes.misfiled_opening(row, lines)
                if wide is row:
                    wide = skiptimes.whole_opening(row, crowd, lines)
                if wide is row and not skiptimes.short_opening(row):
                    logs.info("opening kept where it was filed: "
                              + skiptimes.describe([row])
                              + ("" if lines else " (no subtitle lines to check)"))
                elif wide is row:
                    logs.info("short opening kept: " + skiptimes.describe([row])
                              + ("" if lines else " (no subtitle lines to check)"))
                elif not self._closing and run == self._skip_run:
                    self._work.opening_widened.emit(row, wide, run)
            except Exception:
                logs.exception("short opening: the check failed")

        self._spawn(worker)

    def _check_chapter_times(self):
        """The release's marks held against its own scene cuts, off the UI
        thread - skiptimes.chapter_shift has the why."""
        starts = list(getattr(self, "_chapter_starts", None) or [])
        media = self._sync_media()
        if not self._skips or not media or sub_sync is None:
            return
        playing = str(getattr(self, "_playing_path", "") or "")
        finished = bool(playing) and "://" not in playing
        run = self._skip_run

        def worker():
            try:
                stop = time.monotonic() + self.OPENING_LINES_WAIT_S
                while True:
                    keys = sub_sync.keyframes(media)
                    if keys or finished or sub_sync.is_remote(media) \
                            or time.monotonic() >= stop:
                        break
                    time.sleep(self.SUB_SYNC_POLL_S)
                    if self._closing or run != self._skip_run:
                        return
                shift = skiptimes.chapter_shift(starts, keys)
                logs.info(f"chapter times: {len(starts)} marks against "
                          f"{len(keys)} keyframes, moved {shift:+.2f}s")
                if shift and not self._closing and run == self._skip_run:
                    self._work.chapters_shifted.emit(shift, run)
            except Exception:
                logs.exception("chapter times: the check failed")

        self._spawn(worker)

    def _on_chapters_shifted(self, shift, run):
        if self._closing or run != self._skip_run:
            return
        self._skips = [
            dict(row, start=max(0.0, float(row["start"]) + shift),
                 end=float(row["end"]) + shift, shifted=shift)
            if row.get("source") == "chapters" and not row.get("shifted")
            and row.get("snapped") != "cuts" else row
            for row in self._skips]
        logs.info("skip offer: " + skiptimes.describe(self._skips))
        self._refresh_skip_button()

    def _on_opening_widened(self, row, wide, run):
        if self._closing or run != self._skip_run or row not in self._skips:
            return
        self._skips = skiptimes._resolve_overlaps(sorted(
            [wide if r == row else r for r in self._skips],
            key=lambda r: float(r.get("start") or 0.0)))
        logs.info("skip offer: " + skiptimes.describe(self._skips))
        self._refresh_skip_button()

    def _current_skip(self):
        """What to offer at this instant, or None.

        An opening or a recap offers to jump past it. An ending - or the
        last minute of the file when no ending is known - offers the next
        episode instead, which is what anyone wants once the credits are
        rolling."""
        position = self._position
        for row in self._skips:
            # **A chapter marker claiming the opening starts at 0:00 is
            # not offered until the crowd answer is in.** The chapters
            # are read the instant the file loads and AniSkip answers a
            # second or two later, so the merge in `_on_skips` - which
            # already knows a near-zero chapter opening loses to a real
            # crowd interval - was being applied *after* the button had
            # been on screen. Measured over 18 real AniSkip openings,
            # none begins before 27.4s; a marker at zero is a cold open
            # or a title card carrying an opening-ish word, and the two
            # seconds it takes to find that out are exactly the seconds
            # the owner is looking at the screen.
            if (not self._skips_answered
                    and row.get("source") == "chapters"
                    and row.get("type") == skiptimes.OPENING
                    and float(row.get("start") or 0.0)
                    < CHAPTER_OPENING_MIN_START_S):
                continue
            if row["start"] <= position < row["end"] - 0.5:
                if row["type"] == skiptimes.ENDING:
                    if self._has_next_episode():
                        return ("next", "Next Episode", row["end"])
                    continue
                # **A recap is not an intro, and calling it one is the
                # owner's "in JJK s1ep3 the skip intro was appearing
                # from 0:00 while it is supposed to appear at 3:12".**
                # Measured live against AniSkip, Jujutsu Kaisen S01E03
                # (mal 40748) answers three intervals:
                #
                #     recap    0.50 ->   41.62
                #     op     191.73 ->  282.08     <- 3:11.7, the owner's 3:12
                #     ed    1274.66 -> 1364.96
                #
                # Both the recap and the op came back here as "Skip
                # Intro", so the button appeared over the cold open and
                # the *real* opening offer at 3:12 looked like the same
                # button never going away. The data was right the whole
                # time; the label was not. Naming the recap for what it
                # is keeps both offers and makes each one honest.
                if row["type"] == skiptimes.RECAP:
                    return ("seek", "Skip Recap", row["end"])
                return ("seek", "Skip Intro", row["end"])
        if (self._duration and self._has_next_episode()
                and position >= self._duration - NEXT_TAIL_S):
            return ("next", "Next Episode", self._duration)
        return None

    def _has_next_episode(self) -> bool:
        if not self.episode:
            return False
        try:
            if int(self.episode) + 1 <= self._season_episode_count(self.season):
                return True
            return self._next_season_start() is not None
        except Exception:
            return False

    def _known_season_end(self, season):
        """The last episode of `season` that is known to exist, or None
        when nothing but a guess is available: Cinemeta's aired list
        when it has landed, else latest_available when it names this
        very season (the episode being played always counts)."""
        season = int(season or 0)
        playing = int(getattr(self, "episode", 0) or 0) \
            if int(getattr(self, "season", 0) or 0) == season else 0
        aired = getattr(self, "_meta_aired", None)
        if aired:
            return max(int(aired.get(season) or 0), playing)
        la_season, la_episode = self._latest_available()
        if la_episode and int(la_season or 0) == season:
            return max(int(la_episode), playing)
        return None

    def _next_target(self):
        """(season, episode) Next would play - the episode after this one
        while the season has it, else the next season's first - or None
        when there is nothing to play next."""
        if not self.episode:
            return None
        end = self._known_season_end(self.season)
        if end is None:
            end = self._season_episode_count(self.season)
        if int(self.episode) + 1 <= end:
            return int(self.season or 1), int(self.episode) + 1
        return self._next_season_start()

    def _next_season_start(self, season=None):
        """(season + 1, 1) when the season after this one exists with at
        least one aired episode, else None.

        **The owner, 5 September 2026:** *"make the next ep button also
        shows on the last ep of the season and takes me to the next
        season's ep (if exists)"*. The "if exists" is the whole care
        here: _change_episode's own docstring records what stepping
        past a season's end used to do - the numbering fallback found
        the same episode number in season 1 and played that. So only
        Cinemeta's list (`_meta_aired`) can say a season exists, and
        before it has landed the one other honest sign is the tracker's
        `latest_available` naming a later season. A guess
        (DEFAULT_SEASON_EPISODES phantom rows) never crosses a season."""
        season = int((season if season is not None
                      else getattr(self, "season", 0)) or 0)
        if not season:
            return None
        aired = getattr(self, "_meta_aired", None)
        if aired:
            if int(aired.get(season + 1) or 0) >= 1:
                return (season + 1, 1)
            return None
        la_season, la_episode = self._latest_available()
        if la_episode and int(la_season or 0) > season:
            return (season + 1, 1)
        return None

    def _refresh_skip_button(self):
        """Show, hide or retitle the button for where playback now is.

        Called from every time-pos update, so it does as little as
        possible when nothing has changed - the offer is compared before
        anything is written to a widget."""
        if self._closing:
            return
        offer = self._current_skip()
        if offer == self._skip_offer:
            return
        self._skip_offer = offer
        if self._mpv_only_strip(only=("skip",)):
            # The skip offer is the one surface that shows itself with
            # the bars already down, so it survived the strip until it
            # was stopped here too - measured, 210x55 and layered, the
            # only non-video window left composed over the picture.
            return
        try:
            # Re-asserted at every offer change, not only in
            # _wake_controls: the button shows itself with the bars
            # hidden, and a native window that was never given its
            # alpha keeps whatever DWM last had for it.
            # No _set_window_alpha here any more: the button composes
            # its own per-pixel alpha (SkipOfferButton.compose), and the
            # SLWA mode would take it out of that one.
            if offer is None:
                self.skip_btn.hide()
                return
            # **Only the text and the place change while it is up.** The
            # raise, the alpha and the corner cut used to be redone on
            # every offer change, and `offer` carries `self._duration` -
            # which for a stream is still settling, so that was every
            # time-pos tick. Two things came out of it, both measured 22
            # August 2026: the button raised over an open panel and the
            # next pointer tick raised the panel back, a restacking
            # ping-pong right where the rows are (see _raise_native for
            # what a restack does to a press), and re-applying
            # SetLayeredWindowAttributes at that rate is what takes the
            # process down with an 0xC0000409 in a harness. The veil is
            # taken through self._veil now, which re-applies only when
            # the window handle itself has changed.
            was_hidden = not self.skip_btn.isVisible()
            self.skip_btn.setText(offer[1])
            self.skip_btn.set_kind(offer[0])
            self._place_skip_button()
            self.skip_btn.show()
            if was_hidden:
                _raise_native(self.skip_btn)
        except RuntimeError:
            pass        # torn down between the tick and here

    def _place_skip_button(self):
        rect = self.rect()
        width, height = SKIP_BUTTON_SIZE
        # Further in from the edge in a window than in full screen - the
        # owner, 2 October 2026: "move the buttons skip and next ep more
        # to the left while NOT in Fullscreen mode". Re-placed on every
        # layout, which a full screen toggle's resize runs.
        window = self.window()
        full = window is not None and window.isFullScreen()
        margin = SKIP_BUTTON_MARGIN if full else SKIP_BUTTON_MARGIN_WINDOWED
        # Above the controls bar whether or not it is showing, so the
        # button never moves while someone is aiming at it.
        self.skip_btn.setGeometry(
            rect.width() - width - margin,
            rect.height() - CONTROLS_HEIGHT - height - 12,
            width, height)

    def _take_skip_offer(self):
        offer, self._skip_offer = self._skip_offer, None
        if offer is None:
            return
        kind, _label, target = offer
        # The same guard a panel takes, and for the identical reason:
        # this press is the *button's*, and nothing else may read it as
        # a press on the picture. Subtracting the button in _over_video
        # covers the press-time decision, but not `_poll_mouse`'s
        # `pressed_since` fallback - that branch re-asks _over_video at
        # release time, and by then the hide below has taken the button
        # out of the way. Measured: _over_video at the button's own
        # centre answered True again the instant it was hidden.
        self._guard_click()
        try:
            self.skip_btn.hide()
        except RuntimeError:
            pass
        if kind == "next":
            self._change_episode(1)
        else:
            self._seek_absolute(float(target))

    # ---- layout ------------------------------------------------------
    def _bare_player_quiet(self):
        """Stop every player timer mpv does not need, and start the
        stall watchdog. Returns what it stopped, for the log.

        Called once playback is under way rather than at build time: the
        startup gauge and the loading guards have a job to do until the
        first frame lands, and killing them earlier would leave the
        diagnostic sitting on a black screen with nothing saying why."""
        stopped = []
        for name in BARE_PLAYER_TIMERS:
            timer = getattr(self, name, None)
            if timer is None:
                continue
            try:
                if timer.isActive():
                    stopped.append(name)
                timer.stop()
            except RuntimeError:
                pass
        panel = getattr(self, "_panel", None)
        panel_timer = getattr(panel, "stats_timer", None)
        if panel_timer is not None:
            try:
                panel_timer.stop()
                stopped.append("stats_timer")
            except RuntimeError:
                pass
        return stopped

    def _start_stall_watchdog(self):
        """Log Qt event-loop stalls while the video plays.

        A 16ms timer whose own work is one subtraction: if the loop is
        healthy it fires on time, and if Atomic blocks the gap is the
        block. Only stalls past the thresholds are written, so the log
        cannot become the thing that causes them."""
        self._stall_last = time.monotonic()
        self._stall_worst = 0.0
        timer = QTimer(self)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(16)
        timer.timeout.connect(self._stall_tick)
        timer.start()
        self._stall_timer = timer

    def _stall_tick(self):
        now = time.monotonic()
        gap = (now - self._stall_last) * 1000.0
        self._stall_last = now
        if gap > self._stall_worst:
            self._stall_worst = gap
        # 16ms is the tick itself; anything past 25 is a real stall.
        if gap < 25.0:
            return
        band = 40.0 if gap >= 40.0 else 25.0
        logs.info(f"[ATOMIC FRAME DEBUG] GUI stall {gap:.1f}ms (>{band:.0f}) | "
                  f"delayed={self._mpv_text('vo-delayed-frame-count', 'N/A')} "
                  f"mistimed={self._mpv_text('mistimed-frame-count', 'N/A')} "
                  f"jitter={self._mpv_text('vsync-jitter', 'N/A')} "
                  f"avsync={self._mpv_text('avsync', 'N/A')}")

    def _log_bare_player_state(self):
        """Everything the bare-player report asks for, once, from the
        live handle - and nothing invented: a property this build does
        not carry is written as N/A."""
        stopped = self._bare_player_quiet()
        self._start_stall_watchdog()
        try:
            hwnd = int(self.surface.winId())
        except (RuntimeError, AttributeError):
            hwnd = 0
        names = ("mpv-version", "current-vo", "hwdec", "hwdec-current",
                 "gpu-api", "gpu-context", "video-sync", "interpolation",
                 "estimated-vf-fps", "container-fps", "estimated-display-fps",
                 "vsync-ratio", "vsync-jitter", "frame-drop-count",
                 "decoder-frame-drop-count", "vo-delayed-frame-count",
                 "mistimed-frame-count", "avsync", "video-speed-correction",
                 "audio-speed-correction")
        state = " ".join(f"{n}={self._mpv_choice(n, 'N/A')}" for n in names)
        logs.info(f"[ATOMIC BARE] surfaceHWND={hwnd} timersStopped={stopped}")
        logs.info(f"[ATOMIC BARE] {state}")
        # HWND again after ten seconds - the report asks whether it moves.
        QTimer.singleShot(10_000, self._log_bare_player_hwnd)

    def _log_bare_player_hwnd(self):
        if self._closing:
            return
        try:
            hwnd = int(self.surface.winId())
        except (RuntimeError, AttributeError):
            hwnd = 0
        logs.info(f"[ATOMIC BARE] surfaceHWND after 10s={hwnd} "
                  f"worstGuiStall={getattr(self, '_stall_worst', 0.0):.1f}ms")

    def _mpv_only_strip(self, *, only=None) -> bool:
        """Hide the native surfaces this run suppresses.

        `only` names the layers the caller is about, and the answer is
        whether *all* of them are suppressed, so it can stop early. With
        no `only` the answer is simply whether the diagnostic is on.

        Hidden, not made transparent: these are native children composed
        by DWM in their own right, and alpha 0 leaves them in the frame.
        """
        if not MPV_ONLY:
            return False
        for layer, names in MPV_ONLY_LAYERS.items():
            if layer in MPV_ONLY_ALLOWED:
                continue                # asked for by name this run
            for name in names:
                widget = getattr(self, name, None)
                if widget is None:
                    continue
                try:
                    widget.hide()
                except RuntimeError:
                    pass                # already gone
        if only is None:
            return True
        return all(layer not in MPV_ONLY_ALLOWED for layer in only)

    def _layout_overlays(self):
        if self._mpv_only_strip(only=tuple(MPV_ONLY_LAYERS)):
            # The surface still has to be placed - it is the one thing
            # this mode keeps.
            try:
                self.surface.setGeometry(self.rect())
            except RuntimeError:
                pass
            return
        rect = self.rect()
        self.surface.setGeometry(rect)
        self.top_bar.setGeometry(0, 0, rect.width(), TOPBAR_HEIGHT)
        # The video's own drag strip matches the bar it stands in for
        # while the bar is hidden - see VideoSurface.drag_band.
        self.surface.drag_band = TOPBAR_HEIGHT
        self.controls.setGeometry(0, rect.height() - CONTROLS_HEIGHT,
                                  rect.width(), CONTROLS_HEIGHT)
        self._place_skip_button()
        # No masks on the two bars any more: the top bar is colour-keyed
        # (only its content exists) and the controls are a full-width
        # veil - neither has corners to round.
        # The title's elide cap follows the window's width.
        self._refresh_title_label()
        if self._episode_bar is not None:
            # Left edge (the owner's ask). The corners against the
            # window's own left edge stay square - rounding them would
            # notch the window frame rather than the bar.
            self._episode_bar.setGeometry(
                0, TOPBAR_HEIGHT, EPISODE_BAR_WIDTH,
                max(120, rect.height() - TOPBAR_HEIGHT - CONTROLS_HEIGHT))
            _round_overlay(self._episode_bar, square=("tl", "bl"))
        # The logo sits at the exact centre of the window (the owner's
        # ask), with the frameless status line just under it; when there
        # is no logo the words take the centre themselves. Placed whether
        # or not either is showing: _show_status calls this while the
        # label is still hidden precisely so it appears in place.
        width = min(680, max(320, rect.width() - 120))
        height = self.status.sizeHint().height() + 12
        # Much smaller than the old 46%-of-window treatment (the owner's
        # ask): a quarter of the width, capped at 300 - a loading mark
        # that pulses in the middle, not a poster.
        logo_width = max(160, min(int(rect.width() * 0.24), 300))
        logo_height = int(logo_width * 0.34)
        logo_y = int((rect.height() - logo_height) / 2)
        if self.backdrop.stalled():
            # Mid-playback stall: the backdrop window shrinks to a badge
            # around the logo so the frozen frame stays visible around
            # it (the owner's ask, 23 August 2026 - "keep the video with
            # ONLY logo loading"). Same centre as the full-frame logo,
            # so the mark does not jump between the two modes. This
            # branch is here rather than in _show_buffer_frame because
            # every later layout pass (a resize, _wake_controls bringing
            # the bars back) runs through this method and would
            # otherwise snap the badge back to full-window.
            pad_x, pad_y = 28, 18
            self.backdrop.setGeometry(
                int((rect.width() - logo_width) / 2) - pad_x,
                logo_y - pad_y,
                logo_width + 2 * pad_x, logo_height + 2 * pad_y)
            self.logo.setGeometry(pad_x, pad_y, logo_width, logo_height)
            # **Clipped to the logo, not to a rounded rectangle** - the
            # owner's ask, twice: "the loading icon still has a bg frame,
            # remove the frame just keep the loading icon!".
            #
            # There is no border and no stylesheet to delete. The frame is
            # this window: in stall mode it is a small native child filled
            # with theme.BG, masked to a 16px rounded rect and blended
            # whole by DWM (see _set_window_alpha), so what reads as a
            # bordered panel is the mask edge of that fill against the
            # video. It cannot simply paint nothing - `WS_EX_LAYERED` with
            # LWA_ALPHA blends the whole window, there is no per-pixel
            # alpha for a child window, and the colour-key route this file
            # used to take was abandoned because antialiased edges stopped
            # matching the key and rode every glyph as a halo (see
            # _hard_edge_font).
            #
            # So the window is clipped to the logo's own silhouette
            # instead. Only logo pixels remain, and the fill has nowhere
            # left to show. The mask is 1-bit, so the logo's edge is hard
            # rather than feathered - the honest cost of getting rid of
            # the box without a per-pixel surface.
            region = None
            try:
                region = self.logo.logo_region()
            except Exception:
                region = None
            if region is not None and not region.isEmpty():
                region.translate(pad_x, pad_y)
                self.backdrop.setMask(region)
            else:
                # No logo art for this title: the badge is all there is
                # to show, so it keeps its rounded frame.
                _round_overlay(self.backdrop, smooth=False)
        else:
            self.backdrop.setGeometry(rect)
            # Full-window again: drop the badge's rounded window region
            # or it keeps clipping the full-size frame to a small
            # rounded hole in the corner.
            self.backdrop.clearMask()
            self.logo.setGeometry(int((rect.width() - logo_width) / 2),
                                  logo_y, logo_width, logo_height)
        status_y = (logo_y + logo_height + 14 if self.logo.has_logo()
                    else int((rect.height() - height) / 2))
        self.status.setGeometry(int((rect.width() - width) / 2), status_y,
                                width, height)
        # Re-cut after every size change, or the veil keeps the corners
        # it was rounded with at the old geometry.
        _round_overlay(self.status)
        button = getattr(self, "_drm_button", None)
        if button is not None:
            size = button.sizeHint()
            self.status.adjustSize()
            button.setGeometry(int((rect.width() - size.width()) / 2),
                               int(rect.height() / 2) + 90,
                               size.width(), size.height())
        if self._panel is not None:
            width = min(getattr(self._panel, "panel_width", PANEL_WIDTH),
                        max(280, rect.width() - 60))
            # As tall as its content and no taller: the speed panel is a
            # value, a slider and a row of chips, and at the old fixed
            # height it was four-fifths empty (the owner's complaint).
            # Long lists still cap at PANEL_MAX_HEIGHT and scroll.
            wanted = (self._panel.body.sizeHint().height()
                      + self._panel.footer_layout.sizeHint().height() + 96)
            # **Grow-only while the panel stays open**, which is what
            # stops "the resolution and sources window goes too small
            # when I press 4K or 1080p". Drilling into one resolution
            # replaces a list of every release with a handful, and a
            # height taken from that content alone collapsed the box to
            # near the 150px floor - under the pointer, mid-read. Since
            # panels are refilled rather than rebuilt now
            # (OverlayPanel.reset), the same measurement could also land
            # while the body was momentarily empty, which is the floor
            # exactly. So a panel never shrinks during one opening; the
            # floor resets when a panel of a different kind opens, and
            # the cap and the scrolling are unchanged.
            floor = getattr(self._panel, "grown_height", 0)
            height = max(getattr(self._panel, "least_height", 150), floor,
                         min(PANEL_MAX_HEIGHT, wanted,
                             rect.height() - CONTROLS_HEIGHT - 80))
            height = min(height, rect.height() - CONTROLS_HEIGHT - 80)
            self._panel.grown_height = height
            self._panel.setGeometry(rect.width() - width - 24,
                                    rect.height() - CONTROLS_HEIGHT - height - 10,
                                    width, height)
            _round_overlay(self._panel)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_overlays()

    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parent().rect())
            return False
        if obj is getattr(self, "backdrop", None):
            # Only to follow the loading frame coming and going; the
            # backdrop's pointer events never woke the bars and still don't.
            if event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
                self._apply_pause_opacity()
            return False
        if event.type() in (QEvent.Type.Enter, QEvent.Type.MouseMove):
            self._wake_controls()
        return super().eventFilter(obj, event)

    # ---- keyboard ----------------------------------------------------
    # The keyboard's own transport keys. **Bound here rather than left to
    # Space alone** - the owner's ask, 24 August 2026: "make the pause and
    # resume and next and prev buttons in the keyboard work while in a
    # video player". Windows delivers a media key as WM_APPCOMMAND and Qt
    # turns it into one of these key codes, so it arrives like any other
    # key - but only at whatever has keyboard focus, which is what
    # _KeyRelay exists to fix.
    _MEDIA_PLAY_PAUSE = (Qt.Key.Key_MediaTogglePlayPause, Qt.Key.Key_MediaPlay,
                         Qt.Key.Key_MediaPause)

    # **Only a key this player acts on brings the chrome back.** The
    # owner's ask, 25 August 2026: "when I press any button on the
    # keyboard the ui in vid player appears - do not make it appear when
    # I press any btn e.g. raising the windows sound". Windows delivers
    # its own volume keys as Key_VolumeUp/Down/Mute to whatever has
    # focus, and the launcher and browser keys the same way, so "any
    # key" was never the right trigger. Escape is deliberately not in
    # here: it closes a panel, leaves full screen or leaves the player,
    # and none of those is a request to see the bars.
    _WAKING_KEYS = frozenset({
        Qt.Key.Key_Space, Qt.Key.Key_MediaTogglePlayPause, Qt.Key.Key_MediaPlay,
        Qt.Key.Key_MediaPause, Qt.Key.Key_MediaStop, Qt.Key.Key_MediaNext,
        Qt.Key.Key_MediaPrevious,
        Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
        Qt.Key.Key_F, Qt.Key.Key_F11, Qt.Key.Key_M, Qt.Key.Key_R,
    })

    def keyPressEvent(self, event):
        key = event.key()
        # **N and P only with Ctrl.** The owner, 15 December 2026: "do not
        # make P or N buttons do anything, keep only the Ctrl+P and Ctrl+N".
        # Alone they changed the episode - and one stray press loses the
        # place in this one - so alone they are nobody's key now, and do not
        # bring the bars up either.
        step = 0
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            step = {Qt.Key.Key_N: 1, Qt.Key.Key_P: -1}.get(key, 0)
        if step or key in self._WAKING_KEYS:
            self._wake_controls()
        if key == Qt.Key.Key_Space or key in self._MEDIA_PLAY_PAUSE:
            self.toggle_pause()
        elif key == Qt.Key.Key_MediaStop:
            # Stop pauses rather than closing the player: it sits next to
            # Next on most keyboards, and losing the episode to a
            # mis-hit is not a mistake worth allowing twice.
            if not self._paused:
                self.toggle_pause()
        elif step:
            self._change_episode(step)
        elif key == Qt.Key.Key_MediaNext:
            self._change_episode(1)
        elif key == Qt.Key.Key_MediaPrevious:
            self._change_episode(-1)
        elif key == Qt.Key.Key_Left:
            self._seek_relative(-SEEK_STEP_S)
        elif key == Qt.Key.Key_Right:
            self._seek_relative(SEEK_STEP_S)
        elif key == Qt.Key.Key_Up:
            self.volume_slider.setValue(min(VOLUME_MAX, self._volume + VOLUME_STEP))
        elif key == Qt.Key.Key_Down:
            self.volume_slider.setValue(max(0, self._volume - VOLUME_STEP))
        elif key in (Qt.Key.Key_F, Qt.Key.Key_F11):
            self.toggle_fullscreen()
            try:
                logs.info(f"player key: {'F11' if key == Qt.Key.Key_F11 else 'F'}"
                          f" -> full screen={self.window().isFullScreen()}")
            except Exception:
                pass
        elif key == Qt.Key.Key_M:
            self.toggle_mute()
        elif key == Qt.Key.Key_R and not event.modifiers():
            self.reload_source()
        elif key == Qt.Key.Key_Escape:
            # One thing at a time, innermost first - see go_back, which
            # Escape and mouse button 4 now share so the two cannot
            # drift into unwinding by different rules.
            self.go_back()
        else:
            super().keyPressEvent(event)

    def reload_source(self):
        """R: play this episode again from the *same* source, landing
        back where it was.

        The owner's ask, 28 August 2026, paired with R in the episode
        list - same key, same idea ("ask for this again"), on the two
        surfaces that can be stuck showing a stale answer. What it is
        for is a stream that has died mid-episode: a torrent whose peers
        have gone, a host that has dropped the connection. Picking the
        source again by hand from the panel is what people do instead,
        and it is three presses and a scroll to arrive at the row that
        is already selected.

        The same source, deliberately, not the next best one - "reload"
        answering with a different release would be a different feature
        and a surprising one. `_play_stream` on the held index is
        exactly what the Sources panel does when that row is chosen, so
        this reuses the whole path (including `_needs_preparing`, which
        re-hands a torrent to the engine rather than trusting a url that
        has already proved it can go stale).

        The resume point is read the way `_resume_target` reads it -
        only while a picture is actually up, since mid-startup
        `_position` is a leftover from the last thing played."""
        if self.handle is None or not self._streams:
            return
        if not (0 <= self._stream_index < len(self._streams)):
            return
        at = (None if self._awaiting_first_frame
              else float(self._position or 0.0) or None)
        # **Point the swarm at where this is going to resume, now.** The
        # owner, 4 September 2026: "the player still hang when refresh".
        # Measured pressing R at 7:47 into an episode: the picture froze
        # for **4.8s**, played, then froze **another 4s**, and the log
        # said `seat: no picture at the seat in 12s; reopening from the
        # head`. The engine was still fetching around the *old* position
        # while mpv had already been told to open at the new one, so the
        # first seconds of a reload were spent on bytes nobody was going
        # to watch - the same shape as the long-seek stall that
        # _prime_engine_for was written for, and this is that same pair
        # (set_start_seconds + arm_start_band) called on the same
        # machinery. A direct URL has no engine and this is a no-op.
        if at:
            self._prime_engine_for(at)
        # **The wait starts here, not when mpv is finally handed a url.**
        # The owner, 4 September 2026: "the player still hangs when
        # reloading, in Qt before it was perfect!". Photographed on the
        # frozen build that day: pressing R froze the picture on its last
        # frame for **three seconds** with nothing on screen saying
        # anything - frames at 1.62s and 3.16s are pixel-identical
        # video - and then playback resumed at the right place. The
        # clock and the seat are correct now; what is missing is any
        # sign that the app is working.
        #
        # `_show_loading_soon` arms LOADING_FLASH_GUARD_MS and
        # `_pending_loading_show` then returns early on `not
        # self._awaiting_first_frame` - and 350ms after R the reload is
        # still *preparing* the source, so that flag is still False from
        # the episode that is playing. The frame was therefore skipped
        # every time and nothing re-armed it once _load_into_mpv finally
        # set the flag. `_show_backdrop`'s own guard reads the same two
        # values and would have refused for the same reason.
        #
        # Declaring the wait at the press is also simply true: from the
        # moment R is pressed the player is waiting for the first frame
        # of a source it is re-opening. `at` is read above, so the
        # resume point is already in hand.
        self._awaiting_first_frame = True
        self._show_loading_soon("Reloading the source...")
        self._play_stream(self._stream_index, resume_at=at)

    # ---- back / forward ----------------------------------------------
    # The two side buttons of the mouse, in the player. They already
    # worked over the player's own bars - main._MouseNavFilter is
    # installed on the application - but not over the picture itself,
    # which is the great majority of the surface: mpv renders into a
    # native child window and Qt is never told about a press there. So
    # the buttons are polled alongside the left one (see _poll_mouse),
    # and only over the video, so a press on a Qt surface is handled
    # once by the filter rather than twice.
    def go_back(self):
        """One layer out, innermost first: a panel, then the episode
        bar, then full screen, then the player itself.

        Closing the whole page because a subtitle list was open is the
        kind of Back that makes people stop pressing it. Escape does
        exactly this too."""
        if self._panel is not None:
            self._close_panel()
            # A sources/subtitles panel is built by the button that owns
            # it, from state that button holds; nothing here could put
            # one back, so forward is deliberately given nothing rather
            # than something approximate.
            self._side_back = None
            return
        if self._episode_bar is not None and self._episode_bar.isVisible():
            self.toggle_episode_bar()
            self._side_back = "episodes"
            return
        if self._window is not None and self._window.isFullScreen():
            self.toggle_fullscreen()
            self._side_back = "fullscreen"
            return
        self.close_player()

    def go_forward(self):
        """Undo the last go_back step, where that step can be undone.

        Only ever the step immediately before it, and only once - a
        player has no history to walk, so anything more would be
        inventing a destination. With nothing to put back it does
        nothing, which is the honest answer and not a missed press."""
        step, self._side_back = self._side_back, None
        if step == "episodes":
            if self._episode_bar is not None and not self._episode_bar.isVisible():
                self.toggle_episode_bar()
        elif step == "fullscreen":
            if self._window is not None and not self._window.isFullScreen():
                self.toggle_fullscreen()

    def _poll_side_buttons(self, position):
        """Act on a press of mouse 4 or 5 that landed on the video.

        Edge-detected off GetAsyncKeyState's held bit, exactly like the
        left button above. The 0x0001 "pressed since last asked" bit is
        deliberately *not* read here: unlike a play/pause toggle, a
        missed sub-40ms side click costs one press, while a doubled one
        would close the player - and that bit is also set by a press
        Qt has already handled on a bar, which would be the double."""
        for vk, action in ((_VK_XBUTTON1, self.go_back),
                           (_VK_XBUTTON2, self.go_forward)):
            try:
                down = bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
            except Exception:
                return
            was_down = self._side_down.get(vk, False)
            self._side_down[vk] = down
            if down and not was_down and self._is_active() and self._over_video(position):
                action()
                return

    # ---- teardown ----------------------------------------------------
    def close_player(self):
        if self._closing:
            return
        self._closing = True
        relay = getattr(self, "_key_relay", None)
        app = QApplication.instance()
        if relay is not None and app is not None:
            app.removeEventFilter(relay)
        # **The moment he stopped, not the last five-second tick.** This
        # called _save_position, which returns at once when `_closing` is
        # set - and it was set three lines up, so the save at the stop has
        # never run. See the measurement in .claude/rules/integrations.md,
        # "A resume opens at the seat".
        self._store_position()
        self._idle_timer.stop()
        self._pointer_timer.stop()
        self._mouse_timer.stop()
        self._save_timer.stop()
        self._loading_delay.stop()
        if self._seek_preview is not None:
            self._seek_preview.close()
        self._close_panel()
        # A sticky subtitle toast outlives this page otherwise - it is
        # parented to the window, and nothing would ever finish it. The
        # same is true of the "Loading Source..." / "Skipping To..." one.
        self._drop_sub_toast()
        self._finish_working()
        # Cursor first: the surface is about to go away, and a widget
        # that dies holding the blank cursor leaves Windows painting it
        # over whatever comes next.
        self.surface.unsetCursor()
        handle, self.handle = self.handle, None
        video_backend.shutdown(handle)
        # **The swarm goes with the player.** Nothing released the
        # torrent that had just been watched, so it kept downloading and
        # announcing for the rest of the run - a session of six episodes
        # ended with six swarms competing for the connection with
        # whatever was playing next. A torrent a download is using is
        # pinned and survives this (torrent_engine.pin).
        self._release_streams()
        if self._temp_dir:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None
        parent = self.parent()
        if parent is not None:
            parent.removeEventFilter(self)
        if self.on_close is not None:
            self.on_close()
        self.closed.emit()
        self.hide()
        # **Leaving the player navigates nowhere.** It is an overlay over
        # the central widget, not a page in the stack, so whatever it was
        # opened over is still built, still scrolled where it was, and
        # revealing it is both correct and free - the rule `reader.leave`
        # already follows, and what this page's own `open_player`
        # docstring promises ("coming back out of the player should land
        # exactly where it was entered from").
        #
        # It used to navigate to Home here, which is the owner's report of
        # 23 August 2026: "when I play an ep then press the back btn and
        # in the ep list page press the back btn it takes me to home page,
        # and I want it to take me to the last page i was in before
        # entering the ep list page". The details page is *also* an
        # overlay, so that navigation ran underneath a details page still
        # on screen - silently swapping the tracker page beneath it for
        # Home (and deleteLater-ing it), so the next Back on the episode
        # list uncovered Home. Landing on Home was an earlier ask, since
        # reversed for the reader for exactly the same reason.
        window = self.window()

        def land():
            try:
                # Focus what is actually on top. The details page the
                # player was opened from is still covering the pages, and
                # focusing the page underneath it would take the keyboard
                # away from the episode list the user is now looking at -
                # including the Esc that closes it.
                overlay = None
                top = getattr(window, "_top_overlay", None)
                if callable(top):
                    overlay = top()
                target = overlay if overlay is not None else getattr(
                    window, "_current_page", None)
                if target is not None:
                    target.setFocus()
            except RuntimeError:
                pass        # the window went away first - app shutdown
            except Exception:
                logs.exception("player could not hand focus back")

        QTimer.singleShot(0, land)
        self.deleteLater()

    def hideEvent(self, event):
        """Take the composed bars down with the page.

        `hide()` is not enough on its own for them - they are layered
        child windows and DWM goes on presenting the bitmap it holds,
        which is how the player's seek bar stayed painted over Home for
        1.1 seconds after the episode ended (measured off his recording;
        player_top_bar_live_patch.drop_composition has the frames).
        Here rather than in `close_player` alone so that every route out
        - Escape, the back button, the window closing, another player
        opening over this one - is covered by one line."""
        try:
            from helpers import player_top_bar_live_patch as live_bar
            live_bar.drop_composition(self)
        except Exception:
            pass            # never let a teardown detail block a close
        super().hideEvent(event)

    def closeEvent(self, event):
        self.close_player()
        super().closeEvent(event)


# ---------------------------------------------------------------------


def open_player(window, entry, season=None, episode=None, streams=None):
    """Put the player over `window` and return it.

    This is the whole wiring surface. A caller (a tracker card's Play, a
    Home item) needs this one call and nothing else - the page parents
    itself, sizes itself, follows the window's resizes, and puts things
    back when it closes.

    Parented to the central widget rather than to main.py's page
    container so it covers the sidebar too (see PlayerPage's docstring),
    and the previous page is left alone underneath rather than being
    torn down: coming back out of the player should land exactly where
    it was entered from, and rebuilding a tracker page costs a full
    reload of its covers."""
    # The whole window, not the row under the bar - see
    # main.player_host for why the player is the one overlay that
    # covers the app's own chrome.
    # The whole window, the app's own bar included - see
    # main.immersive_host. This surface is the content, not a page
    # showing it, and it carries its own bar and its own way out.
    host = (window.immersive_host() if hasattr(window, "immersive_host")
            else (window.centralWidget() if hasattr(window, "centralWidget")
                  else window))
    # Once per open, and cheap: the file is a couple of dozen records and
    # it is only rewritten when there is actually something to drop.
    forget_untethered_resume()
    # Before the page is built, for the play that did not come through a
    # details page (Home's continue ring): _start creates the handle in
    # __init__, and mpv_proxy.start joins a prewarm that is still
    # connecting rather than spawning beside it (review, 3 September
    # 2026: the first play of a session paid the spawn on the UI thread).
    try:
        from helpers import mpv_proxy
        mpv_proxy.prewarm()
    except Exception:
        pass
    # History is written on *open*, not only when the watched threshold
    # is crossed: the owner played things and found Watch History empty,
    # because the only writer was _check_watched at 90% of the runtime.
    # Opening it is the thing History is meant to remember.
    try:
        from helpers import history
        from windows.tracker import format_episode_progress
        shown = (format_episode_progress(int(season or 0), int(episode))
                 if episode else None)
        history.touch(entry, progress=shown)
        # Playing is what moves a saved title off Plan to Watch (the
        # owner, 11 December 2026) - helpers/auto_complete.note_started.
        from helpers import auto_complete
        auto_complete.note_started(entry)
        # The tick, only for an episode actually named - a film has no
        # episode to tick and is remembered by the touch above.
        #
        # Off in this app: helpers/player_watch_threshold_patch turns
        # MARK_WATCHED_ON_OPEN off at startup, because opening an
        # episode is not watching it - the mark is written when the
        # playhead passes WATCHED_FRACTION. The flag is what that patch
        # sets instead of carrying its own copy of this function; see
        # the note there.
        if episode and MARK_WATCHED_ON_OPEN:
            history.set_watched(entry, history.episode_key(season, episode),
                                True)
    except Exception:
        logs.exception("could not record the watch history")

    existing = getattr(window, "_player_page", None)
    if existing is not None:
        try:
            existing.close_player()
        except RuntimeError:
            pass

    def on_close():
        window._player_page = None

    try:
        page = PlayerPage(host, entry, season=season, episode=episode,
                          streams=streams, on_close=on_close)
    except Exception:
        # A constructor that raises has already called QWidget.__init__
        # with `host` as parent, so a half-built page is left alive under
        # the central widget with none of its fields - and every later
        # resize walks into it (31 "no attribute 'surface'" errors in
        # the owner's log, 24 August 2026, one per failed open). Take
        # them down before the error goes back to the caller.
        for stray in host.findChildren(PlayerPage):
            if not hasattr(stray, "surface"):
                try:
                    stray.hide()
                    stray.setParent(None)
                    stray.deleteLater()
                except RuntimeError:
                    pass
        raise
    window._player_page = page
    page.setGeometry(host.rect())
    page.show()
    # **The loading frame, in this call, before anything else moves.**
    # The page is a native window (PlayerPage.__init__ carries the
    # measurement), so showing it only creates and maps an HWND with no
    # pixels of its own: until Qt's next flush the app underneath shows
    # through it. This composes the backdrop and logo, paints them
    # synchronously and then lets the bars up - so what the exposed
    # milliseconds can show is the page he pressed on and nothing else.
    page.reveal_loading_frame()
    page.raise_()
    freeze_covered(page)   # see widgets._CoveredFreeze
    # **And the web pages go down.** mpv renders into a native child
    # window and so does every WebView2 page; on Windows a native child
    # paints above its non-native siblings, and two native children are
    # ordered between themselves - so the Home page underneath went on
    # drawing over the video. The owner photographed it: his player's own
    # bar and seek bar around a full copy of Home, with the episode
    # playing behind it.
    #
    # The details page and the reader already register (see
    # windows/web_pages.overlay_opened); the player never did, which is
    # the whole of the bug. Registering here rather than in PlayerPage
    # keeps it beside the raise_() it belongs with.
    try:
        from windows import web_pages
        web_pages.overlay_opened(page)
    except Exception:
        logs.exception("Could not put the web pages down for the player")
    page.setFocus()
    # **And the keyboard itself.** setFocus above is Qt's own idea of
    # focus; the page this player opened over is a WebView2, a native
    # child window holding the real Win32 focus, and Qt cannot move
    # that. So every key pressed here went on reaching Edge - which
    # answers F11 with Chromium's own full screen (nothing, embedded)
    # and Ctrl+F with its find bar. The owner, 11 September 2026: "make
    # the F11 works in the vid player and the reader". Measured on the
    # source tree: with the key posted straight to the Qt window the
    # player's own handler takes F11 and the window goes full screen and
    # back, so the handling was never the problem - the routing was.
    try:
        from helpers import webview2_host
        webview2_host.keyboard_to_qt(page)
    except Exception:
        logs.exception("The player could not take the keyboard")
    return page
