"""CinemaMixer session worker for Windows. Local files and per-player shared memory only."""
import contextlib
import ctypes
from ctypes import wintypes as wt
import logging
from logging.handlers import RotatingFileHandler
import json
import os
from pathlib import Path
import re
import subprocess
import notice
import controls
from sync_control import TrackDelay, Timeline, invalidate, LOCK, OFFSET, GENERATION, LENGTH, PANEL, SEEK, EPOCH
import sys
import time
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT/'deps'), str(ROOT)]
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
K = ctypes.WinDLL('kernel32', use_last_error=True)
K.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
K.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
K.OpenEventW.restype = K.OpenProcess.restype = wt.HANDLE
K.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
K.WaitForSingleObject.restype = wt.DWORD
K.CloseHandle.argtypes = [wt.HANDLE]
LOG = logging.getLogger('cm')
LOG.setLevel(logging.INFO)
DEFAULT = (False, 1., .4, .25)
EXTENSIONS = set('.mkv .mp4 .mov .m4v .avi .ts .m2ts .webm .mpg .mpeg .wmv .vob .mka .m4a .aac .mp3 .wav .flac .ogg .opus'.split())
MESSAGES = {
    'wait': ('Waiting for a local track', 'Ожидаю локальную дорожку'),
    'start': ('Loading model and track…', 'Загружаю модель и дорожку…'),
    'offline': ('No timeline · original', 'Нет позиции · оригинал'),
    'error': ('Source unavailable · original', 'Дорожка недоступна · оригинал'),
    'failed': ('Processing failed · original', 'Ошибка обработки · оригинал'),
    'rate': ('Use 1× playback', 'Для ИИ нужна скорость 1×'),
    'bypass': ('Original', 'Оригинал'),
    'paused': ('Paused', 'Пауза'),
    'live': ('AI mix', 'ИИ работает'),
    'seek': ('Original · resyncing after seek', 'Оригинал · синхронизация после перемотки'),
    'starved': ('Original · refilling buffer', 'Оригинал · пополняю буфер'),
    'locking': ('Original · matching audio', 'Оригинал · совмещаю звук'),
    'pending': ('Original · preparing mix', 'Оригинал · готовлю микс'),
}


def local_path(path):
    if not re.match(r'^[a-zA-Z]:[\\/]', path) or ':' in path[2:] or any(c in path for c in '\r\n\0'):
        return False
    return Path(path).suffix.lower() in EXTENSIONS


class Session:
    def __init__(self, pid, token, player):
        self.pid, self.token, self.player = pid, token, player
        self.vlc = player == 'vlc'
        self.base = ROOT / ('mix-' + token)
        self.marker = ROOT / f'active-{pid}.txt'
        self.stop = K.OpenEventW(0x100000, False, 'Local\\KinoStop_' + token)
        self.parent = K.OpenProcess(0x100000, False, pid)
        self.last, self.values = None, DEFAULT
        self.panel = None
        self.notice = notice.create(pid, player)
        lang = os.getenv('CINEMAMIXER_LANG', '').lower()
        self.ru = lang == 'ru'
        self.controls = controls.create(pid, player, self.ru)
        self.log = RotatingFileHandler(ROOT/'session.log', maxBytes=256000, backupCount=1, encoding='utf8', delay=True)
        self.log.setFormatter(logging.Formatter('%(asctime)s %(message)s', '%H:%M:%S'))
        LOG.addHandler(self.log)

    def over(self, wait=0):
        if not self.parent or not self.stop:
            return True
        return K.WaitForSingleObject(self.parent, 0) != 258 or K.WaitForSingleObject(self.stop, wait) != 258

    def publish(self, key, track=None):
        msg = MESSAGES[key][self.ru]
        if self.notice:
            try:
                self.notice.shortcut = self.controls.shortcut
                self.notice.tray_available = self.controls.added
                self.notice.ru = self.ru
                self.notice.update(key, int(self.link.h[GENERATION]), msg,
                                   int(self.link.h[OFFSET]))
            except (OSError, ValueError, ctypes.ArgumentError):
                self.notice.close()
                self.notice = None
                LOG.warning('Playback notifications are unavailable')
        if track is not None:
            msg += (' · Дорожка ' if self.ru else ' · Track ') + str(track+1)
        h = self.link.h
        if self.delay.problem:
            msg += ' · ' + ('Не сохранено' if self.ru else 'Unsaved')
        sync = tuple(int(h[i]) for i in (OFFSET, GENERATION, LOCK))
        view = (self.values, msg, sync, int(h[51]), self.ru)
        if self.last == view:
            return
        self.controls.update(key, msg, int(h[OFFSET]), self.ru, self.values[0])
        raw = msg[:121].encode('utf-16le') + b'\0\0'
        self.link.mem[512:512+len(raw)] = raw
        if self.vlc:
            orig, v, m, e = self.values
            text = '%d %d %d %d\n%s\n%d %d %d\n' % (
                not orig, round(v*100), round(m*100), round(e*100), msg, *sync)
            text += '%d %s\n' % (int(h[51]), 'ru' if self.ru else 'en')
            try:
                tmp = self.base.with_suffix('.tmp')
                tmp.write_text(text, encoding='utf8')
                tmp.replace(self.base.with_suffix('.state'))
            except OSError:
                return
        self.last = view

    def commands(self):
        cmd = self.base.with_suffix('.cmds')
        if not cmd.exists():
            return
        request = self.base.with_suffix('.read')
        try:
            cmd.replace(request)
            with request.open('rb') as f:
                raw = f.read(16384)
        except OSError:
            return
        for line in raw.splitlines(keepends=True):
            if not line.endswith(b'\n') or len(line) > 80:
                continue
            fields = line.split()
            try:
                if fields == [b'panel']:
                    self.link.h[PANEL] = 1
                elif len(fields) == 3 and fields[0] == b'sync':
                    self.delay.request(int(fields[1]), int(fields[2]))
                elif len(fields) in (4,5):
                    if len(fields) == 5 and fields[4] in (b'en', b'ru'):
                        self.ru = fields[4] == b'ru'
                    a, v, m, e = map(int, fields[:4])
                    if a in (0, 1) and all(0 <= n <= 200 for n in (v, m, e)):
                        self.link.h[32:36] = a, v, m, e
            except ValueError:
                continue

    def check(self):
        if self.notice and self.notice.window and time.monotonic() >= self.notice.timing.end:
            self.notice.close()
        if self.vlc:
            self.commands()
        h = self.link.h
        self.controls.poll(h, self.panel)
        self.delay.poll()
        if h[PANEL]:
            h[PANEL] = 0
            if self.panel is None or self.panel.poll() is not None:
                try:
                    self.panel = subprocess.Popen(
                        [str(ROOT.parent/'CinemaMixer.exe'), '--sync', self.token],
                        cwd=ROOT.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        env=dict(os.environ, CINEMAMIXER_LANG='ru' if self.ru else 'en'))
                except OSError:
                    LOG.warning('Sync panel not available')
        a, v, m, e = map(int, h[32:36])
        if a in (0, 1) and all(0 <= n <= 200 for n in (v, m, e)):
            self.values = not bool(a), v/100, m/100, e/100

    def snapshot(self):
        try:
            if self.vlc:
                with self.base.with_suffix('.now').open('rb') as f:
                    raw = f.read(32000)
                if not raw.endswith(b'\n'):
                    return
                seq, state, sec, rate, ix, uri = raw.decode('utf8').rstrip('\r\n').split(' ', 5)
                seq, sec, rate, ix = int(seq), float(sec), float(rate), int(ix)
                path = unquote(uri[8:], errors='strict') if uri.startswith('file:///') else ''
            else:
                h = self.link.h
                marker = int(h[24])
                if not marker or marker % 2:
                    return
                ix, mode, pos, speed, hz, channels = map(int, h[25:31])
                state = {1: 'paused', 2: 'playing'}.get(mode, 'stopped')
                if hz != 48000 or channels not in (1, 2, 6, 8):
                    state = 'stopped'
                seq, sec, rate = time.monotonic_ns(), pos / 1000., speed / 1000.
                path = self.link.mem[1024:4096].decode('utf-16le').split('\0', 1)[0]
                if h[24] != marker:
                    return
            if (state not in ('playing', 'paused') or ix < 0 or not local_path(path)
                    or not 0 <= sec < 43000 or not 0 <= rate <= 1000):
                return seq, 'stopped', 0., 1., -1, ''
            return seq, state, sec, rate, ix, path
        except (OSError, ValueError):
            return

    def close(self):
        self.controls.close(self.panel)
        if self.notice:
            self.notice.close()
        if self.vlc and self.parent:
            K.WaitForSingleObject(self.parent, 1200)
        for handle in (self.parent, self.stop):
            if handle:
                K.CloseHandle(handle)
        if self.vlc:
            for suffix in ['.now', '.state', '.tmp', '.cmds', '.read']:
                with contextlib.suppress(OSError):
                    self.base.with_suffix(suffix).unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            if self.marker.read_text('ascii') == self.token:
                self.marker.unlink()
        LOG.removeHandler(self.log)
        self.log.close()


def run(s):
    if s.over():
        return
    s.marker.write_text(s.token, encoding='ascii')
    LOG.info('%s pid=%d', s.player, s.pid)
    from bridge import Link
    # Importing NumPy can outlast a very short player session on a cold disk.
    if s.over():
        return
    try:
        link = s.link = Link(s.token)
    except RuntimeError:
        if s.over():
            return
        raise
    if s.vlc:
        link.h[32:36] = 1, 100, 40, 25
    s.delay = TrackDelay(link.h)
    clock = Timeline()
    engine = src = buf = None
    current = failed = None
    last_report = 0.
    recovering = live_once = False
    seqno = None
    last_update = time.monotonic()

    def release():
        nonlocal buf, src, current
        link.h[52] = 0
        link.mix(True, 1, 1, 1)
        invalidate(link.h)
        clock.previous = None
        if buf:
            buf.stop.set()
        if src:
            src.close()
        if buf:
            buf.close()
        link.reset()
        buf = src = current = None

    try:
        while not s.over(30):
            s.check()
            row = s.snapshot()
            now = time.monotonic()
            if row is None or row[0] == seqno:
                if now-last_update > 2.5:
                    if current:
                        release()
                    if s.delay.key:
                        s.delay.clear()
                    s.publish('offline')
                continue
            seqno, state, at, rate, track, path = row
            last_update = now
            key = (path, track)
            if state == 'stopped':
                if current:
                    release()
                if s.delay.key:
                    s.delay.clear()
                failed = None
                s.publish('wait')
                continue
            if key != s.delay.key:
                if current:
                    release()
                s.delay.select(path, track)
                failed = None
            if abs(rate-1.) > .005 or (s.values[0] and current != key):
                if current:
                    release()
                failed = None
                link.mix(True, 1, 1, 1)
                s.publish('bypass' if s.values[0] else 'rate', track)
                continue
            if key == failed:
                s.publish('failed', track)
                continue
            if current != key:
                release()
                failed = None
                s.publish('start')
                if engine is None:
                    from engine import Engine, Buffer
                    from decode import Source
                    engine = Engine()
                if s.over():
                    break
                try:
                    src = Source(path)
                    if src.duration >= 43000 or track >= len(src.tracks):
                        raise ValueError('Unsupported duration or track')
                except Exception as exc:
                    LOG.warning('Cannot open track #%d: %s', track+1, type(exc).__name__)
                    release()
                    failed = key
                    s.publish('error')
                    continue
                current = key
                recovering = live_once = False
                link.h[LENGTH] = round(src.duration * 48000)
                link.h[52] = track + 1
                LOG.info('Track #%d, %d ch, %s', track+1, src.tracks[track]['channels'], src.tracks[track]['codec'])
                continue  # seek/track can change during startup
            if at > src.duration+1.:
                continue
            if buf and buf.error:
                LOG.warning('Worker stopped: %s', type(buf.error).__name__)
                release()
                failed = key
                s.publish('failed')
                continue
            paused = state == 'paused'
            jump = clock.update(at, paused, now, int(link.h[SEEK]))
            if jump:
                recovering = True
                invalidate(link.h)
            link.update(at)
            link.mix(*s.values)
            if s.values[0]:
                if buf:
                    buf.update(at, paused, jump)
                    buf.suspended = True
                s.publish('bypass', track)
                continue
            if buf is None:
                buf = Buffer(engine, src, track, link, at, paused)
            else:
                buf.update(at, paused, jump)
            buf.suspended = False
            status = link.status()
            if jump or now-last_report >= 5.:
                LOG.info('t %.2f %s reserve %.1f blocks %d live %d q %d errors %d%s',
                         at, state, link.ahead(at), status['blocks'], status['live'],
                         status['score'], status['errors'], ' seek' if jump else '')
                LOG.info('sync %+d ms lock %d generation %d epoch %d',
                         link.h[OFFSET], link.h[LOCK], link.h[GENERATION], link.h[EPOCH])
                last_report = now
            if paused:
                label = 'paused'
            elif int(link.h[LOCK]) == 1 and status['active'] == 2:
                label = 'live'
                recovering, live_once = False, True
            elif recovering:
                label = 'seek'
            elif live_once and int(link.h[LOCK]) == 2:
                label = 'starved'
            elif link.ahead(at) >= 1.:
                label = 'locking'
            else:
                label = 'pending'
            s.publish(label, track)
    finally:
        if s.vlc:
            s.commands()
        s.delay.clear()
        release()
        LOG.info('End %d blocks %d live %d errors %d', s.pid, link.h[7], link.h[11], link.h[14])
        link.close()
        if engine:
            engine.close()


if __name__ == '__main__':
    if len(sys.argv) != 3 or not re.fullmatch('[0-9a-f]{32}', sys.argv[2]):
        sys.exit(2)
    config = json.loads((ROOT/'cinemamixer.json').read_text(encoding='utf8'))
    session = Session(int(sys.argv[1]), sys.argv[2], config['player'])
    try:
        run(session)
    except Exception:
        LOG.exception('Session failed')
    finally:
        session.close()
