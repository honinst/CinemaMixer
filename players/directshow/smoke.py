"""Check a private MPC-HC or MPC-BE install with two synthetic audio tracks.

A temporary clone runs with null renderers, volume zero and fresh INIs.
The installed profile and the player's normal volume settings stay untouched.
No movie, extra Python packages or network access are needed.
"""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings
import profiles

K = ctypes.WinDLL('kernel32', use_last_error=True)
K.OpenFileMappingW.argtypes = (wt.DWORD, wt.BOOL, wt.LPCWSTR)
K.MapViewOfFile.argtypes = (wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t)
K.MapViewOfFile.restype = K.OpenFileMappingW.restype = wt.HANDLE
K.UnmapViewOfFile.argtypes = (wt.LPCVOID,)
K.CloseHandle.argtypes = (wt.HANDLE,)
EXE = {'mpc-hc': 'mpc-hc64.exe', 'mpc-be': 'mpc-be64.exe'}
HEADER = struct.Struct('<41i')


def read_mapping(marker):
    try:
        token = marker.read_text(encoding='ascii').strip()
    except OSError:
        return None
    if not re.fullmatch(r'[a-fA-F0-9]{32}', token):
        return None
    handle = K.OpenFileMappingW(4, False, 'Local\\KinoMRX_' + token)
    if not handle:
        return None
    try:
        return K.MapViewOfFile(handle, 4, 0, 0, HEADER.size)
    finally:
        K.CloseHandle(handle)


def fixture(ffmpeg, movie):
    # Distinct seeded signals make a wrong audio ordinal fail synchronization.
    command = [str(ffmpeg), '-v', 'error', '-nostdin',
               '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=24',
               '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.08:s=101',
               '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.08:s=502',
               '-t', '45', '-map', '0:v', '-map', '1:a', '-map', '2:a',
               '-c:v', 'mpeg4', '-threads', '1', '-c:a', 'ac3', '-b:a', '384k', '-ac', '2',
               '-metadata:s:a:0', 'language=deu', '-metadata:s:a:1', 'language=eng',
               '-disposition:a:0', '0', '-disposition:a:1', 'default', str(movie)]
    subprocess.run(command, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                   timeout=60, check=True)


def run(folder, player, movie, app=None):
    app = app or folder/'KinoMRX'
    args = [str(folder/EXE[player]), '/new', '/minimized', '/nofocus',
            '/volume', '0', '/play', '/close']
    if player == 'mpc-hc':
        args.extend(['/mute', '/nocrashreporter'])
    args.append(str(movie))
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    env = dict(os.environ, CINEMAMIXER_LANG='en', CINEMAMIXER_OSD='0',
               CINEMAMIXER_SYNC_DIR=str(folder.parent/'sync'))
    proc = subprocess.Popen(args, cwd=folder, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, startupinfo=startup)
    marker = app / f'active-{proc.pid}.txt'
    address = None
    report = None
    changed = False
    deadline = time.monotonic() + 115
    try:
        while proc.poll() is None:
            if time.monotonic() > deadline:
                raise TimeoutError(f'{player} did not finish playback')
            time.sleep(.10)
            address = address or read_mapping(marker)
            if address:
                report = HEADER.unpack(ctypes.string_at(address, HEADER.size))
                if report[0] != 0x4B4D5258:
                    raise RuntimeError('Unexpected IPC header')
                if report[11] > 10 and report[15] != report[16]:
                    changed = True
        if address:
            report = HEADER.unpack(ctypes.string_at(address, HEADER.size))
    finally:
        if address:
            K.UnmapViewOfFile(address)
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        until = time.monotonic() + 12
        while marker.exists() and time.monotonic() < until:
            time.sleep(.10)
    if marker.exists():
        raise RuntimeError('The worker did not clean up its session marker')
    if not report:
        raise RuntimeError(f'{player} exit {proc.returncode}, no worker mapping found')
    h = report
    summary = (f'{player}, track {h[25]+1}, {h[29]} Hz, {h[30]} channels, '
               f'{h[7]} blocks, {h[11]} mixed, {h[40]} written, '
               f'{h[14]} errors, {h[18]} overruns, exit {proc.returncode}')
    if (proc.returncode or h[25] != 1 or h[29] != 48000 or h[30] != 2
            or h[11] < 20 or h[40] < h[11] - 3 or h[14] or h[18] or not changed):
        raise RuntimeError(f'Unexpected playback result: {summary}')
    print('PASS:', summary, 'worker closed', flush=True)


@contextmanager
def workspace():
    # Worker teardown removes the session marker just before Python finishes.
    # Windows may still have the numerical extensions mapped for a short time.
    temp = tempfile.TemporaryDirectory(prefix='CinemaMixer-MPC-')
    try:
        yield Path(temp.name)
    finally:
        until = time.monotonic() + 15
        while True:
            try:
                temp.cleanup()
                break
            except PermissionError:
                if time.monotonic() >= until:
                    raise
                time.sleep(.20)


def existing_profile(folder, name, app):
    """Attach to a generated, muted INI with a separate runtime directory."""
    exe = folder/EXE[name]
    ini = settings.make(folder, test=True, player=name)
    text = ini.read_text(encoding='utf-8-sig')
    if name == 'mpc-hc':
        # Keep the two existing blocked renderers while removing the portable
        # profile's forced downmix and our preinstalled external filter.
        first = text.index(r'[Filters\x64\0001]')
        text = text.split('[Internal Filters')[0] + text[first:].replace(
            r'[Filters\x64\0001]', r'[Filters\x64\0000]').replace(
            r'[Filters\x64\0002]', r'[Filters\x64\0001]')
    else:
        optional = {'Mixer', 'MixerLayout', 'StereoFromDecoder', 'AutoVolumeControl'}
        text = ''.join(line for line in text.split('[ExternalFilters')[0].splitlines(True)
                       if line.partition('=')[0] not in optional)
    ini.write_text(text, encoding='utf-8-sig')
    original = ini.read_bytes()
    assert not profiles.uses_registry(name, exe)
    installed = profiles.plan(name, exe, app/'KinoMRX.ax')[ini]
    ini.write_bytes(installed)

    def verify_removal():
        restored = profiles.undo(name, exe, original, installed, ini.read_bytes())
        rows = profiles._parse(profiles._decode(restored, name)[0], name)
        expected = profiles._parse(profiles._decode(original, name)[0], name)
        assert [rows[i][2]['clsid'] for i in sorted(rows)] == [
            expected[i][2]['clsid'] for i in sorted(expected)]
        print('PASS: existing profile, external runtime and filter removal', flush=True)
    return verify_removal


def check(player, existing=False):
    player = player.resolve(strict=True)
    app = player/'KinoMRX'
    info = json.loads((app/'cinemamixer.json').read_text(encoding='utf-8'))
    name = info['player']
    if name not in EXE or info['arch'] != 'x64':
        raise ValueError('Use a private MPC-HC or MPC-BE x64 player folder')
    for path in (EXE[name], 'KinoMRX/pythonw.exe', 'KinoMRX/KinoMRX.ax',
                 'KinoMRX/worker.py', 'KinoMRX/ffmpeg.exe', 'KinoMRX/mrx.int8.onnx'):
        if not (player/path).is_file():
            raise FileNotFoundError(f'Missing private player file {path}')
    with workspace() as scratch:
        folder = Path(scratch)/'Player'
        ignore = shutil.ignore_patterns('*.ini', '*.log', '*.log.*', '*.mpcpl', 'active-*', 'mix-*')
        if existing:
            def player_ignore(directory, names):
                return ignore(directory, names) | {n for n in names if n.lower() == 'kinomrx'}
            shutil.copytree(player, folder, ignore=player_ignore)
            runtime = Path(scratch)/'Application Data'/'CinemaMixer'/'integrations'/'test'/'KinoMRX'
            shutil.copytree(app, runtime, ignore=ignore)
            verify_removal = existing_profile(folder, name, runtime)
        else:
            shutil.copytree(player, folder, ignore=ignore)
            settings.make(folder, test=True, player=name)
            runtime = folder/'KinoMRX'
        movie = Path(scratch)/'Audio test звук.mkv'
        fixture(runtime/'ffmpeg.exe', movie)
        try:
            run(folder, name, movie, runtime)
            if existing:
                verify_removal()
        except Exception:
            log = runtime/'session.log'
            if log.is_file():
                print(log.read_text(encoding='utf-8', errors='replace')[-1200:], file=sys.stderr)
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('player', type=Path, help='Private folder containing mpc-hc64.exe or mpc-be64.exe')
    parser.add_argument('--existing', action='store_true',
                        help='Test INI integration on a disposable clone with a separate runtime')
    args = parser.parse_args()
    check(args.player, args.existing)
