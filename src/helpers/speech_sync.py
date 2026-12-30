"""Line a subtitle up with the voice, not only with another subtitle.

**His report, 13 December 2026:** Family Guy S13E09, the Arabic "a half
second early" after subtitle sync had matched it to the file's own English
at 0.00s (495 of 524 lines). The sync was right about the English and the
English was wrong about the voice. Measured over the whole episode's
dialogue channel against the CtrlHD release's English track: the lines
begin **0.51-0.53s** before the speech (four detector thresholds, five
five-minute stretches, all alike), where six other releases on this
machine measure +0.09 to +0.28s - the ordinary lead a subtitle is cut
with. So that release's subtitles are ~0.4s early, and anything timed to
them inherits it.

The voice is the one reference every file has, so it is measured here:
the bundled libmpv decodes WINDOW_S of the audio headless (vo=null, no
video track, ao=pcm into a scratch file - nothing is heard, nothing is
shown) at 8kHz mono, the centre channel alone when there is one (that is
where dialogue is mixed), a 5ms level envelope finds where sound starts
after a quarter second of quiet, and the subtitle's line starts are slid
over those onsets within +-SEARCH_S.

**How sure one window is, measured** (3-minute windows, the app's own
libmpv, subtitles vs onsets): his CtrlHD release +0.44, +0.46, +0.62,
+0.58s; Family Guy S01E06 DSNP +0.04, +0.30, +0.20, +0.00s; S02E01 DSNP
+0.08 to +0.12s; BoJack WEBRip +0.04 to +0.16s. One window can be 0.3s
off, and one can find too few onsets to answer at all (his Arabic row's
11-14 min window did), so three are asked - at 25%, 50% and 75% of the
runtime - and any two that agree within AGREE_S decide. The correction is
their mean less the ordinary lead SPEECH_LEAD_S, applied only from
MIN_CORRECTION_S - every control above stays untouched, his release moves
about +0.4s. Over his debrid link a window cost 6.2-7.0s (lavf reads the
interleaved file; there is no audio-only fetch), from disk 0.1-0.3s.

Never raises; None means "no correction".
"""

import array
import bisect
import math
import os
import tempfile
import threading

from helpers import logs
from helpers.ui_first import ui_first

WINDOW_S = 180.0
WINDOW_AT = (0.25, 0.50, 0.75)
SEARCH_S = 3.0
STEP_S = 0.02
TOLERANCE_S = 0.2
MIN_MATCHED = 15
AGREE_S = 0.25
SPEECH_LEAD_S = 0.10
MIN_CORRECTION_S = 0.2
DECODE_TIMEOUT_S = 60.0
# The envelope: 5ms frames at 8kHz; an onset is a frame RISE_DB over the
# quietest fifth after QUIET_FRAMES of quiet, walked back to where the
# level first left the floor (START_DB) - the detector whose answer stayed
# at 0.51-0.53s from +8dB to +24dB on his episode.
RATE = 8000
FRAME = 40
RISE_DB = 18.0
START_DB = 4.0
QUIET_FRAMES = 50

_lock = threading.Lock()        # one decode at a time; they are I/O bound


def _decode(source, start, length, channels, rate=RATE, reader=None):
    """16-bit samples of [start, start+length) at `rate` (an `array`), or
    None. Pure Python on purpose: numpy is excluded from the build
    (packaging/Atomic.spec - it segfaulted the video child).
    `reader` opens the bytes in place of mpv's own reader (song_match)."""
    from helpers import video_backend
    if not video_backend.available():
        return None
    mpv = video_backend._mpv
    handle, out = tempfile.mkstemp(prefix="atomic-voice-", suffix=".pcm")
    os.close(handle)
    options = dict(vo="null", vid="no", sid="no", ao="pcm", ao_pcm_file=out,
                   ao_pcm_waveheader=False, audio_samplerate=str(rate),
                   audio_format="s16", start=f"{start:.2f}",
                   end=f"{start + length:.2f}", ytdl=False, terminal=False,
                   input_default_bindings=False, config=False,
                   load_scripts=False, osc=False, cache="yes")
    # Dialogue is mixed to the centre; a stereo file has no centre and
    # pan=FC would decode silence (measured: peak 0 on his DSNP files).
    if channels and channels >= 6:
        options["af"] = "lavfi=[pan=mono|c0=FC]"
    else:
        options["audio_channels"] = "mono"
    player = None
    try:
        with _lock:
            player = mpv.MPV(**options)
            if reader is not None:
                from helpers import seek_preview
                seek_preview._register_stream(mpv, player, reader)
                source = "preview://song"
            player.play(source)
            player.wait_for_playback(timeout=DECODE_TIMEOUT_S)
            # Closed before it is read (30 December 2026): the end of the
            # file is written as the player goes. Read ahead of that, 112 of
            # 180 decodes were short of their last 4KB and 2 were empty; 0
            # of 180 once closed.
            player.terminate()
            player = None
        samples = array.array("h")
        with open(out, "rb") as handle:
            samples.frombytes(handle.read())
        return samples
    except Exception as error:
        logs.info(f"speech sync: the audio could not be decoded ({type(error).__name__})")
        return None
    finally:
        if player is not None:
            try:
                player.terminate()
            except Exception:
                pass
        try:
            os.remove(out)
        except OSError:
            pass


@ui_first
def _onsets(samples, offset):
    frames = len(samples) // FRAME
    if frames * FRAME < RATE:
        return []
    level = []
    for index in range(frames):
        chunk = samples[index * FRAME:(index + 1) * FRAME]
        level.append(20 * math.log10(math.sqrt(sum(v * v for v in chunk)
                                                / FRAME) + 1))
    floor = sorted(level)[len(level) // 5]
    found, quiet = [], 0
    for index, value in enumerate(level):
        loud = value > floor + RISE_DB
        if loud and quiet >= QUIET_FRAMES:
            back = index
            while back > 0 and level[back - 1] > floor + START_DB:
                back -= 1
            found.append(offset + back * FRAME / RATE)
        quiet = 0 if loud else quiet + 1
    return found


@ui_first
def _window_shift(starts, onsets):
    """(shift, matched) sliding `starts` over `onsets` within +-SEARCH_S."""
    if len(onsets) < MIN_MATCHED:
        return None
    lines = [s for s in starts
             if onsets[0] + SEARCH_S <= s <= onsets[-1] - SEARCH_S]
    if len(lines) < MIN_MATCHED:
        return None
    best = None
    steps = int(round(SEARCH_S / STEP_S))
    for k in range(-steps, steps + 1):
        score = 0
        for start in lines:
            moved = start + k * STEP_S
            at = bisect.bisect_left(onsets, moved)
            near = min(abs(onsets[i] - moved)
                       for i in (at - 1, at) if 0 <= i < len(onsets))
            score += near <= TOLERANCE_S
        if best is None or score > best[1] or (score == best[1]
                                               and abs(k) < abs(best[0])):
            best = (k, score)
    if best[1] < MIN_MATCHED:
        return None
    return round(best[0] * STEP_S, 2), best[1]


def correction(subtitle_starts, source, duration, channels=None):
    """Seconds to add to the subtitle's delay so its lines meet the voice,
    or None (not measured, windows disagree, or already in step).

    `subtitle_starts` are the times as they will be shown (any delay
    already applied); `source` is a local path or an http(s) link."""
    try:
        if not source or not duration or duration < WINDOW_S * 2:
            return None
        starts = sorted(float(s) for s in subtitle_starts or ())
        shifts = []
        for fraction in WINDOW_AT:
            begin = max(0.0, duration * fraction - WINDOW_S / 2)
            samples = _decode(source, begin, WINDOW_S, channels)
            if samples is None:
                return None
            found = _window_shift(starts, _onsets(samples, begin))
            logs.info(f"speech sync: {begin / 60:.0f}-{(begin + WINDOW_S) / 60:.0f} min "
                      + (f"lines {found[0]:+.2f}s from the voice, {found[1]} matched"
                         if found else "no answer"))
            if found:
                shifts.append(found[0])
        # Any two windows that agree decide; a third that strays (music
        # under the dialogue, a song) is outvoted rather than fatal.
        best = None
        for i in range(len(shifts)):
            group = [x for x in shifts if abs(x - shifts[i]) <= AGREE_S]
            if len(group) >= 2 and (best is None or len(group) > len(best)
                                    or (len(group) == len(best)
                                        and max(group) - min(group)
                                        < max(best) - min(best))):
                best = group
        if not best:
            logs.info(f"speech sync: no two windows agree ({shifts}); left alone")
            return None
        fix = round(sum(best) / len(best) - SPEECH_LEAD_S, 2)
        if abs(fix) < MIN_CORRECTION_S:
            logs.info(f"speech sync: already with the voice ({fix:+.2f}s)")
            return None
        return fix
    except Exception:
        logs.exception("speech sync: the measurement failed")
        return None
