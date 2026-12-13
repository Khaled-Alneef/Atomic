"""When an MP4's own subtitle lines start, read off its sample tables.

**Why (13 December 2026).** Subtitle sync (helpers/sub_sync) measures an
outside subtitle against the playing file's own text tracks, and only
knew Matroska. His log the same week: Brooklyn.Nine-Nine.S08E08 on the
RARBG .mp4 said `no reference (no text track indexed)` twice, once after
waiting its whole 120s. An MP4 carries its English as a `mov_text` (tx3g)
track, and unlike Matroska it needs no walk of the media at all: the
`moov` holds every sample's duration (`stts`) and size (`stsz`), so every
line's start is arithmetic on a few KB of tables. The moov is what the
engine fetches before playback (torrent_engine._index_pieces), and on a
debrid link it is one or two ranged reads (helpers/remote_file).

mov_text writes the gap between two lines as an *empty* sample - two
bytes, the text length 0 - so a line is a sample bigger than that. A
WebVTT-in-MP4 track (`wvtt`) writes its gaps as an 8-byte `vtte` box.

Never raises; `{}` is "nothing to measure by".
"""

import os
import struct

# The handler types a timed-text track declares.
_TEXT_HANDLERS = (b"text", b"sbtl", b"subt")
# The largest sample that is still an empty cue, by codec.
_EMPTY_MAX = {b"tx3g": 2, b"text": 2, b"wvtt": 8, b"stpp": 0}
# A moov past this is a broken size field. His Obsession release's moov,
# ten tracks over a two-hour film, measured 6.78MB.
_MOOV_CAP = 64 * 1024 * 1024


def _stream(source):
    if hasattr(source, "read"):
        return source, source.length(), False
    return open(source, "rb"), os.path.getsize(source), True


def _find_moov(stream, size):
    """The moov's body as bytes, or None. Walks the top level from the
    head; an mdat's own size says where a tail moov starts."""
    at = 0
    for _ in range(64):
        if at + 8 > size:
            return None
        stream.seek(at)
        head = stream.read(16)
        if len(head) < 8:
            return None
        box_size, kind = struct.unpack(">I4s", head[:8])
        header = 8
        if box_size == 1:
            if len(head) < 16:
                return None
            box_size = struct.unpack(">Q", head[8:16])[0]
            header = 16
        elif box_size == 0:
            box_size = size - at
        if box_size < header:
            return None             # zeros: not on disk yet, or not an MP4
        if kind == b"moov":
            if box_size > _MOOV_CAP:
                return None
            stream.seek(at + header)
            body = stream.read(box_size - header)
            return body if len(body) == box_size - header else None
        at += box_size
    return None


def _boxes(data, start=0, end=None):
    """`(kind, body_start, body_end)` for one level of `data`."""
    end = len(data) if end is None else end
    at = start
    while at + 8 <= end:
        box_size, kind = struct.unpack_from(">I4s", data, at)
        header = 8
        if box_size == 1:
            if at + 16 > end:
                return
            box_size = struct.unpack_from(">Q", data, at + 8)[0]
            header = 16
        elif box_size == 0:
            box_size = end - at
        if box_size < header or at + box_size > end:
            return
        yield kind, at + header, at + box_size
        at += box_size


def _children(data, start, end):
    found = {}
    for kind, body, stop in _boxes(data, start, end):
        found.setdefault(kind, (body, stop))
    return found


def _timescale(data, body):
    """mvhd and mdhd keep their timescale in the same place."""
    version = data[body]
    return struct.unpack_from(">I", data, body + (20 if version == 1 else 12))[0]


def _edit_offset(data, edts, movie_scale, media_scale):
    """Seconds the track's media is moved by its edit list: an empty
    edit first pushes it later, a media_time pulls it earlier."""
    if not edts:
        return 0.0
    elst = _children(data, *edts).get(b"elst")
    if not elst:
        return 0.0
    body = elst[0]
    version = data[body]
    count = struct.unpack_from(">I", data, body + 4)[0]
    at, offset = body + 8, 0.0
    for _ in range(min(count, 8)):
        if version == 1:
            duration, media_time = struct.unpack_from(">Qq", data, at)
            at += 20
        else:
            duration, media_time = struct.unpack_from(">Ii", data, at)
            at += 12
        if media_time == -1:
            offset += duration / float(movie_scale or 1)
            continue
        offset -= media_time / float(media_scale or 1)
        break
    return offset


def _track_starts(data, trak, movie_scale):
    """`(track id, [(start, end)])` for a timed-text trak, else None."""
    kids = _children(data, *trak)
    tkhd, mdia = kids.get(b"tkhd"), kids.get(b"mdia")
    if not tkhd or not mdia:
        return None
    version = data[tkhd[0]]
    track_id = struct.unpack_from(">I", data, tkhd[0] + (20 if version == 1 else 12))[0]
    media = _children(data, *mdia)
    hdlr, mdhd, minf = media.get(b"hdlr"), media.get(b"mdhd"), media.get(b"minf")
    if not hdlr or not mdhd or not minf:
        return None
    if data[hdlr[0] + 8:hdlr[0] + 12] not in _TEXT_HANDLERS:
        return None
    scale = _timescale(data, mdhd[0]) or 1
    stbl = _children(data, *minf).get(b"stbl")
    if not stbl:
        return None
    tables = _children(data, *stbl)
    stts, stsz, stsd = tables.get(b"stts"), tables.get(b"stsz"), tables.get(b"stsd")
    if not stts or not stsz:
        return None
    codec = data[stsd[0] + 12:stsd[0] + 16] if stsd else b""
    empty_max = _EMPTY_MAX.get(codec, 2)
    fixed, count = struct.unpack_from(">II", data, stsz[0] + 4)
    sizes = ([fixed] * count if fixed else
             struct.unpack_from(f">{count}I", data, stsz[0] + 12))
    offset = _edit_offset(data, kids.get(b"edts"), movie_scale, scale)
    starts, clock, index = [], 0, 0
    entries = struct.unpack_from(">I", data, stts[0] + 4)[0]
    for entry in range(entries):
        run, delta = struct.unpack_from(">II", data, stts[0] + 8 + entry * 8)
        for _ in range(run):
            if index < len(sizes) and sizes[index] > empty_max:
                begin = clock / scale + offset
                starts.append((round(begin, 3), round(begin + delta / scale, 3)))
            clock += delta
            index += 1
    return track_id, starts


def text_starts(source):
    """{track id: [line start seconds]} for every timed-text track of an
    MP4 (`source` a path or helpers/remote_file.RangeFile)."""
    return {track: [start for start, _end in lines]
            for track, lines in text_lines(source).items()}


def text_lines(source):
    """{track id: [(start, end)]} - a sample's duration in `stts` is how
    long its line stays up."""
    stream, owned = None, False
    try:
        stream, size, owned = _stream(source)
        moov = _find_moov(stream, size)
        if not moov:
            return {}
        top = _children(moov, 0, len(moov))
        movie_scale = _timescale(moov, top[b"mvhd"][0]) if b"mvhd" in top else 1
        found = {}
        for kind, body, stop in _boxes(moov):
            if kind != b"trak":
                continue
            result = _track_starts(moov, (body, stop), movie_scale)
            if result and result[1]:
                found[result[0]] = result[1]
        return found
    except Exception:
        return {}
    finally:
        if owned and stream is not None:
            try:
                stream.close()
            except Exception:
                pass


def is_mp4(head: bytes) -> bool:
    """`ftyp` as the first box: an MP4 (or a .mov) by its first 12 bytes."""
    return len(head) >= 8 and head[4:8] == b"ftyp"
