"""Track-specific delay preferences and host timeline discontinuity detection.

Positive ms = play sound later. A correction affects only a confirmed AI mix.
No paths, movie names or audio data are put in the preference directory.
"""
import hashlib
import logging
import os
from pathlib import Path
import tempfile
import time

LOG = logging.getLogger('cm')
RATE = 48000
OFFSET, REQUEST, GENERATION, EPOCH, APPLIED, LOCK, RESIDUAL, LENGTH, PANEL, SEEK = range(41, 51)


def location():
    override = os.environ.get('CINEMAMIXER_SYNC_DIR')
    if override:
        return Path(override)
    return Path(os.environ.get('LOCALAPPDATA') or Path.home())/'CinemaMixer'/'sync'/'v1'


def identity(path, track):
    # Sample at most 96 KiB and keep only a digest. Moving/renaming the file
    # preserves the correction. Copies of the same source share one setting.
    h = hashlib.sha256(b'CinemaMixer-track-v1\0')
    with open(path, 'rb') as f:
        size = os.fstat(f.fileno()).st_size
        h.update(f'{size}/{track}/'.encode('ascii'))
        for start in sorted({0, max(0, size//2-16384), max(0, size-32768)}):
            f.seek(start)
            h.update(f.read(32768))
    return h.hexdigest()


def allowed(ms):
    return -1000 <= ms <= 1000 and ms % 10 == 0


class TrackDelay:
    def __init__(self, header):
        self.h = header
        self.counter = 0
        self.item = None
        self.dirty = self.problem = False
        self.deadline = 0.
        self.key = None

    def warn(self, error):
        if not self.problem:
            LOG.warning('Cannot access sync preference (%s)', type(error).__name__)
        self.problem = True
        self.h[51] = 3

    def select(self, path, track):
        if self.key == (path, track):
            return
        self.clear()
        self.key = (path, track)
        self.counter = self.counter % 32767 + 1
        value = 0
        try:
            self.item = location() / (identity(path, track) + '.ms')
            try:
                with self.item.open('rb') as f:
                    raw = f.read(16)
                n = int(raw)
                if allowed(n) and str(n).encode('ascii') == raw:
                    value = n
            except (FileNotFoundError, ValueError):
                pass
        except OSError as err:
            self.warn(err)
        self.h[OFFSET] = value
        self.h[51] = 3 if self.problem else 2 if value else 0
        # Publish generation after the preference has been initialized.
        self.h[GENERATION] = self.counter

    def request(self, gen, ms):
        if gen and gen == self.h[GENERATION] and allowed(ms):
            self.h[REQUEST] = (gen << 16) | (ms & 65535)

    def poll(self):
        # Readers never clear a command in flight. Publication is a single
        # aligned DWORD. A new track rejects late writes from the old one.
        request = int(self.h[REQUEST])
        gen = int(self.h[GENERATION])
        if gen and request >> 16 == gen:
            value = ((request & 65535) ^ 32768) - 32768
            if value != self.h[OFFSET] and allowed(value):
                self.h[OFFSET] = value
                self.dirty = True
                self.h[51] = 1 if self.item else 3
                self.deadline = time.monotonic() + .22
        if self.dirty and time.monotonic() >= self.deadline:
            self.flush()

    def flush(self):
        if not self.dirty:
            return
        self.dirty = False
        if not self.item:
            return
        tmp = None
        try:
            value = int(self.h[OFFSET])
            if value == 0:
                self.item.unlink(missing_ok=True)
            else:
                self.item.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=self.item.parent, delete=False) as f:
                    tmp = Path(f.name)
                    f.write(str(value).encode('ascii'))
                tmp.replace(self.item)
                tmp = None
            self.problem = False
            self.h[51] = 2 if value else 4
        except OSError as err:
            self.warn(err)
        finally:
            if tmp:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def clear(self):
        self.poll()
        self.flush()
        self.h[GENERATION] = 0
        self.h[REQUEST] = 0
        self.h[OFFSET] = 0
        self.h[LENGTH] = 0
        self.h[51] = 0
        self.item = self.key = None
        self.problem = False


class Timeline:
    """A player reports a cursor, not a perfect wall clock. Ignore jitter,
    distinguish pausing from a seek, and notice explicit small seeks too."""
    def __init__(self):
        self.previous = None

    def update(self, at, paused, now, seek_number=0):
        old = self.previous
        self.previous = at, paused, now, int(seek_number)
        if old is None:
            return False
        pos, was_paused, then, mark = old
        if mark != seek_number:
            return True
        step = at - pos
        if paused and was_paused:
            return abs(step) > .025
        # Some renderers dispatch bursts of PCM into their playback queue.
        # They provide a seek counter. Avoid discarding a valid inference
        # when several such packets arrive at once.
        return step < -.12 or step > max(1.45, (now-then) + .85)


def invalidate(h):
    # Source blocks stay indexed by absolute timestamp within the current
    # track. An epoch prevents a decoder from reusing its old match.
    h[EPOCH] = int(h[EPOCH]) % 2147483647 + 1
    h[LOCK] = 0
    h[APPLIED] = 0
    h[19] = 0
