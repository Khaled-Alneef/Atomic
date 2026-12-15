"""Subtitle lines that scroll across the screen, drawn at the screen's rate.

His report, 15 December 2026, on Marriagetoxin 06 at 9:03-9:06 with the English
track inside the file: "even the translation movement is unsmooth, it seems to
be jumping and overlapping" - and the same in VLC. Those lines are
`{\\move(635,40,-548,40)}`: 1,183 units of a 640-wide script in 3.65s, about
1,300 pixels a second on his 2560 panel. mpv draws subtitles into the video's
own frames, so at 23.976fps the text stood still for 42ms and then jumped 54
pixels, which the eye following it sees as two or three copies. Filmed off the
screen at every refresh (1920 wide, a bare `\\move`):

    as it was                              24 positions a second, 41px apart
    video-sync=display-resample            the same
    interpolation=yes, tscale=oversample   the same
    a frame for every refresh (below)     164 a second on a 165Hz screen, 6px

So while such a line is up the picture's frames are repeated to the display's
rate (`vf fps=`): the same pictures, unblended, each held as long as before,
and a subtitle position for every refresh. Cost on that file: GPU 4% -> 7%,
CPU 17% -> 22% of a core.

**Only while a line scrolls, never for the whole episode.** Fansub signs are
timed to the video's frames, with starts set half a frame early; on frames of
their own they would show before the picture they belong to. And a sign that
moves *with* the picture must step with it. So only a line whose path starts or
ends off the frame counts, with no drawing, clip, font or angle of its own in
it - those are masks and signs (Marriagetoxin 03's "Pretty earrings", which
pans up with the picture in Georgia, against 13 of 13 real ones in 04). Turning it on showed no skipped or held frame in 18 switches filmed;
turning it off skips one video frame, which falls where the line ends."""

import re

LABEL = "atomicscroll"
# A screen no faster than this over the video has nothing to add.
MIN_GAIN = 1.2

_MOVE = re.compile(r"\\move\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,"
                   r"\s*([-\d.]+)")
_SIGN = re.compile(r"\\p[1-9]|\\i?clip\(|\\fn|\\fr[xyz]?[-\d]|\\fa[xy]")
_RES = re.compile(r"^\s*PlayRes([XY])\s*:\s*(\d+)", re.MULTILINE | re.IGNORECASE)
# How near the frame's edge still counts as off it: the line at 9:03 enters at
# x=635 of 640.
EDGE = 0.02


def play_res(header):
    """(width, height) of the script's own coordinates. libass' defaults for
    a script that names neither, 4:3 from the one it does name."""
    found = {axis.upper(): int(value) for axis, value in _RES.findall(header or "")}
    width, height = found.get("X", 0), found.get("Y", 0)
    if not width and not height:
        return 384, 288
    return width or height * 4 // 3, height or width * 3 // 4


def scrolls(lines, header=""):
    """Whether any of these ASS lines (mpv's `sub-text/ass-full`) comes from
    or goes off the frame's edge."""
    if not lines or "\\move(" not in lines:
        return False
    width, height = play_res(header)

    def off(x, y):
        return (x <= width * EDGE or x >= width * (1 - EDGE)
                or y <= height * EDGE or y >= height * (1 - EDGE))

    for line in str(lines).split("\n"):
        if _SIGN.search(line):
            continue
        for found in _MOVE.finditer(line):
            try:
                x1, y1, x2, y2 = (float(v) for v in found.groups())
            except ValueError:
                continue
            if (x1, y1) != (x2, y2) and (off(x1, y1) or off(x2, y2)):
                return True
    return False


def frame_rate(display_fps, video_fps, speed=1.0):
    """The rate to repeat the video's frames to, or None for no gain."""
    if not display_fps or display_fps <= 0:
        return None
    rate = display_fps / max(0.1, speed or 1.0)
    if video_fps and rate < video_fps * MIN_GAIN:
        return None
    return round(rate, 3)
