"""Long Python on a worker thread, without freezing the window.

His report, 15 December 2026: "while auto matching the time the Subtitles
window inside the player freeze!!!". Every subtitle pick in his log of that
evening came with a 1.5-1.7s `ui stall`, beside a 1.2-1.3s measurement.

A worker in pure Python never gives the interpreter lock up by itself: a
thread that wants it asks, and the holder lets go after the switch interval.
The UI thread asks again after *every* Qt call that released it, so a panel
of a few hundred calls pays that wait a few hundred times. Measured (real
file, 40 rows built and drawn plus a JSON save, 28ms alone) beside one
sub_sync.measure():

    5ms (Python's default)   1159ms, 1171ms
    1ms                      1178ms
    0.2ms                      68ms
    0.02ms                     67ms

and the measurement itself 1.15s -> 1.19s. Scoped to the work rather than set
for the process: nothing else here holds the lock long enough to need it."""

import functools
import sys
import threading

SWITCH_INTERVAL_S = 0.0002

_lock = threading.Lock()
_depth = 0
_before = None


def ui_first(work):
    """Decorate a long pure-Python function that runs beside the UI.
    Nests, and overlaps across threads: the first in shortens the interval
    and the last out puts back what it found."""
    @functools.wraps(work)
    def run(*args, **kwargs):
        global _depth, _before
        with _lock:
            _depth += 1
            if _depth == 1:
                _before = sys.getswitchinterval()
                sys.setswitchinterval(min(_before, SWITCH_INTERVAL_S))
        try:
            return work(*args, **kwargs)
        finally:
            with _lock:
                _depth -= 1
                if _depth == 0:
                    sys.setswitchinterval(_before)
    return run
