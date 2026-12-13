"""A file on somebody else's server, read like a local one by ranged GETs.

**Why this exists (13 December 2026).** His ask: *"make the Arabic
subtitles ... from Opensubtitles SubDL and all, when selected, change the
time (Delay) to match the Eng or any other language Embedded subtitle!"*.
helpers/sub_sync already did exactly that - for a file on this disk. His
log from 11-13 December: 29 outside subtitles loaded, **4 measured**; 18 of
the other 25 said `no file on this disk to measure against`, because the
race had played a debrid link, which is a plain HTTPS file on Real-Debrid's
CDN with nothing of it here. Every one of those links answers Range (the
downloader pulls them over four ranged connections - downloads.
_fetch_ranged), and what the sync needs out of a Matroska file is its head
and its Cues index - a few hundred KB of a 1-40GB file. So the file is read
where it is.

Everything goes through helpers/net (CLAUDE.md rule 7: one kept-alive
connection per host, bounded bodies). Reads are served out of fixed-size
blocks kept for the life of the object, so the EBML walker's one-byte
header reads cost one request per block, not one per byte; a read larger
than a block is fetched in one request.

Fail-soft by construction: any failure raises OSError out of read(),
which every parser here already treats as "nothing to offer"."""

import urllib.parse
import urllib.request

from helpers import net

# One block per request for the small reads the walkers make. 128KB holds
# the EBML header, SeekHead, Info and the track list of every file in his
# stream cache (largest 41 tracks, all inside the first 20KB) in one go.
BLOCK = 128 * 1024
# A single read past this is refused: the largest thing read whole is a
# Cues element, capped by mkv_subs at 32MB, or an MP4 moov.
MAX_READ = 64 * 1024 * 1024
# Per request. A CDN that takes longer than this for 128KB is not one the
# sync should be waiting on - the subtitle is already on screen.
TIMEOUT_S = 8.0
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

_LOOPBACK = {"127.0.0.1", "localhost", "::1", ""}


def unwrap(uri):
    """`(url, headers)` for what mpv was handed, or `(uri, {})`.

    **mpv never sees a debrid link as https://** - player_seekable_
    stream_patch hands it `atomicd://<base64 of url and headers>` so its
    own seekable reader serves it. The first build of this read mpv's
    `path`, tested itself against plain https URLs, and on his Family Guy
    S13E09 the same day still said "no file on this disk or link", six
    times. Unwrapped here, once, for everything that asks."""
    text = str(uri or "")
    if text.lower().startswith("atomicd://"):
        try:
            from helpers.player_seekable_stream_patch import decode_direct_uri
            return decode_direct_uri(text)
        except Exception:
            return "", {}
    return text, {}


def is_remote(url) -> bool:
    """An http(s) URL on another machine, or mpv's atomicd:// wrapping of
    one (unwrap). The engine's own loopback stream is not: its file is on
    this disk, and reading it through the engine's server would compete
    with mpv for the same pieces."""
    text, _headers = unwrap(url)
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        return False
    return (parts.scheme.lower() in ("http", "https")
            and (parts.hostname or "").lower() not in _LOOPBACK)


class RangeFile:
    """read/seek/tell over an HTTP URL that answers Range.

    `size` is known after the first read (Content-Range's total).
    `requests` and `fetched` count what it cost, for the log line."""

    def __init__(self, url, timeout=TIMEOUT_S):
        self.url, self.headers = unwrap(url)
        self.timeout = float(timeout)
        self.size = None
        self.requests = 0
        self.fetched = 0
        self._pos = 0
        self._blocks = {}

    # -- the transport -------------------------------------------------
    def _get(self, start, end):
        """Bytes [start, end] inclusive. A server that ignores Range and
        answers 200 is refused rather than read: that would be the whole
        film."""
        headers = {"User-Agent": _UA, **self.headers,
                   "Range": f"bytes={start}-{end}"}
        request = urllib.request.Request(net.ascii_url(self.url),
                                         headers=headers)
        deadline = net.deadline_in(self.timeout)
        self.requests += 1
        with net.urlopen(request, timeout=self.timeout) as response:
            status = getattr(response, "status", 200)
            if status != 206:
                raise OSError(f"no ranged answer (HTTP {status})")
            total = (response.headers.get("Content-Range") or "").rsplit("/", 1)
            if self.size is None and len(total) == 2 and total[1].strip().isdigit():
                self.size = int(total[1])
            data = net.read_bytes(response, deadline, max_bytes=end - start + 1)
        self.fetched += len(data)
        return data

    def _block(self, index):
        data = self._blocks.get(index)
        if data is None:
            start = index * BLOCK
            data = self._get(start, start + BLOCK - 1)
            self._blocks[index] = data
        return data

    # -- the file interface the parsers use ----------------------------
    def length(self):
        if self.size is None:
            self._block(0)
        if self.size is None:
            raise OSError("the server named no size")
        return self.size

    def seek(self, offset, whence=0):
        if whence == 1:
            offset += self._pos
        elif whence == 2:
            offset += self.length()
        self._pos = max(0, int(offset))
        return self._pos

    def tell(self):
        return self._pos

    def read(self, amount=-1):
        size = self.length()
        if amount is None or amount < 0:
            amount = size - self._pos
        amount = min(int(amount), max(0, size - self._pos))
        if amount <= 0:
            return b""
        if amount > MAX_READ:
            raise OSError("read over the cap")
        start = self._pos
        first, last = start // BLOCK, (start + amount - 1) // BLOCK
        if last - first >= 2:
            # A big read (a Cues element, a moov) is one request, not a
            # block at a time.
            data = self._get(start, start + amount - 1)
        else:
            joined = b"".join(self._block(i) for i in range(first, last + 1))
            offset = start - first * BLOCK
            data = joined[offset:offset + amount]
        self._pos = start + len(data)
        return data

    def close(self):
        self._blocks.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
