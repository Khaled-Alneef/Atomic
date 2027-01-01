"""Read a subtitle track out of a Matroska file, without any other app.

The owner, 4 September 2026: *"if there is En embedded then add it as an
option so that AI can translate from, not just Opensubtitles!"* - a
release that already carries an English track should be able to feed the
Arabic translator, instead of the player going out to OpenSubtitles for
text the file is holding.

**Why this is written rather than shelled out to.** Every other way of
getting those lines needs a second program installed - ffmpeg,
mkvextract - and `.claude/rules/integrations.md` is explicit that Atomic
has to work on a clean machine with nothing beside it. libmpv is bundled
and plays the track happily but publishes only the line currently on
screen (`sub-text`), which is no use for translating a whole episode. So
the container is read here: a subtitle track is text in a handful of
elements, and the parts of Matroska needed to find them are small.

Deliberately narrow. It reads only what a subtitle needs - the track
list, the timestamp scale, and the blocks of one track - and it walks
clusters top to bottom rather than using the Cues index, because a
subtitle track's blocks are spread through the file either way. Anything
it does not understand is skipped by its own declared size, which is what
makes an unknown element harmless.
"""

import io
import os
import struct
import time

# Only the elements this needs. Everything else is skipped by its size.
_SEGMENT = 0x18538067
_INFO = 0x1549A966
_TIMESTAMP_SCALE = 0x2AD7B1
_DURATION = 0x4489
_TRACKS = 0x1654AE6B
_TRACK_ENTRY = 0xAE
_TRACK_NUMBER = 0xD7
_TRACK_TYPE = 0x83
_CODEC_ID = 0x86
_CODEC_PRIVATE = 0x63A2
_LANGUAGE = 0x22B59C
_LANGUAGE_IETF = 0x22B59D
_NAME = 0x536E
_CLUSTER = 0x1F43B675
_CLUSTER_TIME = 0xE7
_SIMPLE_BLOCK = 0xA3
_BLOCK_GROUP = 0xA0
_BLOCK = 0xA1
_BLOCK_DURATION = 0x9B

# The containers this walks into rather than skipping over.

_SUBTITLE_TRACK = 0x11

# The text codecs a subtitle track can be. Anything else - a bitmap
# track, PGS or VobSub - carries pictures, not lines, and is not offered.
_TEXT_CODECS = ("S_TEXT/UTF8", "S_TEXT/ASS", "S_TEXT/SSA", "S_TEXT/WEBVTT")

# How long a whole-file walk may take. A subtitle track's blocks run the
# length of the file, so this reads all of it - 1.4 GB of local disk is a
# few seconds, and a file that is still downloading is not worth waiting
# on (see usable).
DEFAULT_BUDGET_S = 25.0


def _read_vint(stream, keep_marker=False):
    """One EBML variable-length integer, or None at end of stream."""
    first = stream.read(1)
    if not first:
        return None
    value = first[0]
    if value == 0:
        return None                 # not a valid length descriptor
    length = 1
    mask = 0x80
    while not value & mask:
        mask >>= 1
        length += 1
    number = value if keep_marker else value & (mask - 1)
    rest = stream.read(length - 1)
    if len(rest) != length - 1:
        return None
    for byte in rest:
        number = (number << 8) | byte
    return number


def _read_uint(data):
    number = 0
    for byte in data:
        number = (number << 8) | byte
    return number


def _walk(stream, end, deadline):
    """Yield `(element_id, size, data_offset)` for one level.

    `data` is not read here: a cluster is megabytes and only the blocks
    of one track are ever wanted."""
    while stream.tell() < end:
        if deadline and time.monotonic() > deadline:
            return
        element = _read_vint(stream, keep_marker=True)
        if element is None:
            return
        size = _read_vint(stream)
        if size is None:
            return
        start = stream.tell()
        # An unknown-size element (all size bits set) runs to the end of
        # its parent - live-muxed files do this for the Segment.
        if size >= (1 << 56) - 1:
            size = end - start
        yield element, size, start
        stream.seek(start + size)


def _tracks_from(stream, end, deadline):
    found = []
    for element, size, start in _walk(stream, end, deadline):
        if element != _TRACK_ENTRY:
            continue
        entry = {"number": 0, "type": 0, "codec": "", "lang": "",
                 "title": "", "private": b""}
        for child, child_size, child_start in _walk(
                stream, start + size, deadline):
            data = stream.read(child_size) if child_size < 1 << 20 else b""
            if child == _TRACK_NUMBER:
                entry["number"] = _read_uint(data)
            elif child == _TRACK_TYPE:
                entry["type"] = _read_uint(data)
            elif child == _CODEC_ID:
                entry["codec"] = data.decode("ascii", "replace").strip("\0")
            elif child == _CODEC_PRIVATE:
                entry["private"] = data
            elif child in (_LANGUAGE, _LANGUAGE_IETF):
                entry["lang"] = (entry["lang"]
                                 or data.decode("ascii", "replace").strip("\0"))
            elif child == _NAME:
                entry["title"] = data.decode("utf-8", "replace").strip("\0")
            stream.seek(child_start + child_size)
        if entry["number"]:
            found.append(entry)
    return found


def _open(source):
    """`(stream, segment_start, segment_end)`.

    `source` is a path, or an already open stream with a `length()` -
    helpers/remote_file.RangeFile, a debrid link read where it is (13
    December 2026). A stream handed in belongs to the caller and is not
    closed here (`_close`)."""
    if hasattr(source, "read"):
        stream = source
        size = stream.length()
        stream.seek(0)          # the caller may have read the magic already
    else:
        stream = open(source, "rb")
        size = os.path.getsize(source)
    header_end = size
    # Step over the EBML header to reach the Segment.
    for element, element_size, start in _walk(stream, size, None):
        if element == _SEGMENT:
            return stream, start, start + element_size
    _close(stream, source)
    return None, 0, header_end


def _close(stream, source):
    """Close what _open opened, never a stream the caller handed in."""
    if stream is None or stream is source:
        return
    try:
        stream.close()
    except Exception:
        pass


def list_tracks(path):
    """Every *text* subtitle track in this file.

    `[{number, lang, title, codec}]`, in the file's own order. Empty for
    anything that is not a readable Matroska - a partly downloaded file,
    an mp4, a URL - which is the honest answer and the one the caller
    treats as "nothing to offer"."""
    stream = None
    try:
        stream, start, end = _open(path)
        if stream is None:
            return []
        deadline = time.monotonic() + 8.0      # the track list is near the top
        for element, size, offset in _walk(stream, end, deadline):
            if element == _CLUSTER:
                # The head is over. Past here is media, and walking it
                # over a remote link would be a request per cluster.
                return []
            if element != _TRACKS:
                continue
            rows = _tracks_from(stream, offset + size, deadline)
            return [{"number": t["number"], "lang": t["lang"],
                     "title": t["title"], "codec": t["codec"]}
                    for t in rows
                    if t["type"] == _SUBTITLE_TRACK
                    and t["codec"].upper() in _TEXT_CODECS]
        return []
    except Exception:
        return []
    finally:
        _close(stream, path)


_SEEK_HEAD = 0x114D9B74
_SEEK = 0x4DBB
_SEEK_ID = 0x53AB
_SEEK_POSITION = 0x53AC
_CUES = 0x1C53BB6B
_CUE_POINT = 0xBB
_VIDEO_TRACK = 1
_CUE_TIME = 0xB3
_CUE_TRACK_POSITIONS = 0xB7
_CUE_TRACK = 0xF7
_CUE_CLUSTER = 0xF1
# mkvmerge writes how long each subtitle line stays up beside its start -
# present on every cue of every file in his stream cache (13 December
# 2026: 1,918 of 1,918 on the Hobbit BONE release, all of Family Guy,
# BoJack, Silicon Valley, Witch Hat Atelier, FMA, Game of Thrones), and
# equal to the blocks' own durations. It is what lets subtitle sync score
# how much of the time two subtitles are both on screen, not only whether
# their lines start together (sub_sync.cue_overlap).
_CUE_DURATION = 0xB2
# A line with no CueDuration is taken to stay up this long.
DEFAULT_LINE_S = 2.0
# A Cues element past this is a broken size field: a 28-minute episode
# with nine subtitle tracks measured 133,233 bytes.
_CUES_CAP = 32 * 1024 * 1024


def _seek_targets(stream, start, size, segment_start, deadline):
    """{element id: absolute offset} from one SeekHead."""
    found = {}
    for element, element_size, offset in _walk(stream, start + size, deadline):
        if element != _SEEK:
            continue
        seek_id = seek_pos = None
        for child, child_size, child_start in _walk(
                stream, offset + element_size, deadline):
            data = stream.read(child_size) if child_size <= 8 else b""
            if child == _SEEK_ID:
                seek_id = _read_uint(data)
            elif child == _SEEK_POSITION:
                seek_pos = _read_uint(data)
            stream.seek(child_start + child_size)
        if seek_id is not None and seek_pos is not None:
            found.setdefault(seek_id, segment_start + seek_pos)
    return found


def cue_starts(path, numbers=None, budget_s=4.0):
    """{track number: [start seconds]} - cue_lines without the ends."""
    return {track: [start for start, _end in lines]
            for track, lines in cue_lines(path, numbers, budget_s).items()}


def cue_lines(path, numbers=None, budget_s=4.0, clusters=None):
    """{track number: [start seconds, ...]} for the text subtitle tracks,
    read off the Cues index alone. Empty when the file has no such index.

    **Why the index and not the clusters (17 November 2026).** Subtitle
    sync (helpers/sub_sync) needs the times this file's own lines start
    at, and needs them while the episode is still arriving. mkvmerge
    writes a cue point for *every* subtitle block, so the index already
    holds every line's start: his Silicon Valley S04E08 (TURG, 730MB)
    carries 703 cue points for its English SDH track, the first at
    5.88s - the same times ffmpeg extracts from the blocks. The index is
    133KB at the file's tail, which the engine fetches before playback
    (_index_pieces), while the blocks run the whole length of the file
    and a top-to-bottom walk stops at the first hole.

    **The SeekHead can be two hops.** That file's first SeekHead is 17
    bytes and names only a second SeekHead at the tail, which is where
    the Cues are named. torrent_engine._matroska_layout does not follow
    the hop and answers None for this file; this does.

    A file still downloading reads as zeros where it has no bytes, and a
    zero is not a valid EBML length, so an index not yet on disk walks
    to nothing rather than to garbage.

    `clusters`, a dict, is filled with {seconds: where that cluster begins}
    for the wanted tracks, and the file's own time scale under "scale"."""
    stream = None
    try:
        stream, start, end = _open(path)
        if stream is None:
            return {}
        deadline = time.monotonic() + float(budget_s)
        if numbers is None:
            numbers = [t["number"] for t in list_tracks(path)]
        wanted = set(int(n) for n in numbers or ())
        if not wanted:
            return {}
        # list_tracks above may have moved a stream that was handed in.
        stream.seek(start)
        scale = 1_000_000
        targets = {}
        heads_read = set()
        for element, size, offset in _walk(stream, end, deadline):
            if element == _INFO:
                for child, child_size, child_start in _walk(
                        stream, offset + size, deadline):
                    if child == _TIMESTAMP_SCALE:
                        scale = _read_uint(stream.read(child_size)) or scale
                    stream.seek(child_start + child_size)
            elif element == _SEEK_HEAD:
                heads_read.add(offset)
                for key, value in _seek_targets(stream, offset, size,
                                                start, deadline).items():
                    targets.setdefault(key, value)
            elif element == _CLUSTER:
                break           # the head is over; the rest is media
        # Follow a SeekHead that names another SeekHead (at most twice).
        for _ in range(2):
            if _CUES in targets or _SEEK_HEAD not in targets:
                break
            at = targets.pop(_SEEK_HEAD)
            stream.seek(at)
            element = _read_vint(stream, keep_marker=True)
            size = _read_vint(stream)
            if element != _SEEK_HEAD or not size or size > 1 << 20:
                break
            body = stream.tell()
            if body in heads_read:
                break
            heads_read.add(body)
            for key, value in _seek_targets(stream, body, size, start,
                                            deadline).items():
                targets.setdefault(key, value)
        segment = start             # `start` is a line's, further down
        if _CUES not in targets:
            return {}
        stream.seek(targets[_CUES])
        element = _read_vint(stream, keep_marker=True)
        size = _read_vint(stream)
        if element != _CUES or not size or size > _CUES_CAP:
            return {}
        cues = io.BytesIO(stream.read(size))
        found = {}
        for element, size, offset in _walk(cues, len(cues.getbuffer()), deadline):
            if element != _CUE_POINT:
                continue
            when = None
            tracks = []
            for child, child_size, child_start in _walk(
                    cues, offset + size, deadline):
                if child == _CUE_TIME:
                    when = _read_uint(cues.read(child_size))
                elif child == _CUE_TRACK_POSITIONS:
                    track = duration = cluster = None
                    for kid, kid_size, kid_start in _walk(
                            cues, child_start + child_size, deadline):
                        if kid == _CUE_TRACK:
                            track = _read_uint(cues.read(kid_size))
                        elif kid == _CUE_DURATION:
                            duration = _read_uint(cues.read(kid_size))
                        elif kid == _CUE_CLUSTER:
                            cluster = _read_uint(cues.read(kid_size))
                        cues.seek(kid_start + kid_size)
                    if clusters is not None and track in wanted \
                            and cluster is not None and when is not None:
                        clusters["scale"] = scale
                        clusters[when * scale / 1e9] = segment + cluster
                    if track is not None:
                        tracks.append((track, duration))
                cues.seek(child_start + child_size)
            if when is None:
                continue
            for track, duration in tracks:
                if track in wanted:
                    start = round(when * scale / 1e9, 3)
                    length = (duration * scale / 1e9) if duration else DEFAULT_LINE_S
                    found.setdefault(track, {})[start] = round(start + length, 3)
        return {track: sorted(lines.items()) for track, lines in found.items()}
    except Exception:
        return {}
    finally:
        _close(stream, path)


def runtime(path, budget_s=1.0) -> float:
    """How long the file runs, in seconds, as its header says it. 0 when it
    does not. Only the head is read, so a file still arriving answers too."""
    stream = None
    try:
        stream, start, end = _open(path)
        if stream is None:
            return 0.0
        deadline = time.monotonic() + float(budget_s)
        for element, size, offset in _walk(stream, end, deadline):
            if element == _CLUSTER:
                break
            if element != _INFO:
                continue
            scale, ticks = 1000000, 0.0
            for child, child_size, _at in _walk(stream, offset + size, deadline):
                if child == _TIMESTAMP_SCALE:
                    scale = _read_uint(stream.read(child_size)) or scale
                elif child == _DURATION and child_size in (4, 8):
                    ticks = struct.unpack(">f" if child_size == 4 else ">d",
                                          stream.read(child_size))[0]
            return ticks * scale / 1e9
    except Exception:
        pass
    finally:
        _close(stream, path)
    return 0.0


def video_keyframes(path, budget_s=4.0):
    """The picture track's keyframe times, off the same index as cue_lines.
    Empty when the file has none, or has not got it on disk yet."""
    stream = None
    try:
        stream, start, end = _open(path)
        if stream is None:
            return []
        deadline = time.monotonic() + float(budget_s)
        number = None
        for element, size, offset in _walk(stream, end, deadline):
            if element == _CLUSTER:
                break
            if element == _TRACKS:
                number = next((t["number"] for t in
                               _tracks_from(stream, offset + size, deadline)
                               if t["type"] == _VIDEO_TRACK), None)
                break
        if number is None:
            return []
        return [when for when, _end in
                cue_lines(stream, [number], budget_s).get(number, [])]
    except Exception:
        return []
    finally:
        _close(stream, path)


def frame_sizes(path, spans, budget_s=4.0):
    """For each (from, to) in `spans`, the picture's [(seconds, bytes)] in
    order, or None where that stretch is not all on disk. Only the blocks'
    headers are read, never a picture. For a file on this disk: over a link
    every step would be a request."""
    out = [None] * len(spans)
    stream = None
    try:
        number = next((t["number"] for t in _all_tracks(path)
                       if t["type"] == _VIDEO_TRACK), None)
        if number is None:
            return out
        clusters = {}
        cue_lines(path, [number], budget_s, clusters)
        scale = clusters.pop("scale", 0)
        if not clusters:
            return out
        stream, _start, end = _open(path)
        deadline = time.monotonic() + float(budget_s)
        for index, (low, high) in enumerate(spans):
            before = [t for t in clusters if t <= low]
            stream.seek(clusters[max(before) if before else min(clusters)])
            frames, whole = [], False
            for element, size, offset in _walk(stream, end, deadline):
                if element != _CLUSTER:
                    continue
                base = 0
                for child, child_size, child_start in _walk(
                        stream, offset + size, deadline):
                    if child == _CLUSTER_TIME:
                        base = _read_uint(stream.read(child_size))
                        continue
                    if child == _BLOCK_GROUP:
                        for kid, kid_size, _at in _walk(
                                stream, child_start + child_size, deadline):
                            if kid == _BLOCK:
                                child, child_size = kid, kid_size
                                break
                    if child not in (_SIMPLE_BLOCK, _BLOCK):
                        continue
                    if _read_vint(stream) != number:
                        continue
                    header = stream.read(2)
                    when = (base + int.from_bytes(header, "big", signed=True)
                            ) * scale / 1e9
                    frames.append((when, child_size))
                # A hole reads as zeros and ends the walk short of the
                # cluster's own end.
                if stream.tell() < offset + size:
                    break
                if base * scale / 1e9 > high:
                    whole = True
                    break
            else:
                whole = stream.tell() >= end
            if whole:
                out[index] = sorted(f for f in frames if low <= f[0] <= high)
        return out
    except Exception:
        return out
    finally:
        _close(stream, path)


def _all_tracks(path):
    """Every track of the file, not only the text ones."""
    stream = None
    try:
        stream, _start, end = _open(path)
        deadline = time.monotonic() + 4.0
        for element, size, offset in _walk(stream, end, deadline):
            if element == _TRACKS:
                return _tracks_from(stream, offset + size, deadline)
            if element == _CLUSTER:
                break
        return []
    except Exception:
        return []
    finally:
        _close(stream, path)


def _srt_time(seconds):
    if seconds < 0:
        seconds = 0.0
    whole = int(seconds)
    ms = int(round((seconds - whole) * 1000))
    if ms == 1000:
        whole, ms = whole + 1, 0
    return f"{whole // 3600:02d}:{whole // 60 % 60:02d}:{whole % 60:02d},{ms:03d}"


def _ass_text(payload):
    """The visible text of an ASS block.

    A Matroska ASS block is the Dialogue line **without** its
    "Dialogue:" prefix and without the start/end fields - those are the
    block's own timestamps - so it reads
    `ReadOrder,Layer,Style,Name,MarginL,MarginR,MarginV,Effect,Text`.
    Nine fields, and only the last may contain commas."""
    parts = payload.split(",", 8)
    text = parts[8] if len(parts) == 9 else payload
    # Drawing and override tags: {\an8}, {\pos(..)} and the like say
    # where and how, never what.
    out, depth = [], 0
    for char in text:
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(char)
    return "".join(out).replace("\\N", "\n").replace("\\n", "\n").strip()


def extract_srt(path, number, budget_s=DEFAULT_BUDGET_S):
    """One track's lines as SRT text, or "".

    SRT because helpers/subtitles.parse already reads it, so the
    translator, the .ass writer and the player's own loader all take this
    without learning a new shape."""
    stream = None
    try:
        stream, start, end = _open(path)
        if stream is None:
            return ""
        deadline = time.monotonic() + float(budget_s or DEFAULT_BUDGET_S)
        scale = 1_000_000                    # Matroska's default: nanoseconds
        codec = ""
        for track in list_tracks(path):
            if track["number"] == number:
                codec = track["codec"].upper()
                break
        cues = []
        for element, size, offset in _walk(stream, end, deadline):
            if element == _INFO:
                for child, child_size, child_start in _walk(
                        stream, offset + size, deadline):
                    if child == _TIMESTAMP_SCALE:
                        scale = _read_uint(stream.read(child_size)) or scale
                    stream.seek(child_start + child_size)
            elif element == _CLUSTER:
                cluster_time = 0
                for child, child_size, child_start in _walk(
                        stream, offset + size, deadline):
                    if child == _CLUSTER_TIME:
                        cluster_time = _read_uint(stream.read(child_size))
                    elif child in (_SIMPLE_BLOCK, _BLOCK):
                        cue = _block(stream, child_size, cluster_time,
                                     scale, number, codec)
                        if cue:
                            cues.append(cue)
                    elif child == _BLOCK_GROUP:
                        duration = 0
                        pending = None
                        for kid, kid_size, kid_start in _walk(
                                stream, child_start + child_size, deadline):
                            if kid == _BLOCK:
                                pending = _block(stream, kid_size, cluster_time,
                                                 scale, number, codec)
                            elif kid == _BLOCK_DURATION:
                                duration = _read_uint(stream.read(kid_size))
                            stream.seek(kid_start + kid_size)
                        if pending:
                            if duration:
                                pending["end"] = (pending["start"]
                                                  + duration * scale / 1e9)
                            cues.append(pending)
                    stream.seek(child_start + child_size)
        if time.monotonic() > deadline:
            return ""            # a partial episode is worse than none
        return _as_srt(cues)
    except Exception:
        return ""
    finally:
        _close(stream, path)


def _block(stream, size, cluster_time, scale, wanted, codec):
    """One SimpleBlock/Block, as a cue, or None when it is another
    track's."""
    here = stream.tell()
    track = _read_vint(stream)
    if track != wanted:
        stream.seek(here)
        return None
    header = stream.read(3)              # int16 relative time + flags
    if len(header) != 3:
        return None
    relative = int.from_bytes(header[:2], "big", signed=True)
    payload = stream.read(size - (stream.tell() - here))
    text = payload.decode("utf-8", "replace").strip("\0").strip()
    if codec in ("S_TEXT/ASS", "S_TEXT/SSA"):
        text = _ass_text(text)
    if not text:
        return None
    start = (cluster_time + relative) * scale / 1e9
    # SimpleBlocks carry no duration; a readable default beats dropping
    # the line, and the translator only ever reads the text anyway.
    return {"start": start, "end": start + 2.0, "text": text}


def _as_srt(cues):
    cues = sorted(cues, key=lambda c: c["start"])
    if not cues:
        return ""
    out = []
    for index, cue in enumerate(cues, start=1):
        out.append(f"{index}\n{_srt_time(cue['start'])} --> "
                   f"{_srt_time(cue['end'])}\n{cue['text']}\n")
    return "\n".join(out)


def usable(path) -> bool:
    """Whether this source is a local file worth opening.

    A stream URL is not: the blocks of a subtitle track run the length of
    the file, so reading one out of a torrent that is still filling in
    would mean fetching the whole episode to translate it."""
    text = str(path or "")
    if not text or "://" in text:
        return False
    try:
        return os.path.isfile(text) and os.path.getsize(text) > 1024
    except OSError:
        return False
