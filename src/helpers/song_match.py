"""An episode's opening and ending found by their sound, from another
episode of the same season.

**His report, 30 December 2026:** *"why is the skip intro did not work?"*
Mission: Yozakura Family S02E03: AniSkip, TheIntroDB and IntroDB all
answered nothing, the release's chapters are "Scene 1" to "Scene 3", and
skiptimes.song_at only looks near a start somebody gave. The song is there,
0:25 to 1:55, and it is the very recording S02E02 has at 2:01.

So a song whose times are known is kept as a print (song_prints.json), and
an episode missing one is searched for the prints of its season. Where none
was kept yet, an earlier episode still in the player's cache is read instead.

**The print is one bit a sample**: the sign of the sound at RATE, mono. Two
stretches are compared with an XOR and a bit count over whole integers, so
no numpy is needed (packaging/Atomic.spec excludes it). Measured on S02E02's
two songs (4s probes) against four minutes of S02E03, another release, and
2 minutes of eleven other files, two shows:

    the same song       0.87-0.98 of the bits agree, all at one offset
    anything else       0.66 at most, chance being 0.50
    cost                0.5s for four minutes, 11KB to 6KB a song

A melody that repeats matches itself elsewhere (S02E03's ending: 3 probes of
22 at another offset), which is why an offset is judged on every second it
claims and not on its best probe.

Nothing here raises to its caller; no answer means no button, as before."""

import base64
import os
import threading
import time

from . import indexers, logs, mkv_subs, release_names, remote_file
from . import skiptimes, speech_sync, storage, sub_sync
from .ui_first import ui_first

FILE = "song_prints.json"
RATE = 500
PROBE_S = 4
PROBE_AGREE = 0.78
SECOND_AGREE = 0.70
MIN_PROBES = 2
MIN_SHARE = 0.6             # of the seconds an offset claims
OFFSET_SLACK = 5            # samples, 10ms

MIN_SONG_S = 15.0
MAX_SONG_S = 150.0
# A title filed a little wide carries talk at its edge, which the other
# episode does not have. Shorter than this is a quiet bar, not talk.
TRIM_S = 3

CHUNK_S = 64.0
CHUNK_STEP_S = 52.0         # the 12s overlap holds MIN_PROBES of any start
OPENING_WITHIN = 0.45       # of the runtime, and never past
OPENING_WITHIN_S = 600.0
ENDING_FROM = 0.70
# A link is read only this far ahead of the picture: it would be read a
# second time for nothing if he leaves.
LINK_AHEAD_S = 90.0

PRINTS_A_KIND = 4
PRINTS_KEPT = 120
EPISODES_AWAY = 6
FILES_TRIED = 3
# The times a source gives are still being corrected (skiptimes' cuts, the
# chapter shift) for a while after the file opens.
LEARN_AFTER_S = 25.0

_KINDS = (skiptimes.OPENING, skiptimes.ENDING)
_SIGN = bytes(48 if b >= 128 else 49 for b in range(256))
_lock = threading.Lock()


# -- sound -------------------------------------------------------------------

def listen(source, start, length):
    """`(bits, samples)` of a stretch, or None when it cannot be decoded."""
    reader = None
    if sub_sync.is_remote(source):
        # Not mpv's own http reader: against a ranged server on this machine
        # it could not seek, read on from the front and called the ending
        # 2.4s early. The player's: one connection, reopened at a seek.
        from . import player_seekable_stream_patch as direct
        uri = direct.direct_uri(*remote_file.unwrap(source))

        def reader():
            return direct._open_direct(uri)
    samples = speech_sync._decode(source, start, length, 2, RATE, reader)
    if not samples:
        return None
    signs = samples.tobytes()[1::2].translate(_SIGN)
    return int(signs[::-1], 2), len(signs)


def _busy(piece, n):
    """Silence is one long run of the same sign and agrees with silence."""
    return 0.3 < piece.bit_count() / n < 0.7


def _seconds(song, sound, offset):
    """[(second of the song, share agreeing)] where the two overlap, the
    song's own silent seconds left out."""
    mask = (1 << RATE) - 1
    out = []
    for second in range(song[1] // RATE):
        at = offset + second * RATE
        if at < 0 or at + RATE > sound[1]:
            continue
        mine = (song[0] >> second * RATE) & mask
        if _busy(mine, RATE):
            theirs = (sound[0] >> at) & mask
            out.append((second, 1 - (mine ^ theirs).bit_count() / RATE))
    return out


@ui_first
def find(song, sound):
    """Where `song` starts in `sound`, in samples (negative when it began
    before), or None."""
    n = PROBE_S * RATE
    mask, wide = (1 << n) - 1, (1 << 2 * n) - 1
    parts = [(song[0] >> i) & wide for i in range(0, song[1], n)]
    offsets = []
    for p in range(0, sound[1] - n + 1, n):
        piece = (sound[0] >> p) & mask
        if not _busy(piece, n):
            continue
        low, at = n, 0
        for i, part in enumerate(parts):
            for k in range(min(n, song[1] - n - i * n + 1)):
                apart = ((part >> k ^ piece) & mask).bit_count()
                if apart < low:
                    low, at = apart, i * n + k
        if 1 - low / n >= PROBE_AGREE:
            offsets.append(p - at)
    best = None
    for offset in set(offsets):
        votes = sum(abs(o - offset) <= OFFSET_SLACK for o in offsets)
        if votes < MIN_PROBES:
            continue
        heard = _seconds(song, sound, offset)
        good = sum(share >= SECOND_AGREE for _s, share in heard)
        if heard and good >= MIN_SHARE * len(heard) \
                and (best is None or good > best[0]):
            best = (good, offset)
    return best[1] if best else None


def _edges(song, sound, offset):
    """(seconds to leave off the front, off the back) of what was filed."""
    heard = _seconds(song, sound, offset)
    good = [second for second, share in heard if share >= SECOND_AGREE]
    if not good:
        return 0, 0
    front, back = good[0], song[1] // RATE - 1 - good[-1]
    # Only over seconds that were there to be compared.
    if not heard or heard[0][0] > 1:
        front = 0
    if heard[-1][0] < song[1] // RATE - 2:
        back = 0
    return (front if front >= TRIM_S else 0), (back if back >= TRIM_S else 0)


def on_disk(path, start, end):
    """Whether that stretch of a Matroska file has wholly arrived."""
    return mkv_subs.frame_sizes(path, [(start, end)])[0] is not None


# -- the prints --------------------------------------------------------------

def _show(title, imdb):
    return str(imdb or "").strip().lower() or str(title or "").strip().casefold()


def _unpack(row):
    try:
        return (int.from_bytes(base64.b64decode(row["bits"]), "little"),
                int(row["samples"]))
    except (KeyError, TypeError, ValueError):
        return None


def _rows():
    rows = storage.load(FILE, [])
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def prints(title, imdb, season, kind):
    """The season's kept songs of `kind`, newest first: [(episode, song)]."""
    show, found = _show(title, imdb), []
    for row in reversed(_rows()):
        if (row.get("show"), row.get("season"), row.get("kind")) == \
                (show, int(season or 1), kind):
            song = _unpack(row)
            if song:
                found.append((row.get("episode"), song))
    return found


def keep(title, imdb, season, episode, kind, song):
    """Kept unless the season has this song already. True when it was new."""
    if any(find(old, song) is not None
           for _e, old in prints(title, imdb, season, kind)):
        return False
    row = {"show": _show(title, imdb), "title": str(title or ""),
           "season": int(season or 1), "episode": int(episode), "kind": kind,
           "samples": song[1],
           "bits": base64.b64encode(
               song[0].to_bytes((song[1] + 7) // 8, "little")).decode("ascii")}
    with _lock:
        rows = _rows() + [row]
        same = [r for r in rows if all(r.get(k) == row[k]
                                       for k in ("show", "season", "kind"))]
        old = [id(r) for r in same[:-PRINTS_A_KIND]]
        rows = [r for r in rows if id(r) not in old]
        storage.save(FILE, rows[-PRINTS_KEPT:])
    return True


def _whole(song):
    """Whether there is enough sound in it to know it again."""
    seconds = song[1] // RATE
    mask = (1 << RATE) - 1
    busy = sum(_busy((song[0] >> s * RATE) & mask, RATE) for s in range(seconds))
    return seconds >= MIN_SONG_S and busy >= seconds / 2


def take(source, start, end):
    """The song at `start`-`end` of `source`, or None."""
    if not MIN_SONG_S <= end - start <= MAX_SONG_S:
        return None
    song = listen(source, start, end - start)
    return song if song and _whole(song) else None


# -- an earlier episode still in the cache -----------------------------------

def neighbours(entry, imdb, season, episode):
    """[(episode, path)] of this season's other episodes in the player's
    cache, nearest first. Names only; nothing is opened."""
    from . import stremio, torrent_engine
    parts = indexers.season_parts(
        (stremio.cached_meta(imdb) or {}).get("videos") if imdb else (), season)
    names, found = release_names.names_of(entry), []
    near = sorted((e for e in range(max(1, episode - EPISODES_AWAY),
                                    episode + EPISODES_AWAY + 1) if e != episode),
                  key=lambda e: (abs(e - episode), e))
    for path in torrent_engine.cached_files(".mkv"):
        name = os.path.basename(path)
        for order, other in enumerate(near):
            if indexers.episode_match(name, season, other) == "exact" \
                    and not indexers.other_part(name, season, other, parts):
                if release_names.is_release_of(entry, name, names):
                    found.append((order, other, path))
                break
    return [(other, path) for _order, other, path in sorted(found)]


def _settled(row, path, lines):
    """A database's row corrected against the file, as the player does for
    the episode on screen (player._widen_short_opening, _find_songs)."""
    moved = skiptimes.misfiled_opening(row, lines)
    if moved is row:
        moved = skiptimes.whole_opening(row, [row], lines)
    if moved is not row:
        return moved
    starts = sorted(set(row.get("starts") or [float(row["start"])]))
    spans = [s for start in starts for s in skiptimes.song_spans(start)]
    sizes = mkv_subs.frame_sizes(path, spans)
    song = skiptimes.song_at(starts, {
        start: (sizes[2 * i], sizes[2 * i + 1])
        for i, start in enumerate(starts)}, lines)
    return dict(row, start=song[0], end=song[1]) if song else row


def learn_from_cache(entry, imdb, season, episode, wanted):
    """Prints for the kinds in `wanted` from episodes still in the cache."""
    title, wanted = str(entry.get("title") or ""), set(wanted)
    tried = 0
    for other, path in neighbours(entry, imdb, season, episode):
        if not wanted or tried >= FILES_TRIED:
            break
        if not on_disk(path, 0.0, 1.0):
            continue            # a name with nothing behind it
        tried += 1
        rows = [r for r in skiptimes.fetch(title, season, other, imdb=imdb,
                                           episode_length=mkv_subs.runtime(path))
                if r["type"] in wanted]
        lines = sub_sync.reference_lines(path) if rows else {}
        for row in rows:
            row = _settled(row, path, lines)
            start, end = float(row["start"]), float(row["end"])
            if not on_disk(path, start, end):
                continue
            song = take(path, start, end)
            if song:
                keep(title, imdb, season, other, row["type"], song)
                wanted.discard(row["type"])
                logs.info(f"song print: {title} S{season:02d}E{other:02d} "
                          f"{row['type']} {start:.1f}-{end:.1f}, from the cache")


# -- the episode on screen ---------------------------------------------------

class Session:
    """One episode's songs, learnt or looked for as its file arrives.

    `step` is called every few seconds from one worker with what the player
    knows then, and gives each song as it is found: (kind, start, end)."""

    def __init__(self, entry, imdb, season, episode):
        self.entry = dict(entry or {})
        self.title = str(self.entry.get("title") or "")
        self.imdb = str(imdb or "")
        self.season, self.episode = int(season or 1), int(episode)
        self.began = time.monotonic()
        self.media = None
        self.settled = set()        # kinds with nothing more to do
        self.searched = set()       # (kind, chunk start)
        self.songs = None           # kind -> [(episode, song)], read once

    @property
    def done(self):
        return len(self.settled) == len(_KINDS)

    def step(self, media, remote, finished, duration, position, rows):
        if not media or not duration:
            return
        if media != self.media:
            self.media, self.searched = media, set()
        source = media
        there = (lambda a, b: True) if finished or remote else (
            lambda a, b: on_disk(media, a, b))
        filed = {}
        for row in rows:
            filed.setdefault(row.get("type"), row)
        for kind in _KINDS:
            if kind in self.settled:
                continue
            if kind in filed:
                self._learn(kind, filed[kind], source, remote, position, there)
            else:
                song = self._look(kind, source, remote, finished, duration,
                                  position, there)
                if song:
                    self.settled.add(kind)
                    yield (kind, *song)

    def _learn(self, kind, row, source, remote, position, there):
        start, end = float(row["start"]), float(row["end"])
        if time.monotonic() - self.began < LEARN_AFTER_S and position < start:
            return
        if remote:
            if prints(self.title, self.imdb, self.season, kind):
                self.settled.add(kind)      # not worth reading it again for
                return
            if not start - LINK_AHEAD_S <= position < end:
                return
        elif not there(start, end):
            return
        self.settled.add(kind)
        song = take(source, start, end)
        if song and keep(self.title, self.imdb, self.season, self.episode,
                         kind, song):
            logs.info(f"song print: {self.title} S{self.season:02d}"
                      f"E{self.episode:02d} {kind} {start:.1f}-{end:.1f}")

    def _prints(self, kind):
        if self.songs is None:
            self.songs = {k: prints(self.title, self.imdb, self.season, k)
                          for k in _KINDS}
            missing = [k for k in _KINDS
                       if k not in self.settled and not self.songs[k]]
            if missing:
                learn_from_cache(self.entry, self.imdb, self.season,
                                 self.episode, missing)
                self.songs = {k: prints(self.title, self.imdb, self.season, k)
                              for k in _KINDS}
        return self.songs[kind]

    def _chunks(self, kind, duration):
        if kind == skiptimes.OPENING:
            low, high = 0.0, min(OPENING_WITHIN_S, duration * OPENING_WITHIN)
        else:
            low, high = duration * ENDING_FROM, duration
        while low < high:
            yield low, min(low + CHUNK_S, duration)
            low += CHUNK_STEP_S

    def _look(self, kind, source, remote, finished, duration, position, there):
        songs = self._prints(kind)
        if not songs:
            self.settled.add(kind)
            return None
        left = 0
        for low, high in self._chunks(kind, duration):
            if (kind, low) in self.searched:
                continue
            if (remote and not low - LINK_AHEAD_S <= position < high) \
                    or not there(low, high):
                left += 1
                continue
            sound = listen(source, low, high - low)
            self.searched.add((kind, low))
            if not sound:
                continue
            for episode, song in songs:
                at = find(song, sound)
                if at is not None:
                    return self._place(kind, song, episode, source, remote,
                                       low + at / RATE, duration, there,
                                       sound, at)
        if not left:
            self.settled.add(kind)
            logs.info(f"song print: no {kind} of this season's heard in it")
        return None

    def _place(self, kind, song, episode, source, remote, start, duration,
               there, sound, at):
        length = song[1] / RATE
        end = min(duration, start + length)
        begin = max(0.0, start)
        if not remote and there(begin, end):
            whole = listen(source, begin, end - begin)
            # Aligned again: the same second decoded from another place comes
            # out up to 5 samples along, enough for no second to agree.
            again = find(song, whole) if whole else None
            if again is not None:
                sound, at = whole, again
        front, back = _edges(song, sound, at)
        begin, end = max(0.0, start + front), min(end, start + length - back)
        logs.info(f"song print: {kind} heard at {begin:.1f}-{end:.1f}, the one "
                  f"of E{int(episode or 0):02d}"
                  + (f" ({front}s and {back}s of its edges left off)"
                     if front or back else ""))
        return round(begin, 2), round(end, 2)
