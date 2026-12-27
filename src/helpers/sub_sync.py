"""Line an outside subtitle up with the video it is laid over.

**His report, 17 November 2026: "the episode I am in now seems to be not
loading the subtitles correctly ... I mean the Arabic".** Silicon Valley
S04E08, the MAX WEB-DL (TURG) release, with the Arabic OpenSubtitles row
he picked: the text was clean UTF-8 and the right episode, and every
line came up **50.2 seconds late**. Measured against the English SDH
track muxed into the same file: 139 of 537 lines start within 0.35s of
an English line as loaded, 490 of 537 do at a shift of -50.2s, and the
first and second halves of the episode each give the same -50.2s. The
other two Arabic files for that episode measured -46.2s (MOROSE WEBRip)
and no single shift at all (OSN WEBRip: 141 of 448 at its best - a
different cut). Nothing in the app compared a subtitle with the file it
was going to cover, so nothing could notice.

The reference is the file's own text tracks: every track in one file is
timed to that file, whatever its language, so their line starts are the
video's clock. mkv_subs.cue_starts reads them off the Cues index in
milliseconds (21ms, eight tracks, on the file above) while the episode
is still downloading.

What this does *not* do, so nobody assumes it: a subtitle cut against a
different frame rate (a steady drift, not a shift) and a different edit
(the OSN case) are both rejected rather than half-fixed, and a source
with no text track of its own has nothing to measure against.

**Debrid links and MP4s, 13 December 2026.** His ask: an Arabic subtitle
from OpenSubtitles, SubDL or anywhere, picked where the file has no
Arabic of its own, has its Delay set from the English or any other
embedded track. That was this module - for a Matroska file on this
disk. His log of 11-13 December: 29 outside subtitles loaded, 4
measured, 18 skipped as "no file on this disk" (the race had played a
debrid link) and 7 as "no text track indexed" (among them a RARBG .mp4,
whose English is a mov_text track). A link is now read where it is
(helpers/remote_file: the head and the Cues, a few ranged GETs) and an
MP4's text tracks are read off its sample tables (helpers/mp4_subs).
"""

import bisect
import collections
import os
import re

from helpers import logs, mkv_subs, mp4_subs, remote_file
from helpers.ui_first import ui_first

# How far apart the two clocks may be. A recap or a distributor's logo
# runs 5-90s; 300s leaves room for a cold open as well.
SEARCH_S = 300.0
# Histogram bins, and how close a line must start to a reference line to
# count as the same line. 0.35s: the three files above measured a median
# residual under 0.1s at their best shift, and a 0.35s window catches a
# re-timed line without letting a neighbour in (lines here are 2-4s
# apart).
BIN_S = 0.1
TOLERANCE_S = 0.35
# What a shift needs before it is applied. The good file above: 490 of
# 537 (91%). The different cut: 31% at its best shift. Half sits well
# clear of both, and 20 lines is enough that a coincidence cannot reach
# it (with lines ~3s apart a random shift lines up roughly one in four).
MIN_MATCHES = 20
MIN_SHARE = 0.5
# The best shift must stand out: the runner-up more than 2s away may
# score at most this share of it.
RUNNER_UP_SHARE = 0.6
# A shift this small is the subtitle being right already.
NEGLIGIBLE_S = 0.15


def _nearest(sorted_values, value):
    index = bisect.bisect_left(sorted_values, value)
    best = None
    for candidate in sorted_values[max(0, index - 1):index + 1]:
        if best is None or abs(candidate - value) < abs(best - value):
            best = candidate
    return best


def best_shift(starts, reference):
    """The shift to add to `starts` so they land on `reference`.

    `{shift, matched, candidates, share, runner_up}`, or None when
    either list is empty. Every number is reported so the caller can
    log why a shift was or was not taken."""
    starts = sorted(float(s) for s in starts or ())
    reference = sorted(float(r) for r in reference or ())
    if not starts or not reference:
        return None
    hist = collections.Counter()
    for start in starts:
        low = bisect.bisect_left(reference, start - SEARCH_S)
        high = bisect.bisect_right(reference, start + SEARCH_S)
        for ref in reference[low:high]:
            hist[round((ref - start) / BIN_S)] += 1
    if not hist:
        return None
    reach = max(1, round(TOLERANCE_S / BIN_S))
    scores = {}
    for bin_index in hist:
        for near in range(bin_index - reach, bin_index + reach + 1):
            if near not in scores:
                scores[near] = sum(hist.get(k, 0) for k in range(near - reach,
                                                                  near + reach + 1))
    best_bin = max(scores, key=lambda b: (scores[b], -abs(b)))
    far = round(2.0 / BIN_S)
    runner = max((score for b, score in scores.items()
                  if abs(b - best_bin) > far), default=0)
    shift = best_bin * BIN_S

    def count(at):
        residuals, candidates = [], 0
        first, last = reference[0] - 1.0, reference[-1] + 1.0
        for start in starts:
            moved = start + at
            if not first <= moved <= last:
                continue        # the reference does not reach this far
            candidates += 1
            near = _nearest(reference, moved)
            if near is not None and abs(near - moved) <= TOLERANCE_S:
                residuals.append(near - moved)
        return residuals, candidates

    residuals, candidates = count(shift)
    if residuals:
        # The bin is a tenth of a second wide; the median residual is
        # where inside it the lines actually sit.
        residuals.sort()
        shift += residuals[len(residuals) // 2]
        residuals, candidates = count(shift)
    matched = len(residuals)
    return {"shift": round(shift, 2), "matched": matched,
            "candidates": candidates,
            "share": (matched / candidates) if candidates else 0.0,
            "runner_up": (runner / scores[best_bin]) if scores[best_bin] else 1.0}


# **One delay cannot fit a subtitle cut for another version** (13
# December 2026). Two of his cases, measured:
#
#   * Family Guy S13E08, the Arabic row he had set +4.0s on by hand,
#     against the CtrlHD file's English: +0.6s to 7:30, +1.8s to 13:50,
#     +3.8s to the end. An HDTV rip loses a moment at every ad break and
#     a web file does not, so the gap steps at each one. His +4.0 was
#     right for the last third and 3.4s early for the first seven minutes.
#   * The Hobbit: The Desolation of Smaug, his EXTENDED BONE release: of
#     58 Arabic rows, 14 are timed for the extended cut and the rest for
#     the theatrical one, which the extended cut lengthens by ~25 minutes
#     of added scenes. Four independent theatrical rows split at the same
#     places: +109s, +369s, +506s, +820s ... +1514s by 93 minutes.
#
# **Overlap, not coincident starts.** The Hobbit's Arabic rows are timed
# loosely - their lines start -0.7..+0.9s around the English ones where
# they are in step, and the English is split into different lines - so a
# test that counts a line only when its start lands within 0.35s of an
# English start scored every row 17-35% at every shift, the right one
# included. What is scored instead is how much of each line's time on
# screen is covered by English lines on screen (_line_score; the English
# ends come from the index's CueDuration, mkv_subs.cue_lines). On the same
# rows: the extended-cut rows 67-84% at their shift, the theatrical rows
# 33-47% at any single shift, chance (a far-off shift) 32-41%.
#
# **One direction.** A version that adds scenes only ever pushes the
# lines later, one that cuts them only earlier, and the ad-break case is
# the same. Left free, the aligner overfit - 74-78% "aligned" on theatrical
# rows with jumps of +1225s then -1470s, because a line always overlaps
# something somewhere. So a part may only move the lines further in one
# direction than the part before (tried both ways, the better kept):
# then the theatrical rows came out 68-73% in 8-10 parts that agree with
# each other, while a different film's Arabic reached 55% and a shuffled
# copy 53% - the margin ALIGN_OVER_CHANCE and ALIGN_MIN keep.
CANDIDATE_WINDOW = 12
CANDIDATE_HOP = 6
CANDIDATE_TOP = 3
CANDIDATE_KEEP = 0.5
CANDIDATE_MERGE_S = 0.3
SWITCH_PENALTY = 2.0
PART_MIN_LINES = 6
MAX_PARTS = 40
FINE_SPAN_S = 0.6
FINE_STEP_S = 0.02


class _Lines:
    """A reference's lines as merged on-screen intervals, for overlap."""

    def __init__(self, lines):
        merged = []
        for start, end in sorted((s, e) for s, e in lines if e > s):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        self.spans = merged
        self.begins = [span[0] for span in merged]
        self.starts = sorted(s for s, e in lines)

    def overlap(self, start, end):
        spans = self.spans
        index = max(0, bisect.bisect_right(self.begins, start) - 1)
        total = 0.0
        while index < len(spans) and spans[index][0] < end:
            total += max(0.0, min(end, spans[index][1]) - max(start, spans[index][0]))
            index += 1
        return total


# A line's score at a shift: half how much of its time on screen the
# reference covers, half whether its start lands within START_HIT_S of a
# reference start. Overlap alone could not see Family Guy's 1-2s ad-break
# steps (its long lines cover 95% even 2s off, chance 53-59%), starts alone
# could not see the Hobbit's loosely timed rows; together they see both.
START_HIT_S = 0.5
# And the test an answer must pass: the share of lines whose start lands
# within AGREE_TOL_S of a reference start, against the same at a few
# offsets far from the answer. Measured 13 December 2026: right answers
# 77-87% against 32-43% (the Hobbit rows, split or single); a different
# film, a wrong episode or a shuffled copy at most 10 points above.
AGREE_TOL_S = 0.75
AGREE_MIN = 0.6
AGREE_OVER_CHANCE = 0.3
AGREE_GAIN = 0.08
CHANCE_SHIFTS = (-37.0, -23.0, 29.0, 41.0, 53.0)
# A subtitle must run at least this share of the reference's length: a
# 32-line trailer file scored "synced" against a film before this.
MIN_SPAN_SHARE = 0.4


def _start_hit(reference, start, tol=START_HIT_S):
    starts = reference.starts
    index = bisect.bisect_left(starts, start)
    return any(0 <= i < len(starts) and abs(starts[i] - start) <= tol
               for i in (index - 1, index))


def _line_score(reference, start, end, shift):
    covered = reference.overlap(start + shift, end + shift) / (end - start)
    return 0.5 * covered + 0.5 * _start_hit(reference, start + shift)


def _score(lines, reference, shift):
    return sum(_line_score(reference, s, e, shift) for s, e in lines) / len(lines)


def agreement(lines, reference, parts, extra=0.0):
    """Share of lines, moved by their part's shift (+ `extra`), whose start
    lands within AGREE_TOL_S of a reference start - among the lines that
    land inside the reference at all."""
    first, last = reference.starts[0] - 1.0, reference.starts[-1] + 1.0
    hits = counted = 0
    for start, _end in lines:
        moved = start + shift_at(parts, start) + extra
        if first <= moved <= last:
            counted += 1
            hits += _start_hit(reference, moved, AGREE_TOL_S)
    return hits / counted if counted else 0.0


def judged(lines, reference, parts):
    """(agreement, chance) for an answer."""
    real = agreement(lines, reference, parts)
    far = sorted(agreement(lines, reference, parts, x) for x in CHANCE_SHIFTS)
    return real, far[len(far) // 2]


def _fine(lines, reference, shift, span=FINE_SPAN_S, step=FINE_STEP_S):
    steps = int(round(span / step))
    return max((shift + k * step for k in range(-steps, steps + 1)),
               key=lambda x: _score(lines, reference, x))


def _peaks(lines, reference, reach, top):
    """The `top` start-to-start differences most lines share."""
    hist = collections.Counter()
    for start, _end in lines:
        low = bisect.bisect_left(reference.starts, start - reach)
        high = bisect.bisect_right(reference.starts, start + reach)
        for ref in reference.starts[low:high]:
            hist[round((ref - start) * 2)] += 1
    return [b / 2 for b, _ in hist.most_common(top)]


# **The fine search runs on the best few peaks of the whole file, not on
# eight peaks of every track** (15 December 2026). A multi-language release
# carries a track per language - 8 on his [Trix] MARRIAGETOXIN 03, 23 on
# VARYG's MULTi - and each paid the full search (63 scores a peak): 1.15s of
# Python for one pick, which is what his Subtitles window froze behind. Every
# (track, peak) is scored at three points first, the half-second bin and a
# quarter either side, and only FINE_PEAKS of them go on. Checked against the
# old search over every cached file and distinct subtitle on his disk, 408
# pairs: the same track and shift on all 408, in 24% of the time (four peaks
# gave 405, three points dropped to one gave 390).
PEAKS_PER_TRACK = 8
FINE_PEAKS = 8
COARSE_OFFSETS = (-0.25, 0.0, 0.25)


def single(lines, references, reach=SEARCH_S):
    """(track, reference, shift, score): the one shift that covers the most,
    over every `(track, _Lines)` in `references`. None with nothing to try."""
    tries = []
    for track, reference in references:
        for peak in _peaks(lines, reference, reach, PEAKS_PER_TRACK):
            tries.append((max(_score(lines, reference, peak + off)
                              for off in COARSE_OFFSETS),
                          track, reference, peak))
    tries.sort(key=lambda found: -found[0])
    best = None
    for _coarse, track, reference, peak in tries[:FINE_PEAKS]:
        shift = _fine(lines, reference, peak, span=1.0, step=0.05)
        shift = _fine(lines, reference, shift, span=0.1, step=0.01)
        score = _score(lines, reference, shift)
        if best is None or score > best[3]:
            best = (track, reference, round(shift, 2), score)
    return best


# **A cut never changes the order of the lines** (15 December 2026). His
# Marriagetoxin 03, an Arabic row that translates the opening and ending
# songs, which no track in the file carries: with nothing of their own to
# land on they were laid over whatever dialogue shared their rhythm - four
# stretches of the opening (0:00-3:09) all shown between 5:06 and 6:17, on
# top of each other and of the dialogue there, and the ending (22:28 on)
# at 16:35. 54 of those 76 lines "hit", so the split scored 91% against the
# 82% of the one right shift (-0.94s) and was applied.
#
# So the hits are read in the subtitle's order and only the longest chain
# whose shown times also run forward counts as evidence (_in_order). A part
# with under ORDER_KEEP of its lines in that chain is a coincidence, and
# joins the neighbour with more of it.
ORDER_KEEP = 0.5

# With those parts gone a right split scores a little lower than it did (the
# coincidences had counted as hits), and on dense dialogue chance alone is
# 55-67%, which leaves no room for AGREE_OVER_CHANCE. So a split may also pass
# on how much of the room above chance it fills. Measured the same day, 804
# pairs: every split offered for a wrong episode filled 0.38 of it or less,
# every right split of 240 cuts made from real dialogue 0.84 or more, his
# three real Family Guy ones 0.97-0.99.
SPLIT_ROOM_MIN = 0.6
SPLIT_ROOM_GAIN = 0.2


def _in_order(lines, shifts, reference):
    """For each line, whether it is in the longest run of hits whose shown
    times never go backwards."""
    tails, tail_at, before = [], [], {}
    for index, (start, _end) in enumerate(lines):
        shown = start + shifts[index]
        if not _start_hit(reference, shown, AGREE_TOL_S):
            continue
        at = bisect.bisect_right(tails, shown)
        before[index] = tail_at[at - 1] if at else None
        if at == len(tails):
            tails.append(shown)
            tail_at.append(index)
        else:
            tails[at], tail_at[at] = shown, index
    kept = [False] * len(lines)
    index = tail_at[-1] if tail_at else None
    while index is not None:
        kept[index] = True
        index = before[index]
    return kept


def _drop_out_of_order(runs, lines, options, reference):
    """`runs` ([option, first line, last line]) without the parts that only
    fit by jumping over other lines, weakest first."""
    while len(runs) > 1:
        shifts = [options[k] for k, first, last in runs
                  for _line in range(first, last + 1)]
        kept = _in_order(lines, shifts, reference)
        held = [sum(kept[first:last + 1]) for _k, first, last in runs]
        shares = [count / (run[2] - run[1] + 1) for count, run in zip(held, runs)]
        weak = min(range(len(runs)), key=lambda i: shares[i])
        if shares[weak] >= ORDER_KEEP:
            break
        near = [i for i in (weak - 1, weak + 1) if 0 <= i < len(runs)]
        into = max(near, key=lambda i: held[i])
        runs[into][1] = min(runs[into][1], runs[weak][1])
        runs[into][2] = max(runs[into][2], runs[weak][2])
        runs.pop(weak)
    return runs


def segments(lines, reference, reach):
    """`{parts: [{from, shift, lines, share}], share}` - one shift per
    stretch, moving one way only - or None."""
    lines = sorted((s, e) for s, e in lines if e > s)
    if len(lines) < PART_MIN_LINES * 2:
        return None
    found = []
    for at in range(0, max(1, len(lines) - CANDIDATE_WINDOW // 2), CANDIDATE_HOP):
        window = lines[at:at + CANDIDATE_WINDOW]
        if len(window) < 8:
            continue
        for peak in _peaks(window, reference, reach, CANDIDATE_TOP):
            shift = _fine(window, reference, peak, span=0.5, step=0.05)
            if _score(window, reference, shift) >= CANDIDATE_KEEP:
                found.append(shift)
    found.sort()
    options = []
    for shift in found:
        if options and shift - options[-1][-1] <= CANDIDATE_MERGE_S:
            options[-1].append(shift)
        else:
            options.append([shift])
    options = [group[len(group) // 2] for group in options]
    if len(options) < 2:
        return None
    count = len(options)
    grid = [[_line_score(reference, s, e, o) for s, e in lines] for o in options]
    best_path, best_total = None, None
    for sign in (1, -1):
        order = sorted(range(count), key=lambda k: sign * options[k])
        score = [grid[k][0] for k in range(count)]
        back = []
        for line in range(1, len(lines)):
            step, new = [0] * count, [0.0] * count
            leader = None
            for k in order:     # the best path so far that k may follow
                if leader is None or score[k] > score[leader]:
                    leader = k
                stay, switch = score[k], score[leader] - SWITCH_PENALTY
                if leader == k or stay >= switch:
                    step[k], new[k] = k, stay + grid[k][line]
                else:
                    step[k], new[k] = leader, switch + grid[k][line]
            back.append(step)
            score = new
        end = max(range(count), key=lambda k: score[k])
        if best_total is None or score[end] > best_total:
            path = [end]
            for line in range(len(lines) - 2, -1, -1):
                path.append(back[line][path[-1]])
            best_total, best_path = score[end], path[::-1]
    runs = []
    for line, k in enumerate(best_path):
        if runs and runs[-1][0] == k:
            runs[-1][2] = line
        else:
            runs.append([k, line, line])
    while len(runs) > 1:        # a run too short to be a part joins a neighbour
        short = next((i for i, r in enumerate(runs)
                      if r[2] - r[1] + 1 < PART_MIN_LINES), None)
        if short is None:
            break
        r = runs[short]
        left = runs[short - 1] if short else None
        right = runs[short + 1] if short + 1 < len(runs) else None
        into = left if left and (not right or left[2] - left[1] >= right[2] - right[1]) else right
        into[1], into[2] = min(into[1], r[1]), max(into[2], r[2])
        runs.pop(short)
        merged = []
        for run in runs:
            if merged and merged[-1][0] == run[0]:
                merged[-1][2] = run[2]
            else:
                merged.append(run)
        runs = merged
    # A part whose own lines fit a neighbouring part's shift better joins
    # that neighbour. The Hobbit row #9 kept a 40s part at +207s between
    # +114s and +499s before this - a detour the switch penalty paid for
    # once and the monotone rule then could not undo.
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for index, (k, first, last) in enumerate(runs):
            chunk = lines[first:last + 1]
            own = _score(chunk, reference, options[k])
            for near in (index - 1, index + 1):
                if 0 <= near < len(runs) and \
                        _score(chunk, reference, options[runs[near][0]]) > own:
                    runs[near][1] = min(runs[near][1], first)
                    runs[near][2] = max(runs[near][2], last)
                    runs.pop(index)
                    changed = True
                    break
            if changed:
                break
    runs = _drop_out_of_order(runs, lines, options, reference)
    if len(runs) < 2 or len(runs) > MAX_PARTS:
        return None
    parts, covered, shown = [], 0.0, 0.0
    for index, (k, first, last) in enumerate(runs):
        chunk = lines[first:last + 1]
        shift = _fine(chunk, reference, options[k])
        part_covered = sum(reference.overlap(s + shift, e + shift) for s, e in chunk)
        part_shown = sum(e - s for s, e in chunk)
        covered += part_covered
        shown += part_shown
        begin = 0.0 if not index else (lines[first - 1][0] + chunk[0][0]) / 2
        parts.append({"from": round(begin, 3), "shift": round(shift, 2),
                      "lines": len(chunk),
                      "share": part_covered / part_shown if part_shown else 0.0})
    return {"parts": parts, "share": covered / shown if shown else 0.0}


def shift_at(parts, when):
    """The shift for a line starting at `when` (the subtitle's own time)."""
    shift = parts[0]["shift"]
    for part in parts:
        if when >= part["from"]:
            shift = part["shift"]
    return shift


_SRT_TIME = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})(\s*-->\s*)(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
_ASS_LINE = re.compile(
    r"^(Dialogue:\s*[^,]*,)(\d+):(\d{2}):(\d{2})\.(\d{2}),(\d+):(\d{2}):(\d{2})\.(\d{2}),",
    re.MULTILINE)


def _seconds(h, m, s, frac):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac) / (10 ** len(frac))


def _srt_stamp(seconds):
    total = int(round(max(0.0, seconds) * 1000))
    h, rest = divmod(total, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, ms = divmod(rest, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _ass_stamp(seconds):
    total = int(round(max(0.0, seconds) * 100))
    h, rest = divmod(total, 360_000)
    m, rest = divmod(rest, 6000)
    s, cs = divmod(rest, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


@ui_first
def retime_text(text, parts):
    """The subtitle's own text with every line's times moved by its
    part's shift - styling, numbering and everything else untouched.
    .srt/.vtt time lines and .ass Dialogue lines; anything else is
    returned as it was."""
    if not text or not parts:
        return text

    def srt(match):
        start = _seconds(*match.group(1, 2, 3, 4))
        end = _seconds(*match.group(6, 7, 8, 9))
        shift = shift_at(parts, start)
        return f"{_srt_stamp(start + shift)}{match.group(5)}{_srt_stamp(end + shift)}"

    def ass(match):
        start = _seconds(*match.group(2, 3, 4, 5))
        end = _seconds(*match.group(6, 7, 8, 9))
        shift = shift_at(parts, start)
        return f"{match.group(1)}{_ass_stamp(start + shift)},{_ass_stamp(end + shift)},"

    if _ASS_LINE.search(text):
        return _ASS_LINE.sub(ass, text)
    return _SRT_TIME.sub(srt, text)


def describe_parts(result) -> str:
    parts = (result or {}).get("parts") or []
    shown = ", ".join(f"{p['shift']:+.1f}s from {int(p['from'] // 60)}:"
                      f"{int(p['from'] % 60):02d}" for p in parts[:12])
    return shown + (f", ... {len(parts) - 12} more" if len(parts) > 12 else "")


def reference_starts(media_path, finished=False):
    """{track number: [line starts]} - reference_lines without the ends."""
    return {track: [s for s, _e in lines] for track, lines in
            reference_lines(media_path, finished).items()}


# The fit pass and every pick's sync ask for the same file's reference;
# over a link it is 2-4 ranged requests and measured 2.67s for the Hobbit
# (13 December 2026), paid again for each pick. Kept for a file that will
# not change under it - a link, or a file wholly on disk - and only when
# it answered: a torrent still arriving may gain its index later.
_REFERENCE_CACHE = {}
_REFERENCE_CACHE_MAX = 4


def reference_lines(media_path, finished=False):
    """{track number: [(start, end)]} - see _read_reference_lines."""
    stable = finished or is_remote(media_path)
    key = (str(media_path or ""), bool(finished))
    if stable and key in _REFERENCE_CACHE:
        return _REFERENCE_CACHE[key]
    found = _read_reference_lines(media_path, finished)
    if stable and found:
        if len(_REFERENCE_CACHE) >= _REFERENCE_CACHE_MAX:
            _REFERENCE_CACHE.pop(next(iter(_REFERENCE_CACHE)))
        _REFERENCE_CACHE[key] = found
    return found


def _read_reference_lines(media_path, finished=False):
    """{track number: [(start, end)]} from the file's own text tracks.

    `media_path` is a file on this disk or, since 13 December 2026, a
    remote http(s) link (helpers/remote_file) - a debrid stream, read
    where it is. His log from 11-13 December had 25 of 29 outside
    subtitles go unmeasured, 18 of them with "no file on this disk".

    Matroska: the Cues index first (mkv_subs.cue_starts). Only for a file
    that is wholly on disk, and only when the index names no subtitle
    line, are the blocks walked instead - a top-to-bottom walk of a file
    still filling in would stop at its first hole and report the opening
    minutes as the whole episode, and over a link it would be the whole
    film. MP4: the text tracks' sample tables (mp4_subs)."""
    source = _source(media_path)
    if source is None:
        return {}
    try:
        source.seek(0)
        head = source.read(12)
        if mp4_subs.is_mp4(head):
            found = mp4_subs.text_lines(source)
            return {k: v for k, v in found.items() if len(v) >= MIN_MATCHES}
        if head[:4] != b"\x1a\x45\xdf\xa3":
            return {}
        tracks = mkv_subs.list_tracks(source)
        if not tracks:
            return {}
        found = mkv_subs.cue_lines(source, [t["number"] for t in tracks])
        found = {k: v for k, v in found.items() if len(v) >= MIN_MATCHES}
        if found or not finished or is_remote(media_path):
            return found
        from helpers import subtitles
        for track in tracks[:2]:
            text = mkv_subs.extract_srt(str(media_path), track["number"],
                                        budget_s=10.0)
            got = [(cue["start"], cue["end"]) for cue in subtitles.parse(text, "srt")]
            if len(got) >= MIN_MATCHES:
                found[track["number"]] = got
        return found
    except Exception:
        return {}
    finally:
        _log_cost(media_path, source)
        try:
            source.close()
        except Exception:
            pass


def keyframes(media_path):
    """The picture's keyframe times from the file's own index, or []."""
    source = _source(media_path)
    if source is None:
        return []
    try:
        return mkv_subs.video_keyframes(source)
    except Exception:
        return []
    finally:
        _log_cost(media_path, source)
        try:
            source.close()
        except Exception:
            pass


def is_remote(media_path) -> bool:
    return remote_file.is_remote(media_path)


def _source(media_path):
    """An open stream over the media, or None. A local file must be a
    real one; a link is read by ranged GETs."""
    path = str(media_path or "")
    if is_remote(path):
        return remote_file.RangeFile(path)
    if not mkv_subs.usable(path):
        return None
    try:
        return _LocalFile(path)
    except OSError:
        return None


class _LocalFile:
    """A local file with the `length()` the parsers ask a stream for."""

    def __init__(self, path):
        self._file = open(path, "rb")
        self._size = os.path.getsize(path)
        self.read, self.seek, self.tell = (self._file.read, self._file.seek,
                                           self._file.tell)

    def length(self):
        return self._size

    def close(self):
        self._file.close()


def _log_cost(media_path, source):
    """What a link cost to measure - so his log says whether reading the
    index over the network is cheap on his line, not just here."""
    if isinstance(source, remote_file.RangeFile):
        logs.info(f"subtitle sync: read the index over the link - "
                  f"{source.requests} requests, {source.fetched // 1024}KB "
                  f"of {(source.size or 0) // (1024 * 1024)}MB")




def _as_lines(subtitle):
    """[(start, end)] from cue dicts, (start, end) pairs or bare starts."""
    out = []
    for item in subtitle or ():
        if isinstance(item, dict):
            out.append((float(item["start"]), float(item.get("end") or item["start"] + 2.0)))
        elif isinstance(item, (tuple, list)):
            out.append((float(item[0]), float(item[1])))
        else:
            out.append((float(item), float(item) + 2.0))
    return sorted((s, max(e, s + 0.1)) for s, e in out)


# **Signs and karaoke are not lines anybody says** (14 December 2026).
# His report: "the subtitles was good, but the auto timing ruined it",
# on Taisho Otome Fairy Tale 09, the Chihiro Blu-ray. That file's one
# English track is 12,335 events, 5,351 cue points in the index: 7,670
# "Sign" and 3,640 "InsertR" against 234 "Dialogue". The Athbul-Khayal
# Arabic row is the same shape, 6,520 cues of which 297 are "Default"
# (OP/ED karaoke a syllable a line). Two dense sets overlap at any shift,
# so chance read 61% and a song lined up with a song four minutes away
# scored 95%: measure() applied -242.00s, fit() called the row "made for
# this video" and auto-picked it over his Crunchyroll row, which it
# called another cut (50% against chance 51%). The dialogue alone says
# -1.1s for the Crunchyroll row and -7.1s for Athbul-Khayal.
#
# The index carries times, not styles, so the bursts are told by time:
# a line is spoken if at most BURST_NEIGHBOURS other lines start within
# BURST_WINDOW_S of it. On the Chihiro index that keeps 275 of 5,351 -
# 235 of its 244 dialogue starts and 40 of 5,107 others (scratch
# h_thin.py). The same rule on both sides of the comparison. A set it
# would barely thin - an ordinary dialogue track - is left exactly as it
# was (DENSE_KEEP), so nothing measured before this changes - checked
# over every cached file's tracks (30 of 37 untouched; the 7 thinned are
# Taisho Blu-ray typesets) and every Arabic file on disk (32 of 32
# untouched). The EMBER Blu-ray of the same show, episodes 3, 7 and 9:
# Crunchyroll -1.11s every time (other-cut before), Athbul-Khayal -7.1s
# every time (-242.00s on 9 before).
#
# **It was also the freeze he saw while the timing ran.** measure() is
# pure Python on a worker thread and holds the interpreter lock, so every
# Qt call the UI thread makes waits on it: in his log each measurement of
# the 6,520-line row came with a 4.4-8.4s "ui stall" (the Subtitles
# panel's rebuild, the save of player_state.json). Measured beside it
# (scratch h_gil.py): a panel rebuild plus that save, 0.01s alone, took
# 1.3-1.8s beside the old measure() (3.9s) and 0.17s beside this one
# (0.19s). fit() on the same row 1.89s -> 0.01s.
BURST_WINDOW_S = 1.0
BURST_NEIGHBOURS = 1
DENSE_KEEP = 0.6


def _spoken(lines):
    """`lines` without its sign and karaoke bursts - or as it was, when
    it has none worth the name."""
    lines = sorted(lines)
    starts = [s for s, _e in lines]
    kept = []
    for index, (start, end) in enumerate(lines):
        low = bisect.bisect_left(starts, start - BURST_WINDOW_S)
        high = bisect.bisect_right(starts, start + BURST_WINDOW_S)
        if high - low - 1 <= BURST_NEIGHBOURS:
            kept.append((start, end))
    if len(kept) >= DENSE_KEEP * len(lines):
        return lines
    return kept


@ui_first
def measure(subtitle, media_path, finished=False):
    """What to do with this subtitle on this file.

    `subtitle` is its cues ({start, end}) - or bare starts, which are
    given two seconds each. The answer's `verdict`:

    - `synced`     - one delay fits: apply `shift`;
    - `segments`   - one shift per stretch (`parts`): retime the file;
    - `other-cut`  - the reference is good and nothing fits it;
    - `no-reference` - this file carries no text track to measure by,
                     or its index is not on disk yet (the caller may
                     ask again as the file arrives).

    Every track is tried, the one the subtitle fits best kept. Never
    raises."""
    try:
        lines = _spoken(_as_lines(subtitle))
        if len(lines) < MIN_MATCHES:
            return {"verdict": "no-reference", "reason": "too few lines"}
        refs = reference_lines(media_path, finished=finished)
        if not refs:
            return {"verdict": "no-reference", "reason": "no text track indexed"}
        prepared = prepare(refs)
        if not prepared:
            return {"verdict": "no-reference",
                    "reason": "the file's tracks hold signs and songs only"}
        # No peak at all (nothing within SEARCH_S): the first track at 0,
        # which the test below then refuses.
        track, reference, shift, score = (single(lines, prepared)
                                          or (*prepared[0], 0.0, 0.0))
        best = {"track": track, "reference": len(reference.starts),
                "shift": shift, "score": score}
        span = lines[-1][1] - lines[0][0]
        ref_span = reference.starts[-1] - reference.starts[0]
        best["share"], best["chance"] = judged(lines, reference,
                                               [{"from": 0.0, "shift": best["shift"]}])
        if ref_span > 0 and span < MIN_SPAN_SHARE * ref_span:
            best["verdict"] = "other-cut"
            best["reason"] = "covers too little of the film"
            return best
        single_ok = (best["share"] >= AGREE_MIN
                     and best["share"] - best["chance"] >= AGREE_OVER_CHANCE)
        if single_ok and abs(best["shift"]) < NEGLIGIBLE_S:
            best["shift"] = 0.0
        split = None
        if best["share"] < 0.95:
            reach = min(1800.0, max(SEARCH_S, span / 4))
            split = segments(lines, reference, reach)
        if split:
            split["share"], split["chance"] = judged(lines, reference, split["parts"])
            room = max(0.01, 1.0 - split["chance"])
            over = split["share"] - split["chance"]
            gain = split["share"] - best["share"]
            sure = over / room >= SPLIT_ROOM_MIN
            # It has to beat the one shift by a margin only where the one
            # shift is an answer.
            if (split["share"] >= AGREE_MIN
                    and (over >= AGREE_OVER_CHANCE or sure)
                    and (gain >= AGREE_GAIN or gain / room >= SPLIT_ROOM_GAIN
                         or (sure and not single_ok))):
                split.update(verdict="segments", track=best["track"],
                             reference=best["reference"],
                             shift=split["parts"][0]["shift"],
                             single=best["shift"], single_share=best["share"])
                return split
        best["verdict"] = "synced" if single_ok else "other-cut"
        if split and not single_ok:
            best["split_share"] = split["share"]
        return best
    except Exception:
        logs.exception("subtitle sync: the measurement failed")
        return {"verdict": "no-reference", "reason": "error"}


# ---- which rows are made for this file (13 December 2026) -------------
#
# His ask: "why is only Opensubtitles 7 timed correctly?? on the Hobbit!",
# then "auto pick also list first! both!". His file is the EXTENDED cut;
# of the film's 58 Arabic rows the ones timed for it are a handful, and
# their names do not say which: row 5 is named EXTENDED and is timed for
# the theatrical cut, row 10 is named "Bluray-2160p" and is timed for the
# extended one. So the rows are measured, not read.
#
# measure() is too slow to run over a list: 0.5-0.8s of Python a row
# (single()'s fine search), 15.3s for 28 rows. fit() takes only the
# start-to-start peaks and judges each by agreement() - 0.83s for the same
# 28, and the same verdict on all of them but a 32-line trailer, which the
# span test below refuses (measured, scratch h_fitcost2.py). The shift it
# answers is to the half second; the pick's own measure() finds the exact
# one afterwards.
FIT_PEAKS = 3


@ui_first
def prepare(refs):
    """[(track, _Lines)] for fit(), built once per file."""
    prepared = [(track, _Lines(_spoken(lines))) for track, lines in
                (refs or {}).items() if lines]
    return [(track, ref) for track, ref in prepared
            if len(ref.starts) >= MIN_MATCHES]


@ui_first
def fit(subtitle, prepared):
    """How well a subtitle is timed for this file as it stands:
    `{fits, share, chance, shift, track}`, or None with too few lines.
    `fits` is the test measure() gives one delay (AGREE_MIN,
    AGREE_OVER_CHANCE, MIN_SPAN_SHARE)."""
    lines = _spoken(_as_lines(subtitle))
    if len(lines) < MIN_MATCHES or not prepared:
        return None
    best = None
    for track, reference in prepared:
        for peak in _peaks(lines, reference, SEARCH_S, FIT_PEAKS):
            share, chance = judged(lines, reference,
                                   [{"from": 0.0, "shift": peak}])
            if best is None or share > best["share"]:
                best = {"track": track, "shift": peak, "share": round(share, 3),
                        "chance": round(chance, 3), "_ref": reference}
    if best is None:
        return None
    reference = best.pop("_ref")
    span = lines[-1][1] - lines[0][0]
    ref_span = reference.starts[-1] - reference.starts[0]
    best["fits"] = bool(best["share"] >= AGREE_MIN
                        and best["share"] - best["chance"] >= AGREE_OVER_CHANCE
                        and (ref_span <= 0 or span >= MIN_SPAN_SHARE * ref_span))
    return best


def describe(result) -> str:
    """One log line's worth of a measurement."""
    if not result:
        return "nothing measured"
    verdict = result.get("verdict")
    if verdict == "no-reference":
        return f"no reference ({result.get('reason')})"
    if verdict == "speech":
        return (f"speech: {result['shift']:+.2f}s more to meet the voice "
                f"(helpers/speech_sync)")
    if verdict == "segments":
        return (f"segments: {len(result['parts'])} parts "
                f"({describe_parts(result)}) - {result['share']:.0%} of lines start "
                f"with track {result.get('track')}'s, where one shift "
                f"({result.get('single', 0):+.2f}s) managed "
                f"{result.get('single_share', 0):.0%}, chance "
                f"{result.get('chance', 0):.0%}")
    extra = (f", parts would reach {result['split_share']:.0%}"
             if "split_share" in result else "")
    why = f" ({result['reason']})" if result.get("reason") else ""
    return (f"{verdict}: shift {result['shift']:+.2f}s, {result['share']:.0%} of "
            f"lines start with track {result.get('track')}'s "
            f"({result.get('reference')} lines), chance "
            f"{result.get('chance', 0):.0%}{extra}{why}")


def file_name(path) -> str:
    """The file's name, for the log. Of a link only its last path
    segment, unquoted: a debrid link carries its token earlier in the
    path and anything after `?` may be one too."""
    text = str(path or "")
    if is_remote(text):
        import urllib.parse
        text = remote_file.unwrap(text)[0]
        text = urllib.parse.unquote(urllib.parse.urlsplit(text).path)
        return text.rsplit("/", 1)[-1]
    return os.path.basename(text)
