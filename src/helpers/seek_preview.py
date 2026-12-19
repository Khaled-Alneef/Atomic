"""The small pictures over the player's seek bar: where they come from.

His ask, 19 December 2026: *"modify the hover on the seek bar on the player,
make it shows a small images from the seeker hovered seconds, and make it
smooth as hell"*. The window that shows them is helpers/seek_preview_window;
this is the half with no Qt in it.

**A second mpv, in a process of its own.** The one playing cannot be asked:
a seek there is a seek. And an mpv core inside the window's process wrecks
Qt's timers for good (helpers/mpv_proxy). So a copy of the app runs `serve`
with no window, no sound and no subtitles, seeks to what is hovered, and
sends the picture back as a JPEG. Measured that day, 1080p, software decode:

    nearest keyframe   10-14ms (H.264 test file)   31-52ms (EMBER, HEVC 10-bit)
    the exact frame    55-75ms                     129-154ms
    reading it out     1ms

Hence two steps: the keyframe at or before the pointer at once, then the
exact frame when the pointer rests (REST_S) - a click lands on the exact
second (player._seek_absolute), and keyframes there are up to 10s apart.

**Nothing here may cost the playback anything.**

  * A torrent is read through the engine's `peek` route, which serves what is
    on disk and never points the swarm anywhere. What is not here is asked for
    only while playback has enough in hand (torrent_engine.want_previews): a
    spread over the whole film from the moment it plays, so a hover finds its
    picture waiting, and the position under the pointer ahead of the rest.
  * A debrid link is read over LINK_WORKERS connections of its own (_LinkStream
    has why), a spread over the film and then only around the pointer.
  * The process runs below normal priority.
"""

import bisect
import io
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import OrderedDict, deque

HOST_FLAG = "--preview-host"

# The picture's width in device pixels: the window draws it at
# seek_preview_window.PICTURE_W logical, and his panel is at 125%.
GRAB_WIDTH = 400
JPEG_QUALITY = 86

# How long the pointer rests before the exact frame is asked for, and how far
# past its keyframe one is worth decoding to. Above EXACT_MAX_HEIGHT the
# keyframe is the answer: the frames between are four times the pixels.
REST_S = 0.12
EXACT_GAP_S = 0.4
EXACT_SHARE = 1 / 4000.0
EXACT_MAX_GAP_S = 15.0
EXACT_MAX_HEIGHT = 1200

# The pictures taken around the pointer while it rests, nearest first, of what
# is already here to read.
FILL_CELLS = 160            # the whole file, in this many steps
FILL_MIN_STEP_S = 4.0
FILL_REACH = 60

# A picture this near the pointer stands in until its own arrives: NEAR_S, or
# this share of a long film. On The Fellowship of the Ring (3h48m) one pixel of
# his strip is 7s, and 20s was three of them.
NEAR_S = 20.0
NEAR_SHARE = 1 / 200.0
STAND_IN_SHARE = 0.05
# The rest before the swarm is asked for the piece under the pointer, and how
# often to look for what was asked for.
WANT_REST_S = 0.08
WANT_POLL_S = 0.06

REPLY_TIMEOUT_S = 30.0
# How long the child's mpv stays quiet before it is taken to be at rest.
SETTLE_S = 0.12
# A torrent that would not open is tried again this often, for as long as it
# plays: on a slow swarm what is missing can be a minute away.
OPEN_RETRY_S = 3.0
SPAWN_TIMEOUT_S = 30.0
CACHE_PICTURES = 900        # ~15KB each

_ENGINE = re.compile(r"(?:atomic|http)://127\.0\.0\.1:(\d+)/([0-9a-fA-F]{40})/(\d+)")


# ------------------------------------------------------------------ what to read
def source_for(playing_path):
    """What the pictures of the file mpv is playing are read from, or None
    when there is nothing to read them from (an HLS playlist: every position
    would be a segment fetched from a host that is already being streamed).

    `playing_path` is mpv's own `path`: atomic:// for the engine, atomicd://
    for a debrid link (remote_file.unwrap), a path for a finished file."""
    text = str(playing_path or "")
    if not text:
        return None
    match = _ENGINE.match(text)
    if match:
        port, info_hash, index = match.groups()
        return {"kind": "engine", "hash": info_hash.lower(),
                "url": f"http://127.0.0.1:{port}/{info_hash.lower()}/{index}?peek=1",
                "headers": {}}
    if "://" in text:
        from . import remote_file
        if not remote_file.is_remote(text):
            return None
        url, headers = remote_file.unwrap(text)
        if url.split("?", 1)[0].lower().endswith((".m3u8", ".m3u", ".mpd")):
            return None
        return {"kind": "link", "url": url, "headers": dict(headers or {})}
    if os.path.isfile(text):
        return {"kind": "file", "url": text, "headers": {}}
    return None


# ------------------------------------------------------------------ the child
READ_BLOCK = 256 * 1024
KEEP_BLOCKS = 96            # 24MB


class _FileStream:
    """A finished file, through Python's own open: mpv's refuses the long
    paths a season pack makes (Silicon Valley's, on this machine)."""

    def __init__(self, path):
        full = os.path.abspath(path)
        if os.name == "nt" and not full.startswith("\\\\"):
            full = "\\\\?\\" + full
        self._file = open(full, "rb")
        self.size = os.path.getsize(full)

    def read(self, length):
        return self._file.read(min(int(length), READ_BLOCK))

    def seek(self, pos):
        return self._file.seek(pos)

    def close(self):
        self._file.close()


class _RangedStream:
    """A link or the engine's peek route, in READ_BLOCK ranges over one
    kept-alive connection (helpers/net), the last KEEP_BLOCKS kept: every
    picture reads the index and then somewhere new."""

    def __init__(self, url, headers, size=None):
        self._url = url
        self._headers = dict(headers or {})
        self._headers.setdefault("User-Agent", "Mozilla/5.0 PC-App/1.0")
        self._blocks = OrderedDict()
        self._pos = 0
        self.size = size
        self.local = False          # open, and nothing more is on its way
        self._out = False           # this read has run past what is here
        if size is None:
            self._block(0)
        if not self.size:
            raise ValueError("no size")
        self.mp4 = self._block(0)[:4] != b"\x1a\x45\xdf\xa3"    # not a Matroska

    def _block(self, index):
        data = self._blocks.get(index)
        if data is not None:
            self._blocks.move_to_end(index)
            return data
        start = index * READ_BLOCK
        data = self._range(start, READ_BLOCK)
        expected = min(READ_BLOCK, (self.size or 0) - start)
        if len(data) >= expected:       # a short one is not all here yet
            self._blocks[index] = data
            while len(self._blocks) > KEEP_BLOCKS:
                self._blocks.popitem(last=False)
        return data

    def _range(self, start, length):
        import urllib.request
        from . import net
        request = urllib.request.Request(
            net.ascii_url(self._url),
            headers={**self._headers,
                     "Range": f"bytes={start}-{start + length - 1}"})
        with net.urlopen(request, timeout=8.0) as response:
            if getattr(response, "status", 200) != 206:
                raise OSError("no ranged answer")
            total = (response.headers.get("Content-Range") or "").rsplit("/", 1)[-1]
            if self.size is None and total.isdigit():
                self.size = int(total)
            return net.read_bytes(response, net.deadline_in(8.0),
                                  max_bytes=length)

    def read(self, length):
        """b"" is end-of-file to mpv, which is what a piece that is not on
        disk should be here: the decoder gives up what it has."""
        if self._pos >= self.size:
            return b""
        at = self._pos % READ_BLOCK
        data = b""
        if not self._out:
            try:
                data = self._block(self._pos // READ_BLOCK)[at:at + int(length)]
            except Exception:
                pass
        if not data and not self._out:
            # The block begins in a piece that is not here; this place may not.
            # A pack's files do not begin where its pieces do.
            try:
                data = self._range(self._pos, min(int(length), READ_BLOCK - at))
            except Exception:
                pass
            # Past what is here: nothing more is asked for until the next seek.
            # A read at a time that was 0.35s a picture.
            self._out = self.local and not data
        self._pos += len(data)
        return data

    def seek(self, pos):
        self._out = False
        self._pos = max(0, min(int(pos), self.size))
        return self._pos

    def close(self):
        self._blocks.clear()


# **Real-Debrid closes the connection after every answer**, whatever it is asked
# (measured 19 December 2026): 0.4-0.65s to the first byte, about 1s for 256KB,
# 1.2s for 1MB, because every read is a new connection starting slow. One after
# another that was 1.4-2.6s a picture - "really slow on the movie I played" - so
# everything is asked for side by side and ahead of need.
#
# **A picture's bytes are read off the stream, not guessed from the film's rate.**
# The guess was a second of the film, and on "different movies" - a 48GB remux and
# an 80GB 4K one - that was 4MB a picture and 37 pictures in place of 100.
# What a keyframe really was there: 218-486KB and 0.9-1.5MB, beginning
# exactly where the index says. So a read ends when its keyframe is whole.
#
# **And as few connections as will do.** After a few hundred inside a minute or
# so every read stopped for 15s and more, and that is the line his own playback
# seeks on: hence a ceiling a minute and a pause after LINK_FAILURES in a row.
# Several ranges in one request would have been the answer; the server takes the
# first and sends the rest of the film.
LINK_WORKERS = 10
LINK_PLANNED = 8            # of them, the most on pictures nobody points at
LINK_OPENING = 3            # of those, while the film itself is still opening
LINK_A_MINUTE = 240
LINK_PLANNED_A_MINUTE = 140
LINK_FAILURES = 3
LINK_QUIET_S = 20.0
LINK_PICTURES = 100         # with NEAR_SHARE, the whole bar
# The film's own buffer, in seconds, under which those wait: they come down the
# same line. Never more than LINK_AHEAD_SHARE of what mpv can hold of this film -
# its 64MB is 5s of a 4K remux, and a fixed 5s was a wait for ever.
LINK_AHEAD_S = 5.0
LINK_AHEAD_SHARE = 0.4
LINK_CHUNK = 64 * 1024
LINK_KEEP = 2048            # chunks: 128MB
# The first round: the head, which holds the opening picture, and the tail, which
# holds the index of every film measured.
LINK_HEAD = 1536 * 1024
LINK_TAIL = 4 * 1024 * 1024  # each of two: a RARBG MP4's index is 5.2MB
LINK_STEP = 256 * 1024      # a read nothing foresaw
LINK_PART = 1024 * 1024     # the most asked of one connection for a known span
LINK_OPENING_MAX = 24 * 1024 * 1024
LINK_FRAME_MAX = 6 * 1024 * 1024
LINK_EXACT_MAX = 4 * 1024 * 1024
LINK_PLAN_BYTES = 250 * 1024 * 1024


class _LinkStream:
    """A link, as chunks fetched by several connections in the order they are
    wanted. mpv reads it as a file. While it opens, what it asks for and is not
    here is fetched there and then; after that (`local`) the file ends where the
    chunks do, and the decoder gives up the frame it has - a read for the rest
    of a packet nobody will look at is another second."""

    def __init__(self, url, headers):
        self._url = url
        self._headers = dict(headers or {})
        self._headers.setdefault("User-Agent", "Mozilla/5.0 PC-App/1.0")
        self._chunks = OrderedDict()
        self._frames = {}           # a keyframe's place (_LinkIndex) -> its end
        self._whole = set()         # those to read without looking for the end
        self.frame_end = None       # (start, data, skip) -> end in data or None
        self._flying = set()
        self._cond = threading.Condition()
        self._urgent, self._planned = [], []
        self._busy_planned = 0
        self.most_planned = LINK_PLANNED
        self._planned_bytes = 0
        self._made = deque()        # when each connection was made
        self._failing = 0           # reads failed in a row
        self._quiet_until = 0.0
        self._dead = False
        self._pos = 0
        self.size = None
        self.missed = self.failed = 0
        self.local = self.mp4 = False
        tails = [threading.Thread(target=self._tail, args=(part,), daemon=True)
                 for part in (1, 2)]
        for tail in tails:
            tail.start()
        self.fetch(0, LINK_HEAD)
        for tail in tails:
            tail.join(8.0)
        for _ in range(LINK_WORKERS):
            threading.Thread(target=self._work, daemon=True).start()

    # -- reading the server ------------------------------------------------
    def _pull(self, wanted, enough=None):
        """One connection: the range's bytes are kept, and it is left as soon as
        `enough(data)`. Answers how many there were."""
        import urllib.request
        from . import net
        self._made.append(time.monotonic())
        request = urllib.request.Request(
            net.ascii_url(self._url),
            headers={**self._headers, "Range": f"bytes={wanted}",
                     "Accept-Encoding": "identity"})
        deadline = time.monotonic() + 10.0
        data = bytearray()
        with net.urlopen(request, timeout=5.0) as response:
            if getattr(response, "status", 200) != 206:
                raise OSError("no ranged answer")
            place = (response.headers.get("Content-Range") or "").split()[-1]
            span, _, total = place.partition("/")
            first, _, last = span.partition("-")
            start, expected = int(first), int(last) - int(first) + 1
            if self.size is None:
                with self._cond:
                    self.size = int(total)
                    self._cond.notify_all()
            while len(data) < expected:
                if time.monotonic() > deadline:
                    raise TimeoutError("too slow")
                piece = response.read1(LINK_CHUNK)
                if not piece:
                    break
                data += piece
                if enough is not None and enough(data):
                    break
        self._store(start, data)
        return len(data)

    def _store(self, start, data):
        """Keep the whole chunks of `data`; the file's last may be short."""
        with self._cond:
            at = -(-start // LINK_CHUNK)
            while at * LINK_CHUNK < self.size:
                low = at * LINK_CHUNK - start
                piece = bytes(data[low:low + LINK_CHUNK])
                if len(piece) < min(LINK_CHUNK, self.size - at * LINK_CHUNK):
                    break
                self._chunks[at] = piece
                self._chunks.move_to_end(at)
                at += 1
            while len(self._chunks) > LINK_KEEP:
                self._chunks.popitem(last=False)

    def _tail(self, part):
        # From where it is, so once the head's answer has named the size: asked
        # for "the last 4MB" their server sends the first.
        with self._cond:
            if not self._cond.wait_for(lambda: self.size is not None, 8.0):
                return
        try:
            end = self.size - (part - 1) * LINK_TAIL
            if end > LINK_HEAD:
                self.fetch(max(0, end - LINK_TAIL), end)
        except Exception:
            pass        # the index is then read where the head says it is

    def fetch(self, start, end):
        """[start, end) now, on the calling thread."""
        first = start // LINK_CHUNK * LINK_CHUNK
        last = -(-end // LINK_CHUNK) * LINK_CHUNK - 1
        self._pull(f"{first}-{last}")

    def _fetch_frame(self, start):
        """The keyframe at `start`, and not a chunk more."""
        first = start[0] // LINK_CHUNK * LINK_CHUNK
        skip, stop = start[0] - first, None
        whole = start in self._whole

        def enough(data):
            nonlocal stop
            if stop is None and not whole:
                end = self.frame_end(start, data, skip)
                if end is not None:
                    # To the end of its chunk: only whole ones are kept.
                    stop = -(-end // LINK_CHUNK) * LINK_CHUNK
            return stop is not None and len(data) >= stop

        count = self._pull(f"{first}-{first + LINK_FRAME_MAX - 1}", enough)
        end = first + (stop or count // LINK_CHUNK * LINK_CHUNK)
        with self._cond:
            self._frames[start] = min(self.size, end)
        return count

    # -- what is here ------------------------------------------------------
    def have(self, start, end):
        end = min(end, self.size)
        with self._cond:
            return all(at in self._chunks for at in
                       range(start // LINK_CHUNK, (end - 1) // LINK_CHUNK + 1))

    def have_frame(self, start):
        end = self._frames.get(start)
        return end is not None and self.have(start[0], end)

    def cut_short(self, start):
        """That one was not the whole picture: read on past it next time."""
        with self._cond:
            self._frames.pop(start, None)
            self._whole.add(start)

    def bytes(self, start, end):
        """[start, end) from what is here, fetching it first when it is not."""
        end = min(end, self.size)
        if not self.have(start, end) and end - start > LINK_STEP:
            # A film's index, megabytes of it in an MP4: in parts, side by side.
            self.order([], [(start, end)], [])
            self.wait(start, end, 8.0)
        if not self.have(start, end):
            self.fetch(start, end)
        with self._cond:
            joined = b"".join(self._chunks[at] for at in range(
                start // LINK_CHUNK, (end - 1) // LINK_CHUNK + 1))
        skip = start % LINK_CHUNK
        return joined[skip:skip + end - start]

    # -- what is wanted ----------------------------------------------------
    def order(self, frames, spans, planned):
        """What is wanted now: keyframes and then [start, end) spans somebody is
        waiting for, and keyframes nobody is. Replaces the last order; what is
        on its way stays so."""
        parts = [(start, None) for start in frames]
        for start, end in spans:
            while start < end:
                stop = min(end, start + LINK_PART)
                if not self.have(start, stop):
                    parts.append((start, stop))
                start += LINK_PART
        with self._cond:
            self._urgent = parts
            self._planned = [(start, None) for start in planned]
            self._cond.notify_all()

    def _next(self):
        """The next read nobody has made or is making, or None. Cond held."""
        now = time.monotonic()
        while self._made and now - self._made[0] > 60.0:
            self._made.popleft()
        quiet = now < self._quiet_until
        if quiet and self._flying:
            return None             # one at a time, to see whether it answers
        for queue, planned in ((self._urgent, False), (self._planned, True)):
            if planned and (quiet or self._busy_planned >= self.most_planned
                            or self._planned_bytes > LINK_PLAN_BYTES):
                return None
            if len(self._made) >= (LINK_PLANNED_A_MINUTE if planned
                                   else LINK_A_MINUTE):
                return None
            while queue:
                job = queue.pop(0)
                here = (self.have_frame(job[0]) if job[1] is None
                        else self.have(*job))
                if not here and job not in self._flying:
                    return job, planned
        return None

    def _work(self):
        while True:
            with self._cond:
                found = self._next()
                while found is None and not self._dead:
                    # Woken by an order or a finished read; the half second is
                    # for the two limits that only time lifts.
                    self._cond.wait(0.5 if self._urgent or self._planned else None)
                    found = self._next()
                if self._dead:
                    return
                job, planned = found
                self._flying.add(job)
                self._busy_planned += planned
            failed, count = False, 0
            try:
                if job[1] is None:
                    count = self._fetch_frame(job[0])
                else:
                    self.fetch(*job)
            except Exception:
                failed = True
            with self._cond:
                self._flying.discard(job)
                self._busy_planned -= planned
                self._planned_bytes += count if planned else 0
                self._failing = self._failing + 1 if failed else 0
                if failed:
                    self.failed += 1
                    if self._failing >= LINK_FAILURES:
                        self._quiet_until = time.monotonic() + LINK_QUIET_S
                else:
                    self._quiet_until = 0.0
                self._cond.notify_all()
            if failed:
                time.sleep(0.5)     # it is asked for again while it is wanted

    def wait(self, start, end, seconds):
        deadline = time.monotonic() + seconds
        while not self.have(start, end):
            with self._cond:
                if not self._cond.wait(max(0.0, deadline - time.monotonic())):
                    return False
        return True

    # -- mpv's file --------------------------------------------------------
    def read(self, length):
        if self._pos >= self.size:
            return b""
        at = self._pos // LINK_CHUNK
        with self._cond:
            data = self._chunks.get(at)
        if data is None:
            self.missed += 1
            if self.local:
                return b""      # what is here is all the picture gets
            try:
                # One after another is a run: further each time.
                ahead = min(LINK_PART, LINK_STEP * self.missed)
                self.fetch(self._pos, min(self.size, self._pos + ahead))
                with self._cond:
                    data = self._chunks[at]
            except Exception:
                return b""
        skip = self._pos % LINK_CHUNK
        data = data[skip:skip + int(length)]
        self._pos += len(data)
        return data

    def seek(self, pos):
        self._pos = max(0, min(int(pos), self.size))
        return self._pos

    def close(self):
        pass            # mpv's close; the file is let go of with drop()

    def drop(self):
        with self._cond:
            self._dead = True
            self._chunks.clear()
            self._cond.notify_all()


_EBML_CLUSTER = 0x1F43B675
_EBML_SIMPLEBLOCK = 0xA3
_EBML_BLOCKGROUP = 0xA0
_EBML_CUETRACK = 0xF7
_EBML_CUERELATIVE = 0xF0


class _LinkIndex:
    """Where every keyframe of a link's file is: `times` and `places`, read
    from the file's own index (a Matroska's Cues, an MP4's sample tables)."""

    def __init__(self, stream):
        from . import torrent_engine as engine
        self._engine = engine
        self._video = None
        head = stream.bytes(0, LINK_HEAD)
        if head[:4] == b"\x1a\x45\xdf\xa3":
            points = self._matroska(stream, head)
            stream.frame_end = self._matroska_end
        else:
            points = self._mp4(stream)
            stream.frame_end = self._mp4_end
            stream.mp4 = True
        if len(points) < 2:
            raise ValueError("no index in it")
        points.sort()
        self.times = [time for time, _ in points]
        # (where it is read from, how far in it is): two keyframes can share a
        # cluster (Demon Slayer: Infinity Castle, three in one).
        self.places = [place for _, place in points]
        self.size = stream.size

    def _matroska(self, stream, head):
        """The video's cues. The SeekHead may name a second one at the tail
        that names the Cues (mkv_subs.cue_starts has the file that does)."""
        engine = self._engine
        children = engine._ebml_children
        uint = engine._ebml_uint
        base = scale = None
        found = {}

        def seeks(data, start, stop):
            for sub, a, b in children(data, start, stop):
                if sub != engine._EBML_SEEK:
                    continue
                name = place = None
                for leaf, x, y in children(data, a, b):
                    if leaf == engine._EBML_SEEKID:
                        name = uint(data, x, y - x)
                    elif leaf == engine._EBML_SEEKPOS:
                        place = uint(data, x, y - x)
                if name is not None and place is not None:
                    found.setdefault(name, base + place)

        for element, start, stop in children(head, 0, len(head)):
            if element == engine._EBML_SEGMENT:
                base = start
                break
        for element, start, stop in children(head, base, len(head)):
            if element == engine._EBML_SEEKHEAD:
                seeks(head, start, stop)
            elif element == engine._EBML_INFO:
                for leaf, a, b in children(head, start, stop):
                    if leaf == engine._EBML_TIMECODESCALE:
                        scale = uint(head, a, b - a)
        if engine._EBML_CUES not in found and engine._EBML_SEEKHEAD in found:
            at = found[engine._EBML_SEEKHEAD]
            second = stream.bytes(at, at + LINK_CHUNK)
            for element, start, stop in children(second, 0, len(second)):
                if element == engine._EBML_SEEKHEAD:
                    seeks(second, start, stop)
                break
        at = found[engine._EBML_CUES]
        first = stream.bytes(at, at + 16)
        _, start = engine._ebml_id(first, 0)
        length, start = engine._ebml_size(first, start)
        cues = stream.bytes(at, at + start + length)
        points = []
        for element, start, stop in children(cues, start, len(cues)):
            if element != engine._EBML_CUEPOINT:
                continue
            when = None
            for leaf, a, b in children(cues, start, stop):
                if leaf == engine._EBML_CUETIME:
                    when = uint(cues, a, b - a)
                elif leaf == engine._EBML_CUETRACKPOS:
                    track = place = None
                    inside = 0
                    for sub, x, y in children(cues, a, b):
                        if sub == _EBML_CUETRACK:
                            track = uint(cues, x, y - x)
                        elif sub == engine._EBML_CUECLUSTERPOS:
                            place = uint(cues, x, y - x)
                        elif sub == _EBML_CUERELATIVE:
                            inside = uint(cues, x, y - x)
                    # The first cue is the picture's; a subtitle's cues name
                    # clusters with no keyframe in them.
                    if self._video is None:
                        self._video = track
                    if (track == self._video and when is not None
                            and place is not None):
                        points.append((when * (scale or 1000000) / 1e9,
                                       (base + place, inside)))
        return points

    def _matroska_end(self, start, data, skip):
        """Where the keyframe's block ends in `data`, whose cluster begins at
        `skip`; None while that is not known yet."""
        engine = self._engine
        try:
            element, at = engine._ebml_id(data, skip)
            if element != _EBML_CLUSTER:
                return None
            _, at = engine._ebml_size(data, at)
            begins = at
            while at < len(data) - 24:
                here = at
                element, at = engine._ebml_id(data, at)
                length, at = engine._ebml_size(data, at)
                block = at
                if element == _EBML_BLOCKGROUP:
                    _, block = engine._ebml_id(data, block)
                    _, block = engine._ebml_size(data, block)
                if (element in (_EBML_SIMPLEBLOCK, _EBML_BLOCKGROUP)
                        and data[block] & 0x7F == self._video
                        and here - begins >= start[1]):
                    return at + length
                at += length
        except (IndexError, ValueError, TypeError):
            pass
        return None

    def _mp4(self, stream):
        engine = self._engine
        found = engine._mp4_find_moov(
            lambda at, count: stream.bytes(at, at + count), stream.size)
        if not found:
            raise ValueError("no moov")
        at, length = found
        track = engine._mp4_parse_moov(stream.bytes(at, at + length))
        sizes = track["sizes"]
        points = []
        for sample in track["sync"]:
            points.append((
                (track["dts"][sample] - track["edit_offset"]) / track["timescale"],
                (engine._mp4_sample_offset(track, sample),
                 sizes if isinstance(sizes, int) else sizes[sample])))
        return points

    def _mp4_end(self, start, _data, skip):
        return skip + start[1]

    def _slot(self, seconds):
        return max(0, bisect.bisect_right(self.times, seconds + 0.001) - 1)

    def keyframe(self, seconds):
        return self.times[self._slot(seconds)]

    def aim(self, seconds):
        """A time that can only mean the keyframe fetched for `seconds`. An MP4's
        index has the times frames are decoded at, 0.08-0.25s before they are
        shown on a RARBG one, so just past one mpv goes to the one before."""
        slot = self._slot(seconds)
        key = self.times[slot]
        if slot + 1 < len(self.times):
            return min(key + 0.4, (key + self.times[slot + 1]) / 2)
        return key + 0.4

    def place(self, seconds):
        return self.places[self._slot(seconds)]

    def exact_span(self, seconds):
        """The bytes from the keyframe to the frame at `seconds`, or None when
        that is more of the film than a picture is worth."""
        slot = self._slot(seconds)
        start, later = self.places[slot][0], slot + 1 < len(self.times)
        whole = (self.places[slot + 1][0] if later else self.size) - start
        length = (self.times[slot + 1] - self.times[slot]) if later else 10.0
        share = min(1.0, (seconds - self.times[slot]) / max(length, 0.1) + 0.1)
        end = min(self.size, start + int(whole * share) + LINK_STEP)
        return (start, end) if end - start <= LINK_EXACT_MAX else None


def _register_stream(mpv, player, open_stream):
    """Give `player` the preview:// scheme, served by `open_stream()`.

    Not python-mpv's register_stream_protocol: it copies every read into
    mpv's buffer a byte at a time in Python, and an MP4 is asked for in
    reads of up to 16.8MB - 751-823ms a picture on Family Guy S03E14,
    nearly all of it that loop. One memmove here, READ_BLOCK at most."""
    import ctypes
    live = {}

    def opened(_user, _uri, info):
        try:
            stream = open_stream()
        except Exception:
            return mpv.ErrorCode.LOADING_FAILED

        def read(_cookie, buffer, length):
            try:
                data = stream.read(min(int(length), READ_BLOCK))
                ctypes.memmove(buffer, data, len(data))
                return len(data)
            except Exception:
                return -1

        def seek(_cookie, offset):
            try:
                stream.seek(offset)
                return offset
            except Exception:
                return -1

        def close(_cookie):
            try:
                stream.close()
            except Exception:
                pass

        calls = (mpv.StreamReadFn(read), mpv.StreamSeekFn(seek),
                 mpv.StreamSizeFn(lambda _cookie: stream.size),
                 mpv.StreamCloseFn(close))
        info.contents.cookie = None
        (info.contents.read, info.contents.seek,
         info.contents.size, info.contents.close) = calls
        # Held for the child's life, not until close: mpv may still be inside
        # one when another file is opened, and they are a few hundred bytes.
        live[len(live)] = calls
        return 0

    live["open"] = mpv.StreamOpenFn(opened)
    player._preview_stream = live
    mpv._mpv_stream_cb_add_ro(player.handle, b"preview", None, live["open"])


_PLAIN = f"scale={GRAB_WIDTH}:-2:flags=bilinear"
# **An HDR film is brought down to the screen's range here**, after the scale,
# so it costs 400 pixels a row rather than 3840. Without it the picture is
# grey and flat: nothing else in this process maps it.
# **Its colours stated first**: a Dolby Vision film's matrix is "dolbyvision",
# which zscale answers with "no path between colorspaces" - no picture at all, on
# an 80GB Home Alone, and nothing said so.
_HDR = ("setparams=color_primaries=bt2020:color_trc=%s:colorspace=bt2020nc:range=tv,"
        + _PLAIN + ",zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,"
        "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


class _Grabber:
    """The child's mpv: one file, one picture at a time."""

    def __init__(self):
        from . import video_backend
        video_backend._load()
        import mpv
        self._spec = None
        self._link = self._index = self._stream = None
        self._restarted = threading.Event()
        self._ended = threading.Event()
        self._mpv = mpv.MPV(
            vo="null", ao="null", aid="no", sid="no", pause=True,
            keep_open="yes", idle="yes", ytdl=False, osc=False,
            load_scripts=False, audio_file_auto="no", sub_auto="no",
            # Nothing read past the picture: what is ahead of it is data
            # nobody will look at.
            cache="no", demuxer_readahead_secs=0, demuxer_max_bytes="4MiB",
            demuxer_max_back_bytes=0,
            # The corners cut that 400 pixels cannot show.
            vd_lavc_fast=True, vd_lavc_skiploopfilter="all",
            vd_lavc_threads=4, hwdec="no")
        _register_stream(mpv, self._mpv, self._open)

        @self._mpv.event_callback("playback-restart")
        def _restart(_event):
            self._restarted.set()

        @self._mpv.event_callback("end-file")
        def _end(_event):
            self._ended.set()

    def _open(self):
        spec = self._spec
        if self._link is not None:
            self._link.seek(0)
            return self._link
        if spec["kind"] == "file":
            return _FileStream(spec["url"])
        self._stream = _RangedStream(spec["url"], spec["headers"])
        return self._stream

    def _wait(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self._restarted.wait(0.05):
                return True
            if self._ended.is_set():
                return False
        return False

    def load(self, spec, at=0.0):
        """Open the file at `at`, which is where it is being played: a resumed
        torrent has the header and its seat on disk and not the opening, and a
        file opened at 0:00 there never showed a frame ("did not open", the
        frozen build on Family Guy S09E05, 19 December 2026)."""
        self._spec = spec
        if self._link is not None:
            self._link.drop()
        self._link = self._index = self._stream = None
        self._taken = deque(maxlen=200)     # where pictures have come from
        if spec["kind"] == "link":
            self._link = _LinkStream(spec["url"], spec["headers"])
            try:
                self._index = _LinkIndex(self._link)
                # Opened at its beginning, which the first round brought: an
                # anime's fonts are the exception, megabytes before the first
                # picture that mpv would read 256KB at a time.
                at = 0.0
                span = (0, min(self._index.places[0][0] + LINK_PART,
                               LINK_OPENING_MAX))
                self._link.order([], [span], [])
                self._link.wait(*span, 8.0)
            except Exception:
                self._index = None      # mpv finds its own way, a read at a time
        # The keyframe will do to open on: the exact frame is up to ten seconds
        # of the film more, on a link a read at a time.
        self._mpv["hr-seek"] = "no"
        self._mpv["start"] = f"{max(0.0, float(at)):.3f}"
        self._restarted.clear()
        self._mpv["vf"] = ""
        # A 4K picture is decoded on the card: in software its keyframe alone
        # is most of the wait.
        self._mpv["hwdec"] = "no"
        self._mpv.command("loadfile", "preview://file", "replace")
        self._ended.clear()         # the file being replaced ends too
        if not self._wait(10.0):
            return {"error": "did not open"}
        params = self._mpv.video_params or {}
        height = int(params.get("h") or 0)
        if not height:
            return {"error": "no picture in it"}
        try:
            profile = self._mpv._get_property(
                "current-tracks/video/dolby-vision-profile")
        except Exception:
            profile = None
        if profile == 5:
            # Its colours mean nothing without the Dolby metadata: the
            # pictures would be green and purple.
            return {"error": "Dolby Vision profile 5"}
        curve = {"pq": "smpte2084", "hlg": "arib-std-b67"}.get(
            str(params.get("gamma") or ""))
        hdr = curve is not None
        if height > EXACT_MAX_HEIGHT:
            self._mpv["hwdec"] = "d3d11va-copy"
        self._restarted.clear()
        self._mpv["vf"] = f"lavfi=[{_HDR % curve if hdr else _PLAIN}]"
        # **A new filter makes mpv seek to where it is, and say so** - which
        # the first picture then took for its own answer: the opening frame
        # filed under 6:40, and every picture after it one behind (26 of 80
        # first pictures, every load at 0:00, h_first.py). Waited out here.
        while self._restarted.wait(SETTLE_S):
            self._restarted.clear()
        self._mpv["hr-seek"] = "default"
        if self._index is not None:
            self._link.local = True
        if self._stream is not None:
            self._stream.local = True
        return {"duration": float(self._mpv.duration or 0.0),
                "height": height, "hdr": hdr,
                "size": self._link.size if self._index else 0,
                "keyframes": len(self._index.times) if self._index else 0}

    def stock(self, target, exact, times, most=LINK_PLANNED):
        """Fetch for `target` first and `times` after it, `most` of those at a
        time; which of them can be taken now."""
        link, index = self._link, self._index
        frames, spans, ready = [], [], None
        if target is not None:
            place = index.place(target)
            later = (index.exact_span(target)
                     if exact or exact_matters(target - index.keyframe(target),
                                               index.times[-1]) else None)
            if not exact:
                frames, ready = [place], link.have_frame(place)
            elif later is not None:
                ready = link.have(*later)
            # What the exact frame will want once the pointer has rested, in the
            # same round: one after the other they were 2.2s.
            spans = [later] if later else []
        places = [index.place(at) for at in times]
        link.most_planned = most
        link.order(frames, spans,
                   [place for place in places if not link.have_frame(place)])
        return {"ready": [at for at, place in zip(times, places)
                          if link.have_frame(place)],
                "target": ready, "failed": link.failed}

    def _go(self, seconds, exact=False):
        """Seek, and wait until that frame is out. Whether it is."""
        self._restarted.clear()
        self._ended.clear()
        self._mpv.seek(float(seconds), "absolute",
                       "exact" if exact else "keyframes")
        # With the bytes already here it answers in tens of milliseconds or not
        # at all, and everything else waits behind it.
        if not self._wait(6.0 if self._index is None else 2.5):
            return False
        # mpv answers the target itself for the time until a frame is out, so a
        # keyframe at exactly the time asked for is most likely no frame yet.
        if not exact and seconds and self._mpv.time_pos == float(seconds):
            self._restarted.clear()
            self._restarted.wait(SETTLE_S)
        return True

    def _astray(self, seconds):
        """Whether the frame on hand is not the keyframe of `seconds`: that one
        was cut short and dropped. Without an index all that can be said is that
        a keyframe is never after the place asked for."""
        at = self._mpv.time_pos or 0.0
        if self._index is None:
            return at > seconds + 0.5
        return abs(at - self._index.keyframe(seconds)) > 0.5

    def grab(self, seconds, exact):
        from PIL import Image
        # **By way of the beginning, in an MP4**, whose reader remembers the end
        # it met past the last picture: 39 of 40 after one were the film's last
        # frame. Going away clears that, for 10ms. (Blank bytes in place of an
        # end were tried first: the decoder then dropped the good frame with the
        # bad ones, 10 times in 40 on a RARBG x265.)
        source = self._link or self._stream
        around = source is not None and source.mp4
        aim = (seconds if exact or self._index is None
               else self._index.aim(seconds))
        for attempt in range(2 if around else 1):
            if around:
                # From 0:00 it reads on to the end of what is here, and a place
                # in the film's first minute is then past that "end" too: the
                # second time by way of a picture far off.
                self._go(max(self._taken, key=lambda at: abs(at - aim))
                         if attempt and self._taken else 0.0)
            if not self._go(aim, exact):
                return {"error": "no answer"}, b""
            if exact or not self._astray(seconds):
                break
        else:
            if self._index is not None:
                self._link.cut_short(self._index.place(seconds))
            return {"error": "cut short"}, b""
        if around and not exact:
            self._taken.append(aim)
        shot = self._mpv.command("screenshot-raw", "video", "bgr0")
        image = Image.frombytes("RGB", (shot["w"], shot["h"]), shot["data"],
                                "raw", "BGRX", shot["stride"])
        out = io.BytesIO()
        image.save(out, "JPEG", quality=JPEG_QUALITY)
        at = self._mpv.time_pos
        return ({"at": float(seconds if at is None else at),
                 "w": shot["w"], "h": shot["h"]}, out.getvalue())


def exact_matters(gap, duration):
    """Whether the frame `gap` seconds past its keyframe is worth having: not
    when that is less of the bar than half a pixel of it."""
    return max(EXACT_GAP_S, duration * EXACT_SHARE) < gap <= EXACT_MAX_GAP_S


def _send(sock, header, payload=b""):
    body = json.dumps(header).encode("utf-8")
    sock.sendall(struct.pack(">II", len(body), len(payload)) + body + payload)


def _recv(sock):
    """(header, payload), or None when the other side has gone."""
    def exactly(count):
        out = bytearray()
        while len(out) < count:
            chunk = sock.recv(count - len(out))
            if not chunk:
                return None
            out += chunk
        return bytes(out)
    sizes = exactly(8)
    if sizes is None:
        return None
    head, body = struct.unpack(">II", sizes)
    header = exactly(head)
    payload = exactly(body) if body else b""
    if header is None or payload is None:
        return None
    return json.loads(header.decode("utf-8")), payload


def serve(port):
    """The child. Ends when the app closes the socket."""
    if os.name == "nt":
        try:
            import ctypes
            kernel = ctypes.WinDLL("kernel32")
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            kernel.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
            kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000)  # below normal
        except Exception:
            pass
    sock = socket.create_connection(("127.0.0.1", int(port)), timeout=20)
    sock.settimeout(None)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    grabber = None
    while True:
        try:
            message = _recv(sock)
        except OSError:
            break
        if message is None:
            break
        ask, _ = message
        payload = b""
        started = time.perf_counter()
        try:
            if grabber is None:
                grabber = _Grabber()
            if ask.get("op") == "load":
                reply = grabber.load(ask["spec"], ask.get("at") or 0.0)
            elif ask.get("op") == "stock":
                reply = grabber.stock(ask.get("target"), bool(ask.get("exact")),
                                      ask["times"], ask.get("most", LINK_PLANNED))
            else:
                reply, payload = grabber.grab(ask["t"], bool(ask.get("exact")))
        except Exception as error:
            reply = {"error": f"{type(error).__name__}: {error}"[:200]}
        reply["ms"] = round((time.perf_counter() - started) * 1000.0, 1)
        try:
            _send(sock, reply, payload)
        except OSError:
            break
    from . import crash_log
    crash_log.clean_exit()
    # Not through mpv's teardown: a read it is blocked in would hold the exit.
    os._exit(0)


# ------------------------------------------------------------------ the app's side
class _Host:
    """The child process and its socket."""

    def __init__(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(SPAWN_TIMEOUT_S)
            command = [sys.executable]
            if not getattr(sys, "frozen", False):
                command.append(os.path.join(os.path.dirname(os.path.dirname(
                    os.path.abspath(__file__))), "main.py"))
            command += [HOST_FLAG, str(listener.getsockname()[1])]
            self.process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL,
                creationflags=0x08000000 if os.name == "nt" else 0)
            try:
                self.sock, _ = listener.accept()
            except OSError:
                self.process.kill()
                raise
        finally:
            listener.close()
        self.sock.settimeout(REPLY_TIMEOUT_S)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def ask(self, **message):
        _send(self.sock, message)
        answer = _recv(self.sock)
        if answer is None:
            raise OSError("the preview process went away")
        return answer

    def close(self):
        """The closed socket is what tells the child to go; a thread sees
        that it did, because the caller is the window's own."""
        for end in (lambda: self.sock.shutdown(socket.SHUT_RDWR),
                    self.sock.close):
            try:
                end()
            except OSError:
                pass

        def reap():
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()

        threading.Thread(target=reap, daemon=True,
                         name="seek-preview-reap").start()


class Pictures:
    """What has been fetched of one file, looked up by time.

    A keyframe's picture stands for every time from itself to the furthest
    position that answered with it; an exact one for its own moment."""

    def __init__(self):
        self.near = NEAR_S
        self._lock = threading.Lock()
        self._times = []            # sorted keyframe times
        self._keys = {}             # time -> [jpeg, furthest time it answers]
        self._exact = OrderedDict()  # tenths of a second -> jpeg

    def add_key(self, asked, at, jpeg):
        with self._lock:
            at = round(min(at, asked), 3)
            known = self._keys.get(at)
            if known is not None:
                known[1] = max(known[1], asked)
                return
            if len(self._times) >= CACHE_PICTURES:
                return
            bisect.insort(self._times, at)
            self._keys[at] = [jpeg, asked]

    def add_exact(self, asked, jpeg):
        with self._lock:
            self._exact[round(asked, 1)] = jpeg
            while len(self._exact) > CACHE_PICTURES // 2:
                self._exact.popitem(last=False)

    def __len__(self):
        return len(self._times)

    def rows(self):
        """Every keyframe's picture, thinned evenly to SHELF_PICTURES."""
        with self._lock:
            times = self._times
            if len(times) > SHELF_PICTURES:
                step = len(times) / SHELF_PICTURES
                times = [times[int(slot * step)] for slot in range(SHELF_PICTURES)]
            return [(at, self._keys[at][1], self._keys[at][0]) for at in times]

    def exact(self, seconds):
        with self._lock:
            return self._exact.get(round(seconds, 1))

    def covering(self, seconds):
        """(keyframe time, jpeg) known to be the answer for `seconds`."""
        with self._lock:
            index = bisect.bisect_right(self._times, seconds) - 1
            if index < 0:
                return None
            at = self._times[index]
            jpeg, furthest = self._keys[at]
            return (at, jpeg) if seconds <= furthest + 0.05 else None

    def best(self, seconds):
        """The picture to show now: (jpeg, whether it is the one wanted)."""
        found = self.exact(seconds)
        if found is not None:
            return found, True
        found = self.covering(seconds)
        if found is not None:
            return found[1], True
        with self._lock:
            index = bisect.bisect_right(self._times, seconds)
            near = [t for t in self._times[max(0, index - 1):index + 1]
                    if abs(t - seconds) <= self.near]
            if not near:
                return None, False
            return self._keys[min(near, key=lambda t: abs(t - seconds))][0], False


# **A film that was played before has its pictures already** - he goes back to the
# same one again and again, and every time was the first time. One file each, the
# oldest let go of past SHELF_BYTES.
SHELF_BYTES = 120 * 1024 * 1024
SHELF_PICTURES = 250


def _shelf(key):
    import hashlib
    from . import storage
    name = hashlib.sha1(key.encode("utf-8")).hexdigest() + ".bin"
    return storage.DATA_DIR / "seek_previews" / name


def shelf_load(key):
    """[(keyframe time, furthest time it answers, jpeg)] kept for `key`."""
    try:
        path = _shelf(key)
        data = path.read_bytes()
        length, = struct.unpack_from(">I", data)
        at, rows = 4 + length, []
        for when, furthest, size in json.loads(data[4:at]):
            rows.append((when, furthest, data[at:at + size]))
            at += size
        if at != len(data):
            return []
        os.utime(path)          # the oldest *played* is what goes first
        return rows
    except (OSError, ValueError, TypeError, struct.error):
        return []


def shelf_save(key, rows):
    try:
        path = _shelf(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        head = json.dumps([[a, b, len(jpeg)] for a, b, jpeg in rows]).encode()
        fresh = path.with_suffix(".tmp")
        fresh.write_bytes(struct.pack(">I", len(head)) + head
                          + b"".join(jpeg for _, _, jpeg in rows))
        os.replace(fresh, path)
        kept = sorted(path.parent.glob("*.bin"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        total = 0
        for old in kept:
            total += old.stat().st_size
            if total > SHELF_BYTES and old != path:
                old.unlink()
    except OSError:
        from . import logs
        logs.exception("the seek pictures could not be kept")


# A torrent whose pieces buy fewer pictures than this asks for the same file's
# link (PreviewSource._borrow), so many times, so far apart.
BORROW_BELOW = 60
BORROW_TRIES = 2
BORROW_GAP_S = 8.0


class _DiskSupply:
    """Where a file's bytes come from before a picture is taken of them. This
    one has them all; the other two are asked for what is missing."""

    failed = 0              # reads that brought nothing, for the log

    def plan(self, _duration):
        """Positions to have a picture of before anyone points at them, coarse
        to fine; None while that cannot be told yet."""
        return []

    def want(self, _target, _times, _exact=False):
        pass

    def ready(self, _seconds, _exact=False):
        return True

    def never(self, _seconds):
        return False

    def again(self, _seconds):
        """Whether a position that gave no picture is worth another try."""
        return False

    def done(self):
        pass


class _TorrentSupply(_DiskSupply):
    def __init__(self, info_hash, where):
        from . import torrent_engine
        self._engine, self._hash, self._where = torrent_engine, info_hash, where

    def plan(self, duration):
        return self._engine.storyboard(self._hash, duration)

    def want(self, target, times, _exact=False):
        self._engine.want_previews(
            self._hash, ([] if target is None else [target]) + times, self._where())

    def ready(self, seconds, _exact=False):
        return bool(self._engine.preview_ready(self._hash, seconds))

    def done(self):
        self._engine.end_preview(self._hash)


class _LinkSupply(_DiskSupply):
    """The child fetches for itself (_LinkStream); this says what."""

    def __init__(self, host, ahead, rate):
        self._host, self._ahead = host, ahead
        self._enough = min(LINK_AHEAD_S,
                           LINK_AHEAD_SHARE * 64 * 1024 * 1024 / max(rate, 1.0))
        self._tried = set()
        self._ready = set()
        self._target = None

    def plan(self, duration):
        from .torrent_engine import STORY_STEP_S, spread
        step = max(STORY_STEP_S, duration / LINK_PICTURES)
        slots = list(spread(max(1, int(duration / step))))
        return [(slot + 0.5) * step
                for slot in slots]

    def want(self, target, times, exact=False):
        asked = times[:48]
        # Nothing is buffered at all before the film's first frame: a few then,
        # which cost its opening nothing (h_startab.py), so the bar is not bare
        # when it appears. Running low later is another matter: none.
        ahead = self._ahead()
        reply, _ = self._host.ask(
            op="stock", target=target, exact=exact, times=asked,
            most=LINK_OPENING if ahead <= 0.0
            else LINK_PLANNED if ahead >= self._enough else 0)
        self._ready.difference_update(asked)
        self._ready.update(reply.get("ready") or ())
        self._target = (target, exact, reply.get("target"))
        self.failed = reply.get("failed") or 0

    def ready(self, seconds, exact=False):
        if self._target is not None and self._target[:2] == (seconds, exact):
            return bool(self._target[2])
        return not exact and seconds in self._ready

    def never(self, seconds):
        """Whether the exact frame is more of the film than is worth fetching."""
        return self._target == (seconds, True, None)

    def again(self, seconds):
        if seconds in self._tried:
            return False
        self._tried.add(seconds)
        self._ready.discard(seconds)
        return True


class PreviewSource:
    """Keeps `pictures` filled around wherever `want` last pointed.

    One thread, one request at a time, always for the latest position: a
    pointer sweeping the bar asks for hundreds and only the last is worth
    an answer. `on_picture()` is called on that thread."""

    def __init__(self, on_picture, where, ahead=lambda: 60.0):
        """`where()` is the playhead and `ahead()` the seconds buffered past it,
        both read from this class's own thread."""
        self._ahead = ahead
        self.pictures = Pictures()
        self._on_picture = on_picture
        self._where = where
        self._board = []            # positions still without a picture
        self._board_size = 0
        self._supply = _DiskSupply()
        # What this file's pictures are kept under, they themselves, and how
        # many of them are kept already (_keep).
        self._key, self._kept, self._shelved = None, self.pictures, 0
        self._cond = threading.Condition()
        self._spec = None
        self._loaded = None
        self._duration = 0.0
        self._height = 0
        self._target = None
        self._target_at = 0.0
        self._closed = False
        self._host = None
        self._failed = 0
        self._retry_at = 0.0
        self._told = None
        self._borrowing = False     # whether a link has been asked for
        self._grabs, self._refused = [], []
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="seek-preview")
        self._thread.start()

    # -- called from the window's thread --------------------------------
    def set_source(self, spec):
        """The file now playing, or None while there is none."""
        with self._cond:
            if spec == self._spec:
                return
            self._spec = spec
            self._borrowing = False
            self._target = None
            self._retry_at = 0.0
            self._failed = 0
            self.pictures = Pictures()
            self._cond.notify_all()

    def available(self):
        with self._cond:
            return self._spec is not None and self._failed < 2

    def want(self, seconds):
        with self._cond:
            if self._target != seconds:
                self._target = float(seconds)
                self._target_at = time.monotonic()
                self._cond.notify_all()

    def rest(self):
        """The pointer has left the bar: finish what is running, no more."""
        with self._cond:
            self._target = None
            self._cond.notify_all()

    def close(self):
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        host = self._host
        if host is not None:
            host.close()        # ends a read the thread is blocked in

    # -- the thread ------------------------------------------------------
    def _still(self, target):
        return not self._closed and self._target == target

    def _pause(self, target, seconds):
        """Sleep unless the pointer moves; whether it is still at `target`."""
        with self._cond:
            self._cond.wait_for(lambda: not self._still(target), seconds)
            return self._still(target)

    def _run(self):
        from . import logs
        while True:
            with self._cond:
                self._cond.wait_for(
                    lambda: self._closed or self._spec != self._loaded
                    or self._target is not None or self._board or self._board is None
                    or self._retry_at)
                if self._closed:
                    break
                spec, target = self._spec, self._target
                pictures = self.pictures
            try:
                if spec != self._loaded:
                    self._load(spec)
                elif self._failed >= 2 or spec is None:
                    self._pause(target, 1.0)
                elif self._retry_at:
                    self._pause(target, max(0.05, self._retry_at - time.monotonic()))
                    if time.monotonic() >= self._retry_at:
                        self._retry_at, self._loaded = 0.0, None
                elif target is None:
                    self._stock(spec, pictures, None)
                else:
                    self._serve_target(spec, pictures, target)
            except Exception as error:
                if self._closed:
                    break
                self._failed += 1
                logs.info(f"seek preview: {type(error).__name__}: {error}")
                if self._host is not None:
                    self._host.close()
                self._host, self._loaded = None, None
                if self._failed >= 2:
                    self._loaded = self._spec       # given up on this file
        self._say_cost()
        self._keep()
        if self._host is not None:
            self._host.close()

    def _load(self, spec):
        from . import logs
        self._say_cost()
        self._keep()
        self._board = []
        if spec is None:
            self._loaded = None
            return
        started = time.perf_counter()
        if self._host is None:
            self._host = _Host()
            if self._closed:
                return
        spawned = time.perf_counter()
        reply, _ = self._host.ask(op="load", spec=spec, at=self._where())
        self._loaded = spec
        if reply.get("error"):
            # What is missing of a torrent may be here in a moment.
            again = spec["kind"] == "engine"
            if spec.get("instead_of"):
                with self._cond:
                    if self._spec is spec:
                        self._spec = spec["instead_of"]
            elif again:
                self._ask_for_link(spec)
                self._retry_at = time.monotonic() + OPEN_RETRY_S
            else:
                self._failed = 2
            if self._told != spec:      # once a file, not every three seconds
                self._told = spec
                logs.info(f"seek preview: {spec['kind']} - {reply['error']}; "
                          + ("trying again" if again else "no pictures for it"))
            return
        self._duration = float(reply["duration"])
        self._height = int(reply["height"])
        self._board_size = 0
        self.pictures.near = max(NEAR_S, self._duration * NEAR_SHARE)
        self._supply = (_TorrentSupply(spec["hash"], self._where)
                        if spec["kind"] == "engine"
                        else _LinkSupply(self._host, self._ahead,
                                         reply["size"] / max(self._duration, 1.0))
                        if spec["kind"] == "link" and reply.get("size")
                        else _DiskSupply())
        self._board = None          # planned when there is nothing else to do
        self._key = self._name(spec, reply)
        self._kept = self.pictures
        rows = shelf_load(self._key)
        for at, furthest, jpeg in rows:
            self.pictures.add_key(furthest, at, jpeg)
        self._shelved = len(rows)
        if rows:
            self._on_picture()
        logs.info(f"seek preview: {spec['kind']} open, process "
                  f"{(spawned - started) * 1000:.0f}ms, file {reply['ms']:.0f}ms, "
                  f"{self._height} lines{', HDR' if reply.get('hdr') else ''}"
                  + (f", {reply['keyframes']} keyframes" if reply.get("keyframes")
                     else ", no index" if spec["kind"] == "link" else "")
                  + (f", {len(rows)} pictures kept from before" if rows else ""))

    @staticmethod
    def _name(spec, reply):
        """What this file's pictures are kept under. A debrid link is new every
        time, so its file's name and size; a torrent's hash and which file."""
        if spec["kind"] == "engine":
            from . import torrent_engine
            return f"{spec['hash']}/{torrent_engine.playing_index(spec['hash'])}"
        if spec["kind"] == "link":
            name = spec["url"].split("?")[0].rsplit("/", 1)[-1]
            return f"{name}/{reply.get('size')}/{reply['duration']}"
        return f"{spec['url']}/{os.path.getsize(spec['url'])}"

    def _keep(self):
        """Put this file's pictures away for the next time it is played."""
        key, self._key = self._key, None
        rows = self._kept.rows() if key else []
        if len(rows) > self._shelved:
            shelf_save(key, rows)

    def _say_cost(self):
        """One line a file: how many pictures and what one cost."""
        from . import logs
        refused, self._refused = self._refused, []
        if refused:
            logs.info(f"seek preview: {len(refused)} pictures could not be taken, "
                      f"the last: {refused[-1]}")
        if self._grabs:
            spent = sorted(self._grabs)
            logs.info(f"seek preview: {len(spent)} pictures, median "
                      f"{spent[len(spent) // 2]:.0f}ms, worst {spent[-1]:.0f}ms"
                      + (f", {self._supply.failed} reads failed"
                         if self._supply.failed else ""))
        self._grabs = []

    def _grab(self, pictures, seconds, exact=False):
        reply, jpeg = self._host.ask(op="grab", t=seconds, exact=exact)
        if reply.get("error") or not jpeg:
            self._refused.append(str(reply.get("error")))
            return False
        self._grabs.append(reply["ms"])
        if exact:
            pictures.add_exact(seconds, jpeg)
        else:
            pictures.add_key(seconds, reply["at"], jpeg)
        return True

    def _serve_target(self, spec, pictures, target):
        supply = self._supply
        if pictures.covering(target) is None and pictures.exact(target) is None:
            if not supply.ready(target) and not self._fetch(spec, pictures, target):
                return
            if not self._grab(pictures, target):
                self._pause(target, 0.5)        # unreadable just there
                return
            self._on_picture()
        if not self._pause(target, REST_S):
            return
        found = pictures.covering(target)
        if (found is not None and pictures.exact(target) is None
                and self._height <= EXACT_MAX_HEIGHT
                and exact_matters(target - found[0], self._duration)
                and (supply.ready(target, True)
                     or self._fetch(spec, pictures, target, exact=True))):
            if self._grab(pictures, target, exact=True):
                self._on_picture()
        self._fill(pictures, target)
        # Everything near is in: the rest of the film, then nothing to do until
        # the pointer moves.
        if self._still(target):
            self._stock(spec, pictures, target)
            self._pause(target, 5.0)

    def _plan(self, spec):
        """Which positions to have pictures of before anyone points at them.
        Left None while the file's seek index has not arrived - on a slow swarm
        that is well after the first frame - and asked again."""
        from . import logs
        self._board = self._supply.plan(self._duration)
        if not self._board:
            return self._board is not None
        self._board_size, self._board_at = len(self._board), time.monotonic()
        logs.info(f"seek preview: {self._board_size} pictures planned over "
                  f"{self._duration:.0f}s")
        if spec["kind"] == "engine" and self._board_size < BORROW_BELOW:
            self._ask_for_link(spec)
        return True

    def _ask_for_link(self, spec):
        if not self._borrowing:
            self._borrowing = True
            threading.Thread(target=self._borrow, args=(spec,), daemon=True,
                             name="seek-preview-link").start()

    def _near(self):
        """How far from the pointer a picture may stand in for its own."""
        near = max(NEAR_S, self._duration * NEAR_SHARE)
        # While the bar is filling, or where a heavy torrent could afford only a
        # few, up to half way to the next one - and never past STAND_IN_SHARE of
        # the film. From anywhere was tried: one picture had come, and The
        # Holiday showed it at 0:13, 1:12 and 1:58.
        return max(near, min(
            self._duration * STAND_IN_SHARE,
            0.6 * self._duration / max(1, len(self.pictures))))

    def _borrow(self, spec):
        """The pictures of a heavy torrent, from the debrid service's copy of
        the same file. The Odyssey's 48GB remux in 8MB pieces: 32 pictures were
        all it could afford and the swarm, behind the film itself, could spare
        none. Byte for byte the same file or not at all."""
        from . import debrid, logs, net, torrent_engine
        size = torrent_engine.chosen_file_size(spec["hash"])
        for attempt in range(BORROW_TRIES):
            if attempt:
                time.sleep(BORROW_GAP_S)
            if self._closed or self._spec is not spec or not debrid.available():
                return
            try:
                got = debrid.playable_url(
                    spec["hash"], season=spec.get("season"),
                    episode=spec.get("episode"), title=spec.get("title"),
                    deadline=net.deadline_in(8.0))
            except Exception:
                got = None
            if got and got.get("url") and size and got.get("size") == size:
                with self._cond:
                    if self._spec is spec:
                        self._spec = {"kind": "link", "url": got["url"],
                                      "headers": {}, "instead_of": spec}
                        self._cond.notify_all()
                logs.info("seek preview: a heavy torrent - its pictures come "
                          "from the same file's link")
                return

    def _stock(self, spec, pictures, target):
        """Work through the plan until the pointer moves or it is done."""
        from . import logs
        if self._board is None and not self._plan(spec):
            self._pause(target, 1.0)
            return
        while self._board and self._still(target) and self._spec == spec:
            self._collect(spec, pictures, target)
            if not self._still(target) or self._spec != spec:
                return
            if not self._board:
                pictures.near = self._near()
                self._supply.done()
                logs.info(f"seek preview: all {self._board_size} planned "
                          f"pictures in after "
                          f"{time.monotonic() - self._board_at:.0f}s")
                return
            self._supply.want(None, self._board)
            self._pause(target, WANT_POLL_S)

    def _collect(self, spec, pictures, target, limit=None):
        """Take the planned pictures whose bytes have landed, the ones nearest
        the pointer first, until it moves."""
        board = self._board or []
        pictures.near = self._near()
        waiting = (list(board) if target is None
                   else sorted(board, key=lambda at: abs(at - target)))
        taken = 0
        for at in waiting:
            if not self._still(target) or self._spec != spec or taken == limit:
                return
            if pictures.covering(at) is not None:
                self._board.remove(at)
            elif self._supply.ready(at):
                # Off the plan whatever comes of it: a position that cannot be
                # read must not be asked for for ever.
                self._board.remove(at)
                taken += 1
                if not self._grab(pictures, at):
                    if self._supply.again(at):
                        self._board.append(at)
                elif target is not None:
                    self._on_picture()

    def _fetch(self, spec, pictures, target, exact=False):
        """Wait for the bytes of this position, with the plan behind it so what
        brings them stays busy. False when the pointer moved on."""
        if not exact and not self._pause(target, WANT_REST_S):
            return False
        supply = self._supply
        while self._still(target):
            if self._board is None:
                self._plan(spec)
            supply.want(target, self._board or [], exact)
            if supply.ready(target, exact):
                return True
            if exact and supply.never(target):
                return False
            # One nearer than what is showing may have come meanwhile.
            self._collect(spec, pictures, target, limit=2)
            if not self._pause(target, WANT_POLL_S):
                return False
        return False

    def _fill(self, pictures, target):
        """The pictures next to this one, outwards, until the pointer moves."""
        step = max(FILL_MIN_STEP_S, self._duration / FILL_CELLS)
        for ring in range(1, FILL_REACH + 1):
            for side in (ring, -ring):
                at = target + side * step
                if not 0.0 <= at <= self._duration - 1.0:
                    continue
                if not self._still(target):
                    return
                if pictures.covering(at) is None and self._supply.ready(at):
                    self._grab(pictures, at)
