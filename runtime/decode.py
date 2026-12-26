"""Read a bounded stereo PCM window on the media timeline via local FFmpeg."""
from __future__ import annotations

import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading

import numpy as np


def _binary():
    root = Path(__file__).resolve().parent
    candidates = [root / "ffmpeg.exe", root / "ffmpeg", os.getenv("MRX_FFMPEG"),
                  shutil.which("ffmpeg")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise FileNotFoundError("Place ffmpeg.exe next to decode.py or add FFmpeg to PATH.")


_STREAM = re.compile(r"^\s*Stream #0:\d+(?:\[[^\]]+\])?(?:\(([^)]+)\))?:\s*(.*)$")
_AUDIO = re.compile(r"^Audio:\s*([^\s,]+).*?\b(\d+) Hz,\s*([^,]+)")
_TITLE = re.compile(r"^\s*title\s*:\s*(.*)$", re.I)
_DURATION = re.compile(r"^\s*Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", re.M)


def _count(layout):
    if layout in ("mono", "stereo", "quad", "quad(side)", "hexagonal", "octagonal"):
        return dict(mono=1, stereo=2, hexagonal=6, octagonal=8).get(layout, 4)
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", layout)
    if m:
        return sum(int(n or 0) for n in m.groups())
    m = re.match(r"(\d+) channels?", layout)
    return int(m[1]) if m else 0


def _metadata(raw):
    match = _DURATION.search(raw)
    if not match:
        raise ValueError("FFmpeg could not determine the file duration.\n" + raw[-500:])
    h, m, s = map(float, match.groups())
    duration = h * 3600 + m * 60 + s
    tracks, layouts = [], []
    item = None
    for line in raw.splitlines():
        match = _STREAM.match(line)
        if match:
            item = None
            desc = match[2]
            if not desc.startswith("Audio:"):
                continue
            audio = _AUDIO.match(desc)
            # Preserve audio ordinals even for streams with missing metadata.
            codec, rate, layout = audio.groups() if audio else ("?", "0", "")
            layout = layout.strip()
            item = dict(index=len(tracks), codec=codec, language=match[1] or "und",
                        title="", channels=_count(layout), rate=int(rate))
            layouts.append(layout)
            tracks.append(item)
        elif item is not None:
            title = _TITLE.match(line)
            if title:
                item["title"] = title[1].strip()
    if duration <= 0 or not tracks:
        raise ValueError("No usable audio track with a known duration was found.")
    return duration, tracks, layouts


class Source:
    """A local movie. Audio track indices start at zero, excluding video and subtitles."""

    def __init__(self, path):
        path = Path(path).resolve(strict=True)
        if not path.is_file():
            raise FileNotFoundError(str(path))
        self.path = str(path)
        self._base = [_binary(), "-hide_banner", "-nostdin", "-nostats"]
        self._input = ["-protocol_whitelist", "file", "-i", self.path]
        self._lock = threading.Lock()
        self._active = set()
        self._tail = None
        self._closed = False
        # FFmpeg with no output prints the stream descriptions then returns 1.
        _, text = self._run(["-loglevel", "info", *self._input], 25, probe=True)
        self.duration, self.tracks, self._layouts = _metadata(text)

    def _run(self, args, timeout, probe=False):
        with self._lock:
            if self._closed:
                raise RuntimeError("The audio source is closed.")
            proc = subprocess.Popen(
                self._base + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._active.add(proc)
        try:
            try:
                data, log = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.communicate()
                raise TimeoutError("FFmpeg timed out while reading audio.") from exc
        finally:
            with self._lock:
                self._active.discard(proc)
        msg = log.decode("utf-8", "replace")
        if proc.returncode and not probe:
            raise RuntimeError(f"FFmpeg exited with code {proc.returncode}. " + msg[-800:])
        return data, msg

    def read(self, index, start_sec, duration_sec, rate=48000, *, continuous=False):
        if self._closed:
            raise RuntimeError("The audio source is closed.")
        if not 0 <= index < len(self.tracks):
            raise IndexError("The selected audio track is missing.")
        if not (math.isfinite(start_sec) and math.isfinite(duration_sec)
                and duration_sec >= 0 and rate > 0 and int(rate) == rate):
            raise ValueError("Invalid clip parameters.")
        rate = int(rate)
        first = round(start_sec * rate)
        count = round(duration_sec * rate)
        out = np.zeros((2, count), dtype=np.float32)
        if not count or first >= round(self.duration * rate) or first + count <= 0:
            return out
        # Keep absolute timestamps relative to the *file* origin until after
        # resampling. Rebasing each input seek independently can shift MPEG-TS
        # packets by more than a second, or trim the start of a delayed dub.
        seek = max(0, first // rate - 1)
        skip = max(0, first) - seek * rate
        pad = max(0, -first)
        limit = (skip + count - pad) / rate + .125
        # Retain any initial stream delay and timestamp gaps, e.g. a delayed dub.
        chain = []
        if self._layouts[index].startswith("5.1"):
            # FFmpeg PCM order: FL, FR, FC, LFE, surrounds. Keep center,
            # omit LFE, and use the same -3 dB center/surround as the A/B mix.
            chain.append("pan=stereo|c0=0.55*c0+0.38890873*c2+0.38890873*c4"
                         "|c1=0.55*c1+0.38890873*c2+0.38890873*c5")
        chain.append(f"aresample={rate}:async=1:min_hard_comp=0.020:first_pts={seek*rate}")
        chain.append("asetpts=PTS-STARTPTS")
        args = ["-loglevel", "error", "-threads", "1", "-filter_threads", "1",
                "-copyts", "-start_at_zero", "-ss", str(seek), *self._input, "-t", f"{limit:.8f}",
                "-map", f"0:a:{index}", "-vn", "-sn", "-dn", "-af", ",".join(chain),
                "-ar", str(rate), "-ac", "2", "-c:a", "pcm_f32le", "-f", "f32le", "pipe:1"]
        raw, log = self._run(args, max(20, limit * 1.5))
        if not raw and log.strip():
            raise RuntimeError("FFmpeg did not return any audio. " + log[-500:])
        pcm = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
        if continuous and self._tail is not None and not pad:
            previous_key, previous_start, tail = self._tail
            offset = first - previous_start
            if previous_key == (index, rate) and 0 <= offset < len(tail):
                skip += overlap_shift(tail[offset:], pcm, skip)
        take = min(max(0, len(pcm) - skip), count - pad)
        if take:
            out[:, pad:pad + take] = pcm[skip:skip + take].T
        if continuous:
            tail = out[:, -rate:].T.copy()
            self._tail = ((index, rate), first+count-len(tail), tail)
        else:
            self._tail = None
        return out

    def close(self):
        with self._lock:
            self._closed = True
            for proc in self._active:
                if proc.poll() is None:
                    proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def overlap_shift(reference, decoded, start):
    """Align overlapping windows despite rounded packet timestamps.

    Accept only a distinctive normalized peak within two milliseconds.
    Silence, a new segment and ambiguous periodic signals keep decoder PTS.
    """
    margin = 96
    count = min(len(reference), len(decoded)-start-margin, 4800)
    if count < 1024 or start < margin:
        return 0
    ch = int(np.argmax(np.var(reference[:count], axis=0)))
    x = reference[:count, ch].astype(np.float64)
    x -= x.mean()
    power = x @ x
    if power < 1.e-10:
        return 0
    y = decoded[start-margin:start+count+margin, ch].astype(np.float64)
    sums = np.cumsum(np.r_[0., y])
    sq = np.cumsum(np.r_[0., y*y])
    var = sq[count:] - sq[:-count] - (sums[count:] - sums[:-count])**2/count
    corr = np.correlate(y, x, 'valid') / np.sqrt(np.maximum(1.e-25, power*var))
    peak = int(corr.argmax())
    if peak == margin or corr[peak] < .985 or corr[peak] < corr[margin]+1.e-5:
        return 0
    if np.count_nonzero(corr > corr[peak]-1.e-6) != 1:
        return 0
    return peak-margin
